"""wxPython shopping list GUI mirroring the TUI actions."""

from __future__ import annotations

import threading
from typing import Any, Callable, Optional

from .list_session import ShoppingListSession


WXPYTHON_HINT = (
    "wxPython is required for the shopping list GUI.\n"
    "Install with:  venv/bin/pip install 'meijer-cli[gui]'"
)


class ShoppingListFrame:
    """Created after wx is imported so tests can skip without wxPython."""

    COLUMNS = (
        ("#", 50),
        ("Done", 60),
        ("Location", 90),
        ("Item", 360),
        ("Qty", 50),
        ("Match", 240),
    )
    COLUMN_KEYS = ("#", "done", "location", "item", "qty", "match")

    def __init__(self, wx, session: ShoppingListSession):
        self.wx = wx
        self.session = session
        self._busy = False
        self.frame = wx.Frame(None, title="Meijer Shopping List", size=(960, 640))
        self.panel = wx.Panel(self.frame)
        self._build()
        self._bind_keys()
        self.frame.Bind(wx.EVT_CLOSE, self.on_close)
        self.refresh_view()
        self._run_background(
            lambda: self.session.reload("Loaded shopping list", mark_clean=True)
        )

    def _build(self) -> None:
        wx = self.wx
        root = wx.BoxSizer(wx.VERTICAL)

        self.header = wx.StaticText(self.panel, label="Shopping List")
        font = self.header.GetFont()
        font.MakeBold()
        self.header.SetFont(font)
        self.store = wx.StaticText(self.panel, label="")
        root.Add(self.header, 0, wx.ALL, 8)
        root.Add(self.store, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.list = wx.ListCtrl(
            self.panel,
            style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.LC_HRULES,
        )
        for index, (title, width) in enumerate(self.COLUMNS):
            self.list.InsertColumn(index, title, width=width)
        self.list.Bind(wx.EVT_LIST_COL_CLICK, self.on_column_click)
        self.list.Bind(wx.EVT_LIST_ITEM_SELECTED, self.on_select)
        self.list.Bind(wx.EVT_LIST_ITEM_ACTIVATED, lambda evt: self.on_check(evt))
        root.Add(self.list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        self.message = wx.StaticText(self.panel, label="")
        root.Add(self.message, 0, wx.ALL, 8)

        buttons = wx.WrapSizer(wx.HORIZONTAL)
        self.btn_check = self._button(buttons, "Check  (Space)", self.on_check)
        self.btn_add = self._button(buttons, "Add  (a)", self.on_add)
        self.btn_delete = self._button(buttons, "Delete  (d)", self.on_delete)
        self.btn_defrag = self._button(buttons, "Defrag  (f)", self.on_defrag)
        self.btn_full = self._button(buttons, "Full search  (F)", self.on_full)
        self.btn_dedefrag = self._button(buttons, "Dedefrag item  (g)", self.on_dedefrag)
        self.btn_dedefrag_all = self._button(
            buttons, "Dedefrag all  (G)", self.on_dedefrag_all
        )
        self.btn_zig = wx.ToggleButton(self.panel, label="Zig  (z)")
        self.btn_zig.Bind(wx.EVT_TOGGLEBUTTON, self.on_zig)
        buttons.Add(self.btn_zig, 0, wx.ALL, 4)
        self.btn_reverse = wx.ToggleButton(self.panel, label="Reverse  (r)")
        self.btn_reverse.Bind(wx.EVT_TOGGLEBUTTON, self.on_reverse)
        buttons.Add(self.btn_reverse, 0, wx.ALL, 4)
        self.btn_save = self._button(buttons, "Save  (s)", self.on_save)
        self.btn_reload = self._button(buttons, "Reload  (u)", self.on_reload)
        self.btn_quit = self._button(buttons, "Quit  (q)", self.on_quit)
        root.Add(buttons, 0, wx.ALL | wx.EXPAND, 4)

        hint = wx.StaticText(
            self.panel,
            label="Click column headers to sort by data. Changes stay local until Save.",
        )
        root.Add(hint, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.panel.SetSizer(root)

    def _button(self, sizer, label: str, handler) -> Any:
        wx = self.wx
        button = wx.Button(self.panel, label=label)
        button.Bind(wx.EVT_BUTTON, handler)
        sizer.Add(button, 0, wx.ALL, 4)
        return button

    def _bind_keys(self) -> None:
        wx = self.wx
        self.frame.Bind(wx.EVT_CHAR_HOOK, self.on_char)

    def on_char(self, event) -> None:
        wx = self.wx
        if self._busy:
            event.Skip()
            return
        key = event.GetKeyCode()
        if key == wx.WXK_SPACE:
            self.on_check(event)
            return
        if key in (ord("a"), ord("A")):
            self.on_add(event)
            return
        if key in (ord("d"), ord("D")):
            self.on_delete(event)
            return
        if key == ord("f"):
            self.on_defrag(event)
            return
        if key == ord("F"):
            self.on_full(event)
            return
        if key == ord("g"):
            self.on_dedefrag(event)
            return
        if key == ord("G"):
            self.on_dedefrag_all(event)
            return
        if key in (ord("z"), ord("Z")):
            self.btn_zig.SetValue(not self.btn_zig.GetValue())
            self.on_zig(event)
            return
        if key in (ord("r"), ord("R")):
            self.btn_reverse.SetValue(not self.btn_reverse.GetValue())
            self.on_reverse(event)
            return
        if key in (ord("s"), ord("S")):
            self.on_save(event)
            return
        if key in (ord("u"), ord("U")):
            self.on_reload(event)
            return
        if key in (ord("q"), ord("Q"), wx.WXK_ESCAPE):
            self.on_quit(event)
            return
        if key == ord("?"):
            self.session.message = (
                "Space check   a add   d delete   f incremental defrag   "
                "F full product search   g dedefrag item   G dedefrag all   "
                "z zig-zag   r reverse   s save   "
                "u reload   q quit   click headers to sort"
            )
            self.refresh_view()
            return
        event.Skip()

    def on_select(self, event) -> None:
        index = event.GetIndex()
        if 0 <= index < len(self.session.items):
            self.session.selected = index
        event.Skip()

    def on_column_click(self, event) -> None:
        if self._busy:
            return
        column = event.GetColumn()
        if column < 0 or column >= len(self.COLUMN_KEYS):
            return
        self.session.sort_by_column(self.COLUMN_KEYS[column])
        self.refresh_view()

    def on_check(self, event) -> None:
        self._sync_selection()
        self.session.toggle_selected()
        self.refresh_view()

    def on_add(self, event) -> None:
        wx = self.wx
        dialog = wx.TextEntryDialog(self.frame, "Add item", "Add")
        if dialog.ShowModal() != wx.ID_OK:
            self.session.message = "Add cancelled"
            dialog.Destroy()
            self.refresh_view()
            return
        name = dialog.GetValue()
        dialog.Destroy()
        self.session.add_item(name)
        self.refresh_view()

    def on_delete(self, event) -> None:
        self._sync_selection()
        self.session.delete_selected()
        self.refresh_view()

    def on_defrag(self, event) -> None:
        self._run_background(lambda: self.session.defrag(full=False))

    def on_full(self, event) -> None:
        self._run_background(lambda: self.session.defrag(full=True))

    def on_dedefrag(self, event) -> None:
        self._sync_selection()
        self.session.dedefrag_selected()
        self.refresh_view()

    def on_dedefrag_all(self, event) -> None:
        self.session.dedefrag_all()
        self.refresh_view()

    def on_zig(self, event) -> None:
        self.session.zig = self.btn_zig.GetValue()
        self.session.resort(f"Zig-zag {'on' if self.session.zig else 'off'}")
        self.refresh_view()

    def on_reverse(self, event) -> None:
        self.session.reverse = self.btn_reverse.GetValue()
        self.session.resort(f"Reverse {'on' if self.session.reverse else 'off'}")
        self.refresh_view()

    def on_save(self, event) -> None:
        self._run_background(self.session.save)

    def on_reload(self, event) -> None:
        wx = self.wx
        if self.session.dirty:
            answer = wx.MessageBox(
                "Discard unsaved list changes and reload from Meijer?",
                "Reload",
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
                self.frame,
            )
            if answer != wx.YES:
                self.session.message = "Reload cancelled"
                self.refresh_view()
                return
        self._run_background(
            lambda: self.session.reload("Reloaded from server", mark_clean=True)
        )

    def on_quit(self, event) -> None:
        self.frame.Close()

    def on_close(self, event) -> None:
        wx = self.wx
        if self.session.dirty:
            answer = wx.MessageBox(
                "List has unsaved changes. Quit without saving?",
                "Quit",
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
                self.frame,
            )
            if answer != wx.YES:
                self.session.message = "Quit cancelled"
                self.refresh_view()
                event.Veto()
                return
        event.Skip()

    def _sync_selection(self) -> None:
        index = self.list.GetFirstSelected()
        if index >= 0:
            self.session.selected = index

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for widget in (
            self.btn_check,
            self.btn_add,
            self.btn_delete,
            self.btn_defrag,
            self.btn_full,
            self.btn_dedefrag,
            self.btn_dedefrag_all,
            self.btn_zig,
            self.btn_reverse,
            self.btn_save,
            self.btn_reload,
            self.btn_quit,
        ):
            widget.Enable(not busy)
        self.list.Enable(not busy)

    def _run_background(self, work: Callable[[], Any]) -> None:
        wx = self.wx
        if self._busy:
            return
        self._set_busy(True)
        self.session.message = "Working..."
        self.refresh_view()

        def runner():
            try:
                work()
            finally:
                wx.CallAfter(self._finish_background)

        threading.Thread(target=runner, daemon=True).start()

    def _finish_background(self) -> None:
        self._set_busy(False)
        self.refresh_view()

    def refresh_view(self) -> None:
        session = self.session
        dirty = "  * unsaved" if session.dirty else ""
        flags = []
        if session.zig:
            flags.append("zig")
        if session.reverse:
            flags.append("reverse")
        flag_text = f"  [{' '.join(flags)}]" if flags else ""
        self.header.SetLabel(
            f"Shopping List  {len(session.items)} items  "
            f"{session.checked_count()} checked{dirty}{flag_text}"
        )
        self.store.SetLabel(session.store_header())
        self.message.SetLabel(session.message or "")
        self.btn_zig.SetValue(session.zig)
        self.btn_reverse.SetValue(session.reverse)

        self.list.DeleteAllItems()
        for row in session.rows():
            index = self.list.InsertItem(self.list.GetItemCount(), str(row[0]))
            self.list.SetItem(index, 1, str(row[1]))
            self.list.SetItem(index, 2, str(row[2]))
            self.list.SetItem(index, 3, str(row[3]))
            self.list.SetItem(index, 4, str(row[4]))
            self.list.SetItem(index, 5, str(row[5]))
        if session.items:
            selected = min(session.selected, len(session.items) - 1)
            self.list.Select(selected)
            self.list.Focus(selected)
        self.frame.SetTitle(
            "Meijer Shopping List" + (" *" if session.dirty else "")
        )
        self.panel.Layout()


def run_shopping_list_gui(client: Any) -> None:
    """Launch the shopping list GUI."""
    try:
        import wx
    except ImportError as exc:
        raise RuntimeError(WXPYTHON_HINT) from exc

    session = ShoppingListSession(client)
    app = wx.App(False)
    ui = ShoppingListFrame(wx, session)
    ui.frame.Show()
    app.MainLoop()


def main(argv: Optional[list] = None) -> None:
    from meijer.cli.utils import get_meijer_client

    run_shopping_list_gui(get_meijer_client())


if __name__ == "__main__":
    main()
