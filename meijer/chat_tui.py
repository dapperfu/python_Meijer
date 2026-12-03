"""Irssi-style TUI for Meijer list chat."""

from __future__ import annotations

import curses
import sys
import time
from dataclasses import dataclass, field
from typing import Any, List, Optional, Sequence

from .app_config import format_chat_handle, set_chat_user_id
from .chat import (
    CHANNEL_NAME,
    SLOT_COUNT,
    ChatLine,
    ChatSession,
    format_control_notice,
)

POLL_MS = 2000
HELP_TEXT = (
    "Meijer list chat — 16-slot ring on the shopping list "
    f"({CHANNEL_NAME} by default). Keys like irssi: "
    "Enter send  ^P/^N or M-1/M-2 windows  PgUp/PgDn scroll  "
    "^A/^E/^U/^K/^W line edit  Up/Down history  Tab nick  "
    "^L redraw  ^C or /quit.  Commands: /channel /title /flush "
    "/nick /clear /help /quit"
)


@dataclass
class LogEntry:
    """One status or chat row, with flush coloring hints."""

    text: str
    style: str = "normal"
    slot: Optional[int] = None

    def __contains__(self, item: object) -> bool:
        return item in self.text

    def startswith(self, prefix: str, *args: Any, **kwargs: Any) -> bool:
        return self.text.startswith(prefix, *args, **kwargs)

    def __getitem__(self, key: Any) -> str:
        return self.text[key]


@dataclass
class InputLine:
    """Readline-ish input used by the irssi prompt."""

    text: str = ""
    cursor: int = 0
    history: List[str] = field(default_factory=list)
    history_index: Optional[int] = None
    draft: str = ""

    def insert(self, ch: str) -> None:
        self.text = self.text[: self.cursor] + ch + self.text[self.cursor :]
        self.cursor += len(ch)

    def backspace(self) -> None:
        if self.cursor <= 0:
            return
        self.text = self.text[: self.cursor - 1] + self.text[self.cursor :]
        self.cursor -= 1

    def delete(self) -> None:
        if self.cursor >= len(self.text):
            return
        self.text = self.text[: self.cursor] + self.text[self.cursor + 1 :]

    def left(self) -> None:
        self.cursor = max(0, self.cursor - 1)

    def right(self) -> None:
        self.cursor = min(len(self.text), self.cursor + 1)

    def home(self) -> None:
        self.cursor = 0

    def end(self) -> None:
        self.cursor = len(self.text)

    def kill_line(self) -> None:
        self.text = ""
        self.cursor = 0

    def kill_to_end(self) -> None:
        self.text = self.text[: self.cursor]

    def kill_word(self) -> None:
        if self.cursor <= 0:
            return
        end = self.cursor
        start = end
        while start > 0 and self.text[start - 1].isspace():
            start -= 1
        while start > 0 and not self.text[start - 1].isspace():
            start -= 1
        self.text = self.text[:start] + self.text[end:]
        self.cursor = start

    def complete_nick(self, handles: Sequence[str]) -> None:
        if not handles:
            return
        start = self.text.rfind(" ", 0, self.cursor) + 1
        prefix = self.text[start : self.cursor]
        if prefix.startswith("/"):
            return
        matches = [h for h in handles if h.lower().startswith(prefix.lower())]
        if not matches:
            return
        match = matches[0]
        suffix = ": " if start == 0 else " "
        self.text = self.text[:start] + match + suffix + self.text[self.cursor :]
        self.cursor = start + len(match) + len(suffix)

    def push_history(self) -> str:
        line = self.text
        if line.strip():
            self.history.append(line)
        self.history_index = None
        self.draft = ""
        self.text = ""
        self.cursor = 0
        return line

    def history_up(self) -> None:
        if not self.history:
            return
        if self.history_index is None:
            self.draft = self.text
            self.history_index = len(self.history) - 1
        elif self.history_index > 0:
            self.history_index -= 1
        self.text = self.history[self.history_index]
        self.cursor = len(self.text)

    def history_down(self) -> None:
        if self.history_index is None:
            return
        if self.history_index < len(self.history) - 1:
            self.history_index += 1
            self.text = self.history[self.history_index]
        else:
            self.history_index = None
            self.text = self.draft
        self.cursor = len(self.text)


