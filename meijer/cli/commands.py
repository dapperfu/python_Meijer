"""
CLI commands for Meijer CLI.

This module contains all the Click command groups and individual commands.
"""

import logging
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional, Union

import click

from .utils import (
    add_items_from_file,
    display_items_table,
    export_to_csv,
    export_to_excel,
    export_to_json,
    export_to_text,
    get_meijer_client,
    import_from_csv,
    import_from_excel,
    import_from_json,
    import_from_text,
    quiet_option,
    run_verbose_list_action,
)


# Shopping List Commands
@click.group()
@click.help_option("-h", "--help")
def list_group():
    """Manage shopping list operations."""
    pass


@list_group.command("show")
@click.option("--completed", is_flag=True, help="Show only completed items")
@click.option("--pending", is_flag=True, help="Show only pending items")
@click.pass_context
def list_show(ctx: click.Context, completed: bool, pending: bool):
    """Show shopping list items."""
    logger = logging.getLogger(__name__)
    logger.debug(
        f"List show command called with completed={completed}, pending={pending}"
    )

    # Get proxy setting from context
    proxy = ctx.obj.get("proxy") if ctx.obj else None
    client = get_meijer_client(proxy=proxy)

    try:
        logger.debug("Fetching shopping list items")
        items = client.list.get()
        logger.debug(f"Retrieved {len(items)} items from shopping list")

        if not items:
            logger.debug("Shopping list is empty")
            click.echo("📝 Your shopping list is empty!")
            return

        # Filter items based on flags
        if completed:
            logger.debug("Filtering for completed items only")
            items = [item for item in items if item.checked]
            title = "Completed Items"
        elif pending:
            logger.debug("Filtering for pending items only")
            items = [item for item in items if not item.checked]
            title = "Pending Items"
        else:
            title = f"Shopping List ({len(items)} items)"

        logger.debug(f"Displaying {len(items)} filtered items")
        display_items_table(items, title)

        # Show summary
        total = len(items)
        completed_count = len([item for item in items if item.checked])
        pending_count = total - completed_count

        logger.debug(
            f"Summary: total={total}, completed={completed_count}, pending={pending_count}"
        )
        click.echo(
            f"\n📊 Summary: {total} total, {completed_count} completed, {pending_count} pending"
        )

    except Exception as e:
        logger.error(f"Failed to show shopping list: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to show shopping list: {e}")


@list_group.command("add")
@click.argument("item", required=False)
@click.option("--quantity", "-q", default=1, help="Quantity to add")
@click.option("--file", "-f", type=click.Path(exists=True), help="Read items from file")
@quiet_option
def list_add(item: Optional[str], quantity: int, file: str, quiet: bool):
    """Add item(s) to shopping list."""
    client = get_meijer_client()

    try:
        if file:
            with open(file, "r") as handle:
                lines = handle.readlines()

            def add_from_file(progress):
                from io import StringIO

                return add_items_from_file(
                    client, StringIO("".join(lines)), progress=progress
                )

            added = run_verbose_list_action(
                client,
                quiet,
                "➕ Adding items from file...",
                add_from_file,
                total=len(lines),
            )
            if quiet:
                click.echo(f"✅ Added {added} item(s)")
            return

        if not item and not sys.stdin.isatty():
            incoming = sys.stdin.readlines()

            def add_from_stdin(progress):
                from io import StringIO

                return add_items_from_file(
                    client, StringIO("".join(incoming)), progress=progress
                )

            added = run_verbose_list_action(
                client,
                quiet,
                "➕ Adding items from stdin...",
                add_from_stdin,
                total=len(incoming),
            )
            if quiet:
                click.echo(f"✅ Added {added} item(s)")
            return

        if not item:
            raise click.ClickException(
                "❌ No item specified and no input provided.\n"
                "   Usage: meijer list add <item> OR meijer list add < file.txt"
            )

        def add_one(progress):
            if item.isdigit() and len(item) >= 8:
                success = client.list.add_item(upc=item, quantity=quantity)
                if not success:
                    raise click.ClickException(f"❌ Failed to add UPC {item}")
            else:
                success = client.list.add_item_with_details(
                    upc=f"ITEM_{hash(item) % 10000}",
                    description=item,
                    quantity=quantity,
                )
                if not success:
                    raise click.ClickException(f"❌ Failed to add '{item}'")
            progress(1)
            return True

        run_verbose_list_action(
            client, quiet, f"➕ Adding '{item}'...", add_one, total=1
        )
        if quiet:
            click.echo(f"✅ Added '{item}' to shopping list")

    except click.ClickException:
        raise
    except Exception as e:
        raise click.ClickException(f"❌ Failed to add item: {e}")


@list_group.command("estimate")
@click.option(
    "--store-id", "-s", help="Store ID for location lookup (default: current store)"
)
@click.option(
    "--output", "-o", type=click.Path(), help="Output file path (CSV or Excel)"
)
@click.option(
    "--include-location",
    is_flag=True,
    default=True,
    help="Include location information",
)
@click.option(
    "--include-matched",
    is_flag=True,
    default=True,
    help="Include matched product information",
)
@click.option(
    "--methods",
    "-m",
    type=click.Choice(["cart", "shop_scan", "search", "keywords"]),
    multiple=True,
    help="Preferred estimation methods in order (default: cart, shop_scan, search, keywords)",
)
@quiet_option
def list_estimate(
    store_id: Optional[str],
    output: Optional[str],
    include_location: bool,
    include_matched: bool,
    methods: tuple,
    quiet: bool,
):
    """Estimate cost of shopping list items with product matching and location data."""
    logger = logging.getLogger(__name__)
    logger.debug("List estimate command called")

    client = get_meijer_client()

    try:
        # Get shopping list items
        items = client.list.get()
        if not items:
            if not quiet:
                display_items_table(items, "Shopping List (0 items)")
            click.echo("📝 Your shopping list is empty!")
            return

        preferred_methods = list(methods) if methods else None
        from .utils import estimate_list_cost

        def do_estimate(progress):
            return estimate_list_cost(
                client,
                items,
                store_id,
                include_location,
                include_matched,
                preferred_methods,
                progress=progress,
            )

        cost_data = run_verbose_list_action(
            client,
            quiet,
            "🔍 Estimating costs...",
            do_estimate,
            before_items=items,
            total=len(items),
        )

        if not cost_data:
            click.echo("❌ Failed to estimate costs")
            return

        # Display cost summary
        total_cost = sum(
            item.get("estimated_cost", 0) * item.get("quantity", 1)
            for item in cost_data
        )
        click.echo("\n💰 Cost Estimate Summary:")
        click.echo(f"   Total Items: {len(cost_data)}")
        click.echo(f"   Estimated Total: ${total_cost:.2f}")

        # Show methodology breakdown
        methodology_counts = {}
        for item in cost_data:
            methodology = item.get("methodology", "Unknown")
            methodology_counts[methodology] = methodology_counts.get(methodology, 0) + 1

        click.echo("\n🎯 Methodology Breakdown:")
        for methodology, count in methodology_counts.items():
            methodology_emoji = {
                "cart": "🛒",
                "shop_scan": "📱",
                "search": "🔍",
                "keywords": "🏷️",
                "error": "❌",
                "Unknown": "❓",
            }.get(methodology, "❓")
            click.echo(f"   {methodology_emoji} {methodology}: {count} item(s)")

        # Show items with costs
        from rich.console import Console
        from rich.table import Table

        console = Console()
        table = Table(
            title="Shopping List Cost Estimate",
            show_header=True,
            header_style="bold cyan",
        )

        headers = ["Item", "Quantity", "Est. Cost", "Total", "Method"]
        if include_matched:
            headers.insert(1, "Matched Product")
        if include_location:
            headers.append("Location")

        for header in headers:
            table.add_column(header, style="cyan", no_wrap=True)

        for item in cost_data:
            row_data = [
                item["name"],
                str(item["quantity"]),
                f"${item.get('estimated_cost', 0):.2f}",
                f"${(item.get('estimated_cost', 0) * item['quantity']):.2f}",
                item.get("methodology", "Unknown").upper(),
            ]

            if include_matched:
                matched = item.get("matched_product", "")
                row_data.insert(
                    1, matched[:30] + "..." if len(matched) > 30 else matched
                )

            if include_location:
                location = item.get("location", "")
                row_data.append(
                    location[:20] + "..." if len(location) > 20 else location
                )

            table.add_row(*row_data)

        console.print(table)

        # Export if requested
        if output:
            # Auto-detect format from file extension
            output_path = Path(output)
            file_extension = output_path.suffix.lower()

            if file_extension in [".xlsx", ".xls"]:
                # Excel format
                from .utils import export_cost_estimate_to_excel

                export_cost_estimate_to_excel(
                    cost_data, output, include_location, include_matched
                )
                click.echo(f"📊 Exported cost estimate to Excel: {output}")
            elif file_extension == ".csv":
                # CSV format
                from .utils import export_cost_estimate_to_csv

                export_cost_estimate_to_csv(
                    cost_data, output, include_location, include_matched
                )
                click.echo(f"📊 Exported cost estimate to CSV: {output}")
            else:
                # Invalid or unsupported format
                click.echo(f"❌ Unsupported file format: {file_extension}")
                click.echo("   Supported formats: .csv, .xlsx, .xls")
                click.echo("   Please use a supported file extension.")
                return

        click.echo(f"\n✅ Cost estimation complete! Estimated total: ${total_cost:.2f}")

        # Show methodology details
        click.echo("\n📋 Methodology Details:")
        click.echo("   🔍 Search: Find UPC and initial price via product search")
        click.echo("   📱 Shop & Scan: Store-specific pricing via UPC lookup")
        click.echo("   🛒 Cart: Most accurate pricing by adding to cart")
        click.echo("   ⬇️ Fallback: Use search price if cart methods fail")

        # Add note about cart method
        if any(item.get("methodology") == "cart" for item in cost_data):
            click.echo(
                "\n💡 Note: Cart method succeeded for some items (highest accuracy)"
            )
        else:
            click.echo(
                "\n💡 Note: Cart method was not available - using search and keywords (still accurate)"
            )
            click.echo(
                "   This is normal and expected. The system automatically falls back to other methods."
            )

    except Exception as e:
        logger.error(f"Failed to estimate list costs: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to estimate list costs: {e}")


