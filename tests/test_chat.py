"""Tests for shopping-list chat protocol and irssi input handling."""

from unittest.mock import Mock, patch

import pytest

from meijer.chat import (
    CHANNEL_NAME,
    ITEM_DESCRIPTION_MAX,
    SLOT_COUNT,
    ChatSession,
    apply_controls,
    changed_slots_in_ring_order,
    collect_chat_lines,
    encode_chat_item,
    format_control_notice,
    infer_next_slot,
    max_message_len,
    vanished_slots,
    normalize_channel_name,
    parse_chat_item,
    parse_control_message,
)
from meijer.chat_tui import ChatTUI, InputLine


def _item(item_id, name, checked=False):
    item = Mock()
    item.list_item_id = item_id
    item.name = name
    item.item_description = name
    item.is_complete = checked
    item.checked = checked
    return item


def test_encode_and_parse_roundtrip():
    raw = encode_chat_item(0, "deadbeef", "hello from meat")
    assert raw == "CH00+={deadbeef}{hello from meat}"
    line = parse_chat_item(raw)
    assert line is not None
    assert line.slot == 0
    assert line.user_id == "deadbeef"
    assert line.handle == "0xdeadbeef"
    assert line.message == "hello from meat"


def test_parse_accepts_0x_in_stored_user():
    line = parse_chat_item("CH15+={0xCAFEBABE}{hi}")
    assert line is not None
    assert line.slot == 15
    assert line.user_id == "CAFEBABE"
    assert line.handle == "0xCAFEBABE"


def test_literary_and_ascii_handles():
    assert encode_chat_item(0, "hunter2", "pw") == "CH00+={hunter2}{pw}"
    assert parse_chat_item("CH01+={*******}{redacted}").handle == "0x*******"
    assert parse_chat_item("CH02+={ipsum}{lorem}").handle == "0xipsum"
    assert encode_chat_item(3, "0xMeat!", "hi") == "CH03+={Meat!}{hi}"


def test_message_truncated_to_description_limit():
    limit = max_message_len("deadbeef")
    raw = encode_chat_item(3, "0xDEADBEEF", "x" * (limit + 20))
    assert len(raw) <= ITEM_DESCRIPTION_MAX
    line = parse_chat_item(raw)
    assert line is not None
    assert len(line.message) == limit


def test_infer_next_slot_fills_gaps_then_wraps():
    slots = collect_chat_lines(
        [
            _item(1, "CH00+={aaaaaaa1}{one}"),
            _item(2, "CH01+={aaaaaaa1}{two}"),
        ]
    )
    assert infer_next_slot(slots) == 2
    assert infer_next_slot(slots, last_written=1) == 2
    assert infer_next_slot(slots, last_written=15) == 0


def test_infer_next_slot_prefers_flushed_when_full():
    items = [
        _item(i, f"CH{i:02d}+={{aaaaaaa1}}{{m{i}}}", checked=(i == 4))
        for i in range(SLOT_COUNT)
    ]
    slots = collect_chat_lines(items)
    assert infer_next_slot(slots) == 4


def test_changed_slots_wrap_after_last_seen():
    previous = collect_chat_lines([_item(1, "CH14+={aa}{old}")])
    current = collect_chat_lines(
        [
            _item(1, "CH14+={aa}{old}"),
            _item(2, "CH15+={bb}{a}"),
            _item(3, "CH00+={cc}{b}"),
            _item(4, "CH01+={dd}{c}"),
        ]
    )
    lines = changed_slots_in_ring_order(previous, current, after_slot=14)
    assert [line.slot for line in lines] == [15, 0, 1]


def test_session_poll_then_send_updates_existing_slot():
    items = [_item(10, "CH00+={cafebabe}{hi}", checked=True)]
    client = Mock()
    client.list.get.return_value = items
    client.list.update_item.return_value = True
    client.list.mark_as_not_completed.return_value = True
    client.list.add.return_value = True

    session = ChatSession(client, "deadbeef")
    first = session.poll()
    assert len(first) == 1
    assert first[0].handle == "0xcafebabe"

    ok, line = session.send("from meat")
    assert ok is True
    assert line.slot == 1
    assert line.raw == "CH01+={deadbeef}{from meat}"
    client.list.add.assert_called_once_with("CH01+={deadbeef}{from meat}")


