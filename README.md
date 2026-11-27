# data-api-over-gold

A small read API over a gold usage table: FastAPI in front of DuckDB, with validated filters, two
pagination styles and HTTP caching. Each design choice is measured through the real HTTP layer rather
than asserted.

## Endpoint

`GET /usage?region=&plan=&date_from=&date_to=&limit=&cursor=|offset=`

- **Filters are validated**: `region` and `plan` are enums, dates are real dates with `date_from ≤ date_to`,
  and `limit` is 1–500. Bad input gets 422, a garbled cursor 400, and asking for both cursor and offset 400.
- **Pagination**: either `offset` or a **keyset cursor** (an opaque base64 of the last row's
  `(msisdn, usage_date)`). The next page continues strictly after that key.
- **Caching**: every response carries an **ETag** built from the request *and* the table's data version.
  A client that sends `If-None-Match` gets **304 Not Modified** with an empty body until the next refresh.
- `/health` reports the data version. `/docs` is the generated OpenAPI page.

## Results (`PYTHONPATH=src python -m goldapi`)

**Paging while the data changes.** A client walks every page of `region=East` (7,140 rows, 200 per page).
After page 3, the nightly refresh adds a day for 60 subscribers who sort early, in pages already read:

| Paging | Rows returned | Duplicates | Existing rows missed |
|---|---|---|---|
| offset | 7,200 | **55** | 0 |
| cursor | 7,140 | **0** | 0 |

Offsets count positions, and inserted rows shift everything after them, so the client re-reads rows it has
already seen. A cursor asks for "rows after this key", which is unaffected. Deletes would make offset paging
*skip* rows instead. That's a bug no test on static data catches, and the test suite checks both.

**ETag revalidation.** First request: 200, 55,835 bytes. Same request with its ETag: **304, 0 bytes**.
After a refresh bumps the data version: 200 again, with a new ETag. Clients never get stale data, and they
don't download it again when nothing has changed.

**Deep pages** (600,000 rows, median of 5):

| Page | Rows skipped | Offset | Cursor |
|---|---|---|---|
| 1 | 0 | 13.4 ms | 12.7 ms |
| 100 | 19,800 | 20.4 ms | 14.2 ms |
| 1,000 | 199,800 | 22.1 ms | 13.4 ms |
| 2,900 | 579,800 | 22.9 ms | 24.4 ms |

On DuckDB, deep offsets barely cost anything: a columnar engine skips rows cheaply, and the cursor was no
faster at the deepest page. So on this store the reason to use cursors is **correctness, not speed**. Row
stores that have to walk past skipped rows (Postgres with `OFFSET 500000`, say) usually show a much larger
gap, but I didn't measure that here.

## Run

```bash
pip install -r requirements.txt
PYTHONPATH=src python -m goldapi           # the measurements
PYTHONPATH=src python -m goldapi serve     # http://127.0.0.1:8000/docs
pytest -q
```