@list_group.command("clear")
@quiet_option
def list_clear(quiet: bool):
    """Clear completed items from shopping list."""
    client = get_meijer_client()

    try:
        items = client.list.get()
        if not quiet:
            display_items_table(
                items, f"Shopping List ({len(items)} items)"
            )
            click.echo()

        if not items:
            click.echo("📝 Shopping list is already empty!")
            return

        completed_items = [item for item in items if item.checked]
        if not completed_items:
            click.echo("📝 No completed items to clear!")
            return

        click.echo(f"⚠️  This will clear {len(completed_items)} completed items.")
        if not click.confirm("Are you sure you want to continue?"):
            click.echo("❌ Operation cancelled")
            return

        def do_clear(progress):
            deleted_count = 0
            for item in completed_items:
                if client.list.delete_item(str(item.list_item_id)):
                    deleted_count += 1
                progress(1)
            return deleted_count

        deleted_count = run_verbose_list_action(
            client,
            quiet,
            f"🗑️  Clearing {len(completed_items)} completed items...",
            do_clear,
            total=len(completed_items),
            print_before=False,
        )
        if quiet:
            click.echo(f"📊 Cleared {deleted_count} completed items")

    except Exception as e:
        raise click.ClickException(f"❌ Failed to clear completed items: {e}")


@list_group.command("clearall")
@quiet_option
def list_clearall(quiet: bool):
    """Clear all items from shopping list (completed and pending)."""
    client = get_meijer_client()

    try:
        items = client.list.get()
        if not quiet:
            display_items_table(
                items, f"Shopping List ({len(items)} items)"
            )
            click.echo()

        if not items:
            click.echo("📝 Shopping list is already empty!")
            return

        click.echo(
            f"⚠️  This will clear ALL {len(items)} items from your shopping list."
        )
        if not click.confirm(
            "Are you sure you want to continue? This cannot be undone!"
        ):
            click.echo("❌ Operation cancelled")
            return

        def do_clearall(progress):
            deleted_count = 0
            for item in items:
                if not item.checked:
                    client.list.complete_item(str(item.list_item_id))
                if client.list.delete_item(str(item.list_item_id)):
                    deleted_count += 1
                progress(1)
            return deleted_count

        deleted_count = run_verbose_list_action(
            client,
            quiet,
            f"🗑️  Clearing ALL {len(items)} items...",
            do_clearall,
            total=len(items),
            print_before=False,
        )
        if quiet:
            click.echo(f"📊 Cleared {deleted_count} items total")

    except Exception as e:
        raise click.ClickException(f"❌ Failed to clear all items: {e}")


@list_group.command("defrag")
@click.option(
    "--store-id", help="Store ID for location lookup (accepts string or integer)"
)
@click.option(
    "-r",
    "--reverse",
    is_flag=True,
    help="Low-to-high aisle order (default is high-to-low)",
)
@click.option(
    "-z",
    "--zig",
    is_flag=True,
    help="Alternate B aisle sorting (B1 ascending, B2 descending, etc.)",
)
@click.option(
    "--noop",
    is_flag=True,
    help="Sort using existing location prefixes only (no product search)",
)
@click.option(
    "--full",
    is_flag=True,
    help="Product-search every item instead of only those missing aisle prefixes",
)
@click.option(
    "--apply/--no-apply",
    default=True,
    help="Write the sorted list to Meijer (default: apply). Use --no-apply to preview.",
)
@quiet_option
def list_defrag(
    store_id: Optional[Union[str, int]],
    reverse: bool,
    zig: bool,
    noop: bool,
    full: bool,
    apply: bool,
    quiet: bool,
):
    """Organize the shopping list by store aisle using product search."""
    client = get_meijer_client()

    try:
        def do_defrag(progress):
            return client.list.defrag(
                store_id=store_id,
                reverse=reverse,
                zig=zig,
                noop=noop,
                apply=apply,
                full=full,
                progress=progress,
            )

        result = run_verbose_list_action(
            client,
            quiet,
            "🔧 Starting shopping list defrag...",
            do_defrag,
        )

        if result.get("success"):
            if quiet:
                if apply:
                    click.echo("🎉 Defrag completed successfully!")
                else:
                    click.echo("🎉 Defrag sorted in memory (not written to Meijer)")
        else:
            error_msg = result.get("error", "Unknown error")
            raise click.ClickException(f"❌ Defrag failed: {error_msg}")
    except click.ClickException:
        raise
    except Exception as e:
        raise click.ClickException(f"❌ Defrag failed: {e}")


@list_group.command("dedefrag")
@quiet_option
def list_dedefrag(quiet: bool):
    """Remove location and search data from defragged item names."""
    client = get_meijer_client()

    try:
        def do_dedefrag(progress):
            return client.list.dedefrag(progress=progress)

        result = run_verbose_list_action(
            client,
            quiet,
            "🧹 Removing location and search data...",
            do_dedefrag,
        )

        if result.get("success"):
            if quiet:
                click.echo(
                    f"🎉 Dedefrag completed successfully! "
                    f"Updated {result.get('updated', 0)}"
                )
        else:
            error_msg = result.get("error", "Unknown error")
            raise click.ClickException(f"❌ Dedefrag failed: {error_msg}")
    except click.ClickException:
        raise
    except Exception as e:
        raise click.ClickException(f"❌ Dedefrag failed: {e}")


@list_group.command("dedup")
@quiet_option
def list_dedup(quiet: bool):
    """Remove duplicate items from shopping list by consolidating quantities."""
    client = get_meijer_client()

    try:
        def do_dedup(progress):
            return client.list.dedup(progress=progress)

        result = run_verbose_list_action(
            client,
            quiet,
            "🔍 Starting shopping list deduplication...",
            do_dedup,
        )

        if result.get("success"):
            if quiet:
                click.echo(
                    "🎉 Deduplication completed successfully! "
                    f"Removed {result.get('removed_duplicates', 0)} duplicate(s)"
                )
        else:
            error_msg = result.get("error", "Unknown error")
            raise click.ClickException(f"❌ Deduplication failed: {error_msg}")
    except click.ClickException:
        raise
    except Exception as e:
        raise click.ClickException(f"❌ Deduplication failed: {e}")


@list_group.command("export")
@click.argument("filename", type=click.Path(), default="shopping_list.txt")
@click.option(
    "--defrag",
    "-d",
    is_flag=True,
    help="Export with defragmented organization by aisle",
)
@click.option(
    "--store-id",
    "-s",
    help="Store ID for location lookup (required for defrag, accepts string or integer)",
)
@quiet_option
def list_export(
    filename: str, defrag: bool, store_id: Optional[Union[str, int]], quiet: bool
):
    """Export shopping list to a file with full details for round-trip import.

    The export format is automatically detected from the filename extension:

    Supported formats:
      .txt  - Human-readable text format with all details
      .csv  - Simple tabular format (Item, Quantity, Notes, Status)
      .json - Structured JSON format for programmatic use
      .xlsx/.xls - Excel spreadsheet format

    Examples:
      meijer list export shopping_list.txt      # Text format
      meijer list export shopping_list.csv      # CSV format
      meijer list export shopping_list.json     # JSON format
      meijer list export shopping_list.xlsx     # Excel format
    """
    client = get_meijer_client()

    try:
        if defrag:
            if not store_id:
                raise click.ClickException(
                    "❌ --store-id is required when using --defrag"
                )

            def do_defrag_export(progress):
                client.list.export_defragmented(
                    store_id=store_id, output_path=filename
                )
                progress(1)

            run_verbose_list_action(
                client,
                quiet,
                "🔧 Exporting defragmented shopping list...",
                do_defrag_export,
                total=1,
            )
            click.echo(f"✅ Exported defragmented list to {filename}")
            return

        items = client.list.get()
        if not items:
            if not quiet:
                display_items_table(items, "Shopping List (0 items)")
            click.echo("📝 Shopping list is empty - nothing to export!")
            return

        file_path = Path(filename)
        file_path.parent.mkdir(parents=True, exist_ok=True)

        file_extension = file_path.suffix.lower()
        if file_extension in [".xlsx", ".xls"]:
            format = "excel"
        elif file_extension == ".csv":
            format = "csv"
        elif file_extension == ".json":
            format = "json"
        else:
            format = "text"

        def do_export(progress):
            if format == "text":
                export_to_text(items, file_path)
            elif format == "csv":
                export_to_csv(items, file_path)
            elif format == "json":
                export_to_json(items, file_path)
            elif format == "excel":
                export_to_excel(items, file_path)
            progress(len(items) or 1)

        run_verbose_list_action(
            client,
            quiet,
            f"📤 Exporting {len(items)} items ({format})...",
            do_export,
            before_items=items,
            total=len(items),
        )
        click.echo(f"✅ Exported {len(items)} items to {filename}")

    except click.ClickException:
        raise
    except Exception as e:
        raise click.ClickException(f"❌ Export failed: {e}")


