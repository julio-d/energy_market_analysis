"""Local store of Iberian day-ahead prices, kept in the repository.

Layout: ``data/prices/YYYY-MM.csv`` (one file per local Madrid month) with
columns ``datetime_utc, ES, PT`` in EUR/MWh, one row per market interval
(60-min until the SDAC switch in Oct 2025, 15-min afterwards).

Timestamps are stored in UTC so DST changes are unambiguous. Only complete
local days are written, so the newest stored timestamp tells how far the
store reaches.

This module has no Streamlit dependency: it is used both by the app
(``data_loader``) and by ``scripts/update_prices.py``.
"""

from __future__ import annotations

import logging
import os
import tempfile
from functools import lru_cache
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)

STORE_DIR = Path(__file__).resolve().parent.parent / "data" / "prices"
STORE_START = pd.Timestamp("2024-01-01")
LOCAL_TZ = "Europe/Madrid"
ZONES = ("ES", "PT")
COUNTRY_ZONE = {"Spain": "ES", "Portugal": "PT"}


# --------------------------------------------------------------------------- #
# Reading
# --------------------------------------------------------------------------- #

def _month_file(period: pd.Period) -> Path:
    return STORE_DIR / f"{period.strftime('%Y-%m')}.csv"


@lru_cache(maxsize=128)
def _read_file_cached(path: str, mtime: float) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.index = pd.to_datetime(df.pop("datetime_utc"), utc=True)
    df.index.name = "datetime_utc"
    return df


def _read_file(path: Path) -> pd.DataFrame:
    # mtime is part of the cache key, so a rewritten file is read again.
    return _read_file_cached(str(path), path.stat().st_mtime).copy()


def coverage_end() -> pd.Timestamp | None:
    """Last local day held in the store (normalized Timestamp), or None."""
    files = sorted(STORE_DIR.glob("*.csv"))
    if not files:
        return None
    df = _read_file(files[-1])
    if df.empty:
        return None
    return df.index.max().tz_convert(LOCAL_TZ).tz_localize(None).normalize()


def local_bounds_utc(start, end):
    """UTC bounds for local days [start, end] (end inclusive)."""
    start_utc = pd.Timestamp(start).normalize().tz_localize(LOCAL_TZ).tz_convert("UTC")
    end_utc = (
        (pd.Timestamp(end).normalize() + pd.Timedelta(days=1))
        .tz_localize(LOCAL_TZ)
        .tz_convert("UTC")
    )
    return start_utc, end_utc


def read_range(start, end) -> pd.DataFrame:
    """Stored prices for local days [start, end], UTC index, columns ES/PT."""
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    frames = []
    for period in pd.period_range(start, end, freq="M"):
        path = _month_file(period)
        if path.exists():
            frames.append(_read_file(path))
    if not frames:
        return pd.DataFrame(columns=list(ZONES), index=pd.DatetimeIndex([], tz="UTC"))
    df = pd.concat(frames).sort_index()
    start_utc, end_utc = local_bounds_utc(start, end)
    return df.loc[(df.index >= start_utc) & (df.index < end_utc)]


# --------------------------------------------------------------------------- #
# Fetching from ENTSO-E
# --------------------------------------------------------------------------- #

def fetch_entsoe(api_key: str, start, end, zones=ZONES) -> pd.DataFrame:
    """Fetch day-ahead prices for local days [start, end] for each zone.

    Returns a UTC-indexed DataFrame with one column per zone. Raises if
    ENTSO-E fails or returns nothing for any zone.
    """
    from entsoe import EntsoePandasClient

    start_utc, end_utc = local_bounds_utc(start, end)
    client = EntsoePandasClient(api_key=api_key)
    cols = {}
    for zone in zones:
        series = client.query_day_ahead_prices(
            zone, start=start_utc.tz_convert(LOCAL_TZ), end=end_utc.tz_convert(LOCAL_TZ)
        )
        if series is None or len(series) == 0:
            raise RuntimeError(f"ENTSO-E returned no data for {zone}")
        series = series.tz_convert("UTC")
        series = series[~series.index.duplicated(keep="first")]
        cols[zone] = series
    df = pd.DataFrame(cols).sort_index()
    df.index.name = "datetime_utc"
    return df.loc[(df.index >= start_utc) & (df.index < end_utc)]


def complete_days_only(df: pd.DataFrame) -> pd.DataFrame:
    """Drop a trailing local day that does not reach its last hour (23:xx)."""
    if df.empty:
        return df
    local = df.index.tz_convert(LOCAL_TZ)
    last = local.max()
    if last.hour < 23:
        df = df.loc[local < last.normalize()]
    return df


# --------------------------------------------------------------------------- #
# Writing
# --------------------------------------------------------------------------- #

def _atomic_write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    os.close(fd)
    try:
        out = df.copy()
        out.index = out.index.strftime("%Y-%m-%dT%H:%MZ")
        out.to_csv(tmp, index_label="datetime_utc", float_format="%.2f", lineterminator="\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def save(df: pd.DataFrame) -> int:
    """Merge prices (UTC index, ES/PT columns) into the monthly files.

    Only complete local days on or after STORE_START are written. Returns the
    number of rows written.
    """
    df = complete_days_only(df.dropna(how="all"))
    if df.empty:
        return 0
    store_start_utc, _ = local_bounds_utc(STORE_START, STORE_START)
    df = df.loc[df.index >= store_start_utc]
    if df.empty:
        return 0

    months = df.index.tz_convert(LOCAL_TZ).tz_localize(None).to_period("M")
    written = 0
    for period, chunk in df.groupby(months):
        path = _month_file(period)
        if path.exists():
            chunk = pd.concat([_read_file(path), chunk])
            chunk = chunk[~chunk.index.duplicated(keep="last")]
        chunk = chunk.sort_index()[list(ZONES)]
        _atomic_write_csv(chunk, path)
        written += len(chunk)
    return written


def update(api_key: str, until=None, log=logger.info) -> pd.Timestamp | None:
    """Fetch everything missing from the store up to ``until`` (default:
    tomorrow, whose prices are published around 13:00 CET), month by month.

    Returns the new coverage end.
    """
    from entsoe.exceptions import NoMatchingDataError

    today = pd.Timestamp.now(tz=LOCAL_TZ).tz_localize(None).normalize()
    until = pd.Timestamp(until).normalize() if until is not None else today + pd.Timedelta(days=1)

    cov = coverage_end()
    start = cov + pd.Timedelta(days=1) if cov is not None else STORE_START
    while start <= until:
        chunk_end = min(until, start + pd.offsets.MonthEnd(0))
        try:
            df = fetch_entsoe(api_key, start, chunk_end)
        except NoMatchingDataError:
            log(f"No data yet for {start:%Y-%m-%d}..{chunk_end:%Y-%m-%d}; stopping.")
            break
        n = save(df)
        log(f"{start:%Y-%m-%d}..{chunk_end:%Y-%m-%d}: {n} rows in month file")
        new_cov = coverage_end()
        if new_cov is None or new_cov < chunk_end:
            break  # last day not complete yet
        start = chunk_end + pd.Timedelta(days=1)
    return coverage_end()
