"""Shared pieces of the ENTSO-E balancing stores (``mfrr_store``, ``afrr_store``).

* ``parse_points`` / ``fetch_paged``: read ENTSO-E balancing documents
  correctly. entsoe-py 0.8 reads only the first ``<Period>`` of each
  TimeSeries and ignores curveType A03 (a point holds until the next
  position), and the API cuts long answers short while ignoring ``offset``.
* ``MonthlyStore``: the ``data/<name>/YYYY-MM.csv`` layout (one file per local
  Madrid month, one row per 15-min ISP, UTC timestamps), with read, save and
  incremental update.

No Streamlit dependency.
"""

from __future__ import annotations

import io
import logging
import time
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd

from price_store import _atomic_write_csv, complete_days_only, local_bounds_utc

logger = logging.getLogger(__name__)

LOCAL_TZ = "Europe/Madrid"
ISP = pd.Timedelta(minutes=15)

# flowDirection: A01 up, A02 down, A03 both directions (one symmetric value).
_DIRECTIONS = {"A01": ("Up",), "A02": ("Down",), "A03": ("Up", "Down")}


# --------------------------------------------------------------------------- #
# Parsing and fetching
# --------------------------------------------------------------------------- #

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el, name):
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _text(el, name):
    c = _child(el, name)
    return c.text.strip() if c is not None and c.text else None