@list_group.command("import")
@click.argument("filename", type=click.Path(exists=True))
@click.option("--clear", "-c", is_flag=True, help="Clear existing list before import")
@click.option(
    "--format",
    "-f",
    type=click.Choice(["auto", "text", "csv", "json", "excel"]),
    default="auto",
    help="Import format (auto-detect if not specified)",
)
@quiet_option
def list_import(filename: str, clear: bool, format: str, quiet: bool):
    """Import shopping list from a file with full details.

    The import format is automatically detected from the filename extension:

    Supported formats:
      .txt  - Human-readable text format with all details
      .csv  - Simple tabular format (Item, Quantity, Notes, Status)
      .json - Structured JSON format for programmatic use
      .xlsx/.xls - Excel spreadsheet format

    Examples:
      meijer list import shopping_list.txt
      meijer list import shopping_list.csv --clear
      meijer list import shopping_list.xlsx
    """
    client = get_meijer_client()

    try:
        file_path = Path(filename)

        if format == "auto":
            if filename.endswith(".csv"):
                format = "csv"
            elif filename.endswith(".json"):
                format = "json"
            elif filename.endswith(".xlsx") or filename.endswith(".xls"):
                format = "excel"
            else:
                format = "text"

        if format == "text":
            imported_items = import_from_text(client, file_path)
        elif format == "csv":
            imported_items = import_from_csv(client, file_path)
        elif format == "json":
            imported_items = import_from_json(client, file_path)
        elif format == "excel":
            imported_items = import_from_excel(client, file_path)
        else:
            raise click.ClickException(f"❌ Unsupported format: {format}")

        def do_import(progress):
            if clear:
                existing = client.list.get()
                for item in existing:
                    client.list.delete_item(str(item.list_item_id))
                    progress(1)

            imported_count = 0
            for item in imported_items:
                try:
                    if isinstance(item, str):
                        success = client.list.add_item_with_details(
                            upc=f"ITEM_{hash(item) % 10000}",
                            description=item,
                            quantity=1,
                        )
                    else:
                        name, quantity = item[:2]
                        success = client.list.add_item_with_details(
                            upc=f"ITEM_{hash(name) % 10000}",
                            description=name,
                            quantity=quantity,
                        )
                    if success:
                        imported_count += 1
                except Exception as exc:
                    click.echo(f"⚠️  Error adding item {item}: {exc}")
                progress(1)
            return imported_count

        clear_n = len(client.list.get()) if clear else 0
        imported_count = run_verbose_list_action(
            client,
            quiet,
            "📥 Importing shopping list...",
            do_import,
            total=clear_n + len(imported_items),
        )
        click.echo(f"📊 Import Summary: {imported_count} items imported")

    except click.ClickException:
        raise
    except Exception as e:
        raise click.ClickException(f"❌ Import failed: {e}")


@list_group.command("interactive")
def list_interactive():
    """Shopping list TUI: f/F defrag, g/G dedefrag, s save."""
    client = get_meijer_client()
    try:
        from meijer.list_tui import run_shopping_list_tui

        run_shopping_list_tui(client)
    except Exception as e:
        raise click.ClickException(f"❌ Interactive mode failed: {e}")


@list_group.command("gui")
def list_gui():
    """Shopping list GUI: same actions as interactive, sortable columns."""
    try:
        import wx  # noqa: F401
    except ImportError as exc:
        raise click.ClickException(
            "❌ wxPython is required for the GUI.\n"
            "   Install with:  venv/bin/pip install 'meijer-cli[gui]'"
        ) from exc

    client = get_meijer_client()
    try:
        from meijer.list_gui import run_shopping_list_gui

        run_shopping_list_gui(client)
    except Exception as e:
        raise click.ClickException(f"❌ GUI failed: {e}")


# Individual Commands
@click.command()
def ad_command():
    """Browse weekly ad items and add them to your shopping list."""
    try:
        from ..ad_browser import browse_weekly_ad

        client = get_meijer_client()
        browse_weekly_ad(client)

    except ImportError as e:
        raise click.ClickException(f"❌ Failed to import ad browser module: {e}")
    except Exception as e:
        raise click.ClickException(f"❌ Failed to start ad browser: {e}")


@click.command()
@click.option(
    "--store-id",
    "-s",
    "store_id",
    help="Store ID of the gas station (overrides configured home store)",
)
@click.pass_context
def gas_command(ctx: click.Context, store_id: Optional[str]):
    """Show gas station information for a store."""
    from ..app_config import get_app_config_path, get_home_store_id, resolve_store_id

    proxy = ctx.obj.get("proxy") if ctx.obj else None
    client = get_meijer_client(proxy=proxy)

    try:
        account_store_id = None
        try:
            account_info = client.account.get()
            if account_info:
                account_store_id = account_info.get("homeStoreId") or account_info.get(
                    "storeId"
                )
        except Exception as exc:
            logger = logging.getLogger(__name__)
            logger.debug("Could not load account home store: %s", exc)

        configured_store = get_home_store_id()
        resolved = resolve_store_id(store_id, account_store_id)
        if not resolved:
            raise click.ClickException(
                "❌ No store specified. Pass --store-id or set a home store "
                f"in {get_app_config_path()} (meijer settings set-home-store <id>)."
            )

        if configured_store:
            click.echo(f"🏠 Configured home store: {configured_store}")
        elif account_store_id:
            click.echo(f"🏠 Account home store: {account_store_id}")
        else:
            click.echo("🏠 No home store configured")

        click.echo(f"⛽ Checking gas information for store {resolved}...")

        station = client.gas.get_station(resolved)
        if not station:
            store = client.get_store_by_id(resolved)
            if not store:
                raise click.ClickException(f"❌ Store {resolved} was not found")
            click.echo(f"❌ Store {resolved} ({store.name}) has no gas station")
            return

        click.echo(
            f"📍 {station.address}, {station.city}, {station.state} {station.zip_code}"
        )
        if station.phone_number:
            click.echo(f"📞 {station.phone_number}")
        if station.hours:
            if station.hours.is_24_hours:
                click.echo("🕒 Hours: 24 Hours")
            else:
                click.echo(
                    f"🕒 Hours: {station.hours.open_time.strftime('%I:%M %p')} - "
                    f"{station.hours.close_time.strftime('%I:%M %p')}"
                )
            click.echo(
                f"   Currently open: {'Yes' if station.is_currently_open() else 'No'}"
            )
        click.echo(f"🛠️  Amenities: {station.get_amenities_summary()}")

        gas_info = client.gas.get_prices(resolved)
        if gas_info:
            click.echo("⛽ Current Gas Prices:")
            for fuel_type, price in gas_info.items():
                click.echo(f"  {fuel_type}: ${price:.3f}/gal")
        else:
            click.echo("⛽ No fuel price information available for this station")

    except click.ClickException:
        raise
    except Exception as e:
        raise click.ClickException(f"❌ Failed to get gas information: {e}")


@click.command()
def settings_command():
    """Show current account settings."""
    logger = logging.getLogger(__name__)
    logger.debug("Settings command called")

    try:
        logger.debug("Getting Meijer client for settings")
        client = get_meijer_client()
        click.echo("⚙️  Account Settings:")

        # Get account info
        logger.debug("Fetching account information")
        account_info = client.account.get()
        if account_info:
            logger.debug(f"Retrieved account info: {account_info}")
            click.echo(
                f"  👤 Name: {account_info.get('firstName', 'N/A')} {account_info.get('lastName', 'N/A')}"
            )
            click.echo(f"  📧 Email: {account_info.get('email', 'N/A')}")
            click.echo(f"  🏠 Home Store: {account_info.get('homeStoreId', 'N/A')}")
            click.echo(f"  📱 Phone: {account_info.get('phoneNumber', 'N/A')}")
        else:
            logger.warning("Failed to retrieve account information")
            click.echo("  ❌ Failed to get account information")

    except Exception as e:
        logger.error(f"Failed to get settings: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to get settings: {e}")


# Coupons Commands
@click.group()
@click.help_option("-h", "--help")
def coupons_group():
    """Manage coupons and offers."""
    pass


@coupons_group.command("list")
@click.option("--clipped", is_flag=True, help="Show only clipped coupons")
@click.option("--available", is_flag=True, help="Show only available coupons")
def coupons_list(clipped: bool, available: bool):
    """List available coupons."""
    logger = logging.getLogger(__name__)
    logger.debug(
        f"Coupons list command called with clipped={clipped}, available={available}"
    )

    try:
        client = get_meijer_client()

        if clipped:
            logger.debug("Fetching clipped coupons")
            # For now, get all coupons and filter for clipped ones
            coupons = client.get_coupons()
            coupons = [c for c in coupons if getattr(c, "clipped", False)]
            title = "Clipped Coupons"
        elif available:
            logger.debug("Fetching available coupons")
            # For now, get all coupons and filter for non-clipped ones
            coupons = client.get_coupons()
            coupons = [c for c in coupons if not getattr(c, "clipped", False)]
            title = "Available Coupons"
        else:
            logger.debug("Fetching all coupons")
            coupons = client.get_coupons()
            title = "All Coupons"

        logger.debug(f"Retrieved {len(coupons)} coupons")

        if not coupons:
            click.echo(f"📝 No {title.lower()} found!")
            return

        # Display coupons using Rich table
        from rich.console import Console
        from rich.table import Table

        logger.debug("Using rich for coupons table")
        console = Console()
        table = Table(
            title=f"{title} ({len(coupons)} items)",
            show_header=True,
            header_style="bold cyan",
        )

        table.add_column("#", style="cyan", no_wrap=True)
        table.add_column("Status", style="cyan", no_wrap=True)
        table.add_column("Title", style="cyan", no_wrap=True)
        table.add_column("Description", style="cyan", no_wrap=True)
        table.add_column("Expires", style="cyan", no_wrap=True)

        for i, coupon in enumerate(coupons, 1):
            status = (
                "✅ Clipped" if getattr(coupon, "clipped", False) else "⭕ Available"
            )
            description = getattr(coupon, "description", "") or ""

            # Convert datetime to string for display
            end_date = getattr(coupon, "end_date", None)
            if end_date:
                if hasattr(end_date, "strftime"):
                    expires = end_date.strftime("%Y-%m-%d")
                else:
                    expires = str(end_date)
            else:
                expires = ""

            table.add_row(str(i), status, coupon.name, description, expires)

        console.print(table)

        logger.debug(f"Displayed {len(coupons)} coupons")

    except Exception as e:
        logger.error(f"Failed to list coupons: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to list coupons: {e}")


# Stores Commands
@click.group()
@click.help_option("-h", "--help")
def stores_group():
    """Manage store information and search."""
    pass


