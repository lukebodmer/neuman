"""The appliance's readiness, as a checklist instead of six screens.

`neuman-admin status` answers "what is this build". The Overview answers "what
is happening". Neither answers the question a person asks after an install:
*is it working, and what is left*. This composes the facts those surfaces
already hold into checks with a status, a sentence and, where there is one, the
command that changes it:

    ok       verified now
    todo     not configured yet; `fix` names the command
    warn     working, but fragile or incomplete
    error    broken now
    info     a valid choice, or a fact that is not a problem
    cannot   this process cannot see it; `fix` names what can

The vocabulary is shared with `neuman-client doctor` (D136), so the two ends of
one connection describe themselves the same way. The live checks are the ones
this process can answer: the database, the catalog, the runtime hosts, the
connected clients and the listener. The unit, the GPU driver and the host
firewall belong to the host's own tools (`systemctl`, `nvidia-smi`, `ufw`);
saying `cannot` and naming the check is more useful than a guess.

**Read-only.** Nothing here writes, restarts or repairs. A checklist that also
acts is one an operator cannot read without changing the thing they are reading.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ... import __version__
from ...adapters.clients import MIN_CLIENT_RELEASE, MIN_CLIENT_RPC_VERSION
from ...adapters.persistence import AccountStore, AuditStore
from ...adapters.weights import weights_state
from ...decision.harness.presets import local_facts
from ...foundation.db import latest_version, schema_version
from .deps import services_of
from .network import network_report

if TYPE_CHECKING:  # pragma: no cover
    from starlette.requests import Request
    from starlette.responses import Response

__all__ = ["admin_doctor_routes", "doctor_report"]

OK = "ok"
TODO = "todo"
WARN = "warn"
ERROR = "error"
INFO = "info"
CANNOT = "cannot"

# A backup older than this is worth a line, the same week the Overview uses.
_BACKUP_STALE = timedelta(days=7)

# The Ubuntu llama packages install a manifest beside the server's registry. It
# is the only way the live process can describe the engine: the server has
# `PrivateDevices=yes` and cannot run `nvidia-smi` or the binary itself (D30,
# D137). A NixOS appliance has no such manifest; the module's engine is part of
# the store path and has nothing to report here.
_LLAMA_MANIFEST_DIR = Path("/usr/share/neuman")


def admin_doctor_routes() -> list[Any]:
    from starlette.routing import Route

    return [Route("/admin/doctor", _doctor, methods=["GET"])]


def _check(
    ident: str,
    status: str,
    summary: str,
    detail: str = "",
    fix: str = "",
) -> dict[str, str]:
    return {
        "id": ident,
        "status": status,
        "summary": summary,
        "detail": detail,
        "fix": fix,
    }


def _worst(problems: list[dict[str, str]]) -> str:
    if any(problem.get("level") == "error" for problem in problems):
        return ERROR
    if any(problem.get("level") == "warn" for problem in problems):
        return WARN
    return INFO


def _reach_sentence(reach: str) -> str:
    if reach == "loopback":
        return "loopback only"
    if reach == "every-address":
        return "every address on this machine"
    return "one address"


def _urls(network: dict[str, Any]) -> list[str]:
    rows = network.get("urls") or []
    return [str(row.get("url")) for row in rows if row.get("url")]


def _preferred_url(network: dict[str, Any]) -> str:
    for row in network.get("urls") or []:
        if row.get("preferred") and row.get("url"):
            return str(row["url"])
    rows = network.get("urls") or []
    return str(rows[0]["url"]) if rows and rows[0].get("url") else ""


def _install_channel(build: str) -> str:
    if build.startswith("/nix/store/"):
        return "nixos"
    if build.startswith("deb "):
        return (
            "deb-repo"
            if Path("/etc/apt/sources.list.d/neuman.sources").is_file()
            else "deb-file"
        )
    return "unknown"


def _capability(value: Any) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _llama_manifests(directory: Path | None = None) -> list[dict[str, Any]]:
    """The installed llama engines, from the manifests their packages write.

    A malformed or unreadable manifest is carried as an entry with `error`
    rather than raised: the doctor reports, it does not crash (D136).
    """

    directory = directory or _LLAMA_MANIFEST_DIR
    manifests: list[dict[str, Any]] = []
    try:
        paths = sorted(directory.glob("llama-*.json"))
    except OSError:
        return []
    for path in paths:
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            manifests.append({"manifest": str(path), "error": str(error)})
            continue
        if isinstance(parsed, dict):
            parsed["manifest"] = str(path)
            manifests.append(parsed)
        else:
            manifests.append({"manifest": str(path), "error": "not a JSON object"})
    return manifests


def _engine_check(
    manifests: list[dict[str, Any]], gpu: dict[str, Any]
) -> dict[str, str] | None:
    """Which llama.cpp is installed, and whether this machine can run it."""

    if not manifests:
        return None
    if len(manifests) > 1:
        names = ", ".join(
            str(engine.get("package") or engine.get("manifest")) for engine in manifests
        )
        return _check(
            "engine",
            ERROR,
            "more than one llama engine is installed",
            detail=names,
            fix="apt remove one; the variant packages conflict",
        )

    engine = manifests[0]
    if engine.get("error"):
        return _check(
            "engine",
            ERROR,
            "the llama engine manifest is unreadable",
            detail=str(engine.get("error")),
            fix="reinstall the package",
        )

    package = str(engine.get("package") or "llama package")
    variant = str(engine.get("variant") or "unknown")
    upstream = str(engine.get("upstream") or "unknown")
    path = str(engine.get("path") or "")
    if not path or not Path(path).is_file():
        return _check(
            "engine",
            ERROR,
            f"{package} names a missing llama-server",
            detail=path or "its manifest has no path",
            fix="reinstall the package",
        )

    devices = gpu.get("devices") if isinstance(gpu, dict) else None
    devices = devices if isinstance(devices, list) else []

    if variant == "cuda12":
        if not devices:
            reason = (
                str(gpu.get("unavailable_because") or "no GPU sample")
                if isinstance(gpu, dict)
                else "no GPU sample"
            )
            return _check(
                "engine",
                WARN,
                f"{package} is installed but no GPU is sampled",
                detail=reason,
                fix=(
                    "check the NVIDIA driver and `neuman-gpu-sample.timer`; or use "
                    "`neuman-setup --local-models=cpu`"
                ),
            )
        capabilities = [
            capability
            for capability in (_capability(device.get("compute_cap")) for device in devices)
            if capability is not None
        ]
        if not capabilities:
            return _check(
                "engine",
                INFO,
                f"{package} (CUDA 12.8, build {upstream}) is installed; "
                "the GPU's compute capability is not sampled",
                detail=path,
                fix=(
                    "`nvidia-smi --query-gpu=compute_cap` on the host says whether "
                    "this driver reports it"
                ),
            )
        low = [capability for capability in capabilities if capability < 7.0]
        if low:
            return _check(
                "engine",
                WARN,
                f"{package} is installed, but this GPU is compute capability "
                f"{low[0]:g}; the package promises Volta (7.0) and newer",
                detail=path,
                fix=(
                    "use `neuman-setup --local-models=cpu`, or build llama.cpp for "
                    "this card (docs/platforms.md)"
                ),
            )
        return _check(
            "engine",
            OK,
            f"{package} (CUDA 12.8, build {upstream})",
            detail=path,
        )

    if variant == "cpu":
        if devices:
            return _check(
                "engine",
                INFO,
                f"{package} (CPU, build {upstream}) is installed; the GPU is not used",
                detail=path,
                fix=(
                    "`sudo neuman-setup --local-models` chooses the CUDA engine on a "
                    "supported card"
                ),
            )
        return _check(
            "engine",
            OK,
            f"{package} (CPU, build {upstream})",
            detail=path,
        )

    return _check(
        "engine",
        INFO,
        f"{package} is installed with unknown variant '{variant}'",
        detail=path,
    )


def _update_check(build: str) -> dict[str, str]:
    channel = _install_channel(build)
    if channel == "nixos":
        return _check(
            "update",
            INFO,
            "NixOS install — the deployment pins a tag",
            detail="move the flake input and `nixos-rebuild switch` to update",
        )
    if channel == "deb-repo":
        return _check(
            "update",
            INFO,
            "Ubuntu package from the Neuman repository",
            detail="the server is deliberately not taken by unattended upgrades",
        )
    if channel == "deb-file":
        return _check(
            "update",
            WARN,
            "Ubuntu package installed without the Neuman repository",
            detail="this installation does not update itself",
            fix="install the newer `.deb` from the download page",
        )
    return _check("update", INFO, "install channel not recognised")


async def doctor_report(services: Any) -> dict[str, Any]:
    """Every check this live process can make, in the order a person reads them."""

    settings = services.settings
    checks: list[dict[str, str]] = [
        _check(
            "version",
            OK,
            f"{__version__} ({settings.build_id or 'no build id'})",
        )
    ]

    applied = expected = None
    accounts: list[Any] = []
    admins: list[Any] = []
    backups: list[Any] = []
    try:
        async with services.database.connection() as conn:
            applied = await schema_version(conn)
            expected = latest_version()
            store = AccountStore(conn)
            accounts = list(await store.list_all())
            admins = list(await store.members("neuman-admin"))
            backups = list(await AuditStore(conn).search("", action="ops.backup", limit=1))
    except Exception as error:  # noqa: BLE001 - a doctor reports, never raises
        checks.append(
            _check(
                "database",
                ERROR,
                "the database is not answering",
                detail=str(error) or error.__class__.__name__,
                fix="`journalctl -u neuman-server` and `systemctl status postgresql`",
            )
        )
    else:
        if applied != expected:
            checks.append(
                _check(
                    "database",
                    ERROR,
                    f"schema {applied} of {expected}",
                    detail=(
                        "a migration did not apply, or an older backup was restored; "
                        "the server will refuse to run against a schema it does not know"
                    ),
                    fix="restore the backup, or start over; migrations are forward-only",
                )
            )
        else:
            checks.append(_check("database", OK, f"schema {applied}/{expected}"))

        if accounts:
            checks.append(_check("accounts", OK, f"{len(accounts)} account(s)"))
        else:
            checks.append(
                _check(
                    "accounts",
                    TODO,
                    "no accounts yet",
                    fix="neuman-admin bootstrap --name <you>",
                )
            )

        if admins:
            checks.append(_check("administrators", OK, f"{len(admins)} administrator(s)"))
        else:
            checks.append(
                _check(
                    "administrators",
                    TODO,
                    "no administrator",
                    fix="neuman-admin bootstrap --name <you>",
                )
            )

        pending = [
            account.name
            for account in accounts
            if getattr(account, "must_change_password", False)
            and getattr(account, "disabled_at", None) is None
        ]
        if pending:
            checks.append(
                _check(
                    "passwords",
                    WARN,
                    "still using a temporary password: " + ", ".join(pending),
                )
            )

        if not backups:
            checks.append(
                _check(
                    "backup",
                    WARN,
                    "no backup has been made",
                    fix="neuman-admin backup /var/lib/neuman/backups/<date>",
                )
            )
        else:
            last = backups[0].ts
            age = datetime.now(UTC) - last
            if age > _BACKUP_STALE:
                checks.append(
                    _check(
                        "backup",
                        WARN,
                        f"the last backup was {age.days} days ago",
                        fix="neuman-admin backup /var/lib/neuman/backups/<date>",
                    )
                )
            else:
                checks.append(_check("backup", OK, f"last backup {last.date().isoformat()}"))

    network = network_report(services)
    surface = network.get("surface") or {}
    reach = str(surface.get("reach") or "loopback")
    bind = str(surface.get("bind") or settings.bind)
    port = int(surface.get("port") or settings.port)
    urls = _urls(network)
    preferred = _preferred_url(network)

    listen_detail = ""
    if urls:
        listen_detail = "clients should dial: " + (preferred or urls[0])
        if len(urls) > 1:
            listen_detail += "\nother candidates: " + ", ".join(urls[1:])
    shown = bind if bind.startswith("[") or ":" not in bind else f"[{bind}]"
    checks.append(
        _check(
            "listen",
            OK,
            f"{shown}:{port} — {_reach_sentence(reach)}",
            detail=listen_detail,
        )
    )

    if reach == "loopback":
        checks.append(
            _check(
                "network",
                INFO,
                "loopback only; complete for a client on this computer",
                detail=(
                    "to serve other computers: bind `::` or `0.0.0.0`, set a public "
                    "name and a certificate"
                ),
            )
        )
    else:
        checks.append(
            _check(
                "network",
                OK,
                "listening beyond loopback",
                detail="\n".join(urls) if urls else "this process could not list addresses",
            )
        )

    certificate = network.get("certificate")
    tls = bool(surface.get("tls"))
    if tls:
        if not certificate:
            checks.append(
                _check(
                    "tls",
                    ERROR,
                    "TLS is configured, but the certificate could not be read",
                    fix="check NEUMAN_TLS_CERT / services.neuman.tls.certificate",
                )
            )
        elif certificate.get("error"):
            checks.append(
                _check(
                    "tls",
                    ERROR,
                    "TLS is configured, but the certificate could not be read",
                    detail=str(certificate.get("error")),
                )
            )
        else:
            names = ", ".join(certificate.get("names") or []) or "none"
            days = certificate.get("days_left")
            status = OK
            detail = f"names: {names}"
            if isinstance(days, int):
                detail += f"; {days} days left"
                if days < 0:
                    status = ERROR
                elif days <= 30:
                    status = WARN
            checks.append(
                _check(
                    "tls",
                    status,
                    f"TLS on; {certificate.get('subject') or 'certificate'}",
                    detail=detail,
                    fix="renew or replace the certificate" if status != OK else "",
                )
            )
    elif reach == "loopback":
        checks.append(
            _check(
                "tls",
                INFO,
                "no certificate; none is needed for a client on this computer",
            )
        )
    else:
        checks.append(
            _check(
                "tls",
                TODO,
                "no TLS on a listener beyond loopback",
                detail="a client refuses to send a password over plain HTTP to another machine",
                fix=(
                    "services.neuman.tls.selfSigned.names (NixOS), or "
                    "`sudo neuman-setup --self-signed --public-name <name>`"
                ),
            )
        )

    public_name = network.get("public_name")
    if public_name:
        covered = next(
            (
                row.get("certificate")
                for row in network.get("urls") or []
                if row.get("preferred")
            ),
            None,
        )
        if covered is False:
            status = ERROR
            detail = "the certificate does not carry this name"
            fix = "add the name to the certificate's subject alternative names"
        elif tls and covered is None:
            status = ERROR
            detail = "the certificate could not be read, so this cannot be checked"
            fix = "check NEUMAN_TLS_CERT / services.neuman.tls.certificate"
        elif tls:
            status = OK
            detail = "the certificate carries this name"
            fix = ""
        else:
            status = OK
            detail = "no certificate; a remote client will refuse the name"
            fix = ""
        checks.append(
            _check(
                "name",
                status,
                f"clients dial {public_name}",
                detail=detail,
                fix=fix,
            )
        )
    elif reach == "loopback":
        checks.append(
            _check(
                "name",
                INFO,
                "no public name; this computer uses 127.0.0.1",
            )
        )
    else:
        checks.append(
            _check(
                "name",
                TODO,
                "no public name",
                detail="clients must type an address, and it may not be the one the certificate carries",
                fix="services.neuman.publicName / NEUMAN_PUBLIC_NAME / neuman-setup --public-name",
            )
        )

    problems = network.get("problems") or []
    if problems:
        checks.append(
            _check(
                "network-problems",
                _worst(problems),
                str(problems[0].get("text")),
                detail="\n".join(str(problem.get("text")) for problem in problems[1:]),
            )
        )

    if reach == "loopback":
        checks.append(
            _check(
                "firewall",
                INFO,
                "loopback only; no firewall rule is needed for this listener",
            )
        )
    else:
        checks.append(
            _check(
                "firewall",
                CANNOT,
                "the host firewall is not visible from this process",
                fix="sudo ufw status on the package; services.neuman.firewall on NixOS",
            )
        )

    baseline = services.baseline or {}
    models = baseline.get("models") or {}
    providers = baseline.get("providers") or {}
    roles = baseline.get("roles") or {}
    local_uses = [
        (name, model.get("preset")) for name, model in models.items() if "local" in model
    ]

    # The engine is a package fact, not a model fact: it can be installed and
    # idle before anyone adds a model, and its variant has to match the card.
    # The GPU sample is the only device fact this process can read (D30).
    engines = _llama_manifests()
    gpu = services.gpu.gpu() if services.gpu is not None else {}
    engine = _engine_check(engines, gpu)
    if engine is not None:
        checks.append(engine)

    runtime = await services.runtime.status() if services.runtime is not None else None
    if local_uses:
        if runtime is None:
            checks.append(
                _check(
                    "runtime",
                    ERROR,
                    "the runtime host is not answering; no local model can run",
                    fix=(
                        "start `neuman-runtime`, and set NEUMAN_LLAMA_SERVER on the "
                        "Ubuntu package"
                    ),
                )
            )
        elif runtime.get("problem"):
            checks.append(
                _check(
                    "runtime",
                    ERROR,
                    f"the runtime host refused its configuration: {runtime['problem']}",
                )
            )
        else:
            checks.append(_check("runtime", OK, "runtime host answering"))
    else:
        checks.append(
            _check(
                "runtime",
                INFO,
                "no local models configured; "
                + ("the engine is installed and idle" if engines else "hosted providers only"),
            )
        )

    if local_uses:
        devices = gpu.get("devices") if isinstance(gpu, dict) else None
        if devices:
            checks.append(
                _check(
                    "gpu",
                    OK,
                    f"{len(devices)} GPU(s) sampled",
                    detail=", ".join(str(device.get("name") or "GPU") for device in devices),
                )
            )
        else:
            checks.append(
                _check(
                    "gpu",
                    WARN,
                    "no GPU sample; a local model's fit cannot be checked",
                    fix="start `neuman-gpu-sample.timer` (package) or the sampler unit",
                )
            )

        unverified = []
        for name, preset_id in sorted(local_uses, key=lambda item: str(item[0])):
            facts = (
                local_facts(services.presets, preset_id) if isinstance(preset_id, str) else None
            )
            if facts is None:
                continue
            state = weights_state(settings.models_dir, facts["weights"]["files"])["state"]
            if state != "verified":
                unverified.append(f"{name} ({state})")
        if unverified:
            checks.append(
                _check(
                    "weights",
                    ERROR,
                    "weights are not ready: " + ", ".join(unverified),
                    fix="open the model tile and finish or check the download",
                )
            )
        else:
            checks.append(_check("weights", OK, f"{len(local_uses)} local model(s) verified"))

        fetching = await services.fetch.status() if services.fetch is not None else None
        if services.fetch is None:
            checks.append(
                _check(
                    "fetcher",
                    WARN,
                    "the weights fetcher is not answering",
                    fix="start `neuman-fetch`",
                )
            )
        elif fetching and any(job.get("state") == "failed" for job in fetching.values()):
            checks.append(
                _check(
                    "fetcher",
                    WARN,
                    "a model download failed",
                    fix="open the model tile; the fetcher resumes from its `.part` file",
                )
            )
        else:
            checks.append(_check("fetcher", OK, "weights fetcher answering"))

    if models:
        checks.append(
            _check(
                "models",
                OK,
                f"{len(models)} model(s), {len(local_uses)} local",
            )
        )
    else:
        checks.append(
            _check(
                "models",
                TODO,
                "no models configured",
                fix="Models in the administration page: add a provider or a local model",
            )
        )

    if providers:
        missing = []
        for name, provider in sorted(providers.items()):
            key = provider.get("api_key_file")
            if provider.get("preset") is not None and key and not Path(key).is_file():
                missing.append(name)
        if missing:
            checks.append(
                _check(
                    "providers",
                    ERROR,
                    "provider keys missing: " + ", ".join(missing),
                    fix="open the provider tile and paste the key again",
                )
            )
        else:
            checks.append(_check("providers", OK, f"{len(providers)} provider(s)"))
    elif not local_uses:
        checks.append(
            _check(
                "providers",
                TODO,
                "no provider and no local model",
                fix="add one in the Models section of the administration page",
            )
        )

    if roles:
        checks.append(_check("roles", OK, f"{len(roles)} role(s)"))
    else:
        checks.append(
            _check(
                "roles",
                TODO,
                "no roles",
                fix="Roles in the administration page: create one and grant it tools and models",
            )
        )

    connected = list(services.execution.connected_clients())
    if connected:
        names = []
        old = []
        for client in connected:
            who = str(client.get("account") or "?")
            machine = client.get("machine")
            if machine:
                who += f"@{machine}"
            name = str(client.get("release") or "unknown")
            rpc = client.get("rpc")
            if isinstance(rpc, int):
                name += f", shape {rpc}"
            names.append(f"{who} ({name})")
            if isinstance(rpc, int) and rpc < MIN_CLIENT_RPC_VERSION:
                old.append(who)
        status = WARN if old else OK
        checks.append(
            _check(
                "clients",
                status,
                f"{len(connected)} connected: " + ", ".join(names),
                detail=("below the floor: " + ", ".join(old) if old else ""),
                fix=(
                    "update the client on those computers; the appliance accepts "
                    f"clients from {MIN_CLIENT_RELEASE}"
                    if old
                    else ""
                ),
            )
        )
    else:
        login_url = preferred or f"https://127.0.0.1:{port}"
        checks.append(
            _check(
                "clients",
                TODO,
                "no computer has connected",
                fix=f"neuman-client login --server {login_url} --user <account>",
            )
        )

    if reach == "loopback":
        checks.append(
            _check(
                "reachability",
                INFO,
                "loopback only; another computer cannot reach this listener",
            )
        )
    else:
        checks.append(
            _check(
                "reachability",
                CANNOT,
                "whether a client on another network can reach this address",
                detail=(
                    "this process can only see its own host; DNS, NAT and the client's "
                    "firewall are on the path"
                ),
                fix="neuman-client doctor --server <url> from that computer",
            )
        )

    checks.append(_update_check(settings.build_id))

    return {
        "product": "neuman",
        "role": "server",
        "release": __version__,
        "host": network.get("hostname") or "",
        "checks": checks,
    }


async def _doctor(request: Request) -> Response:
    from starlette.responses import JSONResponse

    return JSONResponse(await doctor_report(services_of(request)))
