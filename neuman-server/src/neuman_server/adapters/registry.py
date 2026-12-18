"""Tool-manifest, toolkit and extension loader and validator.

One manifest contract, two installations: the server's registry (here) and the
client's own set, loaded from its own store path. The client's suite loads
`tools/` and asserts it accepts the same manifests (docs/decisions.md D2, D3). TOML is only the authoring syntax — the decoded
object is validated against ``contracts/schemas/tool-manifest.schema.json``,
which is the actual contract.

This closes v1's two open manifest problems:

* **One validator, and it is the schema.** v1 validated with a Pydantic model
  because the JSON Schema "would
  enter the codegen pipeline, which expects JSON-Schema-first, not TOML", and
  kept ``needs``/``parameters`` as undeclared extensions. Both are now declared
  fields of the shared schema and validated against it.
* **N4** — the schema types ``parameters`` as a bare object with a prose note
  that it is a draft 2020-12 schema. Nothing checked that it *is* one, so a
  malformed ``parameters`` would surface only when advertised to the model, or
  be silently permissive. :func:`load_registry` runs ``check_schema`` on every
  manifest's parameters.

Toolkits (D101, D149) load from `toolkits/` beside the manifests, against
``contracts/schemas/toolkit.schema.json``. An extension installed on the server
(D150) adds its own tools and toolkits from its directory; its code never runs
here, and a malformed or unverifiable extension is skipped with an error rather
than taking the appliance down. The loader returns the whole catalog;
`Registry.installed()` is the view of what an appliance has enabled, which is
the one everything that gates and advertises reads.

Loading fails closed: one bad manifest fails the whole built-in registry rather
than yielding a partial tool set. A silently-missing tool is a confusing outage;
a silently-*present* malformed one is worse.
"""

from __future__ import annotations

import hashlib
import tomllib
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..foundation.logging import get_logger
from .extensions import Extension, ExtensionError, load_extension

__all__ = [
    "InstalledRegistry",
    "Registry",
    "RegistryError",
    "ToolManifest",
    "Toolkit",
    "load_registry",
]

_log = get_logger("neuman.server.adapters.registry")

# Where a tool runs (D13). `client` is the acting human's own machine and needs
# an `exec`; `server-native` is answered by the decision core and never
# dispatched. Execution no longer has a third place (SPEC section 2).
KINDS = ("client", "server-native")


class RegistryError(RuntimeError):
    """A manifest could not be read or validated."""


@dataclass(frozen=True, slots=True)
class ToolManifest:
    """Implements `decision.policy.ports.ToolManifest`."""

    name: str
    kind: str
    description: str
    wait_ms: int
    lifetime_ms: int
    max_output_bytes: int
    mutating: bool
    critical: bool
    needs: frozenset[str]
    parameters: dict[str, Any]
    exec: str | None = None
    # A short line for a person, where `description` is instructions for the
    # model. Optional: a tool without one falls back to its description,
    # truncated by the client.
    summary: str | None = None
    # Appliance test scaffolding rather than a user's capability. Presentation
    # only: the client omits it from the tool chooser. The gate is unaffected.
    diagnostic: bool = False
    # Answered by the client daemon with no process (`job_output`, `job_kill`).
    daemon: bool = False
    # Stdout is one picture the core lifts into an image for the model (D28).
    returns_image: bool = False

    @property
    def detaches(self) -> bool:
        """Whether a call can outlive its wait as a background job (D98)."""

        return self.lifetime_ms > self.wait_ms

    @classmethod
    def from_contract(cls, data: dict[str, Any]) -> ToolManifest:
        """Build from a schema-valid ``tool`` object."""

        return cls(
            name=data["name"],
            kind=data["kind"],
            description=data["description"],
            wait_ms=int(data["wait_ms"]),
            lifetime_ms=int(data["lifetime_ms"]),
            max_output_bytes=int(data["max_output_bytes"]),
            mutating=bool(data["mutating"]),
            critical=bool(data["critical"]),
            needs=frozenset(data["needs"]),
            parameters=dict(data["parameters"]),
            exec=data.get("exec"),
            summary=data.get("summary"),
            diagnostic=bool(data.get("diagnostic", False)),
            daemon=bool(data.get("daemon", False)),
            returns_image=bool(data.get("returns_image", False)),
        )


