"""Shopping-list chat protocol: 16-slot ring on Meijer list item names.

Each chat line is stored as a list item description::

    CH00+={deadbeef}{hello from meat}

The client displays the user id (any ASCII, max 8) as ``0xhunter2``. Slots CH00-CH15
form a circular buffer. Catch-up is the client's job; after 16 writes the
oldest slot is overwritten. ``flush`` deletes each chat protocol item one by
one (including a leftover ``/flush`` line) so checked-off grocery items stay.
A new joiner sees an empty ring. Clients that already have lines keep them
locally and mark them cleared.

``/channel #name`` and ``/title ...`` are written into a slot so every client
replaces the default ``#meijer`` name and the topic bar. The slot still shows
who sent the control write.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .app_config import format_chat_handle, normalize_chat_user_id
from .list_session import is_checked, item_name

SLOT_COUNT = 16
ITEM_DESCRIPTION_MAX = 80
CHANNEL_NAME = "#meijer"
CHANNEL_NAME_MAX = 24
CHAT_ITEM_RE = re.compile(
    r"^CH(?P<slot>\d{2})\+=\{(?P<user>[^}]*)\}\{(?P<message>.*)\}$",
    re.DOTALL,
)
CHANNEL_CMD_RE = re.compile(
    r"^/channel(?:\s+#?(?P<name>[^\s#]+))?$",
    re.IGNORECASE,
)
TITLE_CMD_RE = re.compile(
    r"^/title(?:\s+(?P<title>.*))?$",
    re.IGNORECASE,
)
FLUSH_CMD_RE = re.compile(r"^/flush$", re.IGNORECASE)
CHANNEL_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")


@dataclass(frozen=True)
class ChatLine:
    """One decoded ring-buffer slot."""

    slot: int
    user_id: str
    message: str
    raw: str
    item_id: Optional[Any] = None
    complete: bool = False

    @property
    def handle(self) -> str:
        try:
            return format_chat_handle(self.user_id)
        except ValueError:
            text = (self.user_id or "").strip()
            if text.startswith("0x"):
                return text
            return f"0x{text}" if text else "0x????????"

    def control(self) -> Optional[Tuple[str, str]]:
        """Return ``('channel'|'title'|'flush', value)`` for a control write."""
        return parse_control_message(self.message)


def normalize_channel_name(name: str) -> str:
    """Return ``#channel`` or raise ``ValueError``."""
    text = (name or "").strip()
    if text.startswith("#"):
        text = text[1:]
    text = text.strip()
    if not text or not CHANNEL_TOKEN_RE.match(text) or len(text) > CHANNEL_NAME_MAX:
        raise ValueError(
            f"channel must be 1-{CHANNEL_NAME_MAX} letters, digits, _ or -"
        )
    return f"#{text}"


def parse_control_message(message: str) -> Optional[Tuple[str, str]]:
    """Parse a slot body as ``/channel`` or ``/title``. Query forms return None."""
    text = (message or "").strip()
    channel_match = CHANNEL_CMD_RE.match(text)
    if channel_match and channel_match.group("name"):
        try:
            return ("channel", normalize_channel_name(channel_match.group("name")))
        except ValueError:
            return None
    title_match = TITLE_CMD_RE.match(text)
    if title_match and title_match.group("title") is not None:
        title = title_match.group("title").strip()
        if title:
            return ("title", title)
    if FLUSH_CMD_RE.match(text):
        return ("flush", "")
    return None


def format_control_notice(line: ChatLine) -> Optional[str]:
    """Human line naming who changed the channel or title."""
    control = parse_control_message(line.message)
    if control is None:
        return None
    kind, value = control
    if kind == "channel":
        return f"{line.handle} set channel {value}"
    if kind == "flush":
        return f"<{line.handle}> flushed chat"
    return f"{line.handle} set title: {value}"


def apply_controls(
    slots: Dict[int, ChatLine],
    after_slot: Optional[int] = None,
) -> Tuple[str, str]:
    """Walk the ring oldest-to-newest and apply the latest control writes."""
    channel = CHANNEL_NAME
    title = ""
    if not slots:
        return channel, title
    start = max(slots) if after_slot is None else after_slot
    for index in range(SLOT_COUNT):
        slot = (start + 1 + index) % SLOT_COUNT
        line = slots.get(slot)
        if line is None:
            continue
        control = parse_control_message(line.message)
        if control is None:
            continue
        kind, value = control
        if kind == "channel":
            channel = value
        elif kind == "title":
            title = value
    return channel, title


