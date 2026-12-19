"""Static markup for the progressively enhanced language picker."""
from html import escape
from urllib.parse import quote


def button(href, route, label, name, icon, *, missing=False):
    target = "/" if missing or route == "/languages/" else route
    marker = " data-language-home" if missing or route == "/languages/" else ""
    # The visible language name has to sit inside the accessible name (WCAG 2.5.3), so the
    # button reads as the name first and the translated purpose after it.
    return (
        f'<a class="language-button" href="{href}?from={quote(target, safe="")}"'
        f' data-language-button="{escape(target)}"{marker} aria-label="{name} — {label}">'
        f'{icon}<span class="language-button-label">{name}</span></a>'
    )


def picker(cards, current, local_root, tr):
    def card(language):
        active = language["code"] == current
        tag = escape(language["tag"])
        native = escape(language["native"])
        english = escape(language["english"])
        label = f'<bdi class="language-picker-english" lang="en">{english}</bdi>' if native.casefold() != english.casefold() else ""
        current_label = f'<span class="language-picker-current">{tr("Current language", "Aktuální jazyk")}</span>' if active else ""
        selected = ' aria-current="true"' if active else ""
        return (
            f'<li data-language-card data-language-tag="{tag}"><a class="language-picker-card"'
            f' href="{local_root(language["code"])}" hreflang="{tag}"{selected}>'
            f'<span class="language-picker-flag" aria-hidden="true">{language["flag"]}</span>'
            f'<span><bdi class="language-picker-native" lang="{tag}" dir="{language["dir"]}">{native}</bdi>'
            f'{label}{current_label}</span></a></li>'
        )

    ordered = sorted(cards, key=lambda language: language["code"] != current)
    return (
        '<div class="language-picker" data-language-picker>'
        '<div class="language-picker-controls"><div class="language-picker-search" data-language-search hidden>'
        f'<label for="language-search">{tr("Search languages", "Hledat jazyky")}</label>'
        '<input id="language-search" type="search" autocomplete="off"></div>'
        f'<a class="language-picker-back" href="{local_root(current)}" data-language-back>{tr("Back to the page", "Zpět na stránku")}</a></div>'
        f'<p class="language-picker-status" role="status" data-one-result="{tr("1 language", "1 jazyk")}"'
        f' data-results="{tr("{count} languages", "Počet jazyků: {count}")}"></p>'
        f'<ul class="language-picker-grid">{"".join(map(card, ordered))}</ul>'
        f'<p data-no-languages hidden>{tr("No languages found.", "Nenašli jsme žádný odpovídající jazyk.")}</p></div>'
    )
