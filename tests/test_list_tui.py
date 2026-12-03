"""Tests for the shopping list TUI."""

from unittest.mock import Mock, patch

from meijer.list_tui import ShoppingListTUI


def _item(item_id, name, checked=False):
    item = Mock()
    item.list_item_id = item_id
    item.name = name
    item.item_description = name
    item.quantity = 1
    item.is_complete = checked
    item.checked = checked
    item.item_part_number = None
    return item


def _tui(items=None, store_id="71"):
    client = Mock()
    store = Mock()
    store.full_address = "2929 Walker Ave NW, Grand Rapids, MI 49544"
    client.get_store_by_id.return_value = store
    client.home_store_id = store_id
    client.list.get.return_value = items or []
    client.list.sort_items_local.side_effect = lambda items, reverse=False, zig=False: list(
        reversed(items)
    ) if reverse else list(items)
    tui = ShoppingListTUI(client)
    tui.store_id = store_id
    tui.store_address = store.full_address
    tui.items = list(items or [])
    tui.dirty = False
    return tui


def test_space_checks_selected_item_in_memory():
    tui = _tui([_item(1, "Oreos", checked=False)])
    tui.selected = 0

    tui._handle_key(" ")
    tui.client.list.complete_item.assert_not_called()
    assert tui.items[0].is_complete is True
    assert tui.dirty is True


def test_delete_is_in_memory():
    tui = _tui([_item(1, "Milk"), _item(2, "Oreos")])
    tui.selected = 1

    tui._handle_key("d")
    tui.client.list.delete_item.assert_not_called()
    assert [item.name for item in tui.items] == ["Milk"]
    assert tui.dirty is True


def test_f_runs_incremental_in_memory_defrag():
    client_items = [_item(3, "B9:S23 | Oreos {Oreos}")]
    tui = _tui([_item(1, "Oreos")])
    tui.client.list.defrag.return_value = {
        "success": True,
        "items": client_items,
        "looked_up": 1,
    }
    tui.client.list.has_defrag_location.return_value = False

    tui._handle_key("f")
    tui.client.list.defrag.assert_called_once()
    kwargs = tui.client.list.defrag.call_args.kwargs
    assert kwargs["noop"] is False
    assert kwargs["apply"] is False
    assert kwargs["full"] is False
    tui.client.list.clear_list.assert_not_called()
    assert tui.items[0].name == "B9:S23 | Oreos {Oreos}"
    assert tui.dirty is True


def test_F_runs_full_product_search_without_writing():
    tui = _tui([_item(1, "B9:S23 | Oreos {Oreos}")])
    tui.client.list.defrag.return_value = {
        "success": True,
        "items": tui.items,
        "looked_up": 1,
    }
    tui.client.list.has_defrag_location.return_value = True

    tui._handle_key("F")
    kwargs = tui.client.list.defrag.call_args.kwargs
    assert kwargs["full"] is True
    assert kwargs["apply"] is False
    assert kwargs["noop"] is False


def test_z_toggles_zigzag_locally():
    tui = _tui([_item(1, "Milk"), _item(2, "Oreos")])
    tui._handle_key("z")
    assert tui.zig is True
    tui.client.list.sort_items_local.assert_called()
    assert tui.dirty is True
    tui._handle_key("z")
    assert tui.zig is False


def test_r_reverses_locally():
    milk = _item(1, "Milk")
    oreos = _item(2, "Oreos")
    tui = _tui([milk, oreos])
    tui._handle_key("r")
    assert tui.reverse is True
    assert [item.name for item in tui.items] == ["Oreos", "Milk"]
    assert tui.dirty is True


def test_s_writes_displayed_list():
    tui = _tui([_item(1, "Milk")])
    tui.dirty = True
    tui.client.list.apply_ordered_items.return_value = {"success": True}
    tui.client.list.get.return_value = [_item(1, "Milk")]

    tui._handle_key("s")
    tui.client.list.apply_ordered_items.assert_called_once()
    assert tui.dirty is False


def test_q_prompts_when_dirty():
    tui = _tui([_item(1, "Milk")])
    tui.dirty = True
    with patch("meijer.list_tui.Confirm.ask", return_value=False) as ask:
        assert tui._handle_key("q") is True
        ask.assert_called_once()
    with patch("meijer.list_tui.Confirm.ask", return_value=True):
        assert tui._handle_key("q") is False


def test_q_exits_when_clean():
    tui = _tui()
    assert tui._handle_key("q") is False


def test_header_includes_store_id_and_address():
    tui = _tui()
    text = tui._store_header()
    assert "71" in text
    assert "Grand Rapids" in text


def test_g_dedefrags_selected_item_to_top():
    tui = _tui(
        [_item(1, "B1:S2 | milk {2% Milk}"), _item(2, "B9:S23 | Oreos {Oreos}")]
    )
    tui.selected = 1
    tui._handle_key("g")
    assert tui.items[0].name == "Oreos"
    assert tui.selected == 0
    assert tui.dirty is True


def test_G_dedefrags_entire_list():
    tui = _tui(
        [_item(1, "B1:S2 | milk {2% Milk}"), _item(2, "B9:S23 | Oreos {Oreos}")]
    )
    tui._handle_key("G")
    assert [item.name for item in tui.items] == ["milk", "Oreos"]
    assert tui.dirty is True
