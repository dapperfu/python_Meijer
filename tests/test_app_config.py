"""Tests for user application TOML configuration."""

from pathlib import Path

from meijer.app_config import (
    ensure_chat_user_id,
    format_chat_handle,
    get_app_config_path,
    get_chat_user_id,
    get_home_store_id,
    load_app_config,
    resolve_store_id,
    set_chat_user_id,
    set_home_store_id,
)


def test_config_path_uses_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = get_app_config_path()
    assert path == tmp_path / "meijer" / "meijer.toml"


def test_set_and_get_home_store(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert get_home_store_id() is None

    written = set_home_store_id(71)
    assert written.exists()
    assert get_home_store_id() == "71"

    data = load_app_config()
    assert data["store"]["home_store"] == "71"


def test_set_home_store_preserves_other_sections(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    config_path = Path(tmp_path) / "meijer" / "meijer.toml"
    config_path.parent.mkdir(parents=True)
    config_path.write_text('[auth]\nusername = "user@example.com"\n', encoding="utf-8")

    set_home_store_id("217")
    data = load_app_config()
    assert data["auth"]["username"] == "user@example.com"
    assert data["store"]["home_store"] == "217"


def test_resolve_store_id_priority(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    set_home_store_id("99")

    assert resolve_store_id("12", "34") == "12"
    assert resolve_store_id(None, "34") == "99"
    monkeypatch.setattr("meijer.app_config.get_home_store_id", lambda: None)
    assert resolve_store_id(None, "34") == "34"
    assert resolve_store_id(None, 0) is None


def test_chat_user_id_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert get_chat_user_id() is None
    set_chat_user_id("0xhunter2")
    assert get_chat_user_id() == "hunter2"
    assert format_chat_handle(get_chat_user_id()) == "0xhunter2"
    generated = ensure_chat_user_id()
    assert generated == "hunter2"
