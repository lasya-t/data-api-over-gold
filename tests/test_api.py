import pytest
from fastapi.testclient import TestClient

from goldapi.app import create_app, encode_cursor, decode_cursor
from goldapi.experiments import etag_caching, paging_under_change, walk
from goldapi.store import Gold


@pytest.fixture(scope="module")
def client():
    g = Gold()
    g.load(500, 5)
    return TestClient(create_app(g)), g


def test_validation(client):
    c, _ = client
    assert c.get("/usage", params={"region": "Mars"}).status_code == 422
    assert c.get("/usage", params={"limit": 0}).status_code == 422
    assert c.get("/usage", params={"cursor": "nope"}).status_code == 400
    assert c.get("/usage", params={"offset": 0, "cursor": encode_cursor("1", __import__("datetime").date(2025, 3, 1))}).status_code == 400
    assert c.get("/usage", params={"date_from": "2025-03-05", "date_to": "2025-03-01"}).status_code == 422


def test_cursor_round_trip():
    import datetime
    assert decode_cursor(encode_cursor("12155000001", datetime.date(2025, 3, 2))) == ("12155000001", "2025-03-02")


def test_filters_apply(client):
    c, _ = client
    rows = c.get("/usage", params={"region": "South", "plan": "Basic", "limit": 500}).json()["rows"]
    assert rows and all(r["region"] == "South" and r["plan"] == "Basic" for r in rows)


def test_both_paging_styles_return_everything_on_static_data(client):
    c, g = client
    n = g.query("SELECT count(*) AS n FROM usage_daily WHERE region = 'North'", []).n[0]
    for style in ("offset", "cursor"):
        seen = walk(c, style, {"region": "North", "limit": 37})
        assert len(seen) == len(set(seen)) == n


def test_offset_duplicates_rows_when_data_changes_mid_walk():
    r = {x["paging"]: x for x in paging_under_change(subscribers=800, days=5)}
    assert r["offset"]["duplicates"] > 0 and r["cursor"]["duplicates"] == 0
    assert r["cursor"]["rows_that_existed_but_were_missed"] == 0


def test_etag_gives_304_until_the_data_changes():
    r = etag_caching()
    assert (r["first"], r["repeat_with_etag"], r["after_refresh"]) == (200, 304, 200) and r["etag_changed"]
