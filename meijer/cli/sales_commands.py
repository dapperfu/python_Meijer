"""Search products into a TOML watchlist category."""

from __future__ import annotations

from typing import Optional

import click
from rich.console import Console
from rich.table import Table

from ..app_config import get_home_store_id
from ..price_watch.watchlist import (
    DEFAULT_CATEGORY,
    collect_search_items,
    get_watchlist_path,
    item_from_search_hit,
    load_watchlist,
    merge_search_into_watchlist,
    save_watchlist,
)
from .utils import get_meijer_client

console = Console()


@click.group()
def sales_group():
    """Search products into a TOML watchlist for price snapshots."""


@sales_group.command("search")
@click.argument("query", type=str)
@click.option(
    "--name",
    "-n",
    "category",
    default=DEFAULT_CATEGORY,
    show_default=True,
    help="Watchlist category (writes NAME.toml, later NAME.csv)",
)
@click.option("--store-id", "-s", help="Store ID (defaults to configured home store)")
@click.option(
    "--limit",
    "-l",
    type=int,
    default=48,
    show_default=True,
    help="Maximum search results to keep",
)
@click.option(
    "--include-related",
    is_flag=True,
    help="Also price-check related items when snapshotting this list",
)
@click.pass_context
def sales_search(
    ctx: click.Context,
    query: str,
    category: str,
    store_id: Optional[str],
    limit: int,
    include_related: bool,
):
    """
    Search Meijer and write hits to a TOML watchlist.

    Specific hits (title contains every query word) and related results are
    both stored. Snapshot looks up hit UPCs unless --include-related is set.

        meijer sales search "Lego Jurassic World"
        meijer watch snapshot sales
        meijer-drops sales
    """
    proxy = ctx.obj.get("proxy") if ctx.obj else None
    client = get_meijer_client(proxy=proxy)
    resolved_store = store_id or get_home_store_id() or ""
    search = getattr(client, "search", None)
    if search is None:
        raise click.ClickException("Client has no search interface")

    hits, total = collect_search_items(
        search,
        query,
        store_id=resolved_store,
        max_items=limit,
    )
    from ..price_watch.snapshot import read_item_price, record_search_observations

    rows = []
    priced = []
    kept_items = []
    for item in hits:
        row = item_from_search_hit(item, query)
        if not row:
            continue
        rows.append(row)
        kept_items.append(item)
        priced.append((row, read_item_price(item)))

    specific = [(r, p) for r, p in priced if r["kind"] == "hit"]
    related = [(r, p) for r, p in priced if r["kind"] == "related"]

    _print_group("Specific hits", specific)
    _print_group("Related", related)
    click.echo(
        f"{len(rows)} items ({len(specific)} specific, {len(related)} related); "
        f"search reported {total} total"
    )

    path = get_watchlist_path(category)
    watchlist = load_watchlist(path)
    if include_related:
        watchlist["include_related"] = True
    watchlist = merge_search_into_watchlist(
        watchlist,
        query=query,
        items=rows,
        store_id=resolved_store,
    )
    save_watchlist(path, watchlist)
    logged = record_search_observations(
        kept_items,
        query=query,
        category=category,
        store_id=resolved_store,
    )
    click.echo(f"Wrote {len(watchlist['items'])} UPC(s) to {path}")
    click.echo(f"Appended {logged['written']} price row(s) to {logged['path']}")
    click.echo(f"Later: meijer watch snapshot {category} && meijer-drops {category}")


def _print_group(heading: str, rows: list) -> None:
    table = Table(title=f"{heading} ({len(rows)})")
    table.add_column("UPC")
    table.add_column("Price", justify="right")
    table.add_column("Title")
    for row, price in rows:
        price_text = "" if price is None else f"{float(price):.2f}"
        table.add_row(row.get("upc", ""), price_text, row.get("title", ""))
    console.print(table)