def chat_prefix(slot: int, user_id: str) -> str:
    """Description prefix including empty message braces, minus the closer."""
    normalized = normalize_chat_user_id(user_id)
    return f"CH{slot:02d}+={{{normalized}}}{{"


def max_message_len(user_id: str, description_max: int = ITEM_DESCRIPTION_MAX) -> int:
    """Characters left for the message after ``CHnn+={userid}{}``."""
    overhead = len(chat_prefix(0, user_id)) + 1  # closing }
    return max(0, description_max - overhead)


def encode_chat_item(
    slot: int,
    user_id: str,
    message: str,
    description_max: int = ITEM_DESCRIPTION_MAX,
) -> str:
    """Encode a slot write, truncating the message to the description limit."""
    if slot < 0 or slot >= SLOT_COUNT:
        raise ValueError(f"slot must be 0..{SLOT_COUNT - 1}")
    limit = max_message_len(user_id, description_max)
    text = (message or "").replace("}", "")
    if len(text) > limit:
        text = text[:limit]
    return f"{chat_prefix(slot, user_id)}{text}}}"


def parse_chat_item(item: Any) -> Optional[ChatLine]:
    """Parse a shopping-list item as a chat slot, or return None."""
    raw = item_name(item) if not isinstance(item, str) else item
    match = CHAT_ITEM_RE.match((raw or "").strip())
    if not match:
        return None
    slot = int(match.group("slot"))
    if slot < 0 or slot >= SLOT_COUNT:
        return None
    user = match.group("user") or ""
    if user[:2].lower() == "0x":
        user = user[2:]
    item_id = None
    complete = False
    if not isinstance(item, str):
        item_id = getattr(item, "list_item_id", None)
        complete = is_checked(item)
    return ChatLine(
        slot=slot,
        user_id=user,
        message=match.group("message") or "",
        raw=raw.strip(),
        item_id=item_id,
        complete=complete,
    )


def iter_chat_lines(items: Iterable[Any]) -> List[ChatLine]:
    """Every shopping-list item that is a chat protocol row, including duplicates."""
    lines: List[ChatLine] = []
    for item in items:
        line = parse_chat_item(item)
        if line is not None:
            lines.append(line)
    return lines


def collect_chat_lines(items: Iterable[Any]) -> Dict[int, ChatLine]:
    """Map slot number to the last matching chat item in ``items``."""
    slots: Dict[int, ChatLine] = {}
    for line in iter_chat_lines(items):
        slots[line.slot] = line
    return slots


def infer_next_slot(
    slots: Dict[int, ChatLine],
    last_written: Optional[int] = None,
) -> int:
    """Pick the next ring slot to overwrite."""
    if last_written is not None:
        return (last_written + 1) % SLOT_COUNT
    for slot in range(SLOT_COUNT):
        if slot not in slots:
            return slot
    for slot in range(SLOT_COUNT):
        if slots[slot].complete:
            return slot
    return 0


def changed_slots_in_ring_order(
    previous: Dict[int, ChatLine],
    current: Dict[int, ChatLine],
    after_slot: Optional[int],
) -> List[ChatLine]:
    """New or rewritten slots, ordered as a wrap after ``after_slot``."""
    changed: List[int] = []
    for slot, line in current.items():
        prior = previous.get(slot)
        if prior is None or prior.raw != line.raw:
            changed.append(slot)
    if not changed:
        return []
    if after_slot is None:
        ordered = sorted(changed)
    else:
        ordered = sorted(
            changed,
            key=lambda slot: (slot - after_slot - 1) % SLOT_COUNT,
        )
    return [current[slot] for slot in ordered]


def vanished_slots(
    previous: Dict[int, ChatLine],
    current: Dict[int, ChatLine],
) -> List[ChatLine]:
    """Slots that disappeared from the ring (deleted by ``/flush``)."""
    return [line for slot, line in previous.items() if slot not in current]


@dataclass
class FlushResult:
    """Outcome of ``/flush``: how many protocol items were deleted."""

    marked: int
    notice: Optional[ChatLine]
    lines: List[ChatLine]


