// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/
//
// Bundles the client (`cli`) or the scripted test engine (`mock`) into one
// self-contained ESM file with esbuild.
import { build } from "esbuild";
import { chmodSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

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
const bytes = readFileSync(outfile).length;
console.log(`${chosen.out}  ${(bytes / 1024).toFixed(0)} kB`);
