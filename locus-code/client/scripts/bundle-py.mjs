// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/
//
// Copies the built client into the Python package so the `locus` command can run it.
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const source = resolve(root, "dist/cli.js");
const target = resolve(root, "../src/locus_code/_client/cli.js");
if (!existsSync(source)) {
  console.error("dist/cli.js is missing: run `npm run build` first");
  process.exit(1);
}
const notices = resolve(root, "dist/THIRD_PARTY_LICENSES.txt");
if (!existsSync(notices)) {
  console.error("dist/THIRD_PARTY_LICENSES.txt is missing: run `npm run build` first");
  process.exit(1);
}
mkdirSync(dirname(target), { recursive: true });
copyFileSync(source, target);
copyFileSync(notices, resolve(dirname(target), "THIRD_PARTY_LICENSES.txt"));
console.log(`copied dist/cli.js and THIRD_PARTY_LICENSES.txt -> ${dirname(target)}`);
