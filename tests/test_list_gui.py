"""Smoke tests for the wxPython shopping list GUI."""

from unittest.mock import Mock

import pytest

from meijer.cli.commands import list_group
from meijer.list_session import ShoppingListSession


def test_list_gui_command_is_registered():
    assert "gui" in list_group.commands
    assert "interactive" in list_group.commands


wx = pytest.importorskip("wx")

from meijer.list_gui import ShoppingListFrame  # noqa: E402


def _item(item_id, name, quantity=1):
    item = Mock()
    item.list_item_id = item_id
    item.name = name
    item.item_description = name
    item.quantity = quantity
    item.is_complete = False
    item.checked = False
    item.item_part_number = None
    return item


@pytest.fixture
def wx_app():
    app = wx.App(False)
    yield app
    app.Destroy()


def test_gui_has_tui_buttons_and_sortable_columns(wx_app):
    client = Mock()
    client.home_store_id = "71"
    store = Mock()
    store.full_address = "2929 Walker Ave NW, Grand Rapids, MI 49544"
    client.get_store_by_id.return_value = store
    client.list.get.return_value = [
        _item(1, "Milk", 2),
        _item(2, "B9:S23 | Oreos {Oreos}"),
    ]
    client.list.sort_items_local.side_effect = (
        lambda items, reverse=False, zig=False: list(items)
    )
    session = ShoppingListSession(client)
    session.items = list(client.list.get.return_value)
    session.dirty = False

    ui = ShoppingListFrame(wx, session)
    try:
        labels = [
            child.GetLabel()
            for child in ui.panel.GetChildren()
            if hasattr(child, "GetLabel")
        ]
        joined = " ".join(labels)
        for name in (
            "Check",
            "Add",
            "Delete",
            "Defrag",
            "Full search",
            "Dedefrag item",
            "Dedefrag all",
            "Zig",
            "Reverse",
            "Save",
            "Reload",
            "Quit",
        ):
            assert name in joined
        assert ui.list.GetColumnCount() == 6
        assert ui.list.GetItemCount() == 2

        class Col:
            def GetColumn(self):
                return 3

        ui.on_column_click(Col())
        assert session.sort_column == "item"
        assert session.dirty is True
    finally:
        ui.frame.Destroy()
