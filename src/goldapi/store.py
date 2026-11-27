"""The gold table behind the API: daily usage per subscriber, refreshed by a pipeline that bumps a version."""
from __future__ import annotations

import threading

import duckdb
import numpy as np
import pandas as pd


class Gold:
    def __init__(self, path: str = ":memory:"):
        self.con = duckdb.connect(path)
        self.lock = threading.Lock()  # one DuckDB connection shared by request threads
        self.con.execute("CREATE TABLE IF NOT EXISTS meta (version INT, refreshed_at TIMESTAMP)")

    def load(self, subscribers: int = 20_000, days: int = 30, seed: int = 0) -> None:
        rng = np.random.default_rng(seed)
        dates = pd.date_range("2025-03-01", periods=days, freq="D")
        df = pd.DataFrame({
            "msisdn": np.repeat([f"1215{5_000_000 + i:07d}" for i in range(subscribers)], days),
            "usage_date": np.tile(dates, subscribers),
            "region": np.repeat(rng.choice(["East", "South", "North", "West"], subscribers), days),
            "plan": np.repeat(rng.choice(["Basic", "Plus", "Unlimited"], subscribers), days),
            "data_gb": np.round(rng.lognormal(0.3, 0.8, subscribers * days), 3),
            "minutes": rng.poisson(25, subscribers * days),
        })
        with self.lock:
            self.con.execute("CREATE OR REPLACE TABLE usage_daily AS SELECT * FROM df ORDER BY msisdn, usage_date")
            self.con.execute("CREATE INDEX IF NOT EXISTS ix_usage ON usage_daily (msisdn, usage_date)")
            self._bump()

    def _bump(self) -> None:
        self.con.execute("DELETE FROM meta")
        self.con.execute("INSERT INTO meta SELECT coalesce((SELECT max(version) FROM meta), 0) + 1, now()")

    def version(self) -> int:
        with self.lock:
            return self.con.execute("SELECT coalesce(max(version), 0) FROM meta").fetchall()[0][0]

    def append_day(self, day: str, subscribers: list[str]) -> None:
        """The nightly refresh adds a day for some subscribers (used to show pagination under change)."""
        df = pd.DataFrame({"msisdn": subscribers, "usage_date": pd.Timestamp(day), "region": "East", "plan": "Plus",
                           "data_gb": 1.0, "minutes": 10})
        with self.lock:
            self.con.execute("INSERT INTO usage_daily SELECT * FROM df")
            v = self.con.execute("SELECT max(version) FROM meta").fetchall()[0][0]
            self.con.execute("DELETE FROM meta")
            self.con.execute("INSERT INTO meta VALUES (?, now())", [v + 1])

    def query(self, sql: str, params: list) -> pd.DataFrame:
        with self.lock:
            return self.con.execute(sql, params).df()
