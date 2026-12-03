"""Shopping list terminal UI."""

from __future__ import annotations

import sys
import termios
import tty
from typing import Any

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.table import Table

from .list_session import ShoppingListSession, is_checked, item_name


def _item_name(item: Any) -> str:
    return item_name(item)


class ShoppingListTUI:
    """Arrow-key list with local reorder until save."""

    def __init__(self, client: Any):
        self.session = ShoppingListSession(client)
        self.console = Console()
        self.status = (
            "Space toggle  a add  d delete  f defrag  F full-search  "
            "z zig  r reverse  g dedefrag  G dedefrag-all  "
            "s save  u reload  q quit"
        )

    @property
    def client(self) -> Any:
        return self.session.client

    @property
    def items(self):
        return self.session.items

    @items.setter
    def items(self, value):
        self.session.items = list(value)

    @property
    def selected(self) -> int:
        return self.session.selected

    @selected.setter
    def selected(self, value: int) -> None:
        self.session.selected = value

    @property
    def dirty(self) -> bool:
        return self.session.dirty

    @dirty.setter
    def dirty(self, value: bool) -> None:
        self.session.dirty = value

    @property
    def zig(self) -> bool:
        return self.session.zig

    @zig.setter
    def zig(self, value: bool) -> None:
        self.session.zig = value

    @property
    def reverse(self) -> bool:
        return self.session.reverse

    @reverse.setter
    def reverse(self, value: bool) -> None:
        self.session.reverse = value

    @property
    def store_id(self):
        return self.session.store_id

    @store_id.setter
    def store_id(self, value):
        self.session.store_id = value

    @property
    def store_address(self):
        return self.session.store_address

    @store_address.setter
    def store_address(self, value):
        self.session.store_address = value

    @property
    def message(self) -> str:
        return self.session.message

    @message.setter
    def message(self, value: str) -> None:
        self.session.message = value

    def run(self) -> None:
        """Load the list and enter the key loop."""
        self._reload("Loaded shopping list", mark_clean=True)
        try:
            while True:
                try:
                    self._draw()
                    key = self._read_key()
                    if not self._handle_key(key):
                        break
                except KeyboardInterrupt:
                    if not self._quit():
                        break
        finally:
            self.console.print("\n👋 Bye")

    def _load_store_info(self) -> None:
        self.session.load_store_info()

    def _reload(self, message: str = "", mark_clean: bool = False) -> None:
        self.session.reload(message, mark_clean=mark_clean)

    def _draw(self) -> None:
        self.console.clear()
        completed = self.session.checked_count()
        dirty = "  [yellow]* unsaved[/yellow]" if self.dirty else ""
        flags = []
        if self.zig:
            flags.append("zig")
        if self.reverse:
            flags.append("reverse")
        flag_text = f"  [{' '.join(flags)}]" if flags else ""
        store_line = self._store_header()
        header = Panel(
            f"[bold]Shopping List[/bold]  {len(self.items)} items  "
            f"{completed} checked{dirty}{flag_text}\n{store_line}",
            border_style="cyan",
            padding=(0, 1),
        )
        self.console.print(header)

        table = Table(
            box=box.SIMPLE,
            show_header=True,
            header_style="bold",
            expand=True,
            pad_edge=False,
        )
        table.add_column("", width=1, no_wrap=True)
        table.add_column("X", width=3, justify="center", no_wrap=True)
        table.add_column("#", width=4, justify="right", no_wrap=True)
        table.add_column("Item", ratio=1)
        table.add_column("Qty", width=5, justify="right")

        if not self.items:
            table.add_row("", "", "", "[dim]List is empty — press a to add[/dim]", "")
        else:
            start, end = self._visible_range()
            for index in range(start, end):
                item = self.items[index]
                cursor = ">" if index == self.selected else " "
                checked = "X" if is_checked(item) else ""
                style = "bold reverse" if index == self.selected else ""
                qty = str(getattr(item, "quantity", 1) or 1)
                table.add_row(
                    cursor,
                    checked,
                    str(index + 1),
                    item_name(item),
                    qty,
                    style=style,
                )

        self.console.print(table)
        if self.message:
            self.console.print(Panel(self.message, border_style="yellow", padding=(0, 1)))
        self.console.print(f"[dim]{self.status}[/dim]")

    def _store_header(self) -> str:
        text = self.session.store_header()
        if text.startswith("Store: not set"):
            return f"[dim]{text}[/dim]"
        return text

    def _visible_range(self) -> tuple[int, int]:
        if not self.items:
            return 0, 0
        height = max(8, self.console.size.height - 12)
        start = max(0, self.selected - height // 2)
        end = min(len(self.items), start + height)
        start = max(0, end - height)
        return start, end

    def _handle_key(self, key: str) -> bool:
        if key in {"q", "Q", "\x03"}:
            return self._quit()
        if key in {"\x1b[A", "k", "K"}:
            if self.items:
                self.selected = (self.selected - 1) % len(self.items)
            return True
        if key in {"\x1b[B", "j", "J"}:
            if self.items:
                self.selected = (self.selected + 1) % len(self.items)
            return True
        if key == " ":
            self._toggle_selected()
            return True
        if key in {"a", "A"}:
            self._add_item()
            return True
        if key in {"d", "D"}:
            self._delete_selected()
            return True
        if key == "f":
            self._defrag(full=False)
            return True
        if key == "F":
            self._defrag(full=True)
            return True
        if key == "g":
            self.session.dedefrag_selected()
            return True
        if key == "G":
            self.session.dedefrag_all()
            return True
        if key in {"z", "Z"}:
            self.session.toggle_zig()
            return True
        if key in {"r", "R"}:
            self.session.toggle_reverse()
            return True
        if key in {"s", "S"}:
            self._save()
            return True
        if key in {"u", "U"}:
            self._reload_from_server()
            return True
        if key == "?":
            self.message = (
                "↑/↓ or j/k move   space check   a add   d delete   "
                "f incremental defrag   F full product search   "
                "g dedefrag item   G dedefrag list   "
                "z zig-zag   r reverse   s save   u reload   q quit"
            )
            return True
        return True

    def _quit(self) -> bool:
        if not self.dirty:
            return False
        if self._confirm_discard("List has unsaved changes. Quit without saving?"):
            return False
        self.message = "Quit cancelled"
        return True

    def _confirm_discard(self, prompt: str) -> bool:
        self.console.print()
        try:
            return Confirm.ask(prompt, default=False)
        except (EOFError, KeyboardInterrupt):
            return False

    def _reload_from_server(self) -> None:
        if self.dirty and not self._confirm_discard(
            "Discard unsaved list changes and reload from Meijer?"
        ):
            self.message = "Reload cancelled"
            return
        self._reload("Reloaded from server", mark_clean=True)

    def _mark_dirty(self) -> None:
        self.session.mark_dirty()

    def _resort(self, message: str) -> None:
        self.session.resort(message)

    def _defrag(self, full: bool = False) -> None:
        missing = self.session.missing_location_count()
        if full:
            self.console.print(
                "\n[yellow]Full product search for every item "
                "(list is not written until save)...[/yellow]"
            )
        elif missing:
            self.console.print(
                f"\n[yellow]Looking up {missing} new item(s) without aisle data "
                f"(skipping {len(self.items) - missing} already encoded)...[/yellow]"
            )
        self.session.defrag(full=full)

    def _save(self) -> None:
        if not self.dirty:
            self.message = "Nothing to save"
            return
        self.console.print("\n[yellow]Writing shopping list to Meijer...[/yellow]")
        self.session.save()

    def _toggle_selected(self) -> None:
        self.session.toggle_selected()

    def _add_item(self) -> None:
        self.console.print()
        try:
            name = Prompt.ask("Add item").strip()
        except (EOFError, KeyboardInterrupt):
            self.message = "Add cancelled"
            return
        self.session.add_item(name)

    def _delete_selected(self) -> None:
        self.session.delete_selected()

    @staticmethod
    def _is_checked(item: Any) -> bool:
        return is_checked(item)

    @staticmethod
    def _set_checked(item: Any, checked: bool) -> None:
        from .list_session import set_checked

        set_checked(item, checked)

    @staticmethod
    def _read_key() -> str:
        """Read one key or arrow sequence from the terminal."""
        if not sys.stdin.isatty():
            line = sys.stdin.readline()
            return line[:1] if line else "q"
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            first = sys.stdin.read(1)
            if first != "\x1b":
                return first
            rest = sys.stdin.read(2)
            return first + rest
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)


def run_shopping_list_tui(client: Any) -> None:
    """Launch the shopping list TUI."""
    ShoppingListTUI(client).run()
