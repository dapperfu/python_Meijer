"""Tests for CSV price log and meijer-drops filter."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from meijer.price_watch.csv_cache import (
    append_rows,
    get_category_csv_path,
    get_price_log_path,
    is_recent,
    last_observed,
    observation_row,
    read_rows,
)
from meijer.price_watch.drops import find_drops, main
from meijer.price_watch.snapshot import snapshot_prices


def test_price_log_path_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert get_price_log_path() == tmp_path / "meijer" / "prices.csv"
    assert get_category_csv_path("sales") == tmp_path / "meijer" / "watch" / "sales.csv"


def test_append_and_read_csv(tmp_path):
    path = tmp_path / "prices.csv"
    n = append_rows(
        path,
        [
            observation_row(
                upc="123",
                title="Milk",
                price=3.49,
                store_id="71",
                source="upc",
                observed_at="2026-09-01T10:00:00-04:00",
            )
        ],
    )
    assert n == 1
    text = path.read_text(encoding="utf-8")
    assert text.startswith("observed_at,upc,title,price,")
    rows = list(read_rows(path))
    assert len(rows) == 1
    assert rows[0]["upc"] == "123"
    assert rows[0]["price"] == "3.49"

    append_rows(
        path,
        [
            observation_row(
                upc="123",
                title="Milk",
                price=2.99,
                store_id="71",
                source="upc",
                observed_at="2026-09-06T10:00:00-04:00",
            )
        ],
    )
    assert path.read_text(encoding="utf-8").count("observed_at") == 1
    assert len(list(read_rows(path))) == 2


def test_find_drops_latest_only():
    rows = [
        observation_row(
            upc="123",
            title="Milk",
            price=4.00,
            store_id="71",
            source="upc",
            observed_at="2026-08-01T00:00:00+00:00",
        ),
        observation_row(
            upc="123",
            title="Milk",
            price=3.50,
            store_id="71",
            source="upc",
            observed_at="2026-08-08T00:00:00+00:00",
        ),
        observation_row(
            upc="123",
            title="Milk",
            price=2.99,
            store_id="71",
            source="upc",
            observed_at="2026-08-15T00:00:00+00:00",
        ),
    ]
    latest = find_drops(rows, latest_only=True)
    assert len(latest) == 1
    assert latest[0]["old_price"] == "3.50"
    assert latest[0]["new_price"] == "2.99"
    assert latest[0]["drop"] == "0.51"

    all_drops = find_drops(rows, latest_only=False)
    assert len(all_drops) == 2


def test_find_drops_ignores_increases_and_tiny_moves():
    rows = [
        observation_row(
            upc="1",
            title="A",
            price=2.00,
            store_id="71",
            source="upc",
            observed_at="2026-08-01T00:00:00+00:00",
        ),
        observation_row(
            upc="1",
            title="A",
            price=2.50,
            store_id="71",
            source="upc",
            observed_at="2026-08-08T00:00:00+00:00",
        ),
        observation_row(
            upc="2",
            title="B",
            price=1.00,
            store_id="71",
            source="upc",
            observed_at="2026-08-01T00:00:00+00:00",
        ),
        observation_row(
            upc="2",
            title="B",
            price=0.999,
            store_id="71",
            source="upc",
            observed_at="2026-08-08T00:00:00+00:00",
        ),
    ]
    assert find_drops(rows, min_drop=0.01) == []


def test_meijer_drops_cli_grep_exit(tmp_path, capsys):
    path = tmp_path / "prices.csv"
    append_rows(
        path,
        [
            observation_row(
                upc="9",
                title="Eggs",
                price=4.29,
                store_id="71",
                source="upc",
                observed_at="2026-08-01T00:00:00+00:00",
            ),
            observation_row(
                upc="9",
                title="Eggs",
                price=3.29,
                store_id="71",
                source="upc",
                observed_at="2026-08-08T00:00:00+00:00",
            ),
        ],
    )
    assert main([str(path)]) == 0
    out = capsys.readouterr().out
    assert "old_price" in out
    assert "3.29" in out
    assert "1.00" in out

    empty = tmp_path / "empty.csv"
    empty.write_text("observed_at,upc,title,price,store_id,query,source,rank\n")
    assert main([str(empty)]) == 1
    assert capsys.readouterr().out == ""


def test_meijer_drops_category_name(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    path = get_category_csv_path("sales")
    path.parent.mkdir(parents=True)
    append_rows(
        path,
        [
            observation_row(
                upc="9",
                title="Eggs",
                price=4.29,
                store_id="71",
                source="upc",
                observed_at="2026-08-01T00:00:00+00:00",
            ),
            observation_row(
                upc="9",
                title="Eggs",
                price=3.29,
                store_id="71",
                source="upc",
                observed_at="2026-08-08T00:00:00+00:00",
            ),
        ],
    )
    assert main(["sales"]) == 0
    assert "3.29" in capsys.readouterr().out


def test_snapshot_upcs_and_search(tmp_path):
    milk = SimpleNamespace(
        upc="111",
        title="Milk",
        _price=3.49,
        sale_price=None,
        store_id="71",
        id="111",
    )
    coffee = SimpleNamespace(
        upc="222",
        title="Coffee",
        _price=6.99,
        sale_price=None,
        store_id="71",
        id="222",
    )
    search = Mock()
    search.search_multiple_upcs.return_value = [milk]
    search.search.return_value = SimpleNamespace(results=[coffee])
    client = SimpleNamespace(search=search)

    path = tmp_path / "prices.csv"
    result = snapshot_prices(
        client,
        upcs=["111"],
        queries=["coffee"],
        top=5,
        store_id="71",
        output=path,
        force=True,
    )
    assert result["written"] == 2
    rows = list(read_rows(path))
    assert {r["upc"] for r in rows} == {"111", "222"}
    assert rows[1]["query"] == "coffee"
    assert rows[1]["rank"] == "1"

    result2 = snapshot_prices(
        client,
        upcs=["111"],
        store_id="71",
        output=path,
        force=False,
    )
    assert result2["written"] == 0
    assert "111" in result2["skipped"]


def test_is_recent_and_last_observed():
    rows = [
        {
            "observed_at": "2026-09-06T00:00:00+00:00",
            "upc": "1",
            "title": "",
            "price": "1.00",
            "store_id": "71",
            "query": "",
            "source": "upc",
            "rank": "",
        }
    ]
    last = last_observed(rows, upc="1", store_id="71", source="upc")
    assert last is not None
    now = datetime(2026, 9, 7, tzinfo=timezone.utc)
    assert is_recent(last, min_interval=timedelta(days=3), now=now)
    later = datetime(2026, 9, 12, tzinfo=timezone.utc)
    assert not is_recent(last, min_interval=timedelta(days=3), now=later)
