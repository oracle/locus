// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/
//
// Bundles the client (`cli`) or the scripted test engine (`mock`) into one
// self-contained ESM file with esbuild.
import { chmodSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const pkg = JSON.parse(readFileSync(resolve(root, "package.json"), "utf8"));
const target = process.argv[2] ?? "cli";

const targets = {
  cli: { entry: "src/cli.ts", out: "dist/cli.js" },
  mock: { entry: "test/mock-engine.ts", out: "dist-test/mock-engine.js" },
};
const chosen = targets[target];
if (!chosen) {
  console.error(`unknown build target: ${target}`);
  process.exit(2);
}

const header = [
  "#!/usr/bin/env node",
  "// Copyright (c) 2026 Oracle and/or its affiliates.",
  "// Licensed under the Universal Permissive License v1.0 as shown at",
  "// https://oss.oracle.com/licenses/upl/",
  "// Generated file: built from client/src with esbuild. Do not edit.",
  'import { createRequire as __locusCreateRequire } from "node:module";',
  "const require = __locusCreateRequire(import.meta.url);",
].join("\n");

// Ink loads react-devtools-core only when DEV=true; it is not shipped.
const stubDevtools = {
  name: "stub-devtools",
  setup(b) {
    b.onResolve({ filter: /^react-devtools-core$/ }, () => ({
      path: "react-devtools-core",
      namespace: "stub",
    }));
    b.onLoad({ filter: /.*/, namespace: "stub" }, () => ({
      contents: "export default { initialize() {}, connectToDevTools() {} };",
      loader: "js",
    }));
  },
};

const MIT_TERMS = `Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.`;

/** The first copyright line in the sources of a package, searched a few folders deep. */
function copyrightLine(folder, depth = 3) {
  for (const entry of readdirSync(folder, { withFileTypes: true })) {
    if (entry.name === "node_modules") continue;
    const path = resolve(folder, entry.name);
    if (entry.isDirectory()) {
      const found = depth > 0 ? copyrightLine(path, depth - 1) : null;
      if (found) return found;
    } else if (/\.(js|mjs|cjs|ts)$/.test(entry.name)) {
      const found = /Copyright \(c\)[^\n*]*/.exec(readFileSync(path, "utf8").slice(0, 2000));
      if (found) return found[0].trim();
    }
  }
  return null;
}

/**
 * The notice of a package that ships no license file: the copyright line its
 * own sources carry, with the terms of the license it names. Empty when either
 * is unknown, which fails the build.
 */
function unfiled(folder, license) {
  const copyright = copyrightLine(folder);
  if (license !== "MIT" || !copyright) return "";
  return `MIT License\n\n${copyright}\n\n${MIT_TERMS}`;
}

/**
 * The license of every package whose code is in the bundle. Their licenses
 * (MIT, ISC, BSD, Apache) ask that the notice goes wherever the code goes, so
 * the file is shipped beside the bundle. A package with no license to show
 * fails the build: it must not be shipped unnoticed.
 */
function thirdPartyNotices(inputs) {
  const dirs = new Set();
  for (const input of inputs) {
    const at = input.lastIndexOf("node_modules/");
    if (at === -1) continue;
    const parts = input.slice(at + "node_modules/".length).split("/");
    const name = parts[0].startsWith("@") ? `${parts[0]}/${parts[1]}` : parts[0];
    dirs.add(`${input.slice(0, at)}node_modules/${name}`);
  }
  const packages = [...dirs]
    .map((dir) => {
      const folder = resolve(root, dir);
      const manifest = JSON.parse(readFileSync(resolve(folder, "package.json"), "utf8"));
      const file = readdirSync(folder).find((entry) => /^(licen[cs]e|copying)(\.|$)/i.test(entry));
      const license = typeof manifest.license === "string" ? manifest.license : "";
      const text = file
        ? readFileSync(resolve(folder, file), "utf8").trim()
        : unfiled(folder, license);
      if (!text) throw new Error(`${manifest.name} is bundled and its license cannot be shown`);
      return { name: manifest.name, version: manifest.version, license, text };
    })
    .sort((a, b) => a.name.localeCompare(b.name) || a.version.localeCompare(b.version));
  const rule = "=".repeat(80);
  const sections = packages.map((entry) =>
    [
      rule,
      `${entry.name} ${entry.version}`,
      `License: ${entry.license || "see below"}`,
      rule,
      "",
      entry.text,
    ].join("\n"),
  );
  const head = [
    "THIRD-PARTY LICENSES",
    "",
    "The Locus Code terminal client (cli.js) contains code from the packages below.",
    "Generated by client/scripts/build.mjs from what the bundle holds. Do not edit.",
  ].join("\n");
  return { text: `${[head, ...sections].join("\n\n")}\n`, count: packages.length };
}

const outfile = resolve(root, chosen.out);
mkdirSync(dirname(outfile), { recursive: true });
const result = await build({
  absWorkingDir: root,
  entryPoints: [chosen.entry],
  outfile,
  bundle: true,
  format: "esm",
  platform: "node",
  target: "node22",
  jsx: "automatic",
  legalComments: "none",
  banner: { js: header },
  define: {
    "process.env.NODE_ENV": '"production"',
    __LOCUS_CODE_VERSION__: JSON.stringify(pkg.version),
  },
  plugins: [stubDevtools],
  metafile: true,
  logLevel: "warning",
});
chmodSync(outfile, 0o755);
writeFileSync(resolve(root, `${chosen.out}.meta.json`), JSON.stringify(result.metafile));
if (target === "cli") {
  const notices = thirdPartyNotices(Object.keys(result.metafile.inputs));
  writeFileSync(resolve(root, "dist/THIRD_PARTY_LICENSES.txt"), notices.text);
  console.log(`dist/THIRD_PARTY_LICENSES.txt  ${notices.count} packages`);
}
const bytes = readFileSync(outfile).length;
console.log(`${chosen.out}  ${(bytes / 1024).toFixed(0)} kB`);
