// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/
import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    include: ["test/**/*.test.ts", "test/**/*.test.tsx"],
    environment: "node",
    testTimeout: 20000,
    hookTimeout: 20000,
    env: { NO_COLOR: "1", FORCE_COLOR: "0" },
  },
  define: {
    __LOCUS_CODE_VERSION__: JSON.stringify("0.1.0"),
  },
});
