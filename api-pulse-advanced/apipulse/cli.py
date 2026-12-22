from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .core import load_targets, probe
from .dashboard import serve
from .store import Store


def positive(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError('must be a finite positive number')
    return number


def main(argv=None):
    parser = argparse.ArgumentParser(description='Local-first HTTP reliability monitoring')
    parser.add_argument('--db', default='pulse.db', help='SQLite database path')
    commands = parser.add_subparsers(dest='command', required=True)
    run = commands.add_parser('monitor', help='Probe configured endpoints')
    run.add_argument('--config', required=True)
    run.add_argument('--interval', type=positive, default=30)
    run.add_argument('--once', action='store_true')
    run.add_argument('--retention-days', type=positive, default=30)
    report = commands.add_parser('report', help='Print a JSON summary')
    report.add_argument('--hours', type=positive, default=24)
    export = commands.add_parser('export', help='Export raw observations as CSV or JSON')
    export.add_argument('--hours', type=positive, default=24)
    export.add_argument('--format', choices=('csv', 'json'), default='csv')
    export.add_argument('--output', required=True)
    dashboard = commands.add_parser('dashboard', help='Start the local web dashboard')
    dashboard.add_argument('--port', type=int, default=8080)
    args = parser.parse_args(argv)
    try:
        store = Store(args.db)
        if args.command == 'monitor':
            targets = load_targets(args.config)
            with ThreadPoolExecutor(max_workers=min(len(targets), 8)) as pool:
                while True:
                    start = time.monotonic()
                    for target, sample in zip(targets, pool.map(probe, targets)):
                        event = store.record(target, sample)
                        print(f'{sample.name}: {sample.outcome} HTTP={sample.status} {sample.latency_ms:.2f}ms' + (f' incident={event}' if event else ''), flush=True)
                    store.prune(time.time() - args.retention_days * 86400)
                    if args.once:
                        break
                    time.sleep(max(0, args.interval - (time.monotonic() - start)))
        elif args.command == 'report':
            since = time.time() - args.hours * 3600
            print(json.dumps({'summary': store.summary(since), 'incidents': store.incidents(since)}, indent=2))
        elif args.command == 'export':
            rows = store.samples(time.time() - args.hours * 3600)
            path = Path(args.output)
            # Exclusive creation prevents accidentally replacing a database or config.
            with path.open('x', encoding='utf-8', newline='') as f:
                if args.format == 'json':
                    json.dump(rows, f, indent=2)
                else:
                    writer = csv.DictWriter(f, fieldnames=['name','timestamp','status','latency_ms','outcome','detail'])
                    writer.writeheader()
                    for row in rows:
                        # Prevent spreadsheet formula injection from configured names.
                        if row['name'].lstrip().startswith(('=', '+', '-', '@')):
                            row['name'] = "'" + row['name']
                        writer.writerow(row)
            print(f'Exported {len(rows)} checks to {path}')
        else:
            if not 0 <= args.port <= 65535:
                raise ValueError('port must be between 0 and 65535')
            serve(store, args.port)
        return 0
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