@dataclass(frozen=True, slots=True)
class Toolkit:
    """A set of tools an operator enables together (D101, D149).

    A shipped toolkit is part of the release, like every manifest: enabling one
    changes which of the shipped tools are present, and never adds code to the
    server or a client. A toolkit an extension adds arrives when that extension
    is installed on both halves (D150).
    """

    id: str
    title: str
    summary: str
    description: str
    publisher: str
    tools: tuple[str, ...]
    # A program the user installs themselves: {"program", "name", "url"}.
    requires: dict[str, str] | None = None
    # A companion the client starts on demand: {"exec"}.
    host: dict[str, str] | None = None

    @classmethod
    def from_contract(cls, data: dict[str, Any]) -> Toolkit:
        return cls(
            id=data["id"],
            title=data["title"],
            summary=data["summary"],
            description=data["description"],
            publisher=data["publisher"],
            tools=tuple(data["tools"]),
            requires=dict(data["requires"]) if "requires" in data else None,
            host=dict(data["host"]) if "host" in data else None,
        )


class Registry:
    """Every tool and toolkit this appliance has: the catalog.

    Built-in tools and toolkits plus those of every installed extension. What
    the administration page offers. The tools an appliance actually has are
    `installed()`, which is what everything that gates, advertises or
    dispatches reads.
    """

    __slots__ = (
        "_extension_of_tool",
        "_extension_of_toolkit",
        "_extensions",
        "_manifest_digests",
        "_order",
        "_toolkit_of",
        "_toolkits",
        "_tools",
    )

    def __init__(
        self,
        tools: dict[str, ToolManifest],
        toolkits: dict[str, Toolkit] | None = None,
        *,
        extensions: dict[str, Extension] | None = None,
        extension_of_tool: dict[str, str] | None = None,
        extension_of_toolkit: dict[str, str] | None = None,
        manifest_digests: dict[str, str] | None = None,
    ) -> None:
        self._tools = tools
        self._order = tuple(sorted(tools))
        self._toolkits = dict(toolkits or {})
        self._toolkit_of = {
            tool: toolkit.id for toolkit in self._toolkits.values() for tool in toolkit.tools
        }
        self._extensions = dict(extensions or {})
        self._extension_of_tool = dict(extension_of_tool or {})
        self._extension_of_toolkit = dict(extension_of_toolkit or {})
        self._manifest_digests = dict(manifest_digests or {})

    def get(self, name: str) -> ToolManifest | None:
        return self._tools.get(name)

    def names(self) -> Sequence[str]:
        return self._order

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    def toolkits(self) -> Sequence[Toolkit]:
        return tuple(self._toolkits[key] for key in sorted(self._toolkits))

    def toolkit(self, toolkit_id: str) -> Toolkit | None:
        return self._toolkits.get(toolkit_id)

    def toolkit_of(self, name: str) -> str | None:
        """The toolkit holding `name`, or None for a built-in tool."""

        return self._toolkit_of.get(name)

    def extensions(self) -> Sequence[Extension]:
        return tuple(self._extensions[key] for key in sorted(self._extensions))

    def extension(self, extension_id: str) -> Extension | None:
        return self._extensions.get(extension_id)

    def extension_of_tool(self, name: str) -> str | None:
        """The extension providing `name`, or None for a built-in tool."""

        return self._extension_of_tool.get(name)

    def extension_of_toolkit(self, toolkit_id: str) -> str | None:
        return self._extension_of_toolkit.get(toolkit_id)

    def manifest_digest(self, name: str) -> str | None:
        """SHA-256 of the manifest file for `name`, when this installation has it."""

        return self._manifest_digests.get(name)

    def installed(self, enabled: Callable[[], Iterable[str]]) -> InstalledRegistry:
        return InstalledRegistry(self, enabled)


class InstalledRegistry:
    """Implements `decision.policy.ports.ToolRegistry`: the tools present now.

    Built-in tools, and the tools of every toolkit `enabled()` names. `enabled`
    is called on every read rather than once, because it reads the live
    baseline: a toolkit disabled in the panel is gone from the next step's gate
    and advertisement, the way a revoked grant is (docs/security-model.md), rather
    than from the next turn.
    """

    __slots__ = ("_catalog", "_enabled")

    def __init__(self, catalog: Registry, enabled: Callable[[], Iterable[str]]) -> None:
        self._catalog = catalog
        self._enabled = enabled

    @property
    def catalog(self) -> Registry:
        return self._catalog

    def _present(self, name: str) -> bool:
        toolkit = self._catalog.toolkit_of(name)
        return toolkit is None or toolkit in set(self._enabled())

    def get(self, name: str) -> ToolManifest | None:
        manifest = self._catalog.get(name)
        return manifest if manifest is not None and self._present(name) else None

    def names(self) -> Sequence[str]:
        enabled = set(self._enabled())
        return tuple(
            name
            for name in self._catalog.names()
            if (toolkit := self._catalog.toolkit_of(name)) is None or toolkit in enabled
        )

    def withheld(self, name: str) -> str | None:
        """The toolkit `name` belongs to when that toolkit is not enabled.

        So the gate can say *why* a tool is absent — an operator acts on "the
        Blender toolkit is not enabled", and not on "no manifest".
        """

        toolkit = self._catalog.toolkit_of(name)
        if toolkit is None or toolkit in set(self._enabled()):
            return None
        return toolkit

    def __len__(self) -> int:
        return len(self.names())

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and self.get(name) is not None


