"""python -m goldapi            report
   python -m goldapi serve      run the API on :8000 (docs at /docs)"""
import sys

import pandas as pd

from goldapi.experiments import deep_page_latency, etag_caching, paging_under_change


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        import uvicorn

        from goldapi.app import create_app
        from goldapi.store import Gold
        g = Gold()
        g.load()
        uvicorn.run(create_app(g), host="127.0.0.1", port=8000)
        return
    print("== walking every page of region=East (200 a page) while a refresh adds rows after page 3")
    print(pd.DataFrame(paging_under_change()).to_string(index=False))
    print("\n== ETag revalidation", etag_caching())
    rows, total = deep_page_latency()
    print(f"\n== page latency through the API, {total:,} rows, median of 5 (ms)")
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
