# API Pulse

API Pulse is a small, local-first HTTP monitoring utility for developers who want to investigate endpoint behavior without operating a full observability stack. It records response status and latency, maintains a history in SQLite, and groups consecutive unhealthy checks into incidents.

This is an early-stage learning project. It is not a replacement for production-grade distributed monitoring or alert delivery.

## Quick start

Requires Python 3.10 or newer. No third-party runtime dependencies.

Clone or download the repository, open a terminal in its root, and run these commands in separate terminals:

```sh
# Terminal 1: start the local demo service
python examples/demo_server.py
```

```sh
# Terminal 2: monitor three demo endpoints every five seconds
python -m apipulse monitor --config examples/targets.json --interval 5
```

```sh
# Terminal 3: start the read-only dashboard
python -m apipulse dashboard
```

Open http://127.0.0.1:8080 in a browser. The demo includes a healthy endpoint, a deliberately slow endpoint, and an endpoint returning 503. All demo traffic stays on your machine. Stop any process with Ctrl+C.

For a single monitoring cycle, add `--once`. On Windows, use `py` instead of `python` if necessary.

## Configuration

Copy `examples/targets.json` to `local-targets.json` and edit it for services you are authorized to monitor. Do not commit internal hostnames, API tokens or confidential configuration.

```json
{
  "targets": [
    {
      "name": "my-api",
      "url": "http://127.0.0.1:8091/health",
      "timeout": 5,
      "expected": [200, 204],
      "latency_ms": 500,
      "failure_threshold": 3,
      "recovery_threshold": 2
    }
  ]
}
```

| Field | Meaning |
| --- | --- |
| name | Unique, stable endpoint identifier; changing it starts a new history |
| url | HTTP or HTTPS URL, checked with GET |
| timeout | Socket timeout in seconds (default 5) |
| expected | Accepted final HTTP status codes (default [200]) |
| latency_ms | Maximum acceptable response header latency (default 1000) |
| failure_threshold | Consecutive unhealthy checks required to open an incident (default 3) |
| recovery_threshold | Consecutive healthy checks required to close an incident (default 2) |

Use only endpoints you control or have permission to monitor. Configuration is trusted local input; do not accept it from untrusted users.

## Reports and exports

```sh
python -m apipulse report --hours 24
python -m apipulse export --hours 24 --format csv --output checks.csv
python -m apipulse export --hours 24 --format json --output checks.json
python -m apipulse --db experiment.db monitor --config examples/targets.json --once
```

Use the same `--db` value for all commands if you change the database location. The default is `pulse.db` in the working directory. Exports refuse to overwrite an existing file. Raw check retention defaults to 30 days; use `--retention-days` to change it. Incident history is retained independently.

## Understanding the measurements

- **Availability**: percentage of checks with an expected HTTP status, even when slow.
- **Healthy**: percentage of checks with both an expected status and acceptable latency.
- **p50/p95/p99**: nearest-rank percentiles of header latency for checks with any HTTP response, including unexpected statuses. Transport errors are excluded from the percentile distribution and counted separately.
- **Transport error**: no HTTP status was obtained. A timeout, DNS or connection failure can produce this result; it does not prove the server itself is down.
- **Incident**: opens when the configured consecutive unhealthy threshold is reached and closes after enough consecutive healthy observations. A slow or failed check during recovery resets the recovery streak. This state is persisted across restarts.

These are sampled endpoint metrics, not request-level service SLIs. A small sample size makes tail percentiles unstable. A successful check also does not establish that all underlying business operations are healthy.

## Design

```text
JSON targets --> CLI scheduler --> concurrent HTTP probes
                                       |
                                       v
                             SQLite samples + state
                                 |            |
                           CLI reports   local dashboard
                                 |
                            CSV / JSON
```

- `core.py`: target validation, HTTP probes, classifications and percentile calculations.
- `store.py`: SQLite persistence, atomic incident state transitions and summaries.
- `cli.py`: scheduling, reports, export and retention.
- `dashboard.py` / `dashboard.html`: loopback-only HTTP server and dependency-free browser interface.
- `examples/`: deterministic local demo and sample configuration.
- `tests/`: unit and integration checks using temporary databases and local HTTP servers.

The monitor uses a bounded pool of eight workers. The scheduler does not overlap cycles within a process. Use one monitor process per database; read-only reporting and dashboard processes can run alongside it. SQLite WAL allows concurrent readers, and the incident update is atomic.

## Development

```sh
python -m unittest discover -s tests -v
```

Optionally install locally with `python -m pip install -e .` (requires setuptools and may need network access for build dependencies). The source checkout works without installation. GitHub Actions is configured to test supported Python versions; its results are not claimed until the workflow actually runs on GitHub.

## Scope and limitations

The dashboard listens only on loopback and has no login. Do not expose it directly to the internet. Probes follow standard urllib redirects and measure time until headers, not full response body or individual network phases. Socket timeout is not a hard end-to-end deadline. Only GET checks are supported. There are no retries, distributed agents, external notifications, or production authentication. Reports aggregate samples in memory, so this is best suited to small deployments. Never store secrets in target URLs or names.

See [ROADMAP.md](ROADMAP.md) for proposed improvements and [CONTRIBUTING.md](CONTRIBUTING.md) for development guidance.

## License

MIT. See [LICENSE](LICENSE).
