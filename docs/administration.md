# Administration

Running Neuman day to day: who can use it, what each person's agent may do,
which models are available, and what has happened. Almost all of it is done in
the **Manage Neuman** workspace, with nothing to rebuild or restart. Getting an
appliance running in the first place is [setup](setup.md).

## Who can administer

An administrator is an account in Neuman's built-in **`neuman-admin`** group.
Make someone one with **Make administrator** on their account page. Being an
administrator is separate from roles: it adds the **Manage Neuman** workspace,
and it does not change what that person's own agent may do.

Manage Neuman is a workspace in the same window, reached from the workspace
switcher at the foot of the rail and shown only to administrators (D157). The
server still re-checks the administrator group on every `/api/admin` route.
Everything in it can also be done from the server's command line with
`neuman-admin`, by someone whose system account may open its socket
([setup](setup.md#3-the-first-administrator)).

## How access works

Three things decide what a person's agent may do, applied in order:

1. **Defaults for everyone**: the starting point every account gets.
2. **Roles**: named sets of permissions, such as `staff` or `litigation`. An
   account holds a role directly, or through a group it belongs to.
3. **Overrides**: changes made on one account, which have the final say.

A role can grant:

| Permission | What it means |
|---|---|
| Tools | Which tools the agent may use |
| Files read, Files write | Which folders the file tools may read and write. `$HOME` is the person's home on whichever computer runs the tool — write `$HOME/Documents` for a folder in it. The bare token means the whole home, dotfiles included |
| Web tools | Whether tools that reach the network are offered |
| Models | Which models the person may choose |
| Approval ceiling | The least the agent must ask before acting: `never` (asks before everything), `safe` (asks before anything that changes something) or `yolo` (asks only before critical actions). The person can choose to be asked more, never less |
| Daily tokens, Max steps per turn | How much model use the person gets per day (reset at midnight UTC) and per request |

Changes take effect on the agent's **next action**, not its next conversation.
Removing a tool, a folder or a whole account stops it immediately.

A role is a ceiling, not a boundary on its own. The agent always runs as the
person, on their computer, so the operating system still decides which files
they can open at all; roles narrow the agent within that. The
[security model](security-model.md) explains exactly where each limit is held.

## The administration workspace

### Overview

What needs you, and what is happening. **Setup** is the readiness checklist
from `neuman-admin doctor`: each check shows its status, and **×** dismisses a
check you have accepted; **Hide passed** dismisses every `ok` check at once, and
**Show dismissed** brings them back. A dismissal is remembered in this browser
and a check returns on its own if its status or text changes (D161).
**Needs attention** lists problems you can fix right now (a provider with no
key, a model whose weights are missing, a model that failed to load), each with
a link to the page that fixes it.
Below it: who is active and what is running now, today's usage, and the most
recent configuration changes. The same card lists the computers with a client
connected and the release each one runs — the line to read before installing a
release whose client floor moved (D111). One row per **(account, computer)**, so
on a shared box it answers "who is on the dgx" rather than "somebody is".

### Accounts

Everyone who can sign in. **New account** asks for a name, a password (which the
person changes at first sign-in unless you say otherwise) and the roles they
start with.

An account's page shows:

| Section | What it shows |
|---|---|
| Overview | Its groups and every role in force, and where each came from |
| Policy | What the account may do right now, with an override for any field |
| Tools | The tools it may use, with an override for the list |
| Limits | Its daily token cap and steps per turn |
| Usage | Tokens used on each of the last seven days |
| Sessions | Its conversations |

From the same page you can **reset a password**, **make or remove an
administrator**, and **disable** the account. Disabling signs it out everywhere
at once; enabling it again restores it as it was.

### Roles

Every role, what it grants, and who holds it. A change to a role reaches every
account that holds it on their next action. **Defaults for everyone** is edited
here too. This is the one place an extension's tools are granted to roles,
like any other tool in a role's **Tools** list; the Extensions page only
enables its toolkits (D160).

If two roles an account holds set the same setting differently (one says `safe`,
another `yolo`), Neuman refuses the combination rather than guessing which you
meant. Remove one, or give the account an override instead.

### Groups

A group gives all its members the same roles, so a team is managed in one
place: put `eng` in the `engineer` role, and everyone added to `eng` gets it.
`neuman-admin` is the one built-in group.

### Providers

Hosted model services. Choose a provider and paste its API key. The key is
stored in a file only the server can read, and is never shown again, logged or
included in a backup. Other OpenAI-compatible services can be added as custom
providers. [Setup](setup.md#4-providers-and-models) covers choosing between
providers.

### Models

Every model Neuman supports is a tile, under **On this machine** for models that
run on your own GPU and **Cloud** for hosted ones. Choose a tile to add it,
under the name people will see. Adding a model grants it to nobody; a role's
**Models** decides who may use it. Removing a model also removes it from the
defaults, from every role's **Models** and from every account's policy overlay,
so a stale grant cannot outlive the model. A saved task or a conversation that
named the model is not rewritten; using it is refused with a clear message.

A local model's tile downloads and verifies its weights, and says what running
it here would cost: it runs on the cards, it runs with little room beside the
rest of what the cards are doing, it would run in system memory at a few tokens
a second, or it cannot run here at all. The line above the tiles says which
cards these are and how much memory the appliance has, so the verdict on each
tile is one you can check; the add dialog suggests a window and a cache from
that machine's cards, and every value is yours to change. A model whose weights
are too large for this machine still downloads if you mean it — the dialog says
so and the action says **Download anyway** — because the weights may be for a
machine you are about to build. Once added, its settings are behind its tile:
context size, reply length, how it is held in GPU memory, and whether it stays
loaded. In the chat window, an administrator's model chooser lists local models
above cloud ones and shows what is loaded in GPU memory now; choosing a row
switches to that
model, loading it first if it is local and not resident, and **Unload** frees
one without switching. [Setup](setup.md#6-local-models) has the details.

### Extensions

The only place an administrator manages add-ons (D158). **Available** lists the
signed bundles the release ships — Blender, 3D Slicer and the Security
extension — and **Install** installs one in a step: the server verifies the
bundle from its read-only release catalog, copies it into state and makes its
toolkits and workspace contribution available (D153). **Install from file**
remains for a publisher's `.tar.gz` outside the release; that path verifies the
signature and shows a new key's fingerprint for consent.

**Installed** lists each bundle's publisher, licence, signing-key fingerprint,
toolkits, tools and any workspace it adds. **Manage** on an installed
extension is where you enable or disable its toolkits; enabling grants nothing
by itself. Grant its tools to roles on the **Roles** page (D160). Removing an
extension is refused while one of its toolkits is enabled — turn it off in
**Manage** first. The server installs the bundle only for
manifests and gates; each computer that will run its tools installs the same
signed bundle from its own Extensions workspace (which shows only what the
appliance offers this account, with the same release catalog and one
Install/Uninstall button), and its digest must match before the server offers
the tools (D157). [Tools](tools.md) has the extension format and trust model.

### Prompt

Text added to the start of every conversation: what your organisation does,
where shared files live, house style. It guides the agent and grants nothing:
an instruction to open a folder a role does not grant is simply refused. Below
it, **Composed prompt** shows the whole of what the model is told for any
account, section by section, with where each part comes from.

### Network

Two pages. **Connections** is what this appliance itself answers on; **Machines**
is the computers that have connected to it. They were one section because
neither is a deployment setting; they are two because they answer different
questions — one is a fact about this process, the other a list of other
computers. Neither opens with a sticky head: the rail names the page, and each
card names its own question.

#### Connections

The session surface: whether it is on loopback or on the network, which family
and address it is, the port, whether TLS is configured, and the URLs a client
would point at — one per address when it listens on every address. When the
deployment names one (`services.neuman.publicName`), that URL is drawn first and
marked **what clients should use**; the rest stay as candidates, because the
page still cannot resolve any of them (D130). `0.0.0.0` is every IPv4 address
and `::` every IPv6 one; the page says which, and warns when IPv6 addresses
exist that an IPv4-only bind cannot serve. It warns in place about the
configuration that cannot work at all: listening beyond loopback with no TLS,
where a Neuman client refuses to send a password and anything else that speaks
HTTP will send one in clear.

An address is not the whole answer: a client also verifies the certificate
against the name it dials. **Certificate** shows what this process serves —
subject, issuer and whether it is self-signed, the names it covers, its validity
with the days left, and the SHA-256 fingerprint. Each URL in the list is marked
*in the certificate* or *not in the certificate*, and the names from the
certificate are offered as candidates of their own; the page cannot resolve
them, and says so. A published name the certificate does not carry is the one
mismatch it can prove, and it is an error rather than a note. It warns when the
certificate is inside 30 days of expiry and treats an expired one as an error.
A renewed self-signed certificate is also a client-facing event: every client
that pinned the old one has to trust the new one. `services.neuman.tls.selfSigned`
generates the certificate on the appliance and keeps its identity across
restarts; it rotates only when the declared names change (D131).

**This host** reads what the machine can say without a probe: each non-loopback
interface and its link state, the IPv4 and IPv6 default routes, the resolver the
host would ask, and whether systemd-timesyncd says the clock is synchronized. A
link that is down or a host with no default route is visible here. The page
still cannot test that a name resolves or that the firewall passes the port —
which is why the deployment block names the firewall line when the surface is
not loopback: `services.neuman.firewall.enable` with `.allowedSources` on
NixOS (or `allowedTCPPorts` when the source list is empty), `neuman-setup
--allow` on the package, and opening the port in the host's own firewall for an
install that owns neither.

Web tools run on the computer that holds them, over that computer's network. The
appliance's only outbound path is the model gateway, so a blocked `web_fetch` is
a firewall on the machine, not here.

**Check again** re-reads the cards; opening the page re-reads them too. The last
card is the client serving the page — the computer it runs on, the address it
dials, its link state in the link's own words, both releases and RPC shapes, and
the minimum client this appliance accepts. It is how a reverse proxy in front of
a loopback core becomes visible: the client's address is a name, the core's bind
is `127.0.0.1`, and the card says which is which. When the link is down, the
card says *Can't reach the appliance*, or the version sentence, instead of the
page blaming an older appliance for every failure.

The page does not write any of it, and that is the design rather than a
missing form (D129). These are the settings a *restart* changes, so they live
in the deployment and the page names it:

| Installation | What to edit |
|---|---|
| NixOS | `services.neuman.publicName`, `.bind`, `.port`, `.tls.certificate`/`.tls.key` (or `.tls.selfSigned.names`), `.firewall.allowedSources` |
| Ubuntu package | `NEUMAN_PUBLIC_NAME`, `NEUMAN_BIND`, `NEUMAN_PORT` and `NEUMAN_TLS_CERT`/`NEUMAN_TLS_KEY` in `/etc/neuman/server.env`, or one `sudo neuman-setup` that writes them |

Then `systemctl restart neuman-server`. The address, the port and TLS are what
the restart changes; the certificate and host facts are re-read on request. The
database holds none of it and neither does this page; `neuman-admin status`
prints the same three facts for a script.

**Set this up** turns the facts above into the deployment that produces them: a
small form (public name, bind, port, allowed sources) and two generated blocks,
one for `services.neuman` on NixOS and one for `sudo neuman-setup` on the
package, each with a copy button. It writes nothing — the block is pasted into
the deployment and the page re-reads afterwards to say whether it took. That is
the whole of what the page can do about a restart-owned value without becoming
a second source of truth (D129, D130, D132).

**Connect a computer** carries the other half a new deployment needs: the URL a
client should dial and the exact Home Manager block or `neuman-client login`
command. It does not add the machine. A client exists on the appliance once it
has signed in from that computer, so the card is a set of instructions rather
than a form (D112).

#### Machines

Every computer any account's client has connected from, what it runs, and
whether it is online now (D112). A machine is a named place dispatches execute;
it is scoped to an account, because what each person can read there differs, so
one physical box appears once per person and the label is what groups them.

A list, not a form: each row shows the machine, its account, its state, the
client it last spoke to, and the first line of what an operator has written
about it — or **Not described yet**. **Check again** re-reads the list; a stamp
says when it was read. There is no **New machine** button: a machine is enrolled
by signing in from it, not added by hand.

Clicking a row opens the machine: its handshake facts and **What is installed
here**, the one field an operator writes. The dialog says what belongs there —
toolchains, versions, data paths and environment quirks — and that the model
reads it on every turn that runs on that computer. It is not policy, so a note
about a GPU does not put a GPU in the tool's reach. It also says not to put
passwords, tokens or keys there, because the note is stored and sent to the
model. The list's shape floor says which RPC shape this appliance accepts; a row
below it says **below the floor**, and is the machine to update before it is
needed (D111).

- **The dialog's facts are the handshake.** Connected, it says how long and the
  release and RPC shape it is speaking; away, when it was last seen and how long
  ago. It also shows where `$HOME` expands and how many Neuman tools the machine
  advertised.
- **What is installed here** is the one thing the appliance cannot learn, and it
  stops the model discovering a missing toolkit one refused turn at a time, on
  every conversation. The field is per account: a shared computer appears once
  per person, and each person's note is what their model reads there.
- Those handshake facts survive the connection, which is why a `$HOME` grant
  expands the same way whether the computer is awake or asleep.
- **A machine exists once somebody has connected from it.** A session names the
  machine it runs on, and the server refuses a label the account has never
  connected from (`unknown_machine`) — a conversation on a computer that does
  not exist would have nowhere to run and a prompt naming a fiction. So a new
  computer is enrolled by signing in on it, not by an administrator adding a row.
- **A role may name machines**, which narrows where an account's work runs: a
  laptop-only role, or one that spans a laptop and a lab server. Naming none
  narrows nothing — a machine is a place the account's own client logged in from,
  so enrolment is already the grant (see `docs/decisions.md` D112 for why the
  asymmetry with tools is deliberate).

### Sessions

Every conversation on the appliance, its account, and what it cost. Opening
another person's conversation is itself recorded in the audit log, so
administrators can review what an agent did, and everyone can see that they
did.

### Reports

What people sent from their window: their own words, a screenshot of what they
saw, and the window's state — the session and branch, the frames it had
received, the errors it had caught, the versions and the viewport. The list is
new, open and closed; opening a report marks it read, and that read is recorded
in the audit log.

The detail carries the session log and the account's permissions, so the first
thing to try is usually visible without leaving the page. **Copy for GitHub**
puts a public issue body on the clipboard and **Download screenshot** gets the
picture; pasting them into a tracker is the administrator's act in their own
browser. The appliance sends nothing to GitHub, and a report can be closed or
deleted here without it ever leaving the building.

### Usage

Tokens used today, by account. **Settled** counts finished model calls, as the
provider reported them; **in flight** is held for calls still running.

### Audit

The tamper-evident record of who did what: sign-ins, permission changes, every
tool call and its result, and administrators reading others' sessions. Search
it by text. **Verify chain** re-checks every entry and reports the first one
that has been altered, if any.

### Events

Warnings and errors from the server, newest first. The first place to look when
something has gone wrong.

## Common jobs

**Add a person.** Accounts → New account: a name, a temporary password, and
their starting roles. They sign in from their own Neuman client and choose a
new password.

```
neuman-admin account create alice --role staff
```

**Give a team the same access.** Create a role with what the team needs, create
a group, grant the role to the group, then add people to the group.

```
neuman-admin group create eng
neuman-admin grant add eng engineer
neuman-admin group add eng alice
```

**Keep two matters apart.** The boundary is the file server's own permissions:
give each matter's folder its own system group, and add only the people on that
matter. In Neuman, give each matter a role whose file permissions name its
folder. Because the agent runs as the person, it can never open a folder the
file server would refuse them.

**Remove someone's access.** Disable their account: every session ends at once.
To take away one permission instead, remove them from the group or role that
grants it, or add an override; it applies to their agent's next action.

```
neuman-admin account disable alice
```

**Review what an agent did.** Sessions shows the conversation, with every tool
call and result. Audit shows the same actions in the tamper-evident record,
alongside permission changes and sign-ins.

**Check the record is intact.** Audit → Verify chain, or:

```
neuman-admin audit verify
```

**Back up and restore.** A backup holds the database (accounts, configuration,
conversations and the audit record), the audit log's file copy, and the
per-account overrides. Provider keys are never included, so they are entered
again after a restore, and model weights are not either, since they can be
downloaded again. A restore re-verifies the audit chain before it finishes.

```
neuman-admin backup /var/lib/neuman/backups/2026-11-16
neuman-admin restore /var/lib/neuman/backups/2026-11-16
```

**Update the appliance.** `neuman-admin upgrade-check` first — it names the
version the repository offers, whether it migrates the database, and which
clients would fall below the floor it accepts — then `apt` from the Neuman
repository, after a backup ([platforms.md](platforms.md#ubuntu-2404)). The
server is deliberately not updated by unattended upgrades; the client on each
person's computer is, so a server release never has to be coordinated with the
people using it (D111). When a release raises the oldest client it accepts, the
Overview's client list names the machines still behind before the server moves.

**Keep configuration in version control.** Export roles, defaults, providers and
models (never keys) as one file, and load it back on another appliance:

```
neuman-admin --json baseline show > baseline.json
neuman-admin baseline set baseline.json
```

**Clear out old conversations.**

```
neuman-admin session purge --older-than 90d
neuman-admin session purge --removed              # what people took off their lists
neuman-admin session purge --id <session-id>      # one named transcript
```

`--removed` is the one to reach for when a conversation should not stay on the
appliance: its owner has already said they are done with it, and there is no
un-remove. `--id` names a session directly; the plan fails before deleting if
any named id does not exist. Both still show a plan and ask before acting.

## The command line

`neuman-admin` runs on the appliance itself. Its commands mirror the page:

| Command | For |
|---|---|
| `account` | List, create, reset passwords, disable, enable, make administrator |
| `group`, `grant`, `role` | Groups, which roles they hold, renaming a role everywhere |
| `policy` | See an account's effective permissions, and set or clear its overrides |
| `baseline` | Export or import the whole configuration |
| `model` | List the models and what each resolves to |
| `prompt` | Show or replace the organisation's prompt |
| `session` | Read or purge any account's conversations |
| `usage` | An account's token use today |
| `audit` | Search or verify the record |
| `events` | Recent warnings and errors |
| `status` | What the appliance reports about itself |
| `backup`, `restore` | Back up or restore the appliance |

`neuman-admin <command> --help` lists each command's options.
