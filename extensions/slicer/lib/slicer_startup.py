"""The half of the Slicer package's host that runs inside 3D Slicer.

`neuman-slicer-host` starts the user's Slicer with this file as its
`--python-script`. Slicer runs it once the main window is up, on the main
thread, inside the event loop — `qSlicerCoreApplication::handleCommandLineArguments`
is queued with `QTimer::singleShot(0)` after `startupCompleted` — so the timer
that drains requests below is already running when the first tool call arrives.

**A socket with a mode, not a port.** Whoever reaches this can run Python as the
user. Slicer ships a WebServer module with a `/slicer/exec` endpoint, and its own
manual says that enabling it is "effectively the same as giving the user of the
API the password to whatever account is running Slicer" and that it assumes
every user who can reach the port is trusted; that is a TCP listener with an
`exec` checkbox, which the `browse` link and Blender's add-on both replace with
the same thing: `0600` in the user's `0700` runtime directory, mode set by the
umask at `bind` so there is no window where it exists wider (D100).

**Everything runs on the main thread.** Slicer's Python, VTK's render windows and
Qt are all main-thread objects; a call from the socket thread corrupts state or
kills the application. The socket thread only queues a request and waits; a
`QTimer` drains the queue between redraws, so the person keeps using the window
while the agent works in the same scene and both see each other's changes.

**Capturing re-enters the event loop.** `ScreenCapture` calls
`processEvents()`, which can fire the drain timer while a request is still
running. The `_draining` guard is what stops one call from nesting inside
another; without it a second request could run inside the first and answer out
of order.

**One undo step per `exec`, unless the caller says otherwise.** Slicer's undo is
a snapshot of the scene's nodes, so a call is one entry on the stack the person
undoes with Ctrl-Z like any other — but the snapshot is a deep copy, and a scene
holding a large volume pays for it on every call. `undo: false` is the way out
for a run of small edits, and costs the person the per-call step.

The flag is turned on rather than assumed: `vtkMRMLScene` starts with undo off
and nothing in a default Slicer session turns it on, so a swap that only pushed
when it was already on would promise a Ctrl-Z that never arrives. The flag is a
property of the open scene, not a saved preference, so turning it on costs the
person nothing but the memory the stack holds — which is what they want when an
agent is editing their scene.
"""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import queue
import socket
import tempfile
import threading
import traceback

import ctk
import numpy
import qt
import vtk

import slicer

# The package host's socket, which the client chose and names to the host and to
# the tools alike (D101).
SOCKET_ENV = "NEUMAN_HOST_SOCKET"

# A request is code or a path; a megabyte is far beyond either.
MAX_REQUEST_BYTES = 1024 * 1024

# What one `exec` may print. The tool's own `max_output_bytes` is the hard
# limit; cutting here, with a note, is what keeps a loop that prints every voxel
# from arriving as a truncated stream the model mistakes for the whole.
MAX_EXEC_OUTPUT = 64 * 1024

# The slice views a person would name, and the names Slicer's layout uses.
SLICE_VIEWS = {"red": "Red", "yellow": "Yellow", "green": "Green"}

# Nodes that are the application's furniture rather than the scene's data: every
# view node (which covers the slice nodes, since both derive from
# `vtkMRMLAbstractViewNode` — not from `vtkMRMLViewNode`, which is the 3D one),
# the camera, the selection, the crosshair, the subject hierarchy, and every
# display and storage node hanging off a real one. `GetHideFromEditors()` drops
# the rest of it — the layout, the slice composites, the per-slice helper
# transforms and models, the unit nodes — and is what the application itself
# uses to keep them out of a person's way.
FURNITURE = (
    "vtkMRMLAbstractViewNode",
    "vtkMRMLCameraNode",
    "vtkMRMLColorNode",
    "vtkMRMLCrosshairNode",
    "vtkMRMLDisplayNode",
    "vtkMRMLInteractionNode",
    "vtkMRMLSelectionNode",
    "vtkMRMLStorageNode",
    "vtkMRMLSubjectHierarchyNode",
)

# The most control points or segments one node description lists before it
# summarises. A segmentation with two hundred segments is a table, not a reply.
MAX_LISTED = 50

_requests: queue.Queue = queue.Queue()
_draining = False
_timer = None


