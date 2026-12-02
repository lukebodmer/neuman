"""Look at the scene in the user's 3D Slicer: the layout, a slice, or the 3D view."""

from __future__ import annotations

import sys

from host_link import arguments, run


def main(argv: list[str]) -> int:
    args = arguments("slicer_view", argv)
    if args is None:
        return 2
    request = {"op": "view"}
    for key in ("view", "size"):
        if key in args:
            request[key] = args[key]
    return run("slicer_view", request)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
