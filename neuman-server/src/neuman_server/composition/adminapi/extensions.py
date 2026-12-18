"""Installing and removing signed extensions on the server (D150).

An extension is installed on the server so the server can read its manifests,
gate its tools and offer it in the catalog. It is not run here and its bytes
are never sent to a client: a client installs the same bundle from the
publisher's own address or a local file and verifies it itself.

The operator's installation is a trust decision. The bundle's signature is
always checked; the signing key must be one this server's own trust list holds
(its pinned deployment key or a key an earlier installation with a matching
fingerprint was allowed to add). An untrusted key is answered with a refusal
carrying its fingerprint and public key, and repeating the install with that
fingerprint is the operator's consent.
"""

from __future__ import annotations

import base64
import binascii
import os
import shutil
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ...adapters.extensions import (
    MAX_ARCHIVE_BYTES,
    Extension,
    ExtensionError,
    add_trusted_key,
    extract_bundle,
    fingerprint,
    load_extension,
    read_trusted_keys,
    remove_tree,
    replace_install,
    write_bundle,
)
from ...adapters.persistence import AuditStore
from ...adapters.registry import RegistryError, load_registry
from ...decision.audit import chain
from ...decision.identity.authz import Denied, require_admin
from .deps import admin_actor, connection, services_of

if TYPE_CHECKING:  # pragma: no cover
    from starlette.requests import Request
    from starlette.responses import Response

__all__ = ["admin_extension_routes"]


def admin_extension_routes() -> list[Any]:
    from starlette.routing import Route

    return [
        Route("/admin/extensions", _extensions, methods=["GET"]),
        Route("/admin/extensions", _install, methods=["POST"]),
        Route("/admin/extensions/{extension}", _remove, methods=["DELETE"]),
    ]


class _Refused(Exception):
    def __init__(self, status: int, error: str, detail: str, **extra: Any) -> None:
        super().__init__(detail)
        self.status = status
        self.error = error
        self.detail = detail
        self.extra = extra


def _error(refused: _Refused) -> Response:
    from starlette.responses import JSONResponse

    return JSONResponse(
        {"error": refused.error, "detail": refused.detail, **refused.extra},
        status_code=refused.status,
    )


async def _require_admin(request: Request) -> str:
    services = services_of(request)
    actor = admin_actor(request)
    try:
        await require_admin(actor, directory=services.directory, policy=services.admin_policy)
    except Denied as exc:
        raise _Refused(403, "forbidden", str(exc)) from exc
    return actor


def _reload(services: Any) -> None:
    """Rebuild the installed registry after an install or removal."""

    catalog = load_registry(services.settings.registry_dir, services.settings.extensions_dir)
    services.registry = catalog.installed(
        lambda: (services.baseline or {}).get("toolkits") or ()
    )


def _trusted_keys(services: Any) -> dict[str, str]:
    trusted = read_trusted_keys(services.settings.extension_keys_path)
    pinned = services.settings.extension_public_key
    if pinned:
        trusted[fingerprint(pinned)] = pinned
    return trusted


def _extension_metadata(
    extension: Extension, catalog: Any, enabled: set[str]
) -> dict[str, Any]:
    data = extension.to_json()
    data["toolkits"] = [
        toolkit.id
        for toolkit in catalog.toolkits()
        if catalog.extension_of_toolkit(toolkit.id) == extension.id
    ]
    data["tools"] = [
        name for name in catalog.names() if catalog.extension_of_tool(name) == extension.id
    ]
    data["enabled_toolkits"] = [tid for tid in data["toolkits"] if tid in enabled]
    return data


def _extension_json(extension: Extension, services: Any) -> dict[str, Any]:
    catalog = services.registry.catalog
    enabled = set((services.baseline or {}).get("toolkits") or [])
    return _extension_metadata(extension, catalog, enabled)


def _catalog_registry(services: Any) -> Any:
    """The release's available extension bundles as a registry, or None.

    The catalog directory has the same layout as the installed directory, so
    `load_registry` verifies each bundle the same way and skips a broken one.
    """

    catalog_dir = services.settings.extension_catalog_dir
    if not catalog_dir.is_dir():
        return None
    try:
        return load_registry(services.settings.registry_dir, catalog_dir)
    except RegistryError as exc:
        raise _Refused(500, "registry_error", f"extension catalog unusable: {exc}") from exc


def _available_extensions(services: Any) -> list[dict[str, Any]]:
    catalog = _catalog_registry(services)
    if catalog is None:
        return []
    installed = {extension.id for extension in services.registry.catalog.extensions()}
    return [
        _extension_metadata(extension, catalog, set())
        for extension in catalog.extensions()
        if extension.id not in installed
    ]