def _validate_against_contract(document: dict[str, Any], path: Path, kind: str) -> None:
    """Validate a decoded manifest or toolkit against its shared schema."""

    try:
        from neuman_contracts import tool_manifest, toolkit
    except ImportError:  # pragma: no cover - contracts always present in prod
        _log.warning("contracts package unavailable; manifests not schema-checked")
        return

    from jsonschema import ValidationError

    contract = toolkit if kind == "toolkit" else tool_manifest
    try:
        contract.validate(document)
    except ValidationError as exc:
        raise RegistryError(f"{path}: {kind} violates its schema: {exc.message}") from exc


def _validate_parameters(manifest: ToolManifest, path: Path) -> None:
    """Confirm ``parameters`` is itself a usable JSON Schema (gotchas N4)."""

    if not manifest.parameters:
        # `{}` is explicitly allowed by the contract: a tool that takes no
        # arguments.
        return

    try:
        from jsonschema import Draft202012Validator, SchemaError
    except ImportError:  # pragma: no cover
        return

    try:
        Draft202012Validator.check_schema(manifest.parameters)
    except SchemaError as exc:
        raise RegistryError(
            f"{path}: tool {manifest.name!r} has a `parameters` block that is not a "
            f"valid draft 2020-12 schema: {exc.message}"
        ) from exc


def _read_manifest(path: Path) -> tuple[ToolManifest, str]:
    """Decode, validate and digest one tool manifest."""

    try:
        raw = path.read_bytes()
        document = tomllib.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise RegistryError(f"{path}: cannot read manifest: {exc}") from exc

    _validate_against_contract(document, path, "manifest")
    manifest = ToolManifest.from_contract(document["tool"])

    # The contract cannot express "name equals the directory it lives in", but
    # the client resolves tools by directory, so a mismatch would mean the two
    # installations disagree about what a name refers to (D3).
    if manifest.name != path.parent.name:
        raise RegistryError(
            f"{path}: tool name {manifest.name!r} does not match its directory "
            f"{path.parent.name!r}"
        )
    # Also beyond the schema: two fields compared. A lifetime shorter than the
    # wait would kill every call before the wait it promised.
    if manifest.lifetime_ms < manifest.wait_ms:
        raise RegistryError(f"{path}: tool {manifest.name!r} has lifetime_ms below its wait_ms")

    _validate_parameters(manifest, path)
    return manifest, hashlib.sha256(raw).hexdigest()