class ChatTUI:
    """Two-window irssi mock: (status) and #meijer over the list ring."""

    def __init__(self, session: ChatSession):
        self.session = session
        self.input = InputLine()
        self.status_lines: List[LogEntry] = []
        self.chat_lines: List[LogEntry] = []
        self.window = 2
        self.scroll = 0
        self.running = True
        self.last_error = ""

    def log_status(self, text: str, style: str = "notice") -> None:
        self.status_lines.append(LogEntry(self._stamp(text), style=style))

    def log_chat(self, line: ChatLine, outgoing: bool = False) -> None:
        notice = format_control_notice(line)
        if notice:
            style = "flush_notice" if line.control() == ("flush", "") else "notice"
            stamped = self._stamp(f"CH{line.slot:02d} -!- {notice}")
            self.chat_lines.append(LogEntry(stamped, style=style, slot=line.slot))
            self.status_lines.append(LogEntry(stamped, style=style, slot=line.slot))
            return
        marker = "-!-" if outgoing else ""
        body = f"<{line.handle}> {line.message}"
        if marker:
            body = f"{marker} {body}"
        self.chat_lines.append(
            LogEntry(
                self._stamp(f"CH{line.slot:02d} {body}"),
                style="chat",
                slot=line.slot,
            )
        )

    def log_flush_notice(self, handle: Optional[str] = None) -> None:
        who = f"<{handle}>" if handle else "<>"
        stamped = self._stamp(f"-!- {who} flushed chat")
        entry = LogEntry(stamped, style="flush_notice")
        self.chat_lines.append(entry)
        self.status_lines.append(entry)

    def apply_flush(self, handle: Optional[str] = None) -> None:
        """Bold already-seen lines; do not replay deleted ring history."""
        for entry in self.chat_lines:
            if entry.style != "flush_notice":
                entry.style = "cleared"
        if not self.chat_lines or self.chat_lines[-1].style != "flush_notice":
            self.log_flush_notice(handle)

    def visible_log(self) -> List[str]:
        return self.status_lines if self.window == 1 else self.chat_lines

    def handles(self) -> List[str]:
        seen = [self.session.handle]
        for line in self.session.slots.values():
            if line.handle not in seen:
                seen.append(line.handle)
        return seen

    def submit(self) -> None:
        raw = self.input.push_history()
        line = raw.strip()
        if not line:
            return
        if line.startswith("/"):
            self._command(line)
            return
        self._send(line)

    def _command(self, line: str) -> None:
        parts = line.split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
        if cmd in {"/quit", "/q", "/exit"}:
            self.running = False
            return
        if cmd in {"/help", "/h"}:
            self.log_status(HELP_TEXT)
            return
        if cmd == "/clear":
            if self.window == 1:
                self.status_lines.clear()
            else:
                self.chat_lines.clear()
            self.scroll = 0
            return
        if cmd == "/flush":
            try:
                result = self.session.flush()
            except Exception as exc:
                self.last_error = str(exc)
                self.log_status(f"flush failed: {exc}")
                return
            handle = result.notice.handle if result.notice else self.session.handle
            self.apply_flush(handle)
            self.log_status(f"flush: removed {result.marked} chat slot(s)")
            return
        if cmd in {"/nick", "/user"}:
            if not arg:
                self.log_status(f"your nick is {self.session.handle}")
                return
            try:
                handle = self.session.set_nick(arg)
                set_chat_user_id(self.session.user_id)
            except ValueError as exc:
                self.log_status(str(exc))
                return
            self.log_status(f"you're now {handle}")
            return
        if cmd in {"/channel", "/chan"}:
            if not arg:
                self.log_status(f"channel is {self.session.channel_name}")
                return
            self._send_control("channel", arg)
            return
        if cmd in {"/title", "/topic"}:
            if not arg:
                title = self.session.title or "(none)"
                self.log_status(f"title is {title}")
                return
            self._send_control("title", arg)
            return
        if cmd in {"/window", "/win"}:
            current = self.session.channel_name.lstrip("#").lower()
            if arg in {"1", "status"}:
                self.window = 1
            elif arg in {"2", "chat", "meijer", CHANNEL_NAME.lstrip("#"), current}:
                self.window = 2
            self.scroll = 0
            return
        self.log_status(f"unknown command {cmd} — try /help")

    def _send_control(self, kind: str, arg: str) -> None:
        try:
            if kind == "channel":
                ok, line = self.session.send_channel(arg)
            else:
                ok, line = self.session.send_title(arg)
        except Exception as exc:
            self.last_error = str(exc)
            self.log_status(f"{kind} failed: {exc}")
            return
        if ok:
            self.log_chat(line, outgoing=True)
        else:
            self.log_status(f"{kind} failed: shopping list write rejected")

    def _send(self, text: str) -> None:
        try:
            ok, line = self.session.send(text)
        except Exception as exc:
            self.last_error = str(exc)
            self.log_status(f"send failed: {exc}")
            return
        if ok:
            self.log_chat(line, outgoing=True)
        else:
            self.log_status("send failed: shopping list write rejected")

    def poll(self) -> None:
        try:
            new_lines = self.session.poll()
        except Exception as exc:
            self.last_error = str(exc)
            self.log_status(f"poll failed: {exc}")
            return
        for line in new_lines:
            if line.user_id == self.session.user_id and line.slot == self.session.last_written:
                continue
            self.log_chat(line)
        if self.session.vanished:
            self.apply_flush()

    @staticmethod
    def _stamp(text: str) -> str:
        return f"{time.strftime('%H:%M')} {text}"


