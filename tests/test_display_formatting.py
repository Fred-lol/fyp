import pandas as pd

from components.display import display_optional, friendly_datetime
from components.tables import render_dataframe
from components.theme import _theme_css


def test_missing_optional_values_use_single_dash_and_keep_zeroes():
    for value in (None, "", "  ", "Not provided", "N/A", "None", "Null", "NaN"):
        assert display_optional(value) == "-"

    assert display_optional(0) == 0
    assert display_optional(0.0) == 0.0
    assert display_optional(False) is False
    assert display_optional(" Perlis ") == "Perlis"


def test_missing_timestamps_use_dash_but_valid_timestamp_is_formatted():
    assert friendly_datetime(None) == "-"
    assert friendly_datetime("Not provided") == "-"
    assert friendly_datetime("2026-12-01T10:30:00+00:00") == "01 Dec 2026, 10:30 AM"


def test_read_only_tables_format_a_copy_without_changing_numeric_values(monkeypatch):
    source = pd.DataFrame(
        {
            "Optional": [None, "", "N/A", "None", "Perlis"],
            "Count": [0, 1, 2, 3, 4],
        }
    )
    received = {}

    def capture(data, **kwargs):
        received["data"] = data
        received["kwargs"] = kwargs
        return "rendered"

    monkeypatch.setattr("components.tables.st.dataframe", capture)
    assert render_dataframe(source, hide_index=True) == "rendered"

    shown = received["data"]
    assert shown["Optional"].tolist() == ["-", "-", "-", "-", "Perlis"]
    assert shown["Count"].tolist() == [0, 1, 2, 3, 4]
    assert pd.isna(source["Optional"].iloc[0])
    assert source["Optional"].iloc[1] == ""
    assert received["kwargs"] == {"hide_index": True}


def test_optional_numeric_table_cells_use_dash_and_preserve_zero(monkeypatch):
    source = pd.DataFrame({"Optional kg": [0.0, float("nan"), 12.5]})
    received = {}

    def capture(data, **kwargs):
        received["data"] = data
        return data

    monkeypatch.setattr("components.tables.st.dataframe", capture)
    render_dataframe(source)

    assert received["data"]["Optional kg"].tolist() == [0.0, "-", 12.5]
    assert pd.isna(source["Optional kg"].iloc[1])


def test_logout_rules_are_shared_and_theme_aware_in_all_appearances():
    selectors = (
        '#stSidebar .st-key-customer_logout button',
        '#stSidebar .st-key-staff_logout button',
    )
    for mode in ("Light", "Dark", "System"):
        css = _theme_css(mode)
        for selector in selectors:
            assert selector in css
        assert "--aq-on-primary" in css

    dark_css = _theme_css("Dark")
    assert "--aq-logout-bg:#123342" in dark_css
    assert "--aq-logout-text:#ffffff" in dark_css
    assert "--aq-logout-hover-text:#ffffff" in dark_css
    assert "#stSidebar .st-key-customer_logout button" in dark_css
    light_css = _theme_css("Light")
    assert "--aq-logout-bg:#ffffff" in light_css
    assert "--aq-logout-text:#0b3d5c" in light_css
    system_css = _theme_css("System")
    assert "prefers-color-scheme: dark" in system_css
    assert "--aq-logout-text:#0b3d5c" in system_css
    assert "--aq-logout-text:#ffffff" in system_css
