"""Local store of Iberian aFRR balancing data, kept in the repository.

Layout: ``data/afrr/YYYY-MM.csv`` (one file per local Madrid month), one row
per 15-min ISP, timestamps in UTC. Columns, for each zone Z in ES/PT:

* ``Z_price_up/down``      aFRR balancing energy price, EUR/MWh (ENTSO-E 17.1.F,
                           businessType A96). ES: processType A16 (realised)
                           until 2025-06-16, A68 (local 15-min price) from
                           2025-06-17, when it joined PICASSO. PT: A16 only,
                           published until 2024-03-13 and again from
                           2025-11-17 (nothing in between).
* ``Z_offered_up/down``    aFRR energy offered by BSPs, MW (12.3.E ``quantity``).
* ``Z_activated_up/down``  aFRR energy activated, MW average over the ISP
                           (12.3.E ``secondaryQuantity``). Both from processType
                           A51; for ES from A67 (PICASSO) from 2025-06-03,
                           which wins where both exist.
* ``Z_band_up/down``       aFRR capacity (secondary-regulation band) contracted,
                           MW (17.1.B/C, A81 + B95, processType A51).
* ``Z_band_price_up/down`` price of that capacity, EUR/MW per hour (ENTSO-E
                           publishes it per settlement period; converted). Until
                           mid 2025 a single symmetric price, stored in both.

Hourly series (PT until mid 2026) are spread over their four quarter-hours.
The PICASSO cross-border price (A67, 4-second resolution) is not stored.
Not published for ES/PT: 17.1.E activated energy (rejected by the API).

No Streamlit dependency: used by the app (``afrr_tab``) and by
``scripts/update_prices.py``.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from balancing_common import ISP, LOCAL_TZ, MonthlyStore, by_direction, fetch_paged, fetch_windowed  # noqa: F401
from price_store import local_bounds_utc

logger = logging.getLogger(__name__)

STORE_DIR = Path(__file__).resolve().parent.parent / "data" / "afrr"
STORE_START = pd.Timestamp("2024-01-01")
ZONES = ("ES", "PT")
FIELDS = (
    "price_up", "price_down",
    "offered_up", "offered_down",
    "activated_up", "activated_down",
    "band_up", "band_down",
    "band_price_up", "band_price_down",
)
COLUMNS = [f"{z}_{f}" for z in ZONES for f in FIELDS]
# Offered/activated bids for the latest days can be filled in late.
REFRESH_DAYS = 14
# Local days without any PT aFRR energy price on ENTSO-E (first, last).
PT_PRICE_GAP = (pd.Timestamp("2024-03-14"), pd.Timestamp("2025-11-16"))
ES_PICASSO_START = pd.Timestamp("2025-06-17")

_AFRR = "A96"
_PRICE_TAG = "activation_Price.amount"
# Energy price series, oldest first: a later series wins where both exist.
_PRICE_PROCESSES = {"ES": ("A16", "A68"), "PT": ("A16",)}
# Offered/activated bid series, oldest first.
_BID_PROCESSES = {"ES": ("A51", "A67"), "PT": ("A51",)}


def _area(zone: str) -> str:
    from entsoe.mappings import lookup_area

    return lookup_area(zone).code


def _layer(frames) -> pd.DataFrame:
    """Combine same-shaped frames, later ones taking precedence per cell."""
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame()
    out = frames[0]
    for f in frames[1:]:
        out = f.combine_first(out)
    return out


def fetch_prices(raw_client, zone: str, start_utc, end_utc) -> pd.DataFrame:
    frames = []
    for process in _PRICE_PROCESSES[zone]:
        params = {"documentType": "A84", "processType": process, "controlArea_Domain": _area(zone)}
        if process == "A16":
            params["businessType"] = _AFRR
        df = fetch_paged(raw_client, params, [_PRICE_TAG], start_utc, end_utc,
                         business_type=_AFRR, expand_to=ISP)
        frames.append(by_direction(df, _PRICE_TAG, f"{zone}_price"))
    return _layer(frames)


def fetch_bids(raw_client, zone: str, start_utc, end_utc) -> pd.DataFrame:
    frames = []
    for process in _BID_PROCESSES[zone]:
        params = {"documentType": "A24", "processType": process, "area_Domain": _area(zone)}
        df = fetch_paged(raw_client, params, ["quantity", "secondaryQuantity"],
                         start_utc, end_utc, expand_to=ISP)
        frames.append(pd.concat([
            by_direction(df, "quantity", f"{zone}_offered"),
            by_direction(df, "secondaryQuantity", f"{zone}_activated"),
        ], axis=1))
    return _layer(frames)


def fetch_band(raw_client, zone: str, start_utc, end_utc) -> pd.DataFrame:
    params = {
        "documentType": "A81",
        "businessType": "B95",
        "processType": "A51",
        "controlArea_Domain": _area(zone),
        "type_MarketAgreement.Type": "A01",
    }
    tags = ["quantity", "procurement_Price.amount"]
    # Refused above 100 documents per request (PT 2024 sends ~12 a day).
    # Prices are published per MW per settlement period (a 15-min value is a
    # quarter of the hourly one): stored as EUR/MW/h.
    df = fetch_windowed(raw_client, params, tags, start_utc, end_utc, business_type="B95",
                        expand_to=ISP, per_hour=["procurement_Price.amount"])
    return pd.concat([
        by_direction(df, "quantity", f"{zone}_band"),
        by_direction(df, "procurement_Price.amount", f"{zone}_band_price"),
    ], axis=1)


def fetch_entsoe(api_key: str, start, end, zones=ZONES, workers: int = 4) -> pd.DataFrame:
    """All store columns for local days [start, end], UTC index."""
    from entsoe import EntsoeRawClient

    start_utc, end_utc = local_bounds_utc(start, end)
    client = EntsoeRawClient(api_key=api_key, timeout=120)
    jobs = [(fn, z) for z in zones for fn in (fetch_prices, fetch_bids, fetch_band)]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda j: j[0](client, j[1], start_utc, end_utc), jobs))
    results = [r for r in results if len(r)]
    if not results:
        return _store.empty_frame()
    df = pd.concat(results, axis=1).sort_index().reindex(columns=COLUMNS).astype(float)
    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
    df.index.name = "datetime_utc"
    return df


_store = MonthlyStore(STORE_DIR, COLUMNS, STORE_START, fetch_entsoe, label="aFRR",
                      refresh_days=REFRESH_DAYS)
coverage_end = _store.coverage_end
read_range = _store.read_range
save = _store.save
update = _store.update
