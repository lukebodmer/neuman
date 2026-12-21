"""The Slicer package's host: start the user's Slicer with Neuman's startup script.

The client runs this when a Slicer tool is dispatched and nothing answers on the
package's socket (D101). It names the socket in `NEUMAN_HOST_SOCKET` and the
Slicer it found in `NEUMAN_HOST_PROGRAM`, so this process only assembles the
command line and then becomes Slicer: the client tracks Slicer itself, and a
signal reaches it unrelayed.

`--python-script` is Slicer's own documented startup hook, and Slicer runs it
once the main window is up and the event loop has started — so the application
is never left headless, and `--no-main-window` (which would exit after the
script) is deliberately not passed.

Nothing else is: the Slicer this starts shares the person's settings and DICOM
database, because it is their Slicer and their data they are looking at. The
cost is that two Slicers write one settings file, and the last one closed wins;
`--disable-settings` is the switch if that ever needs to change, and it would
cost the person their own profile in the window the agent is working in.
"""

from __future__ import annotations

import os
import sys

# Beside this module once installed, as every tool module is (`tools/default.nix`).
STARTUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "slicer_startup.py")


def command(program: str) -> list[str]:
    return [program, "--python-script", STARTUP]


def main() -> int:
    program = os.environ.get("NEUMAN_HOST_PROGRAM")
    if not program or not os.environ.get("NEUMAN_HOST_SOCKET"):
        print(
            "neuman-slicer-host: started without NEUMAN_HOST_PROGRAM and "
            "NEUMAN_HOST_SOCKET; the Neuman client starts this when a Slicer tool needs it",
            file=sys.stderr,
        )
        return 2
    argv = command(program)
    os.execv(argv[0], argv)


if __name__ == "__main__":
    raise SystemExit(main())
