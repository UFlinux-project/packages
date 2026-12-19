"""Build the two localized views and their shared package data."""
import hashlib
import html
import os
import re
import shutil
from collections import defaultdict
from datetime import datetime, timezone
from functools import cache
from math import ceil
from pathlib import Path
from urllib.parse import unquote

from language_picker import button as language_button, picker as language_picker
from catalog import BRANCH, DIGEST_PATH, digest, load_catalog, package_group, serialize

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist"
SITE = os.getenv("SITE_ORIGIN", "https://pkgs.uflinux.org").rstrip("/")
SOCIAL_IMAGE = "https://uflinux.org/assets/og-image.jpg"
FONT_SOURCE = ROOT / "node_modules/@fontsource/ubuntu"
PAGE_SIZE = 25
PREVIOUS_BRANCH = "v3.24"
# The locales this site ships, in the order the picker lists them. Every loop over languages,
# every card on /languages/ and both hreflang pairs come from this mapping; build() refuses to
# publish a picker that advertises a locale it did not write.
LOCALES = {
    "en": {"english": "English", "native": "English", "dir": "ltr", "flag": "🇺🇸", "locale": "en_GB"},
    "cs": {"english": "Czech", "native": "Čeština", "dir": "ltr", "flag": "🇨🇿", "locale": "cs_CZ"},
}
LANGUAGE_CARDS = tuple({"code": code, "tag": code, **copy} for code, copy in LOCALES.items())
ASSET_VERSIONS: dict[str, str] = {}
# Not asset(): wasm-pack writes this pair after the pages are rendered, and its glue builds
# the .wasm URL from the .js URL, so neither URL can carry a digest of its bytes. _headers
# keeps the whole directory revalidating so a returning visitor cannot pair one deploy's
# JavaScript with another deploy's wasm.
WASM_STARTUP = """<script>
  if (location.search) document.documentElement.classList.add("pending-query");
</script>
<script type="module">
  try {
    const { default: init } = await import("/assets/wasm/packages.js");
    await init();
  } catch (error) {
    console.error(error);
    const status = document.querySelector("#status");
    status.textContent = status.dataset.loadError;
    document.querySelector("#retry").hidden = false;
  } finally {
    document.documentElement.classList.remove("pending-query");
  }
</script>"""


def esc(value):
    return html.escape(str(value))


def localized(lang, route):
    """The same route in another locale: English owns the site root, the rest get a prefix."""
    return ("" if lang == "en" else "/" + lang) + route


def asset(path):
    """A published asset URL, carrying a digest of that file's own bytes."""
    url = "/assets/" + path
    if url not in ASSET_VERSIONS:
        raise SystemExit(f"dist{url} is linked but was never copied into the build")
    return f"{url}?v={ASSET_VERSIONS[url]}"


def store_switch(lang):
    """The way across to the storefront, at the top of the page rather than in the navbar.

    The navbar is the one thing the four sites share word for word, and the storefront is
    a choice rather than another page of this site's own shape. The store offers the trip
    back the same way, level with the heading of its own pages.
    """
    label = "Místo toho zobrazit obchod" if lang == "cs" else "Show Store instead"
    return f'<a class="store-switch" href="https://store.uflinux.org{localized(lang, "/")}">{label}</a>'


@cache
def font_css():
    fonts = "".join((FONT_SOURCE / f"{weight}.css").read_text(encoding="utf-8") for weight in (400, 500, 700))
    fonts = re.sub(r", url\(\./files/[^)]+\.woff\) format\('woff'\)", "", fonts)
    return fonts.replace("url(./files/", "url(/assets/fonts/").replace("font-display: swap", "font-display: optional")


def font_files():
    """The woff2 files the inlined @font-face rules point at, and that build() must copy."""
    return set(re.findall(r"url\(/assets/fonts/([\w.-]+\.woff2)\)", font_css()))


@cache
def critical_css():
    """The inlined stylesheet; every asset URL in it carries that file's own digest."""
    css = font_css() + "\n" + (ROOT / "scripts/critical.css").read_text(encoding="utf-8")
    return re.sub(r"url\(/assets/([^)]+)\)", lambda match: f"url({asset(match.group(1))})", css)


