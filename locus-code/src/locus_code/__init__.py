# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""Locus Code: a terminal coding agent built on the Locus SDK.

Two processes. The engine (:mod:`locus_code.engine`) is the agent: the model
loop, the coding harness, permissions, sessions. The client is the terminal
interface, written in TypeScript and shipped inside this package. They speak
the Agent Client Protocol over the engine's standard input and output, so an
editor that speaks it can drive the same engine.
"""

__version__ = "1.1.0"

__all__ = ["__version__"]