def test_session_overwrite_uncompletes_flushed_slot():
    items = [_item(10, "CH00+={aaaaaaa1}{old}", checked=True)]
    client = Mock()
    client.list.get.return_value = items
    client.list.update_item.return_value = True
    client.list.mark_as_not_completed.return_value = True

    session = ChatSession(client, "deadbeef")
    session.last_written = 15
    ok, line = session.send("new")
    assert ok is True
    assert line.slot == 0
    client.list.update_item.assert_called_once_with(
        10, itemDescription="CH00+={deadbeef}{new}"
    )
    client.list.mark_as_not_completed.assert_called_once_with("10")


def test_session_flush_marks_chat_slots_only():
    items = [
        _item(1, "CH00+={deadbeef}{hi}"),
        _item(2, "milk", checked=True),
        _item(3, "CH02+={cafebabe}{yo}"),
        _item(4, "CH03+={deadbeef}{/flush}"),
        _item(5, "CH00+={aaaaaaa1}{dup}"),
    ]
    client = Mock()
    client.list.get.return_value = items
    client.list.delete_item.return_value = True

    session = ChatSession(client, "deadbeef")
    result = session.flush()
    assert result.marked == 4
    assert result.notice is not None
    assert result.notice.message == "/flush"
    assert session.slots == {}
    assert [call.args[0] for call in client.list.delete_item.call_args_list] == [
        "1",
        "3",
        "4",
        "5",
    ]
    client.list.add.assert_not_called()
    client.list.clear_list.assert_not_called()


def test_input_line_irssi_edits():
    line = InputLine(text="hello world", cursor=11)
    line.kill_word()
    assert line.text == "hello "
    line.home()
    line.kill_to_end()
    assert line.text == ""
    line.insert("abc")
    line.left()
    line.backspace()
    assert line.text == "ac"
    assert line.cursor == 1


def test_tui_flush_and_nick_commands():
    client = Mock()
    client.list.get.return_value = []
    client.list.delete_item.return_value = True
    tui = ChatTUI(ChatSession(client, "deadbeef"))
    with patch("meijer.chat_tui.set_chat_user_id"):
        tui.input.text = "/nick cafebabe"
        tui.submit()
    assert tui.session.handle == "0xcafebabe"
    tui.input.text = "/flush"
    tui.submit()
    assert any("<0xcafebabe> flushed chat" in row for row in tui.chat_lines)
    assert any("flush: removed" in row for row in tui.status_lines)
    assert any(row.style == "flush_notice" for row in tui.chat_lines)


def test_tui_flush_bolds_cached_and_drops_ring():
    cached = _item(1, "CH00+={aaaaaaa1}{seen}")
    unseen = _item(2, "CH02+={bbbbbbb2}{missed}")
    client = Mock()
    client.list.get.return_value = [cached]
    client.list.delete_item.return_value = True
    tui = ChatTUI(ChatSession(client, "deadbeef"))
    tui.poll()
    assert tui.chat_lines[0].style == "chat"
    client.list.get.return_value = [cached, unseen]
    tui.input.text = "/flush"
    tui.submit()
    assert tui.chat_lines[0].style == "cleared"
    assert tui.chat_lines[0].slot == 0
    assert not any(entry.slot == 2 for entry in tui.chat_lines)
    assert any(entry.style == "flush_notice" for entry in tui.chat_lines)
    client.list.delete_item.assert_any_call("1")
    client.list.delete_item.assert_any_call("2")


def test_poll_detects_remote_flush_deletes():
    previous = collect_chat_lines([_item(1, "CH00+={aa}{old}")])
    assert vanished_slots(previous, {})[0].slot == 0

    items = [_item(1, "CH00+={cafebabe}{hi}")]
    client = Mock()
    client.list.get.return_value = items
    tui = ChatTUI(ChatSession(client, "deadbeef"))
    tui.poll()
    client.list.get.return_value = [_item(2, "milk")]
    tui.poll()
    assert any("<> flushed chat" in row for row in tui.chat_lines)
    assert tui.chat_lines[0].style == "cleared"