def page_metadata(lang, route, title, description):
    canonical = SITE + localized(lang, route)
    alternates = {code: SITE + localized(code, route) for code in LOCALES}
    alternates["x-default"] = SITE + route
    locale = LOCALES[lang]["locale"]
    other_locale = next(LOCALES[code]["locale"] for code in LOCALES if code != lang)
    image_alt = "Tapeta Dark Ivy s tmavými listy" if lang == "cs" else "Dark Ivy wallpaper with dark leaves"
    tags = [f'<link rel="canonical" href="{esc(canonical)}">']
    tags.extend(f'<link rel="alternate" hreflang="{code}" href="{esc(url)}">' for code, url in alternates.items())
    tags.append(f'<meta name="description" content="{esc(description)}">')
    og = {
        "type": "website", "site_name": "UFlinux", "title": title, "description": description,
        "url": canonical, "locale": locale, "locale:alternate": other_locale, "image": SOCIAL_IMAGE,
        "image:type": "image/jpeg", "image:width": "1200", "image:height": "630", "image:alt": image_alt,
    }
    twitter = {
        "card": "summary_large_image", "title": title, "description": description,
        "image": SOCIAL_IMAGE, "image:alt": image_alt,
    }
    tags.extend(f'<meta property="og:{key}" content="{esc(value)}">' for key, value in og.items())
    tags.extend(f'<meta name="twitter:{key}" content="{esc(value)}">' for key, value in twitter.items())
    return "\n  ".join(tags)


def layout(lang, route, title, content, *, description="", script=False, missing=False):
    def tr(en, cs):
        return cs if lang == "cs" else en

    local_home = localized(lang, "/")
    home = f"https://uflinux.org{local_home}"
    store = f"https://store.uflinux.org{local_home}"
    links = [
        (home, tr("Overview", "Přehled"), False),
        (home + "downloads/", tr("Downloads", "Ke stažení"), False),
        (home + "guide/", tr("Get started", "Začínáme"), False),
        (f"https://docs.uflinux.org{local_home}", tr("Documentation", "Dokumentace"), False),
        (store, tr("Store", "Obchod"), False),
    ]
    nav = "".join(
        f'<a href="{esc(url)}"{" aria-current=page" if current else ""}>{label}</a>'
        for url, label, current in links
    )
    title = f"{title} · UFlinux"
    picker_page = route == "/languages/"
    meta = '<meta name="robots" content="noindex,follow">' if missing or picker_page else page_metadata(lang, route, title, description)
    picker_styles = f'<link rel="stylesheet" href="{asset("language-picker.css")}">' if picker_page else ''
    picker_link = language_button(localized(lang, "/languages/"), route,
                                  tr("Select language", "Vybrat jazyk"), tr("English", "Čeština"),
                                  '<i class="fa-solid fa-language" aria-hidden="true"></i>', missing=missing)
    return f"""<!doctype html>
<html lang="{lang}" prefix="og: https://ogp.me/ns#">
<head>
  <meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#181818"><meta name="color-scheme" content="dark">
  <title>{esc(title)}</title>
  {meta}
  <link rel="icon" href="https://uflinux.org/favicon.ico" type="image/vnd.microsoft.icon" sizes="32x32">
  <link rel="icon" href="https://uflinux.org/favicon.png" type="image/png" sizes="32x32">
  <link rel="icon" href="https://uflinux.org/favicon.svg" type="image/svg+xml" sizes="any">
  <style>{critical_css()}</style>
  <link rel="stylesheet" href="{asset("site.css")}" media="print" onload="this.media='all'">
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/7.3.1/css/fontawesome.min.css" integrity="sha384-m8DKa0MtZAZlyNgF18TSkQRYTPDY0sEELpwK2YijfYnVFH8kxiaO6hvopM168nue" crossorigin="anonymous" media="print" onload="this.media='all'">
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/7.3.1/css/solid.min.css" integrity="sha384-p/nJzgOJxEnSeUkMQ0nk5oPsUT5x8eOWi6pxU2ls9qcO9B78dCvZk0JSAOXWXUQN" crossorigin="anonymous" media="print" onload="this.media='all'">
  {picker_styles}\n  <script defer src="{asset("language-picker.js")}"></script>\n  {WASM_STARTUP if script else ""}
</head>
<body>
  <a class="skip" href="#main">{tr("Skip to content", "Přejít k obsahu")}</a>
  <header class="header">
    <a class="brand" href="{home}"><img src="{asset("logo.svg")}" width="35" height="35" alt=""><span class="wordmark" translate="no">UFlinux.</span></a>
    <nav aria-label="{tr("Main navigation", "Hlavní navigace")}">{nav}</nav>
    <div class="language-switcher">{picker_link}</div>
  </header>
  <main id="main" tabindex="-1">{'' if picker_page else store_switch(lang)}{content}</main>
  <footer>
    <div><a class="brand" href="{home}" translate="no">UFlinux.</a><p>{tr("A small system. Room for your ideas.", "Malý systém. Prostor pro vaše nápady.")}</p></div>
    <nav aria-label="{tr("Footer links", "Odkazy v zápatí")}">
      <a href="https://github.com/UFlinux-project/uflinux">GitHub ↗</a>
      <a href="https://github.com/UFlinux-project/packages/issues">{tr("Report an issue", "Nahlásit chybu")} ↗</a>
      <a href="{home}credits/">{tr("Artwork &amp; licenses", "Autoři a licence")}</a>
    </nav>
    <small>{tr("© UFLinux contributors · Built in the open.", "© Přispěvatelé UFLinux · Vyvíjeno otevřeně.")}</small>
  </footer>
</body>
</html>
"""