def _pair(stdscr: Any, fg: int, bg: int, idx: int) -> int:
    try:
        curses.init_pair(idx, fg, bg)
    except curses.error:
        curses.init_pair(idx, curses.COLOR_WHITE, curses.COLOR_BLACK)
    return curses.color_pair(idx)


def _run_curses(stdscr: Any, tui: ChatTUI) -> None:
    curses.curs_set(1)
    curses.use_default_colors()
    stdscr.nodelay(True)
    stdscr.keypad(True)
    stdscr.timeout(200)

    bar = _pair(stdscr, curses.COLOR_WHITE, curses.COLOR_BLUE, 1)
    topic = _pair(stdscr, curses.COLOR_BLACK, curses.COLOR_CYAN, 2)
    nick = _pair(stdscr, curses.COLOR_CYAN, -1, 3)
    dim = _pair(stdscr, curses.COLOR_BLUE, -1, 4)
    last_poll = 0.0
    tui.log_status(HELP_TEXT)
    tui.poll()
    tui.log_status(f"joined {tui.session.channel_name} as {tui.session.handle}")

    while tui.running:
        now = time.time()
        if (now - last_poll) * 1000 >= POLL_MS:
            tui.poll()
            last_poll = now
        _draw(stdscr, tui, bar, topic, nick, dim)
        key = stdscr.getch()
        if key == -1:
            continue
        if key == 27:
            stdscr.nodelay(True)
            nxt = stdscr.getch()
            if nxt in (ord("1"),):
                tui.window = 1
                tui.scroll = 0
                continue
            if nxt in (ord("2"),):
                tui.window = 2
                tui.scroll = 0
                continue
            if nxt != -1:
                continue
        _handle_key(tui, key)


