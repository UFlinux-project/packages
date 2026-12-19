# UFLinux Packages

The English and Czech package browser for [pkgs.uflinux.org](https://pkgs.uflinux.org/).
It indexes the signed manifest of the unified UFLinux APK repository for Alpine v3.25.

## Build and check locally

Use Node.js 22.23.4 (see `.node-version`), Python 3.13 or newer, and Rust via `rustup`.
`rust-toolchain.toml` selects the stable Rust channel and the WebAssembly target.
`npm run build` checks for the latest stable release and installs rustup under
`target/rust-bootstrap/` on build images without it. This requires network access
to the Rust distribution servers and uses `curl` to install rustup when needed.

```sh
npm ci
npm test
npm run build
npm run clean                          # dist/, the only generated tree here
python3 -m http.server --directory dist 8000
```

`npm test` is `python3 -m unittest discover -s tests`: the suites are `unittest`, so no
third-party test runner has to be installed. `tests/test_catalog.py` judges the data and runs
anywhere; `tests/test_markup.py` checks the rendered pages in `dist/` and says it skipped when the
build has not run yet.

The build needs HTTPS access to the unified repository manifest. The repository matrix
lives in `scripts/catalog.py`. The normalized, deterministically ordered
`dist/data/catalog.json` feeds the static package pages and the Pagefind custom records.
The build embeds the Pagefind index and display rows in
`dist/assets/wasm/packages_bg.wasm`. The single module contains the Pagefind Rust search
engine and the browser UI in `src/`. The catalog HTML starts the module through the
generated wasm-bindgen JavaScript. Package details remain static HTML, and APK
downloads link directly to the source repositories.

The English and Czech catalogue pages explain the move from Alpine 3.24 to 3.25.
Cloudflare Pages routes old package links to a search of the current catalogue with
the original package name, repository, and architecture filled in.

After building the WASM bundle, `npm run build` minifies the HTML, CSS, and JavaScript
in `dist/`, including the generated browser loader.

Every file the build copies into `dist/assets/` is linked with a `?v=` digest of its own
bytes, so `_headers` can serve that directory as `public, max-age=31536000, immutable` and a
rebuilt file cannot hide behind a name a browser already holds. Pages applies every matching
`_headers` block in file order and joins a header it sees twice, so the broad `/*` block sets
the revalidating answer documents and `/data/` need, and the narrower blocks detach it before
setting their own. `scripts/build.py` applies those rules to the paths a visitor actually asks
for and fails the build if one of them stops answering with a single `Cache-Control`. The wasm
pair is the exception: `wasm-pack` writes it after the pages exist and its glue builds the
`.wasm` URL from the `.js` URL, so neither URL can carry a digest and both keep revalidating.
`tests/test_markup.py` checks the links and the rest of the generated markup.

The two locales are declared once, as `LOCALES` in `scripts/build.py`. The loops that render
pages, the hreflang pairs, the cards on `/languages/` and the legacy redirect rules all read
that mapping, and the build stops if the language directory advertises a number of locales it
did not itself write.

The Pagefind npm package and Rust source are pinned to the same release because the
embedded index uses that release’s internal format. Upgrade and test both together.

## The shared header

`scripts/build.py` writes the navbar the website, the docs and the store share: Overview,
Downloads, Get started, Documentation, Store. It is the other three sites' navbar down to
the last pixel value, including the 1060px and 600px breakpoints and the language picker button, and
nothing in it is current here, because this is the one site the last item does not lead to.
The way across is not in it: `store_switch()` puts a button at the top of every page, floated
right and level with the page's own heading, and the storefront does the same on its pages.
A navbar the four sites share is worth more than one extra slot in it, and a choice about
which of the two sites to read belongs with the page it is offered on. A Czech page links the
Czech storefront, which is why the button takes its link from the same localized root as
everything else in `layout()`.

## Cloudflare Pages

Connect `UFlinux-project/packages` using Git integration and use these build settings.

| Setting | Value |
| --- | --- |
| Production branch | `main` |
| Framework preset | None |
| Build command | `npm run build` |
| Build output directory | `dist` |
| Environment variables | `PYTHON_VERSION=3.13` |

After the first deployment, add `pkgs.uflinux.org` under the Pages project's custom
domains and verify it serves the catalog. Then roll out the Store navbar links on
the website and docs.

Create a deploy hook for `main` and save its URL as the repository Actions secret
`CLOUDFLARE_PAGES_DEPLOY_HOOK`. Run **Refresh package catalog** manually to verify the
configuration. Its hourly schedule compares the live manifest against the
deployed `/data/catalog.sha256` and requests a rebuild when the contents change.
Check the Actions and Pages build logs for failures. Pages continues serving the
last successful deploy when a build fails.

`SITE_ORIGIN` defaults to `https://pkgs.uflinux.org`. For another production domain
set it in both the Pages build environment and the refresh workflow.
