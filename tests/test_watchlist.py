"""Tests for TOML watchlists and per-category CSV snapshots."""

from types import SimpleNamespace
from unittest.mock import Mock

from meijer.price_watch.csv_cache import get_category_csv_path, read_rows
from meijer.price_watch.snapshot import snapshot_categories, snapshot_prices
from meijer.price_watch.watchlist import (
    classify_kind,
    empty_watchlist,
    get_watchlist_path,
    items_for_snapshot,
    merge_search_into_watchlist,
    save_watchlist,
)


def test_enhanced_search_has_text_search():
    from meijer.enhanced_search import EnhancedSearch

    client = SimpleNamespace(_make_request=Mock())
    enhanced = EnhancedSearch(client)
    text = SimpleNamespace()
    text.search = Mock(return_value=SimpleNamespace(results=[], total_results=0))
    enhanced._text_search = text
    enhanced.search("Lego Jurassic World", results_per_page=24, page=1, store_id="71")
    text.search.assert_called_once()
    assert text.search.call_args[0][0] == "Lego Jurassic World"


def test_read_item_price_from_raw_data():
    from meijer.price_watch.snapshot import read_item_price

    item = SimpleNamespace(
        _price=None,
        sale_price=None,
        raw_data={"data": {"discountSalePriceValue": "29.99", "ean": "111"}},
    )
    assert read_item_price(item) == 29.99


def test_record_search_observations(tmp_path):
    from meijer.price_watch.snapshot import record_search_observations

    item = SimpleNamespace(
        upc="67341940946",
        title="LEGO Jurassic World T. rex River Escape 76975",
        _price=79.99,
        sale_price=None,
        store_id="71",
        id="67341940946",
        raw_data=None,
    )
    result = record_search_observations(
        [item],
        query="Lego Jurassic World",
        category="sales",
        store_id="71",
        output=tmp_path / "sales.csv",
    )
    assert result["written"] == 1
    rows = list(read_rows(tmp_path / "sales.csv"))
    assert rows[0]["upc"] == "67341940946"
    assert rows[0]["price"] == "79.99"
    assert rows[0]["query"] == "Lego Jurassic World"


def test_classify_kind_all_tokens():
    query = "Lego Jurassic World"
    assert classify_kind("LEGO Jurassic World Dilophosaurus Ambush", query) == "hit"
    assert classify_kind("LEGO City Police Station", query) == "related"


def test_watchlist_roundtrip_and_merge(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = get_watchlist_path("sales")
    assert path == tmp_path / "meijer" / "watch" / "sales.toml"

    watchlist = empty_watchlist(query="Lego Jurassic World", store_id="71")
    watchlist = merge_search_into_watchlist(
        watchlist,
        query="Lego Jurassic World",
        items=[
            {
                "upc": "111",
                "title": "LEGO Jurassic World Set",
                "kind": "hit",
                "query": "Lego Jurassic World",
            },
            {
                "upc": "222",
                "title": "LEGO City Truck",
                "kind": "related",
                "query": "Lego Jurassic World",
            },
        ],
        store_id="71",
    )
    save_watchlist(path, watchlist)
    text = path.read_text(encoding="utf-8")
    assert "111" in text
    assert 'query = "Lego Jurassic World"' in text

    hits = items_for_snapshot(watchlist)
    assert [row["upc"] for row in hits] == ["111"]
    both = items_for_snapshot(watchlist, include_related=True)
    assert [row["upc"] for row in both] == ["111", "222"]


def test_snapshot_from_watchlist_writes_category_csv(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))

    path = get_watchlist_path("lego")
    save_watchlist(
        path,
        merge_search_into_watchlist(
            empty_watchlist(store_id="71"),
            query="Lego Jurassic World",
            items=[
                {
                    "upc": "111",
                    "title": "LEGO Jurassic World Set",
                    "kind": "hit",
                    "query": "Lego Jurassic World",
                },
                {
                    "upc": "222",
                    "title": "LEGO City Truck",
                    "kind": "related",
                    "query": "Lego Jurassic World",
                },
            ],
            store_id="71",
        ),
    )

    item = SimpleNamespace(
        upc="111",
        title="LEGO Jurassic World Set",
        _price=49.99,
        sale_price=None,
        store_id="71",
        id="111",
    )
    search = Mock()
    search.search_multiple_upcs.return_value = [item]
    client = SimpleNamespace(search=search)

    results = snapshot_categories(client, ["lego"], force=True)
    assert len(results) == 1
    assert results[0]["written"] == 1
    csv_path = get_category_csv_path("lego")
    assert csv_path == tmp_path / "data" / "meijer" / "watch" / "lego.csv"
    assert csv_path.exists()
    rows = list(read_rows(csv_path))
    assert rows[0]["upc"] == "111"
    assert rows[0]["price"] == "49.99"
    search.search_multiple_upcs.assert_called_once()
    assert "111" in search.search_multiple_upcs.call_args[0][0]


def test_snapshot_ignores_upc_shells_and_uses_watchlist_title(tmp_path):
    from meijer.enhanced_search import UPCSearchResult
    from meijer.price_watch.snapshot import snapshot_prices

    watchlist = {
        "store_id": "71",
        "include_related": False,
        "items": [
            {
                "upc": "67341940946",
                "title": "LEGO Jurassic World T. rex River Escape 76975",
                "kind": "hit",
                "query": "Lego Jurassic World",
            }
        ],
    }
    priced = SimpleNamespace(
        upc="067341940946",
        title="LEGO Jurassic World T. rex River Escape 76975",
        _price=79.99,
        sale_price=None,
        store_id="71",
        id="067341940946",
        raw_data=None,
    )
    search = Mock()
    search.search_multiple_upcs.return_value = {
        "67341940946": UPCSearchResult(upc="67341940946", found=False, product=None)
    }
    search.search.return_value = SimpleNamespace(results=[priced], total_results=1)
    client = SimpleNamespace(search=search)
    out = tmp_path / "sales.csv"
    result = snapshot_prices(
        client, watchlist=watchlist, store_id="71", output=out, force=True
    )
    assert result["written"] == 1
    row = list(read_rows(out))[0]
    assert row["title"].startswith("LEGO Jurassic World")
    assert row["price"] == "79.99"
    assert row["upc"] == "67341940946"


def test_snapshot_prices_watchlist_param(tmp_path):
    watchlist = {
        "store_id": "71",
        "include_related": False,
        "items": [
            {"upc": "111", "title": "Milk", "kind": "hit"},
        ],
    }
    milk = SimpleNamespace(
        upc="111",
        title="Milk",
        _price=3.49,
        sale_price=None,
        store_id="71",
        id="111",
    )
    search = Mock()
    search.search_multiple_upcs.return_value = [milk]
    client = SimpleNamespace(search=search)
    out = tmp_path / "sales.csv"
    result = snapshot_prices(client, watchlist=watchlist, output=out, force=True)
    assert result["written"] == 1
    assert list(read_rows(out))[0]["upc"] == "111"
