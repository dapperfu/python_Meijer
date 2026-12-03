"""
Shopping list management for Meijer API.

This module provides functionality for managing shopping lists, including
adding/removing items and list operations.
"""

import json
import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional, Union
from urllib.parse import urljoin

try:
    from .search import Search

    SEARCH_AVAILABLE = True
except ImportError:
    SEARCH_AVAILABLE = False

from .exceptions import MeijerAuthenticationError
from .models import ListItem

if TYPE_CHECKING:
    from .client import Meijer

# Canonical encoded name: ``B9:S23 | Oreos {Oreos Double Stuf}``
# aisle + optional :S<section> + " | " + colloquial name + optional {catalog match}
DEFRAG_ENCODED_NAME_RE = re.compile(
    r"^(?P<aisle>[A-Za-z]\d+)"
    r"(?::S(?P<section>\d+))?"
    r"\s*\|\s*"
    r"(?P<colloquial>.*?)"
    r"(?:\s*\{(?P<match>[^{}]*)\})?"
    r"\s*$"
)
_DEDEFRAG_BETWEEN_PIPE_AND_BRACE = re.compile(r"\|([^|{]*)\{")


def parse_defrag_item_name(name: str) -> Optional[Dict[str, str]]:
    """
    Parse a defragged list item name into aisle, section, colloquial, match.

    Returns None when ``name`` is not in the canonical
    ``B9:S23 | Oreos {Oreos Double Stuf}`` form.
    """
    match = DEFRAG_ENCODED_NAME_RE.match((name or "").strip())
    if not match:
        return None
    return {key: (value or "") for key, value in match.groupdict().items()}


def dedefrag_item_name(name: str) -> str:
    """
    Remove location and search data from a defragged item name.

    Takes the text between ``|`` and ``{``, then strips spaces. Used to
    restore the original list item for round-trip testing after defrag.
    """
    text = name or ""
    match = _DEDEFRAG_BETWEEN_PIPE_AND_BRACE.search(text)
    if match:
        return match.group(1).strip()

    # Location prefix without a search-match suffix
    if "|" in text:
        text = text.rsplit("|", 1)[-1]
    # Search-match suffix without a location prefix
    if "{" in text:
        text = text.split("{", 1)[0]
    return text.strip()


def _progress_tick(progress: Optional[Callable[[int], None]], n: int = 1) -> None:
    if progress:
        progress(n)


