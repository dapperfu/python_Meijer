"""In-memory shopping list session shared by the TUI and wxPython GUI."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, List, Optional, Sequence

from .shopping_list import dedefrag_item_name, parse_defrag_item_name

ENCODED_ATTR = "_meijer_defrag_encoded"


def item_name(item: Any) -> str:
    return str(
        getattr(item, "name", None)
        or getattr(item, "item_description", None)
        or "Unknown"
    )


def item_quantity(item: Any) -> int:
    try:
        return int(getattr(item, "quantity", 1) or 1)
    except (TypeError, ValueError):
        return 1


def is_checked(item: Any) -> bool:
    return bool(getattr(item, "is_complete", False) or getattr(item, "checked", False))


def set_checked(item: Any, checked: bool) -> None:
    if hasattr(item, "is_complete"):
        item.is_complete = checked
    if hasattr(item, "checked"):
        try:
            item.checked = checked
        except Exception:
            pass


def set_item_name(item: Any, name: str) -> None:
    if hasattr(item, "item_description"):
        try:
            item.item_description = name
        except Exception:
            pass
    try:
        item.name = name
    except Exception:
        pass


def get_encoded_name(item: Any) -> Optional[str]:
    """Return the canonical aisle-encoded name, including a cached copy."""
    current = item_name(item)
    if parse_defrag_item_name(current):
        return current
    cached = getattr(item, ENCODED_ATTR, None)
    if isinstance(cached, str) and parse_defrag_item_name(cached):
        return cached
    return None


def cache_encoded_name(item: Any) -> Optional[str]:
    """Remember the encoded name on the item so a later defrag can restore it."""
    encoded = get_encoded_name(item)
    if not encoded:
        return None
    try:
        setattr(item, ENCODED_ATTR, encoded)
    except Exception:
        pass
    return encoded


def _parsed_visible_record(item: Any) -> Optional[dict]:
    """Parse aisle/match only from the name currently shown to the shopper."""
    return parse_defrag_item_name(item_name(item))


def item_location(item: Any) -> str:
    parsed = _parsed_visible_record(item)
    if not parsed:
        return ""
    aisle = parsed.get("aisle") or ""
    section = parsed.get("section") or ""
    if aisle and section:
        return f"{aisle}:S{section}"
    return aisle


def item_match(item: Any) -> str:
    parsed = _parsed_visible_record(item)
    if not parsed:
        return ""
    return parsed.get("match") or ""


def item_display_name(item: Any) -> str:
    parsed = parse_defrag_item_name(item_name(item))
    if parsed and parsed.get("colloquial"):
        return parsed["colloquial"]
    return item_name(item)


def _aisle_sort_key(location: str) -> tuple:
    if not location:
        return ("~", 10**9, 10**9)
    aisle = location.split(":S", 1)[0]
    letter = aisle[:1].upper() if aisle else "~"
    try:
        number = int(aisle[1:] or 0)
    except ValueError:
        number = 10**9
    section = 0
    if ":S" in location:
        try:
            section = int(location.split(":S", 1)[1] or 0)
        except ValueError:
            section = 0
    return (letter, number, section)


class ShoppingListSession:
    """Local list edits until the user saves to Meijer."""

    def __init__(self, client: Any):
        self.client = client
        self.items: List[Any] = []
        self.selected = 0
        self.dirty = False
        self.zig = False
        self.reverse = False
        self.store_id: Optional[str] = None
        self.store_address: Optional[str] = None
        self.message = ""
        self.sort_column: Optional[str] = None
        self.sort_descending = False
        self.load_store_info()

    def load_store_info(self) -> None:
        """Show the configured home store ID and address when available."""
        self.store_id = None
        self.store_address = None
        account_store = None
        try:
            account_store = getattr(self.client, "home_store_id", None)
            if callable(account_store):
                account_store = account_store()
        except Exception:
            account_store = None

        try:
            from meijer.app_config import resolve_store_id

            self.store_id = resolve_store_id(account_store_id=account_store)
        except Exception:
            if isinstance(account_store, str) and account_store.strip():
                self.store_id = account_store.strip()

        if not self.store_id:
            return

        getter = getattr(self.client, "get_store_by_id", None)
        if not callable(getter):
            return
        try:
            store = getter(self.store_id)
        except Exception:
            return
        if store is None:
            return

        address = getattr(store, "full_address", None)
        if callable(address):
            try:
                address = address()
            except Exception:
                address = None
        if isinstance(address, str) and address.strip():
            self.store_address = address.strip()
            return

        parts = [
            getattr(store, "address", None),
            getattr(store, "city", None),
            getattr(store, "state", None),
            getattr(store, "zip_code", None),
        ]
        text_parts = [part for part in parts if isinstance(part, str) and part.strip()]
        if text_parts:
            self.store_address = ", ".join(text_parts)

    def store_header(self) -> str:
        if not self.store_id:
            return "Store: not set  (meijer settings set-home-store)"
        if self.store_address:
            return f"Store {self.store_id}  {self.store_address}"
        return f"Store {self.store_id}"

    def checked_count(self) -> int:
        return sum(1 for item in self.items if is_checked(item))

    def reload(self, message: str = "", mark_clean: bool = False) -> None:
        try:
            getter = self.client.list.get
            try:
                items = getter(force_refresh=True)
            except TypeError:
                items = getter()
            self.items = list(items or [])
        except Exception as exc:
            self.items = []
            self.message = f"Failed to load list: {exc}"
            return
        if self.items:
            self.selected = min(max(self.selected, 0), len(self.items) - 1)
        else:
            self.selected = 0
        if mark_clean:
            self.dirty = False
        self.sort_column = None
        self.sort_descending = False
        self._cache_all_encodings()
        self.message = message

    def mark_dirty(self) -> None:
        self.dirty = True

    def _cache_all_encodings(self) -> None:
        for item in self.items:
            cache_encoded_name(item)

    def _is_display_stripped(self, item: Any) -> bool:
        encoded = get_encoded_name(item)
        return bool(encoded and item_name(item) != encoded)

    def _strip_item(self, item: Any) -> str:
        cache_encoded_name(item)
        current = item_name(item)
        colloquial = dedefrag_item_name(current) or current
        set_item_name(item, colloquial)
        return colloquial

    def _apply_encoded_names(self) -> None:
        for item in self.items:
            encoded = get_encoded_name(item)
            if encoded:
                set_item_name(item, encoded)

    def missing_location_count(self) -> int:
        return sum(1 for item in self.items if get_encoded_name(item) is None)

    def dedefrag_selected(self) -> None:
        """Strip aisle encoding from the selected item and move it to the top."""
        if not self.items:
            self.message = "Nothing to dedefrag"
            return
        item = self.items.pop(self.selected)
        name = self._strip_item(item)
        self.items.insert(0, item)
        self.selected = 0
        self.sort_column = None
        self.mark_dirty()
        self.message = f"Dedefragged {name} (moved to top, not saved)"

    def dedefrag_all(self) -> None:
        """Strip aisle encoding from every item; cached data remains for f."""
        if not self.items:
            self.message = "Nothing to dedefrag"
            return
        changed = 0
        for item in self.items:
            before = item_name(item)
            after = self._strip_item(item)
            if after != before:
                changed += 1
        self.sort_column = None
        self.mark_dirty()
        self.message = (
            f"Dedefragged {changed} item(s) in memory "
            "(press f to restore encodings)"
        )

    def toggle_zig(self) -> None:
        self.zig = not self.zig
        self.resort(f"Zig-zag {'on' if self.zig else 'off'}")

    def toggle_reverse(self) -> None:
        self.reverse = not self.reverse
        self.resort(f"Reverse {'on' if self.reverse else 'off'}")

    def resort(self, message: str) -> None:
        stripped = {id(item) for item in self.items if self._is_display_stripped(item)}
        self._apply_encoded_names()
        self.items = self.client.list.sort_items_local(
            self.items, reverse=self.reverse, zig=self.zig
        )
        for item in self.items:
            if id(item) in stripped:
                self._strip_item(item)
        if self.items:
            self.selected = min(self.selected, len(self.items) - 1)
        self.sort_column = None
        self.mark_dirty()
        self.message = message

    def sort_by_column(self, column: str) -> None:
        """Reorder the in-memory list by a data column (toggles direction)."""
        descending = self.sort_column == column and not self.sort_descending
        self.sort_column = column
        self.sort_descending = descending

        def key_for(item: Any):
            if column == "done":
                return (0 if is_checked(item) else 1, item_display_name(item).lower())
            if column == "location":
                return _aisle_sort_key(item_location(item))
            if column == "item":
                return item_display_name(item).lower()
            if column == "qty":
                return item_quantity(item)
            if column == "match":
                return item_match(item).lower()
            if column == "#":
                return getattr(item, "list_item_id", 0) or 0
            return item_display_name(item).lower()

        self.items = sorted(self.items, key=key_for, reverse=descending)
        if self.items:
            self.selected = min(self.selected, len(self.items) - 1)
        self.mark_dirty()
        direction = "desc" if descending else "asc"
        self.message = f"Sorted by {column} ({direction})"

    def defrag(self, full: bool = False) -> None:
        self._cache_all_encodings()
        if not full:
            self._apply_encoded_names()
        try:
            result = self.client.list.defrag(
                store_id=self.store_id,
                reverse=self.reverse,
                zig=self.zig,
                noop=False,
                apply=False,
                full=full,
                items=self.items,
            )
        except Exception as exc:
            self.message = f"Defrag failed: {exc}"
            return
        if isinstance(result, dict) and not result.get("success", True):
            self.message = f"Defrag failed: {result.get('error', 'unknown error')}"
            return
        if isinstance(result, dict) and result.get("items") is not None:
            self.items = list(result["items"])
        else:
            self.items = self.client.list.sort_items_local(
                self.items, reverse=self.reverse, zig=self.zig
            )
        self.selected = 0
        self.sort_column = None
        self.mark_dirty()
        looked = result.get("looked_up") if isinstance(result, dict) else None
        if full:
            self.message = (
                f"Full defrag in memory ({looked or len(self.items)} searches, not saved)"
            )
        elif looked:
            self.message = f"Defragged in memory ({looked} new lookup(s), not saved)"
        else:
            self.message = "Defragged in memory from existing aisle prefixes (not saved)"
        self._cache_all_encodings()

    def save(self) -> bool:
        if not self.dirty:
            self.message = "Nothing to save"
            return False
        try:
            result = self.client.list.apply_ordered_items(self.items)
        except Exception as exc:
            self.message = f"Save failed: {exc}"
            return False
        if isinstance(result, dict) and not result.get("success", True):
            self.message = f"Save failed: {result.get('error', 'unknown error')}"
            return False
        self.reload("Saved shopping list", mark_clean=True)
        return True

    def toggle_selected(self) -> None:
        if not self.items:
            self.message = "Nothing to check off"
            return
        item = self.items[self.selected]
        currently = is_checked(item)
        set_checked(item, not currently)
        self.mark_dirty()
        name = item_name(item)
        self.message = f"{'Unchecked' if currently else 'Checked'} {name}"

    def add_item(self, name: str) -> bool:
        name = (name or "").strip()
        if not name:
            self.message = "Add cancelled"
            return False
        self.items.append(
            SimpleNamespace(
                list_item_id=0,
                name=name,
                item_description=name,
                quantity=1,
                is_complete=False,
                checked=False,
                item_part_number=None,
            )
        )
        self.selected = len(self.items) - 1
        self.mark_dirty()
        self.message = f"Added {name} (not saved)"
        return True

    def delete_selected(self) -> None:
        if not self.items:
            self.message = "Nothing to delete"
            return
        item = self.items.pop(self.selected)
        name = item_name(item)
        if self.items:
            self.selected = min(self.selected, len(self.items) - 1)
        else:
            self.selected = 0
        self.mark_dirty()
        self.message = f"Deleted {name} (not saved)"

    def rows(self) -> Sequence[tuple]:
        """Display rows: index, done, location, item, qty, match."""
        out = []
        for index, item in enumerate(self.items):
            out.append(
                (
                    index + 1,
                    "X" if is_checked(item) else "",
                    item_location(item),
                    item_display_name(item),
                    item_quantity(item),
                    item_match(item),
                )
            )
        return out
