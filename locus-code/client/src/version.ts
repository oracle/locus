// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/** The client version, written in by the bundler from package.json. */
declare const __LOCUS_CODE_VERSION__: string | undefined;

export const VERSION: string =
  typeof __LOCUS_CODE_VERSION__ === "string" ? __LOCUS_CODE_VERSION__ : "0.0.0-dev";
