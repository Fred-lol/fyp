import pandas as pd
import streamlit as st
from components.display import display_optional, is_missing_display_value


def render_dataframe(data, *, preference=None, **kwargs):
    """Render a native grid with missing text values shown as a dash.

    Work on a display-only copy so Supabase-backed rows and callers' dataframes
    remain unchanged. Restrict conversion to text/object columns to preserve
    native numeric sorting and valid zero values.
    """
    if isinstance(data, pd.DataFrame):
        display_data = data.copy(deep=True)
        for column in display_data.columns:
            values = display_data[column]
            if values.dtype == object or pd.api.types.is_string_dtype(values.dtype) or values.map(is_missing_display_value).any():
                display_data[column] = values.map(display_optional)
    else:
        display_data = data
    return st.dataframe(display_data, **kwargs)


def render_data_editor(data, *, preference=None, **kwargs):
    """Render the original native editor without altering its payload."""
    return st.data_editor(data, **kwargs)


def show_table(rows, columns=None, use_container_width=True):
    if not rows:
        return None
    df = pd.DataFrame(rows)
    if columns:
        existing = [c for c in columns if c in df.columns]
        df = df[existing]
    render_dataframe(df, use_container_width=use_container_width, hide_index=True)
    return df
