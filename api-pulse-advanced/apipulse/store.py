from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import asdict

from .core import Sample, Target, percentile

SCHEMA = '''
CREATE TABLE IF NOT EXISTS samples (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, timestamp REAL NOT NULL,
 status INTEGER, latency_ms REAL NOT NULL, outcome TEXT NOT NULL, detail TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS samples_name_time ON samples(name, timestamp);
CREATE INDEX IF NOT EXISTS samples_time ON samples(timestamp);
CREATE TABLE IF NOT EXISTS state (
 name TEXT PRIMARY KEY, failures INTEGER NOT NULL, recoveries INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS incidents (
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, opened_at REAL NOT NULL,
 closed_at REAL, reason TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_incident ON incidents(name) WHERE closed_at IS NULL;
'''


class Store:
    def __init__(self, path):
        self.path = str(path)
        with self.connection() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(SCHEMA)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def record(self, target: Target, sample: Sample) -> str | None:
        """Persist a sample and advance incident state atomically."""
        if target.name != sample.name:
            raise ValueError('Sample and target names must match')
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('''INSERT INTO samples(name,timestamp,status,latency_ms,outcome,detail)
                          VALUES(:name,:timestamp,:status,:latency_ms,:outcome,:detail)''', asdict(sample))
            previous = db.execute('SELECT failures,recoveries FROM state WHERE name=?', (target.name,)).fetchone()
            failures, recoveries = tuple(previous) if previous else (0, 0)
            incident = db.execute('SELECT id FROM incidents WHERE name=? AND closed_at IS NULL', (target.name,)).fetchone()
            event = None
            if sample.outcome == 'ok':
                failures = 0
                recoveries = recoveries + 1 if incident else 0
                if incident and recoveries >= target.recovery_threshold:
                    db.execute('UPDATE incidents SET closed_at=? WHERE id=?', (sample.timestamp, incident['id']))
                    recoveries = 0
                    event = 'recovered'
            else:
                recoveries = 0
                failures = min(failures + 1, target.failure_threshold)
                if not incident and failures >= target.failure_threshold:
                    db.execute('INSERT INTO incidents(name,opened_at,reason) VALUES(?,?,?)', (target.name, sample.timestamp, sample.outcome))
                    event = 'opened'
            db.execute('''INSERT INTO state VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET
                          failures=excluded.failures,recoveries=excluded.recoveries''', (target.name, failures, recoveries))
            return event

    def samples(self, since: float):
        with self.connection() as db:
            return [dict(row) for row in db.execute('SELECT name,timestamp,status,latency_ms,outcome,detail FROM samples WHERE timestamp>=? ORDER BY timestamp,id', (since,))]

    def incidents(self, since: float):
        with self.connection() as db:
            return [dict(row) for row in db.execute('SELECT * FROM incidents WHERE closed_at IS NULL OR closed_at>=? ORDER BY opened_at DESC,id DESC', (since,))]

    def summary(self, since: float):
        groups = {}
        for sample in self.samples(since):
            groups.setdefault(sample['name'], []).append(sample)
        result = []
        for name, rows in sorted(groups.items()):
            responded = [r['latency_ms'] for r in rows if r['status'] is not None]
            expected = sum(r['outcome'] in ('ok', 'slow') for r in rows)
            good = sum(r['outcome'] == 'ok' for r in rows)
            result.append(dict(name=name, count=len(rows), availability_pct=round(100 * expected / len(rows), 2),
                               healthy_pct=round(100 * good / len(rows), 2), p50_ms=percentile(responded, 50),
                               p95_ms=percentile(responded, 95), p99_ms=percentile(responded, 99),
                               last_outcome=rows[-1]['outcome'], transport_errors=sum(r['status'] is None for r in rows)))
        return result

    def prune(self, before: float):
        with self.connection() as db:
            return db.execute('DELETE FROM samples WHERE timestamp<?', (before,)).rowcount