def _catalog_extension(services: Any, extension_id: Any) -> Extension:
    if (
        not isinstance(extension_id, str)
        or not extension_id
        or "/" in extension_id
        or "\\" in extension_id
        or extension_id in (".", "..")
    ):
        raise _Refused(400, "invalid_request", "`catalog` must be an extension id")
    catalog = _catalog_registry(services)
    extension = catalog.extension(extension_id) if catalog is not None else None
    if extension is None:
        raise _Refused(
            404,
            "unknown_extension",
            f"`{extension_id}` is not in this appliance's extension catalog",
        )
    return extension


async def _extensions(request: Request) -> Response:
    from starlette.responses import JSONResponse

    services = services_of(request)
    try:
        await _require_admin(request)
        installed = [
            _extension_json(extension, services)
            for extension in services.registry.catalog.extensions()
        ]
        available = _available_extensions(services)
    except _Refused as refused:
        return _error(refused)
    return JSONResponse({"extensions": installed, "available": available})


def _decode_files(body: Any) -> dict[str, bytes]:
    files = body.get("files") if isinstance(body, dict) else None
    if not isinstance(files, dict) or not files:
        raise _Refused(400, "invalid_request", "`files` must be a non-empty object")
    decoded: dict[str, bytes] = {}
    for relative, encoded in files.items():
        if not isinstance(relative, str) or not isinstance(encoded, str):
            raise _Refused(400, "invalid_request", "each file is a path and base64 content")
        try:
            decoded[relative] = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise _Refused(400, "invalid_request", f"{relative}: not base64") from exc
    return decoded


def _decode_archive(encoded: Any) -> bytes:
    if not isinstance(encoded, str) or not encoded:
        raise _Refused(400, "invalid_request", "`archive` must be a base64 string")
    try:
        archive = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise _Refused(400, "invalid_request", "`archive`: not base64") from exc
    if len(archive) > MAX_ARCHIVE_BYTES:
        raise _Refused(400, "invalid_extension", "the archive is larger than the size limit")
    return archive


def _staged_exists(
    registry_dir: Path,
    extensions_dir: Path,
    target: Path,
    extension_id: str,
) -> None:
    """Raise RegistryError if installing `target` as `extension_id` would collide.

    Builds a throwaway extensions root that symlinks every other installed
    extension and the candidate, and loads the whole catalog from it — the same
    checks startup makes, rather than a second implementation of them.
    """

    with tempfile.TemporaryDirectory(prefix="neuman-extension-check-") as temporary:
        stage = Path(temporary)
        for child in extensions_dir.iterdir():
            if not child.is_dir() or child.name.startswith(".") or child.name == extension_id:
                continue
            os.symlink(child, stage / child.name, target_is_directory=True)
        os.symlink(target, stage / extension_id, target_is_directory=True)
        load_registry(registry_dir, stage)


