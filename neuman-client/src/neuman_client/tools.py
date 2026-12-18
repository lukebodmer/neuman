"""Resolve a tool name to an executable the client trusts.

A dispatch carries a *name*, never a path (D3). The map from name to program is
the client's own manifest set, installed beside it, and never supplied by the
server — so a dispatch cannot ask for a binary that is not one of Neuman's tools,
and a compromised or buggy server cannot turn the client into an arbitrary
which runs it.

The manifest is the same file the server gates on, but the client reads it for
one thing only: which name to execute and what ceiling to apply. It re-derives
no policy from it — by the time a dispatch arrives it is already gated and
approved, and the client holds no authority to second-guess the verdict (SPEC
section 3).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from .executor import Command
from .extensions import ExtensionError, load_extension
from .platform import (
    BROWSE_SOCKET_ENV,
    BROWSE_TAB_ENV,
    HOST_PROGRAM_ENV,
    HOST_SOCKET_ENV,
    host_socket,
)

_log = logging.getLogger("neuman_client.tools")

# The data directory an extension's tools may write reports into (D151). The
# client sets it for tools the extension provides; the panel reads the same
# directory. Outside the extension's own directory, whose digest would change.
EXTENSION_DATA_ENV = "NEUMAN_EXTENSION_DATA_DIR"

__all__ = [
    "HostSpec",
    "MissingProgram",
    "PathOutsideSurface",
    "Tool",
    "ToolHost",
    "ToolHostError",
    "within_surfaces",
]

DEFAULT_WAIT_MS = 120_000
DEFAULT_MAX_OUTPUT_BYTES = 1024 * 1024


class ToolHostError(RuntimeError):
    """The client's own manifest set is malformed. A deployment error."""


class PathOutsideSurface(RuntimeError):
    """A declared path argument is outside the account's declared surfaces."""


class MissingProgram(RuntimeError):
    """A tool toolkit needs a program this machine does not have (D101).

    Neuman never installs it. The message names the program and where to get
    it, and reaches the model as the dispatch's refusal, so the person is told
    in the conversation what to install.
    """


@dataclass(frozen=True, slots=True)
class Toolkit:
    """What the client needs to know about one tool toolkit."""

    id: str
    tools: tuple[str, ...]
    # {"program", "name", "url"}: a program the user installs themselves.
    requires: dict[str, str] | None = None
    # The host executable's bare name, resolved like a manifest's `exec`.
    host: str | None = None


@dataclass(frozen=True, slots=True)
class HostSpec:
    """A toolkit host the daemon should have running before a tool dials it."""

    toolkit: str
    executable: Path
    socket: Path
    environment: dict[str, str]


@dataclass(frozen=True, slots=True)
class Tool:
    """What the client needs to know about one tool."""

    name: str
    # Empty for a `daemon` tool, which the daemon answers with no process.
    executable: str
    wait_ms: int = DEFAULT_WAIT_MS
    lifetime_ms: int = DEFAULT_WAIT_MS
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES
    persist_output: bool = True
    mutating: bool = False
    # Parameter names whose values are filesystem paths. `paths` follows the
    # tool's `mutating` flag (write for a mutating tool, read otherwise).
    # `read_paths` is always checked against the read surfaces, which is what
    # lets one tool both open a file for reading and write a screenshot
    # without making the read require write permission.
    paths: tuple[str, ...] = ()
    read_paths: tuple[str, ...] = ()
    # The manifest's schema offers a `background` flag and the call may set it.
    # Only a tool whose work is expected to outlive its wait declares this.
    background: bool = False
    daemon: bool = False
    # Where this tool's `exec` resolves, when it is not the installation's own
    # bin directory: an extension's tools run from the extension's `bin/`.
    bin_dir: Path | None = None
    # SHA-256 of the manifest file. Sent for extension tools in the handshake
    # so the core can tell two installations of an extension apart (D150).
    manifest_digest: str = ""
    extension_id: str | None = None


