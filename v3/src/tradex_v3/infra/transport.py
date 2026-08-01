"""HTTP transport — auth-refresh-on-401 with a 401-once policy (N7, D-22).

``HttpTransport`` wraps an injectable ``fetch(method, url, *, headers) ->
(status, body)`` callable. On a definitive 401/403 it invokes the
``on_auth_failure`` callback with the exact token used on the failed request,
re-fetches with a fresh token, and retries exactly once.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

_AUTH_REJECTED = frozenset({401, 403})

Fetch = Callable[..., tuple[int, Any]]


class HttpTransport:
    def __init__(
        self,
        fetch: Fetch | None = None,
        token_provider: Callable[[], str] | None = None,
        on_auth_failure: Callable[[str], None] | None = None,
    ) -> None:
        self._fetch = fetch
        self._token_provider = token_provider
        self._on_auth_failure = on_auth_failure or (lambda _rejected: None)

    def request(self, method: str, url: str, **kwargs: Any) -> tuple[int, Any]:
        if self._fetch is None:
            raise TypeError("HttpTransport requires a fetch callable")
        headers = dict(kwargs.pop("headers", {}))
        token = self._token_provider() if self._token_provider else None
        if token is not None:
            headers["Authorization"] = token
        status, body = self._fetch(method, url, headers=headers, **kwargs)
        if status in _AUTH_REJECTED:
            self._on_auth_failure(token or "")
            fresh = self._token_provider() if self._token_provider else token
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
