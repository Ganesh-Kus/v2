"""HTTP transport — auth-refresh-on-401 with a 401-once policy (N7, D-22).

``HttpTransport`` wraps an injectable ``fetch(method, url, *, headers) ->
(status, body)`` callable. On a definitive 401/403 it invokes the
``on_auth_failure`` callback with the exact token used on the failed request,
re-fetches with a fresh token, and retries exactly once.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from tradex_v3.domain.errors import AuthenticationError, SDKError

_AUTH_REJECTED = frozenset({401, 403})
_SAFE_AUTH_RETRY_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

Fetch = Callable[..., tuple[int, Any]]


class HttpTransport:
    def __init__(
        self,
        fetch: Fetch | None = None,
        token_provider: Callable[[], str] | None = None,
        on_auth_failure: Callable[[str], None] | None = None,
        auth_headers: Callable[[str | None], Mapping[str, str]] | None = None,
        token_rejection: Callable[[int, object], bool] | None = None,
    ) -> None:
        self._fetch = fetch
        self._token_provider = token_provider
        self._on_auth_failure = on_auth_failure or (lambda _rejected: None)
        self._auth_headers = auth_headers
        self._token_rejection = token_rejection or (lambda _status, _body: False)

    def request(self, method: str, url: str, **kwargs: Any) -> tuple[int, Any]:
        if self._fetch is None:
            raise TypeError("HttpTransport requires a fetch callable")
        headers = dict(kwargs.pop("headers", {}))
        # Provider POST reads (quote/history/option-chain) may opt into one
        # auth replay explicitly; POST order mutations remain one-shot.
        safe_auth_retry = bool(kwargs.pop("safe_auth_retry", False))
        token = self._token_provider() if self._token_provider else None
        if self._auth_headers is not None:
            headers.update(self._auth_headers(token))
        elif token is not None:
            headers["Authorization"] = token
        status, body = self._fetch(method, url, headers=headers, **kwargs)
        if (method.strip().upper() in _SAFE_AUTH_RETRY_METHODS or safe_auth_retry) and (
            status in _AUTH_REJECTED or self._token_rejection(status, body)
        ):
            # Preserve the provider rejection when refresh is blocked (for
            # example by a TOTP cooldown). The adapter's ``require_success``
            # then creates the canonical AuthenticationError, allowing the
            # verification layer to retry once and chain the typed cooldown to
            # that original rejection instead of losing its cause here.
            try:
                self._on_auth_failure(token or "")
            except Exception as refresh_exc:
                rejection = AuthenticationError(
                    f"provider authentication rejected with HTTP {status}: {body!r}"
                )
                if isinstance(refresh_exc, SDKError):
                    raise refresh_exc from rejection
                raise SDKError("provider token refresh failed") from rejection
            fresh = self._token_provider() if self._token_provider else token
            # Re-apply the provider auth headers (e.g. Dhan ``access-token``),
            # not just ``Authorization``, so the retry carries the fresh token.
            if self._auth_headers is not None:
                headers.update(self._auth_headers(fresh))
            else:
                headers["Authorization"] = fresh or ""
            return self._fetch(method, url, headers=headers, **kwargs)
        return status, body

    def _request(self, method: str, url: str, **kwargs: Any) -> tuple[int, Any]:
        return self.request(method, url, **kwargs)

    def get(self, url: str, **kwargs: Any) -> tuple[int, Any]:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> tuple[int, Any]:
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs: Any) -> tuple[int, Any]:
        return self.request("PUT", url, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> tuple[int, Any]:
        return self.request("DELETE", url, **kwargs)


__all__ = ["HttpTransport"]