def catalog_page(lang, records):
    def tr(en, cs):
        return cs if lang == "cs" else en

    title = tr("Packages", "Balíčky")
    alpine = f"Alpine Linux {BRANCH.removeprefix('v')}"
    previous = PREVIOUS_BRANCH.removeprefix("v")
    description = tr(
        f"Search and download UFLinux system and application packages for {alpine} by architecture and version.",
        f"Vyhledávejte a stahujte systémové a aplikační balíčky UFLinux pro {alpine} podle architektury a verze.",
    )
    transition = tr(
        f"UFLinux v0.3.0 moved from Alpine {previous} to {alpine}. If you still use Alpine {previous}, reinstall from a matching current UFLinux ISO.",
        f"UFLinux v0.3.0 přešel z Alpine {previous} na {alpine}. Pokud stále používáte Alpine {previous}, přeinstalujte systém z odpovídajícího aktuálního ISO UFLinux.",
    )
    docs_section = tr("staying-on-a-supported-combination", "používání-podporované-kombinace")
    docs_url = f"https://docs.uflinux.org{localized(lang, '/updating/')}#{docs_section}"
    filters = [
        ("repository", tr("Repository", "Repozitář")),
        ("branch", tr("Alpine branch", "Větev Alpine")),
        ("architecture", tr("Architecture", "Architektura")),
        ("maintainer", tr("Maintainer", "Správce")),
    ]
    selects = []
    for key, label in filters:
        values = sorted({pkg[key] for pkg in records if pkg[key]})
        options = "".join(f'<option value="{esc(value)}">{esc(value)}</option>' for value in values)
        selects.append(f'<label>{label}<select name="{key}"><option value="">{tr("All", "Vše")}</option>{options}</select></label>')
    headings = [
        tr("Package", "Balíček"), tr("Version", "Verze"), tr("Repository", "Repozitář"),
        tr("Alpine branch", "Větev Alpine"), tr("Architecture", "Architektura"), tr("License", "Licence"),
        tr("Built", "Sestaveno"),
    ]
    latest = [pkg for pkg in records if pkg["latest"]]
    pages = ceil(len(latest) / PAGE_SIZE)
    total = format(len(latest), ",").replace(",", "\u00a0" if lang == "cs" else ",")
    shown = min(len(latest), PAGE_SIZE)
    result_noun_cs = "výsledku" if len(latest) == 1 else "výsledků"
    status = tr(f"1–{shown} of {total} results", f"1–{shown} z {total} {result_noun_cs}")
    page_label = tr(f"Page 1 of {pages}", f"Strana 1 z {pages}")
    rows = []
    for pkg in latest[:PAGE_SIZE]:
        built = datetime.fromtimestamp(pkg["buildTime"], timezone.utc).date().isoformat() if pkg["buildTime"] else ""
        cells = (pkg["version"], pkg["repository"], pkg["branch"], pkg["architecture"], pkg["license"], built)
        columns = "".join(f"<td>{esc(value or '—')}</td>" for value in cells)
        href = esc(localized(lang, pkg["url"]))
        name = esc(pkg["name"])
        rows.append(f'<tr><th scope="row"><a href="{href}">{name}</a></th>{columns}</tr>')

    content = f"""
    <h1>{title}</h1>
    <p class="lead">{tr(f"Browse UFLinux system and application packages for {alpine}.", f"Procházejte systémové a aplikační balíčky UFLinux pro {alpine}.")}</p>
    <section class="transition" id="alpine-transition" aria-labelledby="transition-title">
      <h2 id="transition-title">{tr(f"Moving from Alpine {previous}?", f"Přecházíte z Alpine {previous}?")}</h2>
      <p>{transition}</p>
      <a href="{esc(docs_url)}">{tr("Read the transition guide", "Přečíst si postup přechodu")}</a>
    </section>
    <noscript><p>{tr("Enable JavaScript to search the package catalog.", "Pro vyhledávání v katalogu balíčků povolte JavaScript.")}</p></noscript>
    <form id="filters" role="search" autocomplete="off" inert>
      <label class="query">{tr("Package name or description", "Název nebo popis balíčku")}<input type="search" name="q" placeholder="{tr('e.g. uflinux-files', 'např. uflinux-files')}" maxlength="200"></label>
      {"".join(selects)}
      <div class="filter-actions">
        <label class="older"><input type="checkbox" name="versions" value="all">{tr("Include older versions", "Zahrnout starší verze")}</label>
        <div class="buttons"><button class="primary" type="submit">{tr("Search", "Hledat")}</button><button type="reset">{tr("Reset", "Vymazat")}</button></div>
      </div>
    </form>
    <section id="results" aria-label="{tr('Package results', 'Výsledky hledání')}">
      <p id="status" role="status" data-load-error="{tr('Package search could not load.', 'Vyhledávání balíčků se nepodařilo načíst.')}">{status}</p>
      <a id="retry" class="button" href="" hidden>{tr("Try again", "Zkusit znovu")}</a>
      <div class="table-wrap" id="table-wrap" tabindex="0" role="region" aria-label="{tr('Package results table', 'Tabulka výsledků')}">
        <table><thead><tr>{"".join(f'<th scope="col">{heading}</th>' for heading in headings)}</tr></thead><tbody id="rows">{"".join(rows)}</tbody></table>
      </div>
      <nav id="pagination" aria-label="{tr('Results pages', 'Stránky výsledků')}" inert{" hidden" if pages <= 1 else ""}>
        <a class="button" id="previous" hidden>{tr("Previous", "Předchozí")}</a>
        <span id="page-count">{page_label}</span>
        <a class="button" id="next" href="?page=2">{tr("Next", "Další")}</a>
      </nav>
    </section>"""
    return layout(lang, "/", title, content, description=description, script=True)


