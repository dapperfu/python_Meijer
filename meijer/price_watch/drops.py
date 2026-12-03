#!/usr/bin/env python3
"""
Report price drops from a Meijer CSV price log.

Does one thing: read observations, write drops. No network, no database.

    meijer watch snapshot sales
    meijer-drops sales
    meijer-drops prices.csv | column -t -s,
    meijer-drops -d 0.50 < prices.csv

Exit status: 0 if any drops, 1 if none, 2 on error (grep-like).
"""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, TextIO, Tuple

from .csv_cache import (
    get_category_csv_path,
    get_price_log_path,
    parse_observed_at,
    parse_price,
    read_rows,
)

DROP_FIELDS: Sequence[str] = (
    "upc",
    "title",
    "store_id",
    "query",
    "old_price",
    "new_price",
    "drop",
    "old_at",
    "new_at",
)


def _observed_sort_key(row: Dict[str, str]) -> datetime:
    dt = parse_observed_at(row.get("observed_at", ""))
    if dt is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _identity(row: Dict[str, str]) -> Tuple[str, str, str]:
    upc = row.get("upc") or ""
    store = row.get("store_id") or ""
    if upc:
        return ("upc", upc, store)
    title = row.get("title") or ""
    query = row.get("query") or ""
    return ("title", f"{query}|{title}", store)


def find_drops(
    rows: Iterable[Dict[str, str]],
    *,
    min_drop: float = 0.01,
    latest_only: bool = True,
    store_id: str = "",
    upc: str = "",
) -> List[Dict[str, str]]:
    """
    Compare consecutive priced observations per item and return drops.

    Parameters
    ----------
    rows
        CSV log rows.
    min_drop
        Minimum price decrease to report.
    latest_only
        If True, only the most recent drop per item (weekly check).
        If False, every consecutive drop in the log.
    store_id, upc
        Optional filters.
    """
    grouped: Dict[Tuple[str, str, str], List[Dict[str, str]]] = {}
    for row in rows:
        if store_id and row.get("store_id") != store_id:
            continue
        if upc and row.get("upc") != upc:
            continue
        if parse_price(row.get("price", "")) is None:
            continue
        grouped.setdefault(_identity(row), []).append(row)

    drops: List[Dict[str, str]] = []
    for _key, history in grouped.items():
        history.sort(key=_observed_sort_key)
        item_drops: List[Dict[str, str]] = []
        for previous, current in zip(history, history[1:]):
            old_price = parse_price(previous.get("price", ""))
            new_price = parse_price(current.get("price", ""))
            if old_price is None or new_price is None:
                continue
            delta = old_price - new_price
            if delta < min_drop:
                continue
            item_drops.append(
                {
                    "upc": current.get("upc") or previous.get("upc") or "",
                    "title": current.get("title") or previous.get("title") or "",
                    "store_id": current.get("store_id")
                    or previous.get("store_id")
                    or "",
                    "query": current.get("query") or previous.get("query") or "",
                    "old_price": f"{old_price:.2f}",
                    "new_price": f"{new_price:.2f}",
                    "drop": f"{delta:.2f}",
                    "old_at": previous.get("observed_at") or "",
                    "new_at": current.get("observed_at") or "",
                }
            )
        if latest_only and item_drops:
            drops.append(item_drops[-1])
        else:
            drops.extend(item_drops)
    drops.sort(key=lambda d: (d["upc"], d["title"], d["new_at"]))
    return drops


def write_drops(drops: Sequence[Dict[str, str]], dest: TextIO) -> None:
    """Write drop rows as CSV. Prints nothing when ``drops`` is empty."""
    if not drops:
        return
    writer = csv.DictWriter(dest, fieldnames=list(DROP_FIELDS), extrasaction="ignore")
    writer.writeheader()
    for row in drops:
        writer.writerow(row)


def _open_input(path: Optional[str]) -> Tuple[Iterable[Dict[str, str]], Optional[TextIO]]:
    if path in (None, ""):
        sales = get_category_csv_path("sales")
        default = sales if sales.exists() else get_price_log_path()
        return read_rows(default), None
    if path == "-":
        return read_rows(sys.stdin), None
    candidate = Path(path)
    if candidate.exists():
        handle = open(candidate, "r", encoding="utf-8", newline="")
        return read_rows(handle), handle
    # Bare category name: sales -> ~/.local/share/meijer/watch/sales.csv
    try:
        from .watchlist import safe_category_name

        csv_path = get_category_csv_path(safe_category_name(path))
    except ValueError:
        csv_path = Path(path)
    handle = open(csv_path, "r", encoding="utf-8", newline="")
    return read_rows(handle), handle


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="meijer-drops",
        description="Print price drops from a CSV price log. No network.",
    )
    parser.add_argument(
        "file",
        nargs="?",
        help="Price CSV, category name (sales), or - for stdin. "
        "Default: watch/sales.csv if present, else prices.csv.",
    )
    parser.add_argument(
        "-a",
        "--all",
        action="store_true",
        help="Report every historical drop, not only the latest per item",
    )
    parser.add_argument(
        "-d",
        "--min",
        type=float,
        default=0.01,
        metavar="AMOUNT",
        help="Minimum drop in dollars (default: 0.01)",
    )
    parser.add_argument("-s", "--store", default="", help="Only this store ID")
    parser.add_argument("--upc", default="", help="Only this UPC")
    args = parser.parse_args(argv)

    close_me: Optional[TextIO] = None
    try:
        rows, close_me = _open_input(args.file)
        drops = find_drops(
            rows,
            min_drop=args.min,
            latest_only=not args.all,
            store_id=args.store,
            upc=args.upc,
        )
        write_drops(drops, sys.stdout)
    except FileNotFoundError as exc:
        print(f"meijer-drops: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"meijer-drops: {exc}", file=sys.stderr)
        return 2
    finally:
        if close_me is not None:
            close_me.close()

    return 0 if drops else 1


if __name__ == "__main__":
    sys.exit(main())