@stores_group.command("search")
@click.option("--city", "-c", help="Search for stores in a specific city")
@click.option("--zip", "-z", help="Search for stores near a ZIP code")
@click.option("--near", "-n", help="Search for stores near coordinates (lat,lng)")
@click.option("--radius", "-r", default=50, help="Search radius in miles (default: 50)")
@click.option(
    "--services",
    "-s",
    multiple=True,
    help="Filter by services (curbside, delivery, pharmacy, gas)",
)
@click.option(
    "--limit", "-l", default=20, help="Maximum number of stores to return (default: 20)"
)
@click.option(
    "--format",
    "-f",
    type=click.Choice(["table", "json", "csv"]),
    default="table",
    help="Output format",
)
@click.help_option("-h", "--help")
@click.pass_context
def stores_search(
    ctx: click.Context,
    city: str,
    zip: str,
    near: str,
    radius: int,
    services: tuple,
    limit: int,
    format: str,
):
    """Search for Meijer stores with various filters."""
    logger = logging.getLogger(__name__)
    logger.debug(
        f"Stores search called: city={city}, zip={zip}, near={near}, radius={radius}, services={services}, limit={limit}"
    )

    try:
        # Get proxy setting from context
        proxy = ctx.obj.get("proxy") if ctx.obj else None
        client = get_meijer_client(proxy=proxy)
        stores = []

        # Determine search method
        if near:
            try:
                lat_str, lng_str = near.split(",")
                latitude = float(lat_str.strip())
                longitude = float(lng_str.strip())
                logger.debug(f"Searching near coordinates: {latitude}, {longitude}")
                stores = client.find_stores_nearby(latitude, longitude, radius, limit)
            except ValueError:
                raise click.ClickException(
                    "❌ Invalid coordinates format. Use 'lat,lng' (e.g., '42.2808,-83.7430')"
                )
        elif city:
            logger.debug(f"Searching for stores in city: {city}")
            stores = client.get_stores(city=city)
        elif zip:
            logger.debug(f"Searching for stores near ZIP: {zip}")
            stores = client.get_stores(zip_code=zip)
        else:
            logger.debug("Searching for all stores")
            stores = client.get_stores()

        if not stores:
            click.echo("🏪 No stores found matching your criteria!")
            return

        # Apply service filters
        if services:
            logger.debug(f"Filtering by services: {services}")
            filtered_stores = []
            for store in stores:
                store_services = []
                if store.has_curbside_pickup:
                    store_services.append("curbside")
                if store.has_delivery:
                    store_services.append("delivery")
                if store.has_pharmacy:
                    store_services.append("pharmacy")
                if store.gas_station and store.gas_station.fuel_prices:
                    store_services.append("gas")

                # Check if store has any of the requested services
                if any(
                    service.lower() in [s.lower() for s in store_services]
                    for service in services
                ):
                    filtered_stores.append(store)
            stores = filtered_stores

        # Limit results
        stores = stores[:limit]

        if not stores:
            click.echo("🏪 No stores found matching your service criteria!")
            return

        # Display results
        if format == "json":
            import json

            stores_data = []
            for store in stores:
                store_dict = {
                    "unit_id": store.unit_id,
                    "name": store.name,
                    "address": store.address,
                    "city": store.city,
                    "state": store.state,
                    "zip_code": store.zip_code,
                    "phone": store.phone_number,
                    "latitude": store.latitude,
                    "longitude": store.longitude,
                    "distance": store.distance if hasattr(store, "distance") else None,
                    "services": {
                        "curbside_pickup": store.has_curbside_pickup,
                        "delivery": store.has_delivery,
                        "pharmacy": store.has_pharmacy,
                        "gas_station": store.gas_station is not None,
                    },
                    "hours": str(store.hours) if store.hours else None,
                }
                stores_data.append(store_dict)
            click.echo(json.dumps(stores_data, indent=2))
        elif format == "csv":
            import csv
            import io

            output = io.StringIO()
            writer = csv.writer(output)
            # Add distance column if any store has distance info
            has_distance = any(
                hasattr(store, "distance") and store.distance is not None
                for store in stores
            )

            headers = [
                "Unit ID",
                "Name",
                "Address",
                "City",
                "State",
                "ZIP",
                "Phone",
            ]
            if has_distance:
                headers.append("Distance")
            headers.extend(
                [
                    "Curbside",
                    "Delivery",
                    "Pharmacy",
                    "Gas",
                ]
            )
            writer.writerow(headers)
            for store in stores:
                row = [
                    store.unit_id,
                    store.name,
                    store.address,
                    store.city,
                    store.state,
                    store.zip_code,
                    store.phone_number,
                ]

                if has_distance:
                    # Format distance if available
                    if hasattr(store, "distance") and store.distance is not None:
                        if store.distance < 1:
                            distance_str = f"{store.distance * 5280:.0f} ft"
                        elif store.distance < 10:
                            distance_str = f"{store.distance:.1f} mi"
                        else:
                            distance_str = f"{store.distance:.0f} mi"
                        row.append(distance_str)
                    else:
                        row.append("N/A")

                row.extend(
                    [
                        "Yes" if store.has_curbside_pickup else "No",
                        "Yes" if store.has_delivery else "No",
                        "Yes" if store.has_pharmacy else "No",
                        "Yes" if store.gas_station else "No",
                    ]
                )

                writer.writerow(row)
            click.echo(output.getvalue())
        else:
            # Default table format
            from rich.console import Console
            from rich.table import Table

            console = Console()
            table = Table(
                title=f"Meijer Stores ({len(stores)} found)",
                show_header=True,
                header_style="bold cyan",
            )

            # Add distance column if any store has distance info
            has_distance = any(
                hasattr(store, "distance") and store.distance is not None
                for store in stores
            )

            table.add_column("#", style="cyan", no_wrap=True)
            table.add_column("Name", style="cyan", no_wrap=True)
            table.add_column("Location", style="cyan", no_wrap=True)
            if has_distance:
                table.add_column("Distance", style="cyan", no_wrap=True)
            table.add_column("Phone", style="cyan", no_wrap=True)
            table.add_column("Services", style="cyan", no_wrap=True)

            for i, store in enumerate(stores, 1):
                location = f"{store.city}, {store.state} {store.zip_code}"

                # Format distance if available
                distance_str = "N/A"
                if hasattr(store, "distance") and store.distance is not None:
                    if store.distance < 1:
                        distance_str = f"{store.distance * 5280:.0f} ft"
                    elif store.distance < 10:
                        distance_str = f"{store.distance:.1f} mi"
                    else:
                        distance_str = f"{store.distance:.0f} mi"

                services = []
                if store.has_curbside_pickup:
                    services.append("🚗")
                if store.has_delivery:
                    services.append("📦")
                if store.has_pharmacy:
                    services.append("💊")
                if store.gas_station:
                    services.append("⛽")

                services_str = " ".join(services) if services else "None"

                # Add row with or without distance column
                if has_distance:
                    table.add_row(
                        str(i),
                        store.name,
                        location,
                        distance_str,
                        store.phone_number or "N/A",
                        services_str,
                    )
                else:
                    table.add_row(
                        str(i),
                        store.name,
                        location,
                        store.phone_number or "N/A",
                        services_str,
                    )

            console.print(table)

        logger.debug(f"Displayed {len(stores)} stores")

    except Exception as e:
        logger.error(f"Failed to search stores: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to search stores: {e}")


@stores_group.command("show")
@click.argument("store_id")
def stores_show(store_id: str):
    """Show detailed information for a specific store."""
    logger = logging.getLogger(__name__)
    logger.debug(f"Stores show called for store ID: {store_id}")

    try:
        client = get_meijer_client()
        store = client.get_store_by_id(store_id)

        if not store:
            raise click.ClickException(f"❌ Store with ID {store_id} not found")

        # Display store details
        from rich.console import Console
        from rich.panel import Panel
        from rich.table import Table

        console = Console()

        # Store header
        header = f"🏪 {store.name}"
        console.print(Panel(header, style="bold cyan"))

        # Basic info
        basic_info = Table(show_header=False, box=None)
        basic_info.add_column("Field", style="bold")
        basic_info.add_column("Value")

        basic_info.add_row("Unit ID", store.unit_id)
        basic_info.add_row("Address", store.address)
        basic_info.add_row("City", f"{store.city}, {store.state} {store.zip_code}")
        basic_info.add_row("Phone", store.phone_number or "N/A")
        if store.latitude and store.longitude:
            basic_info.add_row(
                "Coordinates", f"{store.latitude:.6f}, {store.longitude:.6f}"
            )

        console.print(basic_info)
        console.print()

        # Services
        services = Table(title="Available Services", show_header=False, box=None)
        services.add_column("Service", style="bold")
        services.add_column("Status", style="bold")

        services.add_row(
            "Curbside Pickup", "✅ Yes" if store.has_curbside_pickup else "❌ No"
        )
        services.add_row("Delivery", "✅ Yes" if store.has_delivery else "❌ No")
        services.add_row("Pharmacy", "✅ Yes" if store.has_pharmacy else "❌ No")
        services.add_row("Gas Station", "✅ Yes" if store.gas_station else "❌ No")

        console.print(services)
        console.print()

        # Store hours
        if store.hours:
            hours_table = Table(title="Store Hours", show_header=False, box=None)
            hours_table.add_column("Day", style="bold")
            hours_table.add_column("Hours")

            if store.hours.is_24_hours:
                hours_table.add_row("All Days", "24 Hours")
            else:
                hours_table.add_row(
                    "Weekdays",
                    f"{store.hours.open_time.strftime('%I:%M %p')} - {store.hours.close_time.strftime('%I:%M %p')}",
                )
                hours_table.add_row(
                    "Weekends",
                    f"{store.hours.open_time.strftime('%I:%M %p')} - {store.hours.close_time.strftime('%I:%M %p')}",
                )

            console.print(hours_table)
            console.print()

        # Gas station info
        if store.gas_station and store.gas_station.fuel_prices:
            gas_table = Table(
                title="Gas Station", show_header=True, header_style="bold cyan"
            )
            gas_table.add_column("Fuel Type", style="cyan")
            gas_table.add_column("Price", style="cyan")
            gas_table.add_column("Updated", style="cyan")

            for fuel in store.gas_station.fuel_prices:
                gas_table.add_row(
                    fuel.fuel_type,
                    f"${fuel.price:.3f}",
                    fuel.price_effective_date.strftime("%m/%d/%Y %I:%M %p")
                    if fuel.price_effective_date
                    else "N/A",
                )

            console.print(gas_table)

        logger.debug(f"Displayed details for store {store_id}")

    except Exception as e:
        logger.error(f"Failed to show store details: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to show store details: {e}")


