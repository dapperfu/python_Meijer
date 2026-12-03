"""
User-facing application configuration for the Meijer CLI.

Stores preferences such as the default/home store in TOML under the
OS-appropriate user config directory (XDG on Unix, AppData on Windows).
"""

from __future__ import annotations

import logging
import secrets
from pathlib import Path
from typing import Any, Dict, Optional, Union

import toml

from .auth import get_meijer_config_path

logger = logging.getLogger(__name__)

CONFIG_FILENAME = "meijer.toml"
STORE_SECTION = "store"
HOME_STORE_KEY = "home_store"
CHAT_SECTION = "chat"
CHAT_USER_KEY = "user_id"
CHAT_USER_MAX = 8


def get_app_config_path() -> Path:
    """Return the path to the user application TOML config file."""
    return Path(get_meijer_config_path(CONFIG_FILENAME))


def load_app_config() -> Dict[str, Any]:
    """
    Load the application config from TOML.

    Returns
    -------
    dict
        Parsed config, or an empty dict if the file does not exist or is invalid.
    """
    path = get_app_config_path()
    if not path.exists():
        return {}

    try:
        with path.open("r", encoding="utf-8") as handle:
            data = toml.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        logger.warning("Failed to read %s: %s", path, exc)
        return {}


def save_app_config(config: Dict[str, Any]) -> Path:
    """
    Write the application config to TOML, creating parent directories as needed.

    Parameters
    ----------
    config : dict
        Full configuration document to persist.

    Returns
    -------
    Path
        Path of the written file.
    """
    path = get_app_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        toml.dump(config, handle)
    return path


def get_home_store_id() -> Optional[str]:
    """
    Return the configured default/home store ID, if set.

    Returns
    -------
    str or None
        Store ID as a string, or None when unset.
    """
    store = load_app_config().get(STORE_SECTION) or {}
    if not isinstance(store, dict):
        return None

    value = store.get(HOME_STORE_KEY)
    if value is None or value == "":
        return None
    return str(value)


def set_home_store_id(store_id: Union[str, int]) -> Path:
    """
    Persist the default/home store ID in the application TOML config.

    Existing sections (auth, smtp, etc.) are preserved.

    Parameters
    ----------
    store_id : str or int
        Meijer store / unit ID.

    Returns
    -------
    Path
        Path of the written config file.
    """
    store_id_str = str(store_id).strip()
    if not store_id_str:
        raise ValueError("store_id cannot be empty")

    config = load_app_config()
    store_section = config.get(STORE_SECTION)
    if not isinstance(store_section, dict):
        store_section = {}
    store_section[HOME_STORE_KEY] = store_id_str
    config[STORE_SECTION] = store_section
    path = save_app_config(config)
    logger.info("Saved home store %s to %s", store_id_str, path)
    return path


def normalize_chat_user_id(user_id: str) -> str:
    """Return a user id of at most 8 ASCII characters (no 0x prefix)."""
    text = (user_id or "").strip()
    if text[:2].lower() == "0x":
        text = text[2:]
    if not text:
        raise ValueError("chat user id is empty")
    if len(text) > CHAT_USER_MAX:
        raise ValueError("chat user id must fit in 8 ASCII characters")
    if any(ord(ch) > 127 for ch in text):
        raise ValueError("chat user id must be ASCII")
    if "{" in text or "}" in text:
        raise ValueError("chat user id cannot contain { or }")
    return text


def format_chat_handle(user_id: str) -> str:
    """Client-side handle: 0x + the stored id (0xhunter2, 0xipsum, ...)."""
    return f"0x{normalize_chat_user_id(user_id)}"


def get_chat_user_id() -> Optional[str]:
    """Return the persisted chat user id, if set."""
    chat = load_app_config().get(CHAT_SECTION) or {}
    if not isinstance(chat, dict):
        return None
    value = chat.get(CHAT_USER_KEY)
    if value is None or value == "":
        return None
    try:
        return normalize_chat_user_id(str(value))
    except ValueError:
        logger.warning("Ignoring invalid chat user_id in config")
        return None


def set_chat_user_id(user_id: str) -> Path:
    """Persist the chat user id (up to 8 ASCII characters)."""
    normalized = normalize_chat_user_id(user_id)
    config = load_app_config()
    chat_section = config.get(CHAT_SECTION)
    if not isinstance(chat_section, dict):
        chat_section = {}
    chat_section[CHAT_USER_KEY] = normalized
    config[CHAT_SECTION] = chat_section
    path = save_app_config(config)
    logger.info("Saved chat user %s to %s", format_chat_handle(normalized), path)
    return path


def ensure_chat_user_id(user_id: Optional[str] = None) -> str:
    """Use an explicit id, the saved id, or generate and persist one."""
    if user_id:
        normalized = normalize_chat_user_id(user_id)
        set_chat_user_id(normalized)
        return normalized
    existing = get_chat_user_id()
    if existing:
        return existing
    generated = secrets.token_hex(4)
    set_chat_user_id(generated)
    return generated


def resolve_store_id(
    store_id: Optional[Union[str, int]] = None,
    account_store_id: Optional[Union[str, int]] = None,
) -> Optional[str]:
    """
    Resolve which store to use: explicit flag, then config, then account.

    Parameters
    ----------
    store_id : str or int, optional
        Explicit store ID (for example a CLI flag).
    account_store_id : str or int, optional
        Preferred store from the Meijer account profile.

    Returns
    -------
    str or None
        First non-empty store ID in priority order.
    """
    for candidate in (store_id, get_home_store_id(), account_store_id):
        if candidate is None:
            continue
        text = str(candidate).strip()
        if text and text != "0":
            return text
    return None
