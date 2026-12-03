"""Tests for the shared shopping list session."""

from unittest.mock import Mock

from meijer.shopping_list import parse_defrag_item_name
from meijer.list_session import (
    ShoppingListSession,
    get_encoded_name,
    item_display_name,
    item_location,
    item_match,
    item_name,
)


def _item(item_id, name, checked=False, quantity=1):
    item = Mock()
    item.list_item_id = item_id
    item.name = name
    item.item_description = name
    item.quantity = quantity
    item.is_complete = checked
    item.checked = checked
    item.item_part_number = None
    return item


def _session(items=None, store_id="71"):
    client = Mock()
    store = Mock()
    store.full_address = "2929 Walker Ave NW, Grand Rapids, MI 49544"
    client.get_store_by_id.return_value = store
    client.home_store_id = store_id
    client.list.get.return_value = items or []
    client.list.sort_items_local.side_effect = (
        lambda items, reverse=False, zig=False: list(reversed(items))
        if reverse
        else list(items)
    )
    session = ShoppingListSession(client)
    session.store_id = store_id
    session.store_address = store.full_address
    session.items = list(items or [])
    session.dirty = False
    return session


def test_parse_columns_from_defrag_name():
    item = _item(1, "B9:S23 | Oreos {Oreos Double Stuf}")
    assert item_location(item) == "B9:S23"
    assert item_display_name(item) == "Oreos"
    assert item_match(item) == "Oreos Double Stuf"


def test_sort_by_location_uses_aisle_data():
    milk = _item(1, "Milk")
    b9 = _item(2, "B9:S23 | Oreos {Oreos}")
    a1 = _item(3, "A1:S2 | Apples {Apples}")
    session = _session([milk, b9, a1])

    session.sort_by_column("location")
    names = [item.name for item in session.items]
    assert names[0].startswith("A1")
    assert names[1].startswith("B9")
    assert names[2] == "Milk"
    assert session.dirty is True


def test_sort_by_item_toggles_direction():
    session = _session([_item(1, "Oreos"), _item(2, "Milk")])
    session.sort_by_column("item")
    assert [item.name for item in session.items] == ["Milk", "Oreos"]
    session.sort_by_column("item")
    assert [item.name for item in session.items] == ["Oreos", "Milk"]


def test_sort_by_qty():
    session = _session(
        [_item(1, "Milk", quantity=3), _item(2, "Oreos", quantity=1)]
    )
    session.sort_by_column("qty")
    assert [item.name for item in session.items] == ["Oreos", "Milk"]


def test_rows_expose_sortable_data():
    session = _session([_item(1, "B9:S23 | Oreos {Double Stuf}", quantity=2)])
    rows = session.rows()
    assert rows[0][0] == 1
    assert rows[0][2] == "B9:S23"
    assert rows[0][3] == "Oreos"
    assert rows[0][4] == 2
    assert rows[0][5] == "Double Stuf"


def test_dedefrag_selected_strips_and_moves_to_top():
    milk = _item(1, "B1:S2 | milk {2% Milk}")
    oreos = _item(2, "B9:S23 | Oreos {Oreos}")
    session = _session([milk, oreos])
    session.selected = 1

    session.dedefrag_selected()

    assert session.items[0] is oreos
    assert session.selected == 0
    assert item_name(oreos) == "Oreos"
    assert get_encoded_name(oreos) == "B9:S23 | Oreos {Oreos}"
    assert item_location(oreos) == ""
    assert item_match(oreos) == ""
    assert session.dirty is True


def test_dedefrag_all_then_defrag_restores_without_search():
    oreos = _item(1, "B9:S23 | Oreos {Oreos}")
    session = _session([oreos])
    session.dedefrag_all()
    assert item_name(oreos) == "Oreos"
    assert session.missing_location_count() == 0
    rows = session.rows()
    assert rows[0][2] == ""
    assert rows[0][3] == "Oreos"
    assert rows[0][5] == ""

    session.client.list.defrag.return_value = {
        "success": True,
        "items": [_item(1, "B9:S23 | Oreos {Oreos}")],
        "looked_up": 0,
    }
    session.defrag(full=False)
    kwargs = session.client.list.defrag.call_args.kwargs
    assert kwargs["full"] is False
    assert kwargs["apply"] is False
    passed = kwargs["items"]
    assert parse_defrag_item_name(item_name(passed[0])) is not None