@stores_group.command("nearby")
@click.option(
    "--latitude", "-lat", type=float, required=True, help="Latitude coordinate"
)
@click.option(
    "--longitude", "-lng", type=float, required=True, help="Longitude coordinate"
)
@click.option("--radius", "-r", default=25, help="Search radius in miles (default: 25)")
@click.option(
    "--limit", "-l", default=10, help="Maximum number of stores to return (default: 10)"
)
@click.option(
    "--sort",
    "-s",
    type=click.Choice(["distance", "name"]),
    default="distance",
    help="Sort order",
)
def stores_nearby(
    latitude: float, longitude: float, radius: int, limit: int, sort: str
):
    """Find stores near specific coordinates."""
    logger = logging.getLogger(__name__)
    logger.debug(
        f"Stores nearby called: lat={latitude}, lng={longitude}, radius={radius}, limit={limit}, sort={sort}"
    )

    try:
        client = get_meijer_client()
        stores = client.find_stores_nearby(latitude, longitude, radius, limit)

        if not stores:
            click.echo("🏪 No stores found within the specified radius!")
            return

        # Sort stores
        if sort == "distance":
            # Note: API already returns stores sorted by distance
            pass
        elif sort == "name":
            stores = sorted(stores, key=lambda s: s.name)

        # Display results
        from rich.console import Console
        from rich.table import Table

        console = Console()
        table = Table(
            title=f"Stores within {radius} miles of ({latitude:.6f}, {longitude:.6f})",
            show_header=True,
            header_style="bold cyan",
        )

        table.add_column("#", style="cyan", no_wrap=True)
        table.add_column("Name", style="cyan", no_wrap=True)
        table.add_column("Distance", style="cyan", no_wrap=True)
        table.add_column("Location", style="cyan", no_wrap=True)
        table.add_column("Services", style="cyan", no_wrap=True)

        for i, store in enumerate(stores, 1):
            location = f"{store.city}, {store.state}"
            services = []
            if store.has_curbside_pickup:
                services.append("🚗")
            if store.has_delivery:
                services.append("📦")
            if store.has_pharmacy:
                services.append("💊")
            if store.gas_station:
                services.append("⛽")

            services_str = " ".join(services) if services else "None"

            table.add_row(
                str(i),
                store.name,
                f"{getattr(store, 'distance', 'N/A')} mi"
                if hasattr(store, "distance")
                else "N/A",
                location,
                services_str,
            )

        console.print(table)

        logger.debug(f"Displayed {len(stores)} nearby stores")

    except Exception as e:
        logger.error(f"Failed to find nearby stores: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to find nearby stores: {e}")


@stores_group.command("gas")
@click.option("--city", "-c", help="Show gas prices for stores in a specific city")
@click.option("--zip", "-z", help="Show gas prices for stores near a ZIP code")
@click.option("--radius", "-r", default=25, help="Search radius in miles (default: 25)")
def stores_gas(city: str, zip: str, radius: int):
    """Show gas station information and prices."""
    logger = logging.getLogger(__name__)
    logger.debug(f"Stores gas called: city={city}, zip={zip}, radius={radius}")

    try:
        client = get_meijer_client()
        stores = []

        if city:
            stores = client.get_stores(city=city)
        elif zip:
            stores = client.get_stores(zip_code=zip)
        else:
            # Get stores near default location (Ann Arbor)
            stores = client.find_stores_nearby(42.2808, -83.7430, radius)

        # Filter stores with gas stations
        gas_stores = [
            store
            for store in stores
            if store.gas_station and store.gas_station.fuel_prices
        ]

        if not gas_stores:
            click.echo("⛽ No gas stations found in the specified area!")
            return

        # Display gas prices
        from rich.console import Console
        from rich.table import Table

        console = Console()
        table = Table(
            title=f"Gas Prices ({len(gas_stores)} stations)",
            show_header=True,
            header_style="bold cyan",
        )

        table.add_column("Store", style="cyan", no_wrap=True)
        table.add_column("Location", style="cyan", no_wrap=True)
        table.add_column("Regular", style="cyan", no_wrap=True)
        table.add_column("Mid", style="cyan", no_wrap=True)
        table.add_column("Premium", style="cyan", no_wrap=True)
        table.add_column("Diesel", style="cyan", no_wrap=True)
        table.add_column("Updated", style="cyan", no_wrap=True)

        for store in gas_stores:
            gas = store.gas_station
            prices = {}

            # Extract prices by fuel type
            for fuel in gas.fuel_prices:
                if (
                    "regular" in fuel.fuel_type.lower()
                    or "unl" in fuel.fuel_type.lower()
                ):
                    prices["regular"] = fuel.price
                elif "mid" in fuel.fuel_type.lower():
                    prices["mid"] = fuel.price
                elif (
                    "premium" in fuel.fuel_type.lower()
                    or "prem" in fuel.fuel_type.lower()
                ):
                    prices["premium"] = fuel.price
                elif (
                    "diesel" in fuel.fuel_type.lower()
                    or "dsl" in fuel.fuel_type.lower()
                ):
                    prices["diesel"] = fuel.price

            location = f"{store.city}, {store.state}"
            updated = (
                gas.fuel_prices[0].price_effective_date.strftime("%m/%d %I:%M %p")
                if gas.fuel_prices
                else "N/A"
            )

            table.add_row(
                store.name,
                location,
                f"${prices.get('regular', 'N/A'):.3f}"
                if prices.get("regular")
                else "N/A",
                f"${prices.get('mid', 'N/A'):.3f}" if prices.get("mid") else "N/A",
                f"${prices.get('premium', 'N/A'):.3f}"
                if prices.get("premium")
                else "N/A",
                f"${prices.get('diesel', 'N/A'):.3f}"
                if prices.get("diesel")
                else "N/A",
                updated,
            )

        console.print(table)

        logger.debug(f"Displayed gas prices for {len(gas_stores)} stations")

    except Exception as e:
        logger.error(f"Failed to show gas prices: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to show gas prices: {e}")


# Cart Commands
@click.group()
@click.help_option("-h", "--help")
def cart_group():
    """Manage shopping cart and fulfillment."""
    pass


@cart_group.command("show")
def cart_show():
    """Show current shopping cart."""
    logger = logging.getLogger(__name__)
    logger.debug("Cart show command called")

    try:
        client = get_meijer_client()

        if not client.cart:
            logger.warning("Cart module not available")
            click.echo("❌ Cart functionality not available")
            return

        logger.debug("Fetching cart contents")

        # Refresh cart data to ensure we have the latest
        try:
            client.cart.refresh()
            logger.debug("Cart refreshed successfully")
        except Exception as e:
            logger.warning(f"Could not refresh cart: {e}")
            click.echo(
                "⚠️ Could not refresh cart data, showing cached data if available"
            )

        cart_items = client.cart.items
        logger.debug(f"Retrieved {len(cart_items)} cart items")

        if not cart_items:
            click.echo("🛒 Your shopping cart is empty!")
            return

        from rich.console import Console
        from rich.table import Table

        logger.debug("Using rich for cart table")
        console = Console()
        table = Table(
            title=f"Shopping Cart ({len(cart_items)} items)",
            show_header=True,
            header_style="bold cyan",
        )

        table.add_column("#", style="cyan", no_wrap=True)
        table.add_column("Item", style="cyan", no_wrap=True)
        table.add_column("Qty", style="cyan", no_wrap=True)
        table.add_column("Price", style="cyan", no_wrap=True)
        table.add_column("Total", style="cyan", no_wrap=True)
        table.add_column("Status", style="cyan", no_wrap=True)

        total_cost = 0.0
        for i, item in enumerate(cart_items, 1):
            # Get item details with proper fallbacks
            item_name = getattr(item, "name", "Unknown Item")
            item_qty = getattr(item, "current_quantity", getattr(item, "quantity", 1))
            item_price = getattr(item, "price", 0.0)
            item_total = item_price * item_qty if item_price else 0.0
            item_status = "✅" if getattr(item, "available", True) else "❌"

            total_cost += item_total

            price_str = f"${item_price:.2f}" if item_price else "N/A"
            total_str = f"${item_total:.2f}" if item_total else "N/A"

            table.add_row(
                str(i), item_name, str(item_qty), price_str, total_str, item_status
            )

        console.print(table)

        # Show cart summary
        click.echo("\n💰 Cart Summary:")
        click.echo(f"   Total Items: {client.cart.total_quantity}")
        click.echo(f"   Unique Items: {client.cart.unique_item_count}")
        click.echo(f"   Total Cost: ${total_cost:.2f}")

        if hasattr(client.cart, "cart_id") and client.cart.cart_id:
            click.echo(f"   Cart ID: {client.cart.cart_id}")

        logger.debug(f"Displayed {len(cart_items)} cart items")

    except Exception as e:
        logger.error(f"Failed to show cart: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to show cart: {e}")


@cart_group.command("add")
@click.argument("upc", required=True)
@click.option("--quantity", "-q", default=1, help="Quantity to add (default: 1)")
@click.option("--store", "-s", default="217", help="Store ID (default: 217)")
def cart_add(upc: str, quantity: int, store: str):
    """Add an item to the cart by UPC code."""
    logger = logging.getLogger(__name__)
    logger.debug(f"Cart add command called: UPC={upc}, qty={quantity}, store={store}")

    try:
        client = get_meijer_client()

        if not client.cart:
            logger.warning("Cart module not available")
            click.echo("❌ Cart functionality not available")
            return

        # Set store ID if different from default
        if store != client.cart.store_id:
            client.cart.store_id = store
            logger.debug(f"Store ID set to {store}")

        logger.debug(f"Adding item with UPC {upc}, quantity {quantity}")

        # Try to add the item
        success = client.cart.add_item_by_upc(upc, quantity)

        if success:
            click.echo(f"✅ Successfully added {quantity}x item with UPC {upc} to cart")

            # Refresh and show updated cart
            try:
                client.cart.refresh()
                click.echo(f"🛒 Cart now contains {client.cart.total_quantity} items")
            except Exception as e:
                logger.warning(f"Could not refresh cart after adding item: {e}")
        else:
            click.echo(f"❌ Failed to add item with UPC {upc} to cart")
            click.echo("💡 Check if the UPC is valid and the item is available")

    except Exception as e:
        logger.error(f"Failed to add item to cart: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to add item to cart: {e}")


