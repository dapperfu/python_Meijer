"""TOML watchlists: what ``meijer watch snapshot`` looks up.

One TOML file is one category. Snapshot writes a CSV with the same stem.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

import toml

from ..auth import get_meijer_config_path

PathLike = Union[str, Path]
DEFAULT_CATEGORY = "sales"
_CATEGORY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def safe_category_name(name: str) -> str:
    """Return a filesystem-safe category stem, or raise ValueError."""
    text = (name or "").strip()
    if text.endswith(".toml"):
        text = text[:-5]
    if text.endswith(".csv"):
        text = text[:-4]
    if not _CATEGORY_RE.match(text):
        raise ValueError(
            f"Invalid category {name!r}. Use letters, digits, '.', '_', or '-'."
        )
    return text


def get_watchlist_dir() -> Path:
    """Return ``$XDG_CONFIG_HOME/meijer/watch`` (or AppData equivalent)."""
    return Path(get_meijer_config_path("watch"))


def get_watchlist_path(category: str = DEFAULT_CATEGORY) -> Path:
    """Return the TOML path for a category name."""
    return get_watchlist_dir() / f"{safe_category_name(category)}.toml"


def list_watchlist_paths(directory: Optional[PathLike] = None) -> List[Path]:
    """Return sorted ``*.toml`` files in the watchlist directory."""
    root = Path(directory) if directory else get_watchlist_dir()
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob("*.toml") if p.is_file())


def classify_kind(title: str, query: str) -> str:
    """``hit`` if every query token of length >= 2 appears in the title."""
    hay = (title or "").lower()
    tokens = [tok.lower() for tok in (query or "").split() if len(tok) >= 2]
    if tokens and all(tok in hay for tok in tokens):
        return "hit"
    return "related"


def empty_watchlist(
    *,
    query: str = "",
    store_id: str = "",
    include_related: bool = False,
) -> Dict[str, Any]:
    """Return a new watchlist document."""
    queries = [query] if query.strip() else []
    return {
        "query": query,
        "queries": queries,
        "store_id": store_id,
        "include_related": include_related,
        "updated_at": "",
        "items": [],
    }


def load_watchlist(path: PathLike) -> Dict[str, Any]:
    """Load a watchlist TOML file. Missing file yields an empty document."""
    path = Path(path)
    if not path.exists() or path.stat().st_size == 0:
        return empty_watchlist()
    with path.open("r", encoding="utf-8") as handle:
        data = toml.load(handle)
    if not isinstance(data, dict):
        return empty_watchlist()
    items = data.get("items") or []
    if not isinstance(items, list):
        items = []
    queries = data.get("queries") or []
    if isinstance(queries, str):
        queries = [queries]
    if not isinstance(queries, list):
        queries = []
    query = str(data.get("query") or "")
    if query and query not in queries:
        queries = [query] + [q for q in queries if q != query]
    include = data.get("include_related", False)
    return {
        "query": query,
        "queries": [str(q) for q in queries if str(q).strip()],
        "store_id": str(data.get("store_id") or ""),
        "include_related": bool(include),
        "updated_at": str(data.get("updated_at") or ""),
        "items": [_normalize_item(item) for item in items if _normalize_item(item)],
    }


def _normalize_item(item: Any) -> Optional[Dict[str, str]]:
    if not isinstance(item, dict):
        return None
    upc = str(item.get("upc") or "").strip()
    if not upc:
        return None
    kind = str(item.get("kind") or "hit").strip().lower()
    if kind not in ("hit", "related"):
        kind = "hit"
    return {
        "upc": upc,
        "title": str(item.get("title") or "").strip(),
        "kind": kind,
        "query": str(item.get("query") or "").strip(),
    }


def save_watchlist(path: PathLike, watchlist: Dict[str, Any]) -> Path:
    """Write a watchlist TOML file, creating parent directories."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    document = {
        "query": str(watchlist.get("query") or ""),
        "queries": list(watchlist.get("queries") or []),
        "store_id": str(watchlist.get("store_id") or ""),
        "include_related": bool(watchlist.get("include_related", False)),
        "updated_at": str(
            watchlist.get("updated_at")
            or datetime.now().astimezone().isoformat(timespec="seconds")
        ),
        "items": list(watchlist.get("items") or []),
    }
    with path.open("w", encoding="utf-8") as handle:
        toml.dump(document, handle)
    return path


def merge_search_into_watchlist(
    watchlist: Dict[str, Any],
    *,
    query: str,
    items: Sequence[Dict[str, str]],
    store_id: str = "",
) -> Dict[str, Any]:
    """Add or refresh items from a search. Existing UPCs keep their place."""
    query = query.strip()
    merged = dict(watchlist)
    queries = list(merged.get("queries") or [])
    if query and query not in queries:
        queries.append(query)
    merged["queries"] = queries
    merged["query"] = query or str(merged.get("query") or "")
    if store_id:
        merged["store_id"] = store_id
    merged["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")

    by_upc = {row["upc"]: dict(row) for row in (merged.get("items") or []) if row.get("upc")}
    order = [row["upc"] for row in (merged.get("items") or []) if row.get("upc")]
    for item in items:
        upc = item.get("upc") or ""
        if not upc:
            continue
        if upc in by_upc:
            by_upc[upc].update({k: v for k, v in item.items() if v})
        else:
            by_upc[upc] = dict(item)
            order.append(upc)
    merged["items"] = [by_upc[upc] for upc in order if upc in by_upc]
    return merged


def items_for_snapshot(
    watchlist: Dict[str, Any],
    *,
    include_related: Optional[bool] = None,
) -> List[Dict[str, str]]:
    """Items whose UPCs should be price-checked."""
    if include_related is None:
        include_related = bool(watchlist.get("include_related", False))
    rows = list(watchlist.get("items") or [])
    if include_related:
        return rows
    return [row for row in rows if (row.get("kind") or "hit") == "hit"]


def item_from_search_hit(item: Any, query: str) -> Optional[Dict[str, str]]:
    """Map a MeijerItem (or similar) to a watchlist row."""
    upc = str(getattr(item, "upc", None) or getattr(item, "id", "") or "").strip()
    if not upc:
        return None
    title = str(getattr(item, "title", None) or getattr(item, "name", "") or "")
    return {
        "upc": upc,
        "title": title,
        "kind": classify_kind(title, query),
        "query": query,
    }


def collect_search_items(
    search: Any,
    query: str,
    *,
    store_id: str = "",
    results_per_page: int = 24,
    max_items: int = 100,
) -> Tuple[List[Any], int]:
    """Fetch search pages until exhausted or ``max_items``."""
    page = 1
    found: List[Any] = []
    total = 0
    search_fn = getattr(search, "search", None)
    if not callable(search_fn):
        raise TypeError(
            f"{type(search).__name__} has no search(); "
            "expected Search or EnhancedSearch"
        )
    while len(found) < max_items:
        result = search_fn(
            query,
            results_per_page=results_per_page,
            page=page,
            store_id=store_id or None,
        )
        total = int(getattr(result, "total_results", 0) or 0)
        batch = list(getattr(result, "results", None) or [])
        if not batch:
            break
        found.extend(batch)
        if not getattr(result, "has_next_page", False):
            break
        page += 1
    return found[:max_items], total
