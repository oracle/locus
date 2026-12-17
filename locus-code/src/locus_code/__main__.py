# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``python -m locus_code``: the same as the ``locus-code`` command."""

from locus_code.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
