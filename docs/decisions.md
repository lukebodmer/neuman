# Decisions, and the ground they rest on

Why Neuman is built this way rather than another way: the design principles
every decision is argued from, the decisions the code cites by number, and the
platform facts those decisions assume.

`docs/manifesto.md` says what Neuman believes. `docs/security-model.md` states
the security model and what enforces it. `docs/gotchas.md` records every way
this has been observed to fail.

Nothing here is a plan. Each entry is a decision already taken, with the
reasoning that made it, so a change that contradicts one has to argue with the
reasoning rather than rediscover it.

## Design principles

The manifesto's laws, made precise enough to decide a design question with.

1. **Linux is the foundation.** Use its users, groups, modes, units and
   conventions rather than reinventing them.
2. **The agent runs as the human it acts for, and does nothing the human has
   not approved.** Tools run on the person's own machine, under their own
   account; the appliance decides and never reaches into anyone's files.
3. **Consent enforces action, not the model.** A model asked to behave well
   behaves well until it is confused, convinced, or simply wrong.
4. **Reach and tools are scoped per person, and precisely.**
5. **Reach is generous, and anything irreversible stops for a verdict.**
   Because the agent runs as the person, wider reach exposes nothing they could
   not already reach. Grant what the work needs, and never restrict without
   naming what is lost.
6. **Security and usefulness are both requirements.** A deployment that leaks
   is a failure, and so is one nobody can get work done in.
7. **Neuman knows what it is and what it may reach, and nothing beyond.** What
   it is told must be true: a prompt claiming reach that policy denies costs a
   turn and the model's trust in its own instructions.
8. **Secrets are paths, never values.**
9. **The record is the product, not a diagnostic.** It is what lets someone who
   was not there check the claim, which is why an unrecorded action is a worse
   defect than a crash.
10. **Reasoning, tool calls, sessions and logs are preserved in full**, and
    history is derived from that record rather than held alongside it.
11. **Admin is a group in Neuman's own account store, `neuman-admin`.** It lets
    a person read the whole record, across accounts; everyone else reads their
    own, and an admin reading someone else's is itself recorded.
12. **The configuration is a document.** An operator can export it, review it
    and keep it in git.
13. **Prefer the smaller design.** The privilege the obvious implementation
    wants is usually privilege the feature does not need.
14. **Absence of failure is not evidence.** A check must be seen failing before
    its passing means anything.
15. **Built for organisations that have never met its authors.** A default that
    only suits the person who wrote it is a defect.
16. **Models are not interchangeable.** Each has its own window, limits and
    needs. A capability is stated per model, as a reviewed fact, because a claim
    about a model is only falsified by spending a turn on it.

## Decisions

Final until explicitly reversed here, with a new entry.

- **D1 — Tier split.** Parts as in §2. The decision core and the model
  gateway are the server; the executor, the browser host and the UI are the
  client, on the acting human's own machine. The server has no privileged
  component. Retrieval/search indexes are derived data: rebuildable, excluded
  from backups, and out of the core.
- **D2 — Contracts are data.** `contracts/` holds schemas, codegen, and
  fixtures only. Both the server and the client validate against the same
  schema; no hardcoded mirror lists in either.
- **D3 — The client's tool knowledge is local and immutable.** The client
  loads tool manifests from its own installation at startup, never from
  anything the server supplies at dispatch time — a dispatch carries a name,
  and the client resolves it, so a compromised server cannot turn the client
  into a general program runner. Server and client hold two installations of
  one contract; CI proves the sets match.
  *Held by D101:* a tool package enabled on the server chooses among tools
  every client already ships; it never sends one.
- **D5 — Every dispatchable name is a manifest.** The model can only ever
  call a tool that has one. A generic-binary dispatch path in the effect
  plane, if retained at all, is an internal mechanism, never advertised.
- **D7 — Layering is a checked rule.** Inside `neuman-server`:
  `foundation` imports nothing internal; `decision` imports only
  `foundation` and declares ports; `adapters` implement those ports and
  import `decision` and `foundation`; `composition` imports everything
  and wires. Enforced by an import linter in CI, not by review.
- **D8 — Audit is a core concern.** Governance events are emitted by core
  operations, never by transport surfaces; a surface cannot bypass the
  audit chain. Search and retention are core requirements, not
  follow-ups: an indexed, rebuildable derived view over the chain, and a
  retention policy.
- **D9 — Two surfaces, one core.** Admin operates through a local admin
  API (Unix socket, peer credentials). The HTTP API and the admin socket
  API are both thin adapters over the same core operations — no
  duplicated admin logic.
- **D10 — The log record is a contract, not a format string.** Records are
  checked against `contracts/schemas/log-record.schema.json`, with golden
  fixtures beside it, so a field is named once. The decision core emits it; the
  client's daemon logs in its own words to the user's own journal and is
  deliberately not held to it. Semantic equivalence, where there is more than
  one emitter, is the standard — never byte-for-byte.
- **D11 — The client is a separate derivation.** The client's package carries
  the UI and the tools, and the client serves the UI itself; the untrusted
  surface never enters the TCB build graph, and the core serves no static files.
- **D12 — The harness assumes an inbox.** The loop is built around a
  steering/approval inbox from day one: decisions (approvals, interrupts)
  arrive as messages; the default is fail-closed. Retrofitting
  concurrency later is the expensive direction.
- **D13 — Manifest kinds:** `client` (run on the acting human's machine by
  the client) and `server-native` (intercepted by the core before any
  dispatch, e.g. querying one's own sessions). The kind must be true of where
  the tool actually executes; there is no third place (SPEC section 2).
- **D14 — Notifications, not polls.** Wherever state crosses a process
  boundary, the receiver is notified (file watch or signal), never a
  polling loop.
- **D15 — Fail fast on silent stalls.** A dispatch that never reports
  `started` within a few seconds is an error, independent of the tool
  timeout.
- **D16 — Neuman owns accounts.** The host account stopped being the executor
  when tools moved to the client (D55), and the deployments this product is
  for — an individual, a family, a small company — have no directory to
  observe. An account is a row: a name, an argon2id hash, a disabled flag and
  a set of Neuman groups. The host keeps exactly one identity job: the local
  operator who can open the admin socket. Grants are keyed to Neuman groups,
  and policy for a name with no row is inert.
- **D17 — Account state fails closed.** The row is re-read on every request and
  every policy step. A disabled account, or a deleted one, invalidates live
  sessions and loses its groups on the next request; there is no name→uid
  binding to drift because there is no host uid in the identity.
- **D18 — Postgres-only storage for the decision core.** The appliance
  runs its own cluster; the core connects as the `neuman` role with peer
  authentication over the local Unix socket, through a pool owned by
  `foundation`. Decision code never writes SQL — it goes through
  repository interfaces, which exist for testability, not to promise a
  second engine. The audit JSONL mirror on disk remains the durable
  tamper-evident artifact. The decision core's database is the *only*
  database on the appliance; the other stores are files by design — the
  policy overlay must survive a wiped database (it is the runtime-authoring
  surface), the audit mirror is the integrity anchor, and a provider's key is
  a file so that no row, dump or backup carries one (D77). Nothing else
  migrates into Postgres without a decision reversing this entry.
- **D19 — Scaling model.** An appliance is the complete, independent TCB for
  one organisation: its own database, policy, audit chain, model catalog and
  admin. Organizations scale by running one appliance each rather than by
  sharding one. Per appliance, target a few thousand accounts and hundreds of
  concurrent sessions; the process model (async harness, per D12) and the
  database must never be the reason to split. Cross-appliance aggregation, if
  ever needed, is derived data above the appliances and never a reason to
  widen one appliance's claim.
- **D20 — Neuman owns the model gateway.** No LiteLLM or any proxy
  framework. The gateway adapter is a thin OpenAI-compatible client, and
  keys, budgets, the model catalog, and usage accounting are Neuman's own
  tables in our own database, enforced by our own code. Multi-provider
  routing is configuration (endpoints + models), not a bundled service.
  One heavyweight runtime dependency and its operational fragility are
  gone; nothing crosses a part boundary that we don't own.
- **D22 — Style is enforced, not preferred.** `ruff` lints and formats
  every Python part (per-part config; generated code excluded), and the
  checks run in `nix flake check` alongside the contracts triad — the
  same mechanical-enforcement rule as the layering (D7), applied to
  style. Formatting churn is paid once, per file, at birth.
- **D23 — Prompt injection cannot escalate; it can only act in-reach.**
  The agent's whole purpose is reading files other people wrote, so
  injected instructions are a *routine input*, not an anomaly. Containment
  is structural, not textual: an injected instruction can at most cause the
  model to propose a tool call, and every proposed call is re-gated against
  the acting user's **live** policy. What injection can still do is in-reach
  damage — the user's own files with the user's own rights — and approval is
  the control that answers it: `mutating` stops for a human under the default
  `safe`, and `critical` stops even under `yolo`. The old second bound — the
  kernel refusing a path outside a profile — went with the sandbox. The
  declared-surface check replaces it for the structured tools and does not
  cover `shell` or `python`. The delimiters and the system-prompt warning
  (`decision/harness/prompt.py`) reduce the rate; they are not the boundary
  and must never be described as one.
- **D24 — The layering check is ours, not a dependency.** `import-linter`
  is not in nixpkgs, so the D7 contracts are enforced by an AST walk in
  `neuman-server/tests/test_layering.py`: layers point inward, decision
  imports no transport, decision domains stay independent, nothing imports
  composition. Each intended coupling is *named* in that file with its
  reason rather than waived. Same reasoning as the hand-written schema
  emitter: when the rule is specific, a purpose-built check is
  shorter than the configuration to make a general tool express it.

- **D25 — `mutating` is per-tool today, and that is a known approximation.**
  The approval flags are properties of a *tool*, but for a general tool they
  are properties of a *call*: `shell` running `ls` mutates nothing and `shell`
  running `tee` does, and one manifest cannot say both. Writing the first real
  tool set (`tools/`) made this concrete rather than theoretical. Until it is
  fixed, every such tool declares the **fail-closed** value — `shell` is
  `mutating = true`, so it asks under the default `auto_accept = "safe"` — on
  the reasoning that over-prompting is an annoyance while under-prompting
  silently skips consent for the whole class of in-reach damage D23 names as
  the residual risk. The eventual fix is per-call classification: a predicate
  over the parsed arguments, evaluated at gate time beside `needs ⊆ reach`, so
  `ls` and `rm -rf` are different decisions. It needs a `tool-manifest` schema
  field and must be designed against a real dispatch — a predicate language
  written before there is a caller to observe would be guessing at what it can
  see. Deliberately not fixed now; deliberately recorded so the
  approximation is not mistaken for the design.
- **D26 — The runner stream is gap-checked; byte counts are advisory.** Two
  questions the wire contract left open, settled before M2 so the Rust has one
  answer to implement rather than two to reconcile. **`sequence` stays
  required on every streamed message and the reader enforces it**: a gap is the
  only way to distinguish a dropped chunk from a chunk never sent, and the
  difference is truncated output presented to a model as complete — so a gap
  fails the dispatch rather than degrading it. Requiring a field no reader
  checked would have been ceremony; the check landed with the decision.
  **`bytes_out`/`bytes_err` become optional**, because the reader counts what
  it actually received and a second count can only confirm or contradict it;
  they stay in the schema as a diagnostic. The related profile invariant —
  every `write` path also appearing in `read` — is *not* expressible as data
  (a subset relation over two instance arrays needs an `if`, which boundary
  rule 4 forbids in `contracts/`), so it is stated in the schema's description
  and enforced on both sides: the server asserts it where it builds the
  profile, and the runner must re-check on receipt and refuse rather than
  silently add the missing read.

- **D28 — Vision is a tool, and the harness lifts its output into the request.**
  A model that accepts images cannot be *given* one through the tool channel:
  a tool returns text, and the runner decodes its stdout as UTF-8, so raw bytes
  arrive mangled. Three designs were possible — a flag on `fs_read`, a
  multimodal content path through the whole harness, or a dedicated tool whose
  output the harness intercepts. The third is what exists.
  `fs_image` returns `media_type base64data` on one line. The harness recognises
  any tool whose manifest declares `returns_image` — `fs_image` and `blender_view`
  today (D100) — rather than one name, stores the bytes once in the
  content-addressed image table (`session_images`), records the hash and the
  source path (none, for a live viewport) in an `image` field on the
  `tool_result` event, and replaces the model-visible content with one sentence. `project()` then emits **two** messages: the `tool` reply the
  protocol requires for every `tool_calls` entry, and a following `user` message
  carrying an image *reference* — a hash and a path — because the OpenAI format
  accepts an image only on a `user` message, and providers reject it elsewhere.
  `resolve_images` turns that reference into the `image_url` content part on the
  wire copy alone, so neither the log nor the derived history carries the
  picture; a compaction snapshot and the audit copy of a request both refer to
  it by hash (amended by N148, which found the bytes being copied into every
  snapshot and every turn).
  Why a separate tool rather than a `fs_read` flag: the gate can then grant them
  separately. Looking at an image costs real tokens in a way reading a file does
  not, so an operator can allow reads without allowing vision. And a text-only
  model refuses the call *before* dispatch, using the `vision` field an operator
  declares on the model — sending an image part to a
  text-only model is a provider error after the tokens are spent, in provider
  dialect the model cannot act on.
  The base64 never enters the emitted WebSocket frame: the frame carries
  `has_image`, and the browser fetches the bytes on demand from
  `GET /api/branches/{id}/tools/{call_id}/image`, which looks the hash up in the
  log and the bytes up in the store. Megabytes over the socket would stall every
  frame and every reopen for a picture that is usually scrolled past; a request
  made only when a card is looked at costs one fetch instead. The picture lives
  in exactly one place, the store, and every event that refers to it — the tool
  result, a compaction snapshot, the audit copy of a request — refers by hash
  (N148).

- **D29 — The GPU stays out of the server.**
  The server runs with `PrivateDevices=yes` and has no GPU, and it keeps it that
  way however a model comes to be run. The obvious implementation of anything
  that needs the device — shelling out to a runtime from the server — would mean
  giving the browser surface a GPU. So a separate unit holds the device,
  `PrivateDevices=false` appears in exactly one place, and the server remains a
  socket client. That unit is the runtime host (D78); verified from the built
  units, `neuman-server` keeps `PrivateDevices=true` while `neuman-runtime` does
  not.

- **D30 — GPU state is sampled by a separate unit; the server never sees a device.**
  *Amended by D78:* the sampler stays. There is no `models.json`, port probe or
  polkit rule: what is loaded is the runtime host's status, and loading and
  unloading are requests to it that name a model, never a unit.
  The model panel needs three things an operator asks at once — what this appliance
  serves, what is resident, and how much room is left — and the obvious
  implementation gives the server `PrivateDevices=no` plus `systemctl`. That trades
  the appliance's central hardening for a status bar, so none of it happens.
  Instead: a oneshot unit runs `nvidia-smi` on a five-second timer and writes
  `/run/neuman/gpu.json`; the module writes `/etc/neuman/models.json` describing
  what it declared, because the server cannot evaluate Nix; and liveness is a TCP
  probe of each model's *internal* port, which answers only while the runtime is up
  where the public port always answers because systemd holds it. The whole interface
  is two files and a connect, so the worst a compromise of the sampler yields is a
  lie about how full the GPU is.
  Loading needs no privilege at all — connecting to a held socket is what triggers
  activation — so only unloading is privileged, via a polkit rule scoped to the
  units this module generates. The unit name to stop comes from the manifest and
  never from the request, which is a second independent reason
  `/api/models/neuman-server/unload` cannot mean anything.
  The panel is operator-only including its reads: GPU capacity and the model
  inventory are appliance topology, and an ordinary user selects a name from what
  policy grants them. This is the first use of `authorize()` from the browser
  surface — every operator gate before it was on the admin socket, where peer
  credentials did half the work.

- **D31 — Browsing is a client-owned browser, and there is no headless fallback.**
  Three decisions, the first forced by measurement.
  **No headless.** Against live sites: headless Chromium with its default
  user-agent returned *zero* results from DuckDuckGo's HTML endpoint and eight block
  indicators from Google. A real user-agent fixed DuckDuckGo (107 results) and not
  Google or Reddit. So headless works per-site, unpredictably — which is worse than
  not offering it, because it fails after someone has come to rely on it. `curl`
  with the same user-agent returned zero, so a fetch-and-parse tool is *strictly
  worse* than a browser; `web_fetch` remains for the things that are reliably
  fetchable.
  **The browser lives with the user.** The appliance has no display and never
  starts a browser. `neuman-browser` runs on the acting user's machine, starts a
  real Chromium there, and exposes its CDP endpoint on a Unix socket the
  `browse` tool dials — both run on that machine.
  This is what removes the old `_session_environment`, `_start`, profile rsync and
  `--new-window` machinery: a system service reaching into a desktop session was
  the architecture being papered over. It also makes a headless appliance honest —
  the server needs no display because it never had a browser to put on one.
  **The profile is chosen on the client.** `own` (the default) is a profile
  belonging to Neuman; `copy` rsyncs the user's real profile in. The server has no
  profile option: the cookies in force are whatever browser the user pointed
  `neuman-browser` at, and the dangerous choice is opt-in where the browser is.
  **It is an ordinary `client` tool.** Its cost — model-chosen JavaScript in a
  browser whose cookies the client chose, on the user's own network — is what
  every tool costs now, which is why `docs/security-model.md` says so at the top. What
  it does not cost: the binary comes from the client's own trusted directory,
  `needs ⊆ reach` is still re-checked, and the tool is `mutating` so it asks.
  **CDP without a dependency.** The client is hand-written against the standard
  library. `websockets` is declared for the server and not for the tools, and a
  library present in one place and missing in another is N47 — which shipped a
  feature that failed only at runtime. A test asserts the client imports nothing
  outside the standard library.

- **D32 — The model panel is where models are chosen and loaded.**
  *Amended by D78:* loading and unloading are requests to the runtime host.
  Two controls had grown up in two places: a chat-model dropdown in the header and
  load/unload buttons in the panel. They are one question — what is running — so they
  are now one surface, mirroring the context bar at the bottom that answers "what can
  the model see".
  **A row says what a model is.** "deepseek or qwen" told a user nothing; a row now
  carries vision and cost per million tokens in and out — from catalog columns that
  had existed since the first migration and that nothing had ever read.
  *Amended:* local-or-cloud is stated once per group instead — the list is Local
  above Cloud — because it is a fact about where a section's models run, derived
  from the endpoint so a stored column cannot disagree with it. A row carries what
  varies between models; location does not repeat down every one.
  **Policy is still the ceiling and privilege is still split.** The panel offers only
  what `policy.models` grants, enforced twice: the route iterates the granted names and
  `describe()` is scoped by `WHERE name = ANY(%s)`. Load and unload remain
  operator-only because they are appliance state — but *choosing* among granted models
  is not, so a non-operator keeps the dropdown rather than losing the ability to pick a
  model at all.

- **D33 — A development environment is a lookup, not a privilege.**
  Neuman kept reaching for Python and finding nothing, and the obvious reading —
  "there is no interpreter" — was wrong. Every entry of a realised flake
  environment's PATH is under `/nix/store`, and the interpreter was there all
  along. What was missing was not reach but a *name*: nothing told a dispatch
  which interpreter and which `PYTHONPATH` a directory meant. So the tool adds no
  capability, which is the property worth stating — it is the smaller design
  again, for the fourth time.
  **Parse the cache; never evaluate it.** `nix-direnv` has already realised the
  flake and left the result under `.direnv/` as declarative text, so resolving an
  environment needs no evaluator, no network, and no store write. Two alternatives
  were rejected and both are strictly worse. Running `nix develop` would need
  network and store-write and hand a dispatch the ability to build arbitrary
  derivations — a real escalation. *Sourcing* the rc would execute text found
  inside the working directory, turning "read this repository" into "run this
  repository", which inverts D23: injected text may propose work, never widen
  reach. The parser is therefore deliberately narrower than shell syntax — it
  accepts only `NAME='single-quoted'`, carries an allowlist of six variables
  (never `shellHook`, which is code), and requires every path entry to be under
  `/nix/store`. That last check is what makes "this widens nothing" structural
  rather than hopeful: an entry outside the store could not have been executed
  anyway, so refusing turns a confusing mid-script `Permission denied` into a
  named answer.
  **A client tool, like every other one.** It runs on the acting human's machine,
  as that human, with their environment and their network — so `pip install` and
  `urllib` work here, unlike under the old sandbox where egress collapsed to
  `mode: none`. The description says so rather than leaving it to be discovered.
  **It refuses a project, and falls back in a folder.** Running against a bare
  store interpreter when a *declared* environment is unbuilt was the wrong
  kindness: a script that silently runs without the project's packages fails as a
  `ModuleNotFoundError` deep in its output, which reads as a broken tool rather
  than as an environment nobody built. But refusing *every* directory without a
  `.direnv` — which the first version did — was worse, because most directories
  are not projects: they hold the data a script is pointed at, and the answer
  "ask the user to run `direnv allow`" named a `.envrc` that does not exist and
  never will (N85). So a `.envrc`/`flake.nix`/`shell.nix`/`default.nix` marks a
  directory as intending an environment, and only those refuse. Every refusal is
  named — `env_unrealised`, `env_stale`, `env_collected`, `env_untrusted` — because
  a model can act on a name and not on prose, and a test requires every reason the
  resolver can raise to have a sentence of advice in the tool.
  **What running it found that no fixture would have.** `env_collected` exists
  because the first real directory tried had a 135 KB rc file listing
  seventy-two store paths, a dangling GC root, and not one of those paths on
  disk — the ordinary state of any project not entered since the last
  `nix-collect-garbage`. The tool reported "declares no Python on its PATH",
  which is true, useless, and points at the project's flake instead of at the
  collected store. Also found by running it: the first version installed its
  executable as `python`, in a bin directory that was, at the time, the PATH a
  dispatch searched — so it shadowed the very interpreter a script asks for. It
  installs as `neuman-python`. `exec` is resolved by joining the tool directory
  with the name, so any name works; a package whose bin directory may end up on
  a PATH does not get to ship a file called `python`. The obvious name stays
  free deliberately, so a script asking for `python` always gets the interpreter.
  **The same lookup, asked by two callers who cannot make a tool call.** The
  resolver was reachable only as a side effect of running `python`, which made
  "does this directory have a usable environment" a question only the model
  could ask, and only by spending a turn on it. Two surfaces need the answer
  without one: the chat window, which outlines the working-directory control so
  a human can see at a glance that the project's own toolchain is live, and the
  system prompt, which states it for the same reason it states the directory
  itself (N84 — telling the model where it is and having the tools start there
  were different things for three features). So `env_probe` is a manifest that
  resolves and reports and runs nothing: no subprocess, no package inventory,
  where `python(action="describe")` spawns the interpreter to list a hundred
  distributions. That cost is right for a model deciding what it can import and
  wrong for a probe that fires every time the user picks a directory.
  **Registered, and granted to nobody.** `grantable()` advertises only what
  policy names, so a tool no role grants never reaches the model's schemas —
  while the client advertises every manifest it can run, and a route can
  dispatch it. That split already carries the directory chooser: `/api/browse`
  dispatches `fs_list` outside the gate, the approval flow and the audit chain,
  because the human clicked a folder in their own file picker and a card per
  click teaches people to approve without reading. `/api/environment` is the
  same shape, and the tool is named by the route in both — a route that let a
  request choose its tool would be a way to run `shell` with no approval card.
  And `diagnostic`, which is what hides the row. Ungranted alone was not
  enough, and the first version got this wrong by reasoning about the flag's
  name instead of its effect: an ungranted tool still draws in the chooser,
  greyed out and struck through under "an operator grants tools in
  `services.neuman`" — an invitation to grant a capability that is not one, for
  a question no user asks. The flag's real job is "registered, dispatched by the
  appliance, never chosen by a person", which is exactly this. It is
  presentation only and appears nowhere in the gate, so it hides the row without
  changing a dispatch decision; the shipped set that carries it is a named
  allowlist in the tests, because a manifest growing the flag by accident
  disappears from the UI with nothing saying it exists.
  **It must be a dispatch, not a read.** A `.direnv` cache lives in the acting
  human's home, which is `0700`, and the server runs as `neuman` — so resolving
  it here would fail on every normal policy, and making it succeed would mean
  loosening a home directory to feed a status light. It would also answer about
  the wrong machine: with `programs.neuman-client` on a separate workstation,
  the server's filesystem is not the one the tools run on (N152).
  **The state is never stored.** It is a fact about the user's disk at this
  moment — a `nix-collect-garbage` turns a resolved environment into
  `env_collected` without the working directory moving — so there is no column
  for it. The browser re-probes on every change,
  and a probe that cannot run draws nothing rather than drawing the last answer
  it had.
  **The manager, not only the reason (amended 2026-12-05).** `env_unrealised`
  had one sentence for every project shape, and the sentence was direnv's:
  “ask the user to re-enter the directory so direnv can rebuild it.” A
  `flake.nix`-only repository — this one and `/home/lj/system/nixos` are both
  that — has no `.envrc`, so direnv can never rebuild it. The refusal now
  carries a read-only manager (`direnv`, `nix-flake`, `nix-shell`, `venv`, `uv`,
  `poetry`, `conda`, `node`): a `.envrc` keeps the direnv advice, while a flake
  is told to run `nix develop -c '<command>'` through `shell` — for an unbuilt,
  stale, collected or untrusted cache alike. That is still
  D33's rule and not an exception to it: `python` and `env_probe` remain
  lookups and never evaluate a flake; `nix develop` is an explicit shell
  action, with the approval verdict and the audit entry every shell call gets.
  The cost is real and is why this is not silent: `nix develop` evaluates and
  may build repository-controlled Nix code, and may need network and store
  writes. **`shell` is not claimed to run inside a realised `.direnv`.** It
  inherits the client daemon's environment; the prompt now says only `python`
  does. Merging the parsed cache into `shell` is a separate change, deliberately
  not made here.
  **A `.venv` is a lookup too.** A standard `.venv`/`venv` beside the project is
  resolved to its own interpreter without evaluating anything; it is not a
  `.direnv` and does not change the cache path above. A `.venv` project used to
  report `no_environment` and run under the system Python, which is the
  silent-wrong-interpreter failure N85 is about. `node` is deliberately not a
  Python declaration: `node_modules` in a JavaScript project must not make
  `python` refuse a folder that is not a Python project.

- **D35 — The model catalog is a document, not a table.** Providers and models
  are the `providers` and `models` halves of the runtime baseline (D68), read per
  turn by the decision layer. There is no catalog table.
  **What the table was.** Eight columns, a primary key, two readers — both
  single-row lookups by name. No foreign key referenced it, nothing joined
  against it, and `enabled` was written by nothing. Relational storage for data
  that was never relational.
  **What it cost.** Registering a model meant a row written by a generated unit
  shelling out to `neuman-admin model set` over the admin socket, behind a
  `sleep 2` — `requires=` orders a start but does not wait for a socket that
  appears after migration — and hosted models had no way in but the CLI by hand.
  In one document, hosted and local are the same shape: a provider is an
  endpoint and a credential, and a loopback model is one with no credential. A
  model's entry and the role granting it change in one compare-and-set, and
  editing one does not restart the server, so nobody mid-turn is disconnected.
  **The credential is per provider and read at call time.** `ModelClient` is a
  singleton shared by every model, and it held one key read once at startup —
  so a second provider received the first one's bearer token, a live credential
  disclosed to an unintended host, surfacing as a 401 mid-turn on a model the
  admin surface listed as healthy. The path now travels on `ModelTarget` beside
  the endpoint, for the same reason the endpoint travels: a target carrying one
  and not the other is a request to the right host authenticated as somebody
  else. Read per call, so replacing a key takes effect on the next turn.

- **D36 — How a model is asked to reason is a declared capability, not a
  tuning knob.** A catalog entry's `reasoning` — stated by the preset it was
  added from (D76), or by a local runtime's `reasoning` option — says which
  request shape a provider understands and which levels it accepts; the user
  picks a level per turn on the `message` frame.
  **Why it is declared rather than configured.** The three shapes share no
  field. llama.cpp's server takes a flat `reasoning_effort` and passes it to
  the model's jinja template; DeepSeek takes that string *alongside* a
  `thinking: {"type": "enabled"}` envelope; a template that understands nothing
  finer takes a boolean in `chat_template_kwargs`. Which one a provider speaks
  is a fact its model id does not carry — the same reason `vision` and
  `context_tokens` are stated — and sending the wrong one is an error mid-turn
  rather than a setting that quietly does nothing.
  **This is not sampler tuning, and the distinction matters.** N100 established
  that restating a GGUF's own `general.sampling.*` values as flags changes
  nothing while reading as deliberate tuning. Reasoning is the other kind of
  thing: a compatibility question with a discoverable right answer per model,
  which is what a driver encodes. The module exposes no temperature, top-k, or
  sampler here, deliberately.
  **Per turn, not per model.** The level rides on the `message` frame beside
  `model`, because it is a user's choice about one question — the same question
  asked twice in one session can deserve different answers. That makes it the
  same category as `auto_accept` and a different one from the window or the
  costs, which are facts about the model. So the two controls sit together:
  the level is chosen from a chip beside approval on the composer's status line,
  rebuilt from the current model's declared levels and hidden entirely for a
  model that declares none. It moved there from the models panel, which is
  appliance topology — what is installed and what it costs — rather than a
  choice about the next turn.
  **`off` is a level, and for `budget` it is the envelope rather than a
  string.** DeepSeek's OpenAI-format dialect is two independent controls: the
  `thinking` envelope switches reasoning and `reasoning_effort` sets its depth,
  and the string takes low/high/max with no off value (`none` is the
  *Anthropic*-format spelling, a different field on a shape we do not send). So
  `off` sends `thinking: {"type": "disabled"}` and no effort string, and the
  level list is where a model says whether it can be turned off at all. The
  first implementation of `budget` could only enable: the sole way to not reason
  was to name no level, which sends nothing — and for this provider sending
  nothing is not off, because thinking is documented as on by default at `high`.
  A user who turned thinking off got thinking, at full price, with no error.
  One spelling of `off` across the dialects that have one is deliberate, so
  neither the chip nor a preset has to know which dialect is underneath to say it.
  **Which levels exist is a fact of the (model, host) pair, not of the model.**
  The dialect travels with the model; the set of levels travels with the route,
  because a router decides what it forwards. The same DeepSeek weights are
  served elsewhere with `low` dropped and with `xhigh` added. `reasoning` is
  therefore declared per host in the catalog presets, beside the provider's
  model id and its prices (D39) — even where two routes agree today, since the
  failure from inheriting a level the route refuses is the mid-turn 400 the
  catalog exists to prevent.
  **A level the model does not declare is refused before anything is spent.**
  The alternative is the provider's own error for an unrecognised effort
  string, arriving mid-turn in the provider's dialect after the prompt is
  already paid for. The declared `levels` list is what the client offers and
  what the server admits; a declared `default` outside that list is dropped
  rather than enforced, because one typo would otherwise refuse every turn that
  named no level — a failure the user cannot act on.
  **Compaction never inherits the user's level, and it no longer assumes a
  dialect.** The summariser asks for the model's cheapest *live* level in the
  model's own dialect (`reasoning.summariser_fields`), never the level the user
  put on their turn. The previous version hardcoded
  `chat_template_kwargs: {"enable_thinking": false}`, which is the `toggle`
  shape, on the reasoning that thinking is 21x the cost of the answer (N94:
  64.1s against 3.0s). On a model whose catalog entry declares `effort` that
  field did not turn thinking off — it made the model continue the transcript it
  had been asked to summarise, and compaction replaced the head with an echo of
  itself (N143). The dialect therefore travels with the model as it does
  everywhere else, and the *level* asked for is the cheapest one that does not
  mean off, which keeps the N94 saving without lying about the shape.

- **D37 — A turn's cost is reported by the provider where possible, computed
  only where it is not, and the difference is carried to the surface.**
  The panel the context gauge opens shows what the branch has spent today, in
  USD, summed from the log rather than kept in a counter (see the last
  paragraph). The gauge itself is a control now — a press opens the counts and
  the prices together — because a caption above a 64px bar had to carry a scope
  ("this branch, today, UTC") that would not fit.
  `decision/harness/pricing.py` is the only place that turns usage into money,
  and it prefers the provider's own figure to arithmetic of ours.
  **Reported beats computed, and it was already arriving.** OpenRouter returns
  `usage.cost` — credits actually charged — in the final SSE message of every
  stream, with no opt-in; its documentation states the older
  `usage: {include: true}` and `stream_options` parameters are deprecated and
  that full usage details are now always included. The gateway adapter already
  copied the whole usage dict (`Chunk("usage", dict(usage))`), so the field had
  been reaching `outcome.usage` and being discarded for the life of the
  feature. For such a provider the rates are never multiplied by anything.
  **Why computing needs the cache split to be viable at all.** DeepSeek reports
  no cost but does report `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`
  — and prices hits at $0.003 per million against $0.15 for misses, a factor of
  fifty. An agentic turn resends the same long prefix every step, so the hit
  path is what a conversation actually runs on: pricing the whole prompt at the
  miss rate overstates a warm session by nearly that factor. Hence
  `cachedInputCostPerM` as a separate declared rate, null when a provider does
  not discount — null rather than 0, because a provider without the discount is
  not one whose cache hits are free.
  **`estimated` is part of the number.** A figure the provider billed and a
  figure we multiplied are different claims, and the flag latches over the
  day: one computed step makes the total an estimate. The client renders
  that as a `~` prefix. Stating it is what makes the known inaccuracies
  tolerable rather than hidden — DeepSeek charges half rate off-peak, and
  pricing by wall clock would put a clock and a Chinese public holiday calendar
  in the cost path to turn one wrong number into a differently wrong one, so a
  computed figure can read up to 2x high during peak hours.
  **Unknown is not zero.** A local model with no declared rates reports no
  figure at all rather than $0.00: "free" and "not priced" are different claims,
  and the zero is the one that gets believed. The same reasoning makes a
  reported `0.0` a *price* rather than a missing field — checked for presence,
  not truth, because `or` would discard a genuinely free turn and fall through
  to arithmetic that invents a different number.
  **Per branch, per day, from the log.** The caption is the branch's own spend
  since 00:00 UTC, summed from the price each row recorded
  (`EventStore.spend_since`). It is not a counter in memory, and it used to be:
  a dict on the `Harness`, which the socket builds per turn — so the figure
  restarted with every message while this entry called it a session total
  (N197). Reading the log instead makes two rules fall out:
  * **A fork starts at zero.** A fork copies a prefix of its source's
    `response_final` rows; that spend was the source's, and billing it once per
    fork would make a session's total grow every time a branch was cut from it.
    `copy_prefix` no longer copies a response's price, and the sum also skips
    rows at or below `inherited_event_count`, which covers what it copied
    before that.
  * **Compaction is spend.** The summariser is a model call and is billed like
    one. Its usage leaves the context manager on the compaction action and is
    priced onto the compaction row, failed attempts included — a call that
    produced nothing was still read. Before this, compaction reached neither
    the ledger nor the event log, so no total could have included it.
  **A floor is marked.** A step with no price adds nothing and increments
  `unpriced`; the client prints the figure with `+` and says in the panel's note
  how many steps it could not include. A branch with nothing priced today shows
  `unpriced` rather than `$0.00` — the local-model case, by the same rule as
  above.
  **The costs.** One aggregate over the branch's own rows per step, beside the
  projection read of the same rows, and one grouped query when a session is
  opened; `(branch_id, kind)` narrows it, and a `(branch_id, ts)` index would be
  a migration for a read already bounded by the branch (D103). "Today" is UTC,
  like the token budget, so the figure turns over at 00:00 UTC and an idle
  conversation keeps its last reading until the next step or the next time it is
  opened. And the caption and the context bar are not the same scope: the bar is
  this branch's context, the figure is this branch's *day*, and the daily token
  budget in `UsageRepository` remains the per-account accounting.

- **D38 — There is one admin surface, and the model does not reach it.**
  `neuman-admin` is the only way to administer a running appliance. The admin
  socket is server-local, and the identity it authenticates by is the connecting
  *uid* — which a server-native handler, running as the server, does not carry.
  An admin has the CLI at a shell. Server-native tools (`session_query` was the
  first; `canvas` and `tasks` joined it in D148 and D167) need no authority check
  here because each answers only about the caller's own records and has no wider
  scope to gate.

  The socket still authenticates by **peer credentials**, so the kernel reports
  the connecting uid, and authority stays `require_admin` inside the server.
  Reaching it requires `neuman` OS group membership, granted by
  `adminSocketAccess`; authority is the `neuman-admin` group in the account
  store. A reachable non-admin connects and is refused. If a model-facing
  read-only admin tool comes back, it comes back as a designed server-native
  operation with its own argument for why the core may read what only an admin
  may — not as a subprocess over a socket.

- **D39 — Model and provider facts are vendored presets, not a detected or
  declared guess.** The facts the harness needs — context window, maximum
  output, vision, the shape of the reasoning control, a provider's base URL —
  ship with Neuman as reviewed presets. An operator chooses a preset and states
  policy; they do not restate what a model or a provider is. Where the presets
  live and how an entry is held to one is D76: both the hosted routes and the
  local ones are data the server ships, and a local route is run by the runtime
  host from that data (D78). They were Nix modules under `nix/module/runtimes/`
  until the runtime host made a unit per model unnecessary.

  Every kind is checked as shipped. `server-test` loads every preset, builds an
  entry for every route it claims and requires it to pass the rule a write is
  held to, and runs every local route through what the server writes and what
  the runtime host reads (N170). These are the files every deployment is built
  from, so a preset that stopped producing a valid entry must fail a check
  rather than every deployment that uses it.

  A preset must separate **facts** from **policy**, because overriding the first
  is a defect and overriding the second is the purpose. The window, vision, the
  reasoning dialect and its levels, the provider's id and URL describe the model
  or the route, and contradicting one is refused naming the field. Reply length,
  the default reasoning level and every cost figure are the operator's: rates
  are negotiated, and DeepSeek's are off-peak figures that double on a schedule
  nobody should encode.

  **No route is a default, because there is no sensible one.** This is the
  correction that produced the structure. The first version treated a model's
  provider id as a model fact with the provider defaulted, so switching hosts
  sent DeepSeek's short id to OpenRouter and earned a 400 mid-turn. Measured
  2026-10-16, `deepseek-v4.1-flash` is `deepseek-flash` at 384,000 output tokens
  and $0.15/M input direct, and `deepseek/deepseek-v4.1-flash` at 131,072 and
  $0.036/M through OpenRouter — four times the input price for triple the output
  ceiling. Which of those matters is the deployment's question.

  So there are **three kinds of fact, not two**: of the *model* (window, vision
  — shared across routes), of the *(model, route) pair* (id, output ceiling,
  prices, and the reasoning levels), and of the *deployment* (which route, the
  credential, reply length, residency, VRAM). The middle kind is what the first
  version had no place for. Reasoning moved into it after it was first written
  into the first: the dialect travels with the model, but the *levels* travel
  with the route — a router decides what it forwards, and the same DeepSeek
  weights are served elsewhere with `low` dropped and with `xhigh` added (D36).

  A model may be added twice — on two providers, or once local and once hosted —
  and each entry takes a name of its own, because the name is the string a user
  picks in the composer and one entry silently shadowing another would be a
  model answering as another.

  A local runtime differs in two ways a hosted route does not: `context_size` is
  a VRAM decision that reaches llama.cpp as `--ctx-size` rather than a window
  the provider owns, and `vision` is *derived* from `mmproj` rather than stated,
  because the projector is the evidence and asking for the flag as well would be
  asking the same question twice with two answers possible. Both reach the
  runtime document the server writes from the baseline (D78), so the entry
  describes the process that was started. `context_size` is a starting window,
  not a claim about the model: a preset states the native `context_tokens` and
  the add flow suggests a window and cache for the machine's cards (D138).
  `max_tokens` is a reply ceiling, not a memory reservation.

  Runtime settings split the same way: `model_flags` are facts the model needs
  on any hardware, while `gpu_layers`, `speculation`, `kv_cache`, `residency`
  and `idle_minutes` are typed policy. `--jinja` is a model fact: without it
  llama.cpp uses a generic chat template and the model does not emit tool calls
  in a shape the harness can parse, on any hardware. `--n-gpu-layers` is nothing
  of the sort. And `--spec-type draft-mtp` is the interesting case — the MTP
  head is an architecture fact, so it looks like one, but it costs ~1,188 MiB of
  draft context, which makes it and `context_size` competing claims on the same
  memory. Asserting it would have made the documented remedy ("lower one before
  raising the other") unavailable, so `speculation` is policy: a resource
  decision wearing a capability's clothes. The cache type (`kv_cache`) is policy
  more plainly: a
  runtime option every model has, a number format chosen for the memory. It is
  offered as one value written to both K and V and limited to `f16` and `q8_0`,
  because every other type and every mixed pair runs attention on the CPU on
  this build without saying so (N100). Measured, `q8_0` buys back 1.7 GB at 64k
  for a decode 6–12% slower once the window is full, so the default stays
  llama.cpp's own and no preset restates it.

  A runtime preset does **not** set `package`. The accelerator is one
  appliance-wide decision — `services.neuman.gpu`, whose default exists because
  per-backend package defaults once disagreed with what the appliance was for
  (N98) — and a preset carrying its own `cudaSupport` would reintroduce exactly
  that: a per-model copy of a machine-wide fact. Nor can a preset check the
  weights: `modelsDir` is a runtime directory, so a GGUF's presence is not an
  evaluation-time fact, and the honest check is where the file is opened.

  Runtime detection was considered and does not work. OpenAI-compatible
  `/v1/models` returns `id`, `created` and `owned_by` and no context length, and
  neither DeepSeek nor OpenRouter reports one — the 1M figure for
  `deepseek-flash` comes from a documentation page, not an API. So "ask the
  provider" is not available for the one field the context manager cannot do
  without.

  Operator declaration was the previous design and it failed twice, both
  recorded: a provider id pointed at a `deepseek-reasoner` model the provider
  had retired ten weeks earlier, and a 16,384-token model managed against a
  96,000-token ceiling died at the provider every turn (N86). Both are the same
  defect — a claim about a model that nobody checks until a turn spends tokens
  on it — and both are what tenet 11 forbids. A preset moves the claim into a
  reviewed artifact that CI can check and a release can pin.

  The exception is a model served on this machine, where the fact *is*
  available: llama.cpp `/props` reports the real `n_ctx` of the loaded weights,
  which beats any declaration because it describes what was actually started.
  The runtime host does not query it yet; the entry's target is what it starts
  with, and the engine-fit step in D138 makes `/props` the authority so the
  harness budgets the window the child actually has.

  Neuman supports exactly the models it ships presets for. That is a smaller
  claim than "OpenAI-compatible" and a truer one: being a client of a protocol is
  not the same as getting the most out of a model (tenet 20), and an unlisted
  model is a contribution with a reviewable diff rather than a form an operator
  can get wrong in private. A custom entry remains possible and carries every
  claim unchecked.

- **D40 — Harness sizing derives from the window, never from a constant.**
  Every token budget the harness holds that cannot be measured — the compaction
  reserve, the margin, how much recent history survives a compaction — is a
  proportion of the acting model's own context window with a floor, in the shape
  `max(floor, context_tokens // n)`. No such budget is a bare number.

  The prompt overhead used to be in that list, and it was the exception that
  proved the rule: the system prompt and tool schemas are built per request, so
  their size is a fact the harness can measure, not a budget it has to guess.
  Reserving `ctx // 16` for it was wrong in both directions — 65,536 tokens on a
  1M model against a measured 4,000, and 2,048 on a 16k model against roughly
  4,000. D146 records the measurement and the units fix; D40 still governs the
  quantities that cannot be measured.

  A constant cannot be right across the catalog, and the error is silent in
  both directions. A fixed 16,384-token reserve is 25% of a 65,536-token local
  model and 1.6% of a 1,048,576-token hosted one: the same literal either
  compacts constantly or lets history reach 98% full before acting, and the
  second is how a turn dies. Proportions mean adding a model to the catalog
  requires no harness retuning, which is the property that makes "dozens of
  models" a catalog change rather than a tuning exercise.

  A model's facts and an operator's policy are also kept apart, because they
  disagree about what they want. A window is a fact and belongs to the catalog;
  how long a reply may run, or how much may be spent on one prompt, is a choice
  and belongs to config. Conflating them produced exactly one bug: a window
  declared low as a *spending* ceiling was read by the reply-sizing path as
  physics, so the appliance starved its own replies toward the floor and churned
  while the provider would have accepted another 745,000 tokens.

- **D41 — The transcript is a timeline, and each step's detail has one home.**
  A turn has two readings at once. *Following the conversation* wants the prose
  in a scroller; *watching the work* wants the current step large, without
  hunting for it in a wall of output. Three columns tried to serve both and
  served neither — the tool lane was too narrow for a diff, and the answer
  competed with the telemetry beside it. The transcript is a chronological
  **timeline** — the conversation in full, with each reasoning block and each
  tool call reduced to one line.

  The detail has two homes, and exactly one at a time. The step the turn is on
  is shown in the run's one **stage** at its foot (D62). Every other row is a
  disclosure under itself: a press mounts its detail after the row, where the
  reader is looking, and a second press takes it back out (D64). A detail is
  moved, never rendered twice, and `_mounted` says which home it is in —
  `"stage"`, `"inline"` or null (the hazard D32 names). `pressRow` is the one
  dispatcher: the live row toggles the stage, a history row toggles its own
  card. An earlier version made the stage the *only* home, which fixed the step
  swap but turned every history press into a replacement at the foot and left
  the finished turn's last card open; D64 is the correction.

  The stage is one fixed height (`--step-h`), with its body scrolling; a thought
  that streams for a minute and a call that returns a page of output are the
  same box, and once the stage exists a step adds only its one-line row. When
  prose starts, the stage folds into a reserved blank and the reply is written
  into it (D64), so the end of the run does not leave a card over the answer. A
  blocked call stages its card whether or not it is newest — a turn whose
  approval buttons are out of view is the N89 shape of bug. A tool's row and its
  detail remain one state string with one writer (`setToolState`). See D62 for
  the live stage and the crossfade, D64 for the inline history and the reserve.

- **D42 — Oversized tool output is a file the model reads, never an elision the
  harness performs.** A tool result past a small preview (`PREVIEW_BYTES`,
  16 KiB) is written by the *client* — the stage that runs as the acting user —
  to its own `spill/` directory, and the result carries the preview plus that
  ordinary path. The model opens it with `fs_read`, searches it with
  `fs_search`, parses it with `python` — the tools it uses on any file. The
  manifest's `max_output_bytes` is the ceiling of that file, not the size of the
  message: when the two were one number, `web_fetch` stopped itself just under
  it and so never spilled at all (N180). This replaced a design that wrote the
  full text to a server-owned file the model could not reach and then served the
  bytes back through a privileged reader (N125). The content is the dispatch's
  own output, so returning it to the same account grants nothing it did not
  have; cross-account isolation holds because the directory is in the client's
  own state. The spill directory is **plumbing, not reach**: the tool host
  admits it for the read tools whatever the account's surfaces say, and never
  for a mutating one, so no policy names it and it cannot satisfy a write.
  `persist_output = false` opts a tool out: one that bounds its own output by
  the caller's arguments (`fs_read`, `fs_search`) delivers inline up to its cap,
  and one whose stdout the server transforms (`fs_image`, `fs_write`,
  `fs_edit`) must. The event log remains the canonical record; the spill file
  is a working copy. See N125, N126, N127 and N180.

- **D43 — Reach is per tool, and one tool may combine what the split kept
  apart.** `needs` is a property of a manifest, so a single tool can hold
  `network` and `write` at once; `git` is the first to do it, because fetching a
  repository and reading it on disk is routine work and had no path at all while
  egress and writing lived in different tools. It runs as the user, in the
  branch's working directory, and writes where their filesystem permits: there
  is no longer a profile to narrow or a scratch directory to route through, and
  no host list to hold on the client. `needs` is still what the gate reads, and
  a tool that declares `network` is still the kind withheld from an account
  whose policy grants no network.

- **D44 — The work between two pieces of talk is one run, and a row's columns
  come from the run.** The timeline's tool calls and its reasoning blocks are one
  run per turn, not one run per unbroken sequence of tool calls. A reasoning
  block used to end the run, so a turn shaped `reason → call → reason → call`
  drew as four stubs of a rail rather than one block of working, and the spine
  that was meant to say "this is the working, not the talking" said almost
  nothing. The run now spans the turn's steps until prose, a note, a message or
  the end of the turn closes it; a thought stays distinguishable by a hollow node
  rather than by a break in the rail, and the acts remain in the order they
  happened. The wait is not talk and is not drawn in the transcript at all: it
  is a state, the rail's phase carries it (`trackViewFrame`), and the
  composer's Stop button carries the clock. It used to be a line drawn beside
  the run and removed on the first chunk, so the page moved twice per model
  call; a state in the event path is a seam waiting to happen (N151). The run
  is also the row's grid: each row takes its columns from the run (`subgrid`,
  with the per-row template as the fallback), so verb and subject line up down
  the whole run instead of each row sizing its own. Three things follow on the
  rows themselves, and they are the point of the entry: the audit name leaves
  the scan line for the opened card's head, the node becomes the status (accent
  running, amber blocked on a human, red failed, dim refused, receded once done)
  while the right edge carries the status word and nothing else, and a row's
  verb may be a function of its arguments because a single tool — `browse` — is
  several acts and, with the name gone, the verb is the only thing left to say
  which.

  **The right edge carries the word, not the result's size.** The size (`1.8 kB`)
  was there as a glance at what came back, and it failed twice. It was the one
  fact on the scan line nothing acted on — twenty sizes are not how anyone reads
  a result, and the card is where the result is — and it was a *column*: the
  tracks are the run's, so the widest cell in any row (`running · auto`,
  `waiting for you`, a size) set the width for every row, and one call changing
  state shortened every subject in the run. The size is gone; the word moved
  into the row's own second cell, beside the subject, so only the row carrying a
  word gives up any of its line — the grid is two tracks now, not three. The
  cost: that row truncates its subject earlier than its neighbours — `answered
  in another window` is a long word on a short line — and the run no longer
  reads down a column of identical sizes, so what came back has to be opened
  rather than measured from the rail.

  The mechanism this replaces was a "chain" of consecutive calls; the name went
  with it.

- **D45 — A fetched page is drawn from an inert parse, never the live
  document.** `web_fetch` returns HTML, and the card draws the page it stands for
  rather than the markup: the response is parsed with `DOMParser` into a document
  that is never attached to the client, walked for its leaf block elements, and
  re-emitted as the client's own nodes. It is the one parse in a file whose rule
  is "nodes, never `innerHTML`", and it is safe for exactly the reasons that rule
  protects: `DOMParser` runs no script, loads no resource, and the parsed tree
  never enters the live document, so reading `textContent` out of it cannot reach
  this page. **No URL from inside the page becomes a link** — the only links are
  the call's own, `http(s)` only — and that is what keeps a fetched page from
  turning into a window onto another site inside the transcript. The view is
  bounded by a block and a character budget, with the full response kept under a
  `raw HTML` disclosure, so the bound is a reading rather than a loss. A site's
  own HTML is never handed to an `<iframe>` and never inserted as markup; an
  iframe would be the live document by another name, and a sanitiser is the
  library this client does not carry.

  **The canvas is the narrow exception, and it is not a fetched page.** D148
  shows model-authored HTML in an iframe, but the document is supplied by the
  model rather than fetched from a site, it is served into a fixed shell with
  its own opaque-origin policy, and it is the one surface a person explicitly
  asked Neuman to draw. The distinction is the input and the boundary, not the
  element: a fetched page would still be a window onto somebody else's site
  inside the transcript.

- **D46 — A reopened session shows the thinking a live one did.** The display
  projection carries an assistant turn's chain of thought under a reader-only
  `reasoning` field, and `replay` draws it as the same thinking row the live path
  drew. Reasoning used to be absent from a reopened session on the grounds that
  it is not part of what the model is sent back — true for most dialects, and
  dropping it made the reader's record less than what they had watched. The two
  audiences
  want different things from one event, which is the split `for_display` already
  made for a tool's name, its exit status and a write's diff; the field is named
  `reasoning` rather than the dialect's `reasoning_content` so a display
  projection cannot satisfy a provider field by accident. The model path is
  otherwise unchanged: it gets thinking back in the dialect that asks for it
  (`replay_fields`), never from a display read, and — for a reply the cap cut
  mid-thought on a dialect with no replay field — as a following `user` turn
  rather than as assistant content (N139).

- **D47 — A scratch path is carried as data, not recovered from the note.**
  Output that outgrows a tool's preview is persisted to
  `spill/<tool>-<dispatch_id>.<stream>` (D42), and the dispatch id is minted per
  dispatch and deliberately is *not* the tool-call id — one write is dispatched
  twice, preview then real. The name therefore says nothing about what produced
  it. The harness hands the model a sentence naming the path, and the same path
  now rides the `tool_result` event and the display projection as `persisted`,
  keyed by stream. The client records each path against the call that wrote it
  and titles a later `fs_read`/`fs_search` of it — `stdout of Run “pytest -q”` —
  rather than parsing the English note, which would make its wording
  load-bearing. Reader-only for the same reason `structured` is, so the model
  path never acquires it; an unknown path (another session's spill file, a `git`
  checkout, a result from before the field) falls back to the filename.

- **D48 — A reopened session is the conversation, not the model's compacted
  context.** The display projection ignores a `compaction` event's replacement
  list and keeps every original message, appending a reader-only `note` where the
  model's view was shortened. It used to apply the same replacement the model
  path does, on the theory that the replay was "what the model saw" — which meant
  a reopened session showed only the tail of a compacted history, with the user's
  own prompts gone and the synthetic `system` summary never drawn at all. The two
  audiences want opposite things here, and `for_display` is already the seam that
  says so: the model needs a history that fits the window, and the reader needs
  the one that happened. Compaction appends a replacement list; it never deletes,
  so the originals are in the log either way — this is a projection choice, not a
  storage one. The model path is unchanged.

- **D49 — Chrome is emitted by the region it governs; there is no global bar.**
  The client had a `<header>` carrying a session toggle, a wordmark, a model
  dropdown, a GPU chip and an account chip — three disclosures pointing in three
  directions, held apart by an `#gpu-toggle.hidden + #account-toggle` auto-margin
  adjacency hack, with `--bar-height` measured at runtime from a bar whose height
  depended on the account name's font. Each control had been placed by local
  convenience because none of them had a region to belong to; the bar was where
  unowned controls went. The fix is not a better bar but no bar: a control is
  rendered by the region it governs, and the header emptied itself.

  The shell is one column — the transcript, with the composer beneath it, so the
  box you write into and the prose it writes into share a measure. The rail is
  **not a column**: it is a fixed overlay at every width, with a shadow, floating
  over the transcript. It was made a grid track once, and a track displaces —
  opening a glance squeezed the transcript you were reading, and dragging the
  rail's width squeezed it harder. An overlay leaves the transcript and the
  composer exactly where they were, which is what a list you open and dismiss
  should do. The grip that folds it is fixed, because a grip inside the pane
  would fold with it and leave nothing to click (N121). The width is dragged from
  the grip or from the rail's whole right edge — the edge is what a hand reaches
  for, and it has no fold to mean, so a press on it that does not move does
  nothing.

  Each region owns its chrome: the rail carries the wordmark, the New-session
  button and the filter. The model and GPU
  control moved to the composer's status line, beside approval and reasoning: the
  model is a per-turn scope choice, and reasoning levels are the model's own
  declaration, so the two belong adjacent. Settings, once a resizable full-height
  column for one read-only section, is a modal opened from the account chip —
  approval had already moved to the composer and Sign out into the dialog, so
  what remained was a reading.

  **The account is the exception**, and the exception is the point of the rule:
  nothing in the transcript, the rail or the composer owns "who am I", so the
  account has no region to be emitted by. It is a fixed circular avatar in the
  window's top-right corner — the one piece of chrome the corner keeps — opening
  Settings. It carries initials rather than the name, because the face
  has to stay one size for every account, with the whole name in `title` and
  `aria-label`. The header's version was a rounded rectangle carrying the name,
  which was a button among buttons; a circle reads as an identity.

  The transient surfaces — the models card, both choosers, and every chip
  popover on the status line — are all anchored to their opener and dismissed
  by one click-away/Escape loop, and the rail joins them: it is an overlay, so a
  press outside it or Escape puts it away. Settings is the modal exception, with
  a scrim rather than click-away. The status-line cards are anchored to the
  control that opens them — its top edge, and its edge with room on the line,
  measured by `placeAbove`; a card that opens from the composer's top edge while
  its chip sits at the bottom of the card is the same surface stating two
  different places. Because the cards no longer share a corner, the hand-written
  mutual exclusion and the top-right special case are gone: the generic loop
  closes what the press was not inside.

- **D50 — A user's tool selection narrows the advertisement, and a deselected
  tool is absent rather than forbidden.** A branch carries `tool_selection`:
  the tools the user wants this conversation to have, chosen from a chip on the
  composer's status line. It is intersected with `grantable` where the schemas
  are built (`harness/prompt.py`), so it can only ever subtract — a name policy
  does not grant confers nothing by being listed, which is the same property
  that makes a working directory outside reach narrow to nothing instead of
  widening it.

  The alternative was to advertise everything and tell the model which tools it
  may use. Rejected on both counts: it spends window on schemas for tools that
  cannot run, on every turn of the conversation, and it makes a scope the user
  set depend on the model's compliance with a sentence rather than on a filter.
  The system prompt's tool list is *derived* from the schemas it ships with, so
  filtering once narrows both and they cannot come to disagree.

  So a deselected tool simply does not exist from the model's side, and it is
  not told that one is missing — the knowledge has no use, because the remedy
  belongs to the user and not to the model. Two consequences are handled rather
  than left implicit. An empty selection is legal and says so in the prompt
  ("you have no tools on this turn; answer from the conversation"), because a
  bare `(none)` reads as a broken appliance to a model that has no idea a human
  asked for it. And a model *can* still name a deselected tool, from earlier in
  the same conversation where its schema is still visible in history — that is
  refused at dispatch with its own reason, `tool_not_selected`, rather than the
  gate's `tool_not_granted`, because an operator reading the audit chain must
  not be sent looking for a policy fault when what happened is that a user
  unticked a checkbox.

  `NULL` is the default and means *every granted tool*, which is why the column
  is nullable rather than an array defaulted to the current registry. A stored
  list naming everything installed today would be indistinguishable from the
  default now and diverge from it the moment the appliance installs another
  tool, silently withholding it from every branch created before it. The client
  keeps the same distinction: `null` is Select all, `[]` is a user who switched
  everything off, and toggling the last tool back on stores `null` rather than a
  complete list. *Extended by D120:* an account may name the value a new branch
  starts with, so a branch need not begin at `null`; that value is a narrowing
  under the same rule, and `null` still means every granted tool.

  Per branch and not policy. It is state on the branch row, like `working_dir`
  and `attachments` (current state, not history), and deliberately not an
  overlay: the overlay is guarded policy authoring that bumps the generation and
  revokes live sessions, and a UI scoping toggle must not look like a grant
  changing. The PATCH that writes it *drops* names the gate no longer allows
  rather than refusing the whole request — unlike a path outside reach, an
  ungranted tool in the list is a stale checkbox from before a revocation, and
  refusing would leave the user unable to save anything until they reloaded.

- **D51 — Settings is a centred modal with its own scrim, and the account chip
  opens it directly.** This revises two parts of D49. The account menu is gone:
  it held exactly two items, Settings and Sign out, which put the thing people
  came for behind two clicks for no gain. The chip opens the dialog, Sign out is
  the last item in the dialog's sidebar, and one floating surface disappears.

  The panel is no longer a corner card either. A 360px card anchored under the
  chip was right while the content was one read-only policy list; Settings now
  has a column of sections — preferences the person changes, and readings of what
  policy grants — which needs a sidebar *and* a body, and a 640px dialog hung off
  a corner control falls off a narrow window. So it is centred by `inset: 0` plus
  `margin: auto` rather than a translate, which keeps a focused control inside
  off a half-pixel; and it is bounded by `min()` against the viewport so it
  shrinks rather than overflows. It deliberately does **not** fill the window —
  it is opened mid-conversation, and the transcript staying visible around it is
  how you keep your place.

  **A scrim, and that makes it modal rather than merely on top.** D49's generic
  click-away loop infers dismissal from "the press was not inside any listed
  card"; a real element is better here for two reasons: the press has a target
  instead of being inferred, and the scrim *blocks* it from reaching what is
  underneath. So Settings is deliberately absent from `CARDS` — that loop can
  only hide one element and would leave the scrim up, swallowing every click
  afterwards. It is still a disclosure, so the `aria-expanded` observer runs
  over `CARDS` plus the chip/dialog pair.

  Being modal has consequences two other handlers had to learn, and both were
  real bugs found while building it: the type-anywhere listener would focus the
  composer *behind* the scrim, putting the caret somewhere invisible and losing
  the keystroke; and the click-away loop would collapse the rail on the same
  press that dismissed the dialog, doing two things at once. Both now return
  early when the dialog is open, which is the same rule D49 states for the row
  menu and Escape — one press, one dismissal.

  **Tools are not in Permissions.** The composer's tool chip is where a
  conversation's tools are seen and chosen (D50), so the old `#policy` list
  rendered the same grant twice. What is left is reach stated in a user's terms
  rather than policy's field names — where you can read and write, which hosts
  `web_fetch` can reach, and what bounds a turn — with provenance beside each
  value, because "why can I do this" is the follow-up. It remains a *reading*:
  the one policy field a user authors is `auto_accept`, and that is a chip beside
  the decision it governs. Settings › Tools is not a second rendering of that
  grant: it sets the account's default for new conversations, and the branch it
  seeds is still narrowed by the same chip and intersected by the same gate
  (D120).

  Usage is **today only**, from a new self-scoped `GET /api/usage`. `usage_daily`
  keeps a row per day, so history is there — but the cap it is measured against
  resets daily, so a week of totals is a different question with a different
  denominator. `tokens_daily` comes from composed policy rather than the usage
  row, because the cap can change under a running day and a percentage against
  a stale limit is worse than none; `null` means uncapped, and the client draws
  no bar rather than one against infinity. Settled and reserved are reported
  apart and never summed: a reservation is released when a turn fails, so one
  combined figure would visibly fall back down and read as broken accounting.

  The reasoning preference — on the account with the theme and keymap (D53),
  not in `localStorage` — is a **mode, not a staging tweak**: it folds every run
  to its counting header — rows and card with it — from the first step, and the
  number ticks as each step lands. The old shape kept only the reasoning row
  from staging itself, which left the calls and the card on screen for a reader
  who had just said they did not want to see reasoning, and made the setting's
  name a promise the surface did not keep. The row is still built and still
  filled, because suppressing it would hide the fact that the model thought at
  all, and the transcript is a record; the preference decides what is *shown*,
  not what is kept.

- **D52 — The session filter searches what was *said*, server-side, over a
  derived index.** The rail's filter was a substring match over session titles
  in the browser. A title is the first few words of the first message, so a
  conversation was findable only by how it opened — everything actually
  discussed in it was unreachable.

  **Server-side**, because the alternative is shipping every account's whole
  history to the page to filter it there: the payload grows without bound and a
  conversation ends up in a browser's memory to answer a question about which
  one to open. The client sends `?q=` debounced at 160ms, and `sessionsPaint`
  already discards an out-of-order answer, so the debounce is about not sending
  requests rather than about correctness.

  **Full-text, not fuzzy.** The ask was "fuzzy like fzf", and that was declined
  with the reason stated: `fzf` matches a scattered subsequence (`srh` →
  `search`), which no index can answer, so it degrades to scanning every
  message in every session on every keystroke. Postgres full-text matches words
  and prefixes in any order, is indexed, and stays correct as history grows —
  which is also what ChatGPT and Claude do. The honest summary is that "fuzzy
  like fzf" became "fuzzy like a search engine".

  **`session_search` mirrors `audit_search`** (D8): a derived, rebuildable
  `TSVECTOR` with a GIN index, maintained inline inside the same transaction as
  the event append, plus a startup reconcile that repairs divergence after a
  restore, a purge, or a crash between the two inserts. Derived data, so a
  rebuild can never damage the log it indexes. Two differences from the audit
  one, both deliberate: it is keyed **per session rather than per event**,
  because the question is "which conversation was that in" and per-event rows
  would mean deduplicating hits back into sessions on every keystroke; and it
  keeps the plain text beside the vector, because `ts_headline` needs the
  original document to produce a snippet and re-deriving it per result would be
  a second query per row.

  **Only `user_message` and `response_final` are indexed.** Reasoning is the
  model thinking aloud, and a tool result is a file's contents or a directory
  listing — indexing those would mean typing a filename matched every session
  that had ever listed the directory containing it, burying the ones that
  actually discussed it. `tool_proposal` and `tool_decision` are governance
  records, not speech.

  Results are ordered **by the same keys as the unfiltered list rather than by
  rank**: the reader's chosen date, with pinned sessions first (D61). A
  relevance ordering would scatter the date groups the rail is built from, so
  the match decides membership and the order the reader chose decides where
  among the hits it lands. A deliberately-renamed title still matches, because
  the name someone chose may never appear in the conversation.

  The snippet crosses the wire with `<<`/`>>` delimiters rather than markup, and
  the client builds elements from them. Conversation text is the most untrusted
  string in the appliance — whatever a person typed and whatever a model wrote —
  so handing the browser HTML to insert would make a session title an injection
  site (D1).
- **D53 — The interface is a semantic token set with named themes, and the
  chosen theme belongs to the account rather than to the browser.**

  **A theme is a palette.** The setting is labelled Theme; the stylesheet, the
  `data-palette` attribute, the API field and the database column all say
  palette, because a theme *is* a `:root[data-palette="…"]` block of semantic
  tokens. Two words answer two questions: theme is what a person chooses,
  palette is what the stylesheet defines. The code keeps the second.

  **Tokens are semantic, not indexed.** The stylesheet names a colour by what it
  is *for* — `--surface-raised`, `--ink-on-accent` — rather than by a slot
  number. The obvious alternative is the base16 shape: a flat list of 16 or 24
  indexed colours that elements are assigned to. That shape exists because a
  terminal has no semantics, only ANSI indices, and it cannot express the
  property that actually matters in a UI: contrast is a property of a *pair*,
  ink against a surface. With roles named, one table of pairs checks every
  palette at once (`test_every_palette_is_legible`); with indices, each new
  theme has to re-derive which combinations are load-bearing, which is the same
  as not checking them.

  A theme therefore sets the roots and nothing else. Hovers, tinted surfaces and
  the hue washes are `color-mix` over those roots, so adding a theme is filling
  in a form. Two values constrain the derivation rather than name a colour:
  `--tint` and `--tint-hover` say how much of a semantic hue a resting and a
  hovered surface take, and both are held where the hue stays legible as ink on
  its own tint. That ceiling is a property of the scheme — gruvbox dark reaches
  it at 8% and 11% where the original dark theme affords 11% and 16%. Where a
  derivation must run the other way in light mode — a hover is lighter on a dark
  surface and darker on a light one — the *direction* is itself a token
  (`--lift`), because one reversed token is cheaper and more honest than a
  parallel set of rules under a media query.

  **No rule may carry a colour literal**, and a test enforces it. This is not
  tidiness: the stylesheet had 35 hex literals plus 11 hardcoded black shadows,
  every one correct in the palette it was sampled from and wrong in any other,
  and invisibly so until someone switched theme. `#22262e` appeared seventeen
  times as a hover surface the palette had no name for. The only literals
  allowed are inside a `:root` block, which is where a palette is defined, plus
  the scrim — which is asserted by name so the exemption cannot widen.

  **Nord, Everforest and Gruvbox are mappings, not reproductions.** Nord's
  published `nord11` red measures 3.05:1 on `nord0`, and `--bad` carries real
  small text here (error messages, a failed tool's state, the login fault), so
  the red and the magenta are lightened and the surfaces sit a step below the
  official Polar Night. Everforest is taken at its **hard** background in both
  modes; its light `fg` measures 5.40:1 on its own bg0, and its light accents
  sit between 1.9 and 3.3:1 on the card, so those inks are darkened while the
  hues are kept. Gruvbox's bright red measures 3.37:1 on dark1 and its bright
  blue 4.31:1, so both are lightened; its light yellow and green measure 3.4:1
  and 4.3:1 on the card and are darkened. An unreadable error message is a bug,
  not a theme.

  **The choice is per-account, in the database.** This is a deliberate exception
  to the client's standing rule that interface preferences live in
  `localStorage`. That rule's stated reason — they describe *this browser*, and
  syncing them would let one tab change another's reading — is sound, and still
  governs the rail's width. Neither clause holds for a theme:
  someone signing in from a second machine wants their own colours rather than
  the default, and two tabs agreeing on the theme is the correct outcome rather
  than a surprise. The deciding argument is reach. These are the settings a
  `customize-neuman` tool must eventually be able to write, and the server
  cannot read or write `localStorage` at all — so storing them there would put
  the appliance's own customisation surface out of the appliance's reach.

  They ride with the identity, in the `/api/login` and `/api/me` responses the
  client already awaits, rather than in a request of their own: a second
  round trip means the page paints in the default theme and then corrects
  itself, which is a visible flash of the wrong theme. The administration page
  reads the same field: a theme belongs to the account, not to one document.

  Two columns on `accounts`, not a preferences table — both scalar, both read
  once per page load alongside the identity they belong to, and a key/value
  table would buy extensibility that `ALTER TABLE` already provides at the cost
  of a join on the client's startup path. The write is a PATCH rather than a
  PUT because absent must mean unchanged: two tabs are ordinary, and a
  whole-record write would let the theme picker in one revert a checkbox
  changed in the other. It is **not audited** — a colour scheme is not a
  governed decision, and the audit chain is for what was decided under which
  policy.

  The palette set is named in five places that cannot be collapsed into one (the
  stylesheet defines it, the client's list and the settings markup carry it, the
  server refuses anything else, and the CHECK constraint backs that up), so a
  test asserts they agree. A theme added to four of the five is a button
  that 400s, or a theme nobody can reach.

  The account's **keyboard shortcuts** are the next field of the same kind, and
  follow the same reasoning: muscle memory belongs to the person, and the server
  has to be able to write it (D126).

- **D54 — Context is managed cheapest-first: mask stale spilled results, then
  merge an anchored structured summary over a task statement pinned verbatim.**

  **Masking precedes summarization, and is not an event.** A tool result that
  outgrew a message is already a file the model can read, so once it is older
  than the kept tail its preview is redundant and is replaced with the pointer
  alone. This is the intervention with the best measured cost/benefit — JetBrains'
  "The Complexity Trap" (arXiv 2508.21433) measured clearing stale tool output
  cutting cost ~52% while *improving* SWE-bench solve rate ~2.6% — and it cannot
  lose data, because the file remains. It is deliberately *not* recorded as a
  replacement event: it is a pure function of the history and the window, so the
  next turn re-derives it from the same log. Compaction is an event for
  the opposite reason — summarization is not reproducible, so its output must be
  preserved.

  **The summary is a persistent anchor, not a reconstruction.** A later
  compaction summarizes only the newly evicted span and merges it into the
  standing summary; it never regenerates the whole thing. Regeneration drifts a
  little every cycle, and the generation that has forgotten the request is
  indistinguishable from the first until it is too late. Factory's evaluation
  scored anchored iterative summarization at 3.70 overall and 4.04 on accuracy,
  against Anthropic's 3.44/3.74 and OpenAI's 3.35/3.43 — and OpenAI's endpoint
  achieved the *highest* compression (99.3% of tokens removed) with the *worst*
  quality, which is why compression ratio is not the metric. The anchor carries
  an explicit schema (established facts with exact values, decisions with
  reasons, artifacts with paths, approaches ruled out) because the categories
  are precisely what a freeform summary drops.

  **The task statement is pinned verbatim, outside the anchor.** The first user
  turn is the one message the whole turn depends on, so it is never admitted to
  a summary; a `## Task` heading restates it for convenience, but the pinned
  message is the authority. This is the fix for the drift observed in session
  `1fefc5dc4220`, which was asked for a coordinate report and by its tenth
  compaction described itself as "explaining the frame convention".

  **Within one compaction, pieces are merged sequentially, not folded.** Each
  piece is merged into the running anchor in turn; an independently summarized
  piece has only its own text, so a fact stated earlier exists nowhere when a
  later piece is written. A single empty piece reply leaves the anchor unchanged
  rather than failing the turn, but a fold in which *every* reply was empty is a
  broken summariser and is reported as `compact_failed` rather than presenting a
  partial anchor as complete.

  **Reasoning is the lever, not the output ceiling.** A reply that spends its
  whole allowance thinking emits nothing usable and then feeds the next
  compaction; the published behaviour is that thinking expands to fill whatever
  budget it is given, so raising `maxTokens` makes it worse. The local Qwen
  preset therefore defaults to `low`, and the unfinished thought handed back to
  continue from is a bounded tail rather than all 16,384 tokens (N139 fixed
  where the thought belongs; D54 and `projection.RESUMPTION_TAIL_CHARS` fix how
  much of it goes there). `docs/harness.md` is the public write-up; the boundary
  invariant in `context.py` (never cut between `tool_calls` and their replies)
  is unchanged (N116).

- **D55 — The client executes; the server decides.** SPEC section 2.
  Everything the old architecture put in a server-side sandbox — the executor,
  the tool host, the browser — runs on the acting human's own machine, as that
  human. The server keeps the decision core (policy, the gate, approval, the
  audit chain, sessions, the model gateway) and executes no user-reach tool. The
  principle is restated for it — the agent runs as the human and does nothing the
  human has not approved — and the cost is stated at the top of
  `docs/security-model.md` rather than discovered: no confinement below the human,
  ungated client egress, and a record that is *reported* rather than attested.
- **D56 — A client reaches the core as an API consumer, with a session.** The
  dispatch RPC is a WebSocket at `/client` on the same port as the API, and it
  authenticates with the same session cookie; `hello` names the tools and the
  home directory on the machine that will run them, and the account is the
  session's. There is no client socket, no peer credential and no SSH transport.
  The two ends can be on different machines, so the only identity that can cross
  the link is one the host issued at login and the core recorded — a socket
  identifies a uid on one machine, which is exactly what a remote client cannot
  offer. One credential for the API and the channel also means there is no second
  authentication path to keep in step, and a stolen session is bounded by the
  account it belongs to, which is the whole of a client's authority.
- **D57 — A path a tool is given is checked against the account's declared
  surfaces, on the client.** With the kernel no longer confining a dispatch, the
  structured tools would otherwise run against whatever path the model named. A
  manifest declares which of its arguments are paths; the core sends the
  account's expanded surfaces with every dispatch, so a revocation lands on the
  next call rather than the next reconnect; the client resolves each declared
  argument with `realpath` and refuses one outside them, symlinks included. It is
  a guardrail against a confused or injected model and not a boundary — `shell`
  and `python` are not checked, and a manifest that declares no paths is not
  either — which is how `docs/security-model.md` describes it.

- **D58 — Login is an argon2id check against Neuman's own accounts.** The
  client logs in with the account's password; the server verifies the hash on
  the `accounts` row, mints a session and audits the result. There is no root
  helper and no PAM service: nothing reads `/etc/shadow`, so the appliance has
  no privileged component at all. The cost is that the database is a credential
  store — a stolen backup is a credential set — so hashes are argon2id with
  memory hardness, the login throttle stays, and backups are protected like the
  audit chain. The alternative, a client-proved key, is an enrollment ceremony
  (a second credential kind and a per-person binding) and is not what a family
  or a small lab should have to administer. An organisation that wants its
  directory to own identity gets OIDC or LDAP in front, not PAM.

- **D59 — The toolchain is the user's, and the read tools stay.** A dispatch runs
  on the acting human's machine with their own `PATH`, so `ls`, `cat`, `grep`,
  `find` and `git` are there: the question SPEC left open — bundle a known-good
  toolchain per platform, or use the user's — is answered "the user's", and the
  sandbox's tool-directory-only `PATH` that made `fs_read`, `fs_list` and
  `fs_search` necessary is gone. They stay anyway, and each reason is a property
  `shell` cannot have:

  * **They do not prompt.** `shell` declares `mutating = true` because a shell
    command can do anything, so under the default `safe` every `ls` and `grep`
    costs an approval card. The read tools declare `mutating = false`, which is
    the only place "reading my own files needs nobody's consent" is expressed.
    Per-call classification would say it better; it is unbuilt, and until then
    these tools are what says it.
  * **Shape is the product.** `fs_list` summarises a directory past 200 entries
    rather than spending a context on 4,080 filenames (N82); `fs_read` pages
    with a notice naming the offset to continue from, and reports a binary
    file's type rather than dumping bytes; `fs_search` groups hits by file,
    newest first, and bounds itself twice, saying which bound stopped it.
  * **They are path-checked.** Each declares `paths = ["path"]`, so the client's
    tool host resolves the argument against the account's surfaces before the
    tool runs (D57). `shell` cannot be, so these are the only checked way to
    read.
  * **They are separately grantable.** A role can allow `fs_read` without
    allowing a shell or an interpreter.

  `fs_list` is also how the working-directory and attachment chooser lists
  anything: `/api/browse` dispatches it by name.

- **D60 — Opening a session reads and builds only what the reader can see.** Two
  costs sat on the open path and neither was visible content. On the server,
  `EventStore.read` fetched every row — including one `response_chunk` per
  streamed delta and a `request` snapshot of the whole history per step — while
  `project()` discarded both. A projection read now asks for the four kinds it
  can use (`PROJECTION_KINDS`, through the `(branch_id, kind)` index), and the
  image route asks only for `tool_result`. The log is still complete and history
  is still *derived*; this is a read-side filter, not a stored projection, and
  the audit/admin views keep the full read. On the client, `replay` built every
  card's arguments, result, diff and reasoning body even though a reopened
  session stages none of them. The row and its one-line preview/outcome stay
  eager — they are the glance — and the detail is built by `revealDetail`
  through the card's `_reveal` on first open, before it enters either home (the
  live stage or an inline disclosure). `rememberScratch` is
  the one result-side effect that stays eager: a later `fs_read` of a scratch
  path needs the whole transcript's origins even when the card that wrote it was
  never opened.

- **D61 — The session list's order and its pins belong to the server, and "last
  used" is the log's last event rather than a second clock.**

  **The order is a query, not a sort in the browser.** `list_for_account` caps
  at fifty. Sorting those fifty by `created_at` and calling the result
  "recently used" is a different fifty from the fifty most recently used: it is
  correct-looking until an account outgrows the cap, which is exactly the shape
  the search had before `?q=` moved server-side (D52). So `?sort=used|created`
  is a closed set the route validates, the store turns into one of two `ORDER BY`
  fragments, and the client draws what arrives. The same rule retires the
  client's own `rows.sort(...)`: two orderings over one set of rows is one
  ordering that will disagree with the date headings drawn beside it.

  **Pinning is a column, and a PATCH field.** A fourth state on `agent_sessions`
  after open, closed and removed, and for `removed_at`'s reason it is server-side:
  a pin that holds on the laptop and not the phone is not a pin. It has to reach
  the server anyway, because only the server can order before the cap. A field
  on `PATCH` rather than a route of its own — unlike removal — because a pin has
  two values and the client can state the one it wants; `{pinned: false}` is a
  statement no "unpin" route could make differently. The ordering puts
  `pinned_at IS NOT NULL` first and then applies the reader's chosen date, so a
  pin never sinks as it ages; within the pinned section the same date ordering
  applies, which is why the timestamp is not used as a rank.

  **"Last activity" is derived, not recorded on open.** The tempting
  alternative is a `last_opened_at` written by every `GET
  /api/sessions/{id}`, so that reopening a session lifts it. It was declined for
  three reasons. It is a *second* clock: retention already has a definition of
  when a session was last touched — the newest of its creation, its newest
  event and its closing — and two definitions of "recent" in one table will
  drift. It writes on a read, which turns opening a transcript into a mutation
  of the list you are about to go back to, so the row moves under you. And the
  word would then be wrong in the other direction: a session you glanced at is
  not one you used. So the listing reuses the retention expression
  (`_LAST_ACTIVITY`, one string shared by both queries), and the cost is
  accepted and named: **reopening a session does not lift it; sending a message
  does.**

  **The choice of date is per browser.** It is `localStorage`, beside the rail's
  width, and deliberately not on the account: it says how this list is being
  read, not a fact about the person — the same distinction that keeps the rail's
  width in the browser and the theme on the account (D53). The pin is the opposite
  case and lives on the server, which is the whole difference between a
  preference and a fact about the list.

- **D62 — A run's live step has one stage at its foot, and a step change
  crossfades it.** The timeline's rows are the chain; the run's one **stage**
  at the foot shows the step the turn is on. New rows are inserted *before* the
  stage, so the chain and its rail grow upward out of a card that stays put. The
  stage is one fixed height (`--step-h`, `min(40vh, 420px)`); the stage owns the
  border, panel and radius, and the tool card or thinking block inside it is
  content. A step change is two opacity transitions over the same place — the
  incoming detail enters transparent, the outgoing one leaves — and the old
  node is removed after the fade. The stage's box is not touched by a step.

  **A picture shrinks to the card instead of scrolling.** An image result takes
  the height the arguments and the caption leave and is contained in it, rather
  than carrying the 420px cap it used to. The card's height is fixed, so the
  alternative was a scrollbar over the only part of the result there is. The
  cost is scale — a large screenshot is shown smaller than its pixels, and a
  tall one is small — and the picture is still bounded by the card's width, so
  it cannot widen the transcript.

  **Why not a fixed-height card under each row for the live step?** That was the
  first fix, and it removed the *size* difference but not the *motion*: every
  step still mounted one card under its row and folded another away, so the
  transcript moved for 150ms on every swap and the reader's place moved with it.
  A crossfade between two cards at different document positions cannot stay in
  one place; a single stage can. Once the stage exists, the only height a step
  adds is its one-line row, above the card; the card itself is not resized.

  **A fixed box is necessary and not sufficient: the foot of the transcript is
  held, so that the card stays put.** The stage is the last thing in the
  transcript, so its foot *is* the transcript's foot, and the row inserted above
  it is real height. Following that with `glideToTail` left the card a line lower
  than it had been and walked it back over the next few hundred milliseconds —
  a row's height of motion on every step, the jerk this entry was built to
  remove, arriving through the scroll instead of through the card (N154). So a
  step arrival
  *holds* the tail (`grow`'s `hold`) in the frame the row lands, and the row's
  own height runs from nothing to its line over 200ms with the foot held on
  every frame — including its padding, because a border-box row floors at its own
  padding and a height alone would still step the chain by 8px. The rows above
  slide up by exactly one line, the rail's spine grows with them, and the row
  comes out from under the card's top edge: the stage is opaque and later in the
  same grid, so it covers the content the row is too short to hold. The stage
  opening takes the same hold, so the card opens upward out of the composer
  instead of growing past the fold and drifting back. The glide stays for prose,
  where a token arrives with no frame to snap to. **The cost:** for those 200ms
  the arriving row is shorter than its text, so the part behind the card cannot
  be read or selected, and the scroll is held rather than left to the reader — a
  wheel up flips `followTail` synchronously (N141), so it is handed back within
  a frame.

  **The stage is only the live step's home.** A history row's detail is mounted
  under that row when pressed, not moved to the foot; a detail is in exactly one
  place, and `pressRow` decides which (D64). The stage is not left open at the
  end of a run: when prose starts, it folds into a **reserved blank** and the
  reply is written into the blank, so the answer does not begin below a card
  that has nowhere else to go. That fold is safe because the blank holds the
  card's height; without the reserve it would be the H-shaped jump this entry
  exists to remove (D64).

  **The stage appears with the first detail**, so the first step of a run is one
  card-height addition; every later step is a row. Pre-reserving the stage would
  show an empty panel before the first step, so the boundary is accepted and
  named. **A short conversation sits at the foot of the transcript**: the log's
  first child takes the free space with `margin-top: auto` while the content is
  shorter than the window, so a new chat begins beside the composer and the stage
  is at the bottom from its first step; once the log overflows the margin is zero
  and the scroll range is the content's own. Without that, a short turn's card
  floated halfway up an empty page. `prefers-reduced-motion` makes the crossfade,
  the row arrival and the fold instant. A blocked call keeps its buttons visible
  because the approve/deny row is outside the scrolling body, which is N89's
  lesson applied to the card. See D41 for the row that owns the detail and D44
  for the run.

- **D63 — A turn belongs to its session's socket, so the client keeps a view per
  open session and the rail grows an Active section above Pinned.** The client
  had one `socket`, one `#log` and one set of turn globals. `resumeSession`
  closed the socket before opening the next one, and `ws.py` cancels the turn in
  the socket's `finally`: clicking another row was a Stop, even though nothing
  on screen said so. The owner is the socket, so the fix is one socket per open
  session — not a second meaning for `interrupt`, and not a server-side detach
  that would let a turn burn budget with nobody able to watch it.

  **A view owns what a turn writes into.** Its socket, its transcript nodes, the
  open agent bubble, the reasoning row, the work run, the tool cards and their
  rows, the scratch origins, the reader's scroll and prompt cursor, the
  branch's directory, attachments and tool selection, its usage frame, and the
  rail state (running, unread, phase, detail, start time). The module-level
  names the renderers use are swapped for the view being drawn — `withView`
  around a background frame, and a stash/load on a switch — so `neuman.js`
  keeps its single-view shape instead of every renderer growing a view
  parameter. The visible view's nodes live in `#log`; a hidden view's live in a
  detached holder and are moved, never rebuilt.

  **Nothing is replayed on a switch, and that is the point.** The first shape of
  this plan buffered frames and re-rendered on return. It would have landed on
  a reconstruction: the last complete reply flashing into place before the live
  step staged over it, or the whole history redrawn and the reader's place in it
  lost. A running session has to open on the step it is on — the live tool card,
  the thinking card, the streaming answer — with the history above it exactly
  where it was left. Moving the nodes keeps the stage, an open detail, a chosen
  scroll position, the tail reserve and its pin, and the streaming text without
  touching the renderer. A running view is pinned to its live edge on open
  because that is what the switch asked to see; an idle one restores where it
  was. `#log` stays the one scrollport, so the geometry, the live stage and the
  reserve from D62/D64 are unchanged.

  **Active is the account's working set, and it is above Pinned.** A session is
  in it while a turn is running in it, while a reply is newer than the last time
  somebody looked at it, or for the window the account set — `active_minutes`,
  30 by default and 0 for keep nothing, labelled **Keep sessions active for** —
  after it went idle: the later of the last thing done in it and the last time it
  was opened. A turn in flight does not age out while it runs; its final event
  advances the clock when it ends. *Amended by D175.* Membership is the core's
  answer, from `GET /api/active`, so every window and every device draws the
  same list; this window contributes one word, `open`, for the session it has
  on screen, and `idle` for the rest. That is not an arrangement of history,
  which is what Pinned and the dates are, so it goes first. The row is two lines:
  the title keeps the rail's width, and a state line beneath it carries a dot, a
  word and what the turn is on. The one clock is on an `idle` row, right-aligned:
  the time left before the account's window removes it from Active, sent by the
  core as `idle_until` so every window shows the same figure. `open`, `running`,
  `needs you` and `finished` carry no clock; how long a turn has been running is
  answered by opening the session. *Amended by D175:* the earlier rule said
  there was no clock at all, which kept a row from ticking at nothing, but left
  the new idle-start boundary invisible. `thinking` and `running` breathe in the
  accent, `needs you` is amber and says what it is asking for, `finished` is
  green and reads `reply ready` until somebody reads it; the word carries every
  state, so the colour is never the only signal. The section heading carries the
  count that matters — one needs you before two running — and the folded rail
  carries a count on the grip, because that is the one surface left when the
  list is out of sight. That count leaves out the session on screen: its
  transcript is already the indicator, so folding the rail on a turn this
  window had just started used to put a number over the arrow for work in plain
  sight. It keeps that session's *other* work — a branch parked behind the one
  being read, or a turn another window is running in it — which has no surface
  on the transcript. So the badge and the heading can differ, by exactly the
  session the reader is looking at.

  **The order is the person's last prompt, not the conversation's progress nor
  the opening.** A row sits where the newest `user_message` in it puts it.
  Sending a prompt — or steering a turn — lifts the session to the top; clicking
  an old session adds it to the working set without moving it, and a tool call,
  a response or a turn ending never reorders rows. Two sessions working in the
  background keep the order the person's prompts left them in. The clock that
  keeps a session *in* the set is separate: it runs from the last thing done
  (`last_activity`) or opening (`read_at`), so opening keeps a row in the set
  and starts its idle window, while a long turn stays active until its final
  event lands. Two clocks, because they answer two questions; collapsing them
  either let agent work or a click reorder rows, or started the idle window at
  the last prompt. *Amended by D175.*

  **Unread is the account's, like everything else here.** `read_at` is a
  watermark on the session row: a reply is unseen while a `response_final` in
  the log is newer than it, so `finished` is derived rather than stored, and
  opening the session — in any window — moves the watermark. That is what makes
  a reply read on the phone stop being unread on the laptop on the next poll. It
  is a write, so it is a route (`POST /api/sessions/{id}/read`) rather than a
  field: nobody marks a session unread, which is the same distinction that makes
  removal a route and a pin a field. A reply that lands in the session already
  on screen marks itself read, because somebody is looking at it.

  **A view is kept warm for a window after it stops being live.** Dropping an
  idle view the moment the reader looked away meant every return was a `GET`, a
  rebuild and a scroll position lost. The fix is not a second cache but a
  lifetime: the same `active_minutes`, 30 by default and 0 for keep nothing,
  bounded at a day. It is an account preference like the palette (D53), because
  it says how the person works rather than how this browser is set up — but here
  it governs **memory**: which transcripts and sockets a window is willing to
  hold. It does not decide what the rail lists. That is the core's answer, and a
  session the core has aged out is gone from Active in every window whatever
  this one still has in memory. A turn running and a reply nobody has read are
  exempt from the sweep, because neither is a time since use and a clock is not
  an answer to either. A parked view keeps its nodes and loses its socket, since
  an idle session has nothing to listen for; a sweep retires what has expired.

  **Lifecycle is where the cost is bounded.** Switching away from an idle view
  closes its socket and drops its nodes; there is nothing to preserve, and an
  Active section that kept every session ever opened would be a tab bar with no
  close. A running view keeps its socket, so the server's cancel-on-vanish rule
  still means what it says: the reader left, the turn did not. A turn that
  finishes in the background closes its socket, keeps its transcript, and stays
  active as unread until it is looked at. A view waiting on an approval keeps
  its socket, because the turn is blocked rather than merely alive. Clicking New
  session keeps every running and unread view and opens the hero. Removing a
  session is the one deliberate cancellation.

  **The socket owns the turn's life; the branch admits only one.** The socket
  staying open is what keeps the turn alive; a page unload closes every socket
  at once, so a vanished client still cancels every turn it owned. What a second
  window may not do is start a *second* turn while the first is running. The
  branch is the unit that admits one turn: `Services.turns` registers branch → running
  turn, `turn_in_flight` consults it on any connection, and a turn that finishes
  removes only its own entry. Without that, the second turn's first request
  projects the first turn's assistant message before that turn has written its
  `tool` replies, and the provider refuses the half-answered history — then
  refuses every later request on the branch for the same reason (N179). The
  registry also answers which account is running where, which is what the
  overview reports. It does not widen what a window can see: a turn running on
  another window's socket is reported to the operator and refuses a second turn.
  *Amended by D113:* the second window may now hold a transcript of it — a
  socket that asks where to resume is a watcher on the branch — but the turn's
  owner is unchanged, so watching still does not admit a second turn and still
  does not keep the first alive. *Amended by D119:* the owner is no longer a
  single socket. The turn belongs to the branch while at least one socket is
  attached; any of them may steer or stop it, and the last one leaving is the
  Stop. Watching still does not admit a second turn. *Amended by D147:* the
  cancellation is the server's, not only the removing window's: removal stops
  every turn in the session on every device, and a removed session admits no
  new one.

  **The rail reports the account's work, not only this window's.** What a window
  holds is its own — views, sockets, transcripts, scroll, composer — but what is
  *active* is not: a turn belongs to a branch and the branch to the account, so
  the core is the only side that can answer it, and it gives one answer for
  every window and every device. `GET /api/active` composes it from three facts:
  the in-memory turn registry, the session's last activity, and `read_at`, which
  opening a session moves and which also decides what is unread. The rail draws
  that list in that order and adds `open` to the one it has on screen. The row
  is a pointer and not a transcript: clicking it opens that branch from the
  projection, which is the log so far, and the live step and the streaming text
  stay on the branch's socket, which opening the row is what joins (D113). **The prompt is the exception, and
  answering it is the point.** A blocked call's card is served on
  `GET /api/branches/{id}/pending` — the tool, the arguments the model asked
  for, and the preview the write resolved to — so the window the person happens
  to be looking at can answer it. The preview is *carried* from the wait and
  never re-derived: resolving one is a second dispatch to the human's machine,
  and a second one could describe a different write than the call the verdict
  applies to. That is also why it lives in the inbox rather than the log — a
  preview is an act that did not happen, and an entry for it would make the
  record claim two writes where one occurred. The verdict is the account's and
  the inbox is the branch's, so any socket on the branch can deliver one; the
  card opens one if this window has none, which also makes an approval
  recoverable after a dropped connection. When the verdict lands elsewhere the
  buttons go, because a card still offering Approve and Deny for a decided call
  is N89's bug in a second window. A session this window *does* hold is folded
  into its row rather than drawn beside it, and its phase comes from its frames
  because those are strictly finer than a four-second snapshot — two answers to
  one row is how a rail starts to flicker. The alternative was a
  `BroadcastChannel` between windows, refused for the reason `removed_at` was
  moved out of `localStorage`: true of one browser, false on the phone, and
  wrong again after a reload.

  **One race is closed in the send path, not left to luck.** A message typed in
  one session can wait on a connection while the reader opens another; the send
  therefore names its view's socket and marks the view running before it waits,
  so the message cannot be delivered to the session that came second and the
  view cannot be dropped as idle while its handshake is in flight. The
  composer's directory, attachments, tool selection and usage are per view for
  the same reason: they describe the conversation the next message will run in.

- **D64 — A fold reserves the tail, and a history row opens in place.** The
  stage fixed the live step swap and made the card a singleton. That was wrong
  in two ways the reader feels: a press on an old row moved that row's detail to
  the foot and scrolled to it, so history could not be inspected where it lives;
  and the finished turn's last card stayed open, so the answer began below a
  card that had nowhere else to go. The final shape is a hybrid. The live step
  is the stage (D62); every other row is a disclosure under itself
  (`openInline`), and `pressRow` is the one dispatcher. A detail is in exactly
  one home, `_mounted` is `"stage"`, `"inline"` or null, and the node is moved,
  never copied (D32).

  **The end of a run folds the stage into a reserved blank.** The blank is a
  zero-height element at the end of the transcript; every append goes in front
  of it. When prose starts, the stage's height is added to the reserve and the
  card folds; the reply bubble is appended after the run, is flush with it (the
  10px column gap is itself a height the reserve has not funded yet), and is
  written into the blank. The invariant is a **height**: the span from the first
  content child to the last, plus the reserve, is held constant. A position
  cannot be used — a short transcript is bottom-aligned by
  `#log > :first-child { margin-top: auto }`, so the reserve's top is pinned to
  the window and does not move when the content shrinks. `settle` keeps the pin
  through the frame the fold starts on, when the target is exactly zero and the
  card has not moved yet; dropping it there was the first bug (N155). Content
  growth consumes the reserve by exactly its height; when the reserve reaches
  zero the ordinary tail-following takes over. A reply shorter than the blank
  leaves the transcript above the composer, so `done` closes the remainder with
  `releaseReserve`.

  **Two scroll states need two mechanisms.** A short transcript has no scroll
  range to clamp, so the reserve grows frame by frame as the card shrinks and
  the auto margin stays still. An overflowing one does: if the reserve is a
  frame behind the card the browser clamps the scroll position by the height the
  card has already lost, so the card must be funded *before* it shrinks and the
  fold must not settle until it is out of the grid (N155). The reply bubble's
  first token is held until that fold lands, or the first line would ride the
  card's moving bottom edge up its whole height. The log has
  `overflow-anchor: none`, and its scroll listener reacts to an upward
  *direction*, not to distance: a clamp from a layout change is not the reader
  leaving the tail. `prefers-reduced-motion` makes the fold, the release and
  the crossfade instant.

  **The wait is not a transcript event.** `waiting` is a state; the rail carries
  it, the composer's Stop button carries the clock, and no line arrives and
  leaves in the log (N151). **A reopened session has no stage**: every row is
  history, so every row opens in place; the live stage exists only while a turn
  is running.

- **D65 — The person gets a prompt tier, ordered by specificity rather than
  authority.** Three tiers of prose can steer a turn, and the middle one was
  missing: the operator's prompt speaks for the appliance, the working
  directory's `AGENTS.md`/`CLAUDE.md` speaks for the work, and nothing spoke for
  the person. A style preference — "keep replies short, bullets for steps" —
  therefore had to be repeated in every session, or written into a repository's
  conventions file, which applies to everyone who works there and is not where
  one person's preference belongs. Every comparable tool already has this tier:
  Claude Code at `~/.claude/CLAUDE.md`, Codex at `~/.codex/AGENTS.md`, Cursor's
  User Rules, ChatGPT's custom instructions.

  **It is one more section, never a replacement.** Open WebUI's per-account
  field *is* the system prompt for that account's chats; copied here it would
  drop the identity sentence and the untrusted-output rule, which are the two
  things a generated prompt cannot lose. So the account's text sits between the
  operator's and the project's, before the computed reach, and the section says
  where it stands: above the operator's general house style, below the project's
  conventions for this directory. Specificity is the ordering, not authority —
  the operator's real authority is policy, which is structural, and its text is
  context and voice. The precedence is stated rather than left to the model
  because instruction density degrades adherence (IFScale measured the best
  frontier models at 68% on 500 simultaneous instructions, with a bias toward
  earlier ones) and because resolving conflicts by declared priority is the
  premise of the instruction-hierarchy work.

  **Trusted, but not a boundary.** It is not wrapped in the untrusted
  delimiters, unlike the project's text: the user is the principal this
  appliance acts for, the text is theirs, and wrapping it would tell the model
  to disregard the preferences the field exists to deliver. That is not a claim
  that a browser session is as trustworthy as a root-owned file — this is the
  first persistent prompt text writable from a session cookie, and a stolen one
  could plant text that applies to every later turn. What bounds it is what
  bounds everything else: every dispatch is re-gated against live policy, so the
  worst case is in-reach behaviour, not reach. It is not audited (D8: the chain
  is appended by core operations, and this is a preference), and it does not
  need to be — the text appears verbatim in the system prompt of every request
  the harness logs, which is where a reader would look for it.

  **Bounded at 2,000 characters.** Roughly 500 tokens, and part of the fixed
  prompt measured from the request skeleton and subtracted by `_prompt_budget`
  (D146), so it cannot by itself make the arithmetic wrong on any window. The
  route answers
  400 with the limit and the column's CHECK is the backstop — one number held
  together across the store, the markup, the client and the migration by a
  test. No per-session copy: the chat itself is the per-turn override, and two
  places to set one thing invites drift. No operator switch to disable it, and
  no model-written memory: each would be its own decision, and neither is needed
  for the preference this exists to carry.

- **D66 — The thinking card is read on a clock of its own.** The card used to
  re-render once per animation frame and follow its tail instantly, which is the
  right rate for a crossfade and the wrong one for prose. A thought streams at
  sixty updates a second; the eye cannot parse that, so every token reads as a
  small disturbance rather than a phrase, and every new line moved the card 22px
  in one frame — the "jumping line by line" that smoothing a scroll cannot fix,
  because the jump is the size of the smallest thing the browser can lay out.

  **Content moves on a reading clock, position on a rendering clock.** Text is
  released in whole-word chunks — about one line at the card's measure, so ~60
  characters — every 200ms, and each chunk blooms in over 260ms. The position is
  eased underneath it by an exponential in *time* (`1 - e^(-dt/τ)`, τ 140ms), not
  a per-frame constant, so the motion is the same on a display that refreshes at
  a different rate. A wheel up inside the card still hands the scroll back to the
  reader, compared against the position this code last wrote rather than against
  "is it at the bottom" — an eased follow is never at the bottom while it is
  moving, which is N141's lesson applied one scale down.

  **The live path appends, and that is load-bearing.** A bloom only works if the
  nodes already on screen are left alone: a renderer that clears its container
  replays the animation on every node on every update, so the card shimmers
  instead of settling. So the live thought is built by appending, and
  `settleThought` draws the finished thought once with `renderMarkdown` — which
  is where a list or a table the live path showed as prose becomes the block the
  model wrote. A fence cannot wait for that: its prose form is backticks and
  unformatted code, which is unreadable for as long as the model is thinking, so
  the append path carries a small line machine that opens the same
  `<pre class="md-code">` the settled card draws (N198). Lists, headings and
  tables still wait for settle: their marks are noise, but the words remain
  readable; code's marks are the content. A live code block is monochrome, and
  the settle render is where those blocks appear and where code gains its
  syntax colour.
  For prose nothing changes at settle, so the swap is invisible. One consequence
  worth naming: a markdown marker split across two chunks stays literal until
  the thought settles, where the old renderer corrected it within a frame — and
  a fence marker split across chunks is held until it can be recognised rather
  than shown as prose.

  **The lag is not tunable away, so it is paid for with the bloom.** The tail is
  the maximum scroll position, so a follow can never lead it; every pixel of
  smoothness is a pixel of the newest text sitting below the fold. Measured on
  the mock-up this was chosen from: τ 60ms moves on 64% of frames with a 40px
  lag, τ 200ms 96% and 58px, τ 300ms 100% and 69px. τ is therefore chosen against
  the fade rather than against the scroll — land the follow inside the 260ms
  bloom and the reader never sees the text it is still catching up to. Chunk
  size does not buy smoothness either: the tail steps in *lines*, so chunks
  under a line change only how the text appears, and chunks over one make each
  step taller (240 characters measured a 116px lag).

  **A backlog is skipped, not crawled.** If a tab was hidden or the model
  outran the clock, more than four chunks of text can be queued; the surplus is
  dropped rather than played back, because nobody read it, and the settled
  render still has every character.

  **What this deliberately does not do.** A sticky opening line and bionic
  reading were both built in the mock-up and left out here. Sticky needs its
  header to be *one line* — a sentence-sized header fills its own paragraph and
  never pins — and it fights the band for the top 30px, which costs it most of
  the window it would be visible for. Bionic spends an element per word on the
  render path that appending had just made cheap, and it spends bold, which
  already means `**emphasis**` here.

- **D67 — The client's local account is the executor, not the principal.** The
  dispatch RPC names no account from the client side. `hello` carries the two
  facts the core cannot learn from the session — the home directory on the
  machine that will run the tool, and the tools that installation can run — and
  the principal is the session's, resolved against the host's directory at login
  (D16, D56). The local account that holds the client process is where the reach
  comes from; its name is not an identity Neuman checks, and it need not match
  the account on the appliance. A Windows or macOS client has no Linux account
  name to send, and a workstation whose local account is spelled differently is
  the same person.

  **The password is the binding, and the core cannot attest the uid.** Whoever
  can log in as the account holds its session; the server cannot see which local
  account executes the dispatch. That was already true across two machines — two
  matching names prove nothing about two uids — and it is the limit the security model
  states rather than hides. A stronger binding is an enrollment (a key the client
  proves), which D58 considers and does not take.

- **D68 — Runtime configuration is Neuman's, not Nix's.** The policy/model
  baseline, the prompt and every administrator change live in the database:
  `settings` holds the baseline and the prompt, `accounts`/`groups` hold the
  people and their membership, `policy_grants` holds the role grants and the
  overlay remains the last policy layer. There is no seed. A fresh database
  starts with an empty baseline and an empty prompt, and the first
  administrator, created over the local socket, makes everything else in the
  administration page or with `neuman-admin baseline set`. An admin adds a
  user, changes a role, adds a provider or model, or replaces the prompt
  without rebuilding anything: policy is re-read per step, the catalog per
  turn, and the prompt on the next turn. Deployment settings — bind, TLS,
  database URL, paths, the accelerator — stay in the module and the
  environment, because changing them is a process restart, not a policy
  change. *Amended by D78:* which local models run is no longer a deployment
  setting; it is the baseline's, like any model. A baseline write bumps every account's policy generation; the panel
  and the local socket are two transports over the same operations (D9).

  The module used to seed the baseline and the prompt on first boot, under
  `services.neuman.bootstrap`, so an appliance installed from Nix came up
  configured. It was removed because a seed read once is a second source that
  stops being true after the first edit, and because the declarative copy was
  buying nothing an operator could not do in the panel — while costing a
  confusing rule (a seed added after first boot is silently ignored) and a
  catalog that existed only at evaluation time (D76).

- **D69 — The overview reports identity, and labels every value with when it
  was read.** The operations card answers "which code is this, how long has it
  been up, is anything disagreeing with itself" — not "how many tools are
  loaded". A count of the registry cannot change without a restart, includes
  diagnostics no user can see, and says nothing about what an account may call
  because gating is decided per dispatch, so it was three ways misleading as a
  headline; it belongs beside the policy chooser, where a grant makes it mean
  something. Two consequences are load-bearing. The build shown is
  `NEUMAN_BUILD_ID`, the same value stamped into every turn's audit entry, so
  the card and the chain answer "which code served this turn" with one fact
  rather than two. And the schema is reported as a pair — applied and expected
  — so a migration that did not apply is a disagreement the client can draw,
  rather than one number the reader has to already know the right answer to.

  Uptime is measured on the monotonic clock and carries the wall-clock start
  beside it: an NTP step must not be able to make an appliance look fresher
  than it is. Anything the card cannot check cheaply is shown with the time it
  was last checked rather than as a bare value, because a number with no
  timestamp is a rumour — which is also why the card is not polled yet rather
  than polling and saying nothing about when it last succeeded.

- **D70 — Usage is read from the ledger for the roster and from the log for a
  session, and money waits for a per-call record.** Three questions, three
  records, and none can answer another's: `usage_daily` holds a settled and a
  reserved total per account per day, so it is what the Usage section draws for
  today, for the trend and for the cap; `session_events` holds the provider's
  own `usage` on every `response_final`, so it is where a conversation's token
  total is summed from, because the ledger has no session in it. "Last call"
  is the latest day row's `updated_at`, read over the whole ledger rather than
  the trend window — an empty fortnight is not the same fact as no call ever —
  and every reservation moves it.

  **Cost and per-model are deliberately absent.** Neither is in the ledger, and
  summing them out of the event log would be a figure recomputed at today's
  declared rates and lost when a session is purged, drawn beside a total that
  is a real measurement. The right home is a per-call usage record — account,
  session, model, tokens in/out/cached, cost and whether it was estimated —
  written when a call settles, with `usage_daily` as the rollup the cap
  enforces. D37 already names a cost column on the ledger as where a surviving
  figure belongs; a call row is that column plus the model. Until it exists the
  tab shows tokens only, which is what the ledger can defend.

  **The ledger is not yet complete.** Summarisation calls are made by the
  context manager, which drops the usage chunk and never reserves or settles,
  so compaction spends tokens that reach neither the ledger nor the event log.
  The card says so rather than inviting the reader to trust a total that is
  slightly low. Metering that call belongs with the per-call record, not after
  it.

- **D71 — The account is the unit, and its page is a view swap.** The Accounts
  section is a searchable, server-paged roster; opening one account replaces the
  list with that account's page — Overview, Policy, Tools, Limits, Usage,
  Sessions — and Back, or Accounts in the rail, returns to the same search and page.
  An expanding row was
  rejected because the detail is a policy editor, a tool matrix and two
  histories at once; at five hundred accounts an expansion would push the list
  off the screen and turn "the next person" into a scroll hunt. The list asks
  for a page rather than the appliance (`?q=&limit=&offset=`), and groups,
  today's tokens and session counts are single queries over that page. The
  row's Today column is a token count and not a share of a cap, because the cap
  is composed policy and composing it for every row would put fifty policy
  reads behind one table; the account's own page composes once and shows the
  cap there.

  **Policy is read as the set in force; exceptions are edited as deltas.**
  Policy, Tools and Limits are read-only views of the composed result until the
  operator presses "Add exceptions", and a save writes only the difference from
  what the layers below give: a list field writes `extra`/`remove`, and a scalar
  is written only when it differs from the inherited value. A field left alone
  is carried forward from the overlay as written, so saving one field still
  cannot clear another. `only` is reserved for an explicit pin — a statement
  that the field stops following its roles — rather than
  being the ordinary spelling of an edit. Writing the whole effective policy
  would freeze every field on the first save; writing `only` for every touched
  list would do the same for that field.

  **The create form is a dialog.** It was a permanent card taking a third of
  the tab for a task most visits do not perform, which is also why the list had
  less width than it needed. The same dialog shape carries a password reset and
  the group checklist, so the three account mutations a visit actually makes do
  not each need a different corner of the page.

- **D72 — The baseline is edited by layer, and a save is conditional on the
  document it read.** The old Policy tab put defaults, roles, users, providers,
  models and the prompt behind one textarea. Each layer now has its own place —
  Roles (with Defaults and grants), Models, Providers, Prompt — and the
  baseline's `users` entry carries only role assignments; per-account changes
  are overlay exceptions, not a second baseline editor. The sections are still
  one JSONB document in `settings`, so a form writes
  the whole document plus the copy it started from; the server's `UPDATE … WHERE value = expected` refuses a stale
  write with 409 rather than merging, and the client reloads. A read followed by
  a write would let two tabs both start at version N and the second erase the
  first's role without either seeing a conflict.

  **A fragment's unset scalars are not empty ones.** The role and defaults
  editor carries an inherit option per scalar, because a scalar overrides: a
  missing one inherits from the layer below, and writing it as a value silently
  changes every account the layer reaches. A list carries no such toggle. A
  baseline list only adds (subtraction is the overlay's), so an empty list and a
  missing one compose alike; the form writes a list only when it grants
  something, so provenance never names a layer that added nothing.

- **D73 — A role is the ordinary grant; an account's own override is its final say.** An
  account holds roles either by declaration on its entry or through a group
  grant, and the account page's Roles card is where the first is added or
  removed. A role that arrived through a group is removed on the group, not by
  deleting a name the account does not hold; an account's own override replaces
  what its roles give for that field (D87). The
  baseline's `users` entry carries only role assignments; `users[].policy` was
  removed because it was a second authoring surface that could override roles
  without a visible diff. The panel writes account-level changes only to the
  overlay. A role can be
  renamed:
  the baseline key, every declared reference and every group grant move
  together, because a grant left on the old key is a silent revocation. Policy,
  Tools and Limits show where each field comes from, and their controls are
  disabled until Edit is pressed. The Roles tab's "Inherited by" column
  is the blast radius — declared names and groups — so editing a role shows who
  will receive the change.

  **Onboarding assigns roles before the account exists.** The create form
  chooses starting roles and groups; the server composes a draft from the same
  layer order, rejects a role set that disagrees on a scalar, and writes the
  account, its group memberships and its declared roles in one request. The
  preview is composed server-side rather than in the browser: a second
  composition path would drift from `source.py`, and the panel would show a
  policy different from the one it stores.

  Why: assigning a role and then editing every permission on the account is two
  ways to say the same thing, and when they disagree the panel cannot say which
  one the operator meant. The split here is the one the mature systems converged on: Kubernetes permissions are purely additive and
  have no deny, AWS makes a deny explicit and loud, Salesforce permission sets
  only add to a profile, and Keycloak shows direct and inherited mappings side
  by side. None of them presents "edit every permission of this person" as the
  primary workflow; granularity comes from composing small roles, not from
  editing the person.

- **D74 — The product is two programs; the NixOS appliance is a distribution.**
  `neuman-server` is the Linux service around Postgres; `neuman-client` is the
  executor, UI and browser on the human's machine. The NixOS module and the
  Neuman appliance image are deployment channels, not the architecture. The
  client is the front door — it serves both the chat and admin UI — so a
  server-only install is administered by `neuman-admin` over the local socket
  or SSH. Deployment settings stay in Nix/environment; runtime policy stays in
  Postgres (D68). Windows is out of scope until a customer asks; it is not a
  platform the current host seam pretends to support.

- **D75 — The macOS client is a native arm64 package, not a Nix install.**
  Apple silicon only, macOS 14 or later. The artifact is a signed and
  notarised `.pkg` with two per-user LaunchAgents (the executor and the browser
  host) and a bundled Python runtime; it does not require Nix, Python or a
  terminal on the customer's Mac. Chrome or Chromium is needed for `browse`;
  without one the window falls back to the default browser and `browse` is left
  out of the advertised tools (D108). Nix remains the Linux/appliance build and
  a reference build for CI. The client's state is under
  `~/Library/Application Support/Neuman`, and its browser bridge is a Unix
  socket under `$TMPDIR`, not `XDG_RUNTIME_DIR`. The server stays Linux.

  **How it is built.** `deploy/macos/build.sh` assembles a `Neuman.app` in
  `/Applications` holding a Mach-O launcher, the client, the tools, the
  manifests, the UI and a pinned `python-build-standalone` CPython 3.12 whose
  SHA-256 is checked before extraction; it installs two per-user LaunchAgents
  (`dev.neuman.client`, `dev.neuman.client.browser`) and `neuman-client` /
  `neuman-browser` shims in `/usr/local/bin`. Every Mach-O is signed with the
  hardened runtime and the app is signed last, then the `.pkg` is signed and
  notarised. The bundle is not decoration: it is the stable code identity TCC
  and an MDM Privacy Preferences Policy Control profile can grant Full Disk
  Access to, and the unit a `.pkg` replaces in one step.

  **launchd has no `RestartPreventExitStatus`.** The service wrapper maps the
  client's exit `2` ("not signed in") to `0` so launchd does not loop on a
  login that cannot happen, and leaves every other non-zero exit for
  `KeepAlive`; exit `75` is the client's own update restart. The wrapper also
  gives the agent a Homebrew-aware `PATH` and a log under
  `~/Library/Logs/Neuman`, because a LaunchAgent inherits launchd's environment,
  not a Terminal's.

  **No self-update in v1.** Replacing the app is a signed `.pkg`, which needs an
  administrator's consent and cannot be a button in the window a model's output
  renders in — D111's own rejection of a privileged helper. The running client
  still notices its build id changed and exits `75` at its next idle moment, so
  an upgrade never kills a job. The cost is that macOS releases are installed
  by a person, not overnight, and the version banner says so, links to the
  download page, and never shows an `apt` command that does not exist.

- **D76 — The presets are data the server ships, and it holds entries to them.**
  The providers and models Neuman supports are JSON under
  `neuman_server/presets/`, one file per entry, validated against
  `contracts/schemas/presets.schema.json` and refused whole at startup if any is
  wrong — they are part of the release, so a bad one is a broken build rather
  than a missing tile. The administration page offers them as tiles: a provider
  is added with its key, a model by choosing it on a provider the appliance has.

  An entry added from a preset records it (`preset`), and D39's split follows it
  into the database. The facts — the provider's id, the window, vision, the
  reasoning dialect and the levels a route forwards, a preset provider's URL —
  are refused on any baseline write that contradicts them, whichever route made
  the write, and re-applied at every startup, so a fact corrected in a release
  reaches an appliance with the upgrade rather than when someone thinks to
  re-add the model. Policy — reply length, prices, the default level — is where
  an entry starts. A hand-declared entry stays possible and carries every claim
  unchecked, which is the exposure D39 describes.

  On the server rather than shipped with the client, because the server is what
  refuses a wrong fact: a list the client drew from could only offer, and the
  check is the point. And not in Nix, because the catalog stopped being Nix's
  with D68 — a preset that exists only at evaluation time cannot be offered to an
  operator who has no Nix, which is every macOS install and every appliance
  configured from the panel. Adding a model still grants it to nobody.

  *Extended by D78 and D79:* a model preset may carry a `local` route — a
  download pinned to a Hugging Face commit and typed policy. A local entry's facts are held to its
  preset like a hosted one's; its window is the operator's, because it is what
  the runtime is started with.

- **D77 — A provider key is entered once and kept as a file the server writes.**
  The panel takes the key in a request body; the server writes it to
  `<state>/secrets/<provider>.key`, `0600` in a `0700` directory, by temporary
  file and rename, and the baseline holds the path. No response, log line,
  audit payload, database row or backup carries the key, so restoring an
  appliance means entering its keys again — the price of a backup that cannot
  leak them. Tenet 12 holds for the document, which still names a path; what
  changed is that the panel may be how the file comes to exist, not only a
  secret manager. A key file the baseline no longer names is removed after every
  write, so a deleted provider does not leave a credential on disk that nothing
  references and nobody revokes.

  Encrypting keys into the database was the alternative, and it buys a restore
  that brings keys back at the cost of a decryption key the server must hold
  beside the ciphertext — the same file on the same disk, one step further away.
  A custom provider's URL must be https unless it is on this machine, for the
  reason the client refuses plain http to a remote core: the key would cross on
  every request.

- **D78 — Local runtimes are data, run by one unit that builds its own command
  lines.** `neuman-runtime` replaces every unit, socket, proxy and idle timer the
  module used to generate per model, and the polkit rule that let the server stop
  and start them. It is the only unit with the GPU (D29). It runs as `neuman`,
  may reach loopback and nothing else, and can write only its runtime directory.
  Which models it runs is the baseline's: every local entry (one with `local` in
  place of a provider). The server writes those, and only those, to
  `state/runtime.json` whenever the baseline is stored. The host re-reads the
  file and refuses it whole unless every name is a shipped preset that runs on
  this machine and every number is in range; a refused document leaves
  running what was running.

  **The command line is the host's.** It is built from the preset — the files,
  joined to `modelsDir` there, and the flags the model needs — and from typed
  policy: window, offload, speculation, cache type, residency, idle minutes.
  There is no
  `extraFlags`. A stored list of arguments would let whatever can write the
  document hand a process holding the GPU any flag and any file. This is D30's
  "the unit comes from the manifest, never the request", carried to the whole
  argv. The cost is that a model wanting a flag nobody typed is a release, not
  a setting, which is D39's position anyway.

  **Chat is `llama-server` in router mode**, measured on a 3090 against
  one process per model before this was written. The router answers ready in
  4.3 s against 4.2 s for one process, gives the same 0.24 s warm reply and
  holds the same 23,428 MiB. It brings what the host would otherwise write: one
  endpoint routed by `model`, a request that waits through a cold load rather
  than failing, `--models-max`, unload, per-model status, and a per-model idle
  sleep that frees all but ~300 MiB. It also brought something to
  switch off. Started with a real home, it offered every model in
  `~/.cache/huggingface`, each with a download argument. So it runs with its
  home and every cache variable pointed at an empty directory, and no
  `--models-dir`.

  Amends D30 (no `models.json`; "loaded" is the host's status, not a port probe)
  and D32 (Load and Unload are requests to the host, never a unit).

- **D79 — Weights are fetched by a unit that has the network and the weights
  directory and nothing else.** `neuman-fetch` has no GPU. The runtime host has
  no network. The server can write neither the weights nor anything the runtime
  executes: its own unit mounts `modelsDir` read-only, though it sits inside the
  server's state directory, because a server that could replace a file could
  choose what the GPU runs. A fetch names a preset and nothing else; the repository, the commit
  (never a branch), and each file's name, size and SHA-256 are the shipped
  preset's. A file is downloaded to `.part`, resumed with a range request,
  hashed as it arrives and renamed only on a match. A mismatch deletes the
  partial file; it never renames it into place. A file already there under a pinned name is hashed rather than
  fetched again — how weights downloaded by hand are adopted — and one with
  another size or hash is refused, not overwritten: it is somebody's file. A
  verified file gets a record (hash, size, modification time) that the panel
  reads, so "verified" never costs a 16 GB read, and adding a local model
  requires it. A download that would leave less than 1 GiB on
  the disk the database shares is refused before it starts.

- **D80 — The administration page is a rail, not a tab bar.** Eleven sections
  in one horizontal bar wrapped into two ragged rows at an ordinary window, and
  the rule under the second row belonged to no row in particular; every label
  had equal weight, so nothing said that Accounts, Roles and Groups are one job
  and Sessions, Usage, Audit and Events another. The sections stack in a rail
  instead, grouped under Access, Models and Activity, each with an icon so a
  section is found by shape before it is read — and eleven of them cost no
  height in the content, which a bar spends on every scroll.

  Four consequences are load-bearing. The current section is
  `aria-current="page"`, not a class: the state is in the accessibility tree as
  well as in the stylesheet. The page also moves the hash to match, so a reload
  lands where the operator was — written with `replaceState`, because assigning
  `location.hash` fires `hashchange` and a second switch would fetch the
  section twice and leave a second overview watcher running. The rail carries
  the overview's attention items as badges on the section that has to be
  opened: the page already computed "3 errors on Events" and then made the
  operator read Overview to find out. And each section opens with a sticky
  head — its name, one line of what it is for, and the action the section is
  for — because a six-column roster is taller than a window and the reader
  should not have to scroll up to remember where they are; the primary action
  no longer lives in whichever card happened to own it. Overview is the one
  section without a head: the rail already says its name, it has no action of
  its own, and the line under the name could only describe the section — a
  sticky band on every scroll saying that this is the page you clicked.
  *Amended by the Network split:* **Connections** and **Machines**, the two
  pages under Network, are the second and third without one, for the same
  reason — the rail names each, its one action belongs in the card it re-reads,
  and a line under the name would repeat what the card's own title says. The cost is the one the head was introduced for: a long machine list no
  longer keeps the page's name on screen while it scrolls. Every row carries
  the account and machine it belongs to, and the rail is one click away, so the
  page is still identifiable from what it shows.

  An account's own sections are a segmented control rather than a second
  underline bar. They are choices inside a page the rail already owns, and a
  second rule reads as a second page map. The chosen segment is raised off its
  track rather than accent-filled: the rail already uses the accent to mean
  "you are here", and a second filled control competes with it (D71). The rail
  collapses to icons on one attribute set by the operator, which is what keeps
  a 252px column honest on a small window, and the roster drops two columns
  rather than growing a scrollbar for them (N172).

- **D81 — The composed prompt is a view of one composition, not a second one.**
  An operator looking at the Prompt section saw one textarea and had no way to
  tell whether the prompt was empty, unset, or one tier of several — the
  question is answered by the whole prompt, so the page shows the whole prompt.
  `prompt_sections` returns it as `(source, lines)` and `system_prompt` is the
  join over that list, so the page and the model read one composition. The
  alternative — the page inferring where the boundaries are — is a second
  composition path, which drifts, and its drift is invisible because the page
  would look right while the turn was wrong.

  **Only the free text is editable.** The other sections interpolate facts the
  gate enforces: the reach this account has, the tools actually offered, the
  approval mode in force. Those are statements *about* policy, computed per
  turn, and a saved copy of one could disagree with what a dispatch gets — the
  prompt would promise reach the gate refuses, which is the failure N145
  recorded one layer down. What an operator edits is the text that was always
  editable, the operator prompt, and it is still one textarea.

  **What a preview cannot compose, it names.** `AGENTS.md` and the development
  environment are read on the acting machine, through a dispatch (N152), so the
  preview reports them as omitted rather than leaving a gap: a blank section
  reads as "this prompt says nothing here", which is the opposite of a section
  that will be filled by a read. A finished turn's logged `request` carries the
  text that was actually sent, which is where an operator goes to see those two.

  **The labels live in the page.** The server sends section ids and the client
  maps them to prose, because the sentence describing a source is not part of
  the prompt and putting it in the response would make the wire format carry
  two things at once. An id the page does not know renders as the id itself, so
  adding a section to `prompt_sections` shows up in the panel rather than
  disappearing from it.

- **D82 — The appliance's name is a setting, and it is voice rather than
  authority.** An organisation running this for its own people is not called
  "Neuman", and a prompt that insists otherwise reads as somebody else's
  product. The name is one row in `settings`, written with a default at
  startup and set back to that default by the write when the field is cleared,
  so the name in force is never an empty string and no reader has to decide
  what one would mean.

  **It is a name, not a prompt override.** D81 keeps the identity sentence in
  code because it sits above the reach list and states who the agent acts for;
  letting an operator save a replacement sentence would let them delete the
  part that is not theirs to delete. So the sentence stays and the *name* is
  interpolated into it, with whitespace collapsed — here and at the write — so
  a row edited by hand cannot open a paragraph inside a one-line sentence. It
  is edited on one line, never in a textarea, for the same reason.

  **It is edited where it is administered.** The wordmark at the top of the
  console's rail — "Neuman / manage" — is the field: an administrator
  clicks the name, types, and Enter commits. The name is a property of the
  appliance, not of the person reading it, so the control belongs in the one
  window only administrators open, beside the rest of what makes one appliance
  one appliance. A card on the Overview tab used to explain the name in two
  sentences — that renaming grants nothing, that it is voice and not policy —
  above a text box for a word; the explanation was longer than anything it
  explained, and the name is a wordmark, so the place it is drawn is the place
  to change it. Clearing it stores the default rather than refusing, because an
  empty wordmark is someone asking for the name back (N175). Everyone else
  reads the name in the chat window's rail, the sign-in heading and the window
  title.

  **It reaches the door as well as the room.** The name is read from
  `/api/brand` before sign-in, because the sign-in screen is the first place
  anybody reads it and an appliance renamed in the panel that still greets
  people as "Neuman" is the inconsistency the setting exists to remove. That
  route is unauthenticated and answers with one operator-chosen word and
  nothing about accounts, policy or the database. Signed in, the same name
  arrives on `/api/me`, which is where the client already reads its chrome,
  and it names the chat window's wordmark, its own title, and the console's.

  **What it cannot do is grant anything.** No dispatch reads the name. It
  appears in the identity sentence, above the reach list and above every
  computed fact, which is the position where a sentence can set voice and
  cannot appear to qualify capability.

- **D83 — A session has branches, and a fork is a branch.** The rail shows one
  row per conversation: a title, a pin, a removal, a date. A branch is one
  transcript inside it — an append-only log, one turn at a time — and a fork
  copies a prefix of one into a new one. **A fork never adds a row
  to the session list.** That is a schema fact, not a listing query: a second
  row would be a second title, pin, removal and search hit for one
  conversation, and grouping it back together in the listing would make the
  promise something every future read has to remember.

  The alternative considered and rejected was "fork = new session" plus a
  conversation id grouping rows in the listing. It keeps the event layer
  untouched, but it either makes "session" mean two things (the rail row and
  the row in `agent_sessions`) or duplicates the rail's metadata on every
  branch, and the grouping query has to run on every listing and search. This
  model pays a wider mechanical change once — `session_events` is keyed by
  branch, joined to the session by a composite foreign key — and every read
  afterwards is the read it was.

  **What a fork inherits is conversation, not history.** `copy_prefix` copies
  `user_message`, `response_final`, `tool_result`, and the `turn_complete` and
  `compaction` harness events. It does not copy chunks, request snapshots, tool
  proposals, decisions, build ids or turn failures. The source keeps the
  governance record; the child cannot claim an approval happened in it. The
  child's first event is a `fork` marker naming the source branch, the
  boundary and the copied count. `inherited_event_count` is the length of that
  prefix including the marker, so a branch's own events start one row after it;
  that is what labels a branch by its first *new* message and what the client
  uses to place the node at the boundary.

  **The client draws the fork at the boundary, in the transcript.** The
  transcript shows a centred node where a completed turn ends and the next one
  has not begun. For the branch that begins there, its first new prompt is
  immediately below the node, so the transcript does not add a second title for
  the lane. A node is one boundary, not one branch: branches recorded under
  different parents but leaving the same completed turn merge into one node, and
  a child forked at a branch's first prompt is drawn as a sibling at that
  branch's own origin. The parent row in the node's local menu is the branch
  whose turn ended there; the children are the continuations from it. The footer
  branch menu is the whole session's tree, nested by the same display parent and
  drawn with the same dot-and-rail tree as the node's local menu. A flat list of
  branches could not show that two alternatives share every word above the fork.
  The status line states the current branch with one glyph rather than its
  title, because a title is the first thing said in the branch and at that width
  it is a truncated fragment that still needs the menu to answer what else is
  there. The cost is that which branch you are reading is a hover or a press
  away; the titles live in the menu, where there is room for them.

  **Editing a prompt is the fork gesture.** The user bubble becomes the editor;
  Send forks *before* that turn and sends the edited text into the new branch.
  The source branch is never rewritten, and the reader does not have to retype
  the message in the composer: the text being corrected is the text being sent.
  The node marks the boundary; the local menu shows the parent and the branches.
  The UI does not call a fork a rewind: the new branch's transcript carries
  everything above the fork, and the tree draws it under the branch it left. The
  client's only fork-creation gesture is editing a prompt; the API's `after` and
  omitted-at-seq forms remain for other callers.

  **The boundary is a completed turn.** `turn_complete` is written on every
  exit path, after the last tool result and the reply, so a boundary that
  names one cannot cut between an assistant's `tool_calls` and its answers
  (N116). `before` resolves to the last completed turn at or before `at_seq`;
  `after` to the first at or after it; omitted to the last one. A turn left
  open by a crash is not a boundary, and a fork while a branch is running stops
  at the last thing that finished. The rule lives in
  `decision/harness/boundary.py` and is resolved against the same rows the
  copy reads.

  **A fork carries no authority.** The branch's working directory, attachments
  and tool selection are re-checked against freshly composed policy when it is
  created: a path or a tool the account has since lost is dropped, with a
  warning, rather than resurrected. Policy is re-read every step regardless, so
  the inherited transcript confers nothing. Model, reasoning and approval are
  the source's own choices and travel with the branch; approval is clamped to
  the operator's ceiling at the point of consent as well as at the route.

  **The branch is the log, and the log's settings are the branch's.**
  `working_dir`, `attachments`, `tool_selection`, `model`, `reasoning` and
  `approval` live on `session_branches`, not on the session: a fork may head
  somewhere else, and a person switching branches expects the composer to come
  back as they left it. The session keeps what names the conversation and what
  the rail arranges — title, pin, close, removal.

  **Two branches may run at once.** The append lock is on the branch row, and
  `turn_in_flight` is per branch, so a fork's new branch can start while the
  source keeps running. That is what makes "fork while it works" useful: the
  branch you left keeps going while the new one starts. The session row's
  state is the most urgent of its branches, and the row says which branch when
  it is not the one on screen.

  **Images and search stay session-scoped.** An image is rooted by the session,
  so a fork needs no reference copy and a purge of one branch cannot collect
  bytes another names. The search index is one row per session, folding every
  branch's speech, because the question it answers is which conversation, not
  which transcript. A hit opens the session's most recently active branch.

  **A fork does not roll back effects.** It branches the conversation; the
  files, messages and approvals before the fork already happened. The UI does
  not call it a rewind: what came before is still in the transcript, and the
  tree shows where the branch left from. The cost: nothing in the menu states
  that in words, so a person who has never forked has to read it off the tree.

- **D84 — The roster's search is fuzzy, where the session filter's is not.** D52
  declined `fzf`-style matching because a scattered subsequence cannot use an
  index and would scan every message of every session on every keystroke. That
  reason does not reach `accounts`: the haystack is a few hundred short names, a
  scan of them is nothing, and an operator often half-remembers a name, so
  `jsm` should find `john-smith`. The roster is paged, so the match stays in SQL
  (a browser-side filter could not find a person on another page), as a `LIKE`
  with `%` between the letters; no extension and no index. **Ranked**, because a
  scattered match is loose: names that start with the query, then contain it,
  then scatter it, then members of a matching group. It does not forgive a
  typo, which would take `pg_trgm` and a threshold to tune. The list follows the
  keyboard at an 80ms debounce, and `refreshAccounts` drops any answer but the
  newest, so a slow query cannot paint over a later one.

- **D85 — A group is authored in one place, and deleting it revokes what it
  gave.** The Roles tab defines what a role is; the Groups tab says who holds it
  through a group, so a group's roles and members are one dialog, for a new group
  and an existing one alike. Grants used to be a free-text form under the roles,
  and membership two `prompt()`s that asked the operator to type a name from
  memory. Members are found with the roster's search (D84) and shown beside a
  control that removes them.

  **Deleting a group revokes each grant through `revoke_role`.** `policy_grants`
  keys on the group's name with no foreign key, and a cascade would leave no
  `policy.role_revoked` in the audit chain, so the route revokes and then deletes,
  in that order: the pool autocommits, and a failure between the two leaves a group
  with fewer grants rather than a grant with no group. A leftover grant is
  inert until someone creates a group of that name, whose members would then
  receive a role nobody gave them. For the same reason `POST /admin/groups`
  refuses a name that exists, and a grant creates its group, so no grant can exist
  that the Groups tab does not show.

  **`neuman-admin` cannot be deleted, and it always keeps an administrator.** It
  carries administrator authority, so its members are edited like any group's, and
  also by the switch on an account's page. Every path that takes that authority
  away (leaving the group, the switch, disabling the account) refuses to leave no
  enabled administrator, because the console cannot then repair itself and the
  only way back is `neuman-admin bootstrap` at a shell. Roles can be granted to it
  like any
  other group. The panel saves a group as a sequence of the existing audited calls
  rather than one new endpoint, because each already checks role conflicts; the
  dialog tracks which writes landed, so a refused save resumes rather than repeats.

  **Accounts, Roles and Groups are one page shape.** Controls float above a card
  of rows, a count sits below it, and a row opens the thing rather than offering
  buttons in columns; removal lives in that dialog. Arrows appear only when there
  is a second page. The Roles table carries the defaults as its first row, because
  they are the layer every role composes on, not a separate kind of thing.

  **An explanation is a tooltip; a warning is not.** Static text about what a
  section does sits behind a `?` beside its heading, in plain words, so the page
  shows the thing. What changes the next action stays on the page: live status,
  empty states, and notices like a password shown once. Tips are a keyboard and
  touch target rather than a `title`, and draw in one fixed element because cards
  and dialogs clip.

- **D86 — An account's groups and roles are removed where they are read, and the
  page says what removing did.** The overview had `Edit groups` and `Add role`
  buttons over checklists, and a `remove` button that could report success while
  the card stayed: a role reaches an account directly and through a group, so
  taking away the direct copy leaves the group's. The two paths are one list now.
  Each group and role is a pill: the name opens what it is, a `×` removes it, and a
  last pill adds one through a search in the page. A role held only through a group
  has no `×`, because the account cannot lose it from here; its dialog offers leaving
  the group instead, when there is one to leave. A role held both ways keeps its
  pill after the `×` and shows `via` the group, so the pill answers why it stayed.
  Removal asks nothing, because it undoes with one press of the same page.

  **A field's source sits under its name and is written in words.** `from
  full-access role` rather than `role:full-access`, which is composition's label
  and not the reader's. Web tools is an On/Off switch, because `network` has
  two states and a sentence per option made a choice read like a paragraph. A list of models says where it comes from once, on the row;
  a model speaks only when it differs. While a section is read-only its add and
  remove controls are absent, not disabled, so the page shows what the account has
  rather than a form it cannot use.

- **D87 — An account's override is the final say on a field.** Policy, Tools and
  Limits are overrides: a field set there replaces what defaults, roles and groups
  give, and a list in the overlay is a plain list that means exactly itself. The
  overlay had three list forms (`extra`, `remove`, `only`) and the panel chose
  between them with per-field "reset" and "pin" controls, and an operator looking
  at the page could not predict which of two accounts would receive a role's next
  grant. One rule replaces all of it, so the algebra and both controls are gone.

  **This reverses what D73 used to say.** It recorded writing a whole list on any
  edit as a mistake, because the first save froze the field against every later
  role change, and such an account looked like one whose role had been edited. That
  cost is real and accepted, and the second half of it no longer holds: every
  field on the Policy, Tools and Limits tabs says `override` where it is read, so a
  frozen field is labelled as one. What remains is the price of "final": **a grant
  taken away from a role does not leave a list the account has overridden.**
  Revoking a person outright is still disabling the account, which is immediate
  (`docs/security-model.md`); revoking one path from a role reaches everyone except the
  accounts holding their own list. A list put back as the roles give it stops being
  an override rather than freezing a copy.

  The way back is one: Clear all overrides, which also drops the user's own
  `auto_accept`. A single field is put back by editing it to match. An overlay in
  the removed form fails closed at parse, and no shim reads it: no released
  version wrote it.

  **The account's tabs are what is in force, and overriding is a step from there.**
  Policy, Tools and Limits read "Effective policy", "Effective tools" and "Effective
  limits", with "Add override" as the way in, and the overview stopped repeating
  them: it says who the account is and what it belongs to. Approval moved from
  Limits to Policy, because the ceiling is a grant rather than a budget, and it and
  each tool are answered by a switch at the far edge of the row.

  **A model wears its maker's colour.** `GET /admin/models` reports each entry's
  preset `logo`, and a filled tag in that colour names the model wherever the panel
  does, so a list of them is read by colour first. Filled rather than tinted, and
  outside the palette, because the colour is the maker's: a tint of these blues is
  invisible on a dark panel.

  **An account's usage is a week on one scale.** The ledger is per day, so a bar is a
  day and there is no shape within one. Every bar is measured from zero against the
  busiest day, rounded up, which is what lets one day be compared with another. The
  cap is drawn only when it falls on that scale, because stretching to reach a
  distant cap would flatten the week, and it is stated in figures above the chart.

  **A role takes a stance on a field or it does not.** "Inherit" named a mechanism,
  and a "Default" option made not choosing look like a choice. A switch in the role and
  Defaults forms holds only real answers: pressing the chosen one again clears it, and
  the row greys out as not in play, saying what then applies (`Not set · defaults give
  Yolo`). The server sends Neuman's built-in values with the baseline so the Defaults
  form can say the same. It is the Policy tab's form, with switches, path lists and
  tags, so a role reads the way an account does.

  **The panel does not narrate edits.** A sentence at the top of the page repeated
  what the row, pill or table had just shown. `note()` says what went wrong, and
  what the page cannot show: a password was set, a key was replaced, a model waits
  on the runtime or on a role.

- **D88 — `preserved` is a fourth dialect, because replay and the envelope are
  separate facts.** `reasoning.py` used to say a provider that takes `thinking` on
  the way out wants its thinking back on the way in. Kimi K3.1 Pro breaks that:
  Moonshot's guides say reasoning is always on, `thinking` should not be passed,
  `reasoning_effort` takes low/high/max, and the complete assistant message
  including `reasoning_content` is required in tool loops. `effort` would drop the
  thinking the provider requires, and `budget` would send a parameter the provider
  says not to. Either would be a false fact in a preset, which is the failure the
  catalog exists to prevent (N115). `preserved` sends what `effort` sends and
  replays what `budget` replays. OpenRouter documents `reasoning_content` as an
  accepted alias on assistant messages, so the route needs nothing different.

  **Declared by the dialect rather than a replay flag beside `control`.** A flag
  would make four combinations out of what is, today, three shapes and one
  variation, and `reasoning.py` already keeps every answer to a dialect question
  in one place. A second model with this shape declares `preserved` and needs no
  code.

  **No `none`, though OpenRouter lists it.** Its `/models` reports `none` as a
  supported effort and `mandatory: false`, while the vendor says the model always
  reasons. The level list is where a model says whether it can be turned off, and
  this one says it cannot until a turn shows otherwise.

- **D90 — A tile is the object, and the administration page keeps no catalog table.**
  Models and providers were a grid of tiles to add from and a table beneath it to
  read, edit and delete from. The same entry appeared twice, and neither place
  held the whole of it: the table could not say a model was on disk, how far its
  download had got or whether it fits this GPU, and the tile could not say what
  it cost. An operator kept the two in step by eye, and edit and delete were
  buttons in a table cell whose row was also where a wrong number showed up.

  So the tile is the object. Pressing the tile of a model or provider that is
  already here opens its panel: what the preset fixes about it, drawn as prose,
  then every setting the operator may change, then the delete. Which settings
  are drawn is the preset's answer — a model on this machine has a window, an
  offload and a residency, and a hosted one has its prices — so one panel serves
  both kinds of model instead of the two forms the table's one edit dialog was
  becoming.

  What the table carried is not lost but moved: a preset added under several
  names is chosen from a list at the top of the panel, a second entry is one
  press at its foot that opens the add flow, the warning about a model no role
  grants is the card's last line, and a provider that still serves a model
  declines to be deleted in its own panel. What is given up is one screen of
  every added model at once; the filters and the tiles answer that, and a page
  one press deep is cheaper than two sources of truth.

  The same reasoning ordered the rail to match the setup: a provider holds the
  key, a model is chosen on one, and the prompt is added after both.

- **D91 — The way to the administration page is Manage Neuman, on the chat
  rail.** It was a button called Administration in the Settings sidebar, under
  the tabs, which got three things wrong. Settings is the account surface, and
  this is the one thing reachable from it that is not about the account. It
  sat in a `tablist` as a non-tab that looked like neither a tab nor Sign out,
  and pressing it left the window. And "Administration" names a department, so
  it did not say what the reader was about to do or that the scope was every
  account rather than their own.

  It is a link at the foot of the session rail now, a row only an administrator
  gets, because the administration page's own rail ends in Back to chat: the
  door and the way back are the same spot on the same edge. D49 does not place
  it, since it governs no region of this window; that symmetry does. The cost
  is that a folded rail hides it, which is acceptable for a page opened now and
  then. The account chip did not get it because that would bring back the
  two-item menu D51 removed.

  The label is a verb and the appliance's name (D82), so a renamed appliance
  reads "Manage Acme", and the page's title, sign-in heading and subtitle say
  the same. "Administrator" stays the name of the authority and "the
  administration page" the name of the page in prose and in `/api/admin`: the
  word was wrong as a button, not as a description of the group.

  **Amended by D157, D158:** Manage Neuman is a workspace inside the chat
  window now, opened from the shared workspace switcher and shown only when
  `/api/me` says the account is an administrator. There is no separate
  `/admin.html` document.

- **D92 — A task is a standing approval, not a principal.** A task is a row an
  account owns: a workspace, inputs, an ordered list of steps and a schedule
  (D95). It runs as that account, on that account's client, under that
  account's Unix user.
  The alternative — a service account per task — was the first shape tried for
  the a production site's sweep, and it made the operator create a Unix user, a
  client unit, a login and a sandbox before the first run. Three of the four
  sessions that attempt produced failed on that setup rather than on the work.
  A per-user task keeps the principle's first half literal ("runs as the human
  it acts for") and removes the second identity, at the cost that the envelope
  is a Neuman-layer narrowing rather than an OS sandbox. Work that needs the
  stronger boundary still uses a service-account client, and that client should
  become a Neuman-owned option rather than a hand-written unit.

- **D93 — An agent step's envelope narrows the owner's policy; it never
  grants.** The envelope is a policy fragment (tools, paths, models, network,
  step cap) the owner authors for each agent step of a task. At authoring it is validated against the owner's composed
  policy; at run time `intersect` keeps the narrower of each field on every
  step, and `policy_for` returns that intersection to the gate and to the
  client's path check. A tool the owner lost, a path they can no longer reach,
  or a model they were un-granted is gone from the next run without a second
  write. **A task run is pre-approved; `auto_accept` is not consulted.** That is
  what a task is: the human approved the job once, not each call. The exception
  is `critical`: a task has no inbox, so a critical call is refused before the
  approval wait rather than blocking for a person who is not there. The
  authoring check refuses a critical tool too, so the run-time refusal is the
  second layer, not the only one.

- **D94 — The server owns the task clock; the client executes.** A due run is
  created by a server-side loop, which owns `next_run_at` and the run rows. When
  the owner's client is connected the server walks the steps: a run step is one
  dispatch (D96), an agent step a session, a branch and an ordinary harness
  turn — a session that belongs to the run, not to chat (D99). The client needs
  no task-specific surface because it already executes
  every dispatch (D55, D56). When no client is connected the
  run is `waiting`, and after the catch-up window it is `missed`. The
  alternative — executing tasks on the appliance — would put user-reach code on
  the server and undo D55. The cost is stated in `docs/security-model.md`:
  "scheduled" means due, not guaranteed at that second.

- **D95 — A task is a recipe of steps, not a workflow graph.** The things a
  person thinks in — trigger, inputs, steps, outputs, notify — are task-level
  settings around an ordered list of at most ten steps, each a `run` step (a
  command, D96) or an `agent` step (a harness turn in its own envelope, D93).
  Steps run one at a time, in order; the only control flow is a step's `run_if`
  (`ok`, `ok_or_budget`, `always`). There are no branches, loops, retries or
  error edges, because each would be a second execution model beside the agent
  loop, and judgement about what to do next belongs to an agent step, which
  already has one.

  The first version had exactly one agent step and called a code node `shell`
  with a nicer face. Running the a production site's update on it showed the
  cost: the work around the judgement — API syncs before, a checker after —
  either went into the instruction, where the model spent tokens running
  scripts it could not be trusted to run in order, or into a scheduler outside
  Neuman, where a 06:00 timer and a 06:15 task agreed by clock. The useful split
  is deterministic steps that are code and one step of judgement, and the
  recipe is where that split is written down. What D95 first feared about code
  nodes — bypassing the manifest gate (D5), the client/server split (D55) and
  the path checks (D57) — is answered by making a run step a dispatch rather
  than a new executor (D96). The editor is the same vertical rail the task is
  read on, each step opened as a card of fields, and Run now works before the
  schedule is switched on; a graph, if wanted, is a read-only view of the list.

- **D96 — A run step is a command the owner wrote, and no agent step may write
  what it runs.** A run step is an `argv`, a working directory and a timeout,
  fixed at authoring. The server sends it to the owner's client as one
  pre-approved `shell` dispatch through the ordinary gate, quoted by the server,
  and the audit chain records it like any call; the owner's policy must grant
  `shell` when the task is saved and again when the step starts. It is
  pre-approved for the reason a task is (D93): the owner approved these exact
  words, and the model neither chooses nor sees them.

  It has no write list. A command reaches what its owner reaches, and nothing
  on the client could confine it — the shell's sandbox is gone (SPEC section 5)
  and N146 is why a control nothing enforces is not declared. So the protection
  is on the other side: **the integrity of what runs.** At authoring, no agent
  step's `files_write` may contain or lie inside the workspace, a run step's
  `cwd` or a run step's program, the run root must lie outside all three, and
  an agent step of a task with a run step after it may not hold `shell` or
  `python`, which declare no paths. Inputs reach a run step only as
  `NEUMAN_INPUT_*` environment variables, never in its `argv`. A prompt
  injection in a page an agent step reads can therefore change the data a later
  step is given, which that step must treat as untrusted, and cannot change the
  program it runs.

  A run step waits its whole `timeout_s`. The dispatch carries a wait and a
  lifetime (D98), both set to the step's deadline: the client holds the lifetime
  under the manifest's — `shell` lives an hour, which is also the most
  `timeout_s` may say — and honours the wait under that, though it is longer
  than the two minutes `shell` waits for a model. **Only the core asks for a
  wait past the manifest's, and only for a command its owner wrote**; the
  harness sends the manifest's wait for every model call and never takes one
  from the model's arguments. A run step is never a job: it carries no session,
  and the step after it must not start while it runs.

- **D97 — Every run gets its own directory, and leaves its record there.** A
  task names a `run_root`; each run works in `<run_root>/<due date>-<run id>`,
  which every step sees as `$RUN_DIR` (an envelope may name it, and run steps get
  `NEUMAN_RUN_DIR`). The first version had one fixed workspace and one fixed
  instruction, so a task could only ever work on the same folder — a daily job
  whose every run should leave its own claims and report could not be one. With
  a directory per run the instruction can be the same words every time ("Read
  brief.md in your working directory and follow it"), the first run step
  writes what is specific to this run, and an agent step's default write reach
  is a directory nothing else uses.

  When the run ends the server writes its record — the `task-run` contract,
  steps, cost and the sessions behind each agent step — to `neuman-run.json` in
  that directory. Whatever consumes a run's outputs reads how the run went from
  the same place, with no call back into Neuman and no credential to make one.
  The directory and the record are made with ordinary `fs_write` dispatches on
  the owner's client, which therefore creates missing parent directories inside
  its write reach; the client gains no task-specific surface (D94).

- **D98 — A command that outlives its wait becomes a job, not a kill.** A
  manifest declares two deadlines: `wait_ms`, how long a call blocks, and
  `lifetime_ms`, how long its process may live. `shell` and `git` wait two
  minutes and `python` five; all three live an hour. At the wait, a process
  with lifetime left becomes a background job on the client — the dispatch
  ends `detached` with the job's id, the process keeps running, its output
  keeps going to the spill files, and the model gets its turn back. Every other
  tool's lifetime is its wait, and it is killed there as before.

  The single timeout it replaces was not a bound on long work, only on
  observed work. The client kills a dispatch's process group, and a descendant
  that calls `setsid` leaves the group: `setsid nohup make &` outlives any kill,
  and a model that wanted a long build could already have one, paid for with
  the exit status, the record and any chance of a person stopping it. A job is
  that same build made honest — declared, capped, recorded and stoppable.
  Claude Code and deepseek-harness promote at the wait the same way; Codex's
  session-polling shape needs a terminal Neuman does not have (stdin is
  `/dev/null`), and pi's no-timeout contradicts D15.

  A call becomes a job only when the model can follow it: the model holds
  `job_output`, and the dispatch belongs to a session. Otherwise the core sends
  a lifetime equal to the wait. The client also needs a free slot — four per
  client; at the cap it kills at the wait and the result says why, because
  evicting a running build to make room for another would be worse. The job is
  tagged with the session, and `job_output` and `job_kill` find only that
  session's jobs. They are `daemon` tools: the client daemon answers them from
  the jobs it holds, with no process, because a subprocess could not see them.
  Neither is mutating — reading your own job and stopping a command you were
  already allowed to start ask nobody — and neither is advertised unless a tool
  that can become a job is.

  **What the model is told is designed for its context**, because every byte
  of it is re-sent with every later request of the session. A detached result
  is the preview the dispatch already forwarded and one sentence: the id, when
  the job will be killed, and the tools that follow it — no spill path. A look
  returns a status line and only the output the model has not been shown, the
  dispatch's preview counting as shown: at most a kilobyte of each stream's end
  while the job runs, four once it has ended, and the spill path only when
  something was left out. It waits for the job to end by default (five
  minutes), because one look that returns at the end is one result where
  polling is one per poll. A job that ends while no look waits on it is logged
  on its branch as a `harness_event` carrying a one-line notice, projected as a
  user turn marked as Neuman's — folded into the user turn beside it and held
  past any run of tool replies, so it never breaks a strict chat template — and
  logged rather than held in memory because history is re-derived from the log
  each step. The client keeps the last 64 KiB of each stream in memory as well
  as the file, so a build that outgrows the file's cap still shows its end.

  It is recorded before the model hears of it: `job.detached` in the audit
  chain ahead of the result that names it, and `job.settled` — exited, killed,
  killed at its lifetime, or lost with the connection — when it ends. The
  verdict that let the command run covered its words, not its duration; these
  two entries are where the duration goes on the record (security-model.md).

  A job dies with the client's connection: a process the core can no longer
  hear about is an effect with no record and nobody to stop it, so the daemon
  kills its jobs when the socket goes and the core records them as lost.
  Surviving a reconnect would need the hello to re-announce live jobs and the
  core to kill any it has no record of; that is not built. A task's agent step
  kills any job its session left when the step ends. Not built either: waking
  an idle session when a job ends (it needs a turn with no user message).
  **`background` is now an explicit shell argument (amended 2026-12-05).** A
  server started with `shell` used to pay the whole two-minute wait before it
  became a job; 36 calls in the real archive did, 18 of them local HTTP servers
  for mockups. The shell schema now offers `background: true`, and the client
  detaches as soon as the process has started. The manifest declares the
  capability (`background = true`) so no other tool grows the flag by accident.
  The cost: a call that was going to fail immediately — a bad port, a missing
  binary — now returns a job id and the failure arrives through `job_output`
  instead of in the first result. The job is still capped by `lifetime_ms` and
  still stoppable; only the moment control returns changed.
  **An id the client no longer holds is not an error.** Jobs die with the
  connection, so a client restart or a move to another machine leaves the
  transcript naming an id the registry cannot find. `job_output` and `job_kill`
  now answer that with exit 0 and “no longer tracked; re-run the command” — there
  is nothing to look at or stop. A job that *does* exist in another session is
  still refused (`no job ... in this session`), because the session fence is a
  boundary and a forgotten id is not.

  **The person can see and stop a job, not only the model.** The daemon's own
  `/api` surface answers `GET /api/jobs` and `POST /api/jobs/{id}/stop` itself
  rather than forwarding them, because the jobs exist in that process and a
  round trip through the core could only be a slower copy of what is already
  there (`ui.py`, `docs/networking.md`). The status line draws a chip with the
  number of running jobs — hidden at zero — and the menu it opens lists each
  command with its elapsed time, what is left of its lifetime, and its own
  Stop. The chip is refreshed on a `jobs` frame, when the chip is pressed, at a
  turn's end and when the tab comes back rather than on a timer. It sits on the
  status line rather than in the field because the field is the message being
  composed and a job outlives the message that started it: an attachment's pill
  says "this message carries it", and a kill drawn with the same ✕ as a dismiss
  is one stray press from stopping a build. Without this a command could run an
  hour on someone's machine with the model as its only available stopper, which
  is not what "stoppable" should mean; the fence that keeps one conversation's
  model out of another's job is not applied here, because the person at the
  keyboard is the account the jobs belong to and can see the process in `ps`
  regardless.

- **D99 — A task's output lives in the task, and the task view is a reader.**
  Tasks are drawn inside the chat window rather than on a page of their own:
  the rail's foot turns the session list into the task list, and the main area
  shows an overview or a task, with the steps on the transcript's work rail and
  Run now where the composer is. A step opened on that rail shows what it did —
  a run step's own words, kept on its record as `output` (the end of stdout,
  then the end of stderr), and an agent step's transcript.

  **An agent step's session is the run's, not a conversation.** It carries
  `task_run_id`, and every read a person makes from the chat window — the
  list, the working set, search, opening it by id, a socket — leaves it out.
  The task view reads it only through the run
  (`GET /api/tasks/{task}/runs/{run}/steps/{index}`), which checks the task is
  the caller's and that the session is the one the run's record names, so the
  route is never a way into a conversation. The first version filed each agent
  step as an ordinary session titled `task · step`: a daily task with one agent
  step put thirty rows a month into the chat list, each a transcript nobody had
  asked to talk in, and the run that explained it was a different page away.
  The session row is kept rather than replaced by a run-owned log because the
  harness, the audit chain, retention and the admin reads already know it; the
  column is a scope, and an operator's session list still shows these rows.

  **Following a running task is polling, not a socket.** The run executes on
  the server whether any window is open (D94), and its progress is already
  durable: step records are written as each step starts and ends, and an agent
  step's calls are appended to its log as they happen. So the view reads the
  run and, for an open agent step, its projected log — every two seconds while
  something runs and someone is looking, every fifteen otherwise, which also
  keeps the rail's "needs a look" count current from inside a conversation. A
  stream would add a second fan-out for frames the log already holds, and a
  reader that joined late would still need the log; the cost is that a running
  step's tokens are not shown as they stream, only each call as it lands. A
  run is stopped by cancelling it on the server (`POST /api/tasks/{id}/stop`),
  which closes the open step as `cancelled` the way a shutdown does.

- **D100 — Blender is the user's, driven over a socket, and not through MCP.**
  Building a 3D model from a description is a loop: change the scene, look at
  it, change it again — with the person watching and able to step in.
  **No MCP.** The published Blender integrations are an add-on that runs
  commands inside Blender plus an MCP server that turns those commands into tool
  schemas. Neuman's manifests already are the second half, and an MCP bridge
  would cut across the decisions the security model rests on: its tool list is
  discovered from a running program at dispatch time (D3, D5), it would be a
  third place a tool runs (D13), it carries none of `needs`, `mutating`,
  `critical` or `paths` for the gate to read, and its SDK is a dependency on
  interpreters that have none (N47). Generic MCP support, if it is ever wanted,
  needs its own entry arguing with those; Blender is not a reason to start one.
  **The browse shape.** The tools are the Blender tool package (D101), and its
  host, `neuman-blender-host`, starts the user's Blender on their machine,
  visible, with Neuman's add-on as its startup script; the add-on binds a
  `0600` Unix socket in the user's runtime directory and answers there. The
  client starts the host the first time a Blender tool is dispatched and
  nothing answers, so nobody launches Blender by hand before asking for the
  work. A first version had a Nix option and a user service to start it, and
  the first person to use it was told Blender was not connected: the option
  was off and the service did not exist.
  Those integrations listen on loopback TCP with no authentication — every
  process on the machine could run Python as the user — which is what the
  socket's mode replaces, as it did for CDP (D31). Blender runs Python, so
  there is no bridge: the far end of the socket is inside Blender.
  **Main thread only.** `bpy` is not thread-safe. The socket thread queues each
  request, and a persistent timer runs it between redraws, so the person keeps
  using the window and both see each other's changes as they land.
  **Three tools, split by what asks.** `blender` changes things (`exec` runs
  Python inside Blender; `new`, `open`, `save`, `export`, `render`) and is
  mutating. `blender_scene` describes the scene as text and `blender_view`
  returns a picture; neither mutates, so under `safe` the looking half of the
  loop does not prompt — the reasoning of D59, applied to a loop where one look
  follows every change. Each `blender` call ends with an undo push named
  "Neuman: …", so the person takes back the agent's edit with Ctrl-Z; a change
  made through `bpy.data` pushes nothing of its own, and without this the only
  way back would be a saved file.
  **The picture is drawn, not captured.** `blender_view` sets the requested
  view, draws it with the viewport renderer offscreen, and puts the view back,
  all inside one main-thread call — so the person's viewport never visibly
  moves and nothing is written to disk. That is what keeps it non-mutating,
  where `browse`'s `shot` writes a PNG and asks. It returns the PNG on stdout
  under `returns_image`, a manifest field this decision adds to D28: the
  harness had recognised `fs_image` by name, and a second picture-producing
  tool either joins a name list in the harness or declares itself. One call per
  look also matters here, where the browse precedent — write a file, then
  `fs_image` it — would double the calls in the loop that runs most.
  **No scene script runs.** The host starts Blender with
  `--disable-autoexec`, and `open` passes `use_scripts=False`: a `.blend` can
  carry code that runs on load, and a file the model was told to open is exactly
  the one nobody vetted.
  **Never a background job.** `blender` waits up to ten minutes and does not
  detach (D98): stopping a job kills the tool process, and Blender would finish
  the code regardless, so `job_kill` would be a control that lies.
  **What it costs.** `exec` is arbitrary Python as the user, approved per call
  — the `python` tool's blast radius, nothing less. `paths` is checked against
  the write surfaces because the tool is mutating, so `open` cannot read a
  `.blend` from a read-only share without copying it first. Scene content —
  object names, text blocks, custom properties — is written by whoever made
  the file, and reaches the model as data like any other tool output (D23).
  Neuman does not install Blender: the person does, and a machine without it
  answers `missing_program` with where to get it (D101). Linux only, for now:
  on macOS Blender is an app bundle rather than a name on the PATH, and nothing
  of this has been run there.

- **D101 — Tools beyond the basic set are packages: shipped, enabled, granted.**
  The tool list will grow — tools Neuman maintains, and tools from the
  community — and most of them matter to some deployments and are noise to the
  rest. The model catalog already solved the same problem (D76): the release
  ships a reviewed entry, an operator adds it from a tile, a role grants it. A
  tool package is that for tools: a file in `tools/packages/` naming the tools
  it holds, validated against `contracts/schemas/tool-package.schema.json`. A
  tool no package names is built in and always present.
  **Three states.** *Shipped*: the package and its tools' manifests and
  programs are in the release, on the server and on every client, exactly as a
  built-in tool's are. *Enabled*: the baseline's `packages` lists it, which an
  operator sets on the administration page's Tools section; it is in the
  baseline so `baseline show` and `set` carry it with the roles that grant its
  tools. *Granted*: a role's `tools`, unchanged. Enabling grants to nobody, and
  disabling withdraws everywhere without editing a role, so turning a package
  back on restores what the roles already said.
  **Enabled is a view of the registry, not a field of policy.** Policy is
  composed in several places; the registry is read by all of them — the gate,
  the advertisement, the chooser, task authoring. So `services.registry` is the
  installed view: built-in tools plus those of enabled packages, re-reading the
  live baseline on every call, so a disable lands on the next step as a revoked
  grant does. A granted tool in a disabled package is refused as
  `package_not_enabled` rather than `unknown_tool`, because the remedy is the
  Tools page and not the role. `registry.catalog` is the whole release, for the
  page itself.
  **Nothing is downloaded, and D3 stands.** The obvious design fetched tool
  code when a package was enabled, and that is the server handing a client
  code: a compromised server could then make every client a general program
  runner, which is what D3 exists to prevent. Shipping every package in the
  release means enabling one only chooses among programs each client already
  holds. A program a package's tools need on the person's machine — Blender —
  is declared in `requires` and is the person's to install: the client checks
  for it on every dispatch and, when it is missing, refuses with
  `missing_program` and a sentence naming the program and where to get it,
  which the model passes on. Installing software onto someone's machine because
  an administrator ticked a box was the alternative, and it is not Neuman's to
  do.
  **A host is started on demand.** A package may declare a `host`: a
  companion in a window the person works in, which its tools reach over a
  `0600` socket at `$XDG_RUNTIME_DIR/neuman-<id>.sock`. Its `exec` resolves from
  the client's own tool directory, as a manifest's does, and no manifest names
  it, so no dispatch can run it. The client starts it the first time one of
  the package's tools is dispatched and nothing answers, in its own session,
  and leaves it running: it is the person's window and may hold unsaved work.
  The tool, not the client, waits for the socket, because a dispatch must
  report `started` within seconds (D15). The client names the socket to the
  host and to the package's tools in one variable, `NEUMAN_HOST_SOCKET`, so a
  new package adds no flag, option or variable anywhere. `browse` is not a
  package: its host is the window a person reads Neuman in, started by them,
  and always wanted.
  **Community tools enter by review.** A community tool is contributed to
  `tools/` like any other, reviewed, and shipped labelled `community` — the
  model presets' bargain of a reviewable diff over a form each operator fills
  in alone. Catalogs from outside the release would need a publisher key that
  the client's own configuration trusts, never one the server hands it, and an
  entry amending D3; that is not built.

- **D102 — A file dropped on the window is written by the client and attached
  by path.** Dragging a file from the desktop onto the chat window attaches it.
  The browser gives the page bytes and a bare name, never a path, and an
  attachment is a path the agent reads (N57) — so the page posts the bytes to
  `POST /api/drops?name=` on the daemon that serves it, the daemon writes them
  to its own `drops/<sha256>/<name>` (`0700`/`0600`) and answers with the
  absolute path, and the page attaches that path through the ordinary
  `PATCH /api/branches/{id}`. The bytes never reach the core.
  **Why this does not reopen N57.** Every wall N57 hit was the *server's*: it
  could not write into a home directory, the directory it could write was
  outside every surface, and no tool accepts bytes. Since D55 the client runs
  as the person on their own machine, and the browser is on that machine
  because the UI is served on loopback, so the write is the person's own and
  the reader is `fs_read` as for any other file. It is `spill/` again (D42):
  client state the read tools may open whatever the surfaces say, never a
  mutating one, and named by no policy. That is a widening of what the agent
  can read only in the sense that the person handed it the file; the content
  is untrusted data once read, like any other.
  **The core accepts a path in `drops/` only from the connected client's own
  directory.** The client reports it on `hello` beside its home (an absolute
  path, not `/`), and `attachable` (`policy/paths.py`) admits a path strictly
  inside it in addition to everything `within_reach` admits. With no client
  connected there is no `drops`, so such a path is refused — the same terms as
  a `$HOME` grant, and the same moment nothing could read it anyway.
  **Not inlined into the message.** The alternative was the file's contents in
  the turn. A path costs one line of the system prompt and the model reads what
  it needs; inline contents are paid on every turn until compaction, and a PDF
  or an image is not text — on disk they are what `python` and `fs_image`
  (D28) already read.
  **A drop lives until no conversation attaches it.** `GET /api/attachments`
  returns every path any of the account's live sessions' branches attach; the
  daemon sweeps `drops/` against it when it starts and after each new drop, and
  deletes a file nothing names. Only on a complete answer: a sweep that cannot
  reach the core keeps everything. A file also gets a day's grace from its last
  drop, because a drop staged in a new chat is attached only when the first
  message creates the session, and until then the core has never heard of it.
  **25 MiB, checked on `content-length`.** Documents and pictures fit; anything
  larger is already a file on disk, and the chooser attaches it with no copy.
  The daemon refuses a larger body before reading any of it, because every body
  it proxies is held in memory whole.

- **D103 — The schema froze at the first release.** `0001_initial.sql` is the
  initial schema and is never edited; a change is the next numbered file in
  `migrations/`, applied in name order, one transaction each, recorded with its
  SHA-256 (D18). Before the release the file was rewritten in place, which was
  affordable because no appliance had a schema to preserve — there was nothing
  to upgrade from. The release ends that: two appliances on different versions
  now both have to be describable, and a rewritten `0001` gives one version
  number two schemas with no way to tell them apart. The cost is the
  maintainer's, and it is real: a schema change now needs a migration file and
  an upgrade path where it used to need an edit, an index for one query is a
  migration rather than a line added in passing, and a mistake in an applied
  file is corrected by a new migration (or a restore) rather than by editing
  it. The rejected alternative was renumbering the initial file at each
  release, which would leave every deployment holding a schema its own version
  number does not identify.

- **D104 — The folders a `$HOME` grant expands to are runtime configuration,
  and the module has no option for them.** *Superseded in part by D105: the
  folders are not a setting at all, and `$HOME` names the whole home.*
  `services.neuman.homeDataDirs` and
  `NEUMAN_HOME_DATA_DIRS` are gone. The list is the `settings` row
  `home_data_dirs`, edited under **Files** in the administration page (or with
  `neuman-admin`), read by every expansion, and in force on the next turn. A
  fresh database has no row and uses the built-in four — `Documents`,
  `Desktop`, `Downloads`, `workspace` — and *Use defaults* deletes the row
  rather than writing today's list into it, so a release can still improve the
  default under an appliance that never chose one.

  **What it corrects in D68.** D68 listed "paths" among the deployment
  settings that stay in the module. This was one, and it should not have been:
  nothing at startup reads it, every use is a per-request or per-turn
  expansion (`paths.expand_paths` and its callers), and the value changes when
  an operator adds a folder to the places work happens — not when the process
  restarts. Filing it under paths also made it the one runtime value a NixOS
  install could set and an Ubuntu install could not, which is backwards: the
  server must not know which of them it is installed on. The rule that
  replaces it: the module owns what a restart changes — packages, ports, TLS,
  sockets, the units and their sandboxes — and the database owns every value
  an operator changes while it runs.

  **The cost.** A NixOS administrator can no longer pin the list in the flake;
  the only declarative route is a deploy step that writes the row over the
  socket (`neuman-admin`), which is a re-run rather than a rebuild. And a
  fresh install's list is now the default one until someone saves a set, so an
  organisation whose work lives outside those four folders has one more step
  after installation. It is not a security boundary either way: `shell` and
  `python` ignore the list (D57), and a role can name the same directory
  absolutely in `files_read`, so nothing is confined by where this lives.

  **Rejected: keeping the option and pinning it**, so a deployment-set value
  wins and the page renders it read-only. It buys reproducibility for exactly
  one value while every role, the prompt and the whole catalog stay database
  owned — the appliance is not deterministic in the sense the pin suggests —
  and it makes the panel's behaviour depend on a fact the panel itself has to
  explain. **Rejected: keeping the option as a default the page may
  overwrite**, which is the seed D68 removed: a second copy that stops being
  true after the first edit and says nothing when it does. **Rejected:
  deprecating for a release.** The removal landed days after the first
  release, with no installed appliance to migrate; a window would have kept
  the second source alive to protect nobody.

  When Nix-side configuration returns — and it may, for the whole runtime
  document rather than one field — the shape to build is the assertion the
  pin was trying to be: the deployment owns a value and the page says so,
  never a seed that is consumed once and then lies.

- **D105 — `$HOME` names the home, whole.** *Amended by D106: the token also
  composes — `$HOME/Documents` — so a role can name a folder under the home
  without naming a machine or an account.* The token resolves to the acting
  account's home directory and to nothing else — dotfiles included. The
  `home_data_dirs` row, `/admin/home-dirs`, `neuman-admin files` and the Files
  page that D104 introduced are gone; a role that wants particular folders
  names those folders, and an account on another machine names that machine's
  paths in its own policy.

  **Why the subset did not survive its first day.** A token named after the
  home that means a list of folders is a lie, and it failed as one twice in a
  day: a folder added after the list was written was invisible to every
  `$HOME` role, and a rebuild that reset the list emptied their reach at once.
  It also put the decision in the wrong place — whether a role needs the whole
  home or two folders is a question about the role, and the list made it an
  appliance setting they all shared.

  **What the list was for, and why nothing replaces it.** It existed because
  there was no way to say "the person's Documents" without naming a machine:
  the schema allowed an absolute path or exactly `$HOME`, and nothing in
  between. The answer could have been a compositional spelling
  (`$HOME/Documents`). It is not, because a client on another machine is its
  own configuration: its home is different, its files are different, and the
  account that runs there names that machine's paths. Reaching files across
  machines is a transport question — an ssh connection where the target's own
  permissions decide — not a policy-vocabulary one.

  **The cost.** A role granting `$HOME` now includes `~/.ssh`, `~/.gnupg`,
  `~/.aws`, browser profiles and everything else the home holds. A
  prompt-injected model with `fs_read` and `web_fetch` in the same role can
  exfiltrate a private key with one file read that looks like any other, where
  the old rule refused it. It is a guardrail, not a boundary — `shell` reaches
  all of it anyway (D57) — but it is now opted into per role rather than on by
  default. The setup walkthrough and the tool tour name folders instead of the
  token, and the policy response carries what a grant expands to, so an
  operator who grants the home sees the home.

  **Rejected: `$HOME` meaning the home minus dotfiles.** It keeps the
  guardrail without the lie, but it is another invisible subset with an
  arbitrary edge (`~/.config` secret, `~/secrets.txt` not) — the shape this
  entry removes. **Rejected: keeping D104's panel list**, which is what this
  entry deletes. D104's other half stands: runtime configuration belongs in
  the database, not the module, and nothing here puts it back in Nix.

- **D106 — The token composes: `$HOME/Documents` is that folder wherever home
  is.** A `files_read` or `files_write` entry may be the bare token, an
  absolute path, or a path under the home written from it — one or more
  segments, no `.` or `..`, no empty segment. The schema allows the shape,
  `paths._resolve` expands it against the home the client reports, and nothing
  else changes: `hello` carries the same home, `rpc_version` stays where it is,
  and there is still no appliance-level list.

  **Why D105's answer was half right.** D105 took the token down to the home
  and told roles to name folders absolutely. That is right for one person on
  one machine and wrong for the case the product exists for: a role is shared
  by a group, and `/home/lj/Documents` names one member's directory and nobody
  else's. Naming each home in that account's overlay would make the most
  personal grant a manual step for every person, which is the arrangement this
  entry removes.

  **And for the port to come.** A client may be on macOS, where the home is
  `/Users/<user>`. An absolute path in a role is wrong for the same person on
  a different OS; `$HOME/Documents` is right on both, because only the client
  knows its home (N145) and the platform seam already answers `home_dir()`
  per OS. One role, not one per platform.

  **The cost.** One more shape for the schema to validate and the resolver to
  expand — a pattern and one branch — and one more thing the policy preview
  must print correctly, which it already does because it prints the expansion.
  The security position is D105's, unchanged: the bare token is the whole
  home, dotfiles included; `$HOME/.ssh` is expressible because someone might
  mean it; roles ship with folder grants.

  **Rejected: dropping the token instead**, which was D105's alternative — it
  makes every home personal configuration rather than a role grant, and it
  cannot survive a second operating system. **Rejected: the appliance list**
  (D104) — a token whose value changes per appliance is the shape both of these
  replace.

- **D107 — The server also installs on Ubuntu 24.04, from a .deb.** The NixOS
  module stays the reference build, and the distribution package is the same
  source with the same systemd unit. Supported baseline: Ubuntu 24.04, whose
  Python is 3.12 — 22.04's 3.10 is below what `neuman-server` requires, and
  bundling an interpreter to serve it would be a second one to patch.

  **The unit ships in the package.** `ProtectSystem=strict`, `ProtectHome`,
  `PrivateDevices`, the `StateDirectory`/`LogsDirectory`/`RuntimeDirectory`
  set and the socket modes are what the security model's claims are enforced
  by. An install that left the unit to the operator would be a weaker appliance
  under the same name, so `deploy/ubuntu/neuman-server.service` is a copy of
  the module's and the two are checked against each other.

  **Dependencies are pinned from the environment the tests run in.**
  `deploy/ubuntu/constraints.txt` is generated by
  `deploy/ubuntu/constraints.py` from the flake's `serverEnv`, and the deb is
  assembled with exactly those versions. Resolving afresh would give the
  package a dependency set no test had run against, differing silently at
  every nixpkgs bump. The cost is a regeneration step: a `nixpkgs` update is
  not finished until the constraints file is rebuilt and the package rebuilt
  from it.

  **The contracts wheel travels with the server.** `neuman-contracts` is not
  on PyPI, and the server validates every manifest against it; a server
  installed without it would load tools with no schema check, reporting that
  only as a log line. The package installs it from the same release, which is
  D3's "both halves read one contract" in the one form a distro can carry: one
  source, cut together.

  **The build id is the package version.** `/usr/share/neuman/build-id` holds
  `deb <version>` and the wrappers export it as `NEUMAN_BUILD_ID` unless the
  environment already set one. It is the deb's answer to the store path the
  NixOS module stamps (D69): the same fact — which code served this turn —
  from a package that has no store path.

  **The costs.** Two build identities now exist, and only the Nix one is
  reproduced bit for bit; the deb is pinned by version but not by hash of the
  resulting tree. An upgrade is `apt install` plus a restart rather than
  `nixos-rebuild`, with the same forward-only migrations and the same backup
  step. And there is no test of the install path on its target yet: the Nix VM
  tests are NixOS, so the postinst and the unit are exercised by the first
  clean host that installs the package. That gap is the work left.

  **Rejected: a container image as the primary artifact.** It gives up the
  unit's sandbox, which is the enforcement the security model names, and makes
  the appliance's one database someone else's problem. **Rejected: `pip
  install` as the supported install** — unpinned, no unit, no user, no
  database, and every dependency resolved on the operator's machine.
  **Rejected: bundling a Python interpreter** — a second interpreter to track
  security fixes for, to serve one older distribution. **Out of scope for this
  package:** the client, which is the larger half, and local models, because
  `neuman-runtime` needs a `llama-server` a distribution has to supply.

  **The runtime unit ships; its `llama-server` does not.** The package carries
  `neuman-runtime.service` and the GPU sampler, because they are Neuman's and
  their sandbox is the security model's; leaving them to the operator would
  give an Ubuntu appliance a different, weaker runtime under the same name.
  The unit is deliberately not enabled: Ubuntu 24.04 packages no `llama.cpp`,
  and bundling a CUDA build would make the appliance own a driver/CUDA matrix
  and llama.cpp's security updates — the part of "local models" this decision
  excludes. The operator installs the binary, names it in
  `/etc/neuman/runtime.env`, and enables the unit. **The cost:** a local model
  is one installation step beyond the package on Ubuntu, and that step is a
  C++ runtime built for the machine's accelerator.

  **Reversed in part by D137:** the engine is now a Neuman package too. The
  operator still has to choose a variant, but no longer has to build one; the
  sentence above is kept as the reason the package did not carry it at first.

- **D108 — The client also installs on Ubuntu 24.04, and the browser is the
  person's.** A `neuman-client` `.deb`, per user, with no root component: the
  client wheel, the tools (standard library only, one wrapper per manifest
  `exec`), the client's own copy of the manifests, the four web files, and two
  user units plus a desktop entry. Neither unit names the server, because
  `neuman-client login` stores it in the user's `session.json` — the login is
  the configuration, so there is no per-user file to write.

  **No bundled Chromium.** The Nix package pins one because Nix can — a store
  path with no maintenance. On a distribution, bundling means owning a
  browser's security updates on exactly the path where a model-injected page
  runs, and the client already prefers a system browser (`find_chromium` looks
  for `chromium`, `chromium-browser`, `google-chrome`, `google-chrome-stable`).
  Only `browse` needs one, and only roles that grant `browse` reach it, so the
  package recommends `chromium | google-chrome-stable` rather than depending on
  it. A minimum major version is checked when the browser host starts: old
  enough that it refuses nothing that works, present so an ancient browser is a
  sentence rather than a protocol error.

  **Two bugs the packaging surfaced, both fixed here.** `--profile copy`
  returned quietly when rsync or the source profile was missing, leaving the
  browser on the `own` profile while the operator believed it held their
  logins — a silent change in whose identity a page acts as. It fails closed
  now, and `browser_copy_source()` knows the Chromium snap's profile under
  `~/snap/chromium/common`, which `~/.config/chromium` alone never found on a
  stock Ubuntu desktop. Where the profile Neuman *opens* can live depends on
  the same packaging, which is D110. Second, the readiness check the browser unit runs moved
  out of the home-manager module's shell script into
  `neuman-client wait-for-ui`, so the module and the deb run one implementation
  of N183.

  **The cost.** A second artifact to cut and publish in step with the server.
  The deb does not pin Chromium, so a CDP change in a future browser is the
  user's update to absorb — the version floor and `doctor` are the warning.
  And the last point is now stated in `networking.md` rather than implied: the
  DevTools endpoint is loopback TCP with no authentication, so the `0600`
  socket gates the tool and not the machine's other local accounts. The client
  assumes every account on the machine is trusted as the user is — true of a
  personal laptop, not of a shared workstation. `--remote-debugging-pipe`
  would remove the port, but the pipe is NUL-delimited CDP rather than
  HTTP/WebSocket, so it changes the tool↔host protocol and is its own decision,
  triggered by clients on shared machines.

  **Out of scope here:** local models (still a distribution's `llama-server`),
  the Blender add-on's install, and the macOS client, which is its own plan.

- **D109 — An Ubuntu package is built for one release's Python.** The wheels a
  package carries include compiled extensions — `psycopg-binary`, `rpds-py`,
  `argon2-cffi-bindings` in the server, `websockets`' optional speedup in the
  client — and their files are tagged for an interpreter (`*.cpython-312-*`).
  CPython's ABI is not forward compatible, so a newer release's 3.13 will not
  load them: the package would install on a satisfied `python3 (>= 3.12)` and
  then fail at import under systemd. Both packages therefore depend on
  `python3 (>= 3.12), python3 (<< 3.13)`: 24.04 installs, 22.04 (3.10) and
  25.04 or later (3.13, 3.14) are refused by apt with a sentence rather than
  installed and broken. Supporting a new Ubuntu release is a new pair of
  builds, not a flag.

  **Rejected: depending on the distribution's Python packages.** It would make
  one artifact span releases, but the versions available in each release are
  not the set the suite runs against — the pinning D107 exists to keep — and
  the packages the server needs (`starlette`, `uvicorn`, `psycopg` 3) are not
  all present or current. **Rejected: bundling an interpreter**, which is a
  second Python to track security fixes for. **Rejected: a single deb that
  falls back to pure-Python implementations**, which trades a clear refusal for
  a path nobody tested.

  **The cost:** the download page and the platform matrix name one Ubuntu
  release, and a person on the newest Ubuntu waits for its build. That is the
  honest state until there is a reason to support more than the LTS.

  **macOS is the opposite case, and D75 takes it.** A Mac has no system Python
  the client can rely on — the Command Line Tools' `python3` is optional, not
  guaranteed 3.12, and not present on a machine that has never run a compiler.
  So the macOS client bundles an interpreter, with the cost this decision
  rejected for Ubuntu: a second Python whose security fixes are a new client
  release. The bundle is signed as one artifact, and the update path is a
  `.pkg` (D75), which is what makes the cost payable there and not here.

- **D110 — The browser's profile is decided with the browser, and a pairing
  that cannot work is refused.** A snap-confined Chromium reaches only
  non-hidden paths under `$HOME`, so `~/.local/share/neuman/browser` is a
  directory Ubuntu's Chromium can never open — and what it says instead is exit
  21 and a message about a lock file (N184). `browser_profile_dir()` therefore
  takes the browser: a confined one defaults to
  `~/snap/chromium/common/neuman-browser`, inside the snap's writable area and
  an ordinary directory an unconfined browser can use too, while an unconfined
  one keeps the documented path. `NEUMAN_BROWSER_PROFILE` overrides both,
  through the environment for the reason `NEUMAN_BROWSER_CHROMIUM` is: the
  package owns the unit an operator would otherwise have to edit.

  **Refused, not degraded.** `browser_profile_refusal()` answers whether a
  given browser can open a given profile, and has two callers so the answer
  cannot drift: `neuman-browser` refuses to start on a pairing that cannot
  work, and `doctor` fails its acceptance check on the same call. The browser
  host also waits for the DevTools port to answer before it binds the browse
  socket, because a Chromium running with nothing on that port is a
  healthy-looking unit serving a socket nobody can use — which is the snap's
  second confinement, `network-bind` not being connected by default.

  **Rejected: refusing the snap outright.** It is what the package's own
  `Recommends` installs on a stock 24.04 desktop, so a person whose only
  browser is the snap would lose `browse` with no path forward. **Rejected:
  keeping one profile path and requiring an override for the snap**, which
  leaves the default install broken and moves the diagnosis to whoever hits it
  first. **Rejected: detecting the snap by resolving the executable**, which
  finds `/usr/bin/snap` and loses the fact; the two spellings that reach the
  snap are named instead, and a false positive costs only an oddly-placed
  profile.

  **The cost:** "where is Neuman's browser profile" now has a conditional
  answer, and a profile inside the snap's `common` directory goes with `snap
  remove --purge`. The DevTools wait spends up to 20 seconds before declaring
  a browser failed, which is a slower first `browse` after login on a loaded
  machine. And the snap still needs a root-run `snap connect
  chromium:network-bind`, which no client can do for the user: on Ubuntu the
  free-software browser is the one with an extra step, which the postinst and
  `platforms.md` say rather than hide.

  **Amended after N213: prefer the unconfined browser when both are installed.**
  `find_chromium()` used to try `chromium` before `google-chrome-stable`, which
  on Ubuntu meant the snap won even on a machine with Chrome's `.deb` — the one
  with none of the snap's profile or `network-bind` steps. The order is now
  unconfined first, then the snap. The snap is not rejected; it is still the
  fallback and the doctor still names both of its extra steps. The cost is that
  a machine with both opens the proprietary browser for `browse`; the benefit
  is that the more fragile engine is not chosen by default.

- **D111 — The appliance speaks a set and declares a floor; the client updates
  itself.** Two halves are installed on different machines, by different people,
  on different days. A release that can strand a client makes every appliance
  update a coordinated one, and coordination at every release is what makes a
  self-hosted appliance feel fragile. So the wire version is negotiated, not
  compared: `hello` says which dispatch shape the client speaks, the server
  answers with one of `SUPPORTED_RPC_VERSIONS`, and every frame on that socket
  carries the shape the connection settled on. `welcome` carries the appliance's
  release, every shape it speaks and the oldest client it accepts; `/versions`
  says the same without a session, for `doctor`.

  **A refusal is a sentence with a fix in it.** When the intersection is
  empty the server sends an `error` frame with `code: version_mismatch` naming
  both releases and both shapes, then closes `4406` — a code the daemon treats as
  terminal. It is recorded on a `Link` the UI server hands to the page, so the
  person sees *"Neuman needs an update on this computer"*, the two versions, and
  `sudo apt update && sudo apt install --only-upgrade neuman-client` with a copy
  button. On macOS the same `Link` has no command and a download URL instead;
  the page draws that link. The same module's wording is what `doctor` prints.
  Without this the
  page is served by the client and works while the client's socket is refused,
  so the agent simply has no tools: the person reads that as permissions being
  taken away, which is the wrong diagnosis in the wrong place (D50, N184's
  lesson about a healthy-looking pair).

  **The half without a schema updates itself.** A client update has no
  migration and no database — `session.json`, a UI token and `spill/`, with a
  rollback that is one `apt install`. So the client package ships
  `/etc/apt/apt.conf.d/51neuman-client` adding `Neuman:stable` to
  `Unattended-Upgrade::Allowed-Origins`, and the server package ships
  `51neuman-server` blacklisting `^neuman$`. Ubuntu then installs client releases
  on its own and never the server, which is the asymmetry stated as a rule: the
  half with an irreversible step is manual. Because `apt` replaces files and a
  user unit is not restarted by anything, the running client compares its build
  id with `/usr/share/neuman-client/build-id` and exits `75` into the new code at
  its next idle moment — never mid-job, because a restart kills every job on the
  way out (D98).

  **Ship the message before the break.** The clients that must keep working are
  already installed, so a release that first refuses an old shape cannot explain
  itself to a client built before the explanation existed. The order is: this
  release adds the versions, the banner and the set `{1}` and refuses nobody;
  the first real shape change makes the set `{2, 1}`, so nobody is stranded; the
  set drops `1` only once the clients in the field can speak. The server also
  reports each connected client's release in the Overview, so an operator can see
  the fleet before installing a release whose floor moved — Kubernetes' skew
  policy, at the scale of a handful of machines.

  **Rejected: exact-match versions plus a good banner.** It is the same
  coordination problem with better words. **Rejected: VS Code Remote's model**, a
  client that downloads the server it matches, because the appliance is shared
  by everyone and one client's version cannot be the appliance's.
  **Rejected: the appliance as the clients' update server.** It would remove the
  internet dependency and make air-gapped installs work, but it turns the
  appliance into the source of the code that enforces the client's path
  surfaces: today a compromised appliance can ask for a permitted tool, and it
  cannot replace the binary that decides what is permitted. **Rejected: a button
  that runs `apt`**, which needs a privileged helper on the person's machine
  triggered from the window a model's output renders in — the worst place for a
  root path, and against D108's no-root-component rule.

  **The sentence has no command on macOS.** `Link.command()` is empty there and
  `Link.url()` names the download page: the fix is installing a new signed
  `.pkg`, not a shell command in a copy button, and `doctor` says so in words.
  The page draws a link, not a button that runs an installer. That is a
  deliberate exception to "a sentence with a command in it", not a gap: a
  command would have to run a privileged installer from the window, which this
  decision rejects below.

  **Amended by D139:** an installed package writes the repository it came from,
  so the channel no longer depends on a hand-written sources file, and the
  package itself carries the schema and client floor the appliance compares
  before an update. The asymmetry below stands — the half with a migration is
  still installed by a person.

  **The costs.** Two shapes live in the server for a release, with tests for
  both, though only when a shape genuinely breaks: additive fields need no bump
  at all, because every shipped client ignores what it does not know. A bad
  client release now reaches everyone overnight; the blast radius is the tools on
  each machine, no data, and the rollback is one `apt install`. `session.json` is
  a compatibility surface from here. And the first client below a raised floor
  sees the banner as the first it hears of it — which is why the floor is raised
  in a release whose notes say so, not in the quiet one.

- **D112 — A machine is a named place dispatches run, and a branch names
  one.** The appliance held one client connection per account and replaced it
  on the next connect. With one computer that is the whole of a client; with
  two it is the wrong shape, and it failed in four ways at once. Opening a
  laptop disconnected the desktop, killed its jobs and recorded them as
  `disconnected`. A branch's `working_dir` was an absolute path with no machine
  attached, so a conversation created on one computer and reopened on another
  was launched into a directory belonging to the other — or worse, to a
  directory that exists on both and holds different files. The prompt said
  "on their machine" and never which. And `SPEC.md` §5 promised that a dispatch
  entry carries which machine executed it, which nothing did.

  **The noun.** A *machine* is a named place dispatches execute: a client's
  host today, an ssh target later. The row is what a socket used to be — last
  home, drops, tools, release — so the facts survive the connection. The
  invariant everything else rests on:

      A machine is the unit of a filesystem. Everything that names a path
      belongs to one — a working directory, an attachment, a drop, `$HOME`,
      a dispatch's surfaces, a job's spill files.

  **Scoped to the account, not global.** `machines` is keyed
  `(account_id, label)`, because reach differs per person: Alice's `dgx` and
  Bob's `dgx` are one physical box and two machines, since the files each can
  read there differ. That is also why the label needs no attestation — the
  connection is already bound to an account by the login that produced it, so a
  name can only ever point at one of that account's own places, and a dishonest
  one widens nothing (`shell` and `python` are unchecked, and a client wanting
  more would not ask). **The cost:** the machine on a dispatch entry is a claim,
  like every other client-reported fact, and the record is of the report.

  **A branch names its machine, and the window is somewhere else.** A session's
  root branch records the machine it was created from; a turn reads it and
  dispatches there. The window may be on any computer at any time — that is the
  roaming case, and it works because the window is a viewer and the branch is
  the address. The model never chooses: it is told the machine, exactly as it is
  told a working directory, because a targeting decision that lands on the
  wrong computer is silent wrong data rather than an error.

  **The window states the machine with one glyph.** The status line already
  carries approval, model, reasoning, branch and directory, so a hostname there
  is the widest thing on it and the first to truncate. The chip is the monitor
  symbol; its name is the tooltip and the menu, and `foreign` — tools running
  somewhere other than the computer in front of you — is the one state it
  colours. **The cost:** which computer a branch runs on is a hover or a press
  away rather than readable at a glance; the warning hue is what remains
  visible without one, and a machine that is this computer needs no warning.

  **Moving is a fork, unless nothing has run.** `PATCH` a branch's machine is
  allowed while the branch has no `tool_result` — nothing in the transcript
  names a filesystem yet — and refused with `branch_has_run` after that. The
  remedy is a fork, which keeps the old branch true to its own machine and marks
  the move in its first event. Either way `working_dir` and `attachments` are
  cleared: they are paths on a computer, and reinterpreting them elsewhere is the
  failure this entry exists to end. A fork may name a different machine, which is
  the one-click "continue this on the DGX".

  **`$HOME` becomes deterministic.** Expansion already used the client's reported
  home (N145), so it was right while exactly one client was connected and a
  function of connection order otherwise. It now expands against the branch's
  machine, live or from its last hello, so composing policy twice gives the same
  answer whether a lid is open.

  **The record names it.** `tool.dispatch`, `tool.denied` and `job.detached`
  carry the machine, which is the promise `SPEC.md` §5 made and the footnote in
  `docs/security-model.md` repeated while nothing implemented it.

  **Policy may narrow to a set of machines; an empty list is not a refusal.**
  A tool is something the appliance holds and hands out, so `tools: []` grants
  none. A machine is a place this person's own client logged in from, so
  enrolment is already the grant and naming machines can only subtract. Refusing
  an empty list would make every existing role unusable the day the field
  arrived and would say "you may not use the computer you are typing on".
  **The cost:** a role that forgets to list machines confines nobody, so an
  operator who wants a laptop-only role must say so.

  **The shape change, against D111's order.** D111 prescribes `{1}` → `{2, 1}` →
  `{2}` so that no installed client is stranded. This release goes straight to
  `{2}`, and the reason is that there is no installed fleet: the only clients
  are on one person's own two computers and are rebuilt together. A `machine` on
  `hello` is **required** rather than optional, which is why this is not the
  additive case D111 exempts — defaulting it is the ambiguity being removed, and
  a server that invented a label would write a record saying a dispatch ran
  somewhere it did not. When the second deployment arrives, the next shape change
  follows D111's order. **The cost:** an unrebuilt 0.1.0 client is refused with a
  sentence rather than tolerated, which is correct here and would not be once
  strangers are running it.

  **Rejected: giving the model `ssh` and letting it hop.** It solves the
  complaint without solving the problem, and it is a prompt solution to a
  targeting one: a forgotten `ssh` does not fail, it registers the images on the
  laptop. `shell` is deliberately unchecked (D57), so the target would be inside
  an opaque string — no machine in the record, no per-target grant, and ten
  machines' reach behind one ungranted tool. SSH belongs *behind* a machine kind,
  dialled by the client with the client's own key, which is D105's principle one
  layer up: reaching across machines is a transport question.
  **Rejected: a globally unique machine id.** It buys an attested label for a
  problem that does not have one — the account is already attested, and the
  label's only authority is within it.
  **Rejected: a machine per dispatch, chosen by the model.** Same category as a
  model-chosen working directory, and worse: a task *author* may name a machine
  per step, because that is a human writing a recipe.
  **Rejected: a `person` table.** One account is one person here, and a second
  noun for the same thing would be an indirection nothing reads.
  **Rejected: the machine on the session rather than the branch.** A fork is
  exactly "the same conversation, now over there", and the branch is what a turn
  reads.

  **The costs, in one place.** A second noun and a table to administer, though a
  personal machine enrols itself on first login and needs no ceremony. A column
  on the most-written table and a read on every turn. An upgrade statement for
  any appliance whose database predates the column (below). And a prompt that
  names a machine is a new way to be wrong if the name is stale — which is why
  the record, not the prompt, is the authority.

  **Amended before release: nothing is optional and nothing is inferred.** The
  first shape of this decision let `machine` be NULL and had a branch adopt "the
  account's most recently connected client" on its next turn, so a conversation
  written before the column kept working. Running it produced the bug it was
  meant to prevent, one turn later: a session created on one computer, opened
  from another, adopted the second and kept the first's `working_dir`, so every
  dispatch ran in a directory that was not there (N186). The fault is the
  *fallback*, not its implementation — an implicit "whichever is connected" is
  how a place stops being a fact. So:

  * `session_branches.machine` and `tasks.machine` are NOT NULL, and `0004`
    refuses to guess: an appliance with rows from before the column stops once,
    prints the statement to run, and starts when it has been run. The column is
    added by its own migration that commits (`0003`) so that statement has
    something to name (N188).
  * `POST /api/sessions`, `/api/browse`, `/api/environment`, `/api/policy` and
    the admin prompt preview all name a machine, and refuse a request that does
    not. `/api/sessions` also refuses a label the account has never connected
    from (`unknown_machine`) — a session on a computer that does not exist has
    nowhere to run and a prompt naming a fiction.
  * `ToolExecution.dispatch`, `available`, `home` and `drops` take `machine: str`.
    There is no method that answers for "any machine", and `newest_machine` is
    gone.
  * A **task** names one, recorded when it was written: a recipe is about files
    somewhere, and "wherever a client happens to be online" is not an answer a
    scheduled run can be trusted with.

  The cost is an upgrade step on this appliance and on any other with history,
  and a client that cannot find its own label cannot start a session — which is
  the intended refusal, not a failure: the window learns its machine from the
  client it is served by, and a window that does not know is a window that would
  guess. *Amended by D118:* that machine is the default, not the only choice —
  the window may name any connected machine its role grants, and the refusal for
  a window that cannot name its own stands because the default would otherwise
  be a guess.

- **D113 — A branch's socket is a window on it, and the turn still belongs to
  the socket that started it.** A session open on the laptop showed nothing while
  the desktop drove it, and a refresh was the only way to see the change. The
  rail was already live — `GET /api/active` carries the account's state to every
  device and even serves a remote approval card — but the transcript was not,
  and the reason was not the network: `ws.py` closed its `emit` over the socket
  that sent the `message`, so a turn's frames had exactly one destination, and a
  view that was merely *open* held no socket at all (`ensureSocket` opened one on
  send, `parkView` closed it when the view stopped being live). The same gap was
  a second tab on one computer; two computers only made it visible. D63 said so
  on purpose — "the second window holds no transcript of it" — so this is the
  entry that changes it.

  **The socket gains a second meaning, without losing the first.** `?after=` on
  the upgrade asks for a `resume` frame: the branch's in-flight step, buffered
  per branch in `Services.feeds`, followed by every frame the branch emits. The
  socket that did not ask is exactly what 0.1.0's was — frames from the turn it
  starts, nothing else — which is what makes this additive rather than a protocol
  every client must learn. It degrades the other way too: a new window against a
  core that never answers the handshake sees what it saw before, a transcript
  that catches up when it is reopened. The turn's owner is unchanged: the socket
  that sent the `message` holds the task and its close still cancels (D63), so a
  watcher cannot keep a turn alive, and a watcher's disconnect stops nothing.
  *Amended by D119:* the socket that sent the message no longer holds the task
  alone. The turn lives while any socket is attached to the branch, any of them
  may steer or stop it, and the last one leaving cancels — the watcher can keep
  it alive by being there, because leaving is what stops it.

  **The projection and the stream are cut at one row, and the row is durable.** A
  late reader has two halves to compose: `GET /api/sessions/{id}` (the log so
  far) and the buffer (the step that is not a row yet). They are cut at
  `resume_seq`, which the route and the socket both take from the feed, so a
  window draws the projection through it and applies the frames after it. A
  *boundary* frame — `tool_proposal`, `tool_result`, `compacted`, `done`, and the
  `user_message` that opens a turn — is one whose rows the projection now
  reproduces, so it clears the buffer and moves the cut to itself. A
  `user_message` mid-turn is a *steer*, not a prompt: its row sits in the middle
  of a reply whose earlier tokens are not rows at all, so it stays buffered and
  the cut stays where it was. What is buffered is therefore always one step:
  never a row the projection also holds, never a turn's whole history. A step
  boundary between the read and the upgrade is the one case where the two halves
  land on different rows; the client compares the numbers and redraws rather than
  patching, because the rows in between are exactly what neither side has.

  **A slow reader is dropped, never waited for.** `publish` runs inside the
  turn's emit path, so it cannot `await`: a queue that has fallen behind is sent
  a tombstone and its socket closed with `4408`, and the window answers by
  reconnecting for a fresh resume. The alternative — backpressure — would let one
  stalled browser tab stall the model. A buffer that overflows its cap keeps its
  tail and says `complete: false`; a reader that joins then is told the reply
  starts above the stream rather than handed a fragment as though it were the
  whole.

  **What a watcher may do is what a socket on the branch could always do.** The
  inbox is the branch's (D12, D63), so any socket on it can steer, interrupt or
  answer an approval — which now means the laptop can Stop a turn the desktop
  started. That is the same account and the same branch, and refusing it would
  mean a window that can watch and not act, which is worse than either. The
  prompt already reaches a second window through `GET /api/branches/{id}/pending`;
  the resume only says `state: "approval"` so the card is fetched rather than
  waited for on the poll.

  **The costs, in one place.** One socket per view on screen, each with a session
  resolve and a `max(seq)` on upgrade — small, but connections now grow with what
  is open rather than with what is running. One step's frames held per live
  branch, bounded and dropped with the last socket. A live step can be replayed,
  so its tokens exist twice for as long as it streams. And a transcript follows a
  turn it did not start, which is the point, but it also means the reader cannot
  tell from the transcript which computer is running it — the machine chip and
  the rail are where that fact lives, as they already were.

  **Rejected: polling the log with a cursor.** This is D99's shape for task runs,
  and it fails here for the reason the frames exist: `tool_approval_required`
  carries the preview and `usage` carries the step's cost, and neither is a log
  row — the preview is deliberately not recorded because it describes an act that
  did not happen. A reader would need a second mapping from rows to frames that
  is not the one the live path uses, plus `/pending` for the card, and tokens
  would arrive in one-second chunks through the client proxy's thread-per-request
  `/api` forward. **Rejected: letting a watcher keep a turn alive.** A turn would
  then burn budget while a browser tab sat open on a branch nobody was reading;
  the owner's socket is the consent to spend. *Amended by D119:* the consent is
  the branch's attached windows, not one socket. A watcher does keep a turn
  alive while it is attached — and the last reader leaving stops it — so the
  rejected case, a turn burning with nobody able to watch, stays rejected.
  **Rejected: one account-wide stream.** It would carry the same frames with an
  extra branch id on each, and every window would filter what it holds — the
  socket is already per branch, and D63's rule that a connection is a branch is
  what makes the authorisation check one lookup.

  **What it does not change.** Task runs still poll their own log and are still
  not watchable (D99): an agent step's session is scoped to its run and has no
  window. Nothing here is persisted — a feed lives while a socket does, and a
  restart loses a buffer, not a fact. Watching records nothing: a person reading
  their own work is not an act the chain answers for, the same rule as
  `GET /api/active`, and a second viewer changes no row and no permission.

- **D114 — A client with no appliance address asks for one at its first
  sign-in.** A `.pkg` install has to work without a terminal (D75), and the
  address is a per-install fact no package can know. The login card therefore
  carries an address field while the installation has none: `run` starts the UI
  without a server, `POST /api/login` accepts a `server` field only in that
  state, normalises it (https unless it is loopback http), refuses a remote
  http address with the same sentence `login` uses, and stores the address and
  the session cookie only after the core accepts the credential. The daemon's
  transport asks the session for its endpoint on every connect, so the login
  that stores one wakes it without a restart. `neuman-client login` remains
  for a scripted install.

  **Rejected: an installer prompt or an MDM-only setting.** A postinstall script
  cannot know which person will use the Mac, and a download that requires a
  profile before it can sign in is not the artifact D75 describes. **Rejected:
  a first-run app with its own window.** It would be a second UI to keep in
  step with the login card, for one field that exists once. **Rejected:
  storing the address before the credential is checked.** A typo would leave
  the client pointed at an appliance the person cannot use, and the next run
  would have no obvious way back to the field.

  **The cost:** the login card has one conditional field, and the proxy has one
  client-only body key it strips before forwarding. The state is still
  `session.json`; the daemon can start before it exists; and a headless client
  (`--no-ui`) still has no card, so it still needs `login` or `--server`.

- **D115 — A self-signed appliance is trusted from the login card, never
  silently.** The macOS Keychain is not the bundled Python's trust store; a
  certificate added with `security add-trusted-cert` is trusted by `curl` and
  Chrome and still unknown to OpenSSL (N194). So a `CERTIFICATE_VERIFY_FAILED`
  from the appliance turns the login card into a decision: the client fetches
  the certificate without verifying it, shows its subject, names, validity and
  SHA-256 fingerprint, and writes a PEM bundle of the public roots plus that
  certificate only after a person presses **Trust**. The request carries the
  fingerprint that was shown; the client fetches again and compares before
  writing, so a certificate that changed between display and consent is a
  refusal rather than a new decision. The bundle lives at
  `~/Library/Application Support/Neuman/client/ca.pem` and the process sets
  `SSL_CERT_FILE` to it, which every tool process inherits.

  **Rejected: trusting the first certificate automatically.** It is the same
  code and removes the one thing that makes first use safe, which is a person
  comparing a fingerprint with what their administrator published. **Rejected:
  turning verification off for the appliance.** A client that cannot tell the
  appliance from anything else on the path has no use for TLS. **Rejected:
  depending on the Keychain.** It is the wrong store for the Python process and
  would make `curl` working look like the client should work.

  **The costs:** first use is trust-on-first-use, the fingerprint is only as
  good as the channel the administrator used to publish it, and only the leaf
  certificate is fetched. A deployment behind a private CA should have the
  administrator write the same `ca.pem` with that CA's certificate. The login
  card is one more place a technical value is shown, which is the price of not
  asking a client user to open Terminal.

- **D116 — The window reported this Mac's own facts, because a terminal is not
  part of the product.** `doctor` already knew the browser, profile, browse
  socket, session, appliance and TCC state, but a person with a signed `.pkg`
  has no reason to own a shell. Settings › **This Mac** read `GET /api/health`,
  answered by the client, and drew the same facts with a **Check again**
  button. The TCC reading used the same function as `doctor`, so the window and
  the terminal could not disagree, and a withheld folder was named where the
  person was already looking, with the Full Disk Access pane one click away.
  The facts were host state, not policy: nothing there granted anything, and the
  route sat behind the same loopback token as every other local route.

  **The costs:** the window could prompt macOS for a folder the role grants (the
  check is a read), and it showed paths an operator would otherwise see only in
  a support call. Both were the point: a silent `Permission denied` from a tool
  was the failure this replaced.

  **Removed by D121.** The section and its route are gone, and the cost this
  entry accepted — a refusal reachable only from a terminal — is paid again.

- **D117 — The signed macOS package is a GitHub Release asset, not a Workers
  static asset.** Cloudflare Workers Assets caps an individual file at 25 MiB;
  the signed package is about 28 MiB. A page in `public/neuman/` therefore
  cannot carry it, and a build that includes it fails rather than publishing a
  truncated download. The site keeps the package metadata and install steps;
  the `.pkg` itself is attached to a `v<version>` release in
  `lukebodmer/neuman`, and the page's `macUrl` points at the release download.
  The artifact still has to pass `pkgutil`, `spctl` and `stapler validate`
  before it is attached, and its checksum belongs in the release notes.

  **Rejected: keeping the package under `public/neuman/`.** It is over the
  limit and the deploy fails; discovering that after the page points at it
  leaves a 404. **Rejected: splitting or repacking the signed package.** A
  split installer is not the signed artifact a person can verify. **Rejected:
  an R2 bucket for one file.** It would work and keeps the domain, but adds a
  bucket, binding and credential for a download GitHub already hosts publicly.

  **The costs:** the download depends on GitHub's availability and the release
  staying published, so the page and the release have to be deployed together;
  a deleted release is a dead link. A package cannot be replaced under a release
  tag without changing what users verify. *Amended by D135:* the page reads
  `release.json` from the latest release rather than a hand-set `macVersion`, so
  the version is produced once by the release; the package and the tag must
  still name the same version.

- **D118 — A window may start a session on any machine its role grants, and
  the chooser offers only the paths that machine has.** D112 made the branch the
  address, but creation still named the window's own computer: the server
  accepted any enrolled label, while the draft sent `localMachine` and the
  machine chip was hidden until a session existed. A Mac could not start work on
  the desktop without an API call or a fork after the first turn. The same gap
  showed in the directory chooser: `readable` is `expand_paths(files_read, home)`
  — a grant list, not an existence list — and the roots panel drew it without
  asking the machine, so the Mac offered `/home/lj/...` because a literal grant
  survives expansion. `$HOME` fixes which home a path belongs to; it does not
  make the folder exist.

  **The rule.** A new conversation's machine is a choice, defaulting to this
  window's (or the first granted machine that is connected when the role
  withholds the local one). Any machine the role grants and that is connected
  may be chosen; `startSession` sends it. Changing the draft's machine clears
  the staged working directory and attachments, because a path is a path on one
  computer (D112, N186), and re-reads policy. An open branch is unchanged: a move
  before its first `tool_result`, a fork after it.

  **The master list stays one list.** The admin Roles page is the master list
  for every machine. `$HOME/...` is the portable spelling; an absolute path
  names one machine's directory. The chooser asks the selected machine which of
  the granted roots answer a listing, and offers only those. A root that is not
  there is dropped silently — a second list of absences is noise, and the path is
  not a choice. A machine that is not connected is a different case: its
  directories cannot be checked, and the panel says so rather than guessing.

  **The server agrees at every door.** `POST /api/sessions` runs
  `check_machine`, so a role that narrows machines refuses at creation rather
  than creating a session whose every call is denied; `/api/machines` carries
  `granted`, so the menu does not offer a place the role excludes; `browse`
  answers `machine_unavailable` for a machine with no client instead of a 500;
  and a live row on `/api/active` carries `machine`, so the rail can say where
  the work is before the session is opened.

  **The costs.** The roots panel costs one dispatch per root when it opens (a
  root that answers is also the listing opening it uses, so the probe pays for
  itself); an offline machine cannot be checked at all. A person who works on a
  remote box picks it for each new conversation, because the default is
  deliberately the computer in front of them. The draft's chip becomes a control
  and the machine menu gains a verb it did not have. And a path that exists on
  two machines is still reachable on both: only a machine-keyed grant could
  separate them, and that is a policy-shape change this does not take.

  **Rejected: per-machine path grants.** The complaint was a chooser offering
  folders that are not there, not a permission that leaked; a `(machine, path)`
  key would add a second list to author and migrate for a case the existence
  probe already answers. **Rejected: keeping creation local-only.** It fails the
  headless machine the product exists for, and `docs/platforms.md` already said
  sessions there are started from the owner's computer. **Rejected: offering an
  absent root dimmed with "not on this machine".** It is a second list whose
  only content is what cannot be chosen; the machine's name in the header says
  whose list it is, and the absence is the answer. **Rejected: probing on every
  policy read.** Existence matters when a picker is open, not when a model is
  chosen; the cost belongs to the act that needs it. **Rejected: a sticky
  "last machine" default.** A new conversation starts where the person is; a
  remote worker who wants another machine says so, and the chip says it heard.

- **D119 — A turn belongs to the branch while a window is attached; the last
  window leaving stops it.** D63 made the socket that sent the message the
  turn's life, and D113 kept that while letting other sockets watch. A second
  window could see the turn, steer it and stop it — and closing the window that
  started it still cancelled it, even with three windows holding the branch.
  That is the wrong shape for the account's work seen from every computer: a
  laptop lid closing should not stop tools running on the desktop. D113 rejected
  "letting a watcher keep a turn alive" because a tab nobody reads would burn
  budget; this is the narrower rule that answers it. The turn ends when **no**
  window is attached, so there is never a turn nobody can watch. Presence is the
  consent to spend, not the socket that typed the first message.

  **The rule.** Every socket on the branch counts as a reader, watching or not.
  The turn runs while at least one is attached. Any attached window may steer or
  stop it through the branch's inbox. When the last socket detaches, the core
  posts the interrupt that denies a parked approval and cancels the registered
  task. A socket that failed its upgrade unwinds its own reader count; only a
  socket that attached may decrement it. The feed keeps the branch's buffer for
  the readers that remain and is forgotten with the last one — it is never kept
  for a turn nobody can watch.

  **The window stops guessing.** A socket closing no longer means this window's
  turn died: it may have been one of several readers. The client clears its
  local running state so the composer does not steer a turn that may be gone,
  and the `resume` on reconnect or the `/api/active` poll is the authority. The
  poll may clear a view only for a poll issued after the turn started, so a
  stale answer cannot cancel a new turn on screen.

  **The costs.** A background tab on another machine keeps a turn spending for
  as long as it is attached; the per-turn step and budget limits are the bound,
  and the alternative is killing work when the originating lid closes. "Who
  started the turn" is no longer a fact the server keeps for lifetime purposes
  — the audit still records the acting account and the machine of every dispatch.
  A window whose socket drops shows the branch as idle for up to one poll; a
  message typed in that window is a new turn rather than a steer, and if the
  turn is still alive the server answers `turn_in_flight` — a refusal the reader
  can see, rather than a steer posted into an inbox no turn is draining.
  **Rejected: detached turns with no window.** D63's objection stands — a
  conversation is not a scheduler, and a turn nobody can watch is budget spent
  on faith. **Rejected: handing ownership to one watcher.** It needs a second
  ownership message and a rule for which watcher; presence is one rule for every
  socket. **Rejected: asking the closing window to confirm.** The failure is the
  close, not an intent to stop, and a dialog on a lid closing cannot be
  answered.

- **D120 — An account sets the tools a new conversation starts with, and the
  chooser draws packages as buttons.** D50 made `tool_selection` a property of a
  branch, so every new conversation began with every granted tool: a person who
  never wanted a mutating tool had to untick it once per conversation, and the
  chip carried the same narrowing every time. The default is the account's
  answer to that, stored beside `default_model` and `default_reasoning` on the
  `accounts` row (0005). `NULL` is every granted tool and an array is a
  narrowing, exactly the distinction D50 makes on the branch; `[]` is a real
  default for a person who wants new conversations to start with no tools.

  **It cannot widen anything.** The client stages the default as the draft's
  `tool_selection`, the branch PATCH intersects it with `gate.grantable`, and
  the harness intersects it again when the schemas are built. No route reads
  `default_tools` to decide what may run. It is not policy, it bumps no
  generation and revokes nothing; an operator's grant remains the ceiling.

  **The chooser mirrors the Tools page.** Built-in tools remain one checkbox
  each. An enabled package is a card carrying the package's mark, name,
  publisher and selection state; the header switches every granted tool in it,
  and the package's tools are toggle buttons beneath it. The individual buttons
  are deliberate: `blender_view` without `blender` is the read-only/asking split
  the Blender package was built around (D100), and one package-level switch
  would take that choice away. A package is present only when it is enabled —
  it is not in the registry otherwise — and an ungranted tool stays visible and
  disabled with its reason, as in the built-in list. The same painter draws the
  composer's popup and Settings › Tools, so the two cannot disagree about what a
  package holds. *Amended by D169:* the composer's popup now draws enabled
  toolkits as one compact switch each; Settings › Tools keeps the per-tool
  split, and the two share the catalog grouping and logos rather than one DOM
  painter.

  **A default is a starting point, not a rewrite.** Changing it does not touch
  an open branch, and a draft the person has already changed by hand keeps the
  choice it holds while a default is saved behind it. A conversation created
  before the default existed is unchanged by it. The client keeps a flag for
  "the draft has its own choice" rather than testing for `null`, because Select
  all is itself a choice and `null` is its value.

  **The cost.** A tool choice now lives in two places — the branch being used
  and the account's default for the next one — so a person who wants a different
  starting set in two clients gets the account's answer in both, and changing it
  on one changes it for the other. The chooser's DOM is built in JS rather than
  in the markup, because one painter has to serve two dialogs; the price is that
  the package cards are not visible to a source test that reads HTML alone.
  **Rejected: a package-level switch only.** It is the shorter UI and it loses
  the per-tool split the package exists for. **Rejected: applying the default
  on the server at `POST /api/sessions`.** The default model and reasoning are
  staged by the client the same way, and a task's agent step or an API-created
  session has no person choosing a default; making creation read an account
  preference would give those paths a setting they never asked for. **Rejected:
  storing the default as a complete list of every granted tool.** It would
  silently withhold a tool installed tomorrow, the failure D50 already refuses.

- **D121 — Settings is for what an account chooses and what it may reach, so
  this Mac's facts left it.** Settings › **This Mac** was a support report in a
  dialog about the account: `doctor`'s browser, profile, browse socket, session,
  appliance and TCC reading, served by a client-local `GET /api/health`, in the
  one section that described the computer rather than the person using it. The
  section is gone, and so is the route behind it.

  **This reverses D116**, which put those facts in the window because a person
  with a signed `.pkg` has no reason to own a shell. The cost it accepted comes
  back with the section: a macOS TCC refusal — a folder the role grants that the
  OS withholds — is named only by `neuman-client doctor` again, so that support
  call starts by opening a terminal. What survives is the half the transcript
  carries: the tool result says the OS refused rather than policy, so the
  diagnosis is still visible in the window even though its cause is no longer
  shown there.

  **Rejected: keeping the route with the section gone.** Nothing else calls
  `/api/health`, and an endpoint with no reader is dead code with a URL — the
  next person has to prove it is unused before removing it, and until then it is
  a surface nobody promised.

  **D128 adds an act, not a reading.** Report a problem sits at the foot of this
  sidebar beside Sign out. It is not a section of facts about the machine — the
  thing this entry removed — but a button that opens a dialog and sends the
  account's own words and window to the administrators. The dialog is outside
  Settings, and the section list stays what this entry says it is: preferences
  and reach.

- **D122 — The popovers are one surface with eight bodies.** Approval, reasoning,
  machine, branch, context, tools, models and the working-directory chooser had
  each grown a header, a radius and a row rhythm of their own; four copies of a
  shadow is how four surfaces come to look like four families. They now share one
  shell (panel, hairline, 12px radius, one shadow), one header band (title and a
  right-aligned reading), one row (16px mark, flexible name, mono trailer, a
  reserved 14px check) and one current state (a faint accent wash, accent ink and
  the check). Captions divide groups; there is no footer row.

  **The check is reserved, not drawn on selection.** Every row carries the 14px
  mark and hides it with opacity, so becoming current does not move the name —
  the N53 trade again, one column over. A row's action (`Unload`, a package
  toggle) stays a control; the row itself is the choice.

  **The caveats moved into the rows and the figures.** A mode above the ceiling
  says `not permitted` on the row that is disabled; a price carries `~` for an
  estimate and `+` for a floor. The working directory's commit control stays in
  the crumb bar, where the target has a name; the bottom row and the explanatory
  sentence under each menu are gone because they cost a line and said what the
  row or the figure could say.

  **The cost:** all eight share a scroll behaviour and a row height whether or
  not a particular list wants them, and a surface that needs a different frame
  has to override one grouped rule rather than own its own.

- **D123 — The chooser's arrows belong to the caret only where it can move it.**
  The working-directory and attachment choosers are one field over three panels,
  and the field is the filter, so Left and Right were the caret's for as long as
  the field held any text. That is right about the middle of a word and wrong
  about its edges: a filter selects its top match as it is typed, so the row the
  person is looking at is the row the arrow should open, and requiring a Down
  first made the arrow that walks the hierarchy depend on a keystroke that had
  nothing to do with it. Right is now the caret's exactly as far as the caret can
  go with it — inside the text it moves, at the end of the text it opens the
  selected row — and a range selected with Shift still collapses under it. Up and
  Down still take the focus out of the field and onto the list, so the arrows walk
  a narrowed list, and a key typed from the list is routed back into the field.

  **Left keeps its claim on the field.** Climbing drops the filter — it narrows
  the level you are standing in, not a query with a history — so a Left pressed
  one time past the head of a word would throw away what was typed to get there.
  The asymmetry is deliberate: opening has no other keyboard door from the field,
  and climbing has three (`↰`, the left panel, Alt+Left).

  **The cost:** a hand that presses Right to be sure it is at the end of what it
  typed now finds itself a directory deeper, so a person who thinks of the field
  as a plain text box has one keystroke to learn. The narrower form — the top
  match taken by Enter, and Right only after a Down — is what 0.1.0 shipped, and
  it is what made typing a filter feel like a dead end.

- **D125 — The status line's five marks are one drawn family.** Approval's
  neighbours — reasoning, machine, branch, directory, tools — had each been
  drawn on the day its chip landed: a 20-unit monitor at 11px on a 1.4 stroke, a
  20-unit folder at 14px on 1.75, the typed character U+2442 for the branch, a
  filled 10px wrench, and a meter made of 2px CSS bars. Two grids, a font and
  five weights is what a row of chips looks like when it is assembled rather than
  designed.

  **The family.** 16 units with a 12-unit live area, a 1.5 stroke with round caps
  and joins, drawn at 13px — 1.22px of ink, which is the weight the folder
  already had and the monitor did not (0.77). A *place* is a closed enclosure
  (machine, directory, tools); a *relationship* is lines and nodes (branch); a
  *measure* is a bar per level (reasoning). The branch chip is drawn as the shape
  its menu opens — one node above, two below, joined by rails — so it is a
  picture of what it opens, and it no longer takes its weight, size and baseline
  from whichever font the fallback lands on.

  **The meter is drawn, not laid out.** `fillBars` emits one path per bar, so a
  model that declares three levels or five keeps the same 13px box; a longer ramp
  compresses its step rather than outgrowing the chip. **The cost:** the geometry
  lives in the script now, where a handful of `nth-child` rules used to say it.

  **The wrench stays filled, and pays for it.** The tools chip is the one
  subtractive control on the line — it narrows what the model is told exists —
  and the weight is the emphasis, so its mark keeps a silhouette where the other
  four keep an outline. A filled shape carries more ink than a 1.5 stroke at the
  same size, so it reads a shade heavier than its neighbours; that is the trade,
  not an oversight. **The cost:** the family rule is "one weight, except where a
  mark's job is to be heavier", and a sixth chip cannot take the exception
  without arguing for it.

  **Untouched.** The fork marker in the transcript still carries U+2442 at 14px,
  where it also wears a count and answers a different drawing problem; the
  composer's glyph row (attach, stop, send) keeps its own 20-unit grid at 18px,
  and the running-commands shell keeps the one it had, which already sat close to
  the family's weight.

- **D126 — Keyboard shortcuts are an account-scoped map over controls that
  already exist.** A chord opens the same surface its chip opens; it presses a
  control, and grants nothing. The registry in the chat window is the one list:
  the dispatcher, the tooltip painter and the Settings editor all read it, so an
  action cannot exist in one and be missing from another. The defaults are
  `Alt+A` approval, `Alt+R` reasoning, `Alt+M` models, `Alt+H` machine (H for
  host, because M is the model), `Alt+B` branches, `Alt+W` working directory,
  `Alt+T` tools, `Alt+G` context, `Alt+J` running commands, `Alt+S` sessions and
  `Alt+,` settings. A chord is a modifier plus one printable key; bare keys and
  the keys the window already gives a meaning to — Escape, Tab, Enter, the
  arrows, Space, Backspace/Delete — are refused, and the browser's own editing
  chords (`Ctrl/Cmd+C/V/X/A/Z`) are reserved. The cost: no `?` help binding, no
  function keys, and one chord per action rather than a sequence.

  **The map belongs to the account, and holds only the overrides.** It rides
  with the identity beside the palette, because it is muscle memory rather than
  a property of one browser, and because a future `customize-neuman` tool has to
  be able to write it (D53). Storing the whole map would freeze today's defaults
  into every account, so `NULL` and `{}` both mean "every default" and a row is
  written only for an action that changed. The server checks the map's shape — a
  bounded object of action id to printable chord — but not the action names: a
  newer client may add one, an older client ignores ids it cannot name, and a
  stored chord the client cannot parse falls back to the default (0006). The
  cost: a conflict with one machine's browser follows the person to the next
  machine, and the editor is where that is undone.

  **A tooltip carries the name and the chord in force.** `setHint` puts
  `Approval level (Alt+A) — safe: ask before writes` into the `title` the
  control already had, stores the state detail on the element, and
  `paintShortcutHints` rebuilds every one of them when the keymap changes. The
  same value goes into `aria-keyshortcuts`, where the control modifier is
  spelled `Control`; a screen reader gets the chord even though a native
  tooltip is a pointer's affordance. A control with no binding keeps its
  existing title.

  **A command modifier is matched by physical key.** Option+letter composes a
  character on macOS — Option+A arrives as `å` — and Ctrl+letter can arrive as a
  control character, so a chord with Ctrl, Alt or Cmd takes its base key from
  `event.code` rather than `event.key`. On every platform the recorder refuses a
  chord without Ctrl, Alt or Cmd and refuses a duplicate, naming the action that
  holds it. Settings is modal, so shortcuts pause inside it except the one that
  closes it; a chip hidden in this session (one branch, no jobs, no reasoning
  levels, fewer than two tools, no context reading) has nothing to open and its
  chord does nothing. The cost of the defaults: Firefox reserves Alt+letter for
  its menu bar, so some chords are eaten there; Chromium — the browser Neuman
  opens — leaves them to the page, and the editor is the way out.

- **D127 — A steer is queued, applied at the step boundary, and the turn waits
  for it.** The composer has said "Steer this turn" mid-turn since 0.1.0, but
  the message was invisible until the harness drained it, and a steer that
  arrived during the last card fell into the next turn — after that turn's
  prompt, in both the log and the transcript (N23). The core still owns the
  queue; the window now says so immediately. A queued row sits above the
  composer, dim and outside the transcript, and the server's echo removes it.
  The insertion point does not move: the top of a step, after the previous
  answer's tool calls have been answered and before the next request is built.
  That is pi's `postTools` boundary, Codex's "after next tool call", the
  Copilot SDK's "after the committed tool call, still within the same turn",
  and OpenHands' next step. pi's issue asking to interrupt the running tool and
  apply a steer immediately was closed as not planned, and this does not revive
  it.

  **The turn takes one more step rather than ending under the message.** When
  the model stops and a steer is waiting, the loop continues while the step
  budget allows — pi's inner loop is literally
  `hasMoreToolCalls || pendingMessages.length > 0`. When the budget is spent the
  turn ends with `max_iterations` rather than `stop`, because the cap is what
  stopped the answer from being given; `_finish` folds the leftover into the log
  before `turn_complete`, so it is the last user row of the turn it was typed in
  and the next prompt follows it. A steer that lands in the few awaits between
  that drain and the task ending still waits in the branch's inbox and is
  drained after the next prompt; the window keeps its queued row until then.
  Ordering that case before the prompt would need a durable marker in the log,
  because the projection derives `opens_turn` from row order.

  **The window's row is the one optimistic draw, and it is outside the
  transcript.** It is a strip above the composer (`#queued`), not a row in
  `#log`: the transcript is what the core holds, and a row in it the core had not
  written would be the one place the window's guess and the record looked alike.
  The row is dim with a dashed edge: a shape cue as well as a colour one, which
  is what keeps it legible to a reader who cannot see the hue; the strip's
  accessible name says what the rows are. `steer` and `user_message` gain an
  optional `client_id`: the window mints it, the core echoes it on the row's
  frame, and the window removes exactly that row. It is never logged and never
  reaches the model; content is the fallback for a core that does not echo one.
  Codex keeps the same pair — an echoed submission id with a content key for
  servers that do not echo it — which is where the shape comes from.

  **A steer that misses its turn is never dropped.** Every implementation that
  has matured past a prototype queues or demotes it: pi keeps it in `pi.inbox`
  and places it before the next input; Codex moves a rejected steer to its
  "end of turn" section; the Copilot SDK moves it to the front of the next-turn
  queue. Refusing it — which this design first proposed — loses the text on a
  client whose box is already cleared, and turns a correction into a refusal the
  person has to retype.

  **The costs.** A steer at the step cap is logged but not answered until the
  next message; the transcript shows it and `done` says `max_iterations`, so the
  reader is told rather than left to infer. The strip is the window's own
  bookkeeping: a socket that dies between the send and the echo leaves the row in
  place until the next turn drains it, and a reload loses the row (the message
  survives if the core accepted it). The schema gains one optional field on two
  frames. And a person cannot take a queued steer back yet — pi has
  Alt+Up, Codex edits the last queued message, opencode has a queue panel —
  because the inbox has no per-message identity to address. That is the next
  change, not this one.

  **Rejected: logging the steer when the socket receives it.** The row would
  exist before the model had read it and could land between a tool call and its
  result; the log records what the model saw. **Rejected: a `steer_queued`
  frame.** It would be a second outbound type that is not a projection of a row,
  and it still needs the same reconciliation the echo already provides.
  **Rejected: persisting the client id.** A pending row is a fact about one
  browser, not about the conversation. **Rejected: ordering the post-`done`
  race before the next prompt.** The projection would have to know the row is a
  steer, which means a durable marker in the event payload for a window measured
  in milliseconds per turn.

- **D128 — A report goes to the appliance's administrators; only they decide
  whether it leaves.** The first shape considered for “report a bug” was a
  prefilled GitHub issue opened from the chat window: no token, the person's own
  GitHub account, the person's own browser. It is small, and it makes every user
  a publisher. A business appliance is not a public project: the person's
  screenshot can show a client's files, the words can name a patient, and the
  administrator is the one accountable for what the appliance holds. The report
  now goes to the admin inbox first.

  **What the person sends is the window's account of itself.** The description,
  a screenshot of the tab (taken through `getDisplayMedia`, with the report
  dialog and its scrim hidden), and a bounded snapshot: versions and dispatch
  shapes, viewport and theme, the session and branch ids, the machine, model,
  approval and tool names, the last forty *state* frames (type, seq, tool, exit,
  error code — never a token, an argument or a result), the last ten render or
  uncaught errors, and whether a picture is attached. The conversation is not
  copied: the branch id is the pointer, and an administrator can open the log
  under the authority that already lets them read any account's session. That
  split is the point — the report carries what only the window knows, and the
  appliance already holds the rest.

  **The inbox is the admin page's.** `POST /api/reports` stores the row and the
  picture (`reports`, `report_screenshots` in migration 0007). `GET
  /api/admin/reports` lists new, open and closed; the detail marks the first read
  and returns the snapshot; the picture has its own route; close and delete are
  explicit acts. Every read, close and delete appends `report.read`,
  `report.close` or `report.delete` with the administrator and the report's
  owner — the same answer `session.read` gives — and none of them carries the
  description or the snapshot. `report.filed` names the row and whether a
  screenshot was attached. The overview's Needs attention card and the Reports
  nav badge are the same count, so the inbox is findable on the first screen.

  **Leaving the appliance is an administrator's act.** The detail offers Copy
  for GitHub (a markdown body built from the report, editable after pasting) and
  Download screenshot. There is no GitHub token in the window, the client or the
  server, and no request from the appliance to GitHub: the administrator copies
  into their own browser, or sends it to their own tracker, or fixes the
  appliance and closes the report. The audit chain can say the report was read
  and closed; it cannot say a browser posted it, and it does not pretend to.

  **The costs.** A report is a support record, not a ticket system: no
  assignment, no reply channel, no SLA — `handled_by` and a note are the whole
  workflow. The screenshot is stored at rest and therefore in every backup, so
  it is as sensitive as the session images beside it; an administrator can delete
  the report and its picture, but there is no automatic report retention, because
  silently deleting someone's request for help is the wrong failure direction
  (the session and audit retention rules already say why). A report cannot be
  filed while the core is unreachable or the person cannot sign in; that is the
  `doctor` path. The person needs no GitHub account and the appliance needs no
  internet for a report to be useful. And an administrator who is not a
  developer may only be able to forward it — which is still the right first
  reader, because they know the deployment and can redact.

  **Rejected: the direct GitHub handoff as the default.** It is the smaller
  feature and remains available through Copy for GitHub, but it puts the
  public-disclosure decision on the person with the least context and makes a
  private appliance depend on a public account. **Rejected: a client-side GitHub
  token.** It would be a secret in the reach of the tools that already run as
  the person, and an OAuth flow is a larger surface than the whole inbox.
  **Rejected: the appliance posting to GitHub.** It breaks “the appliance's own
  outbound path is the model gateway”, and a project token cannot be shipped to
  every deployment. **Rejected: a project-run relay.** A third party in the
  privacy model and a spam surface, for a feature a copy button covers.
  **Rejected: not storing the report.** Without a row there is no inbox, no
  read audit and no picture; the administrator would be back to asking the
  person to reproduce it.

- **D129 — The administration page reports the network and does not set it.**
  Its **Network** pages answer what a new deployment asks first: **Connections**
  whether the session surface is on loopback or on the network and at what
  address a client would reach it, **Machines** which computers are attached.
  The address, the port, TLS, the certificate the process loaded, the host's
  interfaces and routes, and the machines are read at request time — from
  `Settings`, from the certificate file, from the host and from the machine
  store — and none of them is a value these pages write. The one field an
  operator writes is the notes on a machine (D112), told to the model and not a
  network setting. The first three stay where D68 and D104 put them, the module
  or `/etc/neuman/server.env`, applied by a restart; the pages name both
  spellings and the restart command, and `neuman-admin status` carries the same
  three facts for a script.

  **Why not let it write them, which is what an operator asks for.** Four
  reasons, each sufficient. The server cannot apply a listen-address change:
  there is no root component (D1), the unit is `User=neuman` under
  `ProtectSystem=strict`, and a process that re-execs itself takes the admin
  socket down with it — the one surface that could undo a bad bind, on a
  headless appliance whose only way back is a console. The page is served by a
  *client* over that same port, so the tab that changed the bind is the first
  thing to stop working, and a self-revert would be as invisible as the change.
  A database value would be a third home for a fact that already has two (the
  module and the package's conffile), the second source D68 removed: a copy
  that stops being true after the first edit. And it would not fix the failure
  it is reached for — a port opened in the page and closed by
  `networking.firewall` is indistinguishable, from inside, from one that is not
  bound at all.

  **What it costs.** An operator who came to change the address leaves with a
  file to edit and a unit to restart: a longer path than a form, and on NixOS a
  rebuild rather than a restart. The pages cannot warn about a firewall they do
  not own, so Connections' "what this page cannot know" paragraph is the whole
  of that guidance.

  **Rejected: a privileged helper that owns the listener** — a small root unit
  taking a request over a socket. It would make the page able to apply the
  change, and it would add a root component to an appliance whose security
  model states there is none (D1), for a value an operator changes once per
  machine.

  **Rejected: storing the value and letting a restart pick it up.** That is the
  shape D104's closing paragraph names: the deployment owns a value and the
  page says so, never a seed that is consumed once and then lies. If Nix-side
  configuration returns, it returns as the assertion the pin was trying to be,
  over the whole runtime document — not as one field where the module and the
  panel both claim a vote.

- **D130 — The deployment declares the name clients dial, and the page ranks it
  first.** `services.neuman.publicName` on NixOS, `NEUMAN_PUBLIC_NAME` in
  `/etc/neuman/server.env`, read once into `Settings`. Connections recommends
  that URL above every address it finds, marks it `preferred`, and reports an
  error when the certificate does not carry it. The rest of the candidates stay
  on the list, because the page still cannot resolve one.

  **Why it was needed.** The certificate's names were the only place a
  deployment expressed "this appliance is `nemo.lan`", so the page drew every
  SAN as an equal candidate and said, honestly, that it could not resolve any
  of them. On a host whose name has AAAA records and whose bind is `0.0.0.0`,
  the one URL the certificate is *for* was the one that timed out for a client
  preferring IPv6 — and nothing in the product could record that the operator
  meant the name, not the address.

  **Why not infer it.** The certificate is a set of names, not a choice among
  them; `nemo.lan`, `nemo`, `nemo.local`, `127.0.0.1` and an address are five
  equally valid answers, and picking the first alphabetically would be a guess
  presented as a recommendation. **Rejected: resolving the name from the
  appliance.** It would prove what this host's resolver says, not what the
  client's says, and it would add a network call to a page whose value is that
  it makes none.

  **What it costs.** One more deployment field to keep in step with DNS, and a
  value the server cannot verify: a wrong `publicName` makes the page
  confidently wrong. The cost is bounded by keeping the other candidates — the
  page recommends, it does not conclude — and by the coverage check, which does
  catch the one mismatch it can prove.

- **D131 — A self-signed certificate is generated on the appliance, and
  regenerated only when its names change.** `services.neuman.tls.selfSigned.names`
  turns on an `ExecStartPre` generator that writes `/var/lib/neuman/tls/cert.pem`
  and `key.pem` before the server reads them: key `0600` owned by `neuman`, SANs
  classified as `DNS:` or `IP:` from their shape, and a `names` stamp so the same
  list keeps the same identity.

  **Why on the appliance.** The module used to own only the *paths* to TLS. An
  operator had to run `openssl` by hand, put the certificate in the tree, put
  the key in a secret manager, and wire `security.pki` for a client on the same
  host — four touchpoints for one idea, in a deployment whose normal case is a
  LAN name no public CA will issue for. A private key in the Nix store would be
  world-readable by construction, and a store path cannot be regenerated when a
  name changes, so the generator has to run on the machine.

  **Why not generate-if-missing.** A host renamed from `nemo` to `nemo.lan`
  would keep the old SANs, and the failure would be a verification error at every
  client that dials the new name — which reads as a TLS bug rather than a stale
  certificate. The stamp makes the declared names the input.

  **What it costs.** The key lives in the state directory, so it must be backed
  up with it: a restore without the state directory makes every client trust
  the appliance again (D115). Regenerating is a client-facing event by design;
  a restart is not, which is why the stamp exists. And a certificate a proxy
  terminates is still not this file — the page says so, and the module cannot
  see past the proxy.

  **Rejected: ACME as the only path.** A public name and an HTTP-01 challenge
  do not exist for `nemo.lan`, and DNS-01 needs a provider the appliance has no
  business holding credentials for. **Rejected: a certificate built in Nix.**
  The key would enter the store, and the store is readable by every process on
  the machine.

- **D132 — Privileged setup is a command an administrator runs, not a component
  the appliance holds.** The Ubuntu package ships `neuman-setup`: root-only,
  `--dry-run`, idempotent, writing `/etc/neuman/server.env`, generating the
  certificate when asked, opening the port in ufw when ufw is active, and
  restarting the unit. The NixOS half needs none of it — the module is the
  deployment — and its Connections page prints the block the command would
  write.

  **Why a command and not a daemon.** The server cannot apply a listen
  change without root (D1), and a root helper would have to be argued as a new
  trust tier: a new row in `docs/security-model.md`, an answer to which
  accounts may re-bind the appliance, and sandboxing away from the database,
  the weights and the devices or the VM assertions that hold those properties
  weaken. An operator who already has sudo does not need any of that: the
  authority is the one they already hold, and it exists only while the command
  runs. `neuman-setup` is the shape `UPDATE_COMMAND` already chose for the
  client — the unprivileged part names the privileged act rather than acquiring
  the ability to perform it.

  **What it costs.** A step and a shell command rather than a button; a root
  command trusted to write only what it names; and no ability to verify DNS or
  that ufw is the host's only firewall, so it prints what it could not check.
  The page's **Set this up** card generates the same command from the form, so
  the step is one copy and one paste rather than four files and an `openssl`
  invocation.

  **Rejected: a page that applies on the package too.** It is the same
  privileged helper under a different name, with the additional problem that
  the page is served by a client over the port it would change. **Rejected:
  storing the values in the database.** D68 and D104 already say why: a copy
  that stops being true after the first edit is the second source the
  deployment configuration exists to avoid.

- **D133 — Whether a local model fits is a measurement *and* a floor, and the
  panel says which.** A local tile used to carry `fits`, a boolean comparing the
  preset's measured VRAM with the card's total. Three of the four shipped local
  presets have no measurement — nobody has run 200 GB or 508 GB here — so the
  boolean was null, and null was drawn as nothing at all: the largest models,
  where the question matters most, were the tiles that said least. A machine
  with a 1080 could be taken from "507.8 GB", through a 508 GB download, to a
  load that died in llama.cpp's "failed to init model/context" — the same error
  the load-refusal code already calls the one an operator cannot act on.

  **Two kinds of fact, because they fail differently.** A measurement is true of
  the settings it was taken at, so it can never refuse anything: a lower window
  or a compacted cache fits a smaller card, and `_no_room` has always let those
  through. The size of the weight files is invariant — no setting moves it — so
  a model whose weights exceed every kind of memory here is a load that cannot
  succeed, which is a fact and not a prediction. The comparison is against the
  GPU's memory *and* the system's, because llama.cpp offloads layers to the CPU:
  a model too large for the card is not necessarily too large for the machine,
  and only the sum separates "runs slowly" from "cannot run".

  **`unknown` is a verdict.** No GPU sample, no measurement, and an unreadable
  `/proc/meminfo` are three different sentences, and all three are sentences.
  Silence reads as *nothing wrong*, which is the one thing the panel must not
  say above a 508 GB download.

  **The page draws the verdict; it does not compute one.** The server composes
  `verdict` and the reason that carries the numbers, so the arithmetic and the
  sentence explaining it cannot drift — the panel had `gigabytes(gpu_mib)` where
  every other call site used `gibibytes`, so the one tile with a measurement said
  "fits 0.0 GB" on a 24 GB card. The page's own contribution is a filter, **Runs
  here**, and not a recommendation: the choice set is a handful of presets,
  ranking them is a sort, and a computed score would be the first place in this
  tree where a number nobody verified is presented as a fact about a model (D39).

  **What it costs.** The system's memory is read from `/proc/meminfo` by the
  server, which holds no device (D30) and now does not have to: it is a number,
  not a capability, and asking the sampler unit for it would widen the one unit
  that holds the GPU. The figure is a snapshot, so RAM added tomorrow is unseen
  until the page is read again, and a verdict is only as good as the sample
  behind it — which is why the page prints the card and its free memory in the
  line above the tiles, so a reader can see what the verdict was judged against.

  **The download is still allowed.** Refusing it would refuse to let an operator
  fill a directory for a machine they are about to build, and D79 adopts files
  by hash precisely so weights can arrive by any route. So the dialog says what
  running it here would cost, names the smallest preset that would, points at
  the cloud tab, and labels the action **Download anyway** — the label being the
  last place a warning reaches someone who read none of the dialog.

  **Amended by D138:** on a machine with several cards, "the GPU's memory" is
  the aggregate of the device list, not the largest card. The panel's suggested
  window is an estimate and does not turn a `fit not measured` tile into a
  measurement; the rule above still governs a run at one policy.

- **D134 — 3D Slicer is a package of D100's shape, and the differences are the
  ones its own application forces.** Slicer is the second tool package (D101),
  and nothing about the seam is new: a `requires` the person installs, a host
  the client starts on demand, one `0600` socket at
  `$XDG_RUNTIME_DIR/neuman-slicer.sock`, `NEUMAN_HOST_SOCKET` naming it to both
  ends, and three tools split by what asks — `slicer` changes and prompts,
  `slicer_scene` and `slicer_view` only look (D59, D100). What is new is
  everything the application does differently, and each difference was decided
  rather than inherited.
  **No MCP, and this time with Slicer's own evidence.** Slicer ships a WebServer
  module whose `/slicer/exec` endpoint runs arbitrary Python, and its manual
  says enabling it "is effectively the same as giving the user of the API the
  password to whatever account is running Slicer" and that all users who can
  reach the port are assumed trusted. That is a TCP listener with an `exec`
  checkbox, the thing D100 replaced for Blender; the published Slicer MCP
  server drives exactly it, through a second interpreter (`uvx`) the client
  would have to acquire. So the technique the integrations use — run code
  inside the running application — is the one taken, and the protocol and the
  port are the ones left.
  **The startup hook is first-class.** `--python-script` runs the script from
  `qSlicerCoreApplication::handleCommandLineArguments`, which a
  `QTimer::singleShot(0)` calls after `startupCompleted` — on the main thread,
  inside the event loop, with the window up. `--no-main-window` is never
  passed: it makes a run execute the script and exit, which is the opposite of
  a window the person works in.
  **Main thread only, with a re-entrancy guard.** Slicer's Python, VTK render
  windows and Qt are main-thread objects. The socket thread queues and waits, a
  `qt.QTimer` drains — the `bpy` shape from D100 — and the drain refuses to
  re-enter, because a capture calls `processEvents()` and the timer can fire
  while a request is still on the stack.
  **Undo is a scene snapshot, and the host makes it true.** `mrmlScene.Undo()`
  restores a copy of the scene's nodes, so one `exec` call is one Ctrl-Z; the
  host pushes that state before the code runs and turns the scene's undo flag
  on, because a `vtkMRMLScene` starts with it off. Nodes created through
  `AddNewNodeByClass` arrive with undo *disabled*, so the host enables it on the
  nodes a call created — without that, the commonest change there is would
  survive the undo the tool promises. A snapshot is a deep copy of the nodes, so
  `undo: false` exists for a run of small edits on a scene with large volumes.
  **The picture is the person's view.** `slicer_view` captures the layout, one
  slice view or the 3D view through Slicer's own `ScreenCapture` logic, and
  moves nothing: there is no camera-axis or slice-offset argument, because the
  camera is a node in the scene and moving it would change what the person is
  looking at. The cost: an agent that needs another angle asks the person, or
  changes the view with `slicer` and captures after.
  **Their Slicer, their DICOM database.** The host passes nothing that
  separates Slicer's settings or DICOM index, because the window is the
  person's and their data is already open in it. Two consequences are stated
  rather than hidden: two Slicers share one settings file and the last closed
  wins, and a series imported through `import_dicom` stays indexed in the DICOM
  database after the conversation. `--disable-settings` is the switch if the
  first becomes a problem, and it would cost the person their own profile.
  **What it costs.** `exec` is arbitrary Python as the user, approved per call —
  the `python` tool's blast radius plus the open scene. `paths` is checked
  against the write surfaces because the tool is mutating, so a DICOM folder on
  a read-only share has to be copied somewhere writable first. Scene content —
  patient names, study descriptions, labels — reaches the model as data like any
  other tool output (D23). Neuman does not install Slicer: the person does, and
  a machine without it answers `missing_program` with where to get it (D101).
  Linux only, for now, for Blender's reason: on macOS Slicer is an app bundle
  rather than a name on the PATH.

- **D135 — A release is one version, one tag, every platform's artifact, and a
  draft until a person publishes it.** `VERSION` at the repository root is the
  only product version; every package, Nix derivation and `__version__` carries
  it, and `deploy/release/check_version.py` refuses a tree where they disagree.
  A tag `vX.Y.Z` starts a workflow that builds the Ubuntu packages on Linux and
  signs and notarises the macOS package on an Apple-silicon runner, attaches
  them to a **draft** release, then writes `SHA256SUMS` and `release.json`.
  Publishing is a separate, human action. `main` remains the development line;
  users pin the tag.

  **Why one version.** The parts share one wire contract, one schema and a
  client floor; a release that moves one part and not another is a compatibility
  statement nobody wrote down. It is also the question a user actually asks —
  “what version do I have, is it newest, what do I download” — and one number
  answers it for the site, the client's `/versions` card and the audit record.
  Per-part versions only pay when parts ship independently under a matrix.

  **Why a draft.** The alternative was per-platform release scripts, and it
  failed exactly as expected: `v0.1.1` was the macOS client and `v0.1.2` the
  Ubuntu server, because each README ran `gh release create` for its own file
  (N208). A draft is invisible to everyone but the maintainer, so a missing
  platform is an incomplete draft rather than a release; it also removes the
  prerelease-version problem, because the candidate is the draft and the bytes
  tested are the bytes published.

  **Tags are annotated, not signed.** `git tag -a` records the tagger and the
  message, which is what a release needs. `-s` would need a release signing key
  that the project does not hold, and a signature nobody verifies is not a
  control. The real controls are GitHub's tag protection for `v*`, the signed
  apt repository and the Developer ID certificate on the macOS package. A
  signed-tag policy is a decision with a published key and a `git verify-tag`
  step in the workflow; until then, `-a` is the consistent command.

  **Why the macOS build can be in CI.** Signing and notarisation are commands
  — `codesign`, `productsign`, `notarytool` — not a property of a particular
  Mac. An Apple-silicon runner has all three; the Developer ID certificate and
  the notary credentials are the only things that must be supplied, as repository
  secrets. This removes the “release needs the maintainer's laptop” step without
  moving the trust: the keys live in secrets, and publishing still needs a
  person.

  **Why not automatic publication.** A tag should start a build, not a ship. The
  apt repository and the Developer ID are the trust root; a workflow that
  publishes on a tag turns any compromised token or mistaken tag into an update
  under the project's name. `publish.yml` names an environment that should have
  required reviewers, so the last step is deliberate.

  **What it costs.** The macOS signing secrets live in GitHub, which is a real
  expansion of where a compromise matters; they are scoped to one repository and
  used only on tags. Every release rebuilds every artifact even when one part
  did not change, which is the point but costs minutes. The hosted CI cannot run
  the VM tests — no KVM — so green CI means the unit suites and packages, not
  that the appliance booted; `nix flake check` on a real machine remains the
  gate before a tag. And a tag is still movable before publication: that is a
  deliberate freedom (delete the draft, fix, re-tag) whose cost is that “tagged”
  does not mean “released” until the publish step.

  **Rejected: per-component versions and a compatibility matrix.** It is the
  Kubernetes shape and it is correct for independently shipped parts; here the
  server and client are one product with one contract, and the matrix would be
  a second document to keep true for no independence. **Rejected: `-rc`
  versions.** Debian's `~`, PEP 440's `rc` and Nix's string comparison would all
  need mapping for a release that the draft already represents. **Rejected:
  publishing from `main`.** A branch is not a release; it is where the next one
  is written.

- **D136 — Readiness is a checklist, and both halves describe themselves the
  same way.** An install is not a deployment: a fresh appliance has no accounts,
  roles, providers or models by design (D68), and the client and server update on
  different days. "Is it working, and what is left" therefore needs an answer
  that outlives the installer, and the answer has to be the same whether a person
  has a terminal or the window.

  **Two commands, one vocabulary.** `neuman-admin doctor` asks the running
  appliance; `neuman-client doctor` asks this computer. Each check is one of
  `ok`, `todo`, `warn`, `error`, `info` or `cannot`, with one sentence and, where
  there is one, the command that changes it. `todo` is not a warning: it is a
  step the deployment has not taken, and a loopback-only appliance is `info`
  rather than `todo` because that is a complete configuration for a client on
  the same machine. `cannot` is an answer too: the live server cannot see the
  host firewall or the client's network, and the client cannot see the server's
  database. Each names the command that can.

  **One composition feeds the page and the CLI.** `GET /admin/doctor` returns
  the same checks `neuman-admin doctor` prints, and the Overview's **Setup** card
  draws them without a second implementation. The client's checks stay local:
  they are the facts only that process has — whether the UI token bootstraps,
  whether the link is connected, which browser can run `browse` — and they do
  not open a second dispatch socket to learn them.

  **What the server says.** It listens; it does not broadcast. The checklist
  names the bind and port, whether that is loopback, one address or every
  address, the URL a client should dial, the certificate and its names, the
  clients connected by account and machine with the shape each speaks, the
  models and their keys and weights, the runtime hosts, and the backup. The
  client says where it is connected, what it is connected as, whether its UI
  answers its token bootstrap, and what `browse` would need.

  **The client's UI is ordinary HTTP; `browse` is Chromium.** The two are
  different claims and the checklist keeps them apart. A tab that says it is
  not signed in to the local client is a tab without the per-install token,
  not a failed appliance login (N183); `neuman-client open` reopens the token
  URL in the default browser, and the `browse` browser keeps its own profile and
  profile checks. The cost is that a person may have two browser windows, and
  the benefit is that the chat window is not tied to the browser a model drives.

  **The costs.** A new admin route and a second renderer, and a list that every
  subsystem has to keep true; a check that is wrong is worse than no check.
  `warn` does not fail the command unless `--strict` is passed, because a missing
  backup is worth saying and does not stop the appliance. The doctor is
  read-only: it never restarts, repairs or writes, so reading it cannot change
  the thing being read.

  **Rejected: an install wizard.** It answers the question once, at the moment
  the operator already knows the answer, and is gone when the appliance is
  upgraded or a client is added. **Rejected: a server-hosted dashboard.** The
  page is the client's for D1's reason; a second UI on the appliance would be a
  second origin and a second place for the core's cookie to go. **Rejected:
  putting host checks in the live process.** The server unit has no device and
  no firewall access; a check that guessed would be the N73 failure again.

- **D137 — Ubuntu local models are a package, and the operator chooses the
  engine rather than building it.** D107 left `llama-server` out of the Ubuntu
  package because Ubuntu 24.04 packages no `llama.cpp`; the runtime unit and the
  GPU sampler shipped anyway (N200), so the one remaining step was a C++ build
  on the appliance. That is the step that made "local models" a different
  product on Ubuntu. From 0.3.0, Neuman publishes `neuman-llama-cpu` and
  `neuman-llama-cuda12` from its own apt repository, and
  `neuman-setup --local-models` detects the GPU, explains the choice, installs
  the variant and names its path. The source build survives as the escape hatch
  for a card the packages do not cover.

  **The payload is a pinned upstream build, not a Neuman compile.** The first
  packages carry the official `llama.cpp` Linux x64 CPU and CUDA 12.8 tarballs
  from a pinned build tag, together with the CUDA runtime bundle upstream ships
  beside them. Upstream's release job builds on Ubuntu 24.04, leaves
  `CMAKE_CUDA_ARCHITECTURES` at the project's broad default, and packs the
  whole `build/bin` tree: `llama-server`, the `libggml-*` shared libraries and
  the backend plugins, because the build uses `GGML_BACKEND_DL=ON`. The
  `cudart` bundle adds `libcudart`, `libcublas` and `libcublasLt`, which the
  CUDA backend links against. Repackaging that tree avoids a CUDA toolkit and a
  compiler matrix in Neuman's CI while proving the package, the unit and the
  doctor path. A source build is the fallback when the static architecture
  check or the DGX load says the pinned build is not enough; it is not the
  default, because it makes Neuman own a CUDA build for every release.

  **The whole tree, one directory, and an explicit path.** The package installs
  under `/usr/lib/neuman/llama-<variant>/`, with the CUDA runtime libraries
  beside the binary so the upstream `$ORIGIN` rpath resolves them. It is not a
  single binary and it must not be installed as one. The variants
  `Conflicts:` each other — one host, one GPU set, one runtime process — and no
  package switches a symlink on install. `neuman-setup --local-models` writes
  `NEUMAN_LLAMA_SERVER` into `/etc/neuman/runtime.env` and enables the unit;
  installing a package without that command leaves the unit disabled, as
  D107's design intended. **Why not `update-alternatives`:** its priority is a
  static number, not a reading of the hardware. Installing a CUDA 13 package
  after a CUDA 12 one would silently move `/usr/bin/llama-server` to a binary
  that cannot run on a V100, and the failure would look like a broken feature
  rather than a package choice (N98). The path in `runtime.env` is one line a
  support call can read.

  **`neuman-setup` now runs apt.** The command that used to write files now
  installs a package, which is a real expansion of what a root command on this
  machine does. It is still the operator's own authority, invoked and over when
  it returns (D132), and `--dry-run` prints the package it would install and
  the path it would write. The cost is that a setup command can now reach the
  network and fail on a repository that is down; the benefit is that "local
  models" is one command rather than a build.

  **The architecture check is static and part of the package test.** A CUDA
  12.8 build covers Volta as `70-virtual` — PTX, JIT-compiled on first use — and
  Ampere/Ada/Blackwell as `86-real`, `89-real`, `120a-real`; it does not cover
  `sm_103` or `sm_121a`. `cuobjdump --list-ptx` must show `sm_70` and
  `--list-elf` the SASS arches, run against `libggml-cuda.so` in the CUDA
  container. The check is evidence, not a promise: a build whose arch list was
  never read is a build nobody can support. **The cost of PTX on a V100:** the
  first kernel launch JITs, and the runtime's deliberately empty `HOME` makes
  the default CUDA cache ephemeral; where that load matters, set
  `CUDA_CACHE_PATH` to a persistent directory or build `70-real` yourself.

  **The doctor names the engine, not the file.** `neuman-admin doctor` reads
  `/usr/share/neuman/llama-<variant>.json` and the GPU sampler's file; the
  server has no device (D30) and cannot run `nvidia-smi` or the binary itself.
  It reports the package, upstream build and path, warns when a CUDA engine has
  no sampled GPU, and warns when the card's compute capability is below the
  package's Volta floor. The sampler now records the driver version and compute
  capability additively, falling back to the old query on a driver that rejects
  `compute_cap`, so the panel keeps working either way.

  **The costs, named.** Each CUDA package is roughly 700–800 MB because cuBLAS
  is most of it; the apt pool keeps every release, so the host and the
  retention policy grow with it. The pinned artifact is an upstream
  **prerelease** build (`b####`), not a stable `vX.Y.Z` asset, so Neuman owns
  the pin, the mirror-or-vanish risk and the security-update cadence: a new pin
  is a Neuman release. NVIDIA's CUDA runtime libraries are redistributable
  under their EULA, not MIT, so the package carries their notices. The NixOS
  module builds nixpkgs' `llama.cpp` while Ubuntu builds the pin, so the two
  platforms can run different engines; a permanent flag-compatibility test
  asserts that every option the runtime writes exists in the packaged binary.
  And CUDA 13 is deferred until a Blackwell or newer host can test it: shipping
  a variant with no machine to run it is the failure D107's "unproven on its
  target" warning exists to prevent.

  **Rejected: requiring the operator to build**, which is D107's current state
  and the reason local models are a different product on Ubuntu. **Rejected:
  a `curl | sh` that unpacks a tarball**, which has no signed update channel and
  no `apt` rollback (D111). **Rejected: bundling the CUDA toolkit**, which is
  gigabytes of compiler the appliance does not need. **Rejected:
  `update-alternatives`**, for the reason above. **Rejected: CUDA 13 at 0.3.0**,
  because no host here can test it.

  **What would reverse it.** A distribution that packages a `llama.cpp` new
  enough for the runtime's router mode would make the package unnecessary. A
  pinned upstream build that fails the architecture check, or whose V100 JIT
  load is unacceptable, moves the payload to a Neuman build. A CUDA EULA
  reading that forbids redistributing the runtime moves it to a dependency on
  NVIDIA's own apt repository.

- **D138 — A machine's GPU memory is its devices, and a local window is a
  suggestion from them.** The sampler has always written every device; the
  server reduced them to a name, a count and the largest card. On a four-V100
  DGX the BF16 27B tile therefore said "runs on the CPU" while llama.cpp's
  default layer split was holding it on all four. The reduction, not the
  engine, was the bug.

  **The device list is the source.** `machine_memory` returns `devices` with
  each card's total and free memory, plus `total_mib`/`free_mib` for the
  aggregate the runtime can split across and `largest_mib` for the largest
  card. The fit rule and the load refusal use the aggregate; the panel prints
  the cards and their free memory beside it. The old `vram_total_mib` and
  `vram_free_mib` keep the largest card's figures for one release, because a
  0.3.0 page reads them and draws "largest of N", which is still true (D111).

  **A preset carries the model's native window, not another machine's
  window.** Qwen3.8-27B's 262,144 tokens is a fact about the weights; the Q4
  preset's 65,536 is an RTX 3090 measurement, and the BF16 preset inherited it.
  A local preset may now state `context_tokens` and the attention-cache
  geometry (`kv`: layers, heads, head dim). When a model is added on a machine
  with a GPU sample, the server computes the largest window and cache that fit
  the aggregate, stores that as the entry's starting policy, and shows the
  estimate before the download. Every value remains editable in the settings
  panel; the computed value is a default, not a lock.

  **The suggestion is not a measurement.** It is an estimate from the weights,
  the cache geometry, the runtime overhead and a per-card margin, calibrated
  by the Q4 preset's 22,774 MiB measurement at 65k. The tile still says `fit
  not measured` until a run at that policy exists, and the weights floor still
  produces `cannot` without one. A suggestion that cannot meet the 4,096-token
  floor is absent rather than optimistic.

  **`max_tokens`, residency and reasoning are not hardware settings.** They
  stay product defaults; the harness clamps the reply ceiling per request. The
  BF16 preset's copied `max_tokens` was not the memory bug, and tuning it from
  VRAM would be the wrong correction.

  **What it costs.** An aggregate hides an uneven machine, so the panel prints
  the per-card figures and the fit rule keeps the per-card margin. A suggestion
  can be wrong when another process holds VRAM or when the engine's split
  differs from the arithmetic. And a per-preset measurement no longer covers
  every hardware policy, which is why the verdict stays `unknown` after a
  suggestion. The next step is the engine's own fit (`llama-fit-params` /
  `--fit`) as the authority after download; this decision is the data and the
  suggestion layer that fit will replace or confirm.

- **D139 — A package owns its update channel, and the release says what it
  will do.**

  **The download page is not a dead end.** A `.deb` installed from it had no
  Neuman apt source, so `apt install --only-upgrade` found nothing newer and the
  machine stayed on that version until someone downloaded another file. The
  server and client packages now carry the URL and the public key their build
  was cut with, and postinst writes `/etc/apt/sources.list.d/neuman.sources`
  and its keyring. Chrome and VS Code have done this for years; the alternative
  is a paragraph of key and source commands in every install guide, and a
  machine that silently never updates when a person skips it.

  **Two packages, one source.** Neither package may ship the source or the
  keyring as package content: two packages owning one path is a dpkg conflict,
  and a server and a client are commonly installed on one machine. Each ships
  the same small script at its own path and writes the shared files
  idempotently; the postrm removes them on purge only when no Neuman package is
  left.

  **The build supplies the name; the tree does not.** `NEUMAN_REPO_URL` and a
  committed public keyring are release inputs. A build that names no repository
  ships a script that exits, so a maintainer's test package behaves as the old
  one did, and a release whose repository does not exist yet does not invent
  one.

  **The release says what it will do.** The deb carries `X-Neuman-Schema` and
  `X-Neuman-Min-Client` in its control file, which puts both facts in the
  Packages index apt already has. `neuman-admin upgrade-check` reads them and
  the appliance's applied schema and prints the decision: migrates 7→8, take a
  backup first; accepts clients from this floor; here are the commands. It
  downloads nothing and touches no network, and an unknown field prints as
  unknown rather than as "no migration" — the one direction a wrong guess must
  not take. The schema field is derived by `deploy/release/manifest.py`, the
  same function `release.json` uses, so a package cannot claim a schema its
  build does not carry (D135).

  **The login finishes the install.** postinst runs as root and cannot enable a
  person's user units; `neuman-client login` runs as that person, so a packaged
  install ends there instead of with two `systemctl --user` commands in the
  documentation. A Nix or macOS install skips it, because home-manager and the
  macOS installer own their units.

  **CI installs what it builds.** A hosted runner cannot boot the NixOS
  appliance (D135), but it can install the `.debs` on the distribution they
  target and upgrade from the previous published release over a database that
  already holds an account. The release workflow does that before a draft is
  complete, validates the macOS package's signature, notarisation and install,
  and attests the artifacts' provenance so a download-page file can be checked
  without a key of ours. The VM tests remain local; this closes the packaging
  half of the install-testing gap, which is the half `N210` and `N215` came
  from.

  **What it costs.** A release has two build inputs that must be right, or the
  package quietly configures nothing. The control fields are only as fresh as
  apt's lists, so a machine that has not run `apt update` is told "cannot
  tell" — true, and unhelpful. The public keyring is a committed artifact that
  a key rotation has to update. And an install job on every pull request spends
  several minutes installing packages, to catch a class of bug that only appears
  on the distribution. What this decision does **not** add is the updater that
  acts on the facts: snapshot, drain, install, health-check and roll back is
  still unwritten, and until it exists the server update remains a deliberate
  `apt` command (D111).

- **D140 — The client asks about a newer release; it does not poll for
  one.** `neuman-client update` reads the published `release.json` and answers
  in the installation's own vocabulary: the apt command for a repository
  client, "move the flake input" for a Nix one, the download page for a `.pkg`
  or a repository-less `.deb`. It reuses `link.py`'s `update_command`,
  `update_hint` and `update_url` — the same three the refusal banner draws —
  so the two places cannot tell a person different things about one machine.

  **Nothing schedules it.** A client that reaches a public URL every day is an
  egress path nobody asked for, and on every platform that can update itself
  the package manager already knows: apt's lists, or the flake input someone
  moved. The check exists for the moment a person asks and for the channels
  with no other signal — most of all macOS before its updater existed.

  **A failed check is not an answer.** It exits `2` and says what failed; `0`
  means "this is the newest release" and `1` means "there is a newer one", the
  same codes `neuman-admin upgrade-check` uses so one timer can watch both. A
  development build newer than the published release is reported as that, not
  as out of date, and a version that is not `MAJOR.MINOR.PATCH` is refused
  rather than ordered (D135).

  **Refused: a background check in the client.** That is the macOS package's
  updater's job — the platform's own convention, with the platform's consent
  UI — and it belongs there rather than in a Python timer every install would
  inherit. **Refused: trusting the manifest as an instruction.** It names a
  version and a notes URL; it does not name a package to install, because a file
  that can name a URL the client fetches is a file that can be rewritten.

  **What it costs.** A person who never runs it is never told; `doctor` names
  the channel and its manual act, which is the only mitigation. The manifest is
  one more public URL whose availability matters, and an air-gapped machine gets
  "could not check" — true, and not the same as "current".
- **D141 — The macOS package updates itself through Sparkle, in a separate
  agent that updates its host.**

  **Why not in the app.** `Neuman.app`'s main executable is a launcher that
  execs the Python daemon; the process that is the application has no run loop,
  and it exits into the client. Hosting an updater there would mean making the
  launcher supervise a child for the updater's sake — a change to how the client
  starts and dies, in exchange for a feature that does not need it.

  **Why an agent.** A `dev.neuman.client.updater` LaunchAgent runs as the
  person, in the GUI session, with somewhere to draw Sparkle's standard alert.
  It is told to update `/Applications/Neuman.app` by path
  (`initWithHostBundle:`), not itself, and it exits when the check and any alert
  are over — so it is a daily process, not a resident timer. launchd is the
  schedule; Sparkle's own scheduler is not used.

  **Why Sparkle.** It is the platform's convention: the alert, the download, the
  signature check and the bundle replacement are the behaviour a Mac user
  already knows. The EdDSA key that signs the update archive is separate from
  the Developer ID that signs the bundle, so an update is signed by a key that
  never leaves the `release` environment. The feed is an appcast attached to the
  release, so there is no update server and no account.

  **Why a zip and not the `.pkg`.** Sparkle replaces the bundle; a package would
  re-run the installer for a new version of the same app. The bundle is also the
  TCC identity, so replacing it in place keeps the grants, and the client's
  build-id watcher already makes a replaced bundle restart the client at its
  next idle moment (D111). An automatic update therefore needs no new handoff:
  it is the `.pkg` install without the installer.

  **Consent is Sparkle's.** The first check asks whether to check
  automatically; a person who declines is not checked again, and the daily agent
  finds nothing to do and exits. A schedule is not an authority.

  **What it costs.** A second signing key and its custody: losing the private
  half means a replacement key needs a release installed by hand, because every
  installed copy trusts only the public key in its own bundle. The macOS client
  makes one scheduled request to GitHub a day, which `networking.md` states. The
  framework is about 10 MB in the bundle, and Sparkle's own release cadence is
  now part of the bundle's. `generate_appcast` refuses an unsigned app, so the
  release must sign before it can build an appcast — a check, and a step that
  cannot be skipped.

  **Rejected: silent install.** An update that replaces the code while a job
  runs is the failure D98 is about; the alert is the moment a person chooses.
  **Rejected: a custom updater UI.** Sparkle's is the platform's, and a second
  one would be a second place to get the signature check wrong.

- **D142 — `fs_edit` accepts the model's shape, then matches the file's actual
  bytes.** The archive had 73 `fs_edit` failures in 854 calls: 38 anchors that
  did not appear, 20 edits that changed nothing, 5 `edits` values that were not
  a list, and 5 ambiguous matches. The tool now normalises the envelope (a JSON
  string, a single edit object, or the legacy top-level `old_text`/`new_text`),
  treats `old_text == new_text` as a success that writes nothing when the text
  is actually present (exactly or by the same unique fuzzy match), and on a miss
  prints the closest actual block with line numbers instead of one guessed line.
  **Matching is still exact first.** Only when no exact match exists does a
  line-window normalisation try trailing whitespace, indentation, smart quotes,
  Unicode dashes/spaces, and CRLF; the match must be unique, and the replacement
  uses the original file's bytes and line ending. The preview and the write are
  still one `plan()`, so the human approves the bytes that land on disk. The
  cost: a near-match can still target the wrong unique block if the file has two
  textually similar regions and the model supplied no distinguishing context;
  the uniqueness check refuses that rather than guessing. The fuzzy chain is
  deliberately narrow — not OpenDev's nine passes — because every extra pass is
  one more way a near-match can be retargeted, and the approval diff is the
  property worth protecting. Pi and OpenDev both found the same failure class.
  **Read before edit is a guard, not a boundary.** The client daemon records the
  mtime and size after a successful `fs_read`, and refuses an `fs_edit` whose
  file changed since (a person, another session, or a formatter moved it). The
  cost is a re-read when the file legitimately changed; the benefit is that a
  stale anchor is named before the tool spends a turn discovering it as “does
  not appear”. A file the daemon has never seen read is allowed, so an older
  client or a fresh session is not locked out.

- **D143 — `browse` opens a local mockup by path, not by a `file://` URL.** The
  archive has 14 `file://` attempts, all refused, and 13 of those sessions then
  started `python3 -m http.server`; 18 shell calls paid the full two-minute wait
  for a mockup server. `browse` now takes `open_path` on `open`, resolves it with
  `realpath`, and opens the resulting file URI in the same tab. The path is
  checked against the account's **read** surfaces by a new manifest field
  `read_paths`; the old `path` (screenshot output) is checked against **write**
  surfaces via `paths`. This is why the manifest schema grew one optional field
  and the snapshot output is no longer unchecked. `read_paths` does not change
  `browse`'s `needs`: it is still a mutating tool that requires write to be
  offered. What it changes is the check on `open_path`, which is read reach
  rather than write reach, so a person whose write reach is narrower than their
  read reach can preview a mockup without the read being widened. The cost: a
  local page's JavaScript runs in Chromium's file origin, which is the same
  reach the model already has through `fs_read` and `browse eval`; no socket,
  host or network is added. **Rejected: accepting arbitrary `file://` URLs.** That would make a URL
  parser the second path checker; a path argument goes through the one surface
  check the client already implements.

- **D144 — A server can be detached explicitly, and a shell can be a login
  shell.** `shell` now offers `background: true` (immediate job; D98) and
  `login: true` (`$SHELL -lc`, loading the user's profile). The archive had 36
  full-wait detaches and `node`, `openssl`, `gh`, `nfpm` and `wmctrl` missing
  from the daemon's PATH. The manifest declares `background = true`; only a tool
  whose work is expected to outlive its wait may offer it. The cost of
  `background`: a fast failure is reported as a job rather than in the first
  result. The cost of `login`: profile startup and profile side effects, which
  is why it is opt-in and not the default. **Rejected: auto-detecting every
  server command.** A pattern list in the client would make a false positive
  detach a command the model expected to finish, and the list would drift from
  the model's vocabulary.

- **D145 — The prompt states the work's facts and warns about credentials.**
  The prompt now includes today's date, a disconnected-machine sentence when
  `available` is None, and the working rules that the archive showed were
  missing: batch independent calls, shell/python already start in the working
  directory, read before editing, do not revert work you did not make, do not
  `sleep` to poll a background job, and diagnose a refusal rather than handing
  it back. A user message that matches a
  known credential shape logs a `secret_warning` event and projects a Neuman
  notice into the same turn; it does **not** redact the stored message.
  **Git branch/status was considered and deferred.** `env_probe` has a
  structural no-subprocess rule — it runs on every prompt build, and the test
  asserts the import set — so a git status line needs its own cached probe, not
  two more subprocesses inside that one. The prompt has no git field yet.
  The cost of what shipped: the prompt grows by a few hundred bytes, the warning
  leaves the secret in the log (which is why it tells the person to rotate it),
  and a disconnected machine is a fact from `available`, not a live heartbeat —
  it can go stale between the probe and the first call. Redaction was rejected
  because it would break the record and the next turn that needs the value.

- **D146 — The bar and the compactor use one measurement, and it is history.**
  `compacts_above` is a history budget. The provider's `prompt_tokens` includes
  the system prompt and tool schemas, which are request overhead rather than
  conversation: a few thousand tokens on a 1M hosted model, a quarter of a 16k
  local one. The server now measures the fixed part from an empty request, sends
  `history_tokens` (provider count less that measurement) on the `usage` frame
  and stores it on `response_final`; the client's bar uses it and keeps the raw
  `prompt_tokens` in the panel's detail. The fit check subtracts the same fixed
  measurement before comparing with its budget, so the number on the bar and
  the number that decides to compact are the same quantity.

  **The anchor survives masking, and survives the turn.** Masking edits the
  projected list, but it only removes content, so the provider's last count is
  an upper bound on the next request; discarding it there was N95 recurring —
  the fit check falling back to characters/4 precisely when the history was
  large. And a `Harness` is built per turn, so the last `response_final` is now
  read back as the next turn's anchor (`usage.prompt_tokens` and the message
  count it covered). Without that, every user message started with no
  measurement at all and the estimator decided the first, largest step.

  **The cost:** the fixed prompt is estimated, not tokenised, so subtracting it
  leaves a small error in `history_tokens`; a measured history is an upper bound
  after masking, so compaction may run a step earlier than the masked request
  alone would require. The old count and the fixed prompt it covered are stored
  together, so a policy or tool-selection change between turns does not corrupt
  the anchor; the new step's budget uses the newly measured fixed part. The
  alternative is a bar in one unit and a trigger in another, which is how a
  1M-token session sat at 100% while nothing compacted.

  **Token accounting is canonical, not provider-shaped.** `tokens.py` adds
  `prompt_tokens`, `completion_tokens`, `total_tokens`,
  `prompt_tokens_details.cached_tokens` and
  `completion_tokens_details.reasoning_tokens` to the provider's dict and
  leaves the raw keys in place. The log, the spend ledger, the bar and the next
  step's anchor all read the same shape whether the endpoint is a local
  `llama-server` that reports only the three totals or a hosted DeepSeek that
  also reports `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`.

- **D147 — Deletion has selectors, and removing a session stops its turn on
  every device.** A purge could only take a whole age class, which left two
  real jobs without a command: an owner's "remove from list" is a decision,
  not an age (D63), and an operator asked to take one session out of the
  database had no verb for it. `session purge` now takes exactly one of
  `--older-than`, `--removed` or `--id`, and all three produce the same plan →
  confirm → apply of a named id set, so there is one delete, one image sweep
  and one `session.purge` entry however the set was chosen (N149). `--removed`
  reads `removed_at IS NOT NULL`: there is no un-remove, no reader is left, and
  the transcript that stays behind is exactly the copy an operator is being
  asked to take. `--id` names the rows themselves; an id that does not exist
  fails the plan before anything is applied, because a typo that deletes the
  ids it did find is worse than no command at all. The plan marks a session
  with a running turn and the apply stops it before deleting: cancellation
  lands at the task's next suspension, a blocked approval is denied rather
  than left to time out, and the delete then cannot race the writes of a turn
  that is already over.

  **The removal half is a promise the client was keeping alone.** D63 says
  removal is the one deliberate cancellation, and the window that removes does
  close its own sockets, so the last one leaving cancels the turn (D119). But
  that is true only of the device that asked: a session open on another device
  kept running after it was removed, and a stale socket could start a *new*
  turn in a session its owner had taken off their list. The route now calls
  `Services.stop_sessions`, and a turn's start check uses `visible_to`, so
  removal stops and stays stopped on every device.

  **The cost:** removing mid-answer loses that answer, where before it was lost
  only when the removing window was the last one attached; a turn blocked on an
  approval is denied at once rather than after its timeout. The transcript is
  still not deleted — only the viewing and the turn end — and it stays in the
  operator's record until a purge takes it.

- **D148 — A canvas is one generated document per branch, shown in an opaque
  sandbox and stored in the log.** The `canvas` tool is server-native and
  non-mutating: the model sends a complete HTML document, the core validates it
  and records the call, and the result carries only `revision`, `title`,
  `interactive`, `assets` and `present`. There is no canvas table. The tool
  call is the record, a fork inherits it with the rest of the history, and a
  purge removes it with the session. Every display projection and every browser
  frame masks the HTML; `canvas action="read"` is the way back to the source.
  The model's projection keeps the newest canvas call's HTML for its single
  replay and masks it and every earlier revision afterwards (N237), because a
  placeholder in the model's own arguments reads as text it sent. The cost: one
  64 KiB document sits in the event row (bounded, and paid once), the request
  after a show pays it once more, and an update in a later turn costs a `read`
  before the model can see what it is changing.

  **The client's handshake is a presentation set for a server-native tool.**
  `canvas` is answered by the core, so `ToolHost.names()` cannot mean “runs
  here” for it; a client lists the server-native manifests its registry
  carries so the core can advertise them, and a client release that does not
  carry the manifest does not offer the name. The name never enters the
  dispatch path: the client excludes it from `command`/`resolve`, and the core
  intercepts the kind before any dispatch (N229). The cost: the hello carries a
  name the client cannot execute, so the distinction has to survive the next
  server-native tool, and a server upgraded ahead of its clients keeps the
  canvas hidden until the client is upgraded too.

  **The browser never loads the model's HTML as a response.** The client serves
  a fixed shell at the canvas URL; the parent fetches the document as JSON from
  `/canvas-source` and posts it into the shell, which writes it with
  `document.open/write/close`. A `srcdoc` frame would inherit the chat page's
  `script-src 'self'` and a response carrying the model's HTML would need its
  policy to travel through the proxy. The shell carries its own policy, chosen
  once: static is `script-src 'nonce-<per-load>'`, so only the shell's own
  script runs; interactive is `script-src 'unsafe-inline' 'unsafe-eval'`, so the
  model's scripts do. Both are `sandbox allow-scripts` **without
  `allow-same-origin`**, and the iframe repeats the sandbox. The origin is
  opaque, the host DOM, cookies and storage are unreachable, and `connect-src
  'none'`, `img-src data: blob: <client-origin>`, `media-src data: blob:
  <client-origin>` and `frame-src 'none'` keep ordinary network and third-party
  loading out. Static is the default; a mockup should not run code, and a game
  can ask for interactive. An interactive document talks to the host over a
  `MessageChannel` handed over with its ready message, not over window
  `postMessage`: the document shares the window, so a window event could be
  forged, while the port lives in the shell's closure and only the
  gesture-gated bridge can reach it.

  **Local media is declared, not ambient.** A canvas may name up to eight
  assets and reference them as `assets/<name>`. The client serves them from a
  local route only when the token was minted for this branch/call, the name is
  in the result's asset list, and the resolved path passes the same `fs_read`
  surface check. The route is read-only and media-only (no HTML, JavaScript or
  CSS), and its CSP is `default-src 'none'; sandbox`. The core never sees the
  bytes, and the model never carries them: an animation is made with `python`
  or `ffmpeg`, saved, and shown. The cost: a canvas can display any media file
  the model can already read, because the asset route is that read reach with a
  renderer; the file is available only on the branch's machine, so another
  device sees a missing asset rather than its own file at the same path; the
  header still says the page is generated, and the source view lists what it
  references.

  **The window is one canvas, owned by the branch.** It first opened as a real
  grid column on a wide window and a small floating square with a lightbox on a
  narrow one; D165 supersedes that layout with a floating window and one
  persistent easel launcher, and centres the interface language on `Show` while
  keeping `Canvas` as the surface's name. The model may ask to open or minimize
  it with `present`, but a reader's minimize wins until they press the launcher.
  One page per branch is deliberate: the model can put tabs or sections inside
  it, the transcript cards are the version history, and the user has one thing
  to float. A second independent canvas would need an id, a gallery and a
  second focus model; that is a later product, not this one.

  **The cost.** A canvas cannot load CDNs, external images, video or fonts, or
  a live third-party page; `browse` remains the browser. A followed link can
  still navigate the frame, and browser channels outside CSP (WebRTC,
  navigation) are not a confidentiality boundary, so a canvas must not be used
  for passwords or secrets. The shell's chrome is outside the iframe for exactly
  that reason, and a second load (a followed link or a meta refresh) raises a
  host note rather than passing silently. CSP names a host, not a path, so the
  shell can also issue same-origin GETs for images/media outside the asset
  route; their responses are opaque to the frame and no state-changing route is
  a GET, while the asset route itself still requires its token. A separate
  asset origin would narrow that to one route; it is the next hardening step if
  the host-scoped allowance becomes a problem. The alternative — a trusted component library — would be safer
  but would not be "any HTML", and the user asked for a generated surface.

- **D149 — The enablement group is a toolkit; an extension is the installable
  bundle.** D101 called the group of tools an operator enables a *tool
  package*. That name collided with software packages (Nix, Ubuntu, Python,
  npm), which the repository also talks about constantly, and the collision
  would have become fatal the moment an installable artifact had a name of its
  own. From 0.6.0 the vocabulary is: a **tool** is one callable capability; a
  **toolkit** is the named group an operator enables in the baseline and a role
  grants (renamed from tool package); an **extension** is a signed bundle a
  person installs on a machine (D150); a **panel** is a view an extension
  declares and the client draws (D151). A **package** is software a package
  manager installs, and is never a Neuman concept.

  The rename is mechanical across the tree but the stored baseline is a
  document with a version: `baseline.schema.json` moves `packages` to
  `toolkits` and `schema_version` 2 to 3, and migration `0008_toolkits.sql`
  rewrites the row. The HTTP response carries `toolkits` and the shipped
  `packages` spelling for one release, and the admin routes keep
  `/admin/tool-packages` as an alias, so a client and server updated on
  different days do not lose the Tools page (D111). The refusal code is
  `toolkit_not_enabled`. Historical release notes and older decision entries
  keep the words they shipped with; `docs/tools.md` and the admin page are
  current.

- **D150 — An extension is a signed bundle installed on each half, never sent
  by the server.** An extension is a directory with `extension.toml`, toolkits,
  tool manifests, programs in `bin/`, and optionally docs, task recipes and a
  panel. Every file except the top-level `extension.sig` is hashed into one
  digest; the digest, id and version are signed with Ed25519, and the signature
  carries the public key and a fingerprint (SHA-256 of the key bytes). The
  server and a client each install the same bundle themselves — the server so
  the gate and catalog can read its manifests, the client because its
  programs run there, as the person. The server never delivers a bundle or a
  manifest to a client; a client downloads from the publisher's `https://`
  source on the person's own network or takes a local file, and verifies it
  against its own trust list (`<state>/extension-keys.json`, plus a deployment
  pin through `NEUMAN_EXTENSION_PUBLIC_KEY` on the server or
  `NEUMAN_CLIENT_EXTENSION_KEY` on a client). Installing with an untrusted key
  is refused with its fingerprint; repeating with that fingerprint is the
  consent. The server's `neuman-admin extension install`, the client's
  `neuman-client extension install` / Extensions view, and the admin HTTP routes
  are the install paths. An extension carries client tools only: a
  server-native tool is the release's own (D13). An extension may not shadow a
  built-in tool or toolkit. A bad or unverifiable installed extension is
  skipped and logged while the built-in registry stays; a bad built-in still
  fails the whole registry.

  **Two installations must agree.** The client's hello (protocol shape 3,
  `rpc_version` 3; shape 2 remains accepted) carries `tool_digests`, the
  manifest SHA-256 of each extension tool it holds. The core advertises an
  extension tool only when the digest equals the manifest it holds, so two
  versions cannot dispatch one through the other's gate; an older client that
  omits the field is offered no extension tools. The cost: an extension must be
  installed twice (server and each client that runs it), a signature proves
  authorship and not safety — the program runs as the person, like any program
  they install — and a publisher key is now a thing a deployment has to pin or
  a person has to accept by fingerprint, with the friction that implies.

- **D151 — An extension's UI is a panel the client draws from data, and its
  catalog is metadata with a client-side download.** An extension may declare
  one `[panel]` (id, title, toolkit). The client puts an entry in the rail's
  foot when the extension is installed on this machine, its toolkit is enabled
  and the account is granted one of that toolkit's tools; the entry opens a
  main view the client renders itself from text and JSON files in
  `<state>/extensions-data/<id>/` (the directory is passed to the extension's
  tools as `NEUMAN_EXTENSION_DATA_DIR` and sits outside the bundle so the
  digest stays valid). No extension JavaScript runs in the chat page, which
  holds the CSRF token and can approve calls, and the client's CSP stays
  `script-src 'self'`; an `innerHTML` slot or an in-page hook would hand an
  extension more authority than its declared tools. `GET /api/extensions`
  answers the signed-in account with offered extension metadata (enabled
  toolkit intersect granted tool) — never the bundle; the Extensions view
  installs from the source URL through the client's own `POST
  /api/local/extensions/install`, which downloads on the person's network,
  verifies, and shows the trust card when the key is new. The cost: a custom
  look needs client components rather than arbitrary HTML, there is no hosted
  marketplace (the appliance only relays a source address), and the panel's
  reports are whatever the extension's tools write to its data directory, not a
  queryable store.

  **Amended by D157/D158:** the extension manifest's `[panel]` is replaced by
  the declarative `[workspace]` contribution (id, title, renderer, gating
  toolkit). The client renders it through a client-owned renderer and never
  runs extension code; the Security workspace is the Security extension's
  contribution. The break is accepted at this stage.


- **D152 — Removing a model from the catalog removes its grants in the same
  write.** A model entry is a name in `baseline.models`; every place that grants
  it — `baseline.defaults.models`, each `baseline.roles[*].models`, and each
  account overlay's `models` list — is filtered when a baseline write drops the
  name from the catalog (the PUT `/admin/baseline` path, including the admin
  page's Delete model and `neuman-admin baseline set`). Groups need no separate
  pass: a group grants a role, and the role's list is what changes. An overlay
  list that becomes empty stays `[]` rather than having the field deleted,
  because an overlay list replaces the layers below and dropping it would widen
  the account to whatever its roles grant; a removal must never widen. The
  audit payload records `models_removed` and `overlays_pruned`, and the baseline
  write still bumps every account's generation so a live session sees the new
  policy. Saved tasks and a branch's or account's selected model are not
  rewritten: those are choices, validated at use, and the client/task reports
  the missing model rather than silently substituting another; the cost is that
  a stale reference is fixed by its owner rather than by the catalog edit. The
  comparison is against the stored baseline before the write, so a failed
  compare-and-set changes no overlay file.

- **D153 — The release ships an extension catalog; a catalog Install is one
  trusted step.** Every appliance and every client package carries the same
  read-only directory of signed extension bundles (`neuman-extension-catalog`
  in Nix, `/usr/share/neuman/extensions` on the server and
  `/usr/share/neuman-client/extensions` on Ubuntu,
  `NEUMAN_EXTENSION_CATALOG_DIR` / `NEUMAN_CLIENT_EXTENSION_CATALOG_DIR`).
  `GET /admin/extensions` answers installed plus available for the server;
  `GET /api/local/extensions` answers installed plus available for the client.
  `POST /admin/extensions` and `POST /api/local/extensions/install` each accept
  `catalog: <id>` alongside their existing upload/URL sources; the machine
  copies the read-only bundle into its own state directory, verifies its
  signature as usual, and treats the person's Install as trust in the release's
  own catalog rather than asking for a fingerprint. The signing key is recorded
  in that machine's `extension-keys.json` so later installs by the same
  publisher do not prompt. **Why this does not break D150:** the catalog is
  part of the signed release (Nix store or apt package), read from a path the
  process cannot write; the bundle is still signed and its signature checked,
  and the catalog path cannot be supplied by an operator upload. The server
  still never sends a bundle to a client; each half installs its own copy, and
  the Extensions views offer a button instead of requiring a terminal command.
  **Cost:** the catalog is only what ships with the release — there is no
  remote index or marketplace, and a new extension or version needs a release
  (or an explicit **Install from file** / source URL with the trust prompt).

- **D154 — Extension panels open from the Extensions view, not from the rail
  foot.** D151 put a panel's entry in the client rail's foot beside Tasks and
  Manage Neuman. That made one extension's panel look like another global
  destination and crowded the foot as soon as more than one extension was
  installed; the panel's eligibility is already decided by the Extensions view,
  which knows both the local installation and the server's offer. The rail foot
  now has only its fixed rows (Tasks, Sessions and Manage Neuman, plus
  Extensions), styled alike, and an installed extension whose panel toolkit is
  offered gets an **Open** action inside the Extensions view. The panel remains
  a client-drawn main view with the Extensions button to return (D151 stays
  otherwise unchanged). **Cost:** a panel takes two clicks to open from a
  session (Extensions, then Open) instead of one, and an open panel no longer
  advertises itself as a separate rail row; clicking Extensions while a panel
  is open returns to the catalog.

  **Superseded by D157:** the foot is the persistent workspace switcher, the
  Extensions workspace is a flat card library with Installed/Available
  filters, and there is no Open action or Tasks-shaped extension detail rail.

- **D155 — Known scan reports are drawn as a network-health view; raw files
  stay behind a disclosure.** The client recognises the `net_scan` and
  `vuln_scan` report documents by their `tool` field and renders them as one
  dashboard: headline counts and scan freshness, findings ranked by severity,
  devices with their open ports, the service/attack-surface breakdown and scan
  coverage. Raw JSON and Markdown files remain available in a collapsed
  **Raw report files** disclosure, and an unknown report shape still uses the
  text view from D151. The renderer runs in the client from report data; no
  extension JavaScript or in-page hook is added. **Cost:** each recognised
  report shape is client code and a new report type gets the text fallback
  until a renderer exists; because the scan tools write one pair of report
  files per tool, the view shows the latest scan per tool rather than a
  history.

  **Amended by D157/D158:** the renderer is the client's `reports` workspace
  renderer, used by the Security extension's contributed workspace; the data
  source and its costs are unchanged.

- **D156 — Extensions is a rail mode with the Tasks grammar.** Selecting
  Extensions keeps the Tasks footer entry and adds Sessions as the way back to
  a conversation; the rail shows an extension list (Overview, Installed,
  Available) with the same search and New controls as Tasks, and the main
  region shows a Tasks-shaped overview and an extension detail rather than
  boxed cards. **Cost:** the extension view owns another list in the rail and
  must restore the session filter on exit; a small extension set still pays
  for the extra navigation state, and the New button means "Install
  extension" while this mode is open.

  **Superseded by D157.**

- **D157 — Workspaces are the top-level UI unit.** The client's built-in
  places are Chat, Tasks, Extensions and Manage Neuman. Extension-contributed
  workspaces join them when their bundle is installed on this computer and
  offered by the appliance (D158). The rail foot is a persistent workspace
  switcher with the active workspace marked; each workspace owns a rail list
  and a main view under one shared frame and head controls. Switching a
  workspace is presentation only — it changes no tool, path, network, model or
  approval — and each remembers its last filter. Manage Neuman has the same
  rail and main frame as every other workspace; `/api/admin/*` still re-checks
  the administrator group on every route, so hiding the entry is UX only.
  **Cost:** the admin markup and CSS live in the client bundle, so its IDs and
  script must stay scoped from the chat page (the N158 shape), and the admin
  workspace is one more surface to keep tested.

- **D158 — Core Neuman is fixed; everything optional is an extension, and the
  admin Extensions tab is the marketplace.** Blender, 3D Slicer and the Security
  scanners are signed extension bundles shipped in the release catalog
  (D150, D153), not built-in toolkits. Their toolkits, tools, programs and
  workspace contributions live in the bundle. An extension's UI contribution is
  declarative: `[workspace]` names an id, title, client-owned `renderer` and
  gating toolkit; it never ships JavaScript (D151). The Security workspace is
  therefore the Security extension's workspace, rendered by the client's
  `reports` renderer; it appears in the switcher only when the extension is
  installed locally and offered by the appliance, and disappears with either.
  The Extensions workspace is the single client library: it shows only what the
  appliance offers this account plus what is installed here, with cards whose
  one button is **Install** or **Uninstall** on this computer (D157). The
  administration Extensions tab is the only place an administrator installs
  appliance bundles, enables their toolkits and chooses the roles allowed their
  tools; Administration's Tools tab is a read-only **Core tools** reference for
  the built-in set. Installing or enabling grants nothing; roles remain the
  grant. **Breaking change accepted at this stage:** the extension manifest
  removes `[panel]` in favour of `[workspace]`, Blender and Slicer move out of
  the core `tools/` tree, and existing installs reinstall the bundles. **Cost:**
  every added capability travels through the catalog and extension machinery,
  a workspace extension needs a client renderer, and admin setup is a few
  explicit steps (install on appliance, enable toolkit, choose roles, install
  on each computer).

  **Amended by D160, D162:** the admin Extensions tab enables toolkits only and
  roles grant their tools on the Roles page; the read-only Core tools tab is
  removed; the Extensions workspace groups cards under Toolkits and Workspaces
  and draws each as a logo, name and action only.

- **D159 — A workspace main view keeps the transcript's measure, centered.**
  Tasks, Extensions and Manage Neuman draw in the same 78ch column as the
  conversation, centered in the window, so the session rail — an overlay that
  keeps its width while open — covers only the margin and never the page.
  Extension-contributed workspaces default to the same measure; the Security
  dashboard opts into 1060px (`.wide`) because its health figures need the room.
  **Cost:** a wide table in a workspace must wrap within the narrower column,
  and on a window too narrow to hold both the column and the rail the overlay
  still covers content when opened.

- **D160 — The administration page gives each decision one home.** The
  Extensions tab installs, removes and enables or disables appliance bundles
  and their toolkits; it does not edit which roles hold a toolkit's tools. The
  Roles tab is the one place a role's tool grant is authored, including an
  extension's tools, and the Extensions Manage dialog points there instead of
  repeating the checkboxes. The read-only Core tools tab is removed: core tools
  are always present and have no switch to operate, so a page that only listed
  them could do nothing and is better served by `docs/tools.md`.
  **Cost:** granting an extension means visiting two pages (enable on
  Extensions, grant on Roles), which is a deliberate second step rather than a
  shortcut in the extension dialog.

- **D161 — A Setup check may be dismissed, per browser, until it changes.**
  The Overview's checklist rows each carry a dismiss control and passed checks
  have a bulk **Hide passed** action; **Show dismissed** restores them. The
  dismissal is stored in `localStorage` beside the other browser ergonomics
  (D53), keyed to the check's status, summary, detail and fix, so a check that
  changes, fails, or is renamed returns on its own. **Cost:** dismissal is a
  browser preference, not an account setting: another browser or a cleared
  profile sees every check again, and a persistent warning the operator
  accepts must be dismissed once per browser.

- **D162 — The Extensions workspace is a compact library of program marks.**
  The Extensions workspace groups its entries under **Toolkits** (program
  integrations such as Blender and 3D Slicer) and **Workspaces** (extensions
  that contribute a client workspace), and each card is a logo, the extension's
  name with its Installed/Available pill, and its one Install or Uninstall
  button. Logos resolve from the client's `logos/<extension-id>.svg` or `.png`
  with the drawn symbol as fallback; the summary, description and required
  program stay on the hover title instead of a paragraph. **Cost:** a new
  program integration that wants a logo must add a client asset named for its
  extension id, and a browser that cannot load the asset falls back to the
  drawn symbol; the admin Extensions page keeps the full trust facts.

- **D163 — The workspace switcher is ordered per browser and reorderable by
  hand.** Its default order is Chat, Tasks, Extensions, extension-contributed
  workspaces and Manage Neuman; a contributed workspace appearing later slots
  before Manage Neuman without disturbing an existing arrangement. Every row
  carries a visible six-dot grip on its left; dragging it (or pressing Up/Down
  on the focused grip) reorders the rows and stores the order in
  `localStorage` beside the rail's width, because it describes one browser's
  layout rather than a fact about the account (D53). **Cost:** the order does
  not follow the person to another browser, and a removed extension leaves its
  id in the stored list until the next order is read and filtered.

- **D164 — Alt+S lands on the top rail row and the arrows walk the side
  window.** The Sessions shortcut opens the rail and focuses its first row
  (the top active session, or the first history row) rather than the search
  field; Up and Down then move through New chat, the active workspace's list
  rows and the workspace switcher, while leaving the text caret alone when a
  real field is focused. Session rows are keyboard-focusable buttons so the
  walk can land on them and Enter/Space opens the row. **Cost:** the filter is
  no longer the immediate focus target of the shortcut (it is one Tab away),
  and the arrow walk only runs on the open rail, so a composer or transcript
  arrow keeps its own meaning.

- **D165 — Canvas is a floating window with a persistent easel launcher,
  and the composer is one unified floating card.** The canvas stops taking a
  grid column: on a wide window it floats over the chat, resting near the right
  edge while `body.canvas-open` reserves a lane the width of the window plus a
  gap. The header drags it, eight edges resize it, double-click fits and
  restores, Escape or the one minimize button collapses it, and there is no
  close button. A 52px easel launcher lives on the composer card's top-right
  corner on every width and in the draft; it opens an empty canvas too, so the
  surface exists before the model first shows anything. On a small window the
  same window is an inset sheet with a scrim. Geometry, open state and whether
  the reader explicitly minimized are kept per browser in
  `localStorage["neuman.canvas.window.v1"]` as `{rect, open, dismissed, pinned}`;
  *Amended by D172:* the lane is reserved only while the window is pinned (the
  default on wide windows); unpinning makes the window a pure overlay and the
  small-window sheet has no pin, and the empty-state copy is reduced to the
  easel mark and example prompts. *Amended by D170:* the launcher is a quiet
  status-line chip in the composer
  footer, not a floating square above it, and stays present while the window is
  open as a toggle. `present=false` minimizes without setting `dismissed` so a
  later `present=true`
  can reopen, while a reader's minimize keeps new revisions to an unseen dot on
  the launcher. Replay remembers a tool message's `canvas` metadata eagerly
  because result bodies are deferred until a card opens. The transcript verb
  for a show action is `Show`; the feature and window remain `Canvas`.
  The composer and canvas window share `--float-radius` (18px), `--float-panel`,
  `--float-edge`, `--float-shadow` and `--card-shadow`; `#context` is the one
  card, `#composer` inside it is borderless and unpadded, and `#status` is its
  ruled footer. **Cost:** the geometry is a browser preference, not an account
  one; the lane tracks the window's width but not where it was dragged, so a
  window dragged over the chat may cover it (minimizing restores the width); a
  stored rect is clamped on smaller windows, so an oversized window shrinks
  without overwriting the preference until the reader moves it; and the flat
  theme still forbids gradients, so the elevation comes from shadow, edge and
  surface tokens rather than a gradient sheen.

- **D166 — One semantic icon set in a single sprite, named by call sites.** The
  client's UI glyphs live in one inline `<svg class="icon-sprite">` at the top
  of `index.html` as 24×24 `<symbol id="icon-…">` definitions. Markup refers
  to them with `<use href="#icon-…">`; JS draws them only through `icon(name,
  className)` in `icons.js`; `.icon` in `neuman.css` owns the stroke,
  `currentColor`, caps and joins, and each slot owns the size. A solid glyph
  sets `fill="currentColor" stroke="none"` inside its symbol, so no rule
  outside the set needs to know which glyphs are filled. The canvas easel was
  redrawn as a framed picture on a tray and legs, because the first bar-on-legs
  drawing read as a train. **Why:** the old set was 45 inline `<svg>` blocks in
  `index.html` plus path strings and SVG builders across six scripts; one glyph
  could drift between surfaces and a different look meant editing every call
  site. Replacing the sprite with another set that keeps the names and grid now
  swaps the whole UI, and a test holds the contract: unique symbols on the
  grid, resolved references, no raw icon path outside the sprite. The brand
  mark (the glider in `favicon.svg`) and third-party marks in `logos/` are
  separate asset classes and are not part of the swappable set. **Cost:** a
  replacement set must keep the ids and the 24-grid optical weight; an
  outline-to-filled replacement needs per-glyph fill/stroke flags and tuning for
  the 13–16px slots; the sprite is inline, so swapping it means replacing the
  block in `index.html` rather than dropping in a separate file; and there is
  no per-person icon theme — choosing a set is a product/brand decision, unlike
  a palette (D53).

- **D167 — A task's chat is an ordinary session anchored to the task.**
  *Amended by D174 and D176:* the Tasks overview also has a workspace chat, the task
  chat card is resizable and keeps the composer status line, and a failed run
  can be acknowledged to clear its "Needs a look" alert. The Tasks workspace
  puts a normal Neuman chat beneath the open task. It is not a
  separate assistant or a second transcript implementation: the server creates
  or returns one ordinary session per task, anchored by nullable
  `agent_sessions.task_id` (a foreign key with `ON DELETE SET NULL`, because a
  conversation about a task outlives a deleted task as an ordinary chat). The
  client borrows the real `#log`, `#queued` and `#context` inside the bottom
  card, so framing, streaming, tool cards, steering, replay and the composer
  all stay the chat window's. The session starts narrowed to `tasks` and
  `session_query` (a branch selection, never a grant; the user can widen it in
  Chat), and appears in the Tasks workspace rail's Chats section rather than in
  Chat, where choosing it opens the task it belongs to (D176). The prompt is
  rebuilt each turn from the task's current
  record, wrapped as untrusted data, telling the model it may inspect and
  propose but never save, enable, delete or run a task. The third
  server-native tool, `tasks`, reads the account's own tasks, runs and agent
  steps, and `propose` validates a draft against the contract and live policy
  then returns it as structured `task_draft` metadata; the client renders an
  **Open in editor** card and the person's Save stays the only mutation. Run
  now and the run inputs moved to the task header, and the editor's Save/Cancel
  are its header buttons, because the bottom of the task view is now the chat.
  **Why:** a natural-language path to authoring and diagnosing tasks is most
  useful beside the task it is about, while the chat itself should not fork
  into a second harness, a second policy path or a second transcript UI. **Cost:**
  the account's role must grant `tasks` (like `canvas`, it is not automatic);
  the task chat card hides the status line, attachments and canvas easel, so
  those controls live in the full Chat workspace; a task chat is reached from
  the Tasks rail's Chats list rather than Chat's, which commits the Tasks rail
  to carrying a second list (D176); and concurrent opens of one task can race
  the find-before-create and leave an extra empty session, which the newest-row
  lookup then hides. There is still one chat per task only by convention, not by
  a uniqueness constraint.

- **D168 — A workspace chat is an ordinary session anchored to a client
  workspace.** *Amended by D174 and D176:* the Security chat card is resizable, starts at
  the dashboard's 1060px measure, and keeps the composer status line. The
  Security workspace puts the real chat beneath its dashboard
  the way Tasks does beneath a task (D167): the client borrows `#log`, `#queued`
  and `#context` in a bounded card when `body.workspace-security.security-chat`
  is set. The server creates or returns one ordinary session per account,
  workspace and computer, anchored by nullable `agent_sessions.workspace` and
  `workspace_machine` (a CHECK keeps them set together or both null). The
  computer is part of the key because the Security extension's reports live in
  that computer's data directory and the branch's tools run there; a chat about
  one computer's reports must not run scans on another. The session starts
  narrowed to `net_scan`, `vuln_scan` and `session_query` (a selection, never a
  grant) and appears in that workspace rail's Chats section under its title,
  not in Chat (D176). The Security view adds
  a slim card head (report count and freshness, **Open in Chat**, collapse),
  suggested questions, in-place finding details with **Ask Neuman about this**,
  and dashboard buttons and scan hints that fill the shared composer instead of
  switching workspaces. The prompt is rebuilt each turn: the client sends a
  bounded snapshot of the latest reports with the message as optional
  `workspace_context`, and the server wraps it as untrusted data in a `workspace`
  prompt section; the core never reads the client's data directory, and a
  missing snapshot is named as such. **Why:** the dashboard and the question
  about it belong on one screen, and the chat must stay the one harness rather
  than fork into a second transcript or a second policy path. **Cost:** the role
  must grant the scanner tools to use them (the chat can still answer from the
  snapshot); the card hides the status line, attachments and canvas easel, so
  those live in Chat; the snapshot is paid in the prompt each turn and capped at
  32 KiB on the wire (24 KiB from the client); the Security session appears in
  the Security rail's Chats list for this computer, not in Chat (D176), so a
  computer's Security chat is reached from that computer's window; and like a
  task chat, concurrent opens can leave an extra empty session that the
  newest-row lookup then hides. There is one chat
  per account, workspace and computer only by convention, not a uniqueness
  constraint.

- **D169 — The composer's tool chooser is compact toolkit switches; Settings
  keeps the per-tool split.** *Amends D120.* In the Tools popup on the composer
  status line, each enabled toolkit is one button: its real mark from `logos/`
  (SVG first, PNG fallback), the title, a six-dot grip and On/Off. Clicking
  toggles every granted tool in the toolkit; holding for 180ms and dragging (or
  arrow keys on the focused tile) reorders the grid, stored per browser in
  `localStorage["neuman.toolkits.order.v1"]` like rail width and canvas
  geometry (D53). Built-in tools remain checkbox rows. A partial selection
  created in Settings or carried by an older branch reads `on/total` and the
  next press turns the toolkit on; no per-tool control is drawn in the popup.
  Toolkits ship real marks where they exist — Blender, 3D Slicer, and the new
  `security_net.svg` and `security_web.svg` — with the monogram fallback only
  for a toolkit without one. **Why:** the composer chooser is a quick
  per-conversation switch for capabilities, and one named tile per toolkit is
  compact and legible where a nested matrix of tool names is not. **Cost:** a
  person who wants `blender_view` without `blender` in one conversation must
  set that in Settings and start from it, or accept the whole-toolkit toggle;
  the two surfaces no longer share one painter, only grouping and marks, so a
  future control must be added deliberately in both; a partial legacy
  selection needs one press to become binary; and the order is per browser,
  not per account. **Rejected: removing the per-tool split from Settings too.**
  That is the one surface where a read-only/asking default is chosen (D100),
  and D120's reason for keeping it still holds. **Rejected: a dedicated grip
  button beside the toggle.** A second focusable control per tile makes the row
  no longer a single button, while the visible six dots and the hold gesture
  already name the drag affordance.

- **D170 — The canvas easel is a status-line chip in the composer, not a
  floating launcher.** *Amends D165.* The 52px square above the composer's
  top-right corner is gone; `#canvas-launcher` is a quiet chip inside
  `#status-end` between the context gauge and the tools chip, matching the
  other status-line controls. It is present in a draft, in a session and while
  the canvas is open; `has-content` gives it the accent tint, `unseen` carries
  the dot for a revision that arrived while minimized, and `aria-expanded` plus
  a filled state marks the open window. Pressing it opens an empty or
  remembered canvas when closed and minimizes the window when open, the same
  reader dismissal as the window's minus button. The tooltip is the native
  `title`, not a bespoke hover card. **Why:** the composer already has one row
  of controls; a floating tile duplicated that chrome and sat above the box as
  a separate object. **Cost:** the canvas affordance is quieter and shares a
  row on narrow widths where chips wrap; its full name is only a tooltip; and
  the chip remains visible while the window is open instead of disappearing, so
  the action is a toggle rather than a one-way opener. **Rejected: keeping the
  floating launcher and adding a second chip.** Two ways to open one surface is
  worse than one clear switch.

- **D171 — The session rail is a neutral secondary surface, not an
  accent-washed window.** The rail's background is `--surface-sidebar`, a 50/50
  `color-mix` of `--bg` and `--panel` derived once in `palette.css`, and its
  hover is `--hover-sidebar`, lifted from that surface instead of `--panel`; its
  edge stays `--line`, and its menus keep their transient accent hue. `#sessions`
  leaves the window-hues group: the selected row's tint, accent title and 2px
  bar are the signal, and the accent is no longer a tint on a tinted ground.
  Settings (green), Models (violet), the choosers and the rail's row/sort menus
  (blue) keep their hue mapping to the controls that open them. **Why:**
  `--accent` already means action and state; washing the largest surface in the
  window with the same hue made selection compete with its own background, put a
  35% accent stripe down the full-height edge, and cast a blue/teal/green wash
  over whichever palette was active. **Cost:** the rail no longer previews the
  palette's accent hue, so a theme shows less of its identity on the window; the
  palette gains a derived surface and hover token to keep in order, and the
  window-hues rule now covers transient windows only. **Rejected: a fainter
  accent wash.** Even a faint wash still ties the rail's surface and edge to the
  accent and leaves selection as tint-on-tint; the neutral plane is the point,
  not a smaller dose of the old one.

- **D172 — The canvas reserves a chat lane only while pinned, and its chrome
  is minimal.** *Amends D165. Amended by D173:* the pinned window snaps into the
  right margin, spends the chat's existing right margin before reserving any
  lane, disables dragging and right-edge resizing, and drops the footer
  entirely. On a wide window the canvas window opens pinned
  by default: a pin button beside minimize in the header keeps the lane the
  width of the window plus its gap, so resizing the window moves the chat's
  margins. Unpinning sets the lane to zero and leaves the window as a pure
  overlay; dragging or resizing it then leaves the chat unchanged. The pin is
  stored with the other browser preferences as `{rect, open, dismissed,
  pinned}` and defaults on for prefs that predate it, preserving the previous
  behavior. A small window is always the free-floating sheet with no pin
  control, because there is no side lane to reserve; its pref is kept for the
  next wide window. The empty header/footer copy ("Canvas · nothing being
  shown", "Nothing shown yet", "Canvas ready · the easel on the composer opens
  it") and the empty-state heading and paragraph are gone: the empty canvas
  keeps the easel mark and three example prompts, and the footer appears only
  with a document, naming `Generated HTML` plus its mode and revision. **Why:**
  moving the chat's margins with a floating window is only coherent while the
  window is pinned beside the chat; as a free-floating overlay it should not
  reflow the transcript, and the empty-state text restated what the launcher
  and window already show. **Cost:** the chat only narrows beside a pinned
  window (the default), and pinning is unavailable on a small window; an
  unpinned window can cover the chat and composer until moved or minimized; the
  pref gains a field older prefs omit; and the generated-content warning is
  carried only by the always-present header chrome and the shown-content
  footer instead of being repeated in an eyebrow.

- **D173 — A pinned canvas is tiled into the right margin and spends the
  chat's existing margin first; the canvas has no footer.** *Amends D172.* On a
  wide window a pinned window is anchored to the right margin: its right edge
  sits `CANVAS_GAP` (24px) from the viewport and flipping the pin snaps it there
  even if it was dragged elsewhere. While pinned, the header does not drag and
  the east/north-east/south-east resize handles are hidden; the west edge and
  top/bottom still resize it, with width capped to leave `CANVAS_MIN_CHAT`
  (340px) of chat. The lane is no longer the window width plus a gap: the chat
  column is centred, so it already owns a right margin between its edge and the
  viewport (`#context` is the widest chat column at up to 88ch, inset 16px on
  each side when the window is narrower than its measure). The pinned window
  spends that margin first and only reserves padding for the overflow beyond it
  — twice the overflow while the column is at its measure because
  `padding-right` shifts a centred column by half, and `needed - 16px` once the
  column is narrower than its measure. A floating window dragged within 40px of
  the right edge shows a dock hint and pins on release. The canvas footer is
  gone: no `Generated HTML · interactive|static · revision N` line or grip, and
  the always-present header chrome remains the generated-content warning.
  **Why:** adding the full canvas width to the right margin threw away the
  chat's existing right margin, shrinking the left margin and leaving a large
  gap between chat and canvas even when the canvas fitted the margin; pinning
  also had to mean the window returns to its right-hand place rather than
  keeping a dragged position. **Cost:** the pinned window is not freely
  movable (unpin to drag), its width is capped by the chat minimum, the lane
  calculation depends on `#context`'s measured max-width rather than a constant,
  the drag-to-dock threshold is a fixed 40px, and a wide viewport whose existing
  right margin exceeds the canvas width leaves the extra space between the chat
  and the anchored canvas.

- **D174 — Workspace chat cards resize, keep the composer status line, give
  Tasks an overview chat, and let a task alert be acknowledged.** *Amends D167
  and D168.* The Tasks and Security chat cards start at the width of the
  workspace content above them (78ch for Tasks, 1060px for Security) and are
  resizable vertically from the top edge and horizontally from the side edges
  and top corners, staying centred; the size persists per workspace in
  `localStorage["neuman.workspace.chat.size.v1"]` like rail width and canvas
  geometry (D53), clamped to 360px minimum width and `viewport - 32px`, and to
  `viewport - 96px` height. The composer status line stays visible in both
  cards so approval level, model, reasoning and tools can be seen and changed
  at the bottom; attachments and the canvas easel remain hidden. The Tasks
  overview gets its own workspace chat anchored by `workspace = "tasks"` (a
  built-in workspace anchor alongside extension ids; task chats remain
  `task_id` anchored), narrowed to `tasks` and `session_query`, whose prompt
  tells the model it may list tasks and propose a new task draft with `new:
  true` for the editor. A task's "Needs a look" alert can be acknowledged:
  migration 0011 adds `task_runs.acknowledged_at`; `POST
  /api/tasks/{id}/acknowledge` marks the latest failed/budget/missed run;
  `GET /api/tasks` carries an `acknowledged` map per task; and the rail badge,
  overview count and list clear until a newer run needs attention. The task
  view and overview notice offer **Mark as addressed**. **Why:** the chat
  cards were fixed at a narrow measure and hid the controls that change how
  the next turn runs, the tasks overview had no conversational way to create a
  task, and a failure alert stayed forever unless a later run happened to
  succeed even after the person had dealt with it. **Cost:** the card size is
  per browser, not per account; a centered card resizes both sides from one
  edge; acknowledging silences the alert for that run rather than deleting the
  run; the tasks overview session is in the Tasks rail's Chats list rather than
  Chat's (D176), and concurrent opens can race the find-before-create; and
  `task-runs` gains
  an internal column that is not part of the published `task-run` contract.

- **D175 — Composer choosers walk with arrows from the value in force, the
  rail's middle sits behind its fixed ends, and Active follows the person's
  input.** *Amends D63; builds on D122, D126, D169 and D171.* Three related
  adjustments to the chat window's controls.

  **An open chooser takes the arrow keys and Enter.** Opening approval,
  reasoning, model, machine, branch, running-command or tool rows with its
  chord now focuses the row in force instead of the first control, so Up/Down
  (and Home/End) walk the rows from where the choice already is and Enter
  activates the focused row; Escape still closes and returns to the chip. The
  rows are real buttons or checkboxes, so Enter is their native activation; a
  built-in tool checkbox also takes Enter as toggle, and a pointer-opened card
  parks focus on its current row on the first arrow. The two choosers keep their
  own keyboard (D123) and a toolkit tile keeps its arrows for reordering the
  grid (D169). Choosing a branch, machine, approval or reasoning level returns
  focus to its chip; the model card preserves the focused model across its GPU
  sample redraws. There is no footer hint row (D122): the focus ring moving down
  the rows is the affordance, and a user who asks for arrows or Enter knows what
  they do. **The cost:** one capture-phase keydown listener and a per-card list
  of row selectors to keep in step; a toolkit tile's arrows remain grid reorder
  rather than list movement, and a pointer-opened menu spends one arrow
  finding the current row.

  **Every workspace's scrolling rail is the same recessed middle.** Chat,
  Tasks, Extensions, extension-contributed workspaces (Security, ...) and
  Manage Neuman all share the rail's fixed head and workspace switcher; each
  list between them carries the `rail-list` class and takes
  `color-mix(var(--surface-inset), var(--surface-sidebar))` plus inner shadows
  at its top and bottom, while `#sessions-head` and `#sessions-foot` are
  positioned above it and cast outward shadows. The list reads as passing
  behind the fixed ends rather than stopping at two hairlines, and the same
  gesture works whichever workspace is showing. **Why:** a long list with only
  border-top and border-bottom looked like one surface with lines drawn across
  it, and a rail whose middle changed character per workspace stopped reading
  as one persistent side panel. **The cost:** the rail spends two surface levels
  instead of one, a palette retuning `--surface-inset` retunes the rail's
  ground, three shadow declarations on one panel have to stay in that order,
  and a generated workspace list has to carry `rail-list`. **Rejected: a tint
  only**, which is easy to miss in a low-contrast dark palette, and **a shadow
  only**, which on a neutral dark surface is almost invisible.

  **Active's order is the person's prompts; its idle clock starts at idle.** The
  working set orders by `last_input` — the newest `user_message` in any branch —
  so sending into a session or steering it lifts the row, while opening it (a
  `read_at` write), background thinking, tool calls, responses and turn ends
  never move it. Membership keeps the separate clock it already had: a live
  turn (`running` ids handed to the same query, so it gets the same derived
  fields and works at a window of zero) or `last_activity`/`read_at` inside the
  account's window; because a turn's final event advances `last_activity`, the
  idle window starts when it goes idle rather than at the prompt that began it.
  `GET /api/active` adds `last_input` and `idle_until` beside `last_activity`,
  and the session list and detail carry `last_input` too so an opened view knows
  where its row sits before the next poll. The client folds a local send stamp
  into the same order key so a prompt moves the row immediately, and shows a
  quiet `m:ss` countdown on `idle` rows only. Migration `0012` adds a partial
  index on `session_events (session_id, ts DESC) WHERE kind = 'user_message'` so
  the order key is one index probe after a long turn. **Why:** two sessions
  doing background work used to swap places each time either took a step, which
  read as the rail rearranging under the reader, and an idle timeout should be
  visible as an idle timeout. Opening is a read, not a prompt: it adds a session
  to the working set without claiming the person wants it first. **The cost:**
  two clocks and two derived fields instead of one; the extra write-side index;
  `read_at` expresses both "last looked at" and the floor of the idle window, so
  a session left open for the whole window can expire sooner after leaving than
  one opened and left immediately; and the countdown reverses D63's "no clock"
  rule. **Rejected: sorting by `last_activity` and debouncing repaints.** The
  clock would still move on every tool call and the row would still jump
  whenever the debounce expired; the right answer is a different order key.
  **Rejected: treating opening as input.** It made a click reorder the rail for
  a session whose last prompt might be days old, and it made two windows that
  merely looked at different rows disagree about which was "newest".
  **Rejected: a timer derived only in the browser.** Two windows would show
  different figures and a tab opened late would compute the wrong remaining
  time.

- **D176 — Workspace chats live in their workspace rail, and choosing one
  opens the task or scan it belongs to.** *Amends D167, D168 and D174.* The Chat
  workspace's side panel lists only ordinary conversations: its Active set,
  history and search exclude sessions anchored by `task_id` or `workspace`.
  The Tasks rail adds a **Chats** section with the Tasks overview chat and task
  chats; the Security rail adds **Chats** for this computer's Security chats.
  Selecting a Tasks chat opens its task (or the Tasks overview) and attaches
  that exact session to the card; selecting a Security chat ensures the
  Security workspace and its scan dashboard are showing and attaches that
  exact session. The server scopes the reads before the 50-row cap:
  `GET /api/sessions` takes `scope=chat|task|workspace` (with `workspace` and
  optional `machine` for a workspace scope), and `GET /api/active` takes the
  same scope; the default remains `all` for administration and older clients.
  List rows carry `workspace_machine` so a workspace can qualify its chats.
  **Why:** task and Security chats in the Chat rail duplicated the workspace
  they were about and made the ordinary conversation list noisy, while a rail
  that knows its workspace can send a chosen chat straight to the connected
  task or scan instead of opening it as an unrelated conversation. **Cost:**
  two workspace rails now own a second, capped list and an extra read; the
  Security rail can only list chats anchored to the computer whose local
  extension data it can read, so another computer's Security chat is reached
  from that computer's window; a workspace chat opened through **Open in Chat**
  still opens in the Chat main view but has no Chat rail row; and scope values
  must stay in step with the anchor columns and both query surfaces.
  **Rejected: filtering the 50-row result in the browser.** It would shorten
  Chat's list and could leave a workspace chat beyond the cap unreachable; the
  filter belongs in SQL beside removal and `task_run_id`.

## Platform ground truth

Facts about Linux, Postgres, Python, and Nix that the design must assume.
Each of these has been violated before; it does not work. When code here
hits one of these, add the encounter to `docs/gotchas.md`.

**Privilege**

- Passwords are argon2id. Hashing is CPU- and memory-bound, so it runs in a
  worker thread; doing it on the event loop stalls every other request for the
  duration of one login.
- The server runs as `neuman` and has no root path. `pwd` is used only to name
  the peer on the local admin socket; there is no NSS account observation for
  users and no `/etc/shadow` read.
- A deployment that wants an organisation directory in front of Neuman gets
  OIDC or LDAP; PAM is not a supported adapter.

**Storage**

- The decision core stores in the appliance's own PostgreSQL cluster,
  connecting over the local Unix socket with peer authentication; only
  the `neuman` role has credentials — no other component can write the
  core's state.
- Loops borrow connections from a pool owned by `foundation`; never open
  a connection per thread or per request.
- Migrations are plain SQL: Postgres DDL is transactional, so each
  migration runs in one transaction with no helper machinery.
- The audit chain lives as hash-chained rows in the database; the JSONL
  mirror on local disk is the durable tamper-evident artifact. Backup is
  `pg_dump` + the mirror + the policy overlay; restore rehearses both.
- State files (the runtime policy overlay) are written atomically:
  write-temp, `fchmod` (`mkstemp` yields `0600`), rename. A bad file must
  fail closed, never be ingested half-written.

**Python**

- Pin the interpreter explicitly; the distribution default drifts.
- `logging` `extra=` keys that collide with `LogRecord` attributes crash at
  emit time. Reserve a namespaced key and scan call sites in tests.
- ASGI servers (uvicorn) leak ANSI codes and chatter into JSON log streams
  unless quieted explicitly.
- Secure cookies need an https base URL even in tests.

**Browsers**

- A snap-confined Chromium reaches only non-hidden paths under `$HOME`. A
  profile under `~/.local` is unopenable, and the browser reports it as exit 21
  and a `SingletonLock` error that names neither (N184).
- The chromium snap has no `network-bind` connection by default, so a browser
  started with `--remote-debugging-port` runs and opens nothing until
  `snap connect chromium:network-bind` (N184).
- Ubuntu's `chromium` is `chromium-browser`, whose whole content is the snap;
  `find_chromium()` preferring the name `chromium` therefore prefers the snap
  to an installed `google-chrome-stable` (D110).

**Nix and process**

- Flake source is the git tree: a file must be tracked before a build can
  see it. Never batch an edit and a `nix build` in the same step.
- nixosTest drives the guest from the host: RPC and socket interactions
  must run *inside* the guest via `machine.succeed`.
- `systemctl restart` returning does not mean readiness; wait on a port or
  a log line.
- Backgrounding a process inside `machine.succeed` hangs; run test daemons
  as real systemd services in the guest.
- Emacs lock files (`.#foo`) show up as untracked; ignore `.#*`.
