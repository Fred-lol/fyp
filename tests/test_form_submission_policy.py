"""Prevent implicit Enter submission in Streamlit form entry points."""

import ast
from pathlib import Path


def test_active_streamlit_forms_require_explicit_submit():
    pages = Path(__file__).resolve().parents[1] / "pages"
    for page in pages.glob("*.py"):
        tree = ast.parse(page.read_text(encoding="utf-8"))
        for call in ast.walk(tree):
            if not (
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "st"
                and call.func.attr == "form"
            ):
                continue
            settings = {keyword.arg: keyword.value for keyword in call.keywords}
            setting = settings.get("enter_to_submit")
            assert isinstance(setting, ast.Constant) and setting.value is False, (
                f"{page.name}:{call.lineno} permits Enter submission"
            )
