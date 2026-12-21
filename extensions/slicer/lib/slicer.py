"""Change the scene in the user's 3D Slicer: run Python, load, save, import DICOM.

The mutating half of the Slicer tools. `exec` runs model-written Python inside
Slicer as the user, which is `python`'s blast radius plus the open scene, so the
tool is mutating and every call asks under `safe`. Looking is `slicer_scene` and
`slicer_view`, which do not (D59, D100).
"""

from __future__ import annotations

import sys

from host_link import arguments, run

ACTIONS = ("exec", "open", "save", "import_dicom", "new")
FIELDS = ("code", "path", "node", "series", "undo")


def main(argv: list[str]) -> int:
    args = arguments("slicer", argv)
    if args is None:
        return 2
    action = args.get("action")
    if action not in ACTIONS:
        print(
            f"slicer: unknown action {action!r}; expected one of {', '.join(ACTIONS)}",
            file=sys.stderr,
        )
        return 2
    request = {"op": action}
    for key in FIELDS:
        if key in args:
            request[key] = args[key]
    return run("slicer", request)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
