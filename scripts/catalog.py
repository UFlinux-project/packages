"""Build the package website from the unified repository manifest."""
import hashlib
import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

BRANCH = "v3.25"
BASE = f"https://repo.uflinux.org/apk/{BRANCH}/uflinux"
ARCHES = ("x86_64", "aarch64", "ppc64le", "riscv64")
# Every project the unified feed publishes, and the repository name the site routes it
# under. The manifest is the only list of what the feed carries, so a project that is
# missing here fails the refresh outright rather than quietly dropping those packages
# from the catalog: Apps Extra publishes here exactly as Apps does.
PROJECTS = {
    "uflinux": "uflinux",
    "apps": "uflinux-apps",
    "apps-extra": "uflinux-apps-extra",
    "kernel": "kernel",
}
SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+~-]*")
DIGEST_PATH = "/data/catalog.sha256"
MAX_INDEX_BYTES = 8 * 1024 * 1024


def fetch(url, limit=MAX_INDEX_BYTES):
    request = Request(url, headers={"User-Agent": "UFLinux-Packages/1.0 (+https://github.com/UFlinux-project/packages)"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=15) as response:
                data = response.read(limit + 1)
            if len(data) > limit:
                raise ValueError(f"Response exceeds {limit} bytes: {url}")
            return data
        except (HTTPError, URLError, OSError) as error:
            if isinstance(error, HTTPError) and error.code not in (408, 429, 500, 502, 503, 504):
                raise
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def project_url(value):
    try:
        parsed = urlsplit(value)
        if parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username:
            return value
    except ValueError:
        pass
    return ""


def parse_index(entries, architecture):
    records = []
    if not isinstance(entries, dict) or not entries:
        raise ValueError(f"Empty catalog for {architecture}")
    for path, item in entries.items():
        name, version = item["name"], item["version"]
        declared_arch, checksum = item["arch"], item["hashes"]
        try:
            repository = PROJECTS[item["project"]]
        except KeyError:
            raise ValueError(f"Unknown project in the feed manifest: {item['project']}") from None
        if path != f"{name}-{version}.apk" or not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", checksum):
            raise ValueError(f"Invalid manifest entry {path}")
        if not SEGMENT.fullmatch(name) or not SEGMENT.fullmatch(version) or not checksum:
            raise ValueError("Invalid package name, version, or checksum")
        if declared_arch not in (architecture, "noarch"):
            raise ValueError(f"Unexpected package architecture: {declared_arch}")
        filename = quote(f"{name}-{version}.apk", safe="")
        route = "/".join(quote(part, safe="") for part in (BRANCH, repository, architecture, name, version))
        numbers = {key: int(item.get(key, 0)) for key in ("build-time", "file-size", "installed-size")}
        if any(value < 0 for value in numbers.values()) or numbers["build-time"] > 253402300799:
            raise ValueError("Invalid package timestamp or size")
        records.append({
            "branch": BRANCH,
            "repository": repository,
            "architecture": architecture,
            "packageArchitecture": declared_arch,
            "name": name,
            "version": version,
            "description": item.get("description", ""),
            "projectUrl": project_url(item.get("url", "")),
            "license": item.get("license", ""),
            "origin": item.get("origin", ""),
            "maintainer": item.get("maintainer", "").split("<", 1)[0].strip(),
            "buildTime": numbers["build-time"],
            "downloadSize": numbers["file-size"],
            "installedSize": numbers["installed-size"],
            "depends": item.get("depends", []),
            "provides": item.get("provides", []),
            "installIf": item.get("install-if", []),
            "indexChecksum": checksum,
            "url": f"/package/{route}/",
            "downloadUrl": f"{BASE}/{architecture}/{checksum}/{filename}",
        })
    return records


def package_group(record):
    return tuple(record[key] for key in ("name", "branch", "repository", "architecture"))


def normalize(records):
    packages = {}
    for record in records:
        previous = packages.setdefault(record["url"], record)
        if previous != record:
            raise ValueError(f"Conflicting package records at {record['url']}")
    ordered = sorted(
        packages.values(), key=lambda row: (row["buildTime"], row["version"]), reverse=True
    )
    ordered.sort(key=package_group)
    groups = set()
    for record in ordered:
        group = package_group(record)
        record["latest"] = group not in groups
        groups.add(group)
    return {"schemaVersion": 1, "packages": ordered}


def load_catalog():
    url = BASE + "/manifest.json"
    try:
        catalog = json.loads(fetch(url))["catalog"]
        return normalize(record for arch in ARCHES for record in parse_index(catalog[arch], arch))
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as error:
        raise ValueError(f"{url}: {error}") from error


def serialize(catalog):
    return (json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def digest(catalog):
    return hashlib.sha256(serialize(catalog)).hexdigest()
