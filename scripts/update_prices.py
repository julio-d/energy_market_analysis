"""Fill / refresh the local stores (data/prices/, data/mfrr/, data/afrr/) from ENTSO-E.

Day-ahead prices: every local day missing since the last stored day (or
since 2024-01-01 if the store is empty) up to tomorrow.
mFRR (MARI price + offered bids, ES/PT): every missing local day since
2024-03-01 up to yesterday.
aFRR (energy prices, offered/activated bids, capacity band, ES/PT): every
missing local day since 2024-01-01 up to yesterday.

Usage:
    python scripts/update_prices.py            # all stores
    python scripts/update_prices.py --until 2025-06-30
    python scripts/update_prices.py --only prices   # or: --only mfrr / --only afrr

The API key comes from the ENTSOE_API_KEY environment variable, or from
.streamlit/secrets.toml when run locally.
"""

import argparse
import os
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import afrr_store  # noqa: E402
import mfrr_store  # noqa: E402
import price_store  # noqa: E402


def _api_key() -> str:
    key = os.environ.get("ENTSOE_API_KEY")
    if key:
        return key
    secrets = ROOT / ".streamlit" / "secrets.toml"
    if secrets.exists():
        key = tomllib.loads(secrets.read_text(encoding="utf-8")).get("ENTSOE_API_KEY")
        if key:
            return key
    sys.exit("ENTSOE_API_KEY not set (env var or .streamlit/secrets.toml)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--until", help="last local day to fetch (YYYY-MM-DD)")
    parser.add_argument("--only", choices=["prices", "mfrr", "afrr"], help="update a single store")
    args = parser.parse_args()
    key = _api_key()

    stores = {"prices": price_store, "mfrr": mfrr_store, "afrr": afrr_store}
    for name, store in stores.items():
        if args.only and args.only != name:
            continue
        before = store.coverage_end()
        print(f"[{name}] store covers up to: {before.date() if before is not None else 'nothing'}")
        try:
            after = store.update(key, until=args.until, log=print)
        except Exception as e:  # ENTSO-E errors echo the URL with the key
            sys.exit(f"[{name}] update failed: {type(e).__name__}: {str(e).replace(key, '***')}")
        print(f"[{name}] store now covers up to: {after.date() if after is not None else 'nothing'}")


if __name__ == "__main__":
    main()
