"""What the pagination style and caching do, measured through the real HTTP layer."""
from __future__ import annotations

import statistics
import time

from fastapi.testclient import TestClient

from goldapi.app import create_app
from goldapi.store import Gold


def walk(client: TestClient, style: str, params: dict, during=None, at_page: int = 3) -> list[tuple]:
    """Read every page. `during` runs once, after `at_page` pages: a refresh landing mid-walk."""
    seen, page, state = [], 0, {}
    while True:
        q = dict(params)
        if style == "offset":
            q["offset"] = state.get("offset", 0)
        elif state.get("cursor"):
            q["cursor"] = state["cursor"]
        body = client.get("/usage", params=q).json()
        seen += [(r["msisdn"], r["usage_date"]) for r in body["rows"]]
        page += 1
        if during and page == at_page:
            during()
        nxt = body["next_offset"] if style == "offset" else body["next_cursor"]
        if nxt is None:
            return seen
        state["offset" if style == "offset" else "cursor"] = nxt


def paging_under_change(subscribers: int = 3000, days: int = 10) -> list[dict]:
    rows = []
    for style in ("offset", "cursor"):
        g = Gold()
        g.load(subscribers, days)
        c = TestClient(create_app(g))
        params = {"region": "East", "limit": 200}
        before = set(map(tuple, g.query("SELECT msisdn, strftime(usage_date, '%Y-%m-%d') FROM usage_daily "
                                        "WHERE region = 'East'", []).itertuples(index=False)))
        # the refresh adds a new early-sorting day for the first East subscribers, rows the walk has passed
        early = g.query("SELECT DISTINCT msisdn FROM usage_daily WHERE region = 'East' ORDER BY msisdn LIMIT 60", [])
        seen = walk(c, style, params, during=lambda: g.append_day("2025-02-28", early.msisdn.tolist()))
        s = set(seen)
        rows.append({"paging": style, "rows_returned": len(seen), "duplicates": len(seen) - len(s),
                     "rows_that_existed_but_were_missed": len(before - s), "pages": -(-len(seen) // 200)})
    return rows


def deep_page_latency(subscribers: int = 20_000, days: int = 30, depth_pages=(1, 100, 1000, 2900), runs: int = 5):
    g = Gold()
    g.load(subscribers, days)
    c = TestClient(create_app(g))
    total = g.query("SELECT count(*) AS n FROM usage_daily", []).n[0]
    out = []
    for p in depth_pages:
        offset = (p - 1) * 200
        anchor = g.query(f"SELECT msisdn, usage_date FROM usage_daily ORDER BY msisdn, usage_date LIMIT 1 OFFSET {max(offset - 1, 0)}", [])
        from goldapi.app import encode_cursor
        cur = encode_cursor(anchor.msisdn[0], anchor.usage_date[0].date())

        def t(params):
            ms = []
            for _ in range(runs):
                s = time.perf_counter()
                c.get("/usage", params=params)
                ms.append((time.perf_counter() - s) * 1000)
            return round(statistics.median(ms), 1)

        out.append({"page": p, "rows_skipped": offset, "offset_ms": t({"limit": 200, "offset": offset}),
                    "cursor_ms": t({"limit": 200, "cursor": cur}) if p > 1 else t({"limit": 200})})
    return out, int(total)


def etag_caching() -> dict:
    g = Gold()
    g.load(2000, 10)
    c = TestClient(create_app(g))
    params = {"region": "West", "limit": 500}
    first = c.get("/usage", params=params)
    again = c.get("/usage", params=params, headers={"If-None-Match": first.headers["etag"]})
    g.append_day("2025-03-31", ["12155000001"])  # nightly refresh bumps the data version
    after = c.get("/usage", params=params, headers={"If-None-Match": first.headers["etag"]})
    return {"first": first.status_code, "first_bytes": len(first.content), "repeat_with_etag": again.status_code,
            "repeat_bytes": len(again.content), "after_refresh": after.status_code,
            "etag_changed": after.headers.get("etag") != first.headers["etag"]}
