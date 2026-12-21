"""Describe the scene in the user's 3D Slicer: nodes, images, segments, points."""

from __future__ import annotations

import sys

from host_link import arguments, run


def main(argv: list[str]) -> int:
    args = arguments("slicer_scene", argv)
    if args is None:
        return 2
    request = {"op": "scene"}
    for key in ("node", "limit"):
        if key in args:
            request[key] = args[key]
    return run("slicer_scene", request)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
