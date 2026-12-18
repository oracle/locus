# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The Locus Code engine: the agent behind the terminal.

Run it as a process and it speaks the Agent Client Protocol on its standard
input and output::

    python -m locus_code.engine [--model provider:model] [--mode MODE]

``MODE`` is ``default``, ``accept-edits``, ``plan``, ``auto`` or ``bypass``.

Standard output carries protocol messages only. Logs go to standard error.
"""