def test_tui_quit_command():
    tui = ChatTUI(ChatSession(Mock(), "deadbeef"))
    tui.input.text = "/quit"
    tui.submit()
    assert tui.running is False


def test_default_channel_is_meijer():
    assert CHANNEL_NAME == "#meijer"
    assert normalize_channel_name("grocery") == "#grocery"
    assert normalize_channel_name("#Deli") == "#Deli"
    with pytest.raises(ValueError):
        normalize_channel_name("bad name")
    with pytest.raises(ValueError):
        normalize_channel_name("#")


def test_parse_channel_and_title_control_messages():
    assert parse_control_message("/channel #grocery") == ("channel", "#grocery")
    assert parse_control_message("/channel meat") == ("channel", "#meat")
    assert parse_control_message("/channel") is None
    assert parse_control_message("/title weekly ads") == ("title", "weekly ads")
    assert parse_control_message("/title") is None
    assert parse_control_message("hello") is None
    assert parse_control_message("/flush") == ("flush", "")
    flush_line = parse_chat_item("CH04+={deadbeef}{/flush}")
    assert format_control_notice(flush_line) == "<0xdeadbeef> flushed chat"


def test_apply_controls_uses_latest_ring_writes():
    slots = collect_chat_lines(
        [
            _item(1, "CH00+={deadbeef}{/channel #old}"),
            _item(2, "CH01+={cafebabe}{/title first}"),
            _item(3, "CH02+={deadbeef}{/channel #new}"),
            _item(4, "CH03+={aaaaaaa1}{just chatting}"),
        ]
    )
    channel, title = apply_controls(slots)
    assert channel == "#new"
    assert title == "first"
    line = parse_chat_item("CH02+={deadbeef}{/channel #new}")
    assert "0xdeadbeef set channel #new" == format_control_notice(line)


def test_session_poll_adopts_channel_from_ring():
    items = [
        _item(1, "CH00+={cafebabe}{/channel #deli}"),
        _item(2, "CH01+={cafebabe}{/title sliced thin}"),
    ]
    client = Mock()
    client.list.get.return_value = items
    session = ChatSession(client, "deadbeef")
    session.poll()
    assert session.channel_name == "#deli"
    assert session.title == "sliced thin"


def test_session_send_channel_eats_a_slot():
    client = Mock()
    client.list.get.return_value = []
    client.list.add.return_value = True
    session = ChatSession(client, "deadbeef")
    ok, line = session.send_channel("#grocery")
    assert ok is True
    assert line.slot == 0
    assert line.raw == "CH00+={deadbeef}{/channel #grocery}"
    assert session.channel_name == "#grocery"
    client.list.add.assert_called_once_with("CH00+={deadbeef}{/channel #grocery}")


def test_tui_channel_and_title_commands():
    client = Mock()
    client.list.get.return_value = []
    client.list.add.return_value = True
    tui = ChatTUI(ChatSession(client, "deadbeef"))
    tui.input.text = "/channel #bakery"
    tui.submit()
    assert tui.session.channel_name == "#bakery"
    assert any("0xdeadbeef set channel #bakery" in row for row in tui.chat_lines)
    assert any("0xdeadbeef set channel #bakery" in row for row in tui.status_lines)
    tui.input.text = "/title fresh loaves"
    tui.submit()
    assert tui.session.title == "fresh loaves"
    assert any("set title: fresh loaves" in row for row in tui.chat_lines)
    tui.input.text = "/channel"
    tui.submit()
    assert any("channel is #bakery" in row for row in tui.status_lines)
    tui.input.text = "/title"
    tui.submit()
    assert any("title is fresh loaves" in row for row in tui.status_lines)


def test_bad_user_id_rejected():
    with pytest.raises(ValueError):
        ChatSession(Mock(), "toolongid")
    with pytest.raises(ValueError):
        ChatSession(Mock(), "café")
    with pytest.raises(ValueError):
        ChatSession(Mock(), "bad}id")
