"""Local store of Iberian mFRR balancing data, kept in the repository.

Layout: ``data/mfrr/YYYY-MM.csv`` (one file per local Madrid month), one row
per 15-min ISP, timestamps in UTC. Columns, for each zone Z in ES/PT:

* ``Z_price``         mFRR balancing energy price, EUR/MWh. ENTSO-E 17.1.F,
                      processType A60 (scheduled activation, i.e. the MARI
                      cross-border marginal price for the zone). ENTSO-E
                      publishes the same value for Up and Down, so it is
                      stored once.
* ``Z_offered_up``    mFRR upward energy offered by BSPs, MW. ENTSO-E 12.3.E
* ``Z_offered_down``  mFRR downward energy offered, MW.   (A24, processType A47)

What ENTSO-E does NOT give for ES/PT (checked 2026-12): the activated mFRR
volumes (the "Activated" column of 12.3.E is always empty and 17.1.E is
rejected by the API) and any mFRR capacity market (none exists).

PT joined MARI in March 2024 and ES in December 2024: earlier rows have no
price. Only complete local days are written.

No Streamlit dependency: used by the app (``mfrr_tab``) and by
``scripts/update_prices.py``.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from balancing_common import LOCAL_TZ, MonthlyStore, by_direction, fetch_paged
from price_store import local_bounds_utc

logger = logging.getLogger(__name__)

STORE_DIR = Path(__file__).resolve().parent.parent / "data" / "mfrr"
STORE_START = pd.Timestamp("2024-03-01")
ZONES = ("ES", "PT")
FIELDS = ("price", "offered_up", "offered_down")
COLUMNS = [f"{z}_{f}" for z in ZONES for f in FIELDS]
MARI_START = {"PT": pd.Timestamp("2024-03-01"), "ES": pd.Timestamp("2024-12-01")}
# Offered bids for recent days are first published as 0 MW in both
# directions and filled in later, so each update fetches these days again.
REFRESH_DAYS = 14

_MFRR_BUSINESS_TYPE = "A97"


# --------------------------------------------------------------------------- #
# Fetching from ENTSO-E
# --------------------------------------------------------------------------- #

def fetch_prices(raw_client, zone: str, start_utc, end_utc) -> pd.Series:
    """MARI mFRR price (A60) per ISP, UTC index. Empty if none published."""
    from entsoe.mappings import lookup_area

    params = {
        "documentType": "A84",
        "processType": "A60",
        "controlArea_Domain": lookup_area(zone).code,
    }
    tag = "activation_Price.amount"
    df = fetch_paged(raw_client, params, [tag], start_utc, end_utc, business_type=_MFRR_BUSINESS_TYPE)
    # Up and Down carry the same MARI price; around a relabelling of the
    # series (e.g. 2026-11-11) one ISP can appear twice: keep the last.
    s = df[tag].astype(float).groupby(level=0).last()
    return s.rename(f"{zone}_price")


def fetch_offered(raw_client, zone: str, start_utc, end_utc) -> pd.DataFrame:
    """Offered mFRR energy bids (A24/A47) per ISP and direction, MW."""
    from entsoe.mappings import lookup_area

    params = {
        "documentType": "A24",
        "processType": "A47",
        "area_Domain": lookup_area(zone).code,
    }
    df = fetch_paged(raw_client, params, ["quantity"], start_utc, end_utc)
    return by_direction(df, "quantity", f"{zone}_offered")


def fetch_entsoe(api_key: str, start, end, zones=ZONES, workers: int = 4) -> pd.DataFrame:
    """All store columns for local days [start, end], UTC index."""
    from entsoe import EntsoeRawClient

    start_utc, end_utc = local_bounds_utc(start, end)
    client = EntsoeRawClient(api_key=api_key, timeout=120)
    jobs = [(fn, z) for z in zones for fn in (fetch_prices, fetch_offered)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda j: j[0](client, j[1], start_utc, end_utc), jobs))
    results = [r for r in results if len(r)]
    if not results:
        return _store.empty_frame()
    df = pd.concat(results, axis=1).sort_index().reindex(columns=COLUMNS)
    df.index.name = "datetime_utc"
    return df


# --------------------------------------------------------------------------- #
# Store
# --------------------------------------------------------------------------- #

_store = MonthlyStore(STORE_DIR, COLUMNS, STORE_START, fetch_entsoe, label="mFRR",
                      refresh_days=REFRESH_DAYS)
coverage_end = _store.coverage_end
read_range = _store.read_range
save = _store.save
update = _store.update