@cart_group.command("remove")
@click.argument("item_index", type=int, required=True)
@click.option("--quantity", "-q", help="Quantity to remove (default: remove all)")
def cart_remove(item_index: int, quantity: Optional[int]):
    """Remove an item from the cart by index number."""
    logger = logging.getLogger(__name__)
    logger.debug(f"Cart remove command called: index={item_index}, qty={quantity}")

    try:
        client = get_meijer_client()

        if not client.cart:
            logger.warning("Cart module not available")
            click.echo("❌ Cart functionality not available")
            return

        cart_items = client.cart.items

        if not cart_items:
            click.echo("🛒 Your shopping cart is empty!")
            return

        if item_index < 1 or item_index > len(cart_items):
            click.echo(
                f"❌ Invalid item index {item_index}. Cart has {len(cart_items)} items."
            )
            return

        item = cart_items[item_index - 1]
        item_name = getattr(item, "name", f"Item #{item_index}")
        current_qty = getattr(item, "current_quantity", getattr(item, "quantity", 1))

        # Get the entry number for the item
        entry_number = getattr(item, "entry_number", None)
        if not entry_number:
            click.echo(f"❌ Cannot remove {item_name} - no entry number available")
            return

        if quantity is None:
            # Remove all of this item
            click.echo(f"🗑️ Removing all {current_qty}x {item_name} from cart")
            success = client.cart.remove_item(entry_number)
            if success:
                click.echo(f"✅ Successfully removed {item_name} from cart")
                # Refresh cart to show updated state
                try:
                    client.cart.refresh()
                except Exception as e:
                    logger.warning(f"Could not refresh cart after removing item: {e}")
            else:
                click.echo(f"❌ Failed to remove {item_name} from cart")
        else:
            if quantity > current_qty:
                click.echo(
                    f"❌ Cannot remove {quantity}x {item_name} - only {current_qty} in cart"
                )
                return
            if quantity == current_qty:
                # Remove all of this item
                click.echo(f"🗑️ Removing all {current_qty}x {item_name} from cart")
                success = client.cart.remove_item(entry_number)
            else:
                # Update quantity to remaining amount
                new_qty = current_qty - quantity
                click.echo(
                    f"🗑️ Removing {quantity}x {item_name} from cart (keeping {new_qty})"
                )
                success = client.cart.update_item_quantity(entry_number, new_qty)

            if success:
                click.echo("✅ Successfully updated cart")
                # Refresh cart to show updated state
                try:
                    client.cart.refresh()
                except Exception as e:
                    logger.warning(f"Could not refresh cart after updating item: {e}")
            else:
                click.echo("❌ Failed to update cart")

    except Exception as e:
        logger.error(f"Failed to remove item from cart: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to remove item from cart: {e}")


@cart_group.command("clear")
def cart_clear():
    """Clear all items from the shopping cart."""
    logger = logging.getLogger(__name__)
    logger.debug("Cart clear command called")

    try:
        client = get_meijer_client()

        if not client.cart:
            logger.warning("Cart module not available")
            click.echo("❌ Cart functionality not available")
            return

        cart_items = client.cart.items

        if not cart_items:
            click.echo("🛒 Your shopping cart is already empty!")
            return

        click.echo(f"⚠️  This will remove {len(cart_items)} items from your cart.")
        if not click.confirm("Are you sure you want to continue?"):
            click.echo("❌ Operation cancelled")
            return

        click.echo(f"🗑️ Clearing {len(cart_items)} items from cart...")

        # Clear cart by removing items one by one
        removed_count = 0
        failed_count = 0

        for item in cart_items:
            entry_number = getattr(item, "entry_number", None)
            if entry_number:
                if client.cart.remove_item(entry_number):
                    removed_count += 1
                else:
                    failed_count += 1
            else:
                failed_count += 1

        if failed_count == 0:
            click.echo(f"✅ Successfully cleared all {removed_count} items from cart")
        else:
            click.echo(
                f"⚠️ Cleared {removed_count} items, {failed_count} failed to remove"
            )

        # Refresh cart to show updated state
        try:
            client.cart.refresh()
        except Exception as e:
            logger.warning(f"Could not refresh cart after clearing: {e}")

    except Exception as e:
        logger.error(f"Failed to clear cart: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to clear cart: {e}")


@cart_group.command("info")
def cart_info():
    """Show detailed cart information and statistics."""
    logger = logging.getLogger(__name__)
    logger.debug("Cart info command called")

    try:
        client = get_meijer_client()

        if not client.cart:
            logger.warning("Cart module not available")
            click.echo("❌ Cart functionality not available")
            return

        # Refresh cart data
        try:
            client.cart.refresh()
            logger.debug("Cart refreshed successfully")
        except Exception as e:
            logger.warning(f"Could not refresh cart: {e}")
            click.echo(
                "⚠️ Could not refresh cart data, showing cached data if available"
            )

        cart_items = client.cart.items

        click.echo("🛒 Cart Information")
        click.echo("=" * 50)

        if not cart_items:
            click.echo("Your shopping cart is empty!")
            return

        # Basic stats
        click.echo("📊 Cart Statistics:")
        click.echo(f"   Total Items: {client.cart.total_quantity}")
        click.echo(f"   Unique Items: {client.cart.unique_item_count}")
        click.echo(f"   Cart ID: {client.cart.cart_id or 'Not available'}")
        click.echo(f"   Store ID: {client.cart.store_id}")

        # Item categories
        if hasattr(client.cart, "alcohol_items") and client.cart.alcohol_items:
            click.echo(f"   🍷 Alcohol Items: {len(client.cart.alcohol_items)}")
        if hasattr(client.cart, "tobacco_items") and client.cart.tobacco_items:
            click.echo(f"   🚬 Tobacco Items: {len(client.cart.tobacco_items)}")
        if hasattr(client.cart, "fragile_items") and client.cart.fragile_items:
            click.echo(f"   🥚 Fragile Items: {len(client.cart.fragile_items)}")
        if hasattr(client.cart, "heavy_items") and client.cart.heavy_items:
            click.echo(f"   🏋️ Heavy Items: {len(client.cart.heavy_items)}")

        # Availability status
        available_count = len(
            [item for item in cart_items if getattr(item, "available", True)]
        )
        unavailable_count = len(cart_items) - available_count

        click.echo("\n📋 Item Status:")
        click.echo(f"   ✅ Available: {available_count}")
        click.echo(f"   ❌ Unavailable: {unavailable_count}")

        # Price breakdown
        total_cost = 0.0
        for item in cart_items:
            item_price = getattr(item, "price", 0.0)
            item_qty = getattr(item, "current_quantity", getattr(item, "quantity", 1))
            total_cost += item_price * item_qty

        click.echo("\n💰 Price Summary:")
        click.echo(f"   Total Cost: ${total_cost:.2f}")
        if cart_items:
            avg_price = total_cost / client.cart.total_quantity
            click.echo(f"   Average Price per Item: ${avg_price:.2f}")

    except Exception as e:
        logger.error(f"Failed to show cart info: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to show cart info: {e}")


@cart_group.command("slots")
@click.option("--date", "-d", help="Preferred date (YYYY-MM-DD format)")
@click.option("--delivery", is_flag=True, help="Show delivery slots instead of pickup")
def cart_slots(date: Optional[str], delivery: bool):
    """Show available pickup or delivery time slots."""
    logger = logging.getLogger(__name__)
    logger.debug(f"Cart slots command called: date={date}, delivery={delivery}")

    try:
        client = get_meijer_client()

        if not client.cart:
            logger.warning("Cart module not available")
            click.echo("❌ Cart functionality not available")
            return

        # Parse date if provided
        target_date = None
        if date:
            try:
                from datetime import datetime

                target_date = datetime.strptime(date, "%Y-%m-%d")
                logger.debug(f"Parsed target date: {target_date}")
            except ValueError:
                click.echo("❌ Invalid date format. Use YYYY-MM-DD (e.g., 2025-08-22)")
                return

        click.echo(f"🕐 Available {'Delivery' if delivery else 'Pickup'} Slots")
        click.echo("=" * 50)

        try:
            if delivery:
                slots = client.cart.get_delivery_slots(target_date)
            else:
                slots = client.cart.get_pickup_slots(target_date)

            if not slots:
                click.echo("❌ No available slots found")
                return

            from rich.console import Console
            from rich.table import Table

            console = Console()
            table = Table(
                title=f"Available {'Delivery' if delivery else 'Pickup'} Slots",
                show_header=True,
                header_style="bold cyan",
            )

            table.add_column("Time", style="cyan", no_wrap=True)
            table.add_column("Duration", style="cyan", no_wrap=True)
            table.add_column("Availability", style="cyan", no_wrap=True)
            table.add_column("Peak Time", style="cyan", no_wrap=True)

            for slot in slots:
                time_str = f"{slot.start_time.strftime('%I:%M %p')} - {slot.end_time.strftime('%I:%M %p')}"
                duration = f"{slot.duration_minutes} min"
                availability = (
                    f"{slot.availability_percentage:.0f}%"
                    if hasattr(slot, "availability_percentage")
                    else "N/A"
                )
                peak_indicator = "🕐" if slot.peak_time else ""

                table.add_row(time_str, duration, availability, peak_indicator)

            console.print(table)

        except Exception as e:
            logger.warning(f"Could not retrieve slots: {e}")
            click.echo(f"⚠️ Could not retrieve available slots: {e}")

    except Exception as e:
        logger.error(f"Failed to show cart slots: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to show cart slots: {e}")


@cart_group.command("set-store")
@click.argument("store_id", required=True)
def cart_set_store(store_id: str):
    """Set the store for cart operations."""
    logger = logging.getLogger(__name__)
    logger.debug(f"Cart set-store command called with store_id: {store_id}")

    try:
        client = get_meijer_client()

        if not client.cart:
            logger.warning("Cart module not available")
            click.echo("❌ Cart functionality not available")
            return

        # Set the store ID
        client.cart.store_id = store_id
        logger.debug(f"Set store ID to: {store_id}")

        click.echo(f"🏪 Store set to {store_id}")
        click.echo("💡 This store will be used for all future cart operations")

    except Exception as e:
        logger.error(f"Failed to set store: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to set store: {e}")