def size_label(size):
    if size >= 1024**2:
        return f"{size / 1024**2:.1f} MiB"
    if size >= 1024:
        return f"{size / 1024:.1f} KiB"
    return f"{size} B"


def package_page(lang, pkg, versions):
    def tr(en, cs):
        return cs if lang == "cs" else en

    def dependency_list(en, cs, key):
        if not pkg[key]:
            return ""
        items = "".join(f"<li><code>{esc(entry)}</code></li>" for entry in pkg[key])
        return f"<section><h2>{tr(en, cs)}</h2><ul class='dependencies'>{items}</ul></section>"

    built = datetime.fromtimestamp(pkg["buildTime"], timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if pkg["buildTime"] else ""
    project = pkg["projectUrl"]
    facts = [
        (tr("Version", "Verze"), esc(pkg["version"])),
        (tr("Repository", "Repozitář"), esc(pkg["repository"])),
        (tr("Alpine branch", "Větev Alpine"), esc(pkg["branch"])),
        (tr("Architecture", "Architektura"), esc(pkg["architecture"])),
        (tr("Package architecture", "Architektura balíčku"), esc(pkg["packageArchitecture"]) if pkg["packageArchitecture"] != pkg["architecture"] else ""),
        (tr("License", "Licence"), esc(pkg["license"])),
        (tr("Origin", "Zdrojový balíček"), esc(pkg["origin"])),
        (tr("Maintainer", "Správce"), esc(pkg["maintainer"])),
        (tr("Build date", "Datum sestavení"), built),
        (tr("Download size", "Velikost ke stažení"), size_label(pkg["downloadSize"])),
        (tr("Installed size", "Velikost po instalaci"), size_label(pkg["installedSize"])),
        (tr("Project", "Projekt"), f'<a href="{esc(project)}">{esc(project)}</a>' if project else ""),
    ]
    details = "".join(f"<dt>{label}</dt><dd>{value}</dd>" for label, value in facts if value)
    history = []
    for entry in versions:
        version = esc(entry["version"])
        if entry == pkg:
            history.append(f'<li><span aria-current="page">{version}</span></li>')
        else:
            history.append(f'<li><a href="{esc(localized(lang, entry["url"]))}">{version}</a></li>')
    version_list = f'<section><h2>{tr("Indexed versions", "Verze v katalogu")}</h2><ul class="versions">{"".join(history)}</ul></section>' if len(history) > 1 else ""
    content = f"""
    <a class="back" href="{localized(lang, '/')}">← {tr("Browse packages", "Procházet balíčky")}</a>
    <h1>{esc(pkg["name"])}</h1>
    <p class="lead">{esc(pkg["description"])}</p>
    <a class="button primary download" href="{esc(pkg["downloadUrl"])}">{tr("Download APK", "Stáhnout APK")}</a>
    <dl>{details}</dl>
    {version_list}
    {dependency_list("Dependencies", "Závislosti", "depends")}
    {dependency_list("Provides", "Poskytuje", "provides")}
    {dependency_list("Install if", "Instalovat, pokud", "installIf")}
    """
    name_version = f'{pkg["name"]} {pkg["version"]}'
    target = f'{pkg["architecture"]} · {pkg["repository"]} {pkg["branch"]}'
    description = f"{name_version} ({target}). {pkg['description']}".rstrip()
    return layout(lang, pkg["url"], f'{name_version} · {pkg["architecture"]}', content, description=description)


def write(route, document):
    directory = OUT / unquote(route).lstrip("/")
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "index.html").write_text(document, encoding="utf-8")


