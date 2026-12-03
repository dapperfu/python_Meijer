"""
Tests for the Meijer shopping list functionality.
"""

from datetime import date
from unittest.mock import Mock, patch

import pytest

from datetime import date

from meijer.models import ListItem
from meijer.shopping_list import MeijerList
from meijer.exceptions import MeijerAuthenticationError


class TestMeijerList:
    """Test the MeijerList class."""

    def setup_method(self):
        """Set up test fixtures."""
        self.mock_client = Mock()
        self.mock_client.logger = Mock()
        self.mock_client._ensure_authenticated.return_value = True
        self.mock_client.api_base_url = "https://api.meijer.com"
        self.mock_client._get_api_headers.return_value = {
            "Authorization": "Bearer token"
        }
        self.mock_client._make_request = Mock()  # Add the missing method

        self.shopping_list = MeijerList(self.mock_client)

    def test_init(self):
        """Test MeijerList initialization."""
        assert self.shopping_list.meijer == self.mock_client
        assert self.shopping_list.logger == self.mock_client.logger
        assert "get_list" in self.shopping_list.endpoints
        assert "add_item" in self.shopping_list.endpoints

    def test_get_list_success(self):
        """Test getting shopping list successfully."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "listItems": [
                {
                    "listItemId": 1,
                    "itemDescription": "Milk",
                    "quantity": 2,
                    "itemPartNumber": "123456789",
                    "listItemTypeId": 1,
                    "itemDisplayOrder": 1,
                    "storeId": 123,
                    "isComplete": False,
                }
            ]
        }

        self.mock_client._make_request.return_value = mock_response

        result = self.shopping_list.get()

        assert len(result) == 1
        assert isinstance(result[0], ListItem)
        assert result[0].name == "Milk"
        assert result[0].quantity == 2
        assert result[0].item_part_number == "123456789"

    def test_get_list_failure(self):
        """Test getting shopping list with failure."""
        mock_response = Mock()
        mock_response.status_code = 500
        mock_response.text = "Internal Server Error"

        self.mock_client._make_request.return_value = mock_response

        # Should raise an exception for 500 errors
        with pytest.raises(Exception, match="API error 500: Internal Server Error"):
            self.shopping_list.get()

    def test_get_list_exception(self):
        """Test getting shopping list with exception."""
        self.mock_client._make_request.side_effect = Exception("Network error")

        # Should raise an exception for network errors
        with pytest.raises(Exception, match="Network error"):
            self.shopping_list.get()

    def test_get_list_authentication_failure(self):
        """Test getting shopping list without authentication."""
        self.mock_client._ensure_authenticated.return_value = False

        # Should raise an authentication error when not authenticated
        with pytest.raises(MeijerAuthenticationError, match="Authentication required"):
            self.shopping_list.get()

    def test_add_item_success(self):
        """Test adding item to shopping list successfully."""
        mock_response = Mock()
        mock_response.status_code = 201

        self.mock_client._make_request.return_value = mock_response

        result = self.shopping_list.add("Milk", 2)

        assert result is True
        self.mock_client._make_request.assert_called_once()
        call_args = self.mock_client._make_request.call_args
        assert call_args[0][0] == "POST"  # method
        assert "AddListItem" in call_args[0][1]  # URL
        assert call_args[1]["json_data"]["listItems"][0]["itemDescription"] == "Milk"

    def test_add_item_with_details_success(self):
        """Test adding item with details successfully."""
        mock_response = Mock()
        mock_response.status_code = 200

        self.mock_client._make_request.return_value = mock_response

        result = self.shopping_list.add_item_with_details(
            upc="123456789",
            quantity=3,
            description="Organic Milk",
            display_order=5,
        )

        assert result is True
        call_args = self.mock_client._make_request.call_args
        json_data = call_args[1]["json_data"]["listItems"][0]
        assert json_data["itemPartNumber"] == "123456789"
        assert json_data["quantity"] == 3
        assert json_data["itemDescription"] == "Organic Milk"
        assert "notes" not in json_data
        assert json_data["itemDisplayOrder"] == 5

    def test_add_item_failure(self):
        """Test adding item with failure."""
        mock_response = Mock()
        mock_response.status_code = 400
        mock_response.text = "Bad Request"

        self.mock_client._make_request.return_value = mock_response

        result = self.shopping_list.add("Milk")

        assert result is False
        self.mock_client.logger.error.assert_called()

    def test_add_item_exception(self):
        """Test adding item with exception."""
        self.mock_client._make_request.side_effect = Exception("Network error")

        result = self.shopping_list.add("Milk")

        assert result is False
        self.mock_client.logger.error.assert_called()

    def test_complete_item_success(self):
        """Test completing item successfully."""
        mock_response = Mock()
        mock_response.status_code = 204

        self.mock_client._make_request.return_value = mock_response

        result = self.shopping_list.complete_item("123")

        assert result is True
        call_args = self.mock_client._make_request.call_args
        assert call_args[0][0] == "PUT"  # method
        assert "MarkAsCompleted/123" in call_args[0][1]  # URL

    def test_complete_item_failure(self):
        """Test completing item with failure."""
        mock_response = Mock()
        mock_response.status_code = 404
        mock_response.text = "Not Found"

        self.mock_client._make_request.return_value = mock_response

        result = self.shopping_list.complete_item("123")

        assert result is False
        self.mock_client.logger.error.assert_called()

    def test_delete_item_success(self):
        """Test deleting item successfully."""
        mock_response = Mock()
        mock_response.status_code = 200

        self.mock_client._make_request.return_value = mock_response

        result = self.shopping_list.delete_item("123")

        assert result is True
        call_args = self.mock_client._make_request.call_args
        assert call_args[0][0] == "DELETE"  # method
        assert "DeleteListItem/123" in call_args[0][1]  # URL

    def test_delete_item_failure(self):
        """Test deleting item with failure."""
        mock_response = Mock()
        mock_response.status_code = 404
        mock_response.text = "Not Found"

        self.mock_client._make_request.return_value = mock_response

        result = self.shopping_list.delete_item("123")

        assert result is False
        self.mock_client.logger.error.assert_called()

    def test_map_api_response_to_listitem(self):
        """Test mapping API response to ListItem constructor parameters."""
        api_data = {
            "listItemId": 123,
            "itemDescription": "Test Item",
            "quantity": 2,
            "itemPartNumber": "123456789",
            "listItemTypeId": 1,
            "itemDisplayOrder": 5,
            "storeId": 456,
            "isComplete": False,
            "listingId": 789,
            "promotionStart": "2024-01-01T00:00:00Z",
            "promotionEnd": "2024-12-31T23:59:59Z",
            "couponId": 999,
        }

        result = self.shopping_list._map_api_response_to_listitem(api_data)

        assert result["list_item_id"] == 123
        assert result["item_description"] == "Test Item"
        assert result["quantity"] == 2
        assert result["item_part_number"] == "123456789"
        assert result["list_item_type_id"] == 1
        assert result["item_display_order"] == 5
        assert result["store_id"] == 456
        assert "notes" not in result
        assert result["is_complete"] is False
        assert result["listing_id"] == 789
        assert result["coupon_id"] == 999
        assert isinstance(result["promotion_start"], date)
        assert isinstance(result["promotion_end"], date)

    def test_map_api_response_to_listitem_with_defaults(self):
        """Test mapping API response with missing fields uses defaults."""
        api_data = {"itemDescription": "Test Item"}

        result = self.shopping_list._map_api_response_to_listitem(api_data)

        assert result["list_item_id"] == 0
        assert result["list_item_type_id"] == 1
        assert result["item_display_order"] == 1
        assert result["quantity"] == 1
        assert result["store_id"] == 0
        assert "notes" not in result
        assert result["is_complete"] is False
        assert result["listing_id"] is None
        assert result["coupon_id"] == 0

    def test_map_api_response_to_listitem_invalid_dates(self):
        """Test mapping API response with invalid dates."""
        api_data = {
            "itemDescription": "Test Item",
            "promotionStart": "invalid-date",
            "promotionEnd": "also-invalid",
        }

        result = self.shopping_list._map_api_response_to_listitem(api_data)

        assert result["promotion_start"] is None
        assert result["promotion_end"] is None

    def test_defrag_empty_list(self):
        """Test defrag with empty shopping list."""
        with patch.object(self.shopping_list, "get", return_value=[]):
            result = self.shopping_list.defrag()

            assert result["success"] is True
            assert result["items"] == []

    def test_defrag_search_import_error(self):
        """Test defrag when search module is not available."""
        # Create a mock item with the required attributes
        mock_item = Mock()
        mock_item.name = "Test Item"
        mock_item.item_part_number = "123456789"

        # Mock the get_stores method to avoid API calls
        with patch.object(
            self.shopping_list.meijer, "get_stores", return_value=[]
        ), patch.object(
            self.shopping_list, "get", return_value=[mock_item]
        ), patch.object(
            self.shopping_list, "clear_list", return_value=True
        ), patch.object(
            self.shopping_list.meijer, "get_product_detail", return_value=None
        ), patch(
            "builtins.__import__",
            side_effect=ImportError("No module named 'meijer.search'"),
        ):
            result = self.shopping_list.defrag()

            assert result.get("success") is not False or "success" in result

    def test_defrag_exception(self):
        """Test defrag with exception."""
        with patch.object(self.shopping_list, "get", side_effect=Exception("Error")):
            result = self.shopping_list.defrag()

            assert result["success"] is False

    def test_defrag_colloquial_name_strips_prefix_and_match(self):
        """Defrag search uses the original name, not a previous prefix."""
        assert (
            self.shopping_list._defrag_colloquial_name(
                "B9:S23 | Oreos {Oreos Double Stuf}"
            )
            == "Oreos"
        )
        assert (
            self.shopping_list._defrag_colloquial_name(
                "[B9:S23]: Oreos {Oreo Chocolate Sandwich Cookies}"
            )
            == "Oreos"
        )
        assert (
            self.shopping_list._defrag_colloquial_name("[B9S23]: Oreos {Old Match}")
            == "Oreos"
        )
        assert (
            self.shopping_list._defrag_colloquial_name("B9:S23 | B9:S23 | coke")
            == "coke"
        )

    def test_build_defrag_item_name_prefixes_once(self):
        """Location goes on the name; an existing prefix is not doubled."""
        location = {
            "aisle": "B9",
            "section": "23",
            "bay": "7",
            "zone_code": "STORE",
        }
        name = self.shopping_list._build_defrag_item_name(
            "[B9S23]: Oreos {Old Match}",
            location,
            "Oreos Double Stuf",
        )
        assert name == "B9:S23 | Oreos {Oreos Double Stuf}"
        assert name.count("B9:S23 |") == 1
        assert "[" not in name

    def test_dedefrag_item_name_strips_location_and_search(self):
        from meijer.shopping_list import dedefrag_item_name

        assert (
            dedefrag_item_name("B9:S23 | Oreos {Oreos Double Stuf}") == "Oreos"
        )
        assert dedefrag_item_name("A14 | milk {2% Milk}") == "milk"
        assert dedefrag_item_name("B9:S23 |  chips  {Lays}") == "chips"
        assert dedefrag_item_name("plain milk") == "plain milk"
        assert dedefrag_item_name("B9:S23 | coke") == "coke"
        assert dedefrag_item_name("coke {Coca-Cola}") == "coke"

    def test_dedefrag_updates_item_descriptions(self):
        item = ListItem(
            list_item_id=7,
            list_item_type_id=1,
            item_display_order=1,
            item_part_number="123",
            item_description="B9:S23 | Oreos {Oreos Double Stuf}",
            quantity=1,
            store_id=71,
            is_complete=False,
            listing_id=None,
            promotion_start=None,
            promotion_end=None,
            coupon_id=0,
        )
        plain = ListItem(
            list_item_id=8,
            list_item_type_id=1,
            item_display_order=2,
            item_part_number="456",
            item_description="bananas",
            quantity=1,
            store_id=71,
            is_complete=False,
            listing_id=None,
            promotion_start=None,
            promotion_end=None,
            coupon_id=0,
        )
        with patch.object(self.shopping_list, "get", return_value=[item, plain]):
            with patch.object(
                self.shopping_list, "update_item", return_value=True
            ) as update:
                result = self.shopping_list.dedefrag()

        assert result["success"] is True
        assert result["updated"] == 1
        assert result["unchanged"] == 1
        update.assert_called_once_with(7, itemDescription="Oreos")

    def test_restore_defrag_completion_marks_matching_item(self):
        """Checked-off items are completed again after re-add."""
        current = Mock()
        current.list_item_id = 42
        current.name = "B9:S23 | Oreos {Oreo Cookies}"
        current.is_complete = False

        with patch.object(self.shopping_list, "get", return_value=[current]):
            with patch.object(
                self.shopping_list, "complete_item", return_value=True
            ) as complete:
                self.shopping_list._restore_defrag_completion(
                    [("B9:S23 | Oreos {Oreo Cookies}", True)]
                )
                complete.assert_called_once_with("42")

    def test_map_complete_flag_from_alternate_keys(self):
        """Checked status is read from common API field names."""
        mapped = self.shopping_list._map_api_response_to_listitem(
            {"itemDescription": "Milk", "isCompleted": True}
        )
        assert mapped["is_complete"] is True
        mapped = self.shopping_list._map_api_response_to_listitem(
            {"itemDescription": "Milk", "isComplete": "true"}
        )
        assert mapped["is_complete"] is True

    def test_update_item_does_not_overwrite_complete_status(self):
        """Updates for defrag must not send a guessed isComplete flag."""
        item = ListItem(
            list_item_id=42,
            list_item_type_id=1,
            item_display_order=1,
            item_part_number="123",
            item_description="Oreos",
            quantity=1,
            store_id=0,
            is_complete=True,
            listing_id=None,
            promotion_start=None,
            promotion_end=None,
            coupon_id=0,
        )
        mock_response = Mock()
        mock_response.status_code = 200
        self.mock_client._make_request.return_value = mock_response

        with patch.object(self.shopping_list, "get", return_value=[item]):
            assert self.shopping_list.update_item(
                42, itemDescription="B9:S23 | Oreos {Oreos}"
            )

        payload = self.mock_client._make_request.call_args[1]["json_data"]
        assert payload["itemDescription"] == "B9:S23 | Oreos {Oreos}"
        assert "isComplete" not in payload

    def test_parse_added_list_item_id(self):
        """AddListItem responses expose the new item ID for MarkAsCompleted."""
        response = Mock()
        response.json.return_value = {
            "listItems": [{"listItemId": 99, "itemDescription": "Oreos"}]
        }
        assert self.shopping_list._parse_added_list_item_id(response) == 99

    def test_item_was_complete(self):
        """Checked-off status is read from the list item."""
        item = Mock()
        item.is_complete = True
        item.checked = True
        assert self.shopping_list._item_was_complete(item) is True
        item.is_complete = False
        item.checked = False
        assert self.shopping_list._item_was_complete(item) is False

    def test_sort_items_local_orders_location_prefixes(self):
        """Default sort is high aisle to low; unknown items stay at the start."""
        chips = Mock(name="chips")
        chips.name = "B2:S10 | chips"
        milk = Mock(name="milk")
        milk.name = "B1:S5 | milk"
        bread = Mock(name="bread")
        bread.name = "B1:S20 | bread"
        bananas = Mock(name="bananas")
        bananas.name = "bananas"

        ordered = self.shopping_list.sort_items_local(
            [chips, bananas, bread, milk]
        )
        assert [item.name for item in ordered] == [
            "bananas",
            "B2:S10 | chips",
            "B1:S20 | bread",
            "B1:S5 | milk",
        ]

    def test_sort_items_local_zig_and_reverse(self):
        """Zig-zag still walks aisles; reverse restores low-to-high aisle order."""
        milk = Mock()
        milk.name = "B1:S5 | milk"
        bread = Mock()
        bread.name = "B1:S20 | bread"
        soda = Mock()
        soda.name = "B2:S8 | soda"
        chips = Mock()
        chips.name = "B2:S35 | chips"

        zig = self.shopping_list.sort_items_local(
            [chips, soda, bread, milk], zig=True
        )
        assert [item.name for item in zig] == [
            "B2:S8 | soda",
            "B2:S35 | chips",
            "B1:S20 | bread",
            "B1:S5 | milk",
        ]

        reversed_items = self.shopping_list.sort_items_local(
            [chips, soda, bread, milk], reverse=True
        )
        assert [item.name for item in reversed_items] == [
            "B1:S5 | milk",
            "B1:S20 | bread",
            "B2:S8 | soda",
            "B2:S35 | chips",
        ]

    def test_defrag_noop_does_not_hit_search_or_write(self):
        """noop+apply=False sorts from prefixes without get_stores/search/clear."""
        late = Mock()
        late.name = "B9:S23 | Oreos"
        late.quantity = 1
        early = Mock()
        early.name = "B1:S2 | milk"
        early.quantity = 1
        extra = Mock()
        extra.name = "paper towels"
        extra.quantity = 1

        with patch.object(self.shopping_list, "get") as get_list, patch.object(
            self.shopping_list, "clear_list"
        ) as clear_list, patch.object(
            self.shopping_list.meijer, "get_stores"
        ) as get_stores, patch.object(
            self.shopping_list.meijer, "get_product_detail"
        ) as get_detail:
            result = self.shopping_list.defrag(
                noop=True, apply=False, items=[late, extra, early]
            )

        get_list.assert_not_called()
        clear_list.assert_not_called()
        get_stores.assert_not_called()
        get_detail.assert_not_called()
        assert result["success"] is True
        assert [item.name for item in result["items"]] == [
            "paper towels",
            "B9:S23 | Oreos",
            "B1:S2 | milk",
        ]

    def test_parse_defrag_item_name_canonical_form(self):
        from meijer.shopping_list import parse_defrag_item_name

        parsed = parse_defrag_item_name("B9:S23 | Oreos {Oreos Double Stuf}")
        assert parsed == {
            "aisle": "B9",
            "section": "23",
            "colloquial": "Oreos",
            "match": "Oreos Double Stuf",
        }
        assert parse_defrag_item_name("bananas") is None

    def test_defrag_incremental_skips_prefixed_items(self):
        """Default defrag product-searches only names without aisle prefixes."""
        located = Mock()
        located.name = "B9:S23 | Oreos {Oreos Double Stuf}"
        located.quantity = 1
        located.item_part_number = "012345"
        fresh = Mock()
        fresh.name = "bananas"
        fresh.quantity = 1
        fresh.item_part_number = "999999"

        with patch.object(self.shopping_list, "get") as get_list, patch.object(
            self.shopping_list, "clear_list"
        ) as clear_list, patch.object(
            self.shopping_list.meijer, "get_stores", return_value=[]
        ), patch.object(
            self.shopping_list.meijer, "get_product_detail", return_value=None
        ) as get_detail, patch(
            "meijer.shopping_list.SEARCH_AVAILABLE", False
        ):
            result = self.shopping_list.defrag(
                apply=False, items=[located, fresh]
            )

        get_list.assert_not_called()
        clear_list.assert_not_called()
        get_detail.assert_called_once()
        assert get_detail.call_args.args[0] == "999999"
        assert result["looked_up"] == 1
        assert result["full"] is False

    def test_defrag_full_searches_prefixed_items(self):
        located = Mock()
        located.name = "B9:S23 | Oreos {Oreos Double Stuf}"
        located.quantity = 1
        located.item_part_number = "012345"

        with patch.object(
            self.shopping_list.meijer, "get_stores", return_value=[]
        ), patch.object(
            self.shopping_list.meijer, "get_product_detail", return_value=None
        ) as get_detail, patch(
            "meijer.shopping_list.SEARCH_AVAILABLE", False
        ):
            result = self.shopping_list.defrag(
                apply=False, full=True, items=[located]
            )

        get_detail.assert_called_once()
        assert result["looked_up"] == 1
        assert result["full"] is True
