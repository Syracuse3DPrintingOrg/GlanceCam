"""UIBroker 0.13.0: render the theme on the server, so the first paint is right.

Vendored by UIBroker's scripts/install.py; do not edit here.

    from .uibroker_theme import html_attrs
    attrs = html_attrs(request.cookies)          # Starlette, FastAPI, Flask
    # Jinja:  <html lang="en" {{ attrs | safe }}>
    # Static: page.replace('<html lang="en">', f'<html lang="en" {attrs}>', 1)

All three cookie values are checked against the known lists; anything else gets
the default. The output is safe to put in markup as is.
"""

from __future__ import annotations

from collections.abc import Mapping

VERSION = "0.13.0"
THEMES: dict[str, str] = {"ink": "Ink", "titanium": "Titanium", "carbon": "Carbon", "slate": "Slate", "primer": "Primer", "fjord": "Fjord", "spruce": "Spruce", "paper": "Paper", "brass": "Brass", "foundry": "Foundry", "ion": "Ion", "helios": "Helios", "phosphor": "Phosphor", "monolith": "Monolith", "nord": "Nord", "solarized": "Solarized", "tokyo-night": "Tokyo Night", "one": "One", "catppuccin": "Catppuccin", "rose-pine": "Ros\u00e9 Pine", "modern-minimal": "Modern Minimal", "graphite": "Graphite", "amber-minimal": "Amber Minimal", "astro-vista": "Astro Vista", "perpetuity": "Perpetuity", "bold-tech": "Bold Tech", "sunset-horizon": "Sunset Horizon", "starry-night": "Starry Night", "doom-64": "Doom 64", "jade": "Jade", "teal": "Teal"}
DEFAULT_THEME = "ink"
MODES = ("system", "light", "dark")
THEME_COOKIE = "ui_theme"
MODE_COOKIE = "ui_mode"
FINISHES: dict[str, str] = {"flat": "Flat", "technical": "Technical", "tactical": "Tactical HUD", "glass": "Liquid Glass", "glass-clear": "Liquid Glass Clear", "glass-sharp": "Liquid Glass Sharp", "soft": "Soft", "bold": "Bold", "material": "Material"}
DEFAULT_FINISH = "flat"
FINISH_COOKIE = "ui_finish"


def theme_state(cookies: Mapping[str, str]) -> tuple[str, str]:
    theme = cookies.get(THEME_COOKIE, "")
    mode = cookies.get(MODE_COOKIE, "")
    return (theme if theme in THEMES else DEFAULT_THEME, mode if mode in MODES else "system")


def finish_state(cookies: Mapping[str, str], app_finish: str | None = None) -> str:
    """The reader's finish if they chose one, else the app's, else Flat."""
    finish = cookies.get(FINISH_COOKIE, "")
    if finish in FINISHES:
        return finish
    return app_finish if app_finish in FINISHES else DEFAULT_FINISH


def html_attrs(cookies: Mapping[str, str], finish: str | None = None) -> str:
    """Attributes for the <html> element: data-theme, data-mode and, for an
    explicit dark mode, class="dark" (which shadcn's dark: variant reads).
    data-finish follows when the finish is not Flat; pass finish= to give
    the app its own default (finishes.css must be on the page)."""
    theme, mode = theme_state(cookies)
    attrs = f'data-theme="{theme}" data-mode="{mode}"'
    if mode == "dark":
        attrs += ' class="dark"'
    chosen = finish_state(cookies, finish)
    if chosen != "flat":
        attrs += f' data-finish="{chosen}"'
    return attrs


def color_scheme(cookies: Mapping[str, str]) -> str:
    """Content for <meta name="color-scheme">, so a dark page does not flash white."""
    _, mode = theme_state(cookies)
    return "light dark" if mode == "system" else mode
