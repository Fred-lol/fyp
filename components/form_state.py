"""Small helpers for resetting only the widgets in a completed form."""


def reset_widget_state(state, *, remove_keys=(), remove_prefixes=(), defaults=None):
    """Remove completed-form values and restore its initial widget defaults.

    ``state`` can be Streamlit session state or a plain mapping in unit tests.
    Call this before rendering the target widgets on the next script run.
    """
    remove_keys = set(remove_keys)
    remove_prefixes = tuple(remove_prefixes)
    for key in list(state):
        if key in remove_keys or any(str(key).startswith(prefix) for prefix in remove_prefixes):
            state.pop(key, None)
    for key, value in (defaults or {}).items():
        state[key] = value
