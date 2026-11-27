"""FastAPI over the gold table: validated filters, two pagination styles, and ETag caching."""
from __future__ import annotations

import base64
import hashlib
import json
from datetime import date
from typing import Literal

from fastapi import FastAPI, Header, HTTPException, Query, Response
from pydantic import BaseModel

from goldapi.store import Gold

MAX_PAGE = 500


class UsageRow(BaseModel):
    msisdn: str
    usage_date: date
    region: str
    plan: str
    data_gb: float
    minutes: int


class Page(BaseModel):
    rows: list[UsageRow]
    next_cursor: str | None = None
    next_offset: int | None = None
    data_version: int


def encode_cursor(msisdn: str, d: date) -> str:
    return base64.urlsafe_b64encode(json.dumps([msisdn, d.isoformat()]).encode()).decode()


def decode_cursor(c: str) -> tuple[str, str]:
    try:
        m, d = json.loads(base64.urlsafe_b64decode(c.encode()))
        return m, d
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, "invalid cursor") from e


def create_app(gold: Gold) -> FastAPI:
    app = FastAPI(title="usage gold API")

    @app.get("/health")
    def health():
        return {"ok": True, "data_version": gold.version()}

    @app.get("/usage", response_model=Page)
    def usage(response: Response,
              region: Literal["East", "South", "North", "West"] | None = None,
              plan: Literal["Basic", "Plus", "Unlimited"] | None = None,
              date_from: date | None = None, date_to: date | None = None,
              limit: int = Query(100, ge=1, le=MAX_PAGE),
              cursor: str | None = None, offset: int | None = Query(None, ge=0),
              if_none_match: str | None = Header(None)):
        if cursor and offset is not None:
            raise HTTPException(400, "use either cursor or offset, not both")
        if date_from and date_to and date_from > date_to:
            raise HTTPException(422, "date_from is after date_to")
        version = gold.version()
        # the ETag covers the request and the data version, so it changes exactly when the answer can change
        key = json.dumps([region, plan, str(date_from), str(date_to), limit, cursor, offset, version])
        etag = '"' + hashlib.sha1(key.encode()).hexdigest()[:16] + '"'
        if if_none_match == etag:
            return Response(status_code=304, headers={"ETag": etag})
        where, params = ["1=1"], []
        for col, val in (("region", region), ("plan", plan)):
            if val:
                where.append(f"{col} = ?")
                params.append(val)
        if date_from:
            where.append("usage_date >= ?")
            params.append(date_from)
        if date_to:
            where.append("usage_date <= ?")
            params.append(date_to)
        if cursor:
            m, d = decode_cursor(cursor)
            where.append("(msisdn, usage_date) > (?, CAST(? AS DATE))")
            params += [m, d]
        sql = (f"SELECT msisdn, usage_date, region, plan, data_gb, minutes FROM usage_daily WHERE {' AND '.join(where)} "
               f"ORDER BY msisdn, usage_date LIMIT {limit + 1}" + (f" OFFSET {offset}" if offset is not None else ""))
        df = gold.query(sql, params)
        more = len(df) > limit
        df = df.head(limit)
        rows = [UsageRow(**{**r, "usage_date": r["usage_date"].date()}) for r in df.to_dict("records")]
        page = Page(rows=rows, data_version=version)
        if more and rows:
            if offset is not None:
                page.next_offset = offset + limit
            else:
                page.next_cursor = encode_cursor(rows[-1].msisdn, rows[-1].usage_date)
        response.headers["ETag"] = etag
        response.headers["Cache-Control"] = "private, max-age=0, must-revalidate"
        return page

    return app