class ToolHost:
    """A manifest set and the bin directory its `exec` names resolve against."""

    def __init__(
        self,
        *,
        manifests_dir: str | Path,
        bin_dir: str | Path,
        browse_socket: str | None = None,
        browse_tab: str | Path | None = None,
        browser: bool = True,
        spill_dir: str | Path | None = None,
        drops_dir: str | Path | None = None,
        extensions_dir: str | Path | None = None,
    ) -> None:
        self._bin = Path(bin_dir)
        self._tools, self._server_native = _load(Path(manifests_dir))
        self._toolkits = _load_toolkits(Path(manifests_dir) / "toolkits", self._tools)
        self._toolkit_of = {
            tool: toolkit for toolkit in self._toolkits.values() for tool in toolkit.tools
        }
        self._builtin_tools = dict(self._tools)
        self._builtin_toolkits = dict(self._toolkits)
        self._builtin_toolkit_of = dict(self._toolkit_of)
        self._extensions_dir = Path(extensions_dir) if extensions_dir is not None else None
        self._toolkit_bin: dict[str, Path] = {}
        self._extension_panels: list[dict[str, str]] = []
        self._reload_extensions()
        # Where `browse` finds the browser bridge. The client owns both ends —
        # the bridge it starts and the tool it runs — so it hands the path over
        # rather than letting the two default independently and drift.
        self._browse_socket = browse_socket
        # Where `browse` remembers its tab. The tool is a fresh process every
        # dispatch, so this file is its memory; the client owns the location
        # because it is the side that knows the host's state layout.
        self._browse_tab = os.fspath(browse_tab) if browse_tab is not None else None
        # Whether this host has a browser `browse` can drive. A Mac with no
        # Chrome can still sign in through the default browser, but advertising
        # a tool that cannot run would turn the first model call into a failure.
        self._browser = browser
        # Where the executor writes spilled output. Readable whatever the
        # account's surfaces say, because it holds only this account's own
        # dispatch output and a spill note the model cannot follow is worth
        # nothing (D42, N125). Never writable through a declared path.
        self._spill_dir = os.fspath(spill_dir) if spill_dir is not None else None
        # Where the UI server writes a file dropped on the window. Readable for
        # the same reason: it holds only what this account's own person handed
        # over, and an attachment the model cannot open is worth nothing (D102).
        self._drops_dir = os.fspath(drops_dir) if drops_dir is not None else None

    def tool(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def daemon_tool(self, name: str) -> Tool | None:
        """The manifest of a tool the daemon answers itself, or None."""

        tool = self._tools.get(name)
        return tool if tool is not None and tool.daemon else None

    def _reload_extensions(self) -> None:
        """Rebuild the tool set from built-ins plus installed extensions."""

        self._tools = dict(self._builtin_tools)
        self._toolkits = dict(self._builtin_toolkits)
        self._toolkit_of = dict(self._builtin_toolkit_of)
        self._toolkit_bin = {}
        self._extension_panels = []
        root = self._extensions_dir
        if root is None or not root.is_dir():
            return
        for child in sorted(root.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            try:
                extension = load_extension(child, expected_id=child.name)
                if (child / "tools").is_dir():
                    ext_tools, server_native = _load(child / "tools", bin_dir=child / "bin")
                else:
                    ext_tools, server_native = {}, frozenset()
                if server_native:
                    raise ExtensionError("extensions may carry client tools only")
                duplicated = [name for name in ext_tools if name in self._tools]
                if duplicated:
                    raise ExtensionError(f"tool already installed: {duplicated}")
                ext_toolkits = (
                    _load_toolkits(child / "toolkits", ext_tools)
                    if (child / "toolkits").is_dir()
                    else {}
                )
                listed = {name for toolkit in ext_toolkits.values() for name in toolkit.tools}
                loose = sorted(set(ext_tools) - listed)
                if loose:
                    raise ExtensionError(f"extension tools not in a toolkit: {loose}")
                duplicated_toolkits = [tid for tid in ext_toolkits if tid in self._toolkits]
                if duplicated_toolkits:
                    raise ExtensionError(f"toolkit already installed: {duplicated_toolkits}")
                for name, tool in ext_tools.items():
                    self._tools[name] = replace(tool, extension_id=extension.id)
                self._toolkits.update(ext_toolkits)
                for toolkit in ext_toolkits.values():
                    for name in toolkit.tools:
                        self._toolkit_of[name] = toolkit
                    self._toolkit_bin[toolkit.id] = child / "bin"
                if extension.panel is not None:
                    self._extension_panels.append(
                        {
                            "extension": extension.id,
                            "id": extension.panel.id,
                            "title": extension.panel.title,
                            "toolkit": extension.panel.toolkit,
                        }
                    )
            except (ExtensionError, ToolHostError, OSError) as error:
                _log.warning("extension %s skipped: %s", child.name, error)

    def reload_extensions(self) -> None:
        """Re-read the installed extensions (after an install or removal)."""

        self._reload_extensions()

    def tool_digests(self) -> dict[str, str]:
        """Manifest digests for the extension tools this client offers."""

        return {
            name: tool.manifest_digest
            for name, tool in self._tools.items()
            if tool.extension_id is not None and tool.manifest_digest
        }

    def panels(self) -> list[dict[str, str]]:
        """Panels declared by the extensions installed on this machine."""

        return list(self._extension_panels)

    def resolve(self, name: str) -> Path | None:
        """The executable for `name`, or None when the client cannot run it.

        None covers both "no such tool here" and "the executable is missing from
        the installation"; both are `unknown_tool` to a dispatch, and neither
        should be distinguishable to the server.
        """

        tool = self._tools.get(name)
        if tool is None or tool.daemon:
            return None
        executable = (tool.bin_dir or self._bin) / tool.executable
        if not executable.is_file():
            return None
        return executable

    def host_for(self, name: str) -> HostSpec | None:
        """What must be running for `name` to work, once its program is checked.

        Raises `MissingProgram` when `name`'s toolkit requires a program this
        machine lacks. Checked per dispatch rather than at startup, so a person
        who installs it is not also told to restart the client. None for a tool
        in no toolkit, or in a toolkit with no host.
        """

        toolkit = self._toolkit_of.get(name)
        if toolkit is None:
            return None
        program = None
        if toolkit.requires is not None:
            wanted = toolkit.requires
            program = shutil.which(wanted["program"])
            if program is None:
                raise MissingProgram(
                    f"{name} needs {wanted['name']}, which is not installed on this "
                    f"machine (no `{wanted['program']}` on the PATH the Neuman client "
                    f"runs with). Install {wanted['name']} from {wanted['url']} and try again."
                )
        if toolkit.host is None:
            return None
        socket = host_socket(toolkit.id)
        if socket is None:
            raise OSError(
                f"the {toolkit.id} toolkit's host needs a private runtime directory "
                "for its socket, and this session has none"
            )
        executable = self._toolkit_bin.get(toolkit.id, self._bin) / toolkit.host
        if not executable.is_file():
            raise FileNotFoundError(
                f"the {toolkit.id} toolkit's host `{toolkit.host}` is not installed"
            )
        environment = {**os.environ, HOST_SOCKET_ENV: str(socket)}
        if program is not None:
            environment[HOST_PROGRAM_ENV] = program
        return HostSpec(toolkit.id, executable, socket, environment)

    def names(self) -> frozenset[str]:
        """The tool names this client offers.

        What goes in the handshake. For a client tool that is what it can
        actually run: an installed manifest whose executable is missing does
        not count, because saying otherwise would turn a deployment error into
        a failed dispatch. A `daemon` tool has no executable to miss, and
        counts.

        A `server-native` tool is answered by the core and never dispatched
        here, so its name counts when the manifest is installed: that is how
        the core learns the UI can present a canvas or a session answer. A
        client release that does not carry the manifest does not offer the
        name, which is what keeps a canvas off a client too old to draw it
        (D148, N229).
        """

        runnable = frozenset(
            name
            for name, tool in self._tools.items()
            if (tool.daemon or self.resolve(name) is not None)
            and (self._browser or name != "browse")
        )
        return runnable | self._server_native

    def command(
        self,
        name: str,
        args: dict[str, object],
        *,
        dispatch_id: str,
        cwd: str | None = None,
        wait_ms: int | None = None,
        lifetime_ms: int | None = None,
        surfaces: dict[str, list[str]] | None = None,
    ) -> Command | None:
        """Build the `Command` for one dispatch, or None if the tool is unknown.

        The arguments ride as one JSON argv element, which is the convention
        every tool already reads (`json.loads(sys.argv[1])`).

        The lifetime is the lower of the manifest's and the dispatch's: neither
        side may extend the other. The wait is the dispatch's, held under that
        lifetime — and may be longer than the manifest's own `wait_ms`, which is
        only the default the core sends for a model's call. The core asks for
        more only for a command it wrote itself (D96); this side cannot tell the
        two apart and does not need to, because the lifetime still bounds both.
        """

        tool = self._tools.get(name)
        executable = self.resolve(name)
        if tool is None or executable is None:
            return None
        self._check_paths(tool, args, cwd=cwd, surfaces=surfaces)
        lifetime = min(lifetime_ms, tool.lifetime_ms) if lifetime_ms else tool.lifetime_ms
        extra: dict[str, str] = {}
        if self._browse_socket:
            extra[BROWSE_SOCKET_ENV] = self._browse_socket
        if self._browse_tab:
            extra[BROWSE_TAB_ENV] = self._browse_tab
        toolkit = self._toolkit_of.get(name)
        if toolkit is not None and toolkit.host is not None:
            socket = host_socket(toolkit.id)
            if socket is not None:
                extra[HOST_SOCKET_ENV] = str(socket)
        if tool.extension_id is not None and self._extensions_dir is not None:
            # The extension's own data directory, outside the bundle so the
            # digest is not invalidated by a report written into it (D151).
            extra[EXTENSION_DATA_ENV] = str(
                self._extensions_dir.parent / "extensions-data" / tool.extension_id
            )
        env = {**os.environ, **extra} if extra else None
        return Command(
            argv=(str(executable), json.dumps(args, separators=(",", ":"))),
            # Unique per dispatch: the spill file is named from this and the
            # model reads it back by that path.
            name=f"{name}-{dispatch_id}",
            cwd=cwd,
            env=env,
            wait_ms=min(wait_ms or tool.wait_ms, lifetime),
            lifetime_ms=lifetime,
            max_output_bytes=tool.max_output_bytes,
            persist_output=tool.persist_output,
            background=bool(args.get("background")) if tool.background else False,
        )

    def _check_paths(
        self,
        tool: Tool,
        args: dict[str, object],
        *,
        cwd: str | None,
        surfaces: dict[str, list[str]] | None,
    ) -> None:
        """Refuse a declared path argument outside the account's surfaces.

        A guardrail against a confused or injected model, not a boundary: it
        covers the structured tools, which are the quiet path because they are
        not mutating and so do not prompt under `safe`. `shell` and `python`
        reach whatever the user reaches and are not checked at all.

        Resolved with `realpath` rather than compared as written, because the
        lexical check is the one a symlink defeats — a link inside a granted
        directory pointing out of it is exactly the shape a string prefix test
        misses.
        """

        if not tool.paths and not tool.read_paths:
            return
        if surfaces is None:
            raise PathOutsideSurface(
                f"{tool.name} takes a path and the core sent no surfaces to check it against"
            )

        base = cwd or os.getcwd()

        def check(parameters: tuple[str, ...], mode: str, allowed: list[str]) -> None:
            for parameter in parameters:
                value = args.get(parameter)
                if not isinstance(value, str) or not value:
                    # An absent or non-string path is the tool's own error to
                    # report; this check is about reach, not shape.
                    continue
                candidate = value if os.path.isabs(value) else os.path.join(base, value)
                if not within_surfaces(candidate, allowed):
                    raise PathOutsideSurface(
                        f"{parameter}={value!r} is outside the paths this account may {mode}"
                    )

        read_allowed = list(surfaces.get("read", []))
        read_allowed.extend(d for d in (self._spill_dir, self._drops_dir) if d is not None)
        # `paths` is the tool's main surface: write for a mutating tool, read
        # for a read-only one. `read_paths` is explicit and never widened.
        if tool.mutating:
            check(tool.paths, "write", list(surfaces.get("write", [])))
        else:
            check(tool.paths, "read", read_allowed)
        check(tool.read_paths, "read", read_allowed)


def _load(
    manifests_dir: Path, *, bin_dir: Path | None = None
) -> tuple[dict[str, Tool], frozenset[str]]:
    tools: dict[str, Tool] = {}
    server_native: set[str] = set()
    for manifest in sorted(manifests_dir.glob("*/manifest.toml")):
        try:
            raw = manifest.read_bytes()
            data = tomllib.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            raise ToolHostError(f"{manifest}: {error}") from error
        digest = hashlib.sha256(raw).hexdigest()

        section = data.get("tool")
        if not isinstance(section, dict):
            raise ToolHostError(f"{manifest}: no [tool] table")

        name = section.get("name")
        if not isinstance(name, str) or not name:
            raise ToolHostError(f"{manifest}: name must be a non-empty string")
        wait_ms = _positive_int(section.get("wait_ms"), DEFAULT_WAIT_MS, manifest, "wait_ms")
        lifetime_ms = _positive_int(
            section.get("lifetime_ms"), wait_ms, manifest, "lifetime_ms"
        )
        if lifetime_ms < wait_ms:
            raise ToolHostError(f"{manifest}: lifetime_ms must be at least wait_ms")
        daemon = _bool(section.get("daemon"), False, manifest, "daemon")

        executable = section.get("exec")
        if daemon:
            if executable is not None:
                raise ToolHostError(f"{manifest}: a daemon tool names no exec")
            tools[name] = Tool(
                name=name,
                executable="",
                wait_ms=wait_ms,
                lifetime_ms=lifetime_ms,
                max_output_bytes=_positive_int(
                    section.get("max_output_bytes"),
                    DEFAULT_MAX_OUTPUT_BYTES,
                    manifest,
                    "max_output_bytes",
                ),
                persist_output=False,
                daemon=True,
                bin_dir=bin_dir,
                manifest_digest=digest,
            )
            continue
        if executable is None:
            # A server-native tool has no program to run here. It is still
            # offered: the core answers it, and the name is how the core learns
            # this client's UI can present the result (N229). Anything else
            # without an exec is a malformed client manifest, which the server's
            # registry rejects; this side skips it rather than inventing a
            # meaning for it.
            if section.get("kind") == "server-native":
                server_native.add(name)
            continue
        if not isinstance(executable, str) or not executable:
            raise ToolHostError(f"{manifest}: exec must be a non-empty string")
        # A bare name joined to the bin directory. A path would make the
        # manifest's location the authority on what runs, which is the thing
        # this module exists to prevent.
        if "/" in executable or executable in (".", ".."):
            raise ToolHostError(f"{manifest}: exec must be a bare name, got {executable!r}")

        tools[name] = Tool(
            name=name,
            executable=executable,
            wait_ms=wait_ms,
            lifetime_ms=lifetime_ms,
            max_output_bytes=_positive_int(
                section.get("max_output_bytes"),
                DEFAULT_MAX_OUTPUT_BYTES,
                manifest,
                "max_output_bytes",
            ),
            persist_output=_bool(
                section.get("persist_output"), True, manifest, "persist_output"
            ),
            mutating=bool(section.get("mutating", False)),
            paths=_string_list(section.get("paths"), manifest, "paths"),
            read_paths=_string_list(section.get("read_paths"), manifest, "read_paths"),
            background=_bool(section.get("background"), False, manifest, "background"),
            bin_dir=bin_dir,
            manifest_digest=digest,
        )
    return tools, frozenset(server_native)


def _load_toolkits(directory: Path, tools: dict[str, Tool]) -> dict[str, Toolkit]:
    """The client's half of the toolkit contract (D101): which tools, needing what.

    The server validates the same files against the schema; this reads the
    three fields that decide what happens on this machine, and refuses a file
    whose shape would make one of them mean something else.
    """

    toolkits: dict[str, Toolkit] = {}
    for path in sorted(directory.glob("*.toml")):
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as error:
            raise ToolHostError(f"{path}: {error}") from error
        section = data.get("toolkit")
        if not isinstance(section, dict) or section.get("id") != path.stem:
            raise ToolHostError(f"{path}: no [toolkit] table whose id is {path.stem!r}")
        names = _string_list(section.get("tools"), path, "tools")
        unknown = [name for name in names if name not in tools]
        if unknown:
            raise ToolHostError(
                f"{path}: names tools this client has no manifest for: {unknown}"
            )
        requires = section.get("requires")
        if requires is not None and not (
            isinstance(requires, dict)
            and all(isinstance(requires.get(key), str) for key in ("program", "name", "url"))
        ):
            raise ToolHostError(f"{path}: requires must name a program, a name and a url")
        host = (section.get("host") or {}).get("exec")
        if host is not None and (
            not isinstance(host, str) or "/" in host or host in (".", "..")
        ):
            raise ToolHostError(f"{path}: a host exec must be a bare name, got {host!r}")
        toolkits[path.stem] = Toolkit(id=path.stem, tools=names, requires=requires, host=host)
    return toolkits


def _positive_int(value: object, default: int, manifest: Path, field: str) -> int:
    if value is None:
        return default
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ToolHostError(f"{manifest}: {field} must be a positive integer")
    return value


def _bool(value: object, default: bool, manifest: Path, field: str) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ToolHostError(f"{manifest}: {field} must be a boolean")
    return value


def _string_list(value: object, manifest: Path, field: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ToolHostError(f"{manifest}: {field} must be an array of strings")
    return tuple(value)


def within_surfaces(candidate: str, surfaces: Sequence[str]) -> bool:
    """Is `candidate`, symlinks resolved, inside one of these surfaces?"""

    resolved = os.path.realpath(candidate)
    for surface in surfaces:
        root = os.path.realpath(surface).rstrip("/")
        if resolved == root or resolved.startswith(f"{root}/"):
            return True
    return False
