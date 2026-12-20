import { mkdir, readFile, writeFile } from "node:fs/promises";
import { gzipSync, gunzipSync } from "node:zlib";
import * as pagefind from "pagefind";

const { packages } = JSON.parse(await readFile("dist/data/catalog.json", "utf8"));
try {
  const { index, errors } = await pagefind.createIndex({ includeCharacters: "-+._" });
  if (errors.length) throw new Error(errors.join("\n"));

  for (const [rank, pkg] of packages.entries()) {
    const aliases = pkg.name.split(/[-+._]+/).join(" ");
    const { errors } = await index.addCustomRecord({
      url: pkg.url,
      // One record per package, holding the English route: Rust prefixes the visitor's locale
      // when it draws the row (src/lib.rs), and Cargo builds pagefind_web with the "en" stemmer
      // alone, so tagging these records "cs" would promise Czech stemming the wasm cannot do.
      language: "en",
      content: [pkg.name, aliases, pkg.description].join(" "),
      filters: {
        packageName: [pkg.name.toLowerCase()],
        repository: [pkg.repository],
        branch: [pkg.branch],
        architecture: [pkg.architecture],
        maintainer: [pkg.maintainer],
        latest: [pkg.latest ? "yes" : "no"],
      },
      sort: { browse: String(rank) },
    });
    if (errors.length) throw new Error(pkg.url + ": " + errors.join("\n"));
  }

  const { files, errors: fileErrors } = await index.getFiles();
  if (fileErrors.length) throw new Error(fileErrors.join("\n"));

  // Package the pinned Pagefind format and the matching display rows for Rust.
  // Keep the Wasm data segment compressed. Only metadata and the directory
  // are read at startup. Pagefind requests individual chunks by hash.
  let offset = 0;
  const chunks = [];
  function pack(data) {
    const bytes = gzipSync(data);
    chunks.push(bytes);
    const range = [offset, bytes.length];
    offset += bytes.length;
    return range;
  }
  const metadata = [];
  const indexes = {};
  const filters = {};
  const groups = new Map();
  const packagesByUrl = new Map(packages.map(pkg => [pkg.url, pkg]));
  for (const { path, content } of files) {
    const extension = path.split(".").at(-1);
    if (!["pf_meta", "pf_index", "pf_filter", "pf_fragment"].includes(extension)) continue;
    const payload = gunzipSync(content);
    const magic = "pagefind_dcd";
    if (payload.subarray(0, magic.length).toString() !== magic) {
      throw new Error(`Unexpected Pagefind header in ${path}`);
    }
    const data = payload.subarray(magic.length);
    const hash = path.split("/").at(-1).slice(0, -extension.length - 1);
    if (extension === "pf_meta") metadata.push(pack(data));
    if (extension === "pf_index") indexes[hash] = pack(data);
    if (extension === "pf_filter") filters[hash] = pack(data);
    if (extension === "pf_fragment") {
      const { url } = JSON.parse(data.toString("utf8"));
      const pkg = packagesByUrl.get(url);
      if (!pkg) throw new Error(`Pagefind fragment references unknown package ${url}`);
      const { name, version, repository, branch, architecture, license, buildTime } = pkg;
      if (!groups.has(architecture)) groups.set(architecture, []);
      groups.get(architecture).push([hash, { url, name, version, repository, branch, architecture, license, buildTime }]);
      packagesByUrl.delete(url);
    }
  }
  if (metadata.length !== 1 || packagesByUrl.size !== 0 || !Object.keys(indexes).length || !Object.keys(filters).length) {
    throw new Error("Pagefind bundle is incomplete");
  }
  await mkdir("target", { recursive: true });
  const rows = {};
  for (const group of groups.values()) {
    for (let i = 0; i < group.length; i += 64) {
      const block = group.slice(i, i + 64);
      const range = pack(JSON.stringify(Object.fromEntries(block)));
      for (const [hash] of block) rows[hash] = range;
    }
  }
  const header = gzipSync(JSON.stringify({ metadata: metadata[0], indexes, filters, rows }));
  const size = Buffer.alloc(4);
  size.writeUInt32LE(header.length);
  await writeFile("target/catalog-index.bin", Buffer.concat([size, header, ...chunks]));
  console.log(`Indexed ${packages.length} package versions with Pagefind`);
} finally {
  await pagefind.close();
}
