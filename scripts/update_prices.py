"""Fill / refresh the local price store (data/prices/) from ENTSO-E.

Fetches every local day missing since the last stored day (or since
2024-01-01 if the store is empty) up to tomorrow, and writes monthly CSVs.

Usage:
    python scripts/update_prices.py            # up to tomorrow
    python scripts/update_prices.py --until 2025-06-30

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
    args = parser.parse_args()

    before = price_store.coverage_end()
    print(f"Store covers up to: {before.date() if before is not None else 'nothing'}")
    after = price_store.update(_api_key(), until=args.until, log=print)
    print(f"Store now covers up to: {after.date() if after is not None else 'nothing'}")


if __name__ == "__main__":
    main()
