from components.alert_theme import DARK, LIGHT, TEXT_FIT_CSS
from components.theme import ACCESSIBILITY_CSS, DARK_TABLE_TEXT_CSS, _theme_css


def _luminance(hex_color):
    channels = [int(hex_color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(foreground, background):
    light, dark = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_shared_visibility_rules_cover_overlays_controls_and_focus():
    for selector in (
        '[role="listbox"]',
        '[role="tooltip"]',
        '[data-baseweb="tooltip"]',
        '[data-testid="stTooltipContent"]',
        'button[aria-label^="Help for"]',
        '[data-testid="stToast"]',
        '[data-testid="stException"]',
        '[aria-invalid="true"]',
        ':focus-visible',
    ):
        assert selector in ACCESSIBILITY_CSS
    assert "var(--aq-text)" in ACCESSIBILITY_CSS
    assert "var(--aq-border)" in ACCESSIBILITY_CSS


def test_light_dark_and_system_emit_the_visibility_layer_without_restyling_tables():
    for mode in ("Light", "Dark", "System"):
        css = _theme_css(mode)
        assert ACCESSIBILITY_CSS in css
        assert "[role=\"tooltip\"]" in css
    assert DARK_TABLE_TEXT_CSS in _theme_css("Dark")
    assert DARK_TABLE_TEXT_CSS not in _theme_css("Light")
    assert "prefers-color-scheme: dark" in _theme_css("System")


def test_shared_message_text_meets_normal_text_contrast_in_each_theme():
    for palette in (LIGHT, DARK):
        for surface, ink, *_ in palette.values():
            assert _contrast(ink, surface) >= 4.5


def test_portal_muted_text_and_teal_text_are_readable_on_light_surfaces():
    css = _theme_css("Light")
    assert "--aq-muted:#5b7486" in css
    assert "--aq-teal:#007c78" in css
    assert _contrast("#5b7486", "#ffffff") >= 4.5
    assert _contrast("#007c78", "#ffffff") >= 4.5


def test_light_primary_button_text_contrasts_with_both_gradient_colours():
    css = _theme_css("Light")
    assert "--aq-primary-end:#087f86" in css
    assert "--primary-color:#007c78" in css
    assert _contrast("#ffffff", "#087ead") >= 4.5
    assert _contrast("#ffffff", "#087f86") >= 4.5


def test_shared_text_fit_rules_are_active_in_light_dark_and_system_modes():
    for mode in ("Light", "Dark", "System"):
        css = _theme_css(mode)
        assert TEXT_FIT_CSS in css
        assert "text-overflow:clip!important" in css
        assert "white-space:normal!important" in css
    for selector in (
        ".stButton > button",
        ".stFormSubmitButton > button",
        ".stLinkButton > a",
        '[data-testid="stTabs"] [role="tab"]',
        '[data-testid="stSidebar"] [data-testid="stPageLink"] a',
        '[data-testid="stWidgetLabel"]',
    ):
        assert selector in TEXT_FIT_CSS