class MeijerList:
    """
    Meijer Shopping List management.

    Provides complete shopping list functionality including:
    - Getting shopping list items
    - Adding new items
    - Completing/uncompleting items
    - Clearing completed items
    """

    def __init__(self, meijer_client: "Meijer"):
        """Initialize shopping list with reference to Meijer client."""
        self.meijer = meijer_client
        self.logger = meijer_client.logger

        # Real shopping list API endpoints from APK analysis (Hq/d.java)
        self.endpoints = {
            "get_list": "/loyalty/shoppinglist/GetList",
            "add_item": "/loyalty/shoppinglist/AddListItem",
            "delete_item": "/loyalty/shoppinglist/DeleteListItem/{itemId}",
            "mark_complete": "/loyalty/shoppinglist/MarkAsCompleted/{itemId}",
            "mark_incomplete": "/loyalty/shoppinglist/MarkAsNotCompleted/{itemId}",
            "update_item": "/loyalty/shoppinglist/UpdateListItem/{itemId}",
            "reorder_item": "/loyalty/shoppinglist/listItem/order",
            "delete_all": "/loyalty/shoppinglist/DeleteAllListItems",
        }

    def get(self, force_refresh: bool = True) -> List[ListItem]:
        """Get shopping list items from the server.

        Args:
            force_refresh: If True (default), skip the request cache so the
                list matches the server instead of a stale GET.
        """
        try:
            if not self.meijer._ensure_authenticated():
                raise MeijerAuthenticationError("Authentication required")

            url = urljoin(self.meijer.api_base_url, self.endpoints["get_list"])
            headers = self.meijer._get_api_headers()
            headers.update(
                {"Accept": "application/meijer.shoppingList.ShoppingList-v1.0+json"}
            )

            if force_refresh:
                self._invalidate_list_cache()

            request_kwargs: Dict[str, Any] = {"headers": headers}
            # Main client supports cache=; ignore it if this client does not.
            try:
                response = self.meijer._make_request(
                    "GET", url, cache=not force_refresh, **request_kwargs
                )
            except TypeError:
                response = self.meijer._make_request("GET", url, **request_kwargs)

            if response.status_code == 200:
                data = response.json()
                self.logger.info("🔍 RAW API RESPONSE for shopping list:")
                self.logger.info(f"   - Response data: {data}")

                items = []
                for item_data in data.get("listItems", []):
                    self.logger.info(f"🔍 RAW ITEM DATA: {item_data}")

                    # Map API response keys to ListItem constructor parameters
                    mapped_data = self._map_api_response_to_listitem(item_data)
                    self.logger.info(f"🔍 MAPPED ITEM DATA: {mapped_data}")
                    item = ListItem(**mapped_data)
                    # Attach API handle so item.complete setter can call remote endpoints
                    item._list_api = self
                    items.append(item)
                return items
            else:
                self.logger.error(
                    f"Failed to get shopping list: {response.status_code}"
                )
                if response.status_code == 401:
                    raise MeijerAuthenticationError(
                        "Authentication failed - token may be expired"
                    )
                elif response.status_code == 404:
                    # List doesn't exist yet, return empty list
                    return []
                else:
                    # Other errors should raise an exception
                    raise Exception(
                        f"API error {response.status_code}: {response.text}"
                    )

        except MeijerAuthenticationError:
            # Re-raise authentication errors
            raise
        except Exception as e:
            self.logger.error(f"Error getting shopping list: {e}")
            raise

    def _invalidate_list_cache(self) -> None:
        """Drop cached GetList responses so the next read hits the server."""
        url = urljoin(self.meijer.api_base_url, self.endpoints["get_list"])
        cache = getattr(self.meijer, "_request_cache", None)
        get_key = getattr(self.meijer, "_get_cache_key", None)
        if isinstance(cache, dict) and callable(get_key):
            cache.pop(get_key("GET", url, None, None), None)
        rate_limit = getattr(self.meijer, "rate_limit", None)
        if rate_limit is not None and hasattr(rate_limit, "get_cache_key"):
            key = rate_limit.get_cache_key("GET", url, None)
            inner = getattr(rate_limit, "_request_cache", None)
            if isinstance(inner, dict):
                inner.pop(key, None)

    def add(self, item_name: str, quantity: int = 1) -> bool:
        """
        Add item to shopping list with a simple interface.

        This is a convenience method for the CLI that creates a UPC from the item name.

        Args:
            item_name: Name/description of the item to add
            quantity: Quantity to add

        Returns:
            bool: True if successful, False otherwise
        """
        # Generate a simple UPC from the item name hash
        upc = f"ITEM_{hash(item_name) % 10000}"
        return self.add_item_with_details(
            upc=upc, quantity=quantity, description=item_name
        )

    def add_item_with_details(
        self,
        upc: str,
        quantity: int = 1,
        description: Optional[str] = None,
        display_order: int = 1,
        is_complete: bool = False,
    ) -> bool:
        """Add item to shopping list with a custom description."""
        added, item_id = self._add_list_item(
            upc=upc,
            quantity=quantity,
            description=description,
            display_order=display_order,
        )
        if added and is_complete and item_id is not None:
            self.complete_item(str(item_id))
        return added

    def _add_list_item(
        self,
        upc: str,
        quantity: int = 1,
        description: Optional[str] = None,
        display_order: int = 1,
    ) -> tuple[bool, Optional[int]]:
        """Add a list item. Returns (success, new listItemId if the API sent one)."""
        try:
            if not self.meijer._ensure_authenticated():
                raise MeijerAuthenticationError("Authentication required")

            url = urljoin(self.meijer.api_base_url, self.endpoints["add_item"])
            headers = self.meijer._get_api_headers()
            headers.update(
                {
                    "Content-Type": "application/vnd.meijer.listManagement.list-v1.0+json",
                    "Accept": "application/vnd.meijer.listManagement.list-v1.0+json",
                }
            )
            data = {
                "listItems": [
                    {
                        "listItemId": 0,
                        "itemDescription": description or f"Product {upc}",
                        "quantity": quantity,
                        "itemPartNumber": upc,
                        "listItemTypeId": 1,
                        "itemDisplayOrder": display_order,
                        "storeId": None,
                        "isComplete": False,
                        "listingId": None,
                        "promotionStart": None,
                        "promotionEnd": None,
                        "couponId": None,
                    }
                ]
            }
            response = self.meijer._make_request(
                "POST", url, headers=headers, json_data=data
            )
            if response.status_code not in [200, 201]:
                self.logger.error(
                    f"Failed to add item: {response.status_code} - {response.text}"
                )
                return False, None

            self.logger.info(f"Added item {description or upc} to shopping list")
            self._invalidate_list_cache()
            return True, self._parse_added_list_item_id(response)
        except Exception as e:
            self.logger.error(f"Error adding item to shopping list: {e}")
            return False, None

    def _parse_added_list_item_id(self, response: Any) -> Optional[int]:
        """Pull listItemId out of an AddListItem response body."""
        try:
            payload = response.json()
        except Exception:
            return None
        return self._find_list_item_id(payload)

    def _find_list_item_id(self, data: Any) -> Optional[int]:
        if isinstance(data, dict):
            for key in ("listItemId", "list_item_id", "itemId"):
                value = data.get(key)
                if value not in (None, 0, "0"):
                    try:
                        return int(value)
                    except (TypeError, ValueError):
                        continue
            for value in data.values():
                found = self._find_list_item_id(value)
                if found is not None:
                    return found
        elif isinstance(data, list):
            for entry in data:
                found = self._find_list_item_id(entry)
                if found is not None:
                    return found
        return None

    def _lookup_added_item_id(
        self, display_name: str, known_ids: set
    ) -> Optional[int]:
        """Find a just-added item when AddListItem did not return an ID."""
        try:
            current_items = self.get()
        except Exception as e:
            self.logger.warning(f"⚠️  Could not refresh list after add: {e}")
            return None

        for current in reversed(current_items):
            if current.list_item_id in known_ids:
                continue
            if current.name == display_name:
                return current.list_item_id
        for current in reversed(current_items):
            if current.list_item_id in known_ids:
                continue
            if self._defrag_colloquial_name(current.name) == self._defrag_colloquial_name(
                display_name
            ):
                return current.list_item_id
        return None

    def complete_item(self, item_id: str) -> bool:
        """Mark item as completed using real APK-discovered endpoint."""
        try:
            if not self.meijer._ensure_authenticated():
                raise MeijerAuthenticationError("Authentication required")

            # Use real endpoint with itemId path parameter from APK (Hq/d.java)
            endpoint = self.endpoints["mark_complete"].format(itemId=item_id)
            url = urljoin(self.meijer.api_base_url, endpoint)
            headers = self.meijer._get_api_headers()

            # Use real headers from APK analysis
            headers.update(
                {"Accept": "application/vnd.meijer.listManagement.listItem-v1.0+json"}
            )

            # PUT request with no body, itemId in path
            response = self.meijer._make_request("PUT", url, headers=headers)

            if response.status_code in [
                200,
                201,
                204,
                205,
            ]:  # 205 = Reset Content (success)
                self.logger.info(f"Completed item {item_id}")
                self._invalidate_list_cache()
                return True
            else:
                self.logger.error(
                    f"Failed to complete item: {response.status_code} - {response.text}"
                )
                return False

        except Exception as e:
            self.logger.error(f"Error completing item: {e}")
            return False

    def mark_as_not_completed(self, item_id: str) -> bool:
        """Mark item as not completed using real APK-discovered endpoint."""
        try:
            if not self.meijer._ensure_authenticated():
                raise MeijerAuthenticationError("Authentication required")

            # Use real endpoint with itemId path parameter from APK (Hq/d.java)
            endpoint = self.endpoints["mark_incomplete"].format(itemId=item_id)
            url = urljoin(self.meijer.api_base_url, endpoint)
            headers = self.meijer._get_api_headers()

            # Use real headers from APK analysis
            headers.update(
                {"Accept": "application/vnd.meijer.listManagement.listItem-v1.0+json"}
            )

            # PUT request with no body, itemId in path
            response = self.meijer._make_request("PUT", url, headers=headers)

            if response.status_code in [
                200,
                201,
                204,
                205,
            ]:  # 205 = Reset Content (success)
                self.logger.info(f"Marked item {item_id} as not completed")
                self._invalidate_list_cache()
                return True
            else:
                self.logger.error(
                    f"Failed to mark item as not completed: {response.status_code} - {response.text}"
                )
                return False

        except Exception as e:
            self.logger.error(f"Error marking item as not completed: {e}")
            return False

    def delete_item(self, item_id: str) -> bool:
        """
        Delete an item from the shopping list.

        Args:
            item_id: ID of the item to delete

        Returns:
            bool: True if deletion was successful, False otherwise
        """
        try:
            # Use the correct endpoint format with path parameter
            url = f"{self.meijer.api_base_url}/loyalty/shoppinglist/DeleteListItem/{item_id}"

            # DELETE request with no body (path parameter)
            response = self.meijer._make_request("DELETE", url)

            if response.status_code == 200:
                self.logger.info(f"✅ Deleted item {item_id}")
                self._invalidate_list_cache()
                return True
            else:
                self.logger.error(
                    f"❌ Failed to delete item {item_id}: {response.status_code} - {response.text}"
                )
                return False

        except Exception as e:
            self.logger.error(f"❌ Error deleting item {item_id}: {e}")
            return False

    def clear_list(self) -> bool:
        """
        Clear all items from the shopping list using the bulk delete endpoint.

        Returns:
            bool: True if clearing was successful, False otherwise
        """
        try:
            # Check if list is already empty
            items = self.get()
            if not items:
                self.logger.info("ℹ️  Shopping list is already empty")
                return True

            self.logger.info(
                f"🗑️  Clearing {len(items)} items from shopping list using bulk delete..."
            )

            # Use the bulk delete endpoint for efficiency
            url = urljoin(self.meijer.api_base_url, self.endpoints["delete_all"])
            headers = self.meijer._get_api_headers()

            # Use the appropriate content type for bulk operations
            headers.update(
                {
                    "Content-Type": "application/vnd.meijer.listManagement.list-v1.0+json",
                    "Accept": "application/vnd.meijer.listManagement.list-v1.0+json",
                }
            )

            # Send DELETE request to clear all items
            response = self.meijer._make_request("DELETE", url, headers=headers)

            if response.status_code == 200:
                self.logger.info(
                    f"✅ Successfully cleared {len(items)} items from shopping list"
                )
                return True
            else:
                self.logger.warning(
                    f"⚠️  Bulk clear failed with status {response.status_code}, falling back to individual deletion..."
                )

                # Fallback to individual deletion if bulk clear fails
                deleted_count = 0
                for item in items:
                    if self.delete_item(str(item.list_item_id)):
                        deleted_count += 1
                    else:
                        self.logger.warning(f"⚠️  Failed to delete item: {item.name}")

                self.logger.info(
                    f"✅ Cleared {deleted_count} items from shopping list (fallback method)"
                )
                return deleted_count == len(items)

        except Exception as e:
            self.logger.error(f"❌ Error clearing shopping list: {e}")
            return False

    def _normalize_store_id(self, store_id: Optional[Union[str, int]]) -> Optional[str]:
        """
        Normalize store_id to string format, accepting both string and integer inputs.

        Args:
            store_id: Store ID as string, integer, or None

        Returns:
            Store ID as string, or None if not provided
        """
        if store_id is None:
            return None
        return str(store_id)

    def _set_item_display_name(self, item: Any, name: str) -> None:
        """Set the shopping-list display name on a ListItem or similar object."""
        if hasattr(item, "item_description"):
            try:
                item.item_description = name
                return
            except Exception:
                pass
        try:
            item.name = name
        except Exception:
            pass

    def _location_record_from_item(self, item: Any) -> Dict[str, Any]:
        """Build a sort record from a location prefix already on the item name."""
        extracted = self._extract_location_from_item(item)
        parsed = parse_defrag_item_name(getattr(item, "name", "") or "")
        matched_product: Dict[str, Any] = {}
        if parsed and parsed.get("match"):
            matched_product = {"title": parsed["match"]}
        if extracted:
            aisle, section = extracted
            return {
                "item": item,
                "location": {
                    "aisle": aisle,
                    "section": section or "",
                    "zone": "Store",
                    "zone_code": "STORE",
                },
                "matched_product": matched_product,
                "match_confidence": "Existing",
            }
        return {
            "item": item,
            "location": {
                "aisle": "Unknown",
                "section": "",
                "zone": "Unlocated",
                "zone_code": "UNLOCATED",
            },
            "matched_product": matched_product,
            "match_confidence": "None",
        }

    def has_defrag_location(self, item: Any) -> bool:
        """True when the item name already carries a store aisle prefix."""
        return self._extract_location_from_item(item) is not None

    def _sort_location_records(
        self,
        items_with_locations: List[Dict[str, Any]],
        reverse: bool = False,
        zig: bool = False,
    ) -> List[Dict[str, Any]]:
        """Sort location records by aisle and optional zig-zag.

        Default order is high aisle to low (the former reverse path).
        ``reverse=True`` restores low-to-high aisle order.
        """

        def get_location_sort_key(item_data):
            location = item_data.get("location")
            match_confidence = item_data.get("match_confidence", "Low")

            if location and location.get("zone_code") in ["STORE", "CATEGORY"]:
                aisle = location.get("aisle", "")
                section = location.get("section", "")
                aisle_num = 0
                if aisle:
                    try:
                        if aisle.startswith("Cat_"):
                            aisle_num = 500 + hash(aisle) % 100
                        elif aisle.startswith("L"):
                            aisle_num = 400 + hash(aisle) % 100
                        elif aisle[0].isalpha():
                            aisle_letter = ord(aisle[0].upper()) - ord("A") + 1
                            numeric_part = ""
                            for char in aisle[1:]:
                                if char.isdigit():
                                    numeric_part += char
                                else:
                                    break
                            if numeric_part:
                                aisle_num = aisle_letter * 1000 + int(numeric_part)
                            else:
                                aisle_num = aisle_letter * 1000
                        else:
                            aisle_num = 999
                    except (ValueError, IndexError):
                        aisle_num = 999

                section_num = 0
                if section:
                    try:
                        token = str(section).split("-")[0]
                        section_num = int(token) if token.isdigit() else 999
                    except Exception:
                        section_num = 999

                return (0, aisle_num, section_num, item_data["item"].name.lower())

            confidence_score = {"High": 3, "Medium": 2, "Low": 1, "Error": 0}.get(
                match_confidence, 0
            )
            has_match = 1 if item_data.get("matched_product") else 0
            return (1, confidence_score, has_match, item_data["item"].name.lower())

        real_aisle_items = [
            item
            for item in items_with_locations
            if item.get("location", {}).get("zone_code") in ["STORE", "CATEGORY"]
        ]

        if zig and real_aisle_items:
            self.logger.info("🔄 Applying SMART zig-zag sorting for real aisle data...")
            aisle_groups: Dict[str, List[Dict[str, Any]]] = {}
            for item_data in real_aisle_items:
                aisle = item_data["location"]["aisle"]
                aisle_groups.setdefault(aisle, []).append(item_data)

            def _section_key(x):
                s = str(x["location"].get("section", "")).strip()
                token = s.split("-")[0]
                return int(token) if token.isdigit() else 999

            for aisle in aisle_groups:
                aisle_groups[aisle].sort(key=_section_key)

            def _aisle_sort_key(aisle):
                if not aisle or not aisle[0].isalpha():
                    return (999, 999)
                aisle_letter = ord(aisle[0].upper()) - ord("A") + 1
                if len(aisle) > 1 and aisle[1:].isdigit():
                    aisle_num = int(aisle[1:])
                else:
                    aisle_num = 0
                return (aisle_letter, aisle_num)

            all_aisles = []
            for item_data in real_aisle_items:
                aisle = item_data["location"]["aisle"]
                if aisle and aisle[0].isalpha() and aisle[1:].isdigit():
                    all_aisles.append(aisle)
            all_aisles = sorted(list(set(all_aisles)), key=_aisle_sort_key)

            sorted_real_items: List[Dict[str, Any]] = []
            last_direction = "ascending"
            for aisle in all_aisles:
                if aisle not in aisle_groups:
                    continue
                items_in_aisle = aisle_groups[aisle].copy()
                if last_direction == "descending":
                    items_in_aisle.reverse()
                sorted_real_items.extend(items_in_aisle)
                last_direction = (
                    "descending" if last_direction == "ascending" else "ascending"
                )

            search_items = [
                item
                for item in items_with_locations
                if item.get("location", {}).get("zone_code")
                not in ["STORE", "CATEGORY"]
            ]
            sorted_items = sorted_real_items + sorted(
                search_items, key=get_location_sort_key
            )
        else:
            sorted_items = sorted(
                items_with_locations, key=get_location_sort_key, reverse=False
            )

        if not reverse:
            sorted_items = list(reversed(sorted_items))
        return sorted_items

    def sort_items_local(
        self,
        items: List[Any],
        reverse: bool = False,
        zig: bool = False,
    ) -> List[Any]:
        """
        Re-sort items that already have location prefixes. No server calls.

        Located items (``B9:S23 | ...``) are ordered high aisle to low by
        default. ``reverse=True`` uses low-to-high aisle order instead. Items
        without location data stay at the opposite end of the located group.
        """
        records = [self._location_record_from_item(item) for item in items]
        return [record["item"] for record in self._sort_location_records(
            records, reverse=reverse, zig=zig
        )]

    def apply_ordered_items(
        self,
        items: List[Any],
        progress: Optional[Callable[[int], None]] = None,
    ) -> Dict[str, Any]:
        """
        Write an in-memory shopping list (names, order, checks) to the backend.

        Clears the server list and re-adds items in the given order.
        """
        records = [self._location_record_from_item(item) for item in items]
        added = self._write_sorted_records(records, rebuild_names=False, progress=progress)
        return {
            "success": True,
            "total_items": len(items),
            "added": added,
            "items": list(items),
        }

    def _write_sorted_records(
        self,
        sorted_items: List[Dict[str, Any]],
        rebuild_names: bool = True,
        progress: Optional[Callable[[int], None]] = None,
    ) -> int:
        """Clear the remote list and re-add records in order."""
        for item_data in sorted_items:
            item_data["was_complete"] = self._item_was_complete(item_data["item"])

        self.logger.info("🗑️  Clearing current shopping list...")
        self.clear_list()

        self.logger.info("📝 Re-adding items in aisle order...")
        added_count = 0
        known_ids: set = set()

        for idx, item_data in enumerate(sorted_items):
            item = item_data["item"]
            location = item_data.get("location") or {}
            if rebuild_names:
                matched_title = None
                matched_product = item_data.get("matched_product") or {}
                if matched_product.get("title"):
                    matched_title = matched_product["title"]
                display_name = self._build_defrag_item_name(
                    item.name, location, matched_title
                )
            else:
                display_name = item.name

            upc = getattr(item, "item_part_number", None) or f"ITEM_{getattr(item, 'list_item_id', idx)}"
            quantity = getattr(item, "quantity", 1) or 1
            added, new_id = self._add_list_item(
                upc=upc,
                quantity=quantity,
                description=display_name,
                display_order=idx + 1,
            )

            if not added:
                self.logger.warning(f"⚠️  Failed to re-add item: {item.name}")
                continue

            added_count += 1
            if new_id is None:
                new_id = self._lookup_added_item_id(display_name, known_ids)
            if new_id is not None:
                known_ids.add(new_id)
                if item_data.get("was_complete"):
                    if self.complete_item(str(new_id)):
                        self.logger.info(
                            f"✅ Checked off after reorder: {display_name}"
                        )
                    else:
                        self.logger.warning(
                            f"⚠️  Failed to check off after reorder: {display_name}"
                        )
            _progress_tick(progress)
            location_display = location.get("aisle", "Unknown") if location else "Unknown"
            self.logger.info(f"✅ Added: {display_name} (Location: {location_display})")

        self.logger.info(
            f"🎉 Defrag complete! Reorganized {added_count} items by aisle"
        )
        return added_count

    def defrag(
        self,
        store_id: Optional[Union[str, int]] = None,
        reverse: bool = False,
        zig: bool = False,
        noreorganize: bool = False,
        progress: Optional[Callable[[int], None]] = None,
        noop: bool = False,
        apply: bool = True,
        items: Optional[List[Any]] = None,
        full: bool = False,
    ) -> Dict[str, Any]:
        """
        Defrag the shopping list by organizing items by aisle/location.

        Each item is looked up with a simple product search. The first result's
        store location is prefixed on the item name (for example
        ``B9:S23 | Oreos {Oreos Double Stuf}``) so the app can show location
        on the item name. Existing location prefixes and
        ``{...}`` match suffixes are stripped first so they are never doubled.
        The original colloquial name is kept so a later run can search the
        same way. Items are cleared and re-added in aisle order. Any item
        that was checked off is marked complete again with
        ``MarkAsCompleted`` on the new item ID.

        Args:
            store_id: Store ID to use for location lookup (defaults to current store).
                      Accepts both string and integer formats.
            reverse: If True, use low-to-high aisle order (the old default).
                      Default is high-to-low.
            zig: If True, alternate B aisle sorting (B1 ascending, B2 descending, etc.)
            noreorganize: If True, don't reorganize the actual list (just return organized data)
            noop: If True, skip product search and sort using location prefixes already
                  on item names. Does not hit search or product-detail APIs.
            apply: If False, only return/sort in memory; do not write the shopping list.
            items: Optional in-memory items to sort instead of fetching from the server.
            full: If True, product-search every item. If False (default), skip items
                  that already have an aisle prefix and only look up the N new ones.

        Returns:
            Dict containing organized data structure with aisle groups and statistics
        """
        # Normalize store_id to string format
        store_id = self._normalize_store_id(store_id)

        # Get current list items (or use the in-memory list the caller passed)
        try:
            if items is None:
                items = self.get()
            else:
                items = list(items)
        except Exception as e:
            self.logger.error(f"❌ Failed to get list items: {e}")
            return {
                "success": False,
                "error": str(e),
                "organized_by_aisle": [],
                "unorganized_items": [],
                "efficiency_gain": 0.0,
                "total_items": 0,
                "items": [],
            }

        if not items:
            self.logger.info("ℹ️  No items to defrag")
            return {
                "success": True,
                "organized_by_aisle": [],
                "unorganized_items": [],
                "efficiency_gain": 0.0,
                "total_items": 0,
                "items": [],
            }

        missing_location = [
            item for item in items if not self.has_defrag_location(item)
        ]
        need_search = (not noop) and (full or bool(missing_location))

        if need_search and not store_id:
            try:
                stores = self.meijer.get_stores()
                if stores:
                    store_id = str(stores[0].store_id)
                else:
                    store_id = "217"
            except Exception as e:
                self.logger.warning(f"⚠️  Failed to get stores: {e}")
                store_id = "217"

        if noop:
            self.logger.info("🔧 Starting noop shopping list defrag (local sort only)")
        elif full:
            self.logger.info(
                f"🔧 Starting FULL shopping list defrag for store: {store_id}"
            )
        else:
            self.logger.info(
                f"🔧 Starting incremental defrag for store {store_id}: "
                f"{len(missing_location)} new / {len(items)} total"
            )

        items_with_locations: List[Dict[str, Any]] = []
        if noop or not need_search:
            items_with_locations = [
                self._location_record_from_item(item) for item in items
            ]

        # Process items that still need product search (skipped for noop /
        # when every name already has an aisle prefix).
        if need_search:
            self.logger.info(
                "⏳ This may take a moment to search for product locations..."
            )
            for item in items:
                if not full and self.has_defrag_location(item):
                    items_with_locations.append(
                        self._location_record_from_item(item)
                    )
                    _progress_tick(progress)
                    continue
                try:
                    # First, try to get product detail if we have a UPC
                    location_info = None
                    matched_product = None
                    match_confidence = "Low"

                    if item.item_part_number and item.item_part_number.startswith(
                        ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9")
                    ):
                        # This looks like a UPC, try to get product detail
                        try:
                            product_detail = self.meijer.get_product_detail(
                                item.item_part_number, store_id
                            )
                            if product_detail and product_detail.aisle_primary:
                                # We have real aisle data from product detail
                                location_info = {
                                    "aisle": product_detail.aisle_primary,
                                    "section": product_detail.section,
                                    "bay": product_detail.bay,
                                    "zone": "Store",
                                    "zone_code": "STORE",
                                }
                                matched_product = {
                                    "title": product_detail.title,
                                    "price": product_detail.price,
                                    "brand": product_detail.brand,
                                    "category": product_detail.category,
                                    "aisle": product_detail.aisle_primary,
                                    "section": product_detail.section,
                                    "bay": product_detail.bay,
                                }
                                self.logger.debug(
                                    f"🔍 Created matched_product with title: {product_detail.title}"
                                )
                                match_confidence = "High"
                                self.logger.info(
                                    f"📍 Found real location via search: {product_detail.aisle_primary}"
                                )
                            else:
                                self.logger.info(
                                    f"📍 No location data found for UPC {item.item_part_number}"
                                )
                        except Exception as e:
                            self.logger.warning(
                                f"⚠️  Error fetching product detail for UPC {item.item_part_number}: {e}"
                            )

                    # If we don't have real location data, fall back to search
                    if not location_info:
                        # Search the colloquial name only (no location prefix / match suffix)
                        search_query = self._defrag_colloquial_name(item.name)
                        search_query = search_query.split(",")[0].strip()
                        self.logger.info(f"🔍 Searching for: {search_query}")

                        # Initialize search client
                        if not SEARCH_AVAILABLE:
                            self.logger.warning(
                                "⚠️  Search functionality not available, skipping search"
                            )
                            location_info = {
                                "aisle": "Search_Unavailable",
                                "section": "Online",
                                "zone": "Online",
                                "zone_code": "ONLINE",
                            }
                            matched_product = {
                                "title": item.name,
                                "price": None,
                                "brand": None,
                                "category": None,
                                "aisle": "Online",
                                "section": "No_Search",
                            }
                            match_confidence = "Low"
                        else:
                            try:
                                search_client = Search(self.meijer)

                                # Search for the item
                                search_results = search_client.search(
                                    query=search_query,
                                    results_per_page=5,  # Just get first few results
                                    store_id=store_id,
                                )

                                if search_results and search_results.results:
                                    # Found search results
                                    top_result = search_results.results[0]

                                    # Try to get product detail for the top search result
                                    if top_result.upc:
                                        try:
                                            product_detail = self.meijer.get_product_detail(
                                                top_result.upc, store_id
                                            )
                                            if (
                                                product_detail
                                                and product_detail.aisle_primary
                                            ):
                                                # We have real location data from search result!
                                                location_info = {
                                                    "aisle": product_detail.aisle_primary,
                                                    "section": product_detail.section,
                                                    "bay": product_detail.bay,
                                                    "zone": "Store",
                                                    "zone_code": "STORE",
                                                }
                                                matched_product = {
                                                    "title": product_detail.title,
                                                    "price": product_detail.price,
                                                    "brand": product_detail.brand,
                                                    "category": product_detail.category,
                                                    "aisle": product_detail.aisle_primary,
                                                    "section": product_detail.section,
                                                    "bay": product_detail.bay,
                                                }
                                                match_confidence = "High"
                                                self.logger.info(
                                                    f"📍 Found real location via search: {product_detail.aisle_primary}"
                                                )
                                            else:
                                                # No real location, but we have search results - try to use group_ids for organization
                                                category_aisle = "Search_Low"
                                                if (
                                                    hasattr(top_result, "raw_data")
                                                    and "data" in top_result.raw_data
                                                ):
                                                    data = top_result.raw_data["data"]
                                                    if (
                                                        "group_ids" in data
                                                        and data["group_ids"]
                                                    ):
                                                        # Parse group_ids to find the most relevant location information
                                                        group_ids = data["group_ids"]

                                                        # Look for L3 (subcategory) first as it seems to contain aisle info
                                                        l3_groups = [
                                                            g
                                                            for g in group_ids
                                                            if g.startswith("L3-")
                                                        ]
                                                        if l3_groups:
                                                            # Use L3 subcategory as aisle information
                                                            primary_group = l3_groups[0]
                                                            category_aisle = primary_group  # Keep full format like "L3-4131"
                                                            self.logger.info(
                                                                f"📍 Using L3 subcategory as aisle: {category_aisle}"
                                                            )
                                                        else:
                                                            # Fall back to L2 category if no L3
                                                            l2_groups = [
                                                                g
                                                                for g in group_ids
                                                                if g.startswith("L2-")
                                                            ]
                                                            if l2_groups:
                                                                primary_group = l2_groups[0]
                                                                category_aisle = (
                                                                    primary_group
                                                                )
                                                                self.logger.info(
                                                                    f"📍 Using L2 category as aisle: {category_aisle}"
                                                                )
                                                            else:
                                                                # Use first available group
                                                                primary_group = group_ids[0]
                                                                category_aisle = (
                                                                    primary_group
                                                                )
                                                                self.logger.info(
                                                                    f"📍 Using first group as aisle: {category_aisle}"
                                                                )

                                                location_info = {
                                                    "aisle": category_aisle,
                                                    "section": "Category",
                                                    "zone": "Store",
                                                    "zone_code": "CATEGORY",
                                                }
                                                matched_product = {
                                                    "title": top_result.title,
                                                    "price": top_result.price,
                                                    "brand": top_result.brand,
                                                    "category": top_result.category,
                                                    "aisle": category_aisle,
                                                    "section": "Category",
                                                }
                                                match_confidence = "Medium"
                                                self.logger.info(
                                                    f"📍 Using search result with category: {top_result.title}"
                                                )
                                        except Exception as e:
                                            self.logger.warning(
                                                f"⚠️  Error fetching product detail for search result UPC {top_result.upc}: {e}"
                                            )
                                            # Fall back to search result only
                                            location_info = {
                                                "aisle": f"Search_{match_confidence}",
                                                "section": "Online",
                                                "zone": "Online",
                                                "zone_code": "ONLINE",
                                            }
                                            matched_product = {
                                                "title": top_result.title,
                                                "price": top_result.price,
                                                "brand": top_result.brand,
                                                "category": top_result.category,
                                                "aisle": "Online",
                                                "section": "Search",
                                            }
                                            match_confidence = "Medium"
                                    else:
                                        # No UPC, use search result directly
                                        location_info = {
                                            "aisle": f"Search_{match_confidence}",
                                            "section": "Online",
                                            "zone": "Online",
                                            "zone_code": "ONLINE",
                                        }
                                        matched_product = {
                                            "title": top_result.title,
                                            "price": top_result.price,
                                            "brand": top_result.brand,
                                            "category": top_result.category,
                                            "aisle": "Online",
                                            "section": "Search",
                                        }
                                        match_confidence = "Medium"
                                        self.logger.info(
                                            f"📍 Using search result without UPC: {top_result.title}"
                                        )
                                else:
                                    # No search results found
                                    self.logger.warning(
                                        f"⚠️  No search results found for {search_query}"
                                    )

                                    # Try to find related results by searching for broader terms
                                    broader_terms = self._get_broader_search_terms(
                                        search_query
                                    )
                                    found_related = False

                                    for broader_term in broader_terms:
                                        try:
                                            related_results = search_client.search(
                                                query=broader_term,
                                                results_per_page=3,
                                                store_id=store_id,
                                            )

                                            if related_results and related_results.results:
                                                top_related = related_results.results[0]
                                                self.logger.info(
                                                    f"📍 Found related result for '{broader_term}': {top_related.title}"
                                                )

                                                location_info = {
                                                    "aisle": f"Related_{match_confidence}",
                                                    "section": "Online",
                                                    "zone": "Online",
                                                    "zone_code": "ONLINE",
                                                }
                                                matched_product = {
                                                    "title": top_related.title,
                                                    "price": top_related.price,
                                                    "brand": top_related.brand,
                                                    "category": top_related.category,
                                                    "aisle": "Online",
                                                    "section": "Related",
                                                }
                                                match_confidence = "Low"
                                                found_related = True
                                                break

                                        except Exception as e:
                                            self.logger.debug(
                                                f"Debug: No related results for '{broader_term}': {e}"
                                            )
                                            continue

                                    if not found_related:
                                        # No related results either
                                        location_info = {
                                            "aisle": f"Search_{match_confidence}",
                                            "section": "Online",
                                            "zone": "Online",
                                            "zone_code": "ONLINE",
                                        }
                                        matched_product = {
                                            "title": item.name,
                                            "price": None,
                                            "brand": None,
                                            "category": None,
                                            "aisle": "Online",
                                            "section": "No_Match",
                                        }
                                        match_confidence = "Low"
                                        self.logger.warning(
                                            f"⚠️  No related results found for {search_query}"
                                        )
                            except Exception as e:
                                self.logger.error(
                                    f"❌ Search failed for {search_query}: {e}"
                                )
                                # Use fallback location
                                location_info = {
                                    "aisle": f"Search_{match_confidence}",
                                    "section": "Online",
                                    "zone": "Online",
                                    "zone_code": "ONLINE",
                                }
                                matched_product = {
                                    "title": item.name,
                                    "price": None,
                                    "brand": None,
                                    "category": None,
                                    "aisle": "Online",
                                    "section": "Error",
                                }
                                match_confidence = "Low"

                    # Store item with location information for sorting
                    items_with_locations.append(
                        {
                            "item": item,
                            "location": location_info,
                            "matched_product": matched_product,
                            "match_confidence": match_confidence,
                        }
                    )
                    _progress_tick(progress)

                except Exception as e:
                    self.logger.error(f"❌ Error processing item '{item.name}': {e}")
                    # Add error item to list
                    items_with_locations.append(
                        {
                            "item": item,
                            "location": {
                                "aisle": "Error",
                                "section": "Error",
                                "zone": "Error",
                                "zone_code": "ERROR",
                            },
                            "matched_product": {
                                "title": item.name,
                                "price": None,
                                "brand": None,
                                "category": None,
                                "aisle": "Error",
                                "section": "Error",
                            },
                            "match_confidence": "Error",
                        }
                    )
                    _progress_tick(progress)

        # Sort items by location (real aisles first, then search confidence)
        sorted_items = self._sort_location_records(
            items_with_locations, reverse=reverse, zig=zig
        )

        # Build organized data structure for return
        organized_by_aisle = []
        unorganized_items = []

        # Group items by aisle
        aisle_groups = {}
        for item_data in sorted_items:
            location = item_data.get("location", {})
            aisle = location.get("aisle", "Unknown")

            if aisle not in aisle_groups:
                aisle_groups[aisle] = {
                    "aisle": aisle,
                    "section": location.get("section", ""),
                    "zone": location.get("zone", ""),
                    "zone_code": location.get("zone_code", ""),
                    "items": [],
                }

            # Add item to aisle group
            item_info = {
                "name": item_data["item"].name,
                "quantity": item_data["item"].quantity,
                "location": location,
                "match_confidence": item_data.get("match_confidence", "Unknown"),
                "matched_product": item_data.get("matched_product", {}),
            }
            aisle_groups[aisle]["items"].append(item_info)

        # Convert to list and sort by aisle
        for aisle in sorted(aisle_groups.keys()):
            organized_by_aisle.append(aisle_groups[aisle])

        # Calculate efficiency gain (simplified - could be enhanced)
        total_items = len(sorted_items)
        organized_count = sum(len(group["items"]) for group in organized_by_aisle)
        efficiency_gain = (
            (organized_count / total_items * 100) if total_items > 0 else 0.0
        )

        result_items = [item_data["item"] for item_data in sorted_items]
        if not noop:
            for item_data in sorted_items:
                matched_title = None
                matched_product = item_data.get("matched_product") or {}
                if matched_product.get("title"):
                    matched_title = matched_product["title"]
                display_name = self._build_defrag_item_name(
                    item_data["item"].name,
                    item_data.get("location"),
                    matched_title,
                )
                self._set_item_display_name(item_data["item"], display_name)

        payload = {
            "success": True,
            "organized_by_aisle": organized_by_aisle,
            "unorganized_items": unorganized_items,
            "efficiency_gain": efficiency_gain,
            "total_items": total_items,
            "items": result_items,
            "noop": noop,
            "full": full,
            "looked_up": (
                0
                if noop or not need_search
                else (len(items) if full else len(missing_location))
            ),
        }

        # If noreorganize/apply=False, keep changes in memory only.
        if noreorganize or not apply:
            return payload

        self._write_sorted_records(
            sorted_items, rebuild_names=not noop, progress=progress
        )

        confidence_counts = {}
        for item_data in items_with_locations:
            confidence = item_data.get("match_confidence", "Unknown")
            confidence_counts[confidence] = confidence_counts.get(confidence, 0) + 1

        self.logger.info("🎯 Match Confidence Summary:")
        for confidence, count in confidence_counts.items():
            self.logger.info(f"   {confidence}: {count} item(s)")

        return payload

    # ============================================================================
    # Jupyter Notebook Rich Representations
    # ============================================================================

    def _repr_html_(self) -> str:
        """Rich HTML representation for Jupyter notebooks."""
        try:
            items = self.get()
            item_count = len(items)
            completed_count = sum(1 for item in items if item.is_complete)
            promotion_count = sum(1 for item in items if item.has_promotion)

            if item_count == 0:
                html = """
                <div style="
                    border: 2px solid #95a5a6;
                    border-radius: 12px;
                    padding: 24px;
                    margin: 16px 0;
                    background: linear-gradient(135deg, #ecf0f1 0%, #bdc3c7 100%);
                    text-align: center;
                    font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
                ">
                    <div style="font-size: 48px; margin-bottom: 16px;">📝</div>
                    <h2 style="color: #2c3e50; margin: 0 0 8px 0;">Empty Shopping List</h2>
                    <p style="color: #7f8c8d; margin: 0; font-size: 16px;">Your shopping list is currently empty</p>
                </div>
                """
            else:
                html = f"""
                <div style="
                    border: 2px solid #3498db;
                    border-radius: 16px;
                    padding: 24px;
                    margin: 16px 0;
                    background: linear-gradient(135deg, #ffffff 0%, #ecf0f1 100%);
                    box-shadow: 0 8px 24px rgba(0,0,0,0.15);
                    font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
                ">
                    <div style="
                        display: flex;
                        align-items: center;
                        justify-content: space-between;
                        margin-bottom: 24px;
                        padding-bottom: 16px;
                        border-bottom: 2px solid #ecf0f1;
                    ">
                        <div style="display: flex; align-items: center; gap: 16px;">
                            <span style="font-size: 36px;">📝</span>
                            <div>
                                <h1 style="margin: 0; color: #2c3e50; font-size: 28px;">Shopping List</h1>
                                <p style="margin: 4px 0 0 0; color: #7f8c8d; font-size: 16px;">
                                    {item_count} items • {completed_count} completed
                                </p>
                            </div>
                        </div>
                        <div style="text-align: right;">
                            <div style="
                                color: #3498db;
                                font-size: 32px;
                                font-weight: 700;
                                margin-bottom: 8px;
                            ">{item_count}</div>
                            <div style="color: #7f8c8d; font-size: 14px;">
                                Total Items
                            </div>
                        </div>
                    </div>

                    <div style="
                        display: grid;
                        grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
                        gap: 16px;
                        margin-bottom: 24px;
                    ">
                        <div style="
                            background: linear-gradient(135deg, #3498db 0%, #2980b9 100%);
                            color: white;
                            padding: 20px;
                            border-radius: 12px;
                            text-align: center;
                        ">
                            <div style="font-size: 24px; margin-bottom: 8px;">📝</div>
                            <div style="font-size: 20px; font-weight: 600; margin-bottom: 4px;">Total Items</div>
                            <div style="font-size: 24px; font-weight: 700;">{item_count}</div>
                        </div>

                        <div style="
                            background: linear-gradient(135deg, #27ae60 0%, #2ecc71 100%);
                            color: white;
                            padding: 20px;
                            border-radius: 12px;
                            text-align: center;
                        ">
                            <div style="font-size: 24px; margin-bottom: 8px;">✅</div>
                            <div style="font-size: 20px; font-weight: 600; margin-bottom: 4px;">Completed</div>
                            <div style="font-size: 24px; font-weight: 700;">{completed_count}</div>
                        </div>

                        <div style="
                            background: linear-gradient(135deg, #e74c3c 0%, #c0392b 100%);
                            color: white;
                            padding: 20px;
                            border-radius: 12px;
                            text-align: center;
                        ">
                            <div style="font-size: 24px; margin-bottom: 8px;">🏷️</div>
                            <div style="font-size: 20px; font-weight: 600; margin-bottom: 4px;">Promotions</div>
                            <div style="font-size: 24px; font-weight: 700;">{promotion_count}</div>
                        </div>
                    </div>

                    <div style="
                        background: #2c3e50;
                        color: white;
                        padding: 16px;
                        border-radius: 12px;
                        text-align: center;
                    ">
                        <div style="font-size: 18px; font-weight: 600;">
                            🎉 Shopping List Summary: {item_count} items • {completed_count} completed • {item_count - completed_count} remaining
                        </div>
                    </div>
                </div>
                """

            return html

        except Exception as e:
            return f"""
            <div style="
                border: 2px solid #e74c3c;
                border-radius: 12px;
                padding: 24px;
                margin: 16px 0;
                background: linear-gradient(135deg, #fdf2f2 0%, #fde8e8 100%);
                text-align: center;
                font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            ">
                <div style="font-size: 48px; margin-bottom: 16px;">⚠️</div>
                <h2 style="color: #c53030; margin: 0 0 8px 0;">Error Loading List</h2>
                <p style="color: #742a2a; margin: 0; font-size: 16px;">Unable to load shopping list: {str(e)}</p>
            </div>
            """

    def _repr_markdown_(self) -> str:
        """Rich Markdown representation for Jupyter notebooks."""
        try:
            items = self.get()
            item_count = len(items)
            completed_count = sum(1 for item in items if item.is_complete)
            promotion_count = sum(1 for item in items if item.has_promotion)

            if item_count == 0:
                return """
## 📝 Empty Shopping List

Your shopping list is currently empty.

---
*Ready to start shopping!*
                """

            md = f"""
## 📝 Shopping List

**Total Items:** {item_count} • **Completed:** {completed_count} • **Remaining:** {item_count - completed_count}

### 📊 List Statistics
- **Total Items:** {item_count}
- **Completed Items:** {completed_count}
- **Remaining Items:** {item_count - completed_count}
- **Completion Rate:** {(completed_count / item_count * 100):.1f}%
- **Promotions:** {promotion_count}

### 🎯 Quick Actions
- **Add Item:** Use `add()` method
- **Clear List:** Use `clear_list()` method
- **Defrag List:** Use `defrag()` method for aisle organization

---
*Shopping list contains {item_count} items with {completed_count} completed*
            """

            return md

        except Exception as e:
            return f"""
## ⚠️ Error Loading List

Unable to load shopping list: `{str(e)}`

---
*Please check your authentication and try again*
            """

    def _repr_pretty_(self, p, cycle):
        """Rich text representation for IPython."""
        if cycle:
            p.text("MeijerList(...)")
        else:
            try:
                items = self.get()
                item_count = len(items)
                completed_count = sum(1 for item in items if item.is_complete)

                p.text(f"📝 Shopping List ({item_count} items)")
                p.breakable()
                p.text(f"  Completed: {completed_count}")
                p.breakable()
                p.text(f"  Remaining: {item_count - completed_count}")
                p.breakable()
                p.text(
                    f"  Completion: {(completed_count / item_count * 100):.1f}%"
                    if item_count > 0
                    else "  Completion: 0%"
                )

                if item_count > 0:
                    p.breakable()
                    p.text("  Recent Items:")
                    for i, item in enumerate(items[:3]):  # Show first 3 items
                        p.breakable()
                        status = "✅" if item.is_complete else "⏳"
                        p.text(f"    {status} {item.name}")

                    if item_count > 3:
                        p.breakable()
                        p.text(f"    ... and {item_count - 3} more items")

            except Exception as e:
                p.text(f"⚠️ Error loading list: {str(e)}")

    def _get_broader_search_terms(self, search_query: str) -> List[str]:
        """
        Generate broader search terms when the original search fails.

        Args:
            search_query: Original search query

        Returns:
            List of broader search terms to try
        """
        terms = []

        # Remove common prefixes/suffixes
        query = search_query.lower()

        # Remove brand names
        brand_removals = ["meijer", "fresh from meijer", "hunt's", "sargento", "polar"]
        for brand in brand_removals:
            if brand in query:
                query = query.replace(brand, "").strip()

        # Remove common descriptors
        descriptor_removals = [
            "st. louis style",
            "sliced",
            "watermelon",
            "3 lb bag",
            "5 lb bag",
            "8 oz",
            "1 gallon",
        ]
        for desc in descriptor_removals:
            if desc in query:
                query = query.replace(desc, "").strip()

        # Add the cleaned query
        if query and len(query) > 2:
            terms.append(query)

        # Add common food categories
        if any(word in search_query.lower() for word in ["milk", "cheese", "yogurt"]):
            terms.extend(["dairy", "milk"])
        elif any(
            word in search_query.lower()
            for word in ["chicken", "beef", "pork", "spareribs"]
        ):
            terms.extend(["meat", "chicken", "beef"])
        elif any(
            word in search_query.lower()
            for word in ["potato", "onion", "apple", "banana"]
        ):
            terms.extend(["produce", "vegetables", "fruit"])
        elif any(word in search_query.lower() for word in ["toothpaste", "cream"]):
            terms.extend(["personal care", "bathroom"])

        # Add the original query as fallback
        if search_query not in terms:
            terms.append(search_query)

        return terms

    def _map_api_response_to_listitem(
        self, item_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Map API response keys from camelCase to snake_case for ListItem constructor.

        Args:
            item_data: Raw API response data with camelCase keys

        Returns:
            Dict with snake_case keys for ListItem constructor
        """
        # Mapping from API response keys to ListItem constructor parameters
        key_mapping = {
            "listItemId": "list_item_id",
            "listItemTypeId": "list_item_type_id",
            "itemDisplayOrder": "item_display_order",
            "itemPartNumber": "item_part_number",
            "itemDescription": "item_description",
            "quantity": "quantity",  # Add missing quantity mapping
            "storeId": "store_id",
            "isComplete": "is_complete",
            "listingId": "listing_id",
            "promotionStart": "promotion_start",
            "promotionEnd": "promotion_end",
            "couponId": "coupon_id",
        }

        mapped_data = {}
        for api_key, constructor_key in key_mapping.items():
            if api_key in item_data:
                mapped_data[constructor_key] = item_data[api_key]

        complete_flag = self._extract_complete_flag(item_data)
        if complete_flag is not None:
            mapped_data["is_complete"] = complete_flag

        # Handle special cases
        if "promotionStart" in item_data and item_data["promotionStart"]:
            try:
                from datetime import datetime

                mapped_data["promotion_start"] = datetime.fromisoformat(
                    item_data["promotionStart"].replace("Z", "+00:00")
                ).date()
            except (ValueError, TypeError):
                mapped_data["promotion_start"] = None

        if "promotionEnd" in item_data and item_data["promotionEnd"]:
            try:
                from datetime import datetime

                mapped_data["promotion_end"] = datetime.fromisoformat(
                    item_data["promotionEnd"].replace("Z", "+00:00")
                ).date()
            except (ValueError, TypeError):
                mapped_data["promotion_end"] = None

        # Set default values for required fields
        mapped_data.setdefault("list_item_id", 0)
        mapped_data.setdefault("list_item_type_id", 1)
        mapped_data.setdefault("item_display_order", 1)
        mapped_data.setdefault("item_description", "Unknown Item")
        mapped_data.setdefault("quantity", 1)
        mapped_data.setdefault("store_id", 0)
        mapped_data["is_complete"] = self._coerce_complete_flag(
            mapped_data.get("is_complete", False)
        )
        mapped_data.setdefault("listing_id", None)
        mapped_data.setdefault("coupon_id", 0)
        mapped_data.setdefault(
            "promotion_start", None
        )  # Ensure this is always provided
        mapped_data.setdefault("promotion_end", None)  # Ensure this is always provided

        return mapped_data

    def _coerce_complete_flag(self, value: Any) -> bool:
        """Normalize API complete/checked values to a bool."""
        if isinstance(value, str):
            return value.strip().lower() in {
                "true",
                "1",
                "yes",
                "complete",
                "completed",
                "checked",
            }
        return bool(value)

    def _item_was_complete(self, item: Any) -> bool:
        """Whether a list item is checked off in the app."""
        if self._coerce_complete_flag(getattr(item, "is_complete", False)):
            return True
        return self._coerce_complete_flag(getattr(item, "checked", False))

    def _extract_complete_flag(self, item_data: Dict[str, Any]) -> Optional[bool]:
        """Read checked-off status from any common shopping-list field name."""
        known = {
            "iscomplete",
            "iscompleted",
            "complete",
            "completed",
            "itemcomplete",
            "checked",
            "ischecked",
        }
        for key, value in item_data.items():
            if str(key).lower() in known:
                return self._coerce_complete_flag(value)
        return None

    def _restore_defrag_completion(
        self, expected_completion: List[tuple[str, bool]]
    ) -> None:
        """Re-apply checked-off status after items are re-added."""
        should_complete = [name for name, complete in expected_completion if complete]
        if not should_complete:
            return

        self.logger.info(
            f"🔄 Restoring checked-off status for {len(should_complete)} item(s)..."
        )
        current_items = self.get()
        used_ids: set = set()
        restored = 0

        for display_name in should_complete:
            match = None
            for current in current_items:
                if current.list_item_id in used_ids:
                    continue
                if current.name == display_name:
                    match = current
                    break
            if match is None:
                want = self._defrag_colloquial_name(display_name)
                for current in current_items:
                    if current.list_item_id in used_ids:
                        continue
                    if self._defrag_colloquial_name(current.name) == want:
                        match = current
                        break
            if match is None:
                self.logger.warning(
                    f"⚠️  Could not find re-added item to restore checked status: {display_name}"
                )
                continue

            used_ids.add(match.list_item_id)
            if match.is_complete:
                restored += 1
                continue

            if self.complete_item(str(match.list_item_id)):
                restored += 1
                self.logger.info(f"✅ Restored checked-off status: {match.name}")
            else:
                self.logger.warning(
                    f"⚠️  Failed to restore checked-off status: {match.name}"
                )

        self.logger.info(
            f"🎯 Checked-off status restored for {restored}/{len(should_complete)} item(s)"
        )

    def _defrag_colloquial_name(self, name: str) -> str:
        """Return the human-entered name without location prefix or match suffix."""
        text = (name or "").strip()
        location_pipe = re.compile(
            r"^[A-Za-z]\d+(?::S?\d+(?:-\d+)?)?\s*\|\s*"
        )
        while True:
            stripped = re.sub(r"^\[[^\]]+\]:\s*", "", text)
            stripped = location_pipe.sub("", stripped, count=1)
            if stripped == text:
                break
            text = stripped
        text = re.sub(r"\s*\{[^{}]*\}\s*$", "", text)
        return text.strip()

    def dedefrag(
        self, progress: Optional[Callable[[int], None]] = None
    ) -> Dict[str, Any]:
        """
        Remove location and search data from defragged item names.

        Restores original names for round-trip testing (defrag then dedefrag).
        Each name is reduced to the text between ``|`` and ``{``, with spaces
        stripped.

        Returns
        -------
        dict
            ``success``, counts of items updated vs unchanged, and any errors.
        """
        self.logger.info("🧹 Starting shopping list dedefrag...")

        try:
            items = self.get()
        except Exception as e:
            self.logger.error(f"❌ Failed to get list items: {e}")
            return {
                "success": False,
                "error": str(e),
                "total_items": 0,
                "updated": 0,
                "unchanged": 0,
            }

        if not items:
            self.logger.info("ℹ️  No items to dedefrag")
            return {
                "success": True,
                "total_items": 0,
                "updated": 0,
                "unchanged": 0,
            }

        updated = 0
        unchanged = 0
        errors: List[str] = []

        for item in items:
            original = item.name or ""
            restored = dedefrag_item_name(original)
            if restored == original.strip() or not restored:
                unchanged += 1
                _progress_tick(progress)
                continue

            ok = self.update_item(
                item.list_item_id, itemDescription=restored
            )
            if ok:
                updated += 1
                self.logger.info(f"🧹 {original!r} → {restored!r}")
            else:
                errors.append(original)
                self.logger.warning(f"⚠️  Failed to dedefrag: {original}")
            _progress_tick(progress)

        success = not errors
        self.logger.info(
            f"🎯 Dedefrag complete: {updated} updated, {unchanged} unchanged"
        )
        result: Dict[str, Any] = {
            "success": success,
            "total_items": len(items),
            "updated": updated,
            "unchanged": unchanged,
        }
        if errors:
            result["error"] = f"Failed to update {len(errors)} item(s)"
            result["failed"] = errors
        return result

    def _format_defrag_location_code(
        self, location: Optional[Dict[str, Any]]
    ) -> Optional[str]:
        """Build a compact store location code such as B9:S23."""
        if not location or location.get("zone_code") not in ("STORE", "CATEGORY"):
            return None

        aisle = str(location.get("aisle") or "").strip()
        section = str(location.get("section") or "").strip()

        if not aisle:
            return None

        # Real aisle data (B9, B15, A14)
        if aisle[0].isalpha() and any(c.isdigit() for c in aisle):
            section_num = ""
            if section:
                token = section.split("-")[0]
                if token.isdigit():
                    section_num = token
            return f"{aisle}:S{section_num}" if section_num else aisle

        return None

    def _build_defrag_item_name(
        self,
        original_name: str,
        location: Optional[Dict[str, Any]],
        matched_title: Optional[str],
    ) -> str:
        """Prefix location and append the top search hit, without doubling either."""
        colloquial = self._defrag_colloquial_name(original_name) or (
            original_name or ""
        ).strip()
        loc_code = self._format_defrag_location_code(location)

        name = f"{loc_code} | {colloquial}" if loc_code else colloquial

        match_display = self._defrag_colloquial_name(matched_title or "")
        if match_display:
            if len(match_display) > 80:
                match_display = match_display[:77].rstrip() + "..."
            name = f"{name} {{{match_display}}}"

        return name

    def _extract_location_from_item(
        self, item: "ListItem"
    ) -> Optional[tuple[str, str]]:
        """
        Extract location information from the shopping list item name.

        Prefers the name prefix ``B9:S23 | ...`` used by defrag. Also accepts
        older description formats.

        Args:
            item: Shopping list item to extract location from

        Returns:
            Tuple of (aisle, section) if location found, None otherwise
        """
        description = item.name or ""
        parsed = parse_defrag_item_name(description)
        if parsed and parsed.get("aisle"):
            return (parsed["aisle"], parsed.get("section") or "")

        prefix_match = re.match(
            r"^(?:\[([A-Za-z]\d+)(?::S(\d+)|S(\d+))?(?:-(\d+))?\]:|"
            r"([A-Za-z]\d+)(?::S?(\d+))?(?:-(\d+))?\s*\|)",
            description.strip(),
        )
        if prefix_match:
            aisle = prefix_match.group(1) or prefix_match.group(5)
            section = (
                prefix_match.group(2)
                or prefix_match.group(3)
                or prefix_match.group(6)
            )
            bay = prefix_match.group(4) or prefix_match.group(7)
            if aisle and section:
                return (aisle, f"{section}-{bay}" if bay else section)
            if aisle:
                return (aisle, "")

        # Look for pattern like "item - B7:15-3 | info"
        if " - " in description:
            after_dash = description.split(" - ", 1)[1]

            # Look for location pattern (e.g., "B7:15-3")
            if " | " in after_dash:
                location_part = after_dash.split(" | ", 1)[0]
                location = self._parse_location_code(location_part)
                if location:
                    return location
            else:
                # No pipe, check if the whole part after dash is a location code
                location = self._parse_location_code(after_dash)
                if location:
                    return location

        return None

    def _parse_location_code(self, location: str) -> Optional[tuple[str, str]]:
        """
        Parse location code in format like "B7:15-3" -> ("B7", "15-3").

        Args:
            location: Location string to parse

        Returns:
            Tuple of (aisle, section) if valid format, None otherwise
        """
        # Handle formats like:
        # - "B7:15-3 | additional info" -> aisle: "B7", section: "15-3"
        # - "A12:5-2 | more info" -> aisle: "A12", section: "5-2"
        # - "C3:8 | description" -> aisle: "C3", section: "8"

        location = location.strip()

        if ":" in location:
            parts = location.split(":", 1)
            aisle = parts[0].strip()
            after_colon = parts[1]

            # Extract section before the pipe (if any)
            if " | " in after_colon:
                section = after_colon.split(" | ", 1)[0].strip()
            else:
                section = after_colon.strip()

            # Validate that we have a proper aisle format (letter + number)
            if aisle and section and self._is_valid_aisle_format(aisle):
                return (aisle, section)

        return None

    def _is_valid_aisle_format(self, aisle: str) -> bool:
        """
        Check if the aisle format is valid (e.g., "B7", "A12", "F5").

        Args:
            aisle: Aisle string to validate

        Returns:
            True if valid format, False otherwise
        """
        if not aisle:
            return False

        # First character should be a letter
        if not aisle[0].isalpha():
            return False

        # Should have at least one digit
        return any(c.isdigit() for c in aisle)

    def _extract_aisle_number_from_name(self, aisle_name: str) -> Optional[int]:
        """
        Extract aisle number from aisle name (e.g., "B7" -> 7, "A12" -> 12).

        Args:
            aisle_name: Aisle name to extract number from

        Returns:
            Aisle number if found, None otherwise
        """
        # Look for numbers in the aisle name
        numbers = re.findall(r"\d+", aisle_name)
        if numbers:
            return int(numbers[0])
        return None

    def update_item(self, item_id: Union[str, int], **kwargs) -> bool:
        """
        Update a shopping list item.

        Args:
            item_id: ID of the item to update
            **kwargs: Fields to update (quantity, description, etc.)

        Returns:
            bool: True if successful, False otherwise
        """
        try:
            if not self.meijer._ensure_authenticated():
                raise MeijerAuthenticationError("Authentication required")

            # Get current item to merge with updates
            current_items = self.get()
            current_item = None
            for item in current_items:
                if str(item.list_item_id) == str(item_id):
                    current_item = item
                    break

            if not current_item:
                self.logger.error(f"Item with ID {item_id} not found")
                return False

            # Prepare update data. Do not send isComplete unless the caller
            # set it — a fresh get() can miss that flag and would otherwise
            # overwrite checked-off status.
            update_data = current_item.to_dict()
            if "isComplete" not in kwargs and "is_complete" not in kwargs:
                update_data.pop("isComplete", None)
            update_data.update(kwargs)
            if "is_complete" in update_data:
                update_data["isComplete"] = bool(update_data.pop("is_complete"))

            # Ensure required fields are present
            if "listItemId" not in update_data:
                update_data["listItemId"] = current_item.list_item_id

            url = urljoin(
                self.meijer.api_base_url,
                self.endpoints["update_item"].format(itemId=item_id),
            )
            headers = self.meijer._get_api_headers()
            headers.update(
                {
                    "Content-Type": "application/vnd.meijer.listManagement.list-v1.0+json",
                    "Accept": "application/vnd.meijer.listManagement.list-v1.0+json",
                }
            )

            response = self.meijer._make_request(
                "PUT", url, headers=headers, json_data=update_data
            )

            if response.status_code in [200, 201]:
                self.logger.info(f"Successfully updated item {item_id}")
                self._invalidate_list_cache()
                return True
            else:
                self.logger.error(
                    f"Failed to update item {item_id}: {response.status_code} - {response.text}"
                )
                return False

        except Exception as e:
            self.logger.error(f"Error updating item {item_id}: {e}")
            return False

    def export_defragmented(
        self,
        store_id: Optional[Union[str, int]] = None,
        output_path: Optional[str] = None,
    ) -> None:
        """
        Export defragmented list to a structured format.

        This method provides 1:1 compatibility with the Rust version by exporting
        the defragmented shopping list with organized aisle groups and statistics.

        Args:
            store_id: Store ID for location lookup. Accepts both string and integer formats.
            output_path: Output file path (defaults to "defragmented_shopping_list.json")
        """

        # Normalize store_id to string format
        store_id = self._normalize_store_id(store_id)

        # Run defrag to get organized results (without reorganizing the list)
        defrag_result = self.defrag(store_id=store_id, noreorganize=True)

        output_path = output_path or "defragmented_shopping_list.json"
        self.logger.info(f"📤 Exporting defragmented list to: {output_path}")

        # Create export data structure matching Rust version
        export_data = {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "defrag_stats": {
                "total_items": defrag_result.get("total_items", 0),
                "organized_count": sum(
                    len(group.get("items", []))
                    for group in defrag_result.get("organized_by_aisle", [])
                ),
                "unorganized_count": len(defrag_result.get("unorganized_items", [])),
                "efficiency_gain": defrag_result.get("efficiency_gain", 0.0),
            },
            "organized_by_aisle": defrag_result.get("organized_by_aisle", []),
            "unorganized_items": defrag_result.get("unorganized_items", []),
        }

        # Write to file
        try:
            with open(output_path, "w") as f:
                json.dump(export_data, f, indent=2)

            self.logger.info(
                f"✅ Successfully exported defragmented list to {output_path}"
            )
            print(f"✅ Successfully exported defragmented list to {output_path}")
        except Exception as e:
            self.logger.error(f"❌ Failed to export defragmented list: {e}")
            raise RuntimeError(f"Failed to export defragmented list: {e}")

    def dedup(
        self, progress: Optional[Callable[[int], None]] = None
    ) -> Dict[str, Any]:
        """
        Remove duplicate items from the shopping list by consolidating quantities.

        This method identifies items with the same name (case-insensitive) and consolidates
        them into single entries with summed quantities.

        Returns:
            Dict containing deduplication results and statistics
        """
        self.logger.info("🔍 Starting shopping list deduplication...")

        try:
            # Get current list items
            items = self.get()
        except Exception as e:
            self.logger.error(f"❌ Failed to get list items: {e}")
            return {
                "success": False,
                "error": str(e),
                "original_count": 0,
                "deduplicated_count": 0,
                "removed_duplicates": 0,
                "consolidated_items": [],
            }

        if not items:
            self.logger.info("ℹ️  No items to deduplicate")
            return {
                "success": True,
                "original_count": 0,
                "deduplicated_count": 0,
                "removed_duplicates": 0,
                "consolidated_items": [],
            }

        self.logger.info(f"📋 Found {len(items)} items to process")

        # Group items by name (case-insensitive)
        item_groups = {}
        for item in items:
            # Use normalized name for grouping (lowercase, strip whitespace)
            normalized_name = item.name.lower().strip()

            if normalized_name not in item_groups:
                item_groups[normalized_name] = []
            item_groups[normalized_name].append(item)
            _progress_tick(progress)

        # Identify duplicates and prepare consolidated items
        consolidated_items = []
        removed_count = 0

        for normalized_name, group_items in item_groups.items():
            if len(group_items) == 1:
                # No duplicates, keep as-is
                consolidated_items.append(group_items[0])
            else:
                # Duplicates found - consolidate
                self.logger.info(
                    f"🔄 Consolidating {len(group_items)} items: '{group_items[0].name}'"
                )

                # Use the first item as the base and sum quantities
                base_item = group_items[0]
                total_quantity = sum(item.quantity for item in group_items)

                # Create consolidated item with summed quantity
                consolidated_item = ListItem(
                    list_item_id=base_item.list_item_id,
                    list_item_type_id=base_item.list_item_type_id,
                    item_display_order=base_item.item_display_order,
                    item_part_number=base_item.item_part_number,
                    item_description=base_item.item_description,
                    quantity=total_quantity,
                    store_id=base_item.store_id,
                    is_complete=base_item.is_complete,
                    listing_id=base_item.listing_id,
                    promotion_start=base_item.promotion_start,
                    promotion_end=base_item.promotion_end,
                    coupon_id=base_item.coupon_id,
                    product_details=base_item.product_details,
                )

                consolidated_items.append(consolidated_item)
                removed_count += len(group_items) - 1

                self.logger.info(
                    f"   ✅ Consolidated {len(group_items)} items into 1 with quantity {total_quantity}"
                )

        if removed_count == 0:
            self.logger.info(
                "🎉 No duplicates found - shopping list is already deduplicated"
            )
            return {
                "success": True,
                "original_count": len(items),
                "deduplicated_count": len(consolidated_items),
                "removed_duplicates": 0,
                "consolidated_items": [item.to_dict() for item in consolidated_items],
            }

        # Clear the current list
        self.logger.info("🗑️  Clearing current shopping list...")
        if not self.clear_list():
            self.logger.error("❌ Failed to clear shopping list")
            return {
                "success": False,
                "error": "Failed to clear shopping list",
                "original_count": len(items),
                "deduplicated_count": len(consolidated_items),
                "removed_duplicates": removed_count,
                "consolidated_items": [item.to_dict() for item in consolidated_items],
            }

        # Re-add consolidated items
        self.logger.info("📝 Re-adding consolidated items...")
        added_count = 0

        for idx, item in enumerate(consolidated_items):
            success = self.add_item_with_details(
                upc=item.item_part_number or f"ITEM_{item.list_item_id}",
                quantity=item.quantity,
                description=item.item_description,
                display_order=idx + 1,
            )

            if success:
                added_count += 1
                self.logger.info(
                    f"✅ Re-added: {item.item_description} (Qty: {item.quantity})"
                )
            else:
                self.logger.warning(
                    f"⚠️  Failed to re-add item: {item.item_description}"
                )

        self.logger.info(
            f"🎉 Deduplication complete! Removed {removed_count} duplicates"
        )
        self.logger.info(
            f"📊 Original: {len(items)} items → Deduplicated: {added_count} items"
        )

        return {
            "success": True,
            "original_count": len(items),
            "deduplicated_count": added_count,
            "removed_duplicates": removed_count,
            "consolidated_items": [item.to_dict() for item in consolidated_items],
        }
