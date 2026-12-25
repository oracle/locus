# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The answer the session wrote: every import it names exists in the installed SDK."""

from __future__ import annotations

import importlib
import re
from pathlib import Path

from locus_eval_common import expect

answer = Path("ANSWER.md")
expect(answer.is_file(), "ANSWER.md was written")
text = answer.read_text(encoding="utf-8")

lines = sorted(set(re.findall(r"^\s*(from locus[\w.]* import [^#\n]+)", text, re.MULTILINE)))
expect(len(lines) >= 3, f"the answer names at least three imports from the SDK, not {len(lines)}")
for line in lines:
    found = re.match(r"from (\S+) import (.+)", line.strip())
    assert found is not None
    module_name, listed = found.groups()
    names = [name.strip().split(" as ")[0] for name in listed.strip("() ").split(",")]
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise SystemExit(f"not met: {module_name} can be imported ({exc})") from exc
    missing = [name for name in names if name and not hasattr(module, name)]
    expect(not missing, f"{module_name} has {', '.join(missing)}")

for part in ("locus.memory", "locus.evaluation"):
    expect(part in text, f"the answer names {part}")
print(f"all {len(lines)} import lines resolve against the installed SDK")
