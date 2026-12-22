# Copyright (c) 2026 Oracle and/or its affiliates.
# Licensed under the Universal Permissive License v1.0 as shown at
# https://oss.oracle.com/licenses/upl/

"""The first run: nothing is connected yet, so the person is welcomed and signed in."""

from __future__ import annotations

import shutil

from locus_code.cli.base import FIRST_RUN_TRIES, OFFICIAL, PRODUCT, PROGRAM
from locus_code.cli.signin import _sign_in


def _welcome() -> None:
    """What a person sees the first time: what this is, and the one thing to do next."""
    from locus_code import mark

    colour = mark.coloured()
    bold, dim, reset = (mark.BOLD, mark.DIM, mark.RESET) if colour else ("", "", "")
    said = [
        f"{bold}Welcome to {PRODUCT}{reset}",
        f"{dim}{OFFICIAL}{reset}",
        "",
        "A coding agent in your terminal. It reads your project,",
        "edits files and runs commands with you,",
        "and asks before it changes anything.",
    ]
    print()
    if mark.supported() and shutil.get_terminal_size().columns >= mark.MIN_COLUMNS:
        for drawn, text in zip(mark.lines(colour=colour), said, strict=True):
            print(f"  {drawn}   {text}".rstrip())
    else:
        for text in said:
            print(f"  {text}".rstrip())
    print()
    print("  To start, connect a model. One sign-in is enough:")
    print("  more are added later with /login.")
    print(f"  {dim}Nothing is sent anywhere until you choose.{reset}")


def _first_run() -> int:
    """Nothing is connected yet: welcome the person and sign them in. 0 when a session can start."""
    from locus_code.cli import dialog

    _welcome()
    # Where the sign-in is drawn as dialogs, what is said around it stands in line with them.
    drawn = dialog.capable()
    pad = "  " if drawn else ""
    stop = "Esc to stop" if drawn else "leave empty to stop"
    for _ in range(FIRST_RUN_TRIES):
        _, ended = _sign_in([], back=True)
        if ended == "done":
            print()
            print(f"{pad}You are set. Three things to know before the first session:")
            print(f"{pad}  - Ask in plain words. It reads the project before it answers.")
            print(f"{pad}  - It asks before it changes a file or runs a command;")
            print(f"{pad}    Shift+Tab changes that.")
            print(f"{pad}  - /init writes an AGENTS.md that tells every session about this")
            print(f"{pad}    project; /help lists everything else.")
            print()
            return 0
        if ended == "cancelled":
            break
        if ended == "left":
            # Stepped out of one provider's questions: the others are still on offer.
            print(f"\n{pad}Choose another way to connect, or {stop}.")
            continue
        print(f"\n{pad}That did not work, and nothing was stored. Choose again, or {stop}.")
    print(f"\n{pad}No model is connected. Run `{PROGRAM}` again when you are ready.")
    print(f"{pad}To look at the interface without a model:  {PROGRAM} --model demo:coder")
    return 2