class ChatSession:
    """Poll, send, and flush the CH00-CH15 shopping-list ring."""

    def __init__(self, client: Any, user_id: str):
        self.client = client
        self.user_id = normalize_chat_user_id(user_id)
        self.last_written: Optional[int] = None
        self.last_seen_slot: Optional[int] = None
        self.slots: Dict[int, ChatLine] = {}
        self.joined = False
        self.channel_name = CHANNEL_NAME
        self.title = ""
        self.vanished: List[ChatLine] = []

    @property
    def handle(self) -> str:
        return format_chat_handle(self.user_id)

    def max_message_len(self) -> int:
        return max_message_len(self.user_id)

    def _list_items(self) -> Sequence[Any]:
        listing = getattr(self.client, "list", None)
        if listing is None:
            return []
        getter = getattr(listing, "get", None)
        if getter is None:
            return []
        try:
            return getter(force_refresh=True) or []
        except TypeError:
            return getter() or []

    def snapshot(self) -> Dict[int, ChatLine]:
        return collect_chat_lines(self._list_items())

    def poll(self) -> List[ChatLine]:
        """Return newly observed lines. First call yields the current ring."""
        current = self.snapshot()
        if not self.joined:
            self.joined = True
            self.slots = current
            if current:
                self.last_seen_slot = max(current)
            self._apply_controls(current)
            self.vanished = []
            return [current[slot] for slot in sorted(current)]
        new_lines = changed_slots_in_ring_order(
            self.slots, current, self.last_seen_slot
        )
        self.vanished = vanished_slots(self.slots, current)
        self.slots = current
        if new_lines:
            self.last_seen_slot = new_lines[-1].slot
            for line in new_lines:
                self._apply_line_control(line)
        return new_lines

    def send(self, message: str) -> Tuple[bool, ChatLine]:
        """Write the next slot. Returns (ok, encoded line)."""
        text = (message or "").strip()
        if not text:
            raise ValueError("message is empty")
        current = self.snapshot()
        slot = infer_next_slot(current, self.last_written)
        encoded = encode_chat_item(slot, self.user_id, text)
        existing = current.get(slot)
        ok = self._write_slot(encoded, existing)
        parsed = parse_chat_item(encoded)
        line = ChatLine(
            slot=slot,
            user_id=self.user_id,
            message=parsed.message if parsed else text,
            raw=encoded,
            item_id=existing.item_id if existing else None,
            complete=False,
        )
        if ok:
            self.last_written = slot
            self.last_seen_slot = slot
            current[slot] = line
            self.slots = current
            self._apply_line_control(line)
        return ok, line

    def send_channel(self, name: str) -> Tuple[bool, ChatLine]:
        """Write ``/channel #name`` into the next slot and adopt it locally."""
        return self.send(f"/channel {normalize_channel_name(name)}")

    def send_title(self, title: str) -> Tuple[bool, ChatLine]:
        """Write ``/title ...`` into the next slot and adopt it locally."""
        text = (title or "").strip()
        if not text:
            raise ValueError("title is empty")
        return self.send(f"/title {text}")

    def flush(self) -> FlushResult:
        """Delete each chat row individually. Never bulk-clear the grocery list."""
        notice = ChatLine(
            slot=-1,
            user_id=self.user_id,
            message="/flush",
            raw="",
        )
        listing = getattr(self.client, "list", None)
        if listing is None:
            return FlushResult(0, notice, [])
        marked = 0
        flushed: List[ChatLine] = []
        for line in iter_chat_lines(self._list_items()):
            if line.item_id is None:
                continue
            if listing.delete_item(str(line.item_id)):
                marked += 1
                flushed.append(line)
        self.slots = {}
        self.vanished = flushed
        self.last_written = None
        self.last_seen_slot = None
        return FlushResult(marked, notice, flushed)

    def set_nick(self, user_id: str) -> str:
        self.user_id = normalize_chat_user_id(user_id)
        return self.handle

    def _apply_line_control(self, line: ChatLine) -> None:
        control = parse_control_message(line.message)
        if control is None:
            return
        kind, value = control
        if kind == "channel":
            self.channel_name = value
        elif kind == "title":
            self.title = value

    def _apply_controls(
        self,
        slots: Dict[int, ChatLine],
        after_slot: Optional[int] = None,
    ) -> None:
        self.channel_name, self.title = apply_controls(slots, after_slot=after_slot)

    def _write_slot(self, encoded: str, existing: Optional[ChatLine]) -> bool:
        listing = getattr(self.client, "list", None)
        if listing is None:
            return False
        if existing is not None and existing.item_id is not None:
            updated = listing.update_item(
                existing.item_id, itemDescription=encoded
            )
            if updated and existing.complete:
                listing.mark_as_not_completed(str(existing.item_id))
            return bool(updated)
        return bool(listing.add(encoded))