def _draw(stdscr: Any, tui: ChatTUI, bar: int, topic: int, nick: int, dim: int) -> None:
    stdscr.erase()
    height, width = stdscr.getmaxyx()
    width = max(width, 1)
    title = tui.session.title or "Meijer list chat"
    topic_text = (
        f" {tui.session.channel_name} | {title} | "
        f"CH00-CH{SLOT_COUNT - 1:02d} ring | {tui.session.handle} | "
        f"{tui.session.max_message_len()} char msgs"
    )
    _add_line(stdscr, 0, topic_text, width, topic)

    log = tui.visible_log()
    body_h = max(1, height - 3)
    if tui.scroll:
        end = max(0, len(log) - tui.scroll)
    else:
        end = len(log)
    start = max(0, end - body_h)
    visible = log[start:end]
    for row, entry in enumerate(visible, start=1):
        text = entry.text if isinstance(entry, LogEntry) else str(entry)
        style = entry.style if isinstance(entry, LogEntry) else ""
        attr = 0
        if style in {"cleared", "flush_notice"}:
            attr = dim | curses.A_BOLD
        elif style in {"notice"} or "-!-" in text or "flush:" in text or "joined" in text:
            attr = dim
        elif text[6:].startswith("<") or " <" in text[:20]:
            attr = nick
        _add_line(stdscr, row, text, width, attr)

    win_name = "(status)" if tui.window == 1 else tui.session.channel_name
    act = "1,2" if tui.status_lines and tui.chat_lines else str(tui.window)
    status = (
        f" [{time.strftime('%H:%M')}] [{tui.session.handle}(+)] "
        f"[{tui.window}:{win_name}] [Act: {act}]"
    )
    if tui.last_error:
        status += f" [{tui.last_error[:24]}]"
    _add_line(stdscr, height - 2, status, width, bar)

    prompt_tag = f"[{tui.session.channel_name}] "
    prompt = f"{prompt_tag}{tui.input.text}"
    _add_line(stdscr, height - 1, prompt, width, 0)
    cursor_x = min(width - 1, len(prompt_tag) + tui.input.cursor)
    try:
        stdscr.move(height - 1, cursor_x)
    except curses.error:
        pass
    stdscr.refresh()


def _add_line(stdscr: Any, y: int, text: str, width: int, attr: int) -> None:
    padded = (text + " " * width)[:width]
    try:
        stdscr.addstr(y, 0, padded, attr)
    except curses.error:
        pass


def _handle_key(tui: ChatTUI, key: int) -> None:
    inp = tui.input
    if key in (3,):  # ^C
        tui.running = False
        return
    if key in (10, 13, curses.KEY_ENTER):
        tui.submit()
        return
    if key in (12,):  # ^L
        return
    if key in (16,):  # ^P previous window
        tui.window = 1 if tui.window == 2 else 2
        tui.scroll = 0
        return
    if key in (14,):  # ^N next window
        tui.window = 2 if tui.window == 1 else 1
        tui.scroll = 0
        return
    if key == 1:  # ^A
        inp.home()
        return
    if key == 5:  # ^E
        inp.end()
        return
    if key == 21:  # ^U
        inp.kill_line()
        return
    if key == 11:  # ^K
        inp.kill_to_end()
        return
    if key == 23:  # ^W
        inp.kill_word()
        return
    if key in (2, curses.KEY_LEFT):
        inp.left()
        return
    if key in (6, curses.KEY_RIGHT):
        inp.right()
        return
    if key in (curses.KEY_HOME,):
        inp.home()
        return
    if key in (curses.KEY_END,):
        inp.end()
        return
    if key in (curses.KEY_BACKSPACE, 127, 8):
        inp.backspace()
        return
    if key in (curses.KEY_DC,):
        inp.delete()
        return
    if key in (curses.KEY_UP,):
        inp.history_up()
        return
    if key in (curses.KEY_DOWN,):
        inp.history_down()
        return
    if key in (curses.KEY_PPAGE,):
        tui.scroll = min(len(tui.visible_log()), tui.scroll + 10)
        return
    if key in (curses.KEY_NPAGE,):
        tui.scroll = max(0, tui.scroll - 10)
        return
    if key == 9:  # Tab
        inp.complete_nick(tui.handles())
        return
    if key == 27:  # Meta / Esc then digit
        return
    if 32 <= key <= 126:
        inp.insert(chr(key))


def run_chat_tui(client: Any, user_id: str) -> None:
    """Launch the irssi-style chat TUI."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise RuntimeError("meijer chat needs a tty")
    tui = ChatTUI(ChatSession(client, user_id))
    curses.wrapper(_run_curses, tui)