def load_registry(directory: str | Path, extensions_dir: str | Path | None = None) -> Registry:
    """Load every manifest and toolkit under `directory`, plus installed extensions.

    ``<directory>/<name>/manifest.toml`` and ``<directory>/toolkits/*.toml`` are
    the release's own. Each directory under `extensions_dir` is an installed
    extension (D150): its manifest and signature are verified, and its tools and
    toolkits join the catalog. One bad extension is skipped and logged; a bad
    built-in still fails the whole registry.
    """

    base = Path(directory)
    if not base.is_dir():
        raise RegistryError(f"registry directory not found: {base}")

    tools: dict[str, ToolManifest] = {}
    digests: dict[str, str] = {}

    for path in sorted(base.glob("*/manifest.toml")):
        manifest, digest = _read_manifest(path)
        if manifest.name in tools:
            raise RegistryError(f"{path}: duplicate tool {manifest.name!r}")
        tools[manifest.name] = manifest
        digests[manifest.name] = digest

    if not tools:
        raise RegistryError(f"no tool manifests under {base}")

    toolkits = _load_toolkits(base / "toolkits", tools, {})
    extensions: dict[str, Extension] = {}
    extension_of_tool: dict[str, str] = {}
    extension_of_toolkit: dict[str, str] = {}

    ext_dir = Path(extensions_dir) if extensions_dir is not None else None
    if ext_dir is not None and ext_dir.is_dir():
        for child in sorted(ext_dir.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            try:
                extension, ext_tools, ext_digests, ext_toolkits = _load_extension_dir(
                    child, tools, toolkits
                )
            except (ExtensionError, RegistryError) as exc:
                # Fail closed for this extension, loudly: the appliance keeps
                # its built-in tools, and an operator reads why the extension
                # was left out rather than seeing its tools silently absent.
                _log.error(
                    "extension skipped",
                    fields={"extension": child.name, "reason": str(exc)},
                )
                continue
            if extension.id in extensions:
                _log.error(
                    "extension skipped",
                    fields={"extension": extension.id, "reason": "duplicate extension id"},
                )
                continue
            tools.update(ext_tools)
            digests.update(ext_digests)
            toolkits.update(ext_toolkits)
            extensions[extension.id] = extension
            for name in ext_tools:
                extension_of_tool[name] = extension.id
            for toolkit_id in ext_toolkits:
                extension_of_toolkit[toolkit_id] = extension.id

    _log.info(
        "tool registry loaded",
        fields={
            "count": len(tools),
            "toolkits": len(toolkits),
            "extensions": len(extensions),
            "directory": str(base),
        },
    )
    return Registry(
        tools,
        toolkits,
        extensions=extensions,
        extension_of_tool=extension_of_tool,
        extension_of_toolkit=extension_of_toolkit,
        manifest_digests=digests,
    )


def _load_extension_dir(
    root: Path,
    built_in_tools: dict[str, ToolManifest],
    built_in_toolkits: dict[str, Toolkit],
) -> tuple[Extension, dict[str, ToolManifest], dict[str, str], dict[str, Toolkit]]:
    """Verify and read one installed extension. Raises if anything in it is wrong."""

    extension = load_extension(root, expected_id=root.name)

    tools: dict[str, ToolManifest] = {}
    digests: dict[str, str] = {}
    for path in sorted((root / "tools").glob("*/manifest.toml")):
        manifest, digest = _read_manifest(path)
        if manifest.kind != "client":
            # An extension adds tools for a person's machine, never code in the
            # server: a server-native tool is the release's own (D13, D150).
            raise RegistryError(
                f"{path}: extension tool {manifest.name!r} must be kind `client`"
            )
        if manifest.name in tools:
            raise RegistryError(f"{path}: duplicate tool {manifest.name!r}")
        if manifest.name in built_in_tools:
            raise RegistryError(
                f"{path}: extension tool {manifest.name!r} shadows a built-in tool"
            )
        tools[manifest.name] = manifest
        digests[manifest.name] = digest

    toolkits = _load_toolkits(root / "toolkits", tools, built_in_toolkits)
    if not toolkits and not tools:
        raise RegistryError(f"{root}: an extension adds no tools or toolkits")
    # A tool in no toolkit would load as "built in" and be present with every
    # toolkit disabled; an extension's tools are enabled only through a toolkit
    # (D101, D150).
    listed = {name for toolkit in toolkits.values() for name in toolkit.tools}
    loose = sorted(set(tools) - listed)
    if loose:
        raise RegistryError(f"{root}: extension tools not in a toolkit: {loose}")

    for toolkit_id, toolkit in toolkits.items():
        if toolkit_id in built_in_toolkits:
            raise RegistryError(
                f"{root / 'toolkits'}: toolkit {toolkit_id!r} shadows a built-in toolkit"
            )
        for name in toolkit.tools:
            if name not in tools:
                raise RegistryError(
                    f"{root / 'toolkits'}: toolkit {toolkit_id!r} names {name!r}, "
                    "which is not one of this extension's tools"
                )

    return extension, tools, digests, toolkits


def _load_toolkits(
    directory: Path,
    tools: dict[str, ToolManifest],
    already: dict[str, Toolkit],
) -> dict[str, Toolkit]:
    """Load every `toolkits/<id>.toml`, failing the registry on any inconsistency.

    Beyond the schema, three cross-file rules: the id is the file's name, every
    tool a toolkit names has a manifest, and no tool is in two toolkits — a tool
    in two would be present while either is enabled, which is neither toolkit's
    statement about it.
    """

    toolkits: dict[str, Toolkit] = {}
    owner: dict[str, str] = {}
    for toolkit in already.values():
        for tool in toolkit.tools:
            owner[tool] = toolkit.id
    for path in sorted(directory.glob("*.toml")):
        try:
            document = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise RegistryError(f"{path}: cannot read toolkit: {exc}") from exc
        _validate_against_contract(document, path, "toolkit")
        toolkit = Toolkit.from_contract(document["toolkit"])
        if toolkit.id != path.stem:
            raise RegistryError(
                f"{path}: toolkit id {toolkit.id!r} does not match its file {path.stem!r}"
            )
        if toolkit.id in already or toolkit.id in toolkits:
            raise RegistryError(f"{path}: duplicate toolkit {toolkit.id!r}")
        for tool in toolkit.tools:
            if tool not in tools:
                raise RegistryError(f"{path}: toolkit names {tool!r}, which has no manifest")
            if tool in owner:
                raise RegistryError(
                    f"{path}: {tool!r} is already in the {owner[tool]!r} toolkit"
                )
            owner[tool] = toolkit.id
        toolkits[toolkit.id] = toolkit
    return toolkits
