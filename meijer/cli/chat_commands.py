"""CLI for irssi-style chat over the Meijer shopping list."""

from __future__ import annotations

from typing import Optional

import click

from ..app_config import ensure_chat_user_id, format_chat_handle
from ..chat import ChatSession
from .utils import get_meijer_client


@click.group(invoke_without_command=True)
@click.option(
    "--user",
    "-u",
    "user_id",
    default=None,
    help="Up to 8 ASCII characters (shown as 0xhunter2). Saved for next time.",
)
@click.help_option("-h", "--help")
@click.pass_context
def chat_group(ctx: click.Context, user_id: Optional[str]):
    """Irssi-style TUI chat using the shopping list as a 16-slot ring.

    List items look like CH00+={hunter2}{hello from meat}. The client
    prefixes the handle with 0x (0xhunter2, 0xipsum, 0x*******).
    /channel #name and /title eat one ring slot so every client updates.
    /flush deletes each chat protocol item one by one, including /flush itself.
    """
    ctx.ensure_object(dict)
    ctx.obj["chat_user_id"] = user_id
    if ctx.invoked_subcommand is not None:
        return
    _run_chat(user_id)


@chat_group.command("flush")
@click.pass_context
def chat_flush(ctx: click.Context):
    """Delete all CH00-CH15 chat protocol items from the shopping list."""
    user_id = ensure_chat_user_id(ctx.obj.get("chat_user_id") if ctx.obj else None)
    client = get_meijer_client()
    session = ChatSession(client, user_id)
    result = session.flush()
    click.echo(
        f"Removed {result.marked} chat slot(s) as {format_chat_handle(user_id)}"
    )


def _run_chat(user_id: Optional[str]) -> None:
    try:
        resolved = ensure_chat_user_id(user_id)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    client = get_meijer_client()
    try:
        from ..chat_tui import run_chat_tui

        run_chat_tui(client, resolved)
    except Exception as exc:
        raise click.ClickException(f"chat failed: {exc}") from exc