@cart_group.command("checkout")
@click.option(
    "--method",
    "-m",
    type=click.Choice(["pickup", "delivery"]),
    default="pickup",
    help="Fulfillment method",
)
def cart_checkout(method: str):
    """Proceed to checkout with current cart."""
    logger = logging.getLogger(__name__)
    logger.debug(f"Cart checkout command called with method: {method}")

    try:
        client = get_meijer_client()

        if not client.cart:
            logger.warning("Cart module not available")
            click.echo("❌ Cart functionality not available")
            return

        # Check if cart has items
        cart_items = client.cart.items
        if not cart_items:
            click.echo("🛒 Your cart is empty! Add some items before checkout.")
            return

        click.echo(f"🛒 Proceeding to checkout with {len(cart_items)} items")
        click.echo(f"📦 Method: {method}")

        # Note: This would need checkout implementation in the cart class
        click.echo("⚠️ Checkout functionality not yet implemented in cart class")
        click.echo("💡 Use the web interface to complete your purchase")

    except Exception as e:
        logger.error(f"Failed to proceed to checkout: {e}", exc_info=True)
        raise click.ClickException(f"❌ Failed to proceed to checkout: {e}")


# Settings Commands
@click.group()
@click.help_option("-h", "--help")
def settings_group():
    """Manage account settings and preferences."""
    pass


@settings_group.command("show")
def settings_show():
    """Show local application configuration (TOML)."""
    from ..app_config import get_app_config_path, get_home_store_id, load_app_config

    path = get_app_config_path()
    click.echo(f"📁 Config file: {path}")
    if not path.exists():
        click.echo("   (file does not exist yet)")
    home_store = get_home_store_id()
    click.echo(f"🏠 Home store: {home_store or 'not set'}")
    config = load_app_config()
    if config:
        click.echo("📄 Sections: " + ", ".join(sorted(config.keys())))


@settings_group.command("set-home-store")
@click.argument("store_id")
def settings_set_home_store(store_id: str):
    """Set the default/home store ID in the local TOML config."""
    from ..app_config import get_app_config_path, set_home_store_id

    try:
        path = set_home_store_id(store_id)
    except ValueError as exc:
        raise click.ClickException(f"❌ {exc}")
    click.echo(f"✅ Home store set to {store_id}")
    click.echo(f"📁 Saved to {path}")
    click.echo(f"   ({get_app_config_path()})")


settings_group.add_command(settings_command, name="account")


# Authentication Commands - Restructured as a group
@click.group()
def auth_group():
    """Manage Meijer authentication and tokens.

    Authentication is token capture only (no email 2FA or interactive login):

    1. LOG EXTRACTION: meijer auth log --mode <mode>
       - auto: Automatically detect best available tokens in mitmproxy logs
       - full: Complete OAuth2 capture with refresh tokens (recommended)
       - quick: Bearer token capture for immediate use

    2. STATUS: meijer auth status
       - Show current authentication status and token information

    3. REFRESH: meijer auth refresh
       - Force refresh of captured tokens (requires a refresh token)

    4. LOGOUT: meijer auth logout
       - Clear stored tokens

    For persistent authentication: meijer auth log --mode full
    For immediate access: meijer auth log --mode quick
    """
    pass


def _print_extracted_token_banner(kind: str) -> None:
    """Print a full-width banner for full vs quick token extraction."""
    width = 62
    bar = "=" * width
    if kind == "full":
        title = "FULL TOKENS"
        detail = "Access + refresh. Session can be renewed without recapture."
    else:
        title = "QUICK TOKEN"
        detail = "Access/bearer only. Recapture a log when it expires."
    click.echo("")
    click.echo(bar)
    click.echo(f"  {title}")
    click.echo(f"  {detail}")
    click.echo(bar)


@auth_group.command("log")
@click.option(
    "--mode",
    "-m",
    type=click.Choice(["auto", "full", "quick"]),
    default="auto",
    help="Authentication mode: auto (detect), full (complete login), quick (token only)",
)
@click.option(
    "--log-file",
    "-f",
    help="Specific mitmproxy log file to analyze (default: auto-detect)",
)
@click.option(
    "--output",
    "-o",
    help="Output file for tokens (default: config directory)",
)
def auth_log_command(mode: str, log_file: Optional[str], output: str = None):
    """Authenticate with Meijer API by extracting tokens from mitmproxy logs.

    Two authentication modes available:

    1. FULL LOGIN: Complete OAuth2 flow with refresh tokens
       - User needs to log out and log back into Meijer app
       - Captures all tokens (access, refresh, bearer)
       - Tokens can be refreshed automatically

    2. QUICK TOKEN: Just capture latest bearer token
       - User just needs to use Meijer app briefly
       - Captures only the current bearer token
       - Tokens cannot be refreshed automatically
    """
    click.echo("🔐 Meijer Authentication from Logs")
    click.echo("=" * 50)

    # Note: This command extracts tokens from log files only - no network calls made

    # Determine authentication mode
    if mode == "auto":
        click.echo("🔍 Auto-detecting authentication type from logs...")
    elif mode == "full":
        click.echo(
            "🔐 FULL LOGIN MODE: Capturing complete OAuth2 flow with refresh tokens"
        )
        click.echo("💡 This requires a complete login sequence in the Meijer app")
    elif mode == "quick":
        click.echo("⚡ QUICK TOKEN MODE: Capturing latest bearer token only")
        click.echo("💡 Just use the Meijer app briefly to generate some API calls")

    click.echo("\n📋 Extracting tokens from mitmproxy logs...")

    # Set default output path to config directory if not specified
    if output is None:
        from ..auth import get_meijer_config_path

        output = get_meijer_config_path("auth.json")
        click.echo(f"📁 Using default output: {output}")

    # Find the log file to analyze
    if log_file:
        if not os.path.exists(log_file):
            click.echo(f"❌ Specified log file not found: {log_file}")
            return
        target_log = log_file
        click.echo(f"📁 Using specified log file: {target_log}")
    else:
        # Auto-detect the most recent log file
        import glob

        # Look in current directory first, then in logs/ subdirectory
        log_files = glob.glob("meijer_mitm_*.log")
        if not log_files:
            # Try logs/ subdirectory
            log_files = glob.glob("logs/meijer_mitm_*.log")

        if not log_files:
            click.echo("❌ No meijer mitmproxy log files found!")
            click.echo(
                "💡 Make sure you have captured authentication traffic with mitmproxy"
            )
            click.echo("💡 Or specify a log file with --log-file")
            return

        # Sort by modification time, newest first
        log_files.sort(key=lambda x: os.path.getmtime(x), reverse=True)

        # Filter out empty log files
        valid_log_files = [f for f in log_files if os.path.getsize(f) > 0]
        if not valid_log_files:
            click.echo("❌ No valid (non-empty) meijer mitmproxy log files found!")
            click.echo("💡 All found log files are empty (0 bytes)")
            return

        target_log = valid_log_files[0]
        click.echo(f"📁 Using auto-detected log file: {target_log}")

    # Run the integrated auth log analyzer
    try:
        from ..auth_log_analyzer import MeijerAuthLogAnalyzer

        click.echo(f"🔍 Analyzing log file: {target_log}")

        # Create analyzer
        analyzer = MeijerAuthLogAnalyzer(target_log)
        analyzer.auth_file = output

        # Handle different modes with fallback logic
        if mode == "full":
            click.echo(
                "🔐 FULL LOGIN MODE: Attempting complete OAuth2 flow extraction..."
            )
            success = analyzer.analyze_and_extract_full_login()

            if not success:
                click.echo(
                    "⚠️ Full login extraction failed, falling back to Quick mode..."
                )
                click.echo(
                    "⚡ QUICK FALLBACK: Extracting bearer tokens from API calls..."
                )
                success = analyzer.analyze_and_extract_quick_token()

                if success:
                    click.echo("✅ Quick fallback successful - extracted bearer token")
                else:
                    click.echo("❌ Both Full and Quick modes failed")
                    return
            else:
                click.echo(
                    "✅ Full login extraction successful - got refreshable tokens"
                )

        elif mode == "quick":
            click.echo(
                "⚡ QUICK TOKEN MODE: Extracting bearer tokens from API calls..."
            )
            success = analyzer.analyze_and_extract_quick_token()

            if not success:
                click.echo("❌ Quick token extraction failed")
                return

        else:  # auto mode
            click.echo("🔍 AUTO MODE: Detecting best available authentication...")
            success = analyzer.analyze_and_extract()

            if not success:
                click.echo("❌ Auto-detection failed")
                return

        if success:
            click.echo("\n🎉 SUCCESS: Auth log analysis completed successfully!")
            click.echo(f"Tokens saved to: {output}")

            extracted_kind = None
            if os.path.exists(output):
                import json

                with open(output, "r") as f:
                    token_data = json.load(f)

                click.echo("\n🔑 Token Summary:")
                click.echo(
                    f"   Access Token: {token_data.get('access_token', 'None')[:30]}..."
                )
                if token_data.get("refresh_token"):
                    click.echo(
                        f"   Refresh Token: {token_data.get('refresh_token', 'None')[:30]}..."
                    )
                    extracted_kind = "full"
                else:
                    click.echo("   ❌ No refresh token - tokens cannot be refreshed")
                    extracted_kind = "quick"

                click.echo(f"   Source: {token_data.get('source', 'Unknown')}")
                click.echo(
                    f"   Extracted At: {token_data.get('extracted_at', 'Unknown')}"
                )

                click.echo("\n💡 To test the extracted tokens, run:")
                click.echo("   meijer list show")
                click.echo("   meijer search 'test'")
                click.echo("   meijer stores")

            if extracted_kind:
                _print_extracted_token_banner(extracted_kind)

        else:
            click.echo("\n❌ FAILED: Auth log analysis failed")
            click.echo("No tokens could be extracted from the log file")
            return

    except ImportError as e:
        click.echo(f"❌ Auth log analyzer not available: {e}")
        click.echo("💡 This feature requires the auth_log_analyzer module")
        return
    except Exception as e:
        click.echo(f"❌ Error during auth log analysis: {e}")
        return


@auth_group.command("logout")
def auth_logout_command():
    """Logout from Meijer and clear stored tokens."""
    click.echo("🚪 Meijer Logout")
    click.echo("=" * 50)

    try:
        from ..auth import TokenStorage

        # Clear stored tokens
        token_storage = TokenStorage()
        if token_storage.has_tokens():
            token_storage.clear_tokens()
            click.echo("✅ Stored tokens cleared")
        else:
            click.echo("ℹ️ No stored tokens found")

        # Also clear any stored credentials if they exist
        credentials_file = os.path.expanduser("~/.config/meijer/login.txt")
        if os.path.exists(credentials_file):
            os.remove(credentials_file)
            click.echo("✅ Stored credentials cleared")

        click.echo(
            "🎉 Logout complete! You'll need to login again to use Meijer services."
        )

    except Exception as e:
        click.echo(f"❌ Error during logout: {e}")