def legacy_redirects():
    rules = []
    for lang in LOCALES:
        source = localized(lang, f"/package/{PREVIOUS_BRANCH}/")
        home = localized(lang, "/")
        search = f"{home}?q=:name&repository=:repository&architecture=:architecture"
        detail = source + ":repository/:architecture/:name/:version"
        rules.extend([
            f"{detail}/ {search} 302",
            f"{detail} {search} 302",
            f"{source}* {home}#alpine-transition 302",
        ])
    return "\n".join(rules) + "\n"


def check_headers(text, paths):
    """Apply _headers the way Cloudflare Pages does and fail on a doubled Cache-Control.

    Pages honours every matching block in file order, joins a header it sees twice with a
    comma, and honours "! Header" as a detach of what earlier blocks added. Two max-age
    directives in one value make a cache use the first, so an immutable asset would quietly
    go back to revalidating on every view, with nothing but a network panel to show it.
    """
    rules = []
    for path, body in re.findall(r"^(/\S*)\n((?:[ \t]+\S.*\n?)+)", text, re.M):
        headers = []
        for line in body.split("\n"):
            line = line.strip()
            if not line:
                continue
            if line.startswith("!"):
                headers.append(("detach", line[1:].strip()))
            else:
                name, value = line.split(":", 1)
                headers.append(("set", (name.strip(), value.strip())))
        rules.append((path, headers))
    for path in paths:
        applied = []
        for rule, headers in rules:
            if not re.fullmatch(re.escape(rule).replace("\\*", ".*"), path):
                continue
            for kind, payload in headers:
                if kind == "detach":
                    applied = [x for x in applied if x[0].lower() != payload.lower()]
                else:
                    applied.append(payload)
        values = [value for name, value in applied if name.lower() == "cache-control"]
        joined = " | ".join(values)
        if len(values) != 1 or joined.count("max-age") != 1:
            raise SystemExit(f"_headers gives {path} {len(values)} Cache-Control values: {joined!r}")


