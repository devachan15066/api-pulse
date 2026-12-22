from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class Target:
    name: str
    url: str
    timeout: float = 5.0
    expected: tuple[int, ...] = (200,)
    latency_ms: float = 1000.0
    failure_threshold: int = 3
    recovery_threshold: int = 2

    def __post_init__(self):
        parsed = urlsplit(self.url)
        if not self.name.strip() or parsed.scheme not in ('http', 'https') or not parsed.hostname:
            raise ValueError('Each target needs a name and an HTTP(S) URL')
        if parsed.username or parsed.password or parsed.fragment:
            raise ValueError('URLs must not contain credentials or fragments')
        if not math.isfinite(self.timeout) or not 0 < self.timeout <= 120:
            raise ValueError('timeout must be between 0 and 120 seconds')
        if not math.isfinite(self.latency_ms) or self.latency_ms <= 0:
            raise ValueError('latency_ms must be positive')
        if not self.expected or any(type(x) is not int or not 100 <= x <= 599 for x in self.expected):
            raise ValueError('expected must contain valid HTTP status codes')
        if any(type(x) is not int or x < 1 for x in (self.failure_threshold, self.recovery_threshold)):
            raise ValueError('incident thresholds must be positive integers')


@dataclass(frozen=True)
class Sample:
    name: str
    timestamp: float
    status: int | None
    latency_ms: float
    outcome: str
    detail: str = ''


def load_targets(path: str | Path) -> list[Target]:
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    targets = [Target(**{**item, 'expected': tuple(item.get('expected', [200]))}) for item in data['targets']]
    if not targets or len({t.name for t in targets}) != len(targets):
        raise ValueError('Provide at least one target and use unique names')
    return targets


def probe(target: Target) -> Sample:
    """Measure time to response headers; redirects follow urllib defaults."""
    timestamp = time.time()
    start = time.monotonic()
    status = None
    detail = ''
    try:
        request = Request(target.url, headers={'User-Agent': 'API-Pulse/0.2'}, method='GET')
        with urlopen(request, timeout=target.timeout) as response:
            status = response.status
    except HTTPError as exc:
        status = exc.code
        exc.close()
    except (URLError, OSError, ValueError) as exc:
        # Do not persist exception messages that could contain sensitive URLs.
        detail = type(exc.reason).__name__ if isinstance(exc, URLError) else type(exc).__name__
    latency = round((time.monotonic() - start) * 1000, 2)
    if status is None:
        outcome = 'transport_error'
    elif status not in target.expected:
        outcome = 'unexpected_status'
    elif latency > target.latency_ms:
        outcome = 'slow'
    else:
        outcome = 'ok'
    return Sample(target.name, timestamp, status, latency, outcome, detail)


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile, not an interpolated quantile."""
    if not 0 < p <= 100:
        raise ValueError('percentile must be in (0, 100]')
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(len(ordered) * p / 100) - 1]
