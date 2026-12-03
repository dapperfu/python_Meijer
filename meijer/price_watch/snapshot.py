"""
Fetch current Meijer prices and append them to the CSV price log.

Intended to run once or twice a week (sales cadence). Detection of drops
belongs in the separate ``meijer-drops`` program.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Union

from .csv_cache import (
    append_rows,
    get_category_csv_path,
    get_price_log_path,
    is_recent,
    last_observed,
    now_iso,
    observation_row,
    read_rows,
)
from .watchlist import (
    DEFAULT_CATEGORY,
    get_watchlist_path,
    items_for_snapshot,
    list_watchlist_paths,
    load_watchlist,
    safe_category_name,
)

logger = logging.getLogger(__name__)

DEFAULT_MIN_INTERVAL = timedelta(days=3)
UPC_BATCH_SIZE = 20


def _coerce_price(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _price_from_mapping(data: Any) -> Optional[float]:
    if not isinstance(data, dict):
        return None
    for key in (
        "price",
        "sale_price",
        "salePrice",
        "discountSalePriceValue",
        "displayPrice",
        "currentPrice",
        "regularPrice",
    ):
        parsed = _coerce_price(data.get(key))
        if parsed is not None:
            return parsed
    nested = data.get("data")
    if nested is not data and isinstance(nested, dict):
        return _price_from_mapping(nested)
    return None


def read_item_price(item: Any) -> Optional[float]:
    """Read a price without triggering MeijerItem background population."""
    for attr in ("_price", "sale_price"):
        parsed = _coerce_price(getattr(item, attr, None))
        if parsed is not None:
            return parsed
    stored = getattr(item, "__dict__", None)
    if isinstance(stored, dict):
        parsed = _coerce_price(stored.get("price"))
        if parsed is not None:
            return parsed
    return _price_from_mapping(getattr(item, "raw_data", None))


def _item_price(item: Any) -> Optional[float]:
    return read_item_price(item)


def upc_keys(upc: str) -> List[str]:
    """Equivalent UPC spellings (padding / leading zeros) for matching."""
    text = str(upc or "").strip()
    keys: List[str] = []
    if text:
        keys.append(text)
    digits = "".join(ch for ch in text if ch.isdigit())
    if digits:
        stripped = digits.lstrip("0") or "0"
        keys.extend([digits, stripped])
        for width in (11, 12, 13, 14):
            keys.append(digits.zfill(width))
            keys.append(stripped.zfill(width))
    seen = set()
    unique: List[str] = []
    for key in keys:
        if key not in seen:
            seen.add(key)
            unique.append(key)
    return unique


def _item_upc(item: Any) -> str:
    value = getattr(item, "upc", None) or getattr(item, "id", "") or ""
    if isinstance(value, dict):
        return ""
    return str(value)


def _item_title(item: Any) -> str:
    return str(getattr(item, "title", None) or getattr(item, "name", "") or "")


def _unwrap_item(item: Any) -> Any:
    """Accept a MeijerItem or a UPCSearchResult wrapper."""
    product = getattr(item, "product", None)
    if product is not None:
        return product
    return item


def _as_item_list(items: Any) -> List[Any]:
    """Normalize list/dict multi-UPC responses into real products only."""
    if items is None:
        return []
    values: Iterable[Any] = items.values() if isinstance(items, dict) else items
    real: List[Any] = []
    for item in values:
        product = _unwrap_item(item)
        if product is None:
            continue
        if type(product).__name__ == "UPCSearchResult":
            continue
        if not _item_upc(product) and not _item_title(product):
            continue
        real.append(product)
    return real


def _constructor_search(client: Any) -> Any:
    """Constructor.io search, not EnhancedSearch UPC shells."""
    from ..enhanced_search import EnhancedSearch
    from ..search import Search

    existing = getattr(client, "search", None)
    if isinstance(existing, EnhancedSearch):
        if existing._text_search is None:
            existing._text_search = Search(existing.api_client)
        return existing._text_search
    if existing is not None and callable(
        getattr(existing, "search_multiple_upcs", None)
    ):
        return existing
    return Search(client)


def _index_item(found: Dict[str, Any], item: Any, requested: str = "") -> None:
    keys = set(upc_keys(_item_upc(item)))
    if requested:
        keys.update(upc_keys(requested))
    for key in keys:
        found[key] = item


def _lookup_item(found: Dict[str, Any], upc: str) -> Optional[Any]:
    for key in upc_keys(upc):
        item = found.get(key)
        if item is not None:
            return item
    return None


def _watchlist_meta(watchlist: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, str]]:
    meta: Dict[str, Dict[str, str]] = {}
    if not watchlist:
        return meta
    for row in watchlist.get("items") or []:
        info = {
            "title": str(row.get("title") or ""),
            "query": str(row.get("query") or ""),
        }
        for key in upc_keys(str(row.get("upc") or "")):
            meta[key] = info
    return meta


def _lookup_upcs(client: Any, upcs: Sequence[str], store: str) -> Dict[str, Any]:
    """Fetch products by UPC via multi-UPC, then Constructor.io per miss."""
    search = _constructor_search(client)
    found: Dict[str, Any] = {}
    for batch in _chunk(list(upcs), UPC_BATCH_SIZE):
        request_upcs: List[str] = []
        seen = set()
        for upc in batch:
            digits = "".join(ch for ch in upc if ch.isdigit())
            forms = [upc]
            if digits:
                forms.extend([digits, digits.zfill(12), digits.zfill(13)])
            for form in forms:
                if form and form not in seen:
                    seen.add(form)
                    request_upcs.append(form)
        try:
            items = search.search_multiple_upcs(
                request_upcs[:UPC_BATCH_SIZE], store_id=store or None
            )
        except Exception as exc:
            logger.warning("multi-UPC lookup failed (%s); trying search", exc)
            items = []
        for item in _as_item_list(items):
            _index_item(found, item)
        for upc in batch:
            if _lookup_item(found, upc) is not None:
                continue
            for form in (upc, "".join(ch for ch in upc if ch.isdigit()).zfill(12)):
                if not form:
                    continue
                try:
                    result = search.search(
                        form,
                        results_per_page=5,
                        page=1,
                        store_id=store or None,
                    )
                except Exception as exc:
                    logger.warning("UPC search %s failed: %s", form, exc)
                    continue
                for item in list(getattr(result, "results", None) or []):
                    item_upc = _item_upc(item)
                    if item_upc and set(upc_keys(item_upc)) & set(upc_keys(upc)):
                        _index_item(found, item, upc)
                        break
                if _lookup_item(found, upc) is not None:
                    break
    return found


def _item_store(item: Any, fallback: str = "") -> str:
    value = getattr(item, "store_id", None)
    if value:
        return str(value)
    return fallback


def _chunk(values: Sequence[str], size: int) -> Iterable[Sequence[str]]:
    for index in range(0, len(values), size):
        yield values[index : index + size]


def _load_upcs_from_file(path: Union[str, Path]) -> List[str]:
    upcs: List[str] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            upcs.append(text.split()[0])
    return upcs


def snapshot_prices(
    client: Any,
    *,
    upcs: Optional[Sequence[str]] = None,
    upc_file: Optional[Union[str, Path]] = None,
    queries: Optional[Sequence[str]] = None,
    top: int = 10,
    store_id: str = "",
    output: Optional[Union[str, Path]] = None,
    force: bool = False,
    min_interval: timedelta = DEFAULT_MIN_INTERVAL,
    include_related: Optional[bool] = None,
    watchlist: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Look up current prices and append rows to the CSV log.

    Parameters
    ----------
    client
        Authenticated Meijer client.
    upcs
        Explicit UPC list.
    upc_file
        Text file with one UPC per line.
    queries
        Search titles; each stores the top ``top`` hits.
    top
        Number of search hits to keep per query.
    store_id
        Store / unit ID for pricing.
    output
        CSV path. Defaults to the XDG data file.
    force
        Ignore the weekly freshness interval.
    min_interval
        Skip a UPC or query snapshotted more recently than this unless ``force``.

    Returns
    -------
    dict
        Counts of written, skipped, and missing items plus the log path.
    """
    path = Path(output) if output else get_price_log_path()
    existing = list(read_rows(path)) if path.exists() else []

    upc_list: List[str] = list(upcs or [])
    if upc_file:
        upc_list.extend(_load_upcs_from_file(upc_file))
    store = str(store_id or "")
    if watchlist:
        if not store:
            store = str(watchlist.get("store_id") or "")
        for row in items_for_snapshot(watchlist, include_related=include_related):
            upc_list.append(str(row.get("upc") or ""))
    # Preserve order, drop duplicates
    seen = set()
    unique_upcs: List[str] = []
    for upc in upc_list:
        upc = str(upc).strip()
        if upc and upc not in seen:
            seen.add(upc)
            unique_upcs.append(upc)

    query_list = [str(q).strip() for q in (queries or []) if str(q).strip()]

    skipped: List[str] = []
    to_fetch: List[str] = []
    for upc in unique_upcs:
        previous = last_observed(existing, upc=upc, store_id=store, source="upc")
        if not force and is_recent(previous, min_interval=min_interval):
            skipped.append(upc)
            continue
        to_fetch.append(upc)

    rows: List[Dict[str, str]] = []
    missing: List[str] = []
    stamp = now_iso()

    search = _constructor_search(client) if to_fetch or query_list else None
    meta = _watchlist_meta(watchlist)
    if to_fetch:
        found = _lookup_upcs(client, to_fetch, store)
        for upc in to_fetch:
            item = _lookup_item(found, upc)
            info = None
            for key in upc_keys(upc):
                if key in meta:
                    info = meta[key]
                    break
            if item is None and not (info and info.get("title")):
                missing.append(upc)
                continue
            title = (_item_title(item) if item is not None else "") or (
                info.get("title") if info else ""
            )
            rows.append(
                observation_row(
                    upc=upc,
                    title=title,
                    price=_item_price(item) if item is not None else None,
                    store_id=_item_store(item, store) if item is not None else store,
                    query=(info.get("query") if info else "") or "",
                    source="upc",
                    observed_at=stamp,
                )
            )

    for query in query_list:
        previous = last_observed(existing, query=query, store_id=store, source="search")
        if not force and is_recent(previous, min_interval=min_interval):
            skipped.append(query)
            continue
        if search is None:
            continue
        try:
            result = search.search(
                query, results_per_page=top, page=1, store_id=store or None
            )
        except Exception as exc:
            logger.warning("search %r failed: %s", query, exc)
            missing.append(query)
            continue
        hits = list(getattr(result, "results", None) or [])[:top]
        if not hits:
            missing.append(query)
            continue
        for rank, item in enumerate(hits, start=1):
            rows.append(
                observation_row(
                    upc=_item_upc(item),
                    title=_item_title(item),
                    price=_item_price(item),
                    store_id=_item_store(item, store),
                    query=query,
                    source="search",
                    rank=rank,
                    observed_at=stamp,
                )
            )

    written = append_rows(path, rows)
    return {
        "path": str(path),
        "written": written,
        "skipped": skipped,
        "missing": missing,
    }