def check_picker():
    """The language directory may advertise neither a locale this build skipped nor one it wrote."""
    for lang in LOCALES:
        page = OUT / localized(lang, "/languages/").strip("/") / "index.html"
        cards = page.read_text(encoding="utf-8").count("data-language-card")
        if cards != len(LOCALES):
            raise SystemExit(f"{page.relative_to(OUT)} advertises {cards} of {len(LOCALES)} locales")


def build():
    catalog = load_catalog()
    records = catalog["packages"]
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(ROOT / "assets", OUT / "assets")
    fonts = OUT / "assets/fonts"
    fonts.mkdir()
    for filename in sorted(font_files()):
        shutil.copyfile(FONT_SOURCE / "files" / filename, fonts / filename)
    shutil.copyfile(FONT_SOURCE / "LICENSE", fonts / "LICENSE.txt")
    # Every published asset byte is known from here on, so each /assets/ URL can carry its own
    # digest and be served immutable.
    ASSET_VERSIONS.update(
        {"/" + file.relative_to(OUT).as_posix(): hashlib.sha256(file.read_bytes()).hexdigest()[:12]
         for file in sorted((OUT / "assets").rglob("*")) if file.is_file()}
    )
    (OUT / "data").mkdir()
    (OUT / "data/catalog.json").write_bytes(serialize(catalog))
    (OUT / DIGEST_PATH.lstrip("/")).write_text(digest(catalog) + "\n", encoding="ascii")
    groups = defaultdict(list)
    for record in records:
        groups[package_group(record)].append(record)
    for lang in LOCALES:
        write(localized(lang, "/"), catalog_page(lang, records))
        def tr(english, czech):
            return czech if lang == "cs" else english
        title = tr("Select language", "Vybrat jazyk")
        picker = language_picker(LANGUAGE_CARDS, lang, lambda code: localized(code, "/"), tr)
        write(localized(lang, "/languages/"), layout(lang, "/languages/", title, f"<h1>{title}</h1>{picker}"))
        for record in records:
            write(localized(lang, record["url"]), package_page(lang, record, groups[package_group(record)]))
    missing = '<h1>Page not found</h1><p><a class="back" href="/">Browse packages</a></p>'
    (OUT / "404.html").write_text(layout("en", "/", "Page not found", missing, missing=True), encoding="utf-8")
    routes = ["/", *(record["url"] for record in records)]
    urls = (
        f"<url><loc>{esc(SITE + localized(lang, route))}</loc></url>"
        for route in routes for lang in LOCALES
    )
    (OUT / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(urls) + "</urlset>\n",
        encoding="utf-8",
    )
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE}/sitemap.xml\n", encoding="utf-8")
    (OUT / "_redirects").write_text(legacy_redirects(), encoding="ascii")
    headers = (ROOT / "_headers").read_text(encoding="utf-8")
    check_headers(headers, ("/", "/cs/package/x/", "/404.html", "/data/catalog.json",
                            "/language-routes.json", "/assets/wasm/packages.js",
                            "/assets/wasm/packages_bg.wasm", "/assets/site.css",
                            *[f"/assets/fonts/{name}" for name in sorted(font_files())]))
    shutil.copyfile(ROOT / "_headers", OUT / "_headers")
    check_picker()
    print(f"Built {len(records)} package versions in {' and '.join(LOCALES[code]['english'] for code in LOCALES)}")


if __name__ == "__main__":
    build()
