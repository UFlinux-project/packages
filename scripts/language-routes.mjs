import { readdir, writeFile } from 'node:fs/promises';
import { join, relative, resolve, sep } from 'node:path';

const root = resolve(process.argv[2] ?? 'dist');
const routes = new Set();
async function walk(directory) {
  for (const entry of await readdir(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) await walk(path);
    else if (entry.isFile() && entry.name.endsWith('.html')) {
      const route = '/' + relative(root, path).split(sep).map(encodeURIComponent).join('/')
        .replace(/(^|\/)index\.html$/, '$1');
      if (!/(^|\/)(?:languages\/|404(?:\.html|\/))$/.test(route)) routes.add(route);
    }
  }
}
await walk(root);
// Written at the site root, not under assets/: every /assets/ URL carries a content digest
// and is served immutable, while this list changes with the routes of each build.
await writeFile(join(root, 'language-routes.json'), JSON.stringify([...routes].sort()));
