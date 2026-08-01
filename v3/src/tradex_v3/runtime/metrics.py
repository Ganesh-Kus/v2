"""MetricsRegistry — stdlib-only counters/gauges/histograms (N11, D-25)."""

from __future__ import annotations


class _Counter:
    def __init__(self, name: str, help_text: str = "") -> None:
        self._name = name
        self._help = help_text
        self._value = 0.0

    def inc(self, amount: float = 1, **labels: object) -> None:
        del labels
        self._value += amount

    def value(self) -> float:
        return self._value


class _Gauge(_Counter):
    def set(self, value: float, **labels: object) -> None:
        del labels
        self._value = value


class _Histogram(_Counter):
    def observe(self, amount: float, **labels: object) -> None:
        del labels
        self._value += amount


class MetricsRegistry:
    def __init__(self) -> None:
        self._counters: dict[str, _Counter] = {}
        self._gauges: dict[str, _Gauge] = {}
        self._histograms: dict[str, _Histogram] = {}

    def counter(self, name: str, help_text: str = "") -> _Counter:
        metric = self._counters.get(name)
        if metric is None:
            metric = _Counter(name, help_text)
            self._counters[name] = metric
        return metric

    def gauge(self, name: str, help_text: str = "") -> _Gauge:
        metric = self._gauges.get(name)
        if metric is None:
            metric = _Gauge(name, help_text)
            self._gauges[name] = metric
        return metric

    def histogram(self, name: str, help_text: str = "") -> _Histogram:
        metric = self._histograms.get(name)
        if metric is None:
            metric = _Histogram(name, help_text)
            self._histograms[name] = metric
        return metric

    def get(self, name: str) -> float:
        for bucket in (self._counters, self._gauges, self._histograms):
            if name in bucket:
                return bucket[name].value()
        raise KeyError(f"unknown metric: {name}")

    def snapshot(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for bucket in (self._counters, self._gauges, self._histograms):
            for name, metric in bucket.items():
                out[name] = metric.value()
        return out


__all__ = ["MetricsRegistry"]
