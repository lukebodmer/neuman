# Working in this repository

Neuman is a self-hosted appliance that gives an organisation an AI agent with
real filesystem and shell capability, confined so it can never reach further
than the human it acts for. `README.md` is the front door; `docs/security-model.md`
states the security model and what enforces it.

## The rule that overrides tidiness: this is released

`0.1.0` is the first release, and `0.2.0` is the first under one version for
every part (D135). Behaviour that shipped is a promise, so the freedom that the
pre-release rule gave — delete it and rewrite the callers — ends at the shipped
surface:

- **The schema is frozen (D103).** `0001_initial.sql` is the initial schema and
  is never edited. A change is the next numbered file in `migrations/`, applied
  in name order, one transaction each, recorded with its SHA-256. An applied file
  that changes describes a database whose schema is not the one in git, and the
  way out is a restore from backup (`docs/setup.md`), never an edit. The cost: a
  schema change now needs a migration and an upgrade path where it used to need
  an edit, and a mistake in an applied file is no longer correctable in place.
- **A published contract changes by version, not by edit.** `contracts/` is
  generated from the schemas and both halves ship it, so a shape that shipped
  keeps working or the contract gains a version — every dispatch frame already
  carries `rpc_version` for exactly this. The cost: two shapes to carry while
  one is deprecated.
- **A release is one version, one tag, every artifact (D135).** `main` is the
  development line; a release is cut from a tag with `docs/releases/README.md`,
  and no platform creates its own release. The cost: publishing is two
  deliberate steps — a tag, then a publish — rather than a build's side effect.
- **"Starting over" is recovery, not upgrade.** `docs/setup.md` keeps it,
  because a wipe is sometimes the honest answer, but it is no longer how an
  appliance reaches a new schema.
- **The tree still reads as if it were written this way.** Dead code, an unused
  import, a helper kept "just in case", a comment explaining a design that is no
  longer in the code — wrong before the release, wrong after it. What changed is
  that a *behaviour* someone can depend on is no longer free to break. A removed
  mechanism may be named only in `docs/gotchas.md`, as the record of why it
  failed.
- **Tests are not exempt.** A test whose fixture describes a removed feature is
  cruft; rewrite it against the current design or delete it. Do not keep a test
  green by asserting the absence of something that no longer exists.
- **A breaking change argues first.** Amend the decision it contradicts, or add
  the one it makes (D-numbers), rather than quietly overturning it.

The bar is: a maintainer reading the tree finds a coherent design with no
archaeology except where the archaeology is the point, and can tell which
behaviour is promised from which is merely current.

## Documentation is part of the code

The docs carry the reasoning, and each has a job:

- **`docs/security-model.md`** — the security model, what enforces each part of it, and
  where its boundaries are, including the threat model. Claims in the table are
  load-bearing; if a change makes one false, fix the claim or the change, and add
  a footnote for any exception.
- **`docs/networking.md`** — every socket, port, tunnel and outbound path, and
  what enforces each. Update it when a link is added, moved, or its protection
  changes.
- **`docs/decisions.md`** — why the system is built this way rather than
  another way (D-numbers). A change that contradicts a decision must argue with
  its reasoning and amend it, not quietly ignore it. Add an entry when a design
  choice is made that a future reader would otherwise rediscover.
- **`docs/gotchas.md`** — every way this has actually failed, with the fix
  (N-numbers). This is the *only* place a removed mechanism may be named, and
  only when the failure it caused still informs the current design. Entries that
  no longer teach anything should be deleted.

When you change behaviour, update the docs it touches or say why one does not
apply. Stale documentation is a bug: it is how a proven property gets silently
dropped.

## Conventions

- **Python**: `ruff` lints and formats every part (line length 96). Generated
  contract code is excluded. Docs are lowercase-hyphenated filenames under
  `docs/`; no prose outside them is normative.
- **Nix**: `nixfmt`. The appliance is NixOS; there are no imperative installs.
- **Contracts**: schemas are the source, `contracts/gen/` is output. Run
  `python3 -m codegen generate` after editing a schema, then
  `python3 -m codegen generate --check` and `python3 -m codegen validate`.
- **Comments** explain *why*, and cite the decision/gotcha that constrains the
  choice. A comment that restates the code is noise; a comment that justifies an
  unusual choice is the point.
- **A restriction names its cost.** A comment justifying a restriction also says
  what it costs the person using Neuman. Stating only the reason makes a
  tradeoff read as a pure gain, and a reader can no longer tell a deliberate
  trade from an unexamined default.

## Checking a change

```bash
# server tests
( cd neuman-server && python3 -m pytest tests -q )

# mechanical style, and the contract triad
nix build .#checks.x86_64-linux.python-lint \
          .#checks.x86_64-linux.nix-lint

# the parts
nix build .#neuman-server .#neuman-admin .#neuman-client .#neuman-tools .#neuman-registry

# packaging input paths (fast; also part of server-test)
python3 deploy/ubuntu/check-inputs.py
```

`nix flake check` runs the whole matrix including the VM tests; it is slow and
worth it before a commit that touches policy, the harness, or the module.

**The Ubuntu and macOS packages are outside `nix flake check`.** A green flake
check can still push a tree whose `.deb` build copies a path that was moved,
renamed, or deleted; the separate CI `ubuntu-package` job is where that used to
surface (N233). Before pushing a commit that touches `tools/`, `extensions/`,
`neuman-client/web/`, `neuman-client/packaging/`, or `deploy/`, run
`python3 deploy/ubuntu/check-inputs.py` (the server suite runs it too), and on a
machine with `nfpm` and PyPI access run both Ubuntu builds:

```bash
OUT=/tmp/neuman-deb DEB_REVISION=1 deploy/ubuntu/build.sh
OUT=/tmp/neuman-client-deb deploy/ubuntu/build-client.sh
```

New or moved tracked files also need `git add` before `nix build` sees them
(N165).

The environment is `nix develop`; this repository has no direnv. The CLI tools
above come from it, so run them there rather than against whatever `python3` the
shell happens to have.

## What this file is for

This is the standing instruction set for anyone — human or agent — editing the
repository, and it survives a release rather than expiring at one: at `0.1.0`
the cleanliness rule became the compatibility rule, and every other section was
already true of both.
