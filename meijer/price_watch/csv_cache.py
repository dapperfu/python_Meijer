"""
Append-only CSV price log.

Plain text so other programs can parse it. No database, no Meijer API.
"""

from __future__ import annotations

import csv
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Sequence, TextIO, Union

CSV_FIELDS: Sequence[str] = (
    "observed_at",
    "upc",
    "title",
    "price",
    "store_id",
    "query",
    "source",
    "rank",
)

PathLike = Union[str, Path]


def get_data_dir() -> Path:
    """Return the OS-appropriate Meijer data directory."""
    if os.name == "nt":
        root = os.environ.get("LOCALAPPDATA")
        base = Path(root) if root else Path.home() / "AppData" / "Local"
        return base / "Meijer"
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        return Path(xdg) / "meijer"
    return Path.home() / ".local" / "share" / "meijer"


def get_price_log_path() -> Path:
    """Return the default XDG/AppData path for the legacy price CSV log."""
    return get_data_dir() / "prices.csv"


def get_category_csv_path(category: str) -> Path:
    """Return the CSV log path for a named watchlist category (one CSV per TOML)."""
    from .watchlist import safe_category_name

    name = safe_category_name(category)
    return get_data_dir() / "watch" / f"{name}.csv"


def parse_observed_at(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp from the log."""
    text = (value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_price(value: str) -> Optional[float]:
    """Parse a price cell; empty or invalid values are skipped."""
    text = (value or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def now_iso() -> str:
    """Current local time in ISO-8601 with offset."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_rows(source: Union[PathLike, TextIO]) -> Iterator[Dict[str, str]]:
    """Yield CSV rows as dicts. Accepts a path or an open text stream."""
    if hasattr(source, "read"):
        reader = csv.DictReader(source)  # type: ignore[arg-type]
        for row in reader:
            yield {field: (row.get(field) or "").strip() for field in CSV_FIELDS}
        return

    path = Path(source)
    if not path.exists() or path.stat().st_size == 0:
        return
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            yield {field: (row.get(field) or "").strip() for field in CSV_FIELDS}


def append_rows(path: PathLike, rows: Iterable[Dict[str, str]]) -> int:
    """
    Append observation rows to the CSV log, writing a header if the file is new.

    Returns
    -------
    int
        Number of rows written.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    materialized = [dict(row) for row in rows]
    if not materialized:
        return 0

    write_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(CSV_FIELDS), extrasaction="ignore"
        )
        if write_header:
            writer.writeheader()
        for row in materialized:
            writer.writerow({field: row.get(field, "") for field in CSV_FIELDS})
    return len(materialized)


def last_observed(
    rows: Iterable[Dict[str, str]],
    *,
    upc: str = "",
    query: str = "",
    store_id: str = "",
    source: str = "",
) -> Optional[datetime]:
    """Return the most recent observation time matching the given identity."""
    latest: Optional[datetime] = None
    for row in rows:
        if upc and row.get("upc") != upc:
            continue
        if query and row.get("query") != query:
            continue
        if store_id and row.get("store_id") != store_id:
            continue
        if source and row.get("source") != source:
            continue
        observed = parse_observed_at(row.get("observed_at", ""))
        if observed is None:
            continue
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=timezone.utc)
        if latest is None or observed > latest:
            latest = observed
    return latest


def is_recent(
    when: Optional[datetime],
    *,
    min_interval: timedelta,
    now: Optional[datetime] = None,
) -> bool:
    """True if ``when`` is within ``min_interval`` of now."""
    if when is None:
        return False
    current = now or datetime.now().astimezone()
    if when.tzinfo is None:
        when = when.replace(tzinfo=current.tzinfo)
    return current - when < min_interval


def observation_row(
    *,
    upc: str = "",
    title: str = "",
    price: Optional[float] = None,
    store_id: str = "",
    query: str = "",
    source: str = "",
    rank: Optional[int] = None,
    observed_at: Optional[str] = None,
) -> Dict[str, str]:
    """Build one log row with the canonical field set."""
    return {
        "observed_at": observed_at or now_iso(),
        "upc": upc,
        "title": title,
        "price": "" if price is None else f"{price:.2f}",
        "store_id": store_id,
        "query": query,
        "source": source,
        "rank": "" if rank is None else str(rank),
    }
