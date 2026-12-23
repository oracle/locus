# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""``python -m locus_code.command``: the ``locus`` command.

Locus Code, with the Locus SDK's own commands beside it
(:func:`locus_code.cli.locus`). What starts Locus Code from an environment of
its own runs this module instead of the ``locus`` script of that environment:
the Locus SDK installs a script of the same name, and which of the two a
package installer leaves there is not something to depend on.
"""

from locus_code.cli import locus

if __name__ == "__main__":
    raise SystemExit(locus())