def record_search_observations(
    items: Sequence[Any],
    *,
    query: str,
    category: str = DEFAULT_CATEGORY,
    store_id: str = "",
    output: Optional[Union[str, Path]] = None,
) -> Dict[str, Any]:
    """Append search hits to the category CSV (name, UPC, price, time)."""
    path = Path(output) if output else get_category_csv_path(category)
    stamp = now_iso()
    store = str(store_id or "")
    rows = []
    for rank, item in enumerate(items, start=1):
        rows.append(
            observation_row(
                upc=_item_upc(item),
                title=_item_title(item),
                price=read_item_price(item),
                store_id=_item_store(item, store),
                query=query,
                source="search",
                rank=rank,
                observed_at=stamp,
            )
        )
    written = append_rows(path, rows)
    return {"path": str(path), "written": written}


def snapshot_categories(
    client: Any,
    categories: Optional[Sequence[str]] = None,
    *,
    store_id: str = "",
    force: bool = False,
    include_related: Optional[bool] = None,
    min_interval: timedelta = DEFAULT_MIN_INTERVAL,
) -> List[Dict[str, Any]]:
    """
    Snapshot each TOML watchlist into its matching CSV.

    With no ``categories``, every ``*.toml`` in the watchlist directory is used.
    """
    paths: List[Path]
    if categories:
        paths = [get_watchlist_path(safe_category_name(name)) for name in categories]
    else:
        paths = list_watchlist_paths()
        if not paths:
            paths = [get_watchlist_path(DEFAULT_CATEGORY)]

    results: List[Dict[str, Any]] = []
    for toml_path in paths:
        category = toml_path.stem
        if not toml_path.exists():
            results.append(
                {
                    "category": category,
                    "path": str(get_category_csv_path(category)),
                    "toml": str(toml_path),
                    "written": 0,
                    "skipped": [],
                    "missing": [],
                    "error": f"missing watchlist {toml_path}",
                }
            )
            continue
        watchlist = load_watchlist(toml_path)
        result = snapshot_prices(
            client,
            watchlist=watchlist,
            store_id=store_id,
            output=get_category_csv_path(category),
            force=force,
            min_interval=min_interval,
            include_related=include_related,
        )
        result["category"] = category
        result["toml"] = str(toml_path)
        results.append(result)
    return results