@auth_group.command("status")
def auth_status_command():
    """Show current authentication status and token information.

    This command prominently displays refresh token status and provides
    guidance on how to obtain refresh tokens for automatic token renewal.

    Use -v flag to see detailed token information and warnings.
    """
    click.echo("📊 Meijer Authentication Status")
    click.echo("=" * 50)

    try:
        from ..auth import TokenStorage

        token_storage = TokenStorage()
        if token_storage.has_tokens():
            tokens = token_storage.get_valid_tokens()
            if tokens:
                click.echo("✅ Authenticated")
                click.echo(f"🔑 Access token: {tokens.access_token[:30]}...")

                # Prominently display refresh token status
                if tokens.refresh_token and tokens.refresh_token.strip():
                    click.echo(f"🔄 Refresh token: {tokens.refresh_token[:30]}...")
                    click.echo("✅ Token refresh capability: ENABLED")
                else:
                    click.echo("⚠️  Refresh token: NOT AVAILABLE")
                    click.echo("❌ Token refresh capability: DISABLED")
                    click.echo(
                        "💡 Use 'meijer auth log --mode full' to get refresh tokens"
                    )

                click.echo(f"⏰ Expires in: {tokens.expires_in} seconds")

                # Test if tokens are still valid
                try:
                    from ..client import Meijer

                    test_client = Meijer()
                    items = test_client.list.get()
                    click.echo(
                        f"✅ Tokens valid - Found {len(items)} shopping list items"
                    )
                except Exception as e:
                    click.echo(f"⚠️ Tokens may be expired: {e}")
            else:
                click.echo("❌ Tokens found but invalid")
        else:
            click.echo("❌ Not authenticated")
            click.echo("💡 Use 'meijer auth log' to authenticate")

    except Exception as e:
        click.echo(f"❌ Error checking status: {e}")


@auth_group.command("refresh")
@click.option(
    "--force", "-f", is_flag=True, help="Force refresh even if tokens are not expired"
)
def auth_refresh_command(force: bool):
    """Force refresh of authentication tokens.

    This command manually triggers a token refresh to test the refresh functionality
    and ensure tokens are working correctly.

    Use this to test your refresh token setup:
    1. meijer list show
    2. meijer auth refresh
    3. meijer list show

    This verifies that token refresh works correctly.
    """
    click.echo("🔄 Forcing Token Refresh")
    click.echo("=" * 50)

    try:
        from ..auth import TokenStorage

        token_storage = TokenStorage()
        if not token_storage.has_tokens():
            click.echo("❌ No tokens found")
            click.echo("💡 Use 'meijer auth log --mode full' to authenticate first")
            return

        tokens = token_storage.get_valid_tokens()
        if not tokens or not tokens.refresh_token or not tokens.refresh_token.strip():
            click.echo("❌ No refresh token available")
            click.echo("💡 Use 'meijer auth log --mode full' to get refreshable tokens")
            return

        click.echo(f"🔑 Current access token: {tokens.access_token[:30]}...")
        click.echo(f"🔄 Refresh token: {tokens.refresh_token[:30]}...")

        if not force and not tokens.is_expired(buffer_seconds=0):
            click.echo("⚠️  Tokens are not expired yet")
            click.echo("💡 Use --force to refresh anyway")
            return

        click.echo("🔄 Attempting token refresh...")

        # Force refresh using token storage
        if token_storage.refresh_tokens(tokens.refresh_token):
            click.echo("✅ Token refresh successful!")

            # Load the new tokens
            click.echo(f"🔑 New access token: {tokens.access_token[:30]}...")
            click.echo(f"⏰ New expiration: {tokens.expires_in} seconds")

            # Test the new tokens
            click.echo("\n🧪 Testing new tokens...")
            try:
                from ..client import Meijer

                test_client = Meijer()
                items = test_client.list.get()
                click.echo(
                    f"✅ New tokens work - Found {len(items)} shopping list items"
                )
            except Exception as e:
                click.echo(f"❌ New tokens failed: {e}")
                return

        else:
            click.echo("❌ Token refresh failed")
            click.echo(
                "💡 You may need to re-authenticate with 'meijer auth log --mode full'"
            )
            return

    except Exception as e:
        click.echo(f"❌ Error during token refresh: {e}")
        click.echo("💡 Check your authentication setup and try again")


# Categories Commands
@click.group()
@click.help_option("-h", "--help")
def categories_group():
    """Browse Meijer product categories and departments."""
    pass


@categories_group.command("list")
@click.option("--store", "-s", help="Store ID to filter categories")
@click.option("--limit", "-l", default=20, help="Maximum number of categories to show")
def categories_list(store: Optional[str], limit: int):
    """List available product categories and departments."""
    try:
        client = get_meijer_client()

        click.echo("🔄 Loading categories...")
        categories = client.get_categories(store_id=store)

        if not categories:
            click.echo("⚠️ No categories found")
            return

        click.echo(f"✅ Found {len(categories)} categories")

        # Display categories in a table
        from rich import box
        from rich.console import Console
        from rich.table import Table

        console = Console()

        table = Table(
            title="Available Categories",
            show_header=True,
            header_style="bold magenta",
            border_style="blue",
            box=box.ROUNDED,
        )

        table.add_column("Name", style="cyan", no_wrap=True)
        table.add_column("ID", style="yellow")
        table.add_column("Products", justify="right", style="green")
        table.add_column("Subcategories", justify="right", style="red")
        table.add_column("Description", style="white")

        for category in categories[:limit]:
            subcategory_count = (
                len(category.subcategories) if category.subcategories else 0
            )
            description = category.description or "No description"

            table.add_row(
                category.name,
                category.id,
                str(category.product_count),
                str(subcategory_count),
                description[:40] + "..." if len(description) > 40 else description,
            )

        console.print(table)

        if len(categories) > limit:
            click.echo(f"... and {len(categories) - limit} more categories")

    except Exception as e:
        raise click.ClickException(f"❌ Failed to list categories: {e}")


@categories_group.command("products")
@click.argument("category_id")
@click.option("--store", "-s", help="Store ID to filter products")
@click.option("--page", "-p", default=1, help="Page number (default: 1)")
@click.option("--limit", "-l", default=10, help="Products per page (default: 10)")
@click.option(
    "--sort",
    default="relevance",
    help="Sort method (relevance, price_asc, price_desc, name_asc, name_desc)",
)
def categories_products(
    category_id: str, store: Optional[str], page: int, limit: int, sort: str
):
    """Show products in a specific category."""
    try:
        client = get_meijer_client()

        click.echo(f"🔄 Loading products for category {category_id}...")
        products = client.get_category_products(
            category_id=category_id,
            store_id=store,
            page=page,
            limit=limit,
            sort_by=sort,
        )

        if not products:
            click.echo("⚠️ No products found in this category")
            return

        click.echo(f"✅ Found {len(products)} products")

        # Display products in a table
        from rich import box
        from rich.console import Console
        from rich.table import Table

        console = Console()

        table = Table(
            title=f"Products in Category (Page {page})",
            show_header=True,
            header_style="bold magenta",
            border_style="green",
            box=box.ROUNDED,
        )

        table.add_column("Name", style="cyan", no_wrap=True)
        table.add_column("Price", justify="right", style="green")
        table.add_column("Brand", style="yellow")
        table.add_column("On Sale", justify="center", style="red")
        table.add_column("UPC", style="blue")

        for product in products:
            price_text = f"${product.price:.2f}" if product.price else "N/A"
            if product.is_on_sale and product.original_price:
                price_text += f" (was ${product.original_price:.2f})"

            table.add_row(
                product.name[:40] + "..." if len(product.name) > 40 else product.name,
                price_text,
                product.brand or "N/A",
                "🆕" if product.is_on_sale else "✓",
                product.upc or "N/A",
            )

        console.print(table)

    except Exception as e:
        raise click.ClickException(f"❌ Failed to get category products: {e}")


@categories_group.command("search")
@click.argument("query")
@click.option("--store", "-s", help="Store ID to filter results")
@click.option("--limit", "-l", default=10, help="Maximum number of results")
def categories_search(query: str, store: Optional[str], limit: int):
    """Search for categories by name or description."""
    try:
        client = get_meijer_client()

        click.echo(f"🔍 Searching for categories matching '{query}'...")
        results = client.search_categories(query, store_id=store, limit=limit)

        if not results:
            click.echo("🔍 No categories found matching your search")
            return

        click.echo(f"✅ Found {len(results)} matching categories")

        # Display search results
        from rich import box
        from rich.console import Console
        from rich.table import Table

        console = Console()

        table = Table(
            title="Search Results",
            show_header=True,
            header_style="bold magenta",
            border_style="yellow",
            box=box.ROUNDED,
        )

        table.add_column("Name", style="cyan", no_wrap=True)
        table.add_column("ID", style="yellow")
        table.add_column("Products", justify="right", style="green")
        table.add_column("Description", style="white")

        for category in results:
            description = category.description or "No description"

            table.add_row(
                category.name,
                category.id,
                str(category.product_count),
                description[:50] + "..." if len(description) > 50 else description,
            )

        console.print(table)

    except Exception as e:
        raise click.ClickException(f"❌ Search failed: {e}")


@categories_group.command("browse")
@click.option("--store", "-s", help="Store ID for filtering")
def categories_browse(store: Optional[str]):
    """Launch the interactive category browser TUI."""
    try:
        client = get_meijer_client()

        click.echo("🚀 Launching interactive category browser...")
        click.echo("💡 Use the following commands in the TUI:")
        click.echo("  • Type category names or numbers to browse")
        click.echo("  • Use 's' to search categories")
        click.echo("  • Use 'a' to add products to cart")
        click.echo("  • Use 'h' to go back/up one level")
        click.echo("  • Use 'q' to quit")
        click.echo("  • Use '?' for help")

        click.echo("\n⏸️ Press Enter to launch...")
        input()

        # Launch the category browser
        client.browse_categories(store_id=store)

    except Exception as e:
        raise click.ClickException(f"❌ Failed to launch category browser: {e}")