# -- the socket ----------------------------------------------------------------


class _Pending:
    def __init__(self, request: dict) -> None:
        self.request = request
        self.reply: dict | None = None
        self.done = threading.Event()


def _read_request(connection: socket.socket) -> dict:
    data = b""
    while b"\n" not in data:
        chunk = connection.recv(65536)
        if not chunk:
            break
        data += chunk
        if len(data) > MAX_REQUEST_BYTES:
            raise ValueError("request too large")
    request = json.loads(data.split(b"\n", 1)[0] or b"null")
    if not isinstance(request, dict):
        raise ValueError("request must be a JSON object")
    return request


def _serve_connection(connection: socket.socket) -> None:
    with connection:
        try:
            pending = _Pending(_read_request(connection))
        except (OSError, ValueError) as error:
            reply = {"ok": False, "error": f"bad request: {error}"}
        else:
            _requests.put(pending)
            # No timeout: the tool's own wait bounds the call, and a request
            # already running on the main thread cannot be abandoned halfway.
            pending.done.wait()
            reply = pending.reply or {"ok": False, "error": "no reply"}
        with contextlib.suppress(OSError):
            connection.sendall(json.dumps(reply).encode() + b"\n")


def _listen(path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    previous = os.umask(0o177)
    try:
        server.bind(path)
    finally:
        os.umask(previous)
    os.chmod(path, 0o600)
    server.listen(8)
    while True:
        connection, _ = server.accept()
        threading.Thread(target=_serve_connection, args=(connection,), daemon=True).start()


def _drain() -> None:
    """Run every queued request on the main thread; Qt calls this again."""

    global _draining
    if _draining:
        # A capture is processing events while a request is running. Returning
        # now leaves the queued request for the next tick rather than running it
        # inside the call that is already on the stack.
        return
    _draining = True
    try:
        while True:
            try:
                pending = _requests.get_nowait()
            except queue.Empty:
                return
            try:
                pending.reply = _handle(pending.request)
            except BaseException as error:  # noqa: BLE001 - the reply is the report
                # BaseException, not Exception: a request that calls `sys.exit()`
                # would otherwise take the drain timer with it, and every later
                # call would sit at a socket nobody answers until it timed out.
                pending.reply = {
                    "ok": False,
                    "error": f"{type(error).__name__}: {error}",
                    "trace": traceback.format_exc(limit=6),
                }
            pending.done.set()
    finally:
        _draining = False


# -- requests --------------------------------------------------------------------


def _handle(request: dict) -> dict:
    handler = _HANDLERS.get(request.get("op"))
    if handler is None:
        return {"ok": False, "error": f"unknown op {request.get('op')!r}"}
    return handler(request)


def _exec(request: dict) -> dict:
    code = request.get("code")
    if not isinstance(code, str) or not code.strip():
        return {"ok": False, "error": "`code` is required"}
    scene = slicer.mrmlScene
    # Unconditional within the call: a scene starts with undo off, and a swap
    # that only pushed when it was already on would promise a Ctrl-Z that never
    # arrives. The flag belongs to the open scene rather than to settings, so
    # this changes nothing the person saved; `undo: false` leaves it alone.
    wants_undo = request.get("undo", True) is not False
    before: set[str] = set()
    if wants_undo:
        before = _node_ids(scene)
        scene.SetUndoOn()
        scene.SaveStateForUndo()
        scene.SetUndoOff()
    out = io.StringIO()
    namespace = {
        "slicer": slicer,
        "qt": qt,
        "vtk": vtk,
        "ctk": ctk,
        "numpy": numpy,
        "__name__": "__neuman__",
    }
    failed = False
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                exec(compile(code, "<neuman>", "exec"), namespace)
            except Exception:  # noqa: BLE001 - the model's code, whose error is the answer
                failed = True
                traceback.print_exc()
    finally:
        if wants_undo:
            _track_new_nodes(scene, before)
            scene.SetUndoOn()
    text = out.getvalue()
    if len(text) > MAX_EXEC_OUTPUT:
        text = text[:MAX_EXEC_OUTPUT] + f"\n[output cut at {MAX_EXEC_OUTPUT} bytes]"
    return {"ok": not failed, "text": text, "error": "the code raised" if failed else None}


def _node_ids(scene) -> set[str]:
    return {
        node.GetID()
        for node in (scene.GetNthNode(index) for index in range(scene.GetNumberOfNodes()))
        if node is not None
    }


def _track_new_nodes(scene, before: set[str]) -> None:
    """Make the nodes this call created undoable, so one Undo takes them away.

    `AddNewNodeByClass` leaves a node with undo disabled, and `Undo()` only
    removes nodes it tracks — so without this the commonest change there is, a
    new segmentation or model, would survive the Ctrl-Z the tool promises. Only
    nodes that were not in the scene before the call are touched: a node the
    application disabled undo for on purpose keeps it, and so does the cost of
    copying it.
    """

    for index in range(scene.GetNumberOfNodes()):
        node = scene.GetNthNode(index)
        if node is not None and node.GetID() not in before:
            node.SetUndoEnabled(True)


def _open(request: dict) -> dict:
    path = _path(request)
    if os.path.isdir(path):
        return {
            "ok": False,
            "error": "`path` is a directory; `import_dicom` is what reads a folder of DICOM",
        }
    if not os.path.exists(path):
        return {"ok": False, "error": f"no such file: {path}"}
    if path.lower().endswith((".mrb", ".mrml")):
        if not slicer.util.loadScene(path):
            return {"ok": False, "error": f"Slicer could not read the scene at {path}"}
        count = slicer.mrmlScene.GetNumberOfNodes()
        return {"ok": True, "text": f"opened {path}; the scene has {count} nodes"}
    try:
        loaded = slicer.util.loadNodeFromFile(path, properties={})
    except RuntimeError as error:
        # The reader's own complaint, which names the file type it could not
        # read — far more use than "failed to load".
        return {"ok": False, "error": str(error)}
    if isinstance(loaded, list):
        names = ", ".join(node.GetName() for node in loaded)
        return {"ok": True, "text": f"loaded {len(loaded)} nodes from {path}: {names}"}
    if loaded is None:
        return {"ok": False, "error": f"Slicer loaded nothing from {path}"}
    return {
        "ok": True,
        "text": f"loaded {loaded.GetName()}  {_short(loaded.GetClassName())} from {path}",
    }


def _save(request: dict) -> dict:
    path = _path(request)
    if path.lower().endswith((".mrb", ".mrml")):
        if not slicer.util.saveScene(path):
            return {"ok": False, "error": f"Slicer could not write the scene to {path}"}
        return {"ok": True, "text": f"saved the scene to {path}"}
    name = request.get("node")
    if not name:
        return {
            "ok": False,
            "error": "`node` is required to save one node; give its name or ID, or save the scene to a .mrb",
        }
    node = _node(name)
    if node is None:
        return {"ok": False, "error": f"no node named {name!r}"}
    filetype = slicer.app.coreIOManager().fileWriterFileType(node)
    if not filetype:
        return {
            "ok": False,
            "error": f"Slicer has no writer for a {_short(node.GetClassName())}",
        }
    if not slicer.util.saveNode(node, path):
        return {"ok": False, "error": f"Slicer could not write {node.GetName()} to {path}"}
    return {"ok": True, "text": f"saved {node.GetName()} to {path} as {filetype}"}


def _new(_request: dict) -> dict:
    scene = slicer.mrmlScene
    scene.Clear(0)
    # `Clear` empties the scene but keeps the file it was loaded from, so the
    # next description would report an empty scene as still being that file.
    scene.SetURL("")
    return {"ok": True, "text": "started an empty scene"}


def _import_dicom(request: dict) -> dict:
    folder = _path(request)
    if not os.path.isdir(folder):
        return {"ok": False, "error": f"not a directory: {folder}"}
    database = slicer.dicomDatabase
    if not database.isOpen:
        return {
            "ok": False,
            "error": "Slicer's DICOM database is not open; open the DICOM module once, then try again",
        }
    from DICOMLib import DICOMUtils

    if not DICOMUtils.importDicom(folder, database):
        return {"ok": False, "error": f"Slicer could not index the DICOM files in {folder}"}
    series = _series(database)
    if not series:
        return {"ok": False, "error": f"no DICOM series found in {folder}"}

    choice = request.get("series")
    if not choice:
        return {"ok": True, "text": _series_listing(folder, series)}
    chosen = _choose(series, str(choice))
    if chosen is None:
        return {
            "ok": False,
            "error": f"no series {choice!r} in {folder}; the listing above names the ones there are",
        }
    ids = DICOMUtils.loadSeriesByUID([chosen["uid"]])
    names = [
        node.GetName()
        for node in (slicer.mrmlScene.GetNodeByID(node_id) for node_id in ids)
        if node is not None
    ]
    if not names:
        return {
            "ok": False,
            "error": f"Slicer indexed series {chosen['uid']} but loaded nothing",
        }
    return {
        "ok": True,
        "text": f"loaded series {chosen['series']!r} as " + ", ".join(names),
    }


def _series(database) -> list[dict]:
    """Every series in the DICOM database, in the order the listing shows them."""

    out = []
    for patient in database.patients():
        for study in database.studiesForPatient(patient):
            for uid in database.seriesForStudy(study):
                out.append(
                    {
                        "uid": uid,
                        "patient": database.nameForPatient(patient) or patient,
                        "study": database.descriptionForStudy(study)
                        or "(no study description)",
                        "series": database.descriptionForSeries(uid) or "(no description)",
                        "files": len(database.filesForSeries(uid)),
                    }
                )
    return out


def _series_listing(folder: str, series: list[dict]) -> str:
    lines = [f"indexed {folder}; {len(series)} series:"]
    for index, item in enumerate(series[:MAX_LISTED], start=1):
        lines.append(
            f"{index}. {item['patient']}  {item['study']}  {item['series']}  "
            f"{item['files']} files  {item['uid']}"
        )
    if len(series) > MAX_LISTED:
        lines.append(f"[{len(series) - MAX_LISTED} more; the database already had them]")
    lines.append("call again with `series` set to a number or UID to load one")
    return "\n".join(lines)


def _choose(series: list[dict], choice: str) -> dict | None:
    """A series by 1-based number in the listing, by UID, or by a UID prefix."""

    if choice.isdigit():
        index = int(choice)
        return series[index - 1] if 1 <= index <= len(series) else None
    for item in series:
        if item["uid"] == choice:
            return item
    matches = [item for item in series if item["uid"].startswith(choice)]
    return matches[0] if len(matches) == 1 else None


def _path(request: dict) -> str:
    path = request.get("path")
    if not isinstance(path, str) or not path:
        raise ValueError("`path` is required")
    return os.path.abspath(os.path.expanduser(path))


def _node(name: str):
    """A node by name or ID, or None. `getNode` raises rather than answering."""

    try:
        return slicer.util.getNode(name)
    except Exception:  # noqa: BLE001 - MRMLNodeNotFoundException, and a bad pattern
        return None


# -- describing the scene ------------------------------------------------------


def _short(class_name: str) -> str:
    if class_name.startswith("vtkMRML"):
        class_name = class_name[len("vtkMRML") :]
    return class_name.removesuffix("Node")


def _vec(values, digits: int = 3) -> str:
    return "(" + ", ".join(f"{round(float(v), digits):g}" for v in values) + ")"


def _is_data(node) -> bool:
    if node.GetHideFromEditors():
        return False
    return not any(node.IsA(cls) for cls in FURNITURE)


def _node_line(node) -> str:
    parts = [f"{node.GetName()}  {_short(node.GetClassName())}"]
    facts = _node_facts(node)
    if facts:
        parts.append(facts[0])
    return "  ".join(parts)


def _node_facts(node) -> list[str]:
    """The numbers that matter for this kind of node, one line where it fits."""

    if node.IsA("vtkMRMLVolumeNode"):
        image = node.GetImageData()
        if image is None:
            return ["no image data"]
        dims = image.GetDimensions()
        low, high = image.GetScalarRange()
        return [
            f"dims {dims[0]}x{dims[1]}x{dims[2]}  spacing {_vec(node.GetSpacing())} mm  "
            f"scalars {low:g}..{high:g}"
        ]
    if node.IsA("vtkMRMLModelNode"):
        mesh = node.GetMesh()
        if mesh is None:
            return ["no mesh"]
        return [f"points {mesh.GetNumberOfPoints()}  cells {mesh.GetNumberOfCells()}"]
    if node.IsA("vtkMRMLSegmentationNode"):
        segmentation = node.GetSegmentation()
        names = [
            segmentation.GetNthSegment(i).GetName()
            for i in range(segmentation.GetNumberOfSegments())
        ]
        return ["segments (" + str(len(names)) + ") [" + _listed(names) + "]"]
    if node.IsA("vtkMRMLMarkupsNode"):
        return [f"points {node.GetNumberOfControlPoints()}"]
    if node.IsA("vtkMRMLTransformNode"):
        return ["identity transform" if _is_identity(_transform_matrix(node)) else "transform"]
    if node.IsA("vtkMRMLTableNode"):
        table = node.GetTable()
        if table is None:
            return ["no table"]
        return [f"rows {table.GetNumberOfRows()}  columns {table.GetNumberOfColumns()}"]
    return []


def _listed(values: list[str]) -> str:
    shown = ", ".join(values[:MAX_LISTED])
    return shown + (", …" if len(values) > MAX_LISTED else "")


def _transform_matrix(node):
    """The node's transform to its parent, as a matrix. Identity when it has none.

    `GetTransformToParent()` answers a `vtkTransform`, not a matrix, and the
    no-argument matrix getter is deprecated — the documented call fills a matrix
    the caller allocates, and a fresh `vtkMatrix4x4` is already the identity for
    the node that has no transform at all.
    """

    matrix = vtk.vtkMatrix4x4()
    node.GetMatrixTransformToParent(matrix)
    return matrix


def _is_identity(matrix) -> bool:
    """Whether a transform node's matrix is the identity.

    Compared here rather than asked of the node: `vtkMRMLTransformNode` has no
    identity test of its own, and `GetTransformToParent()` answers None for a
    node with no transform at all, which is the same thing to a reader.
    """

    if matrix is None:
        return True
    return all(
        round(matrix.GetElement(row, column), 9) == (1.0 if row == column else 0.0)
        for row in range(4)
        for column in range(4)
    )


def _node_detail(node) -> list[str]:
    lines = [_node_line(node), f"id {node.GetID()}  class {node.GetClassName()}"]
    if node.IsA("vtkMRMLVolumeNode"):
        image = node.GetImageData()
        if image is not None:
            lines.append(f"origin {_vec(node.GetOrigin())} mm")
            lines.append(f"scalar type {image.GetScalarTypeAsString()}")
    elif node.IsA("vtkMRMLSegmentationNode"):
        segmentation = node.GetSegmentation()
        for index in range(min(segmentation.GetNumberOfSegments(), MAX_LISTED)):
            segment = segmentation.GetNthSegment(index)
            lines.append(f"segment {index + 1}. {segment.GetName()}")
    elif node.IsA("vtkMRMLMarkupsNode"):
        lines.append(f"type {_short(node.GetClassName())}")
        for index in range(min(node.GetNumberOfControlPoints(), MAX_LISTED)):
            lines.append(
                f"  {index + 1}. {node.GetNthControlPointLabel(index)}  "
                f"{_vec(node.GetNthControlPointPosition(index))} mm"
            )
        if node.GetNumberOfControlPoints() > MAX_LISTED:
            lines.append(f"  [{node.GetNumberOfControlPoints() - MAX_LISTED} more points]")
    elif node.IsA("vtkMRMLTransformNode"):
        matrix = _transform_matrix(node)
        for row in range(4):
            lines.append("  " + "  ".join(f"{matrix.GetElement(row, c):g}" for c in range(4)))
    elif node.IsA("vtkMRMLTableNode"):
        table = node.GetTable()
        if table is not None:
            lines.append("columns [" + _listed(_column_names(table)) + "]")
    return lines


def _column_names(table) -> list[str]:
    names = []
    for column in range(table.GetNumberOfColumns()):
        names.append(table.GetColumnName(column))
    return names


def _scene(request: dict) -> dict:
    name = request.get("node")
    if name:
        node = _node(name)
        if node is None:
            return {"ok": False, "error": f"no node named {name!r}"}
        return {"ok": True, "text": "\n".join(_node_detail(node))}

    scene = slicer.mrmlScene
    limit = max(1, int(request.get("limit") or 200))
    url = scene.GetURL() or "(unsaved)"
    nodes = [scene.GetNthNode(index) for index in range(scene.GetNumberOfNodes())]
    data = [node for node in nodes if node is not None and _is_data(node)]
    layout = slicer.app.layoutManager()
    lines = [
        f'scene "{os.path.basename(url)}"  file {url}'
        + ("  (modified)" if scene.GetModifiedSinceRead() else ""),
        f"nodes {scene.GetNumberOfNodes()}  data {len(data)}  "
        f"slice views [{', '.join(layout.sliceViewNames())}]",
    ]
    lines.extend(_node_line(node) for node in data[:limit])
    if len(data) > limit:
        lines.append(f"[{len(data) - limit} more; pass a larger `limit` or name a `node`]")
    return {"ok": True, "text": "\n".join(lines)}


# -- looking at it ---------------------------------------------------------------


def _view(request: dict) -> dict:
    """A picture of the layout, one slice view, or the 3D view.

    Captured through Slicer's own `ScreenCapture` logic, which renders the view
    and reads its render window. Nothing is moved: the slice offsets, the layout
    and the 3D camera stay exactly where the person left them, which is what
    keeps this non-mutating — there is no named-camera mode here because moving
    the camera to provide one would change the scene the person is looking at.
    """

    which = request.get("view") or "layout"
    if which not in ("layout", "three_d", *SLICE_VIEWS):
        return {"ok": False, "error": f"unknown view {which!r}"}
    layout = slicer.app.layoutManager()
    target = None
    if which in SLICE_VIEWS:
        widget = layout.sliceWidget(SLICE_VIEWS[which])
        if widget is None:
            return {"ok": False, "error": f"this layout has no {which} slice view open"}
        target = widget.sliceView()
    elif which == "three_d":
        widget = layout.threeDWidget(0)
        if widget is None:
            return {"ok": False, "error": "this layout has no 3D view open"}
        target = widget.threeDView()

    import ScreenCapture

    captured = tempfile.mkstemp(prefix="neuman-view-", suffix=".png")[1]
    scaled = tempfile.mkstemp(prefix="neuman-view-", suffix=".png")[1]
    try:
        ScreenCapture.ScreenCaptureLogic().captureImageFromView(target, captured)
        data = _scaled_png(captured, scaled, request.get("size"))
    finally:
        for path in (captured, scaled):
            with contextlib.suppress(OSError):
                os.unlink(path)
    return {
        "ok": True,
        "image": {"media_type": "image/png", "data": base64.b64encode(data).decode()},
    }


def _scaled_png(path: str, out: str, size) -> bytes:
    """The captured PNG, with its longer edge at most `size` pixels.

    Scaled rather than resized by capturing at another size: the capture is the
    view's own render, and making the window smaller to fit a picture would move
    the person's window. Capped so a PNG of it stays well inside the tool's
    `max_output_bytes` once base64 has inflated it by a third.
    """

    image = qt.QImage(path)
    if image.isNull():
        raise RuntimeError("Slicer captured an empty picture")
    edge = max(256, min(int(size or 1024), 1536))
    if max(image.width(), image.height()) > edge:
        image = image.scaled(edge, edge, qt.Qt.KeepAspectRatio, qt.Qt.SmoothTransformation)
    if not image.save(out, "PNG"):
        raise RuntimeError(f"could not write the picture to {out}")
    with open(out, "rb") as handle:
        return handle.read()


_HANDLERS = {
    "exec": _exec,
    "open": _open,
    "save": _save,
    "new": _new,
    "import_dicom": _import_dicom,
    "scene": _scene,
    "view": _view,
}


def main() -> None:
    global _timer
    path = os.environ.get(SOCKET_ENV)
    if not path:
        raise SystemExit(f"neuman-slicer-host: {SOCKET_ENV} is not set")
    threading.Thread(target=_listen, args=(path,), daemon=True).start()
    _timer = qt.QTimer()
    _timer.setInterval(50)
    _timer.timeout.connect(_drain)
    # Held in a module global: a QTimer nobody references is collected, and the
    # tools would go on dialling a socket with no one draining it.
    _timer.start()
    print(f"neuman-slicer-host: answering on {path}")


main()
