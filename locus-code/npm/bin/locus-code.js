#!/usr/bin/env node
// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * The `locus-code` command of the npm package: Locus Code under the name that
 * is only its own.
 *
 * It is `locus code ...`. In a project's Python environment the `locus` that
 * is found first can be the Locus SDK's, which starts Locus Code through this
 * name.
 */
process.argv.splice(2, 0, "code");
await import("./locus.js");
