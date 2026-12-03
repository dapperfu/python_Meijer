#!/usr/bin/env python3
"""
Comprehensive tests for the CLI module.

Tests all command line interface functionality.
"""

from unittest.mock import Mock, patch

import pytest

from meijer.cli import display_items_table, get_meijer_client


class TestCLIFunctions:
    """Test the CLI utility functions."""

    def test_get_meijer_client_success(self):
        """Test successful client initialization."""
        with patch("meijer.cli.Meijer") as mock_meijer_class:
            mock_client = Mock()
            mock_client.auth_status.name = "AUTHENTICATED"
            mock_meijer_class.return_value = mock_client

            client = get_meijer_client()

            assert client == mock_client
            mock_meijer_class.assert_called_once()

    def test_get_meijer_client_local_auth(self):
        """Test client initialization with local auth file."""
        with patch("os.path.exists") as mock_exists:
            mock_exists.return_value = True

            with patch("meijer.cli.Meijer") as mock_meijer_class:
                mock_client = Mock()
                mock_client.auth_status.name = "AUTHENTICATED"
                mock_meijer_class.return_value = mock_client

                client = get_meijer_client()

                assert client == mock_client
                mock_meijer_class.assert_called_once_with(
                    auth="~/.config/meijer/auth.json"
                )

    def test_get_meijer_client_auth_failure(self):
        """Test client initialization with auth failure."""
        with patch("meijer.cli.Meijer") as mock_meijer_class:
            mock_client = Mock()
            mock_client.auth_status.name = "UNAUTHENTICATED"
            mock_meijer_class.return_value = mock_client

            with pytest.raises(Exception) as exc_info:
                get_meijer_client()

            assert "Authentication failed" in str(exc_info.value)

    def test_get_meijer_client_exception(self):
        """Test client initialization with exception."""
        with patch("meijer.cli.Meijer") as mock_meijer_class:
            mock_meijer_class.side_effect = Exception("Init Error")

            with pytest.raises(Exception) as exc_info:
                get_meijer_client()

            assert "Failed to initialize Meijer client" in str(exc_info.value)

    def test_display_items_table_with_items(self):
        """Test table display with items."""
        mock_items = [
            Mock(name="Milk", quantity=2, checked=False),
            Mock(name="Bread", quantity=1, checked=True),
        ]

        # Ensure the Mock objects have proper string behavior for slicing
        for item in mock_items:
            item.name = str(item.name)

        with patch("meijer.cli.click.echo") as mock_echo:
            display_items_table(mock_items, "Test List")

            # Should call click.echo multiple times
            assert mock_echo.call_count > 0

    def test_display_items_table_empty(self):
        """Test table display with no items."""
        with patch("meijer.cli.click.echo") as mock_echo:
            display_items_table([], "Test List")

            # Should show "No items found" message
            mock_echo.assert_called_with("📝 Test List: No items found")


class TestVerboseListAction:
    """Default list commands print before/after unless --quiet."""

    def test_quiet_skips_list_prints(self):
        from meijer.cli.utils import run_verbose_list_action

        client = Mock()
        seen = []

        def action(progress):
            progress(1)
            seen.append("ran")
            return "ok"

        with patch("meijer.cli.utils.echo_shopping_list") as echo_list:
            result = run_verbose_list_action(
                client, True, "doing", action, total=1
            )

        assert result == "ok"
        assert seen == ["ran"]
        echo_list.assert_not_called()

    def test_verbose_prints_before_and_after(self):
        from meijer.cli.utils import run_verbose_list_action

        client = Mock()

        def action(progress):
            progress(1)
            return "ok"

        with patch("meijer.cli.utils.echo_shopping_list", return_value=[]) as echo_list:
            with patch("meijer.cli.utils.click.echo"):
                with patch("tqdm.tqdm") as mock_tqdm:
                    bar = Mock()
                    mock_tqdm.return_value = bar
                    result = run_verbose_list_action(
                        client, False, "doing", action, total=1, before_items=[]
                    )

        assert result == "ok"
        assert echo_list.call_count == 1
        bar.update.assert_called()
        bar.close.assert_called()


class TestGasCommand:
    """Test the meijer gas CLI command."""

    def test_gas_requires_store_when_unset(self, monkeypatch, tmp_path):
        from click.testing import CliRunner

        from meijer.cli.main import cli
        from meijer.gas import FuelPrice, MeijerGas

        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))

        station = MeijerGas(
            station_id="GAS071",
            store_id="71",
            address="1 Meijer Dr",
            city="Lansing",
            state="MI",
            zip_code="48911",
            fuel_prices=[FuelPrice("Regular", 2.899)],
        )

        mock_client = Mock()
        mock_client.account.get.return_value = None
        mock_client.gas.get_station.return_value = station
        mock_client.gas.get_prices.return_value = {"Regular": 2.899}

        with patch("meijer.cli.commands.get_meijer_client", return_value=mock_client):
            runner = CliRunner()
            result = runner.invoke(cli, ["gas"])
            assert result.exit_code != 0
            assert "No store specified" in result.output

            result = runner.invoke(cli, ["gas", "--store-id", "71"])
            assert result.exit_code == 0
            assert "store 71" in result.output
            assert "Regular: $2.899/gal" in result.output
            mock_client.gas.get_station.assert_called_with("71")

    def test_gas_uses_configured_home_store(self, monkeypatch, tmp_path):
        from click.testing import CliRunner

        from meijer.app_config import set_home_store_id
        from meijer.cli.main import cli
        from meijer.gas import MeijerGas

        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        set_home_store_id("217")

        station = MeijerGas(
            station_id="GAS217",
            store_id="217",
            address="2 Meijer Dr",
            city="Okemos",
            state="MI",
            zip_code="48864",
        )

        mock_client = Mock()
        mock_client.account.get.return_value = {"homeStoreId": 99}
        mock_client.gas.get_station.return_value = station
        mock_client.gas.get_prices.return_value = {}

        with patch("meijer.cli.commands.get_meijer_client", return_value=mock_client):
            runner = CliRunner()
            result = runner.invoke(cli, ["gas"])
            assert result.exit_code == 0
            assert "Configured home store: 217" in result.output
            mock_client.gas.get_station.assert_called_with("217")

    def test_settings_set_home_store(self, monkeypatch, tmp_path):
        from click.testing import CliRunner

        from meijer.app_config import get_home_store_id
        from meijer.cli.main import cli

        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        runner = CliRunner()
        result = runner.invoke(cli, ["settings", "set-home-store", "52"])
        assert result.exit_code == 0
        assert get_home_store_id() == "52"

        result = runner.invoke(cli, ["settings", "show"])
        assert result.exit_code == 0
        assert "Home store: 52" in result.output


if __name__ == "__main__":
    pytest.main([__file__])
