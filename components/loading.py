"""One lightweight page/action transition controller for every entry point."""
from functools import lru_cache
from pathlib import Path
import streamlit as st
import streamlit.components.v2 as components


@lru_cache(maxsize=1)
def _script():
    return 'export default function(component) {\n' + Path(__file__).with_name('loading.js').read_text(encoding='utf-8') + '\n}'


LOADING = components.component('aquaload_loading', js=_script())


def install_loading():
    LOADING(key='aq_loading_controller', data={'authenticated': bool(st.session_state.get('logged_in'))})
