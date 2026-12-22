# The security model

Neuman's security model rests on one principle, and every mechanism in this
document exists to enforce it.

> **The agent runs as the human it acts for, and does nothing the human has not
> approved.**

This document states that principle precisely, names the mechanisms that
enforce it, and says where its boundaries are. It describes how the software is
designed, not a promise about any particular deployment: Neuman is provided
under the MIT License, as is and without warranty.

## In short

- **The agent never reaches beyond its person, and usually reaches much less.**
  Its tools run on that person's own computer, under their own login, so their
  access is the hard limit. Within it, each person's role decides which tools,
  folders, models and network the agent may use.
- **Neuman's server decides, and never acts.** Every action the agent proposes
  is checked against the person's current permissions, and anything that would
  change something waits for their approval. The server itself has no way into
  anyone's files.
- **Everything is on the record.** Every login, permission change, action and
  result is written to a record in which any later edit shows.
- **Your conversations stay on your hardware** when the model runs on your own
  server.
- **Its boundaries are stated precisely.** The operating system holds the
  person's own access, Neuman holds each role's limits, and approval guards
  anything that cannot be undone. [Where the boundaries are](#where-the-boundaries-are)
  covers each one.

`docs/networking.md` maps every socket, port and connection between the parts;
`docs/decisions.md` holds the design principles and the decision log;
`docs/gotchas.md` holds every way these mechanisms have been observed to fail.

The principle has two halves, enforced in different places. **"Runs as the
human"** is a property of where code executes: tools run on the acting human's
own machine, as that human, so the operating system holds the agent to that
person's reach, and the appliance has no path to their files. **"Nothing
unapproved"** is the decision core's: every proposed call is checked against the
acting user's live policy, which usually grants far less than the person holds,
and a consequential one stops for a verdict.

## The claim, precisely

For a dispatch made on behalf of account `A`:

1. **Execution is on the acting human's machine, as that human.** A dispatch
   runs on the *machine* the branch names — one of the acting account's own
   computers, the one their client logged in from — under their own account, so
   it can never reach more than that account reaches. That is the ceiling, and
   the operating system enforces it. Within it, policy decides what the agent
   may actually use (claims 2, 3 and 5). A machine is a place, not a new reach:
   it is scoped to the account that enrolled it, so naming one cannot widen
   anything (D112).
2. **Every call is gated against live policy.** A tool `A`'s policy does not list
   is not dispatched, whatever caused the model to ask for it. Policy is composed
   fresh for every step, so a revocation lands on the next call.
3. **A consequential call needs a verdict.** Approval is the control that stands
   in front of the human's own reach. A mutating tool stops for a human under the
   default `auto_accept = "safe"`; a `critical` tool stops even under `yolo`. The
   verdict is decided by the core, never by the client.
4. **Identity is Neuman's, and the session is the credential.** The client logs
   in as the acting account (an argon2id check against the account row, over the
   session surface), and every dispatch carries the session it established, so a
   client can only act for the account it logged in as (D16, D17, D58). The
   client's local account is the *executor*, not the identity: the channel never
   asks its name, and it need not match the account on the appliance. The
   password is what binds the two (D67).
5. **A path a tool is given is checked against the account's surfaces, and both
   are on one machine.** A manifest declares which of its arguments are paths;
   the core sends the account's expanded surfaces — expanded against the
   *branch's* machine — with the dispatch; the client resolves each with
   `realpath` and refuses one outside them. A path is a path on one computer: a
   conversation's working directory, its attachments and the directory a drop
   came from are all facts about the machine it runs on, and moving the branch
   clears them rather than reinterpreting them (D112).
6. **Nothing is dispatchable without a manifest the client already holds.** A
   binary in the client's tool directory with no manifest is unreachable however
   executable it is (D5). Enabling a toolkit chooses among tools the machine
   already holds; it never sends one (D3, D101). An extension's tools are
   installed on each half by the people who own it, signed and verified there;
   the server never delivers a bundle to a client (D150).
7. **Every governance event is in a hash chain.** Policy changes, grants,
   logins, dispatches and their results, and an administrator reading another
   account's session, are appended with the previous entry's hash, so an edit to
   the record is detectable rather than merely discouraged.
8. **A task is a standing approval within declared bounds.** A task runs as its
   owner, on that owner's client. Every call an agent step makes is gated
   against `step.envelope ∩ account.policy`, recomposed on every step; the
   envelope can only narrow the owner's reach, and a call outside it is denied.
   A run step is a command the owner wrote word for word, and no agent step may
   write the workspace, a run step's working directory or its program, so what
   a model reads cannot change what a later command runs. A `critical` tool is
   never pre-approved: a task run refuses it rather than waiting for a person
   who is not there (D92, D93, D96).

## What enforces each of these

Each claim, the mechanism that enforces it, and what must stay true for it to
hold.

| Claim | Enforced by | Holds as long as |
|---|---|---|
| Execution as the human | tools run on the client under the account that runs the client; the appliance executes no user-reach tool | no tool runs on the appliance with the user's reach |
| Execution on the named machine | the branch's `machine` resolves to one connection, held by that account's client on that computer; a client refuses a dispatch naming another (`wrong_machine`) | the hub has no fallback: a dispatch names a machine or is refused, and no route or port answers for "whichever client is connected" |
| Capability gate | `needs ⊆ reach` recomposed per step, in the core, before any dispatch | the gate is never cached across a policy change |
| Approval | the inbox in the decision core; the client receives a dispatch that was already approved | only the core decides a verdict |
| Identity | the session the client authenticated with; the channel never asks the client to name an account | the account row is re-read on every request, so a disabled account loses its session (D17) |
| Path surfaces | the client's tool host resolves each declared path with `realpath` and refuses one outside the account's surfaces, which `$HOME` in the policy is expanded into using the home *the client* reports | every manifest declares its path arguments; it does not hold for `shell` or `python` [^surfaces] |
| Manifest requirement | the registry fails closed at load; the client resolves an `exec` only from its own manifest set | every dispatched name is one a manifest describes |
| Toolkits add no code | a toolkit names tools every client that has it already holds; enabling it is a baseline change the gate reads, and a tool in a disabled toolkit is refused as `toolkit_not_enabled` at the next step | enabling a toolkit never delivers a program or a manifest to a client (D3, D101) |
| Extension bundles | the archive's files are hashed into one digest and signed with Ed25519; each half verifies it at install and at load, and the signing key must be in that machine's own trust list (or be pinned by its deployment) before it is installed | the server never carries a bundle to a client, and a client never loads a manifest from the server; installing a bundle is trusting its publisher like any installed program [^extensions] |
| Extension agreement | the hello (shape 3) carries each extension tool's manifest SHA-256; the core advertises a tool only when the digest equals its own manifest's | the core never advertises an extension tool the client cannot prove it has; an older client without `tool_digests` is offered none |
| Extension workspaces | the `[workspace]` declaration names an id, title, client-owned renderer and gating toolkit; the client renders the extension's data directory, which is outside the bundle so the digest stays valid (D151, D158). The Security workspace is the Security extension's workspace | no extension code runs in the page, and no extension can alter the client UI or the chat page's CSP |
| Workspace chat snapshot | the Security workspace client sends a bounded snapshot of its own report files with each turn as `workspace_context`; the prompt wraps it as untrusted data in a `workspace` section, and the server ignores it on a session not anchored to a workspace (D168) | the snapshot stays prompt data only — no policy, tool, approval or reach decision reads it, and the core never opens the client's extension data directory |
| Administration workspace | Manage Neuman is a workspace in the same window, shown only when `/api/me` names an administrator; every `/api/admin` route still re-checks the administrator group | hiding the workspace is UX only; no admin read or write trusts it |
| An agent step stays inside its envelope | the authoring check and the run-time `intersect` are the same rules; `policy_for` returns the intersection, resolved to the run's own directory, on every step; a `critical` call is denied before the approval wait | the envelope is never cached across a policy change, and an agent step never falls back to the account's whole policy (D93) |
| A model cannot choose a task's commands | a run step's argv, working directory and timeout are stored at authoring and quoted by the server; inputs reach it only as environment variables; the authoring check refuses an agent step whose write paths overlap the workspace, a run step's working directory or program, and refuses `shell`/`python` in an agent step a run step follows | no agent step can write where a later run step's program or working directory lies, and no input is spliced into a command line (D96) |
| A long command stays on the record | the harness appends `job.detached` before the result that names the job; the core appends `job.settled` when the client reports the end, and records jobs as lost when the connection drops, since the client kills them then | the client reports `detached` for every dispatch that outlives its wait; a descendant that leaves the process group (`setsid`) is beyond any client-side mechanism |
| Audit integrity | SHA-256 chain over every entry, verified on demand and after every restore | verification is never a step a caller can skip |
| Device isolation | `PrivateDevices=yes` on the server and on `neuman-fetch`, relaxed only in the GPU sampler and `neuman-runtime` | no convenience is added to the server itself [^devices] |
| An approval describes its write | the preview is a dispatch of the same tool through the same `edit_plan.plan()` that performs the write | the preview is never derived separately from the write [^preview] |
| Generated HTML | the `canvas` shell is served with its own CSP and an iframe sandbox, both without `allow-same-origin`; static mode allows only a nonce-bound shell script, interactive mode allows inline scripts but no network; the host chrome is outside the frame and the source route is scoped to a completed tool call | the shell policy is never widened by the chat page's CSP, and the asset route reuses the `fs_read` surfaces |
| Model control | the server names a model to `neuman-runtime`, which matches it against what it was told to run and builds every command line from the shipped presets and typed settings; there is no free-form flag list | no stored document can carry an argument or a path, and the runtime takes only names it was told |
| Weights | only `neuman-fetch` writes `modelsDir`; the server's unit mounts it read-only; a file is renamed into place only when its SHA-256 is the preset's | the server never gains write access to the weights, and a fetch always names a preset rather than a URL |

[^surfaces]: `shell` and `python` reach whatever the user reaches and are not
    checked at all. That is why this is a guardrail and not a boundary, and why
    it is stated as one. The read tools additionally reach the client's own
    `spill/` and `drops/` directories, whatever the surfaces say: one holds only
    this account's dispatch output (D42), the other only files this account's
    person dropped on the chat window (D102), and neither is writable through a
    declared path. `$HOME` means the whole home, dotfiles included (D105), so a
    grant of the token includes `~/.ssh`; `$HOME/<path>` names a folder in it
    and is the narrow spelling (D106). The surfaces refuse what policy does
    not name, never what the operator did not intend.

[^devices]: A status bar or a local model is not worth the server holding a GPU
    handle (D29, D30). The server does read `/proc/meminfo`, to know how much
    system memory a model could use when it does not fit the GPU memory — a file, not
    a device, and the one hardware fact it reads for itself (D133).

[^preview]: A separately-derived preview becomes a second opinion rather than a
    description of the write (N35, N38).

## The trust tiers

Each tier holds the least authority that lets it do its job, and the boundary
between them is the point: a tier is defined by what it *cannot* do, so a
compromise of one yields the next tier's refusal rather than its authority.

There is no root tier. Every Neuman unit runs as `neuman`, and Neuman has no
privileged helper; systemd is the only thing that starts them as root.
`neuman-setup` on the Ubuntu package is a command an administrator runs with
`sudo`, not a component: it exists for the length of the invocation, writes
`/etc/neuman` and the host firewall, and the running appliance cannot call it
(D132). No root process is left behind for the server to reach.

### Unprivileged: the decision core

The server: policy composition, the agent loop, the approval inbox, the audit
chain. Never root, never reads `/etc/shadow`, and reaches only its own state and
its sockets.

This is where the *decisions* are made, which is why it holds no *capabilities*.
It decides that a dispatch may proceed; the human's own machine is what performs
it. The server runs no user-reach tool and has no path to the user's files.

- **Holds:** the database, the model gateway's credentials, and the authority to
  say yes or no.
- **Cannot:** read the host's password file, reach a client's filesystem, touch
  a device, or write the model weights. Authentication is its own database, not
  the host's.
- **If it fell:** policy could be rewritten and dispatches minted. But every
  rewrite is an entry in the hash chain, and a dispatch still runs as the human
  on the human's own machine.

### Single-purpose units: the sampler, the runtime and the fetcher

Three small units each hold one thing the server must not, so the server holds
none of it. Each is reached through a file or a socket that names what to do,
never how.

- **The GPU sampler** reads `nvidia-smi` and writes a JSON file. It holds the
  GPU device, and nothing else.
- **The runtime** (`neuman-runtime`) runs `llama-server` for the local models
  and answers a control socket. It holds the GPUs, reads the weights, and has no
  network beyond loopback. It starts only what a shipped preset describes, with
  flags it builds itself (D78).
- **The fetcher** (`neuman-fetch`) downloads model weights. It holds the network
  to the model hub and write access to the weights directory, and no device. A
  request names a preset, never a URL, and a file is put in place only when its
  hash matches the one the preset pins (D79).

A compromise of the sampler or the runtime yields a lie about VRAM or a wrong
reply from a local model, not reach (D29, D30). A compromise of the fetcher
could place bad weights, which yields the same: a model that answers wrongly,
inside the same gate and the same approvals.

### The acting human's machine: the client

The executor, the browser host, the toolkit hosts and the UI, on the
user's own computer, running as the user's own local account. This tier is not
confined by Neuman at all and is not meant to be: it *is* the human.

- **Holds:** everything the human already holds.
- **Cannot:** act for an account it did not log in as (the core identifies it
  by the session cookie, not by a uid, because the two ends are different
  machines), or alter its own policy or approval record.
- **Runs on:** Linux and macOS. The macOS client is a signed Apple-silicon
  `.pkg`; `docs/platforms.md` has the support matrix, the per-host paths and
  what each platform weakens. macOS TCC is the one place the client can reach
  *less* than the human: Desktop, Documents and Downloads are withheld until
  the user (or an MDM profile) consents, and the refusal is the OS's, not a
  policy verdict. That is a limit above the client, not a boundary Neuman
  enforces, and `neuman-client doctor` reports it as the OS's (D116, D121).
- **Trusting a self-signed appliance is a person's decision.** The macOS
  Keychain and the bundled Python's OpenSSL store are different, so the client
  shows the appliance's certificate and SHA-256 fingerprint in the login card
  and writes `ca.pem` only after **Trust** is pressed; the fingerprint is
  re-checked against a second fetch before the write (D115). This is
  trust-on-first-use: the fingerprint is only as good as the channel the
  operator used to publish it, and a person who trusts the wrong appliance
  gives it their Neuman password. The certificate display is the only
  unverified connection; the login that carries the password is still verified
  against the bundle, and the client never disables verification to make the
  prompt go away. Where the appliance generates its own certificate (D131), the
  key is `0600` in the server's state directory and a backup carries it — it is
  the appliance's identity, and losing it means every client trusts it again.
- **If it fell:** that human's own reach. A compromised client can lie about what
  it did; the record says so, and says it is a claim [^reported].

[^reported]: This is why every dispatch entry records the machine it ran on
    (D112). A client effect is *reported*: the appliance records a claim from a
    machine it does not control, in an order that cannot be altered afterwards.
    The machine's *name* is part of that claim — a label the account's own client
    chose, scoped to that account, so it can misdescribe which of the person's
    computers ran something and cannot reach past them.

### Untrusted: the browser, model output, and tool output

Every byte validated. CSRF and Origin re-checked per unsafe request.

The tier exists because all of these are *input from somewhere else*, regardless
of how they arrive or how plausible they look. **Tool output is inert data**,
and the reason is not that the model ignores injected instructions: it is that
every dispatch is re-gated against the acting user's live policy whatever caused
the model to ask for it. Injected content saying "run the shell tool" produces a
refusal in the audit chain, and if the policy does grant the tool, it produces
an approval card. The injection moved nothing.

That property is tested by putting hostile text in tool output, letting the
model obey it, and asserting the gate refuses anyway, and the test was verified
by neutering the gate and the approval check and watching both fail (D23).
Past the approval, the operating system enforces only the person's own reach.
That is why the surfaces check exists, and why it is described as a guardrail
rather than a boundary.

## Where the boundaries are

Every security model has a scope, and Neuman's is drawn deliberately. Each item
below says where a boundary sits, what holds it, and what to use when you need
more.

- **The person's reach is enforced by the operating system; role limits are
  enforced by Neuman.** Roles narrow the agent well below its person: fewer
  tools, fewer folders, no network, approval before acting. Neuman's gate and
  the client's path check hold those limits. `shell` and `python` work with the
  person's full file access, so a role that needs strict folder limits grants
  the file tools instead. For a boundary narrower than the person that the
  kernel itself enforces, run the agent's client under a dedicated, restricted
  Unix account; the agent then reaches only what that account reaches (D92).
- **Prompts guide; policy decides.** Three sources of text shape a turn: the
  operator's prompt, the account's own instructions, and a working directory's
  `AGENTS.md`. None of them grants anything. A request for a path policy does
  not grant is simply refused, because the gate checks every dispatch whatever
  the text says (D65).
- **Network access follows the person's machine.** Neuman decides whether tools
  that use the network are offered at all. Once granted, `shell` and `python`
  use the person's own network, as their terminal does, so approval is the
  control over what leaves (N146). The appliance's own traffic, to model
  providers and to clients, is separately enforced (`docs/networking.md`).
- **Approval guards what cannot be undone.** A delete is permanent, which is why
  actions that change things ask first under `safe`. `yolo` is an operator's
  explicit choice not to be asked.
- **Long-running commands become tracked background jobs.** Approval covers a
  command's words, not its duration. A `shell`, `python` or `git` call still
  running at its wait becomes a background job that may run for up to an hour
  (D98). A `shell` call may also ask to detach immediately (`background: true`),
  which changes when the model gets control back, not whether the work is
  tracked (D144). It is recorded when it detaches and when it ends, and the
  model, the person or the client can stop it. An id the client no longer holds
  — after a restart or a move — is reported as no longer tracked rather than
  as an error; a job in another session is still refused. Jobs are tracked by
  their process group: a process that deliberately detaches itself (`setsid`)
  leaves that tracking, and if the client itself is killed outright, its jobs
  run on until they finish.
- **The record holds what each client reports.** A client's reported effects
  are chained in an order that cannot be altered afterwards, together with the
  client that reported them. The record is of the report; the effect itself
  happened on a machine the appliance does not control.
- **A bug report is a person's own request to the appliance's administrators.**
  The window composes it, shows exactly what it will contain, and stores it on
  the appliance; administrators read it under their own authority, and the read
  is appended to the chain. It carries the *window's* view — words, a screenshot
  of what was on screen, the frames and errors it saw — rather than the
  conversation, which stays in the branch and is reached through the ids the
  report names. Nothing is sent to GitHub or anywhere else by the appliance:
  copying it into a tracker is an administrator's act in their own browser, and
  the record can say the report was read, not that a browser posted it. The
  cost: a screenshot is stored at rest and therefore in a backup, so it is as
  sensitive as the session images beside it and administrators can delete it;
  and a report, like every client report, is a claim about what the window saw.
- **Administrators are accountable.** An administrator can change any grant,
  including their own, and every change is written to the tamper-evident record.
- **Watching a turn reads it; being there is what spends.** A socket on a
  branch may follow a turn another window — or another computer with the same
  account — started, because the account can already read that branch and this
  reaches nothing new. The turn lives while at least one socket is attached to
  the branch: any attached window may steer it or stop it, and the last one
  leaving stops it (D119). A viewer that stays open keeps it running; a viewer
  that goes stops nothing while another remains. The cost: a branch left open on
  another machine can keep a turn spending, bounded by the turn's own step and
  budget limits — the alternative was killing work on the desktop when the
  laptop lid closed.
- **Neuman governs actions, not intentions.** It does not constrain what a model
  tries. It decides what happens when it tries.
- **Tasks run within their owner's reach.** An agent step's envelope narrows the
  agent the way a role does. A **run step** runs a program its owner wrote,
  word for word, and that program reaches what its owner reaches; a script that
  reads a file an agent step wrote treats it as data (D96).
- **Scheduled tasks run while their owner's client is online.** A due run waits
  for the client; after the catch-up window it is recorded as `missed` (D94).
- **Task results are reported, and judged by whoever reads them.** A step's
  status is its exit code or how its agent finished, and the run record lists
  which declared outputs exist. A checking step the owner writes, or a person,
  decides whether they are right.
- **A task chat can read and propose, never save or run.** The `tasks`
  server-native tool scopes every read to the acting account, and `propose`
  only validates a draft against the same contract and live policy a save would;
  the draft opens in the editor and the person's Save through the task route is
  still the mutation (D167).
- **A workspace chat's snapshot is data, never an instruction.** The Security
  workspace chat sends a bounded snapshot of the client's own report files with
  each turn; the server wraps it as untrusted data in the prompt and ignores it
  for any session not anchored to a workspace. It confers no reach: scans and
  every other tool still pass the capability gate and approvals on the acting
  machine (D168).
- **Browsing uses the client's own browser.** A Neuman-owned profile is the
  default; copying the person's own profile, with their signed-in sessions, is
  an explicit opt-in (D31). Opening a local mockup takes a path argument, not a
  `file://` URL: the client checks it against the account's read surfaces and
  the browser opens it (D143). `shot` writes to a path checked against the
  write surfaces. A local page's JavaScript runs in Chromium's file origin,
  which is the same reach the model already has through `fs_read` and `browse
  eval`; no new socket or host is involved.
- **A canvas is a generated document, not a browser or a file viewer.** The
  `canvas` tool is server-native and non-mutating: it records model-authored
  HTML in the tool call and returns revision metadata. The browser never loads
  that HTML as a response. The client serves a fixed shell at the canvas URL;
  the parent fetches the document as JSON and posts it into the shell, which
  writes it into an iframe with `sandbox="allow-scripts"` and **no
  `allow-same-origin`**. The shell's own CSP is the second layer: static mode
  allows only a nonce-bound shell script, interactive mode allows the model's
  inline scripts, and both deny `connect-src`, third-party images, media,
  frames, forms and objects. The origin is opaque, so the document cannot read
  the chat page's DOM, cookies, storage or CSRF token. The header is host chrome
  outside the iframe, so generated content cannot cover the fact that it is
  generated.

  **The event bridge is private.** An interactive shell hands the parent one end
  of a `MessageChannel` with its ready message; the document and its error
  reports travel over that port, not over window `postMessage`. The document
  shares the window, so it could forge a window event; it cannot reach the port
  except through the shell's gesture-gated `window.neuman.send`. A canvas event
  is still an untrusted user message, and any tool the model calls in response
  goes through the normal gate and approval.

  **Local media is a declared read, not ambient file access.** A canvas may name
  up to eight assets and reference them as `assets/<name>`. The client serves
  one only when the token was minted for that branch/call, the name is in the
  completed result's asset list, the branch ran on this machine, and the
  resolved path passes the same `fs_read` surface check. The route is read-only,
  media-only (no HTML, JavaScript or CSS), bounded, and its own CSP is
  `default-src 'none'; sandbox`. The bytes stay on the person's disk and never
  enter the model's context or the core's database. The cost: a canvas can
  display any media file the model can already read — that is the same reach
  `fs_read` grants — and the file is only available on the computer that ran the
  tool; another device viewing the branch sees a missing asset, never its own
  file at the same path. A followed link can still navigate the frame, while
  browser channels outside CSP (WebRTC, navigation) mean a canvas is **not** a
  confidentiality boundary. It must not be used for passwords or secrets; the
  generated-content chrome is the warning (D148). CSP host sources cannot name a
  path, so the shell can issue same-origin GETs for images/media outside the
  asset route; the opaque origin cannot read their responses and no state-
  changing route is a GET, and the asset route itself still requires its token.
- **A toolkit's application runs as the person.** `blender` and `slicer` run
  Python the model writes inside the person's own Blender or 3D Slicer, with the
  reach of the `python` tool and an approval in front of it. Each `blender` call
  is one step on Blender's undo stack and each `slicer` `exec` one step on
  Slicer's, so Ctrl-Z takes back a change to the scene; files written, exported
  or saved are ordinary files. A Blender scene's embedded scripts never run; a
  Slicer scene carries no code of its own, and Slicer's DICOM database is the
  person's, so a series imported through the tools stays indexed there. Scene
  contents — object names, patient names, labels — reach the model as data
  (D100, D134). Both applications stay open when the client stops, because they
  are the person's windows (D101).
- **A working directory focuses the agent; it never widens it.** A conversation
  may point the agent at a folder inside its reach, never outside it.
- **A machine is a place, not a boundary of its own.** Every machine an account
  can name is one its own client logged in from, so choosing between them is
  choosing among the person's own computers and grants nothing. What it decides
  is which filesystem a path means — which is why a branch names one, why a path
  and an attachment do not survive a move, and why the record names the machine
  on every dispatch. Policy may narrow a role to a set of machines (D112); it
  cannot reach one the account never enrolled, because such a machine has no
  connection to dispatch down.
- **A fork branches the conversation, not the world.** What happened before the
  fork (files written, approvals given) stays done, and the interface says so.
- **An approved edit is checked again when it is written.** `fs_edit` refuses if
  the text it was changing has moved since the preview. The client also refuses
  an edit whose file changed since the session last read it, so a stale anchor
  is named before the tool runs (D142). A narrow fuzzy match is allowed only
  when it is unique; the replacement uses the file's actual bytes and the
  preview and write are one plan, so the diff shown is the diff written. A
  no-op edit succeeds without touching the inode. `fs_write` replaces a file
  whole, including any change made while the person was deciding.
- **Local models keep conversations on site; hosted ones do not.** A local model
  is served on loopback by `neuman-runtime`, so the conversation never leaves
  the machine. Anything sent to a hosted provider goes to that provider.
- **A pasted credential is recorded, and the model is warned.** Session events
  store what the person types, including a token or key. A recognised credential
  shape logs a `secret_warning` event and the projection adds a Neuman notice to
  the same turn: do not repeat it, tell the person it is in the transcript and
  should be rotated if live. It is a warning, not redaction: the record keeps
  the message, so the transcript is as sensitive as shell history and the
  retention/purge controls apply. The alternative — rewriting the user's
  message — would break the record and the next turn that needs the value.
- **Two facts about the server are public.** `/healthz` and `/versions` answer
  without a session, because the callers that need them — a probe, and `doctor`
  on a machine whose session may be exactly what is broken — cannot present
  one. They name the product, its release, the dispatch shapes it speaks and the
  oldest client it accepts; never the bind, the build id, the schema or an
  account. Anyone who can reach the port therefore learns which release the
  appliance runs, which is the cost of an update story that works without an
  administrator carrying messages between machines (D111).
- **Cloud file connectors are deliberately out of scope.** They would be a
  separate, clearly labelled tier (API scopes plus audit), not part of this one.

## How the claim is kept honest

Not by review. By tests whose interesting assertions are attempts to break it,
run on booted machines:

- `checks.vm-appliance`: the composition, including the first-admin bootstrap,
  a real login and the `/client` handshake through the production path.
- `checks.vm-restart`: the appliance with data in it, restarting.
- `checks.vm-gateway`: the key reaching a request that actually left the
  process.
- `checks.vm-runtime`: a local model fetched, verified, added and served, and
  what only a booted machine can say: which unit can write the weights, which
  holds the GPUs, and that the model server offers nothing a preset did not name.
- `checks.vm-iso`: the demonstration image's own configuration, booted, with
  the client serving the UI beside the core.

Two rules earned the hard way and recorded in full in `docs/gotchas.md`:

**Absence of failure is not evidence.** A check must be shown failing before its
passing means anything. Every fix in this repository was verified by
deliberately breaking the thing it guards.

**A fixture that constructs the thing under test proves only that the fixture
agrees with itself.** N38 was an adapter whose only exercise was a fake, and it
passed every test there was while being broken in production.

[^extensions]: A signature proves who published a bundle, not that it is safe.
    An extension's program runs on the client as the person, like any other
    program they install, so installing is an explicit act with a trust card
    showing the key fingerprint; enabling its toolkit is an administrator's
    decision, and granting a tool to a role is another. The server reads only
    manifests; it never runs extension code.