def _documents(content):
    """XML documents in an answer: ENTSO-E zips some of them (e.g. A81)."""
    raw = content.encode("utf-8") if isinstance(content, str) else content
    if raw[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            return [z.read(n) for n in z.namelist()]
    return [raw]


def parse_points(content, value_tags, business_type: str | None = None,
                 expand_to: pd.Timedelta | None = None, per_hour=()):
    """Parse an ENTSO-E balancing answer into long rows.

    Returns (DataFrame[ts, direction, *value_tags], covered_until), where
    ``covered_until`` is the latest Period end (UTC) in the answer. With
    ``expand_to``, points of a coarser resolution (e.g. hourly) are repeated
    over each sub-interval, which is right for prices and MW levels.
    Tags in ``per_hour`` are amounts per settlement period (e.g. A81
    procurement prices, EUR/MW per period) and are converted to per hour.
    """
    value_tags = list(value_tags)
    rows, covered_until = [], None
    for doc in _documents(content):
        root = ET.fromstring(doc)
        for ts in (e for e in root if _local(e.tag) == "TimeSeries"):
            if business_type and _text(ts, "businessType") != business_type:
                continue
            directions = _DIRECTIONS.get(_text(ts, "flowDirection.direction"))
            if not directions:
                continue
            a03 = _text(ts, "curveType") == "A03"
            for period in (e for e in ts if _local(e.tag) == "Period"):
                interval = _child(period, "timeInterval")
                p_start = pd.Timestamp(_text(interval, "start"))
                p_end = pd.Timestamp(_text(interval, "end"))
                step = pd.Timedelta(_text(period, "resolution"))
                covered_until = p_end if covered_until is None else max(covered_until, p_end)
                points = {}
                for pt in (e for e in period if _local(e.tag) == "Point"):
                    vals = {t: _text(pt, t) for t in value_tags}
                    if any(v is not None for v in vals.values()):
                        points[int(_text(pt, "position"))] = {
                            t: float(v) if v is not None else float("nan") for t, v in vals.items()
                        }
                if not points:
                    continue
                n = int((p_end - p_start) / step)
                frame = pd.DataFrame.from_dict(points, orient="index").sort_index()
                for t in per_hour:
                    frame[t] = frame[t] * (pd.Timedelta(hours=1) / step)
                if a03:
                    frame = frame.reindex(range(1, n + 1)).ffill().dropna(how="all")
                offsets = (frame.index.to_numpy() - 1) * step
                if expand_to is not None and step > expand_to:
                    k = int(step / expand_to)
                    offsets = offsets.repeat(k) + np.tile(np.arange(k), len(frame)) * expand_to
                    frame = frame.loc[frame.index.repeat(k)]
                ts_index = pd.DatetimeIndex(p_start + pd.to_timedelta(offsets))
                for d in directions:
                    part = frame.reset_index(drop=True)
                    part.insert(0, "direction", d)
                    part.insert(0, "ts", ts_index)
                    rows.append(part)
    cols = ["ts", "direction", *value_tags]
    df = pd.concat(rows, ignore_index=True).reindex(columns=cols) if rows else pd.DataFrame(columns=cols)
    return df, covered_until


def request_with_retry(raw_client, params, start, end, attempts: int = 4):
    """ENTSO-E answers 5xx (e.g. 599) now and then: retry with a pause."""
    import requests

    for attempt in range(attempts):
        try:
            return raw_client._base_request(params=params, start=start, end=end)
        except requests.HTTPError as e:
            status = e.response.status_code if e.response is not None else 0
            if status < 500 or attempt == attempts - 1:
                raise
            time.sleep(10 * (attempt + 1))


def _empty_long(value_tags) -> pd.DataFrame:
    return pd.DataFrame(columns=["direction", *value_tags],
                        index=pd.DatetimeIndex([], tz="UTC", name="ts"))


def fetch_paged(raw_client, params, value_tags, start_utc, end_utc,
                business_type: str | None = None, expand_to: pd.Timedelta | None = None,
                per_hour=()):
    """Request [start_utc, end_utc). ENTSO-E cuts long answers short (about
    100 TimeSeries) and ignores ``offset`` here, so resume from the end of the
    last Period returned until the window is covered.

    Returns a DataFrame indexed by UTC timestamp with ``direction`` and one
    column per value tag (empty if nothing is published)."""
    from entsoe.exceptions import NoMatchingDataError

    value_tags = list(value_tags)
    parts, cursor = [], start_utc
    while cursor < end_utc:
        try:
            resp = request_with_retry(raw_client, params, cursor, end_utc)
        except NoMatchingDataError:
            break
        df, covered_until = parse_points(resp.content, value_tags, business_type, expand_to, per_hour)
        if covered_until is None or covered_until <= cursor:
            break
        parts.append(df)
        cursor = covered_until
    if not parts:
        return _empty_long(value_tags)
    df = pd.concat(parts).set_index("ts")
    df.index = pd.DatetimeIndex(df.index).tz_convert("UTC")
    return df.loc[(df.index >= start_utc) & (df.index < end_utc)]


def _too_many_instances(err) -> bool:
    resp = getattr(err, "response", None)
    return (resp is not None and resp.status_code == 400
            and "exceeds the allowed maximum" in (resp.text or ""))


def fetch_windowed(raw_client, params, value_tags, start_utc, end_utc, window=pd.Timedelta(days=7),
                   business_type: str | None = None, expand_to: pd.Timedelta | None = None,
                   per_hour=()):
    """``fetch_paged`` over windows of at most ``window``. Some documents
    (e.g. A81 contracted reserves) are refused with HTTP 400 when a request
    spans more than 100 of them; such a window is split in half and retried."""
    import requests

    def run(s, e):
        try:
            return [fetch_paged(raw_client, params, value_tags, s, e, business_type, expand_to, per_hour)]
        except requests.HTTPError as err:
            if not _too_many_instances(err) or e - s <= pd.Timedelta(hours=1):
                raise
            mid = s + ((e - s) / 2).floor("h")
            return run(s, mid) + run(mid, e)

    parts, cursor = [], start_utc
    while cursor < end_utc:
        nxt = min(end_utc, cursor + window)
        parts += run(cursor, nxt)
        cursor = nxt
    parts = [p for p in parts if not p.empty]
    if not parts:
        return _empty_long(value_tags)
    return pd.concat(parts)


def by_direction(df: pd.DataFrame, tag: str, prefix: str) -> pd.DataFrame:
    """Long rows -> ``{prefix}_up`` / ``{prefix}_down`` columns (last value wins
    when an ISP appears twice, e.g. around a series relabelling)."""
    if df.empty or tag not in df:
        return pd.DataFrame(columns=[f"{prefix}_up", f"{prefix}_down"], dtype=float)
    wide = (df.reset_index().dropna(subset=[tag])
            .pivot_table(index="ts", columns="direction", values=tag, aggfunc="last"))
    return pd.DataFrame({
        f"{prefix}_up": wide.get("Up"),
        f"{prefix}_down": wide.get("Down"),
    }, index=wide.index, dtype=float)


# --------------------------------------------------------------------------- #
# Monthly CSV store
# --------------------------------------------------------------------------- #

@lru_cache(maxsize=128)
def _read_csv_cached(path: str, mtime: float) -> pd.DataFrame:
    df = pd.read_csv(path)
    df.index = pd.to_datetime(df.pop("datetime_utc"), utc=True)
    df.index.name = "datetime_utc"
    return df


class MonthlyStore:
    """``directory/YYYY-MM.csv`` files (local Madrid months), UTC index.

    ``fetch(api_key, start, end)`` returns the store columns for local days
    [start, end]. ``update`` fetches what is missing plus the last
    ``refresh_days`` stored days again (ENTSO-E fills some data in late).
    """

    def __init__(self, directory: Path, columns, start, fetch: Callable,
                 label: str, refresh_days: int = 14):
        self.directory = Path(directory)
        self.columns = list(columns)
        self.start = pd.Timestamp(start)
        self.fetch = fetch
        self.label = label
        self.refresh_days = refresh_days

    def _month_file(self, period: pd.Period) -> Path:
        return self.directory / f"{period.strftime('%Y-%m')}.csv"

    def _read_file(self, path: Path) -> pd.DataFrame:
        return _read_csv_cached(str(path), path.stat().st_mtime).reindex(columns=self.columns).copy()

    def empty_frame(self) -> pd.DataFrame:
        return pd.DataFrame(columns=self.columns, index=pd.DatetimeIndex([], tz="UTC", name="datetime_utc"),
                            dtype=float)

    def coverage_end(self) -> pd.Timestamp | None:
        """Last local day held in the store (normalized Timestamp), or None."""
        files = sorted(self.directory.glob("*.csv"))
        if not files:
            return None
        df = self._read_file(files[-1])
        if df.empty:
            return None
        return df.index.max().tz_convert(LOCAL_TZ).tz_localize(None).normalize()

    def read_range(self, start, end) -> pd.DataFrame:
        """Stored rows for local days [start, end], UTC index, all columns."""
        start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
        frames = [
            self._read_file(self._month_file(p))
            for p in pd.period_range(start, end, freq="M")
            if self._month_file(p).exists()
        ]
        if not frames:
            return self.empty_frame()
        df = pd.concat(frames).sort_index()
        start_utc, end_utc = local_bounds_utc(start, end)
        return df.loc[(df.index >= start_utc) & (df.index < end_utc)]

    def save(self, df: pd.DataFrame) -> int:
        """Merge rows into the monthly files (complete local days only)."""
        df = complete_days_only(df.dropna(how="all"))
        if df.empty:
            return 0
        store_start_utc, _ = local_bounds_utc(self.start, self.start)
        df = df.loc[df.index >= store_start_utc]
        months = df.index.tz_convert(LOCAL_TZ).tz_localize(None).to_period("M")
        self.directory.mkdir(parents=True, exist_ok=True)
        written = 0
        for period, chunk in df.groupby(months):
            path = self._month_file(period)
            if path.exists():
                chunk = pd.concat([self._read_file(path), chunk])
                chunk = chunk[~chunk.index.duplicated(keep="last")]
            chunk = chunk.sort_index().reindex(columns=self.columns)
            _atomic_write_csv(chunk, path)
            written += len(chunk)
        return written

    def update(self, api_key: str, until=None, log=logger.info,
               months_in_parallel: int = 3) -> pd.Timestamp | None:
        """Fetch everything missing up to ``until`` (default: yesterday), plus
        the last ``refresh_days`` stored days again, a few months at a time.
        Returns the new coverage end."""
        today = pd.Timestamp.now(tz=LOCAL_TZ).tz_localize(None).normalize()
        until = pd.Timestamp(until).normalize() if until is not None else today - pd.Timedelta(days=1)

        cov = self.coverage_end()
        if cov is None:
            start = self.start
        else:
            start = max(self.start, cov - pd.Timedelta(days=self.refresh_days - 1))
        chunks = []
        while start <= until:
            chunk_end = min(until, start + pd.offsets.MonthEnd(0))
            chunks.append((start, chunk_end))
            start = chunk_end + pd.Timedelta(days=1)

        for i in range(0, len(chunks), months_in_parallel):
            batch = chunks[i:i + months_in_parallel]
            with ThreadPoolExecutor(max_workers=len(batch)) as pool:
                frames = list(pool.map(lambda c: self.fetch(api_key, *c), batch))
            for (s, e), df in zip(batch, frames):
                n = self.save(df)
                log(f"{self.label} {s:%Y-%m-%d}..{e:%Y-%m-%d}: {n} rows in month file")
                if n == 0:
                    log(f"No {self.label} data returned; stopping so the store keeps no gaps.")
                    return self.coverage_end()
        return self.coverage_end()