async def _install(request: Request) -> Response:
    from starlette.responses import JSONResponse

    services = services_of(request)
    try:
        actor = await _require_admin(request)
        try:
            body = await request.json()
        except ValueError as exc:
            raise _Refused(400, "invalid_request", "the body is not JSON") from exc
        if not isinstance(body, dict):
            raise _Refused(400, "invalid_request", "the body is an object")
        files = body.get("files")
        archive = body.get("archive")
        catalog_id = body.get("catalog")
        # The admin CLI sends a file map, the page's upload sends the signed
        # archive as one base64 blob, and the release catalog names a bundle
        # shipped with this appliance. Exactly one source, so a body naming
        # two cannot silently install whichever the server checked first.
        if (files is not None) + (archive is not None) + (catalog_id is not None) != 1:
            raise _Refused(
                400, "invalid_request", "send one of `catalog`, `archive` or `files`"
            )
        trust = body.get("trust")
        if trust is not None and not isinstance(trust, str):
            raise _Refused(400, "invalid_request", "`trust` must be a key fingerprint or null")
        archive_bytes = _decode_archive(archive) if archive is not None else None
        decoded_files = _decode_files(body) if files is not None else None
        catalog_extension = (
            _catalog_extension(services, catalog_id) if catalog_id is not None else None
        )

        extensions_dir = services.settings.extensions_dir
        extensions_dir.mkdir(mode=0o750, parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=".install-", dir=extensions_dir))
        try:
            try:
                if catalog_extension is not None:
                    source_root = temporary / catalog_extension.id
                    shutil.copytree(catalog_extension.path, source_root, symlinks=True)
                    extension = load_extension(source_root, expected_id=catalog_extension.id)
                elif archive_bytes is not None:
                    source_root = extract_bundle(temporary, archive_bytes)
                    extension = load_extension(source_root)
                else:
                    write_bundle(temporary, decoded_files)
                    source_root = temporary
                    extension = load_extension(source_root)
            except (ExtensionError, OSError) as exc:
                raise _Refused(400, "invalid_extension", str(exc)) from exc

            trusted = _trusted_keys(services)
            newly_trusted = extension.fingerprint not in trusted
            if catalog_extension is not None:
                # The catalog is read-only release content, signed and shipped
                # by the appliance like the built-in tools; choosing Install on
                # it is the release trust decision, not a new key prompt.
                if trust is not None and trust != extension.fingerprint:
                    raise _Refused(
                        400,
                        "trust_mismatch",
                        "the named fingerprint is not the key that signed this bundle",
                    )
            elif newly_trusted:
                if trust != extension.fingerprint:
                    raise _Refused(
                        409,
                        "untrusted_key",
                        "the bundle is signed by a key this server does not trust; "
                        "install again naming its fingerprint to trust it",
                        fingerprint=extension.fingerprint,
                        public_key=extension.public_key,
                        publisher=extension.publisher,
                        extension=extension.to_json(),
                    )
            elif trust is not None and trust != extension.fingerprint:
                raise _Refused(
                    400,
                    "trust_mismatch",
                    "the named fingerprint is not the key that signed this bundle",
                )

            target = extensions_dir / extension.id
            try:
                _staged_exists(
                    services.settings.registry_dir, extensions_dir, source_root, target.name
                )
            except RegistryError as exc:
                raise _Refused(400, "invalid_extension", str(exc)) from exc

            try:
                replace_install(source_root, target)
            except OSError as exc:
                raise _Refused(
                    500, "install_failed", f"cannot store the extension: {exc}"
                ) from exc
            if newly_trusted:
                add_trusted_key(services.settings.extension_keys_path, extension.public_key)
        finally:
            remove_tree(temporary)

        try:
            _reload(services)
        except RegistryError as exc:  # pragma: no cover - staged check should catch this
            raise _Refused(500, "registry_error", str(exc)) from exc

        installed = services.registry.catalog.extension(extension.id) or extension
        async with connection(request) as conn:
            await chain.append(
                AuditStore(conn),
                actor=actor,
                action="extension.installed",
                payload={
                    "extension": installed.id,
                    "version": installed.version,
                    "digest": installed.digest,
                    "fingerprint": installed.fingerprint,
                },
                mirror=services.settings.audit_mirror_path,
            )
    except _Refused as refused:
        return _error(refused)

    return JSONResponse({"extension": _extension_json(installed, services)})


async def _remove(request: Request) -> Response:
    from starlette.responses import JSONResponse

    services = services_of(request)
    try:
        actor = await _require_admin(request)
        extension_id = request.path_params["extension"]
        extension = services.registry.catalog.extension(extension_id)
        if extension is None:
            raise _Refused(
                404, "unknown_extension", f"no extension `{extension_id}` is installed"
            )
        catalog = services.registry.catalog
        toolkits = [
            toolkit.id
            for toolkit in catalog.toolkits()
            if catalog.extension_of_toolkit(toolkit.id) == extension_id
        ]
        enabled = set((services.baseline or {}).get("toolkits") or [])
        still_on = sorted(tid for tid in toolkits if tid in enabled)
        if still_on:
            raise _Refused(
                409,
                "toolkit_enabled",
                f"disable {still_on!r} on the Tools page before removing the extension",
            )

        target = services.settings.extensions_dir / extension_id
        waste = services.settings.extensions_dir / f".remove-{extension_id}-{os.getpid()}"
        if waste.exists():
            remove_tree(waste)
        os.rename(target, waste)
        try:
            _reload(services)
        except RegistryError as exc:
            os.rename(waste, target)
            raise _Refused(500, "registry_error", str(exc)) from exc
        remove_tree(waste)

        async with connection(request) as conn:
            await chain.append(
                AuditStore(conn),
                actor=actor,
                action="extension.removed",
                payload={
                    "extension": extension.id,
                    "version": extension.version,
                    "digest": extension.digest,
                    "fingerprint": extension.fingerprint,
                },
                mirror=services.settings.audit_mirror_path,
            )
    except _Refused as refused:
        return _error(refused)

    return JSONResponse({"extension": extension_id, "removed": True})
