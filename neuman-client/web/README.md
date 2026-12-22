# neuman-client/web

The chat window: static files, no build step, no dependencies.

## Public surface

- **`neuman-client/default.nix`** builds it with `pkgs.callPackage ./web { }`,
  the client's wrapper points `NEUMAN_CLIENT_WEB` at the store path, and the
  client's UI server serves it on `127.0.0.1:8642` with the core's API proxied
  beside it. Nothing else consumes it, which is why it lives here rather than at
  the root.

## Private surface

Everything inside the file. There is no module boundary to respect because
there are no modules.

## Why one file

Because the point is iteration. The chat window is the part of Neuman most
likely to be rewritten, thrown away, or replaced by a native app — the slot this
directory reserves — and a toolchain would make every experiment cost a build.
Editing a file and reloading a tab is the whole loop.

**`canvas-shell.html` is the second document, and it earns its place.** It is
not a second app: it is the fixed frame an iframe loads so a generated canvas
can have its own CSP without inheriting the chat page's `script-src 'self'`.
It has no dependencies and is copied with the rest of `src/`; keeping it a
separate file is what lets the static and interactive modes share one frame and
one policy rather than building HTML in JavaScript. The chat page still loads
`neuman.js`, `neuman.css` and `palette.css`; the shell loads only its own inline
script and style, under the canvas CSP.

It is also the untrusted tier (§3). A dependency tree on the browser surface is
attack surface that has to earn its place, and a chat window does not need one.
When this grows past what one file can hold, the thing to add is a second file,
then a bundler — in that order, and only when the pain is real — and the palette
split below is that first step and no further.

**`palette.css` is the one stylesheet the whole client loads.** The chat window
and the Manage Neuman workspace are now one document, but their layouts are
still separate stylesheets (`neuman.css` and `admin.css`) so the admin
workspace's `#sessions` table or the chat window's session rail cannot style
each other by sharing an ID. The tokens and the two base rules (`border-box`,
the scrollbar) live in `palette.css`; admin rules are scoped under
`body.workspace-admin` (N158, D157).

Anything dropped in `src/` is served: the derivation copies the directory whole,
so the favicon needs no packaging change and no CSP change (`img-src 'self'`
already covers same-origin images). The icon is the one asset with a source —
`favicon.svg` is the drawing, and the PNGs, the `.ico` and the touch icon were
rendered from it, the touch icon with the tile's corners squared because iOS
masks that one itself. One catch worth knowing — the flake builds from a **git tree**,
so an unstaged file is invisible to the build and the build succeeds without it.
A missing asset looks exactly like a browser cache miss (N103).

## What it must get right

Three things, because the core refuses the client if it gets them wrong, and
because a rewrite would drop them first:

- **The session token is in an HttpOnly cookie the page cannot read.** It never
  touches JavaScript. Nothing in this file stores it, and nothing can.
- **Every unsafe request carries `x-csrf-token`.** The token comes from the
  login response, lives in a variable, and is re-checked by the server per
  request — a valid session is not the same thing as an intended request.
- **The WebSocket authenticates on upgrade, from the same cookie.** No second
  login, and no token in the URL, so a URL that lands in a log or a `Referer`
  carries nothing.

`localStorage` holds none of *it* — no token, no CSRF value — deliberately:
anything there is readable by anything that achieves script execution, which is
what the CSRF token exists to survive. It still holds a few per-browser
ergonomics (whether replies are spoken, the rail's width); the preferences that
describe a *person* rather than a browser are on the account instead (D53).

## The shell

One column and a composer: the transcript, with the composer beneath it so the
box you write into and the prose it writes into share a measure. There is no
second pane for the live step — the live step's detail is in the run's foot card
and history opens under its row (see below) — so nothing competes with the
reading measure for width. The canvas is the one deliberate exception: it is a
floating window over the chat, and while it is open on a wide window the body
reserves a lane on the right so the resting window stays off the composer. Once
dragged it may cover the chat; minimizing gives the whole width back. The rail
stays an overlay at every width. A conversation shorter than
the window sits at the foot of the transcript, beside the composer: the first
child's `margin-top: auto` takes the free space, so a new chat starts where the
message box is and the work stage is at the bottom from its first step. Once the
log overflows the auto margin is zero and the scroll range is the content's own.

**The tail is pinned to the transcript's viewport, not only to its content.**
`#log` owns the `1fr` row and `#context` the `auto` row beneath it, so a
multi-line draft — or an attachment chip, a wrapped status line, a banner or a
window resize — shortens `#log` from the bottom without mutating a transcript
node. `followTail` was acted on by `grow()` only when content changed, so the
boundary moved while `scrollTop` stayed put: the newest lines were clipped and
the jump-live arrow stayed hidden because the flag still said true (N235). A
`ResizeObserver` on `#log` re-pins a follower with `followBottom()` before
paint, skipping a pinned reserve or a folding stage; a reader who scrolled up
keeps their place but has the arrow repainted. Observing the viewport rather
than the composer catches every cause of the boundary moving at once. The cost
is one observer callback on each composer line and window resize and a
`paintJumpLive()` check for a non-follower; the callback does not scroll a
reader who left the tail or a stage fold holding its blank.

**The rail is an overlay, not a column.** It was a grid track once, and a track
displaces: opening a glance beside the transcript squeezed the transcript, and
dragging the rail wide squeezed it harder. It is `position: fixed` with a shadow
at every width now, so the list goes *over* what you are reading and leaves the
transcript and the composer exactly where they were. A fixed grip on its edge
folds it, and the whole right edge drags to resize it: the grip is a fold button
and a resize handle, the edge is a resize handle only. Because it floats it
dismisses the way the popovers do — a press outside it, or Escape. The fixed
head and workspace switcher cast shadows over the scrolling middle, which takes
a darker `--surface-inset` ground and its own inner shadows, so the list reads as
passing behind the controls rather than stopping at two hairlines. Every
workspace's list (Chat, Tasks, Extensions, extension workspaces and Manage
Neuman's navigation) shares that `.rail-list` treatment, so the side panel reads
as one element across workspaces (D171, D175).

**Its width is a constant, with the window as a ceiling.** `min(16rem,
calc(100vw - var(--rail-strip)))`: the reading measure the rail carries, and only
where the window cannot afford it does the rail give way — down to the width that
still holds the two controls pinned to that edge, the grip's 14px of overhang and
the account circle at `right: 16px`. A `min()` rather than a `vw` scale, because
a width that scales with the viewport is a width that differs between two
browsers whose windows are not the same size, and reads as too narrow on exactly
the windows where a sidebar matters most (N136). A width you dragged is stored
per browser and applied through the same ceiling, so a window narrowed later can
still be escaped from. The key is versioned (`neuman.sessions.width.v2`) because
the values the old drag ratcheted down were never widths, and reading them back
would keep the fault alive in the one browser that held one (N136).

**The workspace switcher is a list of rows, not a flat set of links.** Its
  default order is Chat, Tasks, Extensions, extension-contributed workspaces and
  Manage Neuman. Each row has a six-dot grip on the left; dragging it, or
  pressing Up/Down on the focused grip, reorders the rows and remembers the
  order in `localStorage` for this browser (D163). The switch itself keeps the
  rail's link style; the grip is the affordance that says the row can be
  arranged. Up and Down while focus is anywhere else in the rail walk New chat,
  the visible workspace list rows and the switcher (D164); Alt+S opens the rail
  and puts focus on the first list row.

**Every workspace main view centers on the transcript's measure.** Tasks,
Extensions and Manage Neuman use the same 78ch column as the conversation, so
the fixed overlay rail covers only the margin rather than the content (D159).
Extension-contributed workspaces default to that column and opt into 1060px
with `.wide` where a dashboard needs it.

**The document never scrolls sideways.** `html` is `overflow-x: clip` and takes
its height from `100%`, not `100vh`, and the transcript clips its own width. A
wide row in flow otherwise gave the page a horizontal scrollbar; the scrollbar
made `100vh` taller than the visible area, so a second scrollbar appeared and
clipped the fixed controls on the right edge (N132). Wide content — code, diffs,
file views, listings — scrolls inside its own card instead.

**There is no header bar.** It carried a session toggle, a wordmark, a model
dropdown, a GPU chip and an account chip — three disclosures pointing in three
directions, held apart by an auto-margin adjacency hack, with `--bar-height`
measured at runtime from a bar whose height depended on the account name's font.
Each had been placed by local convenience because none of them had a region to
belong to, and the bar was where unowned controls went. The rule now is that
**chrome is emitted by the region it governs**: the rail carries the wordmark,
the New-session button, the filter and sort, and an administrator's way into
the administration page; the composer's status line
carries the model control beside approval and reasoning. The account is the
deliberate exception — it belongs to no region — and is a
circle in the top-right corner (see below). Delete the bar and there is nothing
left for it to hold (D49).

**The New-session button is the rail's primary act, and it is not filled.** It
was a neutral button between a wordmark and a search field, so the one control
that starts something looked like the two that find something; the accent fill
that answered that then made it the loudest thing in the panel, with every other
control in the head a hairline beside a slab. It is a tinted surface with accent
ink — `--tint-accent` and an accent edge, which is the palette's own vocabulary
for a quiet semantic surface — so it keeps a box, and one hue, without the block
of it. `--accent` on `--tint-accent` and on `--tint-accent-hover` are in the
contrast test's pair table because this rule renders both pairs. The hover
deepens the tint by `--tint-hover`, a palette value rather than one fixed step:
how far a hue can deepen before its own ink loses contrast is a property of the
palette. The original three take 16%; gruvbox dark takes 11%, where the pair
measures 4.62:1, and 12% would measure 4.47. The
plus is a drawn path — a typed `+` is the same fault as every other typed glyph
here, at a smaller size — and the sort control beside the search field is drawn
the same way. `button.primary` keeps a hover of its own for the login button:
`button:hover` only moves a border, and on a filled button that border is already
the accent.

**The sign-in button is the public site's call to action.** It is a pill in the
accent with a soft accent glow, the shape of the site's hero button, because the
sign-in card is the one screen that is a single act — and the first thing anyone
sees of the appliance. The shape is scoped to the sign-in cards: the send button
and the console's Save buttons are controls inside a working surface, where a
glowing pill would make every save the loudest thing in the row. The
administration page writes the same rule out in `.admin-login` rather than
inheriting it, because the two documents share the palette and not the layout
(N158). It is the one soft glow the flat theme allows; a ring on a control, or
a gradient, is still the drift the account chip's test watches for.

**The model control moved down to the status line.** It is a per-turn scope
choice like approval, and reasoning levels are the model's own declaration, so
the model chip and the reasoning chip belong adjacent. `applyAdmin` swaps which
shape is drawn — an operator's chip that opens the models card, or a plain
`<select>` for everyone else, whose only chooser it is because
`/api/models/state` is operator-only (D32).

**The chip names the model in 20 characters.** The whole name is in the panel,
which is where a choice is made, but the status line has a row of chips to hold
and a provider namespace is the shared head of every name it prefixes. The
abbreviation drops the namespace first (`…/qwen3-coder`) and then shortens the
model segment in the middle, so the family and the instruction or quantisation
tail survive; a name with no namespace is cut the same way. The cap is in the
script rather than CSS, because `text-overflow: ellipsis` cuts the tail — the
part that names the model — and the `title` and accessible name carry the whole
name.

**The model list is the control.** A row is a button: pressing it selects the
model, and a local model that is not resident loads in the same press. `Unload`
is the one action that is not selection, so it sits beside the row's button
rather than inside it — a button within a button is not describable by a browser
or a screen reader. The list is split into Local above Cloud, because the local
rows are where residency is managed and the GPU figure in the header describes
the memory they compete for; a group with no models is not drawn.

**The reasoning mark is a meter, not a badge.** The chip carried a sparkle that
never changed, so the word beside it carried the whole state — a mark worth
nobody's glance. It is now one bar per *live* level, filled to the one in
force, with an off level (`none`, `off`) drawn empty: depth is the only axis
the levels have, and a count expresses it without a valence. Deliberately not
the approval dot's three colours. That mapping works because red/amber/green
*is* a risk ordering — `never` stops everything, `yolo` stops nothing — and a
reasoning level is not good or bad, so a hue here would invent a judgement and
spend the three semantic colours where they must keep meaning danger. The same
meter is drawn on every row of the popover, because the list of level names is
otherwise a set of bare words whose order says nothing. The rows stack in the
declared order, so the ramp fills downward as the levels deepen. `paintReasoning`
reads the ramp off the declared list, which the catalogs order cheapest-first; the
off spellings are the one thing it cannot read there, so the client keeps them
in `OFF_LEVELS` and a test holds that list to the server's.

**The tool chip narrows what the model is told it has.** The third per-turn
scope choice on the status line, and the last mark on it: it sits at the very
right, past the context gauge and the canvas easel, because the gauge is a
reading and the chip is a control. What the chip protects is the same budget the
gauge measures — every advertised tool is schema in the window whether it is
called or not. It shares a right-hand group with the token count, and the group
carries the auto margin rather than either child: the chip is hidden for an
account granted fewer than two tools, permanently rather than until a request
lands, so a margin on the chip would leave the count unpinned for that whole
account. Its panel lists the registry from `/api/tools` — toolkits as one
compact switch each (mark, title, six-dot grip, On/Off; click flips all granted
tools, hold-and-drag reorders the browser-local grid), built-in tools as
checkboxes, ungranted ones struck through with the reason, because a tool that
is simply missing reads as a broken feature rather than an ungranted one.
Settings › Tools keeps the per-tool detail cards over the same catalog (D169).

Unchecking means the tool is **absent** from the next turn: no schema, and no
mention in the system prompt. It is not advertised-and-forbidden, because that
spends context on tools that cannot run and makes a scope the user set depend on
the model obeying a sentence (D50). The selection cannot widen anything — the
server intersects it with what policy grants, and the capability gate re-checks
every call regardless — so this is a view control with no authority in it.

Two states the client must keep apart: `null` is Select all and keeps tracking
the registry as the appliance installs more tools, while `[]` is a user who
switched everything off. Ticking the last tool back on stores `null` rather than
a list naming everything, because those are identical today and diverge
tomorrow. It is per branch and persists until changed, like the working
directory.

## The Tasks workspace and its chat

The Tasks workspace draws its overview and tasks in the transcript's place, and
both the overview and an open task have a conversation beneath them (D167,
D174). It is not a second chat implementation: the same `#log`, `#queued` and
`#context` elements move into a card under the workspace when
`body.workspace-tasks.task-chat` is set, and go back to the ordinary grid with
`display: contents` when Chat activates. `#chat-surface` is only a grouping
element in Chat and the card in Tasks. An open task's chat is an ordinary
session anchored by `task_id`; the overview chat is anchored by `workspace =
"tasks"` and appears under **Tasks** in Chat; the client asks the server to get
or create either, so two windows land on the same conversation. The card
starts at the 78ch task column's width and can be resized in both axes; its
status line stays visible so approval, model, reasoning and tools can be
changed at the bottom, while attachments and the canvas easel stay hidden.
`GET /api/tasks` also carries an `acknowledged` map and a failed/budget/missed
latest run can be acknowledged with **Mark as addressed**, clearing the rail
badge and overview notice until a newer run needs attention (D174).

The task header carries **Run now** and the run inputs now that the bottom is
the chat, and the editor carries Save and Cancel in the same row. A `tasks`
tool result with structured `task_draft` metadata renders a proposal card whose
**Open in editor** button switches to Tasks and opens that draft; saving it is
still the person's act. The tests hold the grid and wiring to these names.

## The Security workspace and its chat

The Security workspace puts the same bottom card beneath its dashboard (D168).
The dashboard and raw reports stay in the transcript's place; an ordinary chat
session anchored by `workspace = "security"` and the computer's label sits in a
card when `body.workspace-security.security-chat` is set, and the same `#log`,
`#queued` and `#context` move there with `#chat-surface`. The session is
get-or-created per account, workspace and computer, starts narrowed to
`net_scan`, `vuln_scan` and `session_query` (a selection, never a grant), and is
visible in Chat. The card starts at the dashboard's 1060px width and is
resizable in both axes through the shared `.chat-resize` handles; sizes persist
per workspace in `localStorage["neuman.workspace.chat.size.v1"]` (D174). The
card's own chrome is a slim head with report count and freshness, **Open in
Chat** and collapse, plus a row of suggested questions; the composer status
line stays visible for approval, model, reasoning and tools while attachments
and the canvas easel stay hidden like the Tasks card.

Finding rows open in place to their template, target, type and tags with an
**Ask Neuman about this** button; the dashboard's **New scan**, **Scan URLs** and
the scan hints fill the shared composer instead of switching to Chat. Each turn
carries a bounded snapshot of the latest `net_scan`/`vuln_scan` reports read
from the client's own extension data directory as `workspace_context` on the ws
message; the server wraps it as untrusted data in a `workspace` prompt section,
and ignores it on a session not anchored to a workspace. A client without the
extension or a report sends no snapshot, and the prompt says so. Collapsing the
card leaves the head and composer and gives the dashboard the height back; the
tests hold the grid, the POST body and the snapshot wiring.

## The timeline and its stage

The transcript is a **timeline**: the flow you scroll — user bubbles and
assistant prose — with each reasoning block and each tool call reduced to
**one line**. A run has two kinds of disclosure. The step the turn is *on* is
shown in the run's one **stage** at its foot, so a step change is a crossfade in
a fixed box rather than a card opening and another closing (D62). Every row that
is history — an earlier step, or any row in a reopened session — opens its own
detail **under itself**, at the place the reader is looking (D64).

The reason for the split is that a turn has two readings. *Following the
conversation* wants the prose in a scroller; *watching the work* wants the
current step large, without hunting for it in a wall of output. A second pane
served that badly: the detail lived in a column, competed with the reading
measure for width, and the same node had to move between the column and the row
at a breakpoint. The stage is one home inside the timeline for the live step; it
is not the only home for a card. A detail is in exactly one place — `_mounted`
is `"stage"`, `"inline"` or `null` — and `pressRow` is the one dispatcher: the
live step's row toggles the stage, and every other row opens or closes its
detail under itself.

**The live stage follows the newest step by crossfading it.** A reasoning block
stages itself as it streams and a tool card as it starts, so the thing worth
watching is always the one on screen; the next step fades in over the one before
it, and a turn with three calls *advances* rather than stacking three cards over
the reply. A blocked call stages its card whether or not it is newest — a turn
whose approval buttons are out of view is the N89 shape of bug. **A reopened
session starts collapsed**: `replay` builds every row and its detail's shell but
stages none, and the body is built on first open, so a past session lands with
nothing expanded and pays only for the cards the reader asks to see. Rows built
from history do not play the live arrival animation.

**The stage is one fixed height; a step change does not touch it.** It is
`--step-h` (`min(40vh, 420px)`), the run's live card, and both a thought and a
call's output fill it: the body scrolls — except a picture, which shrinks to the
box (see `fs_image` below) — and a tool card's head and approve/deny row sit
outside the scrollport (D62). A thought that streams for a minute and a
call that returns a page of output are the same box. The step changes by two
140ms opacity transitions in that box, and **the foot of the transcript is held
across it**: the stage is the last thing in the transcript, so its foot is the
transcript's, and the tail is set in the frame the row lands rather than glided
after it. The arriving row's own height runs from nothing to its line over 200ms
with the foot held on every frame, so the rows above it slide up by exactly one
line, the rail's spine grows with them, and the row comes out from under the
card's top edge — the card is opaque and later in the same grid, so it covers the
content the row is too short to hold. A manual open of the live row toggles the
stage; a manual close folds it over 160ms with the tail held across the fold. A
history row's detail is a disclosure under its row: it opens with the same fixed
height, and the reader's viewport does not move to it — the log's
`overflow-anchor: none` is what stops the browser from moving it instead.

**Prose ends the run, and the stage folds into a reserved blank.** When a token
starts a reply after a run, folding the stage immediately would shrink the
content under the reader. Instead the fold reserves the card's height at the
tail: the blank's height plus the content above it is held constant, the reply
is written into the blank, and the tail follows again only when the reply has
filled it (D64). A short transcript holds its top with a frame-by-frame reserve;
an overflowing one funds the reserve before the card shrinks, because otherwise
the browser clamps the scroll position by the height the card has already lost.
The reply's first bubble is held until the fold lands and is flush with the run,
because the 10px column gap is a height the reserve has not funded yet. `done`
closes a blank the reply did not fill; the turn's last card is otherwise gone,
which is the point — the old stage stayed open as an artifact and the answer
began below it. `prefers-reduced-motion` makes the crossfade, the fold and the
release instant.

The run closes on prose, a note, a user message or the end of the turn, which is
what keeps a paragraph in the middle of a turn from being drawn as part of the
work beside it. **The wait is not in the transcript at all.** `waiting` is a
state, not an event: the rail's phase already says "waiting for the model", and
the composer's Stop button carries the clock. Drawing it as a line made the page
move when it arrived and again when it went (N151). Reasoning no longer cuts the
rail: the acts stay in the order they happened, and the hollow node is what
tells a thought from a call (D44). The rail is centred on the nodes rather than
near them: a node is 8px at the run's left edge, so it centres on 4px, and the
2px bar starts at 3px — the spine meets every dot through its middle. The run is
also the row's grid: every row takes its columns from the run, so verbs sit in
one gutter and every subject starts at one x, and the list reads down a column
instead of across a ragged line. It is set in from the
prose on both sides, and its subjects use `--work` — a neutral set a step back
from the prose's `--text` — so the two registers do not scan alike: the answer
is what you read, the run is what happened.

**A run folds to a line that says what it was.** A chain of twenty steps pushes
the answer off the window, so the run carries a header — `▾ 20 steps · 8
thoughts · 12 tools` — and a press on it hides the rows and the stage, leaving
the header as the chain. The header is placed absolutely above the rows and the
run pays for it in `padding-top`, because a count wide enough to say `20 steps`
must not widen the verb gutter every row's columns come from; it appears at
three steps, so a single call is not given a caption it does not need. A failure
or a wait stays a word on the header (`1 failed`, `waiting`) in the colour it
already has, so folding a chain never hides the one outcome a reader has to act
on. **A verdict is not reasoning**: a call blocked on a person puts the stage
back with `needs-verdict` even while the rest of the chain stays folded (N89).
The cost is one line per long run, and a fold above the reader moves everything
below it up by the chain's height — the gesture's point, but a jump. The fold is
a reading choice rather than an account setting, so it lives with the view:
reopening the session builds its chains open again, unless the setting below
asks for them folded.

**The rail is a second fold control, and it answers the pointer.** A press
anywhere in the run's 16px gutter — the spine between the rows, or the node at a
step — folds the chain, so a reader who wants the trace out of the way does not
have to find the header first. A press on a row's own line still opens that
row's card and is the only thing that does. The rail is an overlay over the
strip that does this, and it is the overlay that gives the rail a hover of its
own: a node is the row's `::before`, so without an element there the row's
`:hover` follows the pointer across a node and promises the card. Pointing at
the rail brightens the spine and rings each node; pointing at a row's line
still tints the row, so the tint means one thing again. Below the fold
threshold the gutter is not claimed, because a run with no header has nothing
to fold and its node is only a row press. The cost: nothing on the rail is
labelled as a control — the header's grip is the only thing that says a chain
folds at all — and a reader who takes a node for the step's own control gets a
fold where they expected a card.

**The setting is the same fold, chosen in advance.** "Collapse the reasoning
chain" folds every run as it starts and keeps it folded while it streams; the
header's number ticks as each step lands and a small dot pulses between them, so
a reader who does not want to see reasoning still sees that reasoning is
happening. The rows and the stage are still built and still filled — the
preference decides what is shown, not what is recorded — so opening the chain
shows the same thinking and the same card a live one would have. Turning the
setting on or off reaches the chains already on screen, not only the next one.
The cost is that a folded chain says how much happened, not what: the detail is
one press away, and a reader who never presses it is trusting the reply.

## Tool cards

A tool call is two elements from one source: a **row** in the timeline and the
**detail** the row opens. The row is the one line a reader scans — the verb a
person calls the act (`Read`, `Search`, `Trash`), the subject (the file, the
query, the command) and, when the call has one, a status word. The audit name (`fs_read`) is **not on the
row**: with the verb and the subject already saying what the act is and what it
is about, the name was a third label for the same fact and it pushed every
subject to a different x. It stays on the element (`data-tool`) and in the
opened card's head — the detail is where the identifier the audit chain and the
manifest use belongs. A `browse` call, whose verb is a function of its
action, reads `Search`, `Open`, `Read`, `Screenshot` or `Eval`: with the name
gone, the verb is the only thing that can say which act it was.

**The row's right edge carries the status word, and only the word** —
`waiting for you`, `failed`, `timed out`, `cancelled`, `refused`,
`running · auto` — and nothing at all for a call that succeeded. The result's
size (`1.8 kB`) used to sit there. It was the one fact on the scan line nothing
acted on, and because the row's columns come from the run, the widest thing in
that column — a size, or a call saying `running · auto` — set the width for the
whole run and shortened every subject in it. The size is gone. The word is no
longer a column either: it sits at the end of its own row's line, in the same
cell as the subject, so it can only shorten the row that carries it, and a row
with no word gives the whole line to its subject. **The node on the rail is
the status** — accent while running, amber while a human is being asked, red on
failure, dim when refused, and a receded blue once it is done — and every one of
those is repeated as a word on the card, so the colour is never the only
carrier. A thinking row puts the word `thinking` in the verb gutter, in the same
column as the verbs, so the one row that is not a call still lines up with the
ones that are — and the verbs wear the accent while that label is dim, so a call
and a thought are told apart by colour as well as by word and node.

The card is the detail; the stage owns its chrome while it is live, and the
inline `.step-detail` box owns it when the card is history: verb, audit name
and subject at full size, then the arguments and the output. The body between the head and
the approve/deny row is the one scrollport, and a result that arrives while the
card is open follows the body's own tail (`growInner`) rather than the
transcript's — the stage's height does not change when it lands. Both row and
card read one state string from **one writer** (`setToolState`), and the
mutations still sit inside the `grow()` every frame handler uses, so a row
written after mount follows the transcript the way any other outline change
does.

**The arguments are named values, not a JSON blob.** `path /srv/eng/x.py` as a
definition list is faster to read than `{"path": "/srv/eng/x.py"}`, and an
argument the client cannot name still shows its own key rather than
disappearing. The field list is the whole of the arguments: the `raw arguments`
disclosure that used to sit under it only restated what the fields and the code
already showed, and the one thing it could show that the fields could not — an
array's contents — is either the code (a write's `content`) or arrives as the
diff when the call is approved.

**Each tool draws its own output.** `fs_list` is a listing, `fs_search` is hits
grouped by the file they are in, a write is its diff, `fs_image` is the picture,
and `browse` draws a page or a list of sites. A tool with no renderer falls
through to the generic view — a numbered file for `fs_read`, plain text
otherwise, in the error colour on a non-zero exit — and falling through is what
keeps an unexpected output (a summarised listing, a failed call) readable rather
than blank. A write's diff comes from the tool's own `structured` half, so it is
the change that happened rather than one re-derived in the browser.

**A `shell` call is drawn as the terminal it is.** Its command used to vanish:
the command is the call's code, so the argument fields dropped it, and a
one-line command was not a file either, leaving a blank card between the head
and the result. The card now prints the prompt the dispatch runs at — account,
`neuman` where a hostname belongs, and the branch's directory, shortened from
the left like the composer's — then the command, with a `>` continuation for
each further line. `neuman` is the appliance's name, not a claim about the
machine's hostname: the browser cannot know that, and a made-up host would be a
worse invention than the name the product already has. A block caret blinks on
the line where the output will land; it is decoration for the eye (the head's
state word says `running` in words) and `renderResult` removes it with the
first result, so a wait cannot outlive itself. The result is printed on the same
inset surface with no gutter or numbering — a terminal's output wraps at the
card's edge, which is the one thing a file view must not do — and a failed
command keeps the surface in the error colour rather than falling back to a
plain red `pre`.

**`fs_image` shows the image, fetched on demand.** Neither the WebSocket frame
nor the reopen projection carries the bytes: a screenshot is megabytes of
base64, and neither every frame nor every reload should pay for one. Both say a
picture exists — `has_image` on the frame and on the display projection's tool
message — and the card points an `<img>` at
`GET /api/branches/{id}/tools/{call_id}/image`, which reads it from the event
log. The route is scoped by `visible_to`, so another account's picture is a 404,
and the model's history still carries the bytes on its synthetic `user` turn,
because a provider accepts `image_url` nowhere else. **The picture takes the
card's remaining height.** The card is one fixed box (D62, D64), so the image is
bounded by the height the arguments and the caption leave rather than by a pixel
cap: the whole of it is on screen without scrolling the card. It is contained in
that space — a small picture is not blown up — and it never widens the
transcript. The cost is scale: a large screenshot is drawn smaller than its
pixels.

**A `web_fetch` response that is HTML is drawn as a page, not as markup.** The
markup used to land in the generic file view, which numbered every line and set
the tags in monospace, with the article itself nowhere readable. It is parsed
with `DOMParser` — an inert tree that is never attached to this page, so no
script runs and no resource loads — walked for its leaf block elements, and
re-emitted as the client's own paragraphs, headings and list items. **No URL
from inside the page becomes a link**; the only links are the call's own, and
`http(s)` only (D45). The extraction is bounded by a block and a character
budget, and the full response stays one click away under `raw HTML`, so the
bound is a view rather than a loss. A response that is not HTML — a plain-text
file, a JSON API — falls through to the text view as before.

**A URL a person might follow is a link.** The `url` field of the arguments and
the card's subject (for `web_fetch` and `browse`) open in a new tab with
`rel="noopener noreferrer"`. The timeline row's subject is deliberately *not* a
link: the row is itself the focus target, and a link inside a button is two
things to click.

**A successful `fs_read` renders as a file**: numbered lines in a dim gutter and
four token classes of highlighting, scrolling inside the card. A failure renders
as plain text in the error colour — a stack trace is a message to read, not a
file to browse.

**A read of a scratch file is titled with the call that wrote it.** Output that
outgrows a tool's preview is persisted to `scratch/<dispatch_id>.stdout.txt`
(D42), and the dispatch id is minted per dispatch — *not* the tool-call id — so
the name says nothing about what the model is reading. The result that wrote the
file carries the paths as `persisted` (D47); the client records each against the
call's own verb and subject, and a later `fs_read`/`fs_search` of the path draws
`stdout of Run “pytest -q”` instead of `6fddbbd2….stdout.txt`. An unknown path —
another session's scratch, a `git` checkout, a result from before the field —
falls back to the filename, which is what it showed before.

**The untrusted envelope is stripped for display.** `wrap_untrusted` fences tool
output so an injected "SYSTEM:" line cannot be read as the harness talking
(D23); that fence is addressed to the model and is noise to a person. Stripping
it here is safe because the server removes any occurrence from the output itself
before wrapping, so output cannot forge a marker to hide behind.

**The approve/deny row is hidden until the server says a human is being asked.**
It appears on `tool_approval_required` and is removed by `tool_decision`.
Drawing it on `tool_proposal` instead meant it appeared for calls nobody was
asked about: under `safe` a read-only call flashed buttons, and under `yolo`
they never went away, because that path emitted no decision at all (N89). The
schema says a proposal "must never be rendered as one", and buttons are exactly
that.

The state line names who decided — `running · you` or `running · auto` — rather
than printing the `consent` boolean, which rendered as `running · false` and
reads as the opposite of what it means.

## Canvas

One canvas per branch. A canvas call is a tool call like any other, so the
timeline gets a card with its title, revision, mode and an **Open canvas**
button; the document itself is never in the transcript. The card is the history
entry for that revision; opening an older card shows that revision in the
panel, so the transcript is the history.

**The canvas is a floating window; Show is the verb.** The transcript rows say
`Show · <title>` for `canvas action=show`; the surface stays the canvas. The
window and the composer share one translucent panel, edge, radius and elevation
token set, so the two elevated things in the window agree. It opens at a rest
position on the right (44% of the width, clamped 430–600px, 64px below the top)
and is pinned by default (D172, D173). Pinned, the window snaps into the right
margin with its right edge 24px from the viewport; its header does not drag and
its right-edge resize handles are hidden, while the left edge and top/bottom
still resize it. `body.canvas-open` reserves padding only for the canvas width
that does not fit the chat's existing right margin: the space between the
centred 88ch chat column and the window edge is spent first, and the padding is
twice the overflow while the column is at its measure because padding shifts a
centred column by half (the `#context` edge inset of 16px applies once the
column is narrower than its measure). Dragging a floating window near the right
edge shows a dock hint and pins it on release. Unpinning sets the lane to zero
and leaves a pure overlay whose resizing leaves the chat unchanged. The window
is fixed above the page; while floating the header drags it (kept wholly on
screen), every edge and corner resizes it (380×340 minimum), double-clicking
the header fits it to the viewport and restores it, and Escape or the one
minimize button (`−`, no close button) collapses it. A fitted window sets the
lane to zero because it deliberately covers the chat.

**The launcher is always present, with or without a canvas.** A quiet easel
chip (`#canvas-launcher`) sits in the composer footer's `#status-end` between
the context gauge and the tools chip, on every width and in the draft. It stays
visible while the window is open; pressing it opens an empty canvas if the
branch has no Show, and minimizes the open window the same way its minus button
does (D165, D170). A tint and the tooltip name the current Show; a dot marks a
revision that arrived while minimized. Pressing it with no canvas opens the
empty surface — just the easel mark and three example prompts that stage text
in the composer, with no explanatory heading, paragraph or footer copy — so the
canvas is a permanent part of the interface rather than a button that exists
only after the model uses it. The easel symbol (`#icon-easel`) is reused by the
launcher, the window mark and the empty state; the first drawing read as a
train and was redrawn as a framed picture on a tray and legs (D166).

**On a small window the same window is a sheet.** Eight pixels in from the
edges, 24px corners, over a scrim; minimize returns it to the same easel chip
in the composer footer. There is no side lane to reserve, so the sheet is
always a free-floating frame and the pin button is hidden (D172, D173). It is a
static glyph, not a live thumbnail, so a closed canvas runs no scripts and plays
no audio.

**The header is host chrome, outside the iframe.** It is the easel mark, the
document title when one is shown, icon buttons for Source and Reload, pin (wide
only) and minimize. There is no footer chrome or `Generated HTML` status line;
the header itself is the generated-content warning, and generated content cannot
cover the fact that it is generated. Source replaces the iframe with the
fetched HTML as `textContent`, which also stops the scripts; Reload reloads the
shell.

**The window remembers where it was and whether it was open.** One
`localStorage` key, `neuman.canvas.window.v1`, holds `{rect, open, dismissed,
pinned}` per browser — the same reason the rail's width lives there rather than
on the account (D53). `rect` is the reader's dragged/resized geometry, clamped
on read and clamped again when applied to a smaller window; `open` restores the
window on the draft and on the next session that opens; `dismissed` records
that the reader pressed minimize, which is what makes a later `present=true`
mark the launcher's dot instead of reopening over them; `pinned` defaults to
true for prefs saved before the pin existed. A model-requested `present=false`
minimizes without setting `dismissed`, so the next `present=true` may reopen.
The geometry is applied as inline pixels on wide windows only; below 900px the
stylesheet owns the sheet's inset, the pin is ignored and the stored rect and
pin are kept for the next wide window. A pinned rect is clamped to the right
margin; a dropped drag within 40px of the right edge pins it.

**The shell is fixed; the document is data.** The iframe loads a shell route
served by the client at the canvas URL. The parent fetches the HTML as JSON
from `/canvas-source` and posts it into the shell, which writes it with
`document.open/write/close`. This is deliberately not `srcdoc`: a `srcdoc`
frame inherits the chat page's `script-src 'self'`, so a canvas could never run
inline code. The shell's URL also gives a relative `assets/<name>` the one
meaning the asset route can check. The shell hands the parent one end of a
`MessageChannel`; the document and its error reports travel over that private
port, not window `postMessage`, so a generated script cannot forge an event.

**Static is the default, and static means no model scripts.** The shell's CSP
in static mode is `script-src 'nonce-<per-load>'`; only the shell's own script
has the nonce, so the model's inline scripts are blocked even though
`document.write` parses them. Interactive mode is
`script-src 'unsafe-inline' 'unsafe-eval'` and is the only mode that runs the
model's code. Both modes are `sandbox allow-scripts` **without
`allow-same-origin`**, repeated on the iframe; the origin is opaque, so the
document cannot read the chat page, its cookies, storage or token.

**Local media is declared.** The tool's `assets` list names up to eight local
files. The client serves one only when the shell token belongs to this
branch/call, the name is in the completed result's list, the branch ran on this
machine, and the resolved path passes the same `fs_read` surface check. Only
media types are served — no HTML, JavaScript or CSS — and the asset response is
itself sandboxed. The bytes stay on disk and out of the model's context; an
animation made by `python` or `ffmpeg` can be shown without base64. The canvas
can display any media file the model can already read; that is the same read
reach, given a renderer, and the source view names what it references. A branch
viewed on another computer shows a missing asset rather than that computer's
file at the same path.

**Errors come back as data.** The shell reports uncaught errors, rejected
promises, `console.error` and CSP-blocked resources to the parent. The panel
shows a note and a **Fix with Neuman** button that stages the quoted error in
the composer; it never sends by itself. A blocked `https://` image is reported
the same way, so a canvas that forgot it has no network does not fail silently.

**The model may ask, the user decides.** `present=true` asks the client to open
the window when the reader has not dismissed it with minimize. A reader's
minimize wins until they press the launcher; `present=false` minimizes an open
window without setting `dismissed`, and the launcher carries the dot. On a wide
window the first canvas auto-opens; on a small window the first canvas auto-opens
as the sheet and later updates badge the launcher instead of covering the
composer. When the window is already open, a revision loads into it in place.
A canvas call is one page per branch, not a gallery: the model can put sections
or tabs inside one document, and the transcript cards are the version history.

**Replay remembers the canvas before any card is opened.** Result bodies in a
replayed transcript are deferred until their card is opened, but the window
needs the canvas metadata earlier: the launcher names and badges it, and a
persisted open window has to reload it. `replay` therefore calls
`rememberCanvasResult` for a tool message carrying `canvas`, and
`canvasBranch` resolves through `renderView` rather than the log's dataset —
during replay the view is still in its holder, where the dataset still holds
the session id, not the branch id.

## Markdown

A reply and a chain of thought are both markdown, and the same renderer draws
both: paragraphs, headings, emphasis, lists, blockquotes, fenced code, links and
tables. **Nodes, never `innerHTML`.** Model output is untrusted (§3) and tool
output quoted inside it doubly so, so every piece of text becomes a text node:
a reply containing `<img onerror=…>` renders those characters rather than an
element. That is also why there is no markdown library — a dependency here would
be a parser with `innerHTML` inside it, in the one tier the design calls
untrusted, and the client is static files with no build step on purpose (N46).

**A table is a block.** The delimiter row is what distinguishes a table from a
paragraph that happens to contain a `|`; the header defines the columns, a short
row is padded and a long one's excess is ignored (the GFM rule), and alignment
comes from the delimiter row as a class rather than an inline style, because the
CSP permits no inline style attribute. The table sits in a wrapper that scrolls
sideways: the document never scrolls sideways (N132), so wide content scrolls
inside its own box, and a table is wide content.

**Fenced code is highlighted only when the fence names a language the small
highlighter knows.** The four token classes are the ones a file view has used
since it was written — comment, string, number, keyword — and a fence naming
`diff`, `text` or any language not on that list stays plain rather than being
confidently wrong: the highlighter is a regex over the common shapes of the
languages here, not a grammar. `HIGHLIGHT_LANGS` is the list of languages it can
speak, and a fence that names `python` gets the same colouring a `python` tool's
source gets.

**The thought is markdown in dim ink, not an italic block.** It renders through
the same path as a reply, which is what makes `**bold**`, lists and tables in a
chain of thought mean something; the trace keeps `--dim` so it stays a step
behind the answer, but it cannot be italic as a whole, because emphasis inside an
already-italic block has nothing left to say.

**A live thought arrives on a reading clock, not a rendering one** (D66).
Re-rendering the block once per animation frame is the right rate for a
crossfade and the wrong one for prose: sixty updates a second is more than the
eye can parse, so every token is a small disturbance instead of a phrase. The
body is fed in whole-word chunks, one every 200ms, and each chunk blooms in over
260ms; the scroll position is eased underneath it on the rendering clock, so the
content moves on one clock and the card's position on the other.

That is why the live path *appends* and never rebuilds. A renderer that clears
its container replays every animation on every update, so a bloom on a rebuilt
block is a card that shimmers instead of settling. So the live path appends,
and `settleThought` draws the finished thought once with `renderMarkdown` —
which is where a list or a table the live path showed as prose becomes the block
the model wrote, and where a fence gains its syntax colour. A fence is the one
block the append path has to carry itself: its prose form is backticks and
unformatted code, so a small line machine opens the same
`<pre class="md-code">` the settled card draws while the thought is still
arriving (N198). For prose nothing changes at settle, so the swap is not
visible. A reopened session fills the body the first time the row is opened, the
same way it defers every other history detail.

The card itself is read through three choices that only make sense together
with that clock: a 60ch measure, because a line running the card's full width is
a long return sweep on text that is moving; a fade at both edges, marking the
band where a line is both complete and current; and full ink on the paragraph
being written, so the live edge is legible without anything moving. The band is
paint only and waits for the body to overflow, so a short thought is not faded
for nothing.

## The account, a circle in the corner

A round avatar in the window's top-right corner carries the signed-in initials
and opens **Settings**. It replaced a gear glyph, and it is the one piece of
chrome that is not emitted by a region.

It used to open a two-item menu — Settings and Sign out — which put the thing
people came for behind two clicks for no gain. The chip opens the dialog
directly now, Sign out is the last item in the dialog's sidebar, and one
floating surface is gone (D51).

The gear was a *typed pictograph* while everything around it is drawn — the rail's
grip and the composer's icons are symbols from the shared icon set — and
U+2699 is a character whose weight, baseline and colour the appliance does not
decide: a font stack is free to substitute an emoji face for it, which is the
failure the composer's icons were moved to drawn glyphs to avoid. And it named
neither of the two things it led to. A gear is a picture of "settings"; what has
a name, a policy and a session to end is *the account*.

**That rule is written down in more than one comment and broken in several
places** — see "Glyphs" below. The gear was one instance of the general problem,
not the problem.

The circle is the one control with **no region to belong to**: nothing in the
transcript, the rail or the composer owns "who am I". Every other control moved
out of the header to the region it governs; this one has none, so it keeps a
corner, and the shape does the explaining — a circle carrying initials reads as
the signed-in person, where a rounded rectangle beside the name read as one more
button. The face shows initials rather than the name because the face has to stay
one size for every account; the whole name is in `title` and `aria-label` — and
spelled out in full inside the dialog, which is the one place it is actually
written.

## Settings, a centred modal

Eight sections — **Interface**, **Key bindings**, **Account**, **Sessions**,
**Model**, **Tools**, **Permissions**, **Usage** — chosen from a column of tabs
on the left, with the account's name above them and Sign out pinned below.

**It is not a corner card, and not a column.** It was both, in that order. A
resizable full-height column was more furniture than a reading needed; a 360px
card anchored under the chip was right while the content *was* one read-only
policy list. Several sections need a sidebar and a body, and a 640px dialog hung
off a corner control falls off a narrow window. So it is centred — by `inset: 0`
plus `margin: auto` rather than a translate, which would land a focused control
inside it on a half-pixel and blur it — and bounded with `min()` against the
viewport so it shrinks instead of overflowing.

It deliberately does **not** fill the window. This is opened mid-conversation,
and the transcript staying visible around it is how you keep your place.

**Bounded, so the body is the one scrollport.** The dialog is
`min(460px, calc(100vh - 64px))` tall, and a pane longer than that has to scroll
inside the body — the Model pane's two selects and the end of the Permissions
reading were both cut off instead. The body's `overflow-y: auto` was there and
never engaged:
the column it sits in is a grid item, and a grid item's automatic minimum is the
height of its content, so the column grew to the tallest pane and the dialog's
own `overflow: hidden` cut the end off. `min-height: 0` on that column is the
whole fix, and it is load-bearing rather than tidy — the same trap is one level
down, which is why the body carries it too. Every section opens at its own top,
because one scrollport serves all eight and a section left scrolled would hand
its offset to the next one.

**A scrim makes it modal rather than merely on top.** The generic click-away
loop below infers dismissal from "the press was not inside any listed card"; a
real element is better here on both counts — the press has a target instead of
being inferred, and the scrim blocks it from reaching what is underneath. Two
other handlers had to learn that, and both were real bugs: type-anywhere would
focus the composer *behind* the scrim, putting the caret somewhere invisible;
and the click-away loop would collapse the rail on the same press that dismissed
the dialog. Both return early while it is open — one press, one dismissal.

**Interface** holds the theme and the reasoning default. Both belong to the
*account*, not the browser: they are PATCHed to `/api/me/interface` and ride
back with the identity on every sign-in (D53). That is deliberately the opposite
of where the rail's width lives. That is `localStorage` because it describes
one browser and syncing it would let one tab change another's reading; neither clause is true of a theme, and the server has to be
able to write these for a future `customize-neuman` tool to exist at all. The
administration page has no picker of its own and applies the same theme from the
identity it signs in with.

The theme picker is a row of swatch buttons rather than a dropdown — a colour
scheme is a thing you look at, and a `<select>` hides every option but one behind
a click. Each swatch paints from the tokens of the theme it *names*: every
`:root[data-palette="…"]` block also matches `.swatch[data-palette="…"]`, so a
sample cannot drift from the scheme it samples. The change is applied
optimistically and reverted if the write fails, which is the one place in this
client that is right — a theme's whole purpose is to be seen immediately, and a
round trip before the colours move reads as a broken control.

The reasoning preference is a **mode, not a staging tweak**: the chain folds to
its counting header from the first step, rows and card with it, and the number
ticks as each step lands (see "A run folds to a line" above). Thinking and tool
calls are still built and still filled — a preference that suppressed them
would hide the fact that the model thought at all, and a history row still opens
when pressed.

**Sessions** holds one number: **Keep sessions active for** — how long a session
stays in the working set after it was last opened or had anything said in it
(D63). Its own section rather than a row in Interface, because it is about which
sessions are still around rather than about how the client looks, and because
the answer is a number with a unit rather than a switch. It belongs to the
*account* for the same reason the theme does: it says how this person works, so
it follows them to another machine — and it decides the same list there, because
the rail's membership is the core's. Locally it also decides how long this
window keeps a transcript and its socket warm, which is memory rather than the
list. The field writes on change rather than per keystroke, because half-typed
numbers are not settings; a cleared box returns to what is in force rather than
becoming 0,
which is a real value ("keep nothing") and not the absence of one. 0 is also the
one value the client acts on immediately rather than at the next sweep: the
window is the whole feature, so its smallest value has to close a session as the
reader leaves it.

**Model** holds the account's standing choices about the model itself: what it
is told, and which model and reasoning level a new conversation starts with. It
was called **Assistant**, which named the first of those and not the second —
the default model is what most people open the pane for, and the instructions
are the one place the account says how it wants the model to answer. Both halves
are the account's rather than the conversation's: a style preference is not
retyped per session, and the per-turn choice lives on the composer's status line.

The instructions are the middle prompt tier between the operator's text in the
administration page and a directory's `AGENTS.md` (D65). They are text, not a
control, so they are written on an explicit **Save** rather than on every
keystroke, and the button is disabled until the box differs from what is stored.
The counter beside it and `maxlength` on the box are the same 2,000 the server
refuses beyond; four places name that number and a test holds them together. The
pane is additive: the text becomes one more section of the system prompt and
cannot replace it, so it cannot drop the identity or the untrusted-output rule,
and it grants nothing.

The two selects are the default the next conversation begins from
(`/api/me/defaults`). Only a registered model is offered, and a model's
reasoning levels are its own declaration rather than a global list, because a
granted name with no catalog entry cannot run and a default that cannot run is a
conversation the composer has to correct.

**Permissions** is a reading, never a control. Tools are deliberately absent:
the composer's tool chip is where they are seen and chosen (D50), and the old
policy list rendered the same grant twice. What is left is reach in a user's
terms rather than policy's field names — where you can read and write, which
hosts `web_fetch` reaches, what bounds a turn — with the layer that granted each
value beside it, because "why can I do this" is the follow-up question. The one
policy field a user authors for themselves is `auto_accept`, and that is a chip
in the composer beside the decision it governs.

**Usage** is today only, from `GET /api/usage`. The cap resets daily, so a week
of totals would be a different question with a different denominator. Settled
and reserved are shown apart and never summed: a reservation is released when a
turn fails, so one combined figure would visibly fall back down and read as
broken accounting. An uncapped account gets no bar rather than one against
infinity.

### Dismissal, and saying so

Three things have to agree about every card a control opens, and they now read
from one list, `CARDS`, rather than from a copy each:

- **A press anywhere else closes it**, and a press on the control does not — the
  control already toggles, so closing on the way down would make the next press
  reopen what it just closed.
- **Escape closes it.** It used to close the Models window and nothing else, so
  the sessions list, Settings and both path choosers could be dismissed by
  clicking the transcript and by no key at all, which is the one dismissal a
  keyboard user has. Escape yields to the choosers, which own their own, and takes
  the row menu first, because that floats above everything.
- **`aria-expanded` says whether it is open**, on the control. It is written by a
  `MutationObserver` over the cards rather than at each place one is opened or
  hidden, because there are a dozen such places — both sign-in paths, every
  toggle, the click-away loop — and the attribute written at the call site is the
  one a card added later will not get. Settings is in the observer's list but
  deliberately **not** in `CARDS`: the chip toggles it, so the chip owns the
  disclosure, while its dismissal is the scrim's — that loop can only hide one
  element and would leave the scrim up, swallowing every click afterwards.

The rail is **not** in `CARDS`. It is driven by `rail-collapsed` rather than by
the `.hidden` class the cards use, so a press away or Escape puts it away through
`setRailCollapsed`, next to the rail, rather than through this list.

## The palette

**The setting is called Theme; a theme is a palette.** The picker says *theme*
because that is what a person chooses, and the stylesheet says *palette* because
that is what a theme is: a `:root[data-palette="…"]` block of semantic tokens.
The attribute, the API field and the column all keep the second word, which is
why this section does too. The tokens are `palette.css` — the one file both
documents load, and the only file allowed to carry a colour literal. `neuman.css`
is the chat window's layout and `admin.css` the administration page's (N158).

Every colour in either layout stylesheet comes from a semantic token, and a test
(`test_no_rule_in_the_stylesheet_carries_a_colour_literal`) fails the build if a
rule in `neuman.css` or `admin.css` carries a literal. That rule is the whole
system; the rest follows from it.

**Tokens say what a colour is for, not what it is.** `--surface-raised`,
`--ink-on-accent`, `--tint-bad`. The alternative is the base16 shape — 16 or 24
indexed slots that elements get assigned to — which exists because a terminal
has no semantics, only ANSI indices. It cannot express the thing that matters
here: contrast is a property of a *pair*, ink against a surface. Named roles let
one table of pairs check every palette at once; indices would make each new
theme re-derive which combinations are load-bearing, which in practice means not
checking them (D53).

**A theme sets the roots; everything else is derived.** Hovers, tracks, the
four tinted surfaces and the window-chrome washes are `color-mix` over those
roots. Adding a theme is filling in a form, not redesigning. Two derivation
controls carry the per-palette direction:

- `--lift` is the colour a surface moves *toward* to read as hovered: white on a
  dark palette, black on a light one. Flipping that one token reverses every
  hover in the file — there is no `@media` branch and no second set of rules.
- `--shadow` is the channel triplet a shadow is drawn in, as bare `R G B` so
  each use sets its own alpha. Pure black is right on dark and reads as dirt on
  white.

Two values constrain a derivation rather than describe a colour: `--tint` is how
much of a semantic hue a resting surface takes, and `--tint-hover` how much it
deepens under the pointer. Both are held where the hue stays legible as ink on
its own tint, and that ceiling is not the same in every scheme — gruvbox dark
reaches it at 8% and 11% where the original dark theme can afford 11% and 16%.

**What the literals used to cost.** This file had 35 hex literals in rules plus
11 hardcoded black shadows. `#22262e` appeared seventeen times as the hover
surface the palette had no name for; `#253048`, `#2a1d20`, `#2a2419` and
`#4a4030` were hand-mixed tints duplicating what `--wash`/`--edge` already
expressed declaratively. Every one was correct in the palette it was sampled
from and wrong in any other — invisibly, until someone switched theme.

**Seven themes.** Dark is the default. Light is not an inversion: the hues come
down in lightness to stay legible on white, and the surface *order* is preserved
rather than flipped, because the order states depth rather than brightness. Nord
is a mapping rather than a reproduction — its published `nord11` red measures
3.05:1 on `nord0`, and `--bad` carries error messages, so the red and magenta
are lightened and the surfaces sit a step below the official Polar Night.
Everforest and Gruvbox are mappings for the same reason. Everforest is the
**hard** background variant in both modes; its light `fg` measures 5.40:1 on its
own bg0 and its light accents between 1.9 and 3.3:1 on the card, so those inks
are darkened while the hues are kept. Gruvbox's bright red measures 3.37:1 on
dark1 and its bright blue 4.31:1, so both are lightened; its light yellow and
green measure 3.4:1 and 4.3:1 on the card and are darkened. An unreadable error
message is a bug, not a theme.

**Contrast is asserted, not eyeballed.** `test_every_palette_is_legible` resolves
each token (following `var()` and `color-mix`) and checks the full table of
ink/surface pairs per palette at WCAG AA: 7:1 for prose, 4.5:1 for other text,
low floors for borders and inert dots, which must be *visible* rather than
readable. A pair that
the stylesheet does not actually render is deliberately not constrained — the
cost of an invented constraint is a palette distorted to satisfy it. If the
resolver meets a form it cannot evaluate it fails loudly rather than skipping,
because a test that silently checks less is worse than no test.

**Adding a theme** means five places, and a test asserts they agree:
`:root[data-palette="…"]` in `palette.css` (plus naming `.swatch[…]` in the same
selector, so the picker's sample comes free), `PALETTES` in the client, a button
in the settings markup, `PALETTES` on `AccountStore`, and the CHECK constraint in
a migration. A theme added to four of the five is a button that 400s, or a theme
nobody can reach.

## Glyphs

This client has a rule, stated in more than one comment: **an icon is drawn, not
typed.** The composer's icons, the rail's fold grip and every other glyph are
symbols from the shared icon set, and the reason given is that a typed character
renders at a different weight, baseline and colour in every font the appliance
might fall back to — and on some platforms arrives in full colour whatever the
theme. (The header's CSS-bars hamburger was once the other example; the header is
gone and the rail's grip is a symbol.)

**One sprite, semantic names (D166).** The `<svg class="icon-sprite">` at the
top of `index.html` holds every 24×24 `<symbol id="icon-…">`; `.icon` in
`neuman.css` paints the stroke in `currentColor` and each slot sets the size. A
solid glyph sets `fill="currentColor" stroke="none"` inside its symbol.
`icons.js` is the only JS that builds an SVG: `icon(name, className)` returns the
`<use>` box for a semantic name, and `EXTENSION_ICONS` maps extension fallback
ids onto symbols. Replacing the sprite with another set that keeps the names and
the grid swaps the whole UI — a product/brand decision, not a per-person
preference like a palette, because a different drawing weight has to be tuned
for the 13–16px slots. The brand mark (`favicon.svg`, the glider) and third-party
marks in `logos/` are separate assets and are not part of the swappable set. A
test holds the contract: unique symbols on the 24 grid, every reference resolved,
and no raw icon path outside the sprite.

Two of the characters those comments name are **no longer in the code at all**:
the paperclip was replaced by a plus, for a reason that was never about rendering
("a picture of a physical act nobody performs"), and Stop became a drawn rect. Both
now survive only as prose, in `index.html` and in this README, which is how the
rule stopped being enforced — the examples that justified it had gone, so nothing
pointed at what it forbade.

Five typed pictographs are live, in four places:

| Where | Character | What it is |
|---|---|---|
| the attachment chip, `#settings-close` | `U+2715` | removing an attachment, closing Settings |
| the session row's `.more` | `U+22EE` | the row's action menu |
| `paintCrumbs` | `U+2039`, `U+203A` | back and forward in the chooser's crumb bar |
| `paintCrumbs` | `U+21B0` | step out of a directory |

The table names the function or element rather than a line number, because the
line numbers it used to carry had drifted twice — a reference that points at the
wrong line is worse than one that names the function it lives in.

The folder was the one that mattered. `#cwd-pick` in the composer uses the shared
`icon-folder` symbol, and the chooser rows used to carry the same thing as a
pictograph a few hundred pixels away in the same view. Both use the symbol now,
and the row's check is the same `icon-check` symbol as the current mark on every
popover row.

What is *not* established here is how any of the five actually render on the
appliance's font stack. That has not been measured, and the case for changing them
is consistency with the rule rather than a screenshot of them misbehaving. The fix
is small: each becomes a symbol in the sprite, as the chooser's folder and check
now are.

## The popovers

Nine surfaces open from the status line and the composer: approval, reasoning,
machine, branch, context, tools, running commands, models, and the
working-directory chooser. They are one object with nine bodies. The attachment
chooser is the same widget as the working-directory chooser and wears the same
shell, though it opens from the plus rather than a chip.

**The shell is one rule.** All nine take `--panel`, a 1px `--line` border, a 12px
radius and the same shadow. A header band carries the title and a right-aligned
reading; the body is 7px of padding around rows. The shell lives in one grouped
selector, so a menu that needs a different frame has to say so explicitly.

**A row is the same shape.** The leading 16px mark slot holds a dot, a meter or
nothing; the label takes the slack; a trailing reading is mono and dim; the last
14px column is a check that is present but transparent until the row is current.
The current row is a faint accent wash, accent ink and the check. Hover is a
lifted panel, not a change of ink. The check is reserved in every row, so
becoming current does not move the name. The running-commands row is the
exception, and says so in its rules: a command is not a choice, so it takes no
hover wash, and the last column is the Stop.

**Captions divide groups** — 10px uppercase with a hairline. They label Local and
Cloud in the model inventory, Packages and Built in in the tools list, and the
Last model call / Today halves of the context panel. The chooser's three panel
heads use the same shape.

**There is no footer row.** The caveats that used to sit under a menu are either
in the row that needs them (a mode above the ceiling says `not permitted`) or in
the figure itself (`~$0.0142+` marks an estimate and a floor). The working
directory keeps its commit control in the crumb bar, where the target has a name;
it has no separate bottom row.

The cost: the nine share a scroll behaviour and a row height whether or not a
particular list wants them, and a surface that needs a different header now has
to override the shared rule instead of owning its own.

## The approval picker

A **chip in the composer's footer** — a coloured dot and the mode name — opening
a menu of three stacked buttons, least to most permissive: red `never`, amber
`safe`, green `yolo`. Colours
*beside* the mode names, not instead of them: the colour is the faster read, but
those three words are what the audit chain, `neuman-admin policy show` and the
policy view all say, so dropping them would make all three unsearchable from the
UI. The dot reads as "how much runs without asking" rather than as good/bad —
`never` stops everything, `yolo` stops almost nothing.

It lived in Settings, which became two clicks away when the gear turned into the
account chip. That left the one setting about a person's own attention as the
hardest thing in the UI to find, and invisible at the moment it matters: you
want to know you are on `never` *before* sending, not when the first card
appears. The footer is where the decisions are made.

**Not in the Models card**, though that was the first instinct. That card is
operator-only (`#gpu-toggle` is hidden unless `is_operator`), and approval is a
per-user preference — `PUT /api/policy/auto-accept` needs only an authenticated
session. Moving it there would have removed the control for every non-operator.

One renderer paints both the chip and the menu, so the mode on screen and the
mode in the list cannot disagree. Picking one closes the menu before the request
rather than after: `loadPolicy` repaints the choices inside it, and a menu that
redraws under the pointer invites a second click on a button that has moved.

This is the one policy field a user may author for themselves, and what makes
that safe is `auto_accept_max` — the operator's ceiling. A mode above it is
drawn *disabled* rather than hidden, so the limit is visible rather than
mysterious, and the server refuses it independently: the picker is a
convenience, not the check. The row's own trailing note says `not permitted`;
there is no caption under the list to say the same thing twice.

`PUT /api/policy/auto-accept` goes through `decision.policy.ops` like every
other policy mutation, so it is validated, audited and generation-bumped by the
same code — a user lowering their own guardrail is exactly the sort of decision
the chain exists to record.

**It is not in the Models window**, which is worth stating because the two look
like neighbours: both are "how the agent behaves". It was proposed for the top
of that card and three things rule it out, the first two structural rather than
aesthetic.

- The Models card is **operator-only** — `#gpu-toggle` is hidden for everyone
  else, because GPU capacity and the model inventory are appliance topology —
  while `auto_accept` is the one policy field a *user* authors for themselves.
  Routing it through an operator is what made the appliance tiring in a way policy
  did not require, so putting the control behind an operator-only surface would
  undo that for every ordinary account.
- The card is **polled and rebuilt**. `watchGpu` reads `/api/models/state` every
  five seconds while it is open, and `renderModelPanel` clears its body on each
  read. A preference drawn inside it would be destroyed and redrawn under the
  pointer, and the only thing that could put it back is `loadPolicy` — two places
  deciding one control, which is the disagreement D32 exists to remove.
- The card answers a **per-model** question. Reasoning level is in it because a
  level is declared by the model that is being chosen; `auto_accept` belongs to
  the account and is capped by the account's policy, so no row of that list could
  own it.

## The context bar

Below the composer, in the status line: a small fill bar showing how close the
model's context is to being summarized. `history_tokens` from the `usage`
frame, over the compaction point — not the model's window (N119, N120). History,
not `prompt_tokens`, because the compaction point is a history budget: the
provider's input count also includes the system prompt and tool schemas, which
on a 16k local model is a quarter of the window. Rows written before the field
existed fall back to `prompt_tokens`, which is what the old bar drew (D146).

**The gauge is a control, not a caption.** It is a pressable mark the size of
the chips beside it, and the press opens the reading it stands for: the counts,
the window, the point compaction fires, and what today has cost. Two things put
it there. A `$0.0142` caption above an 80px bar had to carry a scope it could
not state — "this branch, today, UTC" — and its first shape
(`↑92k ↓2.4k · $0.0142`) was wider than the gauge it captioned. And the figures
worth showing grew: the window, the compaction point, what is left of it, the
last call's split, the branch's day, the session's day. None of that fits above
a bar; all of it fits behind one.

**The panel has two sections, because there are two questions.** *Context* is
  how much room is left — "17,880 tokens until summarizing", "12,431 of
  30,311", the model's window when it is a different number, and the last call's
  input, cached input, output and reasoning counts. *Today* is what it cost:
  this branch's own spend since 00:00 UTC,
and the session's when the two differ — a fork, or two branches that both ran
today. The gauge and the panel are drawn from one function (`contextReading`),
so the fill and the figures cannot describe different numbers.

The remaining figure is a reading, not a headline: it is set at the size of the
facts under it, because the bar is what answers "how full", and a 21px
remainder made the smallest number in the panel the loudest thing in it.

**Open on open.** A `usage` frame is only spoken while a turn runs, so the
branch payload carries `last_usage` — the last `response_final` row's counts,
measured history, window and compaction point — and the gauge is there when a
conversation is opened rather than only after its next message. The spend rides with it as
`cost_today` (D37).

It is deliberately small, and it is diagnostic rather than decorative. Two
sessions ended mid-task on a context the server had no number for — the manager
trimmed history against a default six times the real window, so compaction
never fired and the provider ended the turn (N86). A count with no denominator
could not have shown that coming: 12,000 tokens is comfortable on one model and
fatal on another.

**No window, no gauge.** When the operator never recorded a context size the
frame omits it and the gauge stays hidden, rather than drawing against a guessed
ceiling — which is the same mistake in a more reassuring form. Two thresholds
(70%, 90%) rather than a gradient, because "fine", "filling" and "about to
summarize" are the states worth telling apart.

The figure describes the turn that just finished, not the one being typed: it
is the provider's own count for the last request less the measured fixed
prompt, which is the real history number rather than an estimate. The raw
`prompt_tokens`, cached-input subset and output count stay in the panel's
detail.

**What the branch has spent today** is the panel's second section, when the
model has rates. The server sums the price each step recorded — `response_final`
rows and compaction rows, since 00:00 UTC — and sends it as `cost_today` on the
`usage` frame and on the branch in the session payload. It is the branch's own
spend: a fork inherits the transcript and not the bill, so its copied prefix
contributes nothing (D37). A `~` prefix means part of the figure was computed
from the operator's declared rates rather than billed by the provider —
OpenRouter reports what it charged and is shown exactly, DeepSeek reports none
and is priced from its cache-hit/miss split. A `+` means a floor: some of
today's steps could not be priced. A local model with no rates shows `unpriced`
rather than `$0.00`, because "free" and "not priced" are different claims and
the zero is the one that gets believed. Sub-cent totals keep four decimals for the same reason.

## The protocol

One `case` per message type in `contracts/schemas/ws.schema.json`. The client
sends `message`, `steer`, `approval`, `interrupt`; the server sends `token`,
`reasoning`, `user_message`, `tool_proposal`, `tool_decision`, `tool_result`,
`tool_approval_required`, `usage`, `waiting`, `truncated`, `compacted`, `error`,
`done`.

The `usage` frame carries `context_tokens` alongside the counts when the
resolved model's window is known, and `compacts_above` — where summarising
begins. `history_tokens` is the numerator the bar measures: the provider's
input count less the system prompt and tool schemas, in the same units as
`compacts_above`. The `usage` object keeps the provider's `prompt_tokens`,
`completion_tokens` and `total_tokens`, with `prompt_tokens_details.cached_tokens`
and `completion_tokens_details.reasoning_tokens` filled in from whichever
dialect the endpoint used. It carries `cost_today` when anything of the branch
could be priced, and omits it otherwise. Every one of these is optional, and
absent means unknown rather than zero.

Two choices worth knowing:

- **An unknown type is rendered, not dropped.** A client that silently ignores
  what it does not understand hides a protocol change behind a blank screen.
- **User messages are drawn from the server's echo.** The server echoes every
  one, so drawing on send as well doubles each line — which the first version
  of this file did. The one exception is a steering message, which is shown
  immediately as a *queued* row above the composer, outside the transcript: the
  core has not logged it yet, and the row says so until the echo arrives (D127).
  The echo carries the `client_id` the window minted, so the row is removed
  exactly; a core that does not echo ids is matched on content.

The same input box steers mid-turn and sends between turns (D12: the WebSocket
posts into the session inbox and the harness drains it). One box for both is
the point — an agent you can correct while it works does not need stopping. A
steer is applied at the step boundary: after the tool calls of the card it was
typed under, before the next request. If the model has already stopped, the turn
takes one more step; at the step cap the message is logged before `done` rather
than falling into the next turn (D127).

## The composer

**One drawn surface, not a row of widgets.** The border, the fill and the focus
ring belong to `#composer`; the textarea inside is transparent and borderless
and the buttons have no box of their own. `:focus-within` is what moves the ring
— the textarea has the focus, the field shows it, which is what anyone looking
at it believes is happening anyway.

The icons are **symbols from the shared icon sprite** (D166), for the reason
every icon here is drawn rather than typed: 📎 and ⏹ render at a different
weight, baseline and colour on every platform, and one of them arrives in full
colour whatever the theme. `currentColor` then lets one icon carry each button's
state — dim at rest, the attach hue, red while stopping — with no second asset.

Attach is a **plus**, not a paperclip: it means "add something to this message",
and the clip was a picture of a physical act nobody performs. It keeps the warm
hue that maps it to the menu it opens (see the window-hue system below) but
loses its border, because a bordered chip inside the field is the boxed-widget
look this layout exists to remove.

The Steer label moved from the glyph to the *name*, and it was a latent bug:
`setBusy` used to write `textContent = "Steer"` on Send. With an icon inside, that
deletes the icon and leaves a bare word. The arrow is right for both acts anyway
— sending and steering are one gesture into one inbox — so the `title` and
`aria-label` change and the glyph does not.

**A steer is queued where you can see it.** The gap between pressing Enter and
the core logging the message is a whole step — seconds normally, minutes while a
tool runs or an approval waits. The message therefore appears immediately in
`#queued`, above the composer and outside `#log`: dim ink and a dashed edge. It
is not a transcript row, because the transcript is what the core has; a row in
it the core had not written would be the one place the window's guess and the
record looked alike (D127). When the echo arrives the strip row disappears and
the real bubble is drawn at the transcript's foot — the move from queued to
applied is the strip losing a row and the conversation gaining one, not a
restyle.

The strip survives a turn that ends without an echo: a steer accepted in the
last few awaits before `done` waits in the branch's inbox and joins the next
turn, and the row stays until it does. The cost: there is no way to take a
queued steer back yet. The core has no per-message identity in the inbox to
address, which is the next change, not this one.

Send dims (`.ready`) until there is something to send. The word used to carry
that by changing; a lone arrow at full contrast over an empty box invites a
click that does nothing.

The **plus** is the only control on the field. The working directory moved to
the status line: it is a chip beside the machine and branch chips, always
present — the folder icon alone when nothing is set, the icon and a 20-character
path when one is — and it opens the chooser from there. Its folder glyph, not
the field, wears the accent once a directory is set, so a resting composer has
one accent (Send) rather than two. Clearing the directory is the circled ✕ in
the chooser's crumb row: see **The working directory** below.

## Typing goes to the composer

**The box is not a thing to be clicked into.** While the window has focus it is
where typing goes, the way a terminal's prompt is: click and highlight the
transcript, scroll it, open a tool card's disclosure, and the next sentence still
starts where you left off. Every one of those gestures moves focus off the field,
and every one of them used to cost a second click before anyone could keep
writing.

The keystroke is **not consumed**. The listener moves focus to the textarea and
lets the browser's own default action land the character there, at whatever caret
the box was last left at. Appending it by hand would be a second text editor
living beside the real one, and it is the version that drops a key, an IME
composition, or a paste.

The whole of the feature is therefore its exclusions, because a listener that
claims a key from the wrong place is worse than none:

- **A field that takes text keeps its keystrokes** — the composer itself, a
  rename box, a chooser's filter, the login form. `takesText` names that set once,
  because `chooserKeydown` asks the same question about the same elements and two
  copies are how they come to disagree.
- **A modifier makes it a command**, not a character, so `Ctrl`, `Cmd` and `Alt`
  keystrokes are left to the browser — with one exception. **`Cmd`/`Ctrl+V` is
  input, not an act on the page.** Someone who has clicked into the transcript and
  pastes means "put this in the message", the same as typing it, and a paste that
  vanished because focus had moved would be the feature failing exactly where it is
  most wanted. Every other modified keystroke has a meaning the page does not own.
- **An IME mid-composition is left to the IME** (`isComposing`, `keyCode` 229);
  moving focus would strand the text being composed.
- **Space over something that activates** — a menu button, a disclosure's
  summary, a list row — still means "press this". It is the one printable key with
  a default action on a control, and no letter competes with that meaning. Enter,
  the arrows, Tab and Escape are not characters and already mean something where
  they land, so they are left by shape rather than by name.
- **An open chooser owns its keyboard.** It already turns printable keys into its
  own filter; jumping to the composer under it would be two things on screen
  answering one key.
- **A hidden composer takes nothing.** That is the login surface, where the box is
  not on screen and a character would land nowhere a person could see.

`Backspace` and `Delete` come along. They are edits rather than typing, but they
are the edits someone reaches for first, and the same trip back to the box should
carry them.

**Up and Down walk the user's own messages.** Up from the box brings the last
user message to the top of the transcript, further Ups walk back, Down walks
forward, and Down past the newest returns to the tail — the other end of the axis
the `jump-live` arrow is on. Only the first Up is gated — caret at offset 0,
nothing selected — so a multi-line draft keeps its own caret movement; once the
cursor is active the arrows belong to it, the textarea is neither read nor
written, and the draft survives the trip. Down from the draft is left alone,
because there is nothing newer than the draft to walk to. Clearing `followTail`
is what keeps a streaming reply from dragging the reader back to the bottom
mid-review, a `current` ring marks the message the cursor is on, and an edit, a
blur, or Escape ends the review — Escape returning to the tail.

## Keyboard shortcuts

Every surface in the status line and the account corner has a chord, and the
chords are one registry (`SHORTCUTS` in `neuman.js`). The same list feeds the
dispatcher, the tooltip painter and the Settings › **Key bindings** pane, so an
action cannot be half-added: a shortcut with no tooltip, or a pane row that
records a chord nothing runs, is the drift the single list removes (D126).

The defaults are mnemonic — approval `Alt+A`, reasoning `Alt+R`, models `Alt+M`,
machine `Alt+H` (host, because M is the model), branches `Alt+B`, working
directory `Alt+W`, tools `Alt+T`, context `Alt+G`, running commands `Alt+J`,
sessions `Alt+S`, settings `Alt+,`. **Models is two shapes:** an operator's chip
opens the models card, while everyone else's `<select>` gets focus and its
native picker where the browser offers one. **Sessions** opens the rail and puts
the caret in its filter; pressing the chord again folds it. A chip that is
hidden in this session — one branch, no jobs, no reasoning levels, fewer than
two tools, no context reading — has nothing to open, and its chord does nothing.

**A chord is a modifier plus one printable key.** A bare key is refused because
the composer takes typing from anywhere in the window, and Escape, Tab, Enter,
the arrows, Space and Backspace/Delete are refused because they already mean
something where they land. The browser's editing chords (`Ctrl/Cmd+C/V/X/A/Z`)
are reserved too: `Cmd/Ctrl+V` is input, not an act on the page. The cost: no
`?` help binding, no function keys, one chord per action rather than a sequence.
A chord with Ctrl, Alt or Cmd is matched on `event.code` rather than
`event.key`, because macOS composes Option+letter into a character — `Option+A`
arrives as `å` — and Ctrl+letter can arrive as a control character. The base key
is the keycap, not the character the layout produces under the modifier.

**The chord is in the hover text.** `setHint` writes
`Approval level (Alt+A) — safe: ask before writes` into the `title` the control
already had and keeps the state detail on the element, so a keymap change can
repaint every tooltip without re-running the painters. The same chord goes into
`aria-keyshortcuts` (with `Control` spelled out, as the attribute requires); the
native tooltip is a pointer's affordance, and this is the keyboard's. The
Settings pane records a new chord from the next keydown, refuses a duplicate and
names the action already holding it, and writes only the overrides through
`PATCH /api/me/interface`. Settings is modal, so the shortcuts pause inside it
except the one that closes it, and the pane says so.

The defaults assume Chromium, the browser Neuman opens. Firefox reserves
Alt+letter for its own menu bar, so a default can be eaten there; the editor is
the way out, and the map follows the account rather than the browser (D53,
D126).

**An open chooser takes the arrows and Enter.** A chord opens its card with
focus on the row in force — the current approval mode, reasoning level, model,
machine, branch or command — and Up/Down (Home/End too) walk the rows; Enter
activates the focused row and Escape closes it back to the chip. A pointer-opened
card parks focus on its current row on the first arrow. Approval, reasoning,
model, machine, branch, running-command and tool rows share this; the working-
directory and attachment choosers keep their own keyboard (D123), and a toolkit
tile keeps its arrows for reordering the grid (D169). Built-in tool checkboxes
take Enter as well as Space. There is no footer telling the reader which keys do
this: the focus ring moving down the rows is the affordance (D122, D175).

## The choosers

The working-directory and attachment menus share one implementation. **The
roots are the role's master list, filtered by the machine the branch (or the
draft) names.** Each granted root is probed with the listing the chooser already
dispatches, and only a root that answers is offered; a path that is not on that
computer is dropped silently, because a second list of what is not here is noise
and the path is not a choice. The panel header says `granted on <machine>`, so
the list never reads as this computer's when it is another's. A machine that is
not connected cannot be checked and says so rather than guessing. `openChooser`
waits for a policy read for the branch's machine if the one in hand is for a
previous computer, and a generation token in `loadPolicy` stops a stale read
from installing its roots (D118).

Neither picker opens the OS file dialog, and that is **not** a UI choice
(gotchas N57). A browser never hands a page an absolute path — `<input
type="file">` gives bytes and a bare filename — while an attachment here is a
**path** and a working directory *is* an absolute path the server stores. An
upload would also have nowhere to land: the server runs as `neuman` and cannot
write into a `0700` home, and no tool accepts bytes. The chooser produces real
paths because the listing is a dispatch to the client, which runs as the user on
their own machine.

Each chooser is a **type-ahead field over three panels**. The middle panel is the
directory you are looking at, the left is where it sits, the right is the
contents of the row you have selected there. The panels are the answer to the
complaint the old single list earned: entering a folder was a 22×18 chevron at
the far right of a 750px row, and pressing the row's *name* committed it as the
working directory and closed the menu instead. Two menus that looked alike also
behaved oppositely — the attachment chooser's folder rows opened on a press
while the directory chooser's committed — because each had grown its own answer
to "what does a click mean here".

**A press opens; the chip on the row you are on takes.** A press on a folder
makes it the centre panel — the thing a file manager's single click has always
done — and the small `use` chip where the old chevron sat is the one control that
*takes* a row, as the working directory. It is drawn only for the row the pointer
is over or the keyboard has selected: a `use` button on every line competes with
the press that already opens the folder, and the reason to take a row is exactly
the moment you are looking at it. The space is reserved whether or not it is
visible, so revealing it cannot reflow the name beside it (N53's trade, again).
In the attachment menu the same slot reads `attach` on a file and holds a blank
spacer on a folder, because a folder is not something a session can attach —
and the spacer keeps one right edge across a listing of both kinds. Enter takes
the highlighted row, and so does the button in the crumb bar, whose label names
its target: `use this folder` for the directory the crumb names, `use contracts`
for the row highlighted beside it.

**The card is one height.** It used to be `max-height`, so it grew and shrank
with whichever panel held the most rows: a folder of two entries next to a
preview of a ten-entry one dragged the whole box — and the path you were reading
— up and down under the pointer. The height is fixed at `min(420px,
--headroom-cap)`, where the cap is the room above the control that opened the
chooser, at every depth and every selection, and each panel scrolls its own rows
inside it. The 420px maximum is the taste limit; the `38vh` term is gone because
the card is no longer anchored to the composer's top edge. The cost is empty
space in a short directory, which is much cheaper than a window that moves while
you aim at it.

**Each chooser opens from its own control.** The working-directory chooser's
bottom edge is the status chip's top; the attachment chooser's is the plus's.
The chip menus do the same: `placeAbove` measures the opener and writes the
card's bottom edge, and publishes `--anchor-headroom`, the room above that
control, which the stylesheet turns into the card's cap. The two choosers keep
the composer's full measure; a chip menu takes the edge of its chip with room —
left for approval, reasoning, machine, branch and the models card, right for the
context gauge and the tools chip. The `bottom: 100%` in each rule is only the
fallback for the frame before the measurement. The cost: every card now sits
lower than it did, so it covers more of the message box than it used to; the
chip it opened from stays visible below it.

**The pointer is what previews.** With a press committed to opening, something
else has to fill the right-hand panel or the third column is decoration for mouse
users. Pointing at a row is the only gesture left that can mean "tell me about
this without doing anything", so it does: a row rested on for 200ms becomes the
selection, its contents appear on the right, and the crumb button starts naming
it. Movement arms the timer and *rest* is what fires it, so sweeping across a
directory dispatches nothing; `mousemove` rather than `mouseover`, so a listing
that appears under a still pointer does not select itself and spend a listing
nobody asked for. The keyboard drives the same selection, and `selectRow` brings
it into view — the panel scrolls and the keyboard does not, so arrowing past the
panel's height used to walk the highlight out of sight.

**Up is not back.** `↰` steps out of a directory; it cannot return to the sibling
you were just in. So the head of the path carries the pair every navigator has —
back and forward, per open menu, with Alt+Left and Alt+Right for the keyboard. A
step taken *through* the history is not recorded, or Back would push the place it
just left and Forward would never become available.

**At a granted root, the left panel shows the roots.** A root has no parent in
policy, so the panel above it used to go blank at exactly the depth a first visit
starts. The level above a root is the other granted directories, which is also
what `↰` returns to.

**The caret owns an arrow only where it can move it.** Right is the menu's at
the end of the text: the filter selects its top match as it is typed, so Right
opens the row the typing has already picked, and three letters plus Right walks
into that folder without a Down in between (D123). Inside the text Right moves
the caret, and a selected range still collapses under it. **Left is not offered
the same door** — climbing drops the filter, and a Left pressed past the head of
a word is an accident, not a request to leave — so Left belongs to the caret for
as long as there is text in the field, and climbs when it is empty. Down moves the
focus out of the field and onto the list, which is what lets the arrows walk a
narrowed list and then step out of it with the filter still typed; a key typed
from there is routed back into the field. The cost: Right no longer always means
"move the caret" inside the field — where it had nothing to move, it now goes
somewhere.

**Every panel is a place to go.** The right panel's rows are pressable like the
left's — a press makes that row the centre panel, with the folder you were
previewing becoming the context on the left. It had been inert: a preview you
could read but not act on, and the only rows in the menu that did nothing when
pressed.

**It costs one listing per new directory.** That is the whole reason this shape
was affordable. A listing is a dispatch to the acting user's client, not a local
read (`/api/browse` → `fs_list`, and the same reason again as N57), so three
panels could have meant three dispatches per step. They do not, because the new
centre is always the panel that was already on screen: stepping into a row
listed on the right costs nothing, and stepping back out costs nothing, because
the parent was the centre a moment ago. `listDirectory` keeps one map per open
menu and one request in flight per path, and the roots level costs nothing at all
because policy named it. The previews are the only new request a visit can add:
the pointer's waits for a 200ms rest and the keyboard's for 90ms, and a directory
listed once is never fetched again while that menu is open. The cache is dropped
when the menu opens: a directory created a moment ago has to appear next time,
and a picker that lies about the disk is worse than one that re-lists.

**The motion is one transform.** The centre panel arrives from the side you came
from — 12px and a fade, 140ms, `transform` and `opacity` only, and nothing at all
under `prefers-reduced-motion`. The panels do not rotate and the surface does not
blur: `backdrop-filter` over a live transcript re-blurs on every frame of the
glide, and `rotateY` foreshortens the column you are stepping back into by about
a tenth, which is exactly enough to truncate the name you are trying to read.
The sides recede through opacity and a 0.94 scale. The scale is the depth —
the centre panel stays full size and the two behind it pull back toward their
inner edges — and the opacity dims what is behind the front of the stack.

- The field replaces an invisible filter. Printable keys were already captured
  and matched against rows, with nothing on screen showing what had been typed —
  the list just got shorter and Backspace was the only way to find out why.
- It takes a **whole path**. `/srv/eng/docs` and Enter goes straight there,
  instead of a click per level, which is what makes a deep tree bearable. In the
  file chooser a trailing slash navigates and anything else attaches.
- A typed path filters on its **last segment**. Matching whole rows against the
  full string would empty the list at the first slash — the one keystroke that
  proves the person knows exactly where they are going. The first survivor
  becomes the selection as you type, so three letters and Enter is a complete
  act, and so is three letters and Right when the folder is what you wanted:
  the right panel shows what the selection is before either takes it.
- Nothing is validated client-side. A typed path goes where a clicked row goes:
  `/api/browse`, or the PATCH route where `within_reach` lives. A guess about
  reach here would be a second opinion about policy.

The field is a **sibling** of the panels, not inside them. The panels clear with
`innerHTML = ""` on every navigation, so a field in that subtree would be
destroyed mid-keystroke — losing focus, the caret, and the text, on the very
keystroke that caused the navigation. For the same reason each panel's rows
scroll and the menu does not: a filter that scrolls off the top of the list it
filters is worse than none.

The field also **keeps the caret**, and the selection is drawn rather than
focused. Rows no longer take focus, so a press cannot leave the keyboard pointed
at nothing, and typing after a press still lands in the filter — which is what
used to need a document-level handler to route the keystroke back. `aria-selected`
marks the row the button would take, which is what a listbox means by it; it used
to mark "the directory currently in force", which was a different fact wearing
the same attribute. The crumb's path is wrapped in `<bdi dir="ltr">`:
`direction: rtl` is what clips a long path's head rather than its tail, but on a
path that fits the bidi algorithm moved the leading slash to the far end, so the
crumb read `home/alice/projects/` (N153).

## The draft

Signing in lands on a **draft**, not a session: a heading with the message box
directly under it, centred, and no row on the server. `sessionId === null` is
that state. The first message is what creates the session — `POST /api/sessions`,
then a `PATCH` for anything staged, then the socket, then the frame.

**The draft names the machine the session will run on.** It defaults to this
window's, or to the first machine the role grants and that is connected when the
role withholds the local one; the machine chip is visible here for that reason.
The menu offers connected machines for a new conversation — it is created on its
first message, and that message cannot run on a machine that is not there — and
still offers an offline machine on an open branch, where choosing it records an
intent rather than starting a turn. Changing the draft's machine clears the
staged working directory and attachments and re-reads `/api/policy?machine=...`,
because a path is a path on one computer (D118, N186). `showDraft` resets the
choice: a new conversation starts where the person is, not where the last one
ran.

The heading and the box read as one object, the way they do in ChatGPT and
Claude: an invitation and the thing you answer it with. A box pinned to the
bottom of an empty window reads as neither. `body.drafting` is what moves it —
the log row collapses to `0`, the composer takes the whole window and centres in
it with `align-self: center`, and the heading hangs above the card out of the
flow so that captioning the box does not shift the centring. The composer drops
back to the floor the moment there is a transcript. Nothing about the card's own
styling changes between the two states: it moves, it does not become a different
thing.

**The box is what gets centred**, not the pair. While the heading occupied a
real row it pushed the flexible track down by its own height, so the box settled
about 27px below true centre — enough to look like a mistake rather than a
choice. `align-self` rather than a `vh` margin for a second reason: a margin
fixes the *bottom* edge, so every new line typed would push the box upward
instead of expanding it around its middle.

Centring the composer is also what made the upward popovers wrong, and the fix
belongs to this state rather than to them. Each had a `vh` cap, which bounds the
room above the composer only if the composer is at the bottom of the window;
here it is at the middle, and the tool chooser ran off the top with its first
rows unreachable (N134). The cards now open from the chip or button that opened
them, so `placeAbove` publishes `--anchor-headroom` from that control's top and
each card caps itself against it; `--headroom` — the measured distance from the
top of the viewport to the top of `#context` — is the fallback for the frame
before a card is placed. The observer watches `body` as well as the card,
because a shorter window moves a centred card's top edge without changing the
card's own box. It cannot see the *mode* change, though — entering the draft
moves the card with every box the same size — so the two places that toggle
`drafting` re-measure directly, and `measureHeadroom` re-places any open card,
or the cap stays at the room a session had and the tools panel opens past the
top (N138).

Spanning the composer across both grid rows was the first attempt and does not
work — `grid-row: log / composer` ends at the composer row's *start* line, so
that track collapses to 0px and the card bottom-aligns into the log row on top
of the heading.

This replaced a boot path that POSTed `/api/sessions` on load. Nothing ever
deleted those: the only `DELETE` in the store requires `closed_at`, which an
abandoned session never gets, so **every page reload left an immortal untitled
row** and fifty reloads pushed real conversations out of a list that shows
fifty. The hero is as much a fix for that as it is a nicer way in.

It also gives removing the active session somewhere to land, which is what the
old "the current session is never hidden from itself" exemption existed to
paper over. Remove the session you are in and you are back at the draft.

A working directory or an attachment chosen *before* the first message is staged
client-side and PATCHed on immediately after creation — through the same route a
live session uses, because that route is where `within_reach` lives and a
second copy of the "hint, not a grant" check is how it drifts.

**Nothing is written into the transcript before the first message.** The log row
is zero-height in this state, so text appended to it is not merely out of place:
it is clipped to a sliver at the very top of the window, above the heading —
which is where "Using …" landed every time a model was chosen from the panel.
`note` therefore draws nothing when there is no view to draw into, and feedback
about something staged belongs to the control that did it: the models panel
repaints from the state it has just read, and the path and attachment chips are
written by `showWorkingDir` and `showAttachments`. `saveWorkingDir` already
returned without a note in the draft for the same reason; this is that rule at
the one place every other note goes through. The guard is `renderView` rather
than `drafting()` because a background branch draws into its own holder while
the draft is open, and its "Disconnected." still has a transcript to land in.

Reloading returns to the draft rather than the last conversation. Landing on the
last one would mean remembering an id across reloads — navigation state in
`localStorage`, and a session that reopens itself without being asked. The list
is one click away.

## Active sessions

**A branch with a turn in flight keeps its socket when you look elsewhere.** The
client opens one WebSocket per branch view it has open, not one for the window.
Clicking another row used to close the old socket, and the server cancels a turn
in the socket's own `finally` — so a switch was a Stop with nothing on screen to
say so. The socket now stays open and the frames keep arriving; each view owns
the transcript it is drawing, and a hidden one draws into a detached holder.

**The turn belongs to the branch while a window is attached (D119).** Any
window showing the branch may steer it or stop it, and closing one window does
not cancel a turn another window is watching; when the last one closes, the core
cancels the turn. A socket closing therefore no longer means this window's turn
died: the view clears its local running state, and the `resume` on reconnect or
the `/api/active` poll is what says whether the turn is still there. The rail's
row also carries the machine a live turn is on, so a window on the laptop says
`running · on desktop` before the session is opened (D118).

**Nothing is replayed when you come back.** A running view is pinned to its live
edge: the tool card, thinking card or answer that is happening now, with the
history above it. An idle view restores the scroll position it was left at. The
nodes are moved into `#log` rather than rebuilt, so the live stage, an open
inline detail, the tail reserve and the streaming text survive the switch — a
replay would flash the last complete reply or lose the reader's place.

**Active sits above Pinned, and it is the account's list.** A session is in it
while a turn is running in it, while a reply is newer than the last time
somebody looked at it, or for **Keep sessions active for** — 30 minutes by
default, 0 for keep nothing, changed in Settings › Sessions — after it went
idle: the later of the last thing done in it and the last time it was opened. A
turn in flight does not age out while it runs; its final event advances the
clock when it ends. The core answers it (`GET /api/active`), so every window and
every device draw the same rows in the same order; the only thing this window
adds is the word `open` for the session it has on screen, and `idle` for the
rest. That is the working set rather than an arrangement of history, so it comes
first. **The order is the person's last prompt**: the newest message sent in the
session. Sending or steering lifts the row; opening a session only adds it to
the working set, and tool calls, responses and turn ends never reorder rows, so
neither a click nor background work makes two rows trade places. The row
carries a second line under the title: a dot, a word and what the turn is on.
An `idle` row also carries the time left before the account's window removes it,
right-aligned as an `m:ss` countdown from the core's `idle_until`; `open`,
`running`, `needs you` and `finished` carry no clock, and how long a turn has been
running is answered by opening the session. `thinking` and `running` pulse in
the accent, `needs you` is amber and names what it is waiting for, and
`finished` is green and says `reply ready` until somebody reads it; those three
states stay until they are dealt with, whatever the window says. The heading says
whether anything in the section needs a human before it counts what is running,
and the grip carries a count when the rail is folded — the one surface left when
the list is out of sight. That count leaves out the session on screen, whose
transcript is its own indicator: folding the rail on a turn this window had just
started used to put a number over the arrow for work already in plain sight. It
keeps that session's *other* work — a branch parked behind the one being read,
or a turn another window is running in it — which the transcript does not show.
The badge and the heading can therefore differ, by exactly the session the reader
is looking at.

**Reading is opening, on every device.** `finished` is not a flag in this
browser: the server compares the newest reply in the log against the session's
read watermark, and opening the session moves the watermark — in any window. So
a reply read on the phone stops being `finished` on the laptop on the next poll,
and a reply that lands in the session already on screen marks itself read,
because somebody is looking at it.

**A view is parked, not dropped, when the reader looks away.** It keeps its
nodes and its socket closes, because an idle session has nothing to listen for
and the next message opens one again. A running view keeps its socket, because
that socket is the turn. A turn that finishes in the background closes its own
and keeps its transcript; its row goes to `finished` until it is read. Clicking
New session parks the session it left rather than closing it, and removing a
session is the one deliberate cancellation. A 15-second sweep retires the views
whose window has closed — that is memory, not membership: the rail's list is the
core's, so a session the core has aged out is gone from Active in every window
whatever this one still holds — and a window of 0 means keep nothing, which
takes effect as the reader leaves rather than at the next sweep, because that is
the whole promise of the smallest value.

**The working set is the account's; this window holds transcripts.** Its views,
sockets, transcripts, scroll and composer are its own, but membership, order and
unread are the core's, so every window and every device draws the same list.
`GET /api/active` is asked every four seconds while the page is in front and not
at all while it is hidden. A session this window holds no view of is a row all
the same: `running · in another window`, or `needs you · approve shell` when a
call is waiting on a person — and clicking it opens that branch from the
projection, the log so far, because the live step and the streaming text belong
to the branch's socket, which opening the row is what joins. **The prompt does not.** A blocked call's card
is drawn from `GET /api/branches/{id}/pending`, which serves the tool, the
arguments and the preview the write resolved to, so `needs you` can be answered
in the window the person is actually looking at. The preview is carried and
never recomputed: it is a dispatch to this machine made for that call, and a
second one could describe a different write than the verdict applies to.
Approving opens the branch's socket if this window has none — an approval is the
one frame a session opened from the projection can send — which also makes a
card answerable after a reconnect, and when the verdict lands elsewhere the
buttons are taken away, because a card still offering Approve and Deny for a
decided call is the bug N89 fixed, in a second window. A session this window
holds is folded into its row rather than drawn beside it, and its phase comes
from its frames, which are finer than a four-second snapshot; two answers to one
row is how a rail starts to flicker. Coming back to a hidden window reads both
lists again, so a pin, a removal or a title derived elsewhere lands then.

It is a poll rather than the held request the GPU bar uses because the client's
`/api` proxy forwards each call on a worker thread — a request left open would
pin one thread per window for as long as the window exists, and more windows is
what this feature is for.

The composer's directory, attachments, tool selection and usage are per view,
and a send names the view it belongs to, so switching mid-handshake cannot
deliver the message to the wrong session. A view this window already holds is
not dropped when its session is removed from another window: the listing loses
the row and the transcript on screen stays until the window closes, because a
kept view is the only thing that never asks the server again.

## Past sessions

**The rail** lists the working set first, then the past sessions grouped by the
date it is ordered by. Clicking one opens its transcript — moving it on screen
if it is already open and running — and a session that is not open opens from the
projection. Pinned sessions sit below Active and above the dates — see below.

Grouping is why the list reads as a few short lists rather than a wall: the
server returns up to 50 rows, and a heading whenever the calendar day changes
turns that into Today, Yesterday, and a date each.

**The order is the server's, and the reader chooses the date.** Two are offered
— when the session began, and when it was last active — and the second is the
default, because the session you want is almost always the one you were last
working in. A drawn glyph beside the search field opens the choice; the choice
is remembered per browser, like the rail's width, because it says how this list
is being read rather than a fact about the person reading it. The order is
applied in the query and **before the row cap**, for the same reason the filter
is: sorting the newest fifty in the browser and calling it "recently used" is a
different fifty from the fifty most recently used, and it looks right until an
account outgrows the cap (D61).

"Last activity" is exactly what its name says — the newest of the session's
creation, its newest event, and its closing — and it is the expression the
retention clock already reads (`purgeable`), so "old" and "recently used"
cannot drift apart. It is deliberately **not** "last opened": opening a session
to read it writes nothing, and a list that reordered itself because you looked at
something would move under the pointer. The cost is that reopening a session
does not lift it, while sending a message does.

**A pinned session sits below Active and above the dates.** `Pin to top` is the third item in the
row's `⋮` menu, and `Unpin` replaces it, so the item states the effect and the
current state never has to be inferred from the wording. Pinned rows are drawn as
their own section rather than interleaved with the dates: a date heading cannot
say "first because you pinned it", and a pinned row inside the date groups would
either split a day in two or sit under a heading that contradicts why it is at
the top. The pin is a column (`pinned_at`), not a list in `localStorage`, for the
reason removal is: a pin that holds on the laptop and not the phone is not a pin
— and the order has to reach the server anyway, because the server is where the
cap is. Pinning a session twice keeps the moment it was first pinned, and it is
not a `close` and not a `remove`: the conversation runs on, and the row stays.

**The filter searches what was said, server-side.** It was a substring match
over titles in the browser — and a title is the first few words of the first
message, so a conversation was findable only by how it opened. It also searched
only the newest 50 rows, the same shape of limitation the remove path was
rebuilt to avoid. `?q=` now goes to the server, which matches the user's
messages and the model's replies through a full-text index over the whole
history (D52).

It is **full-text, not fuzzy**: word and prefix matching in any order, not
`fzf`'s scattered subsequence. That was asked for and declined, because no index
can answer a subsequence match — it degrades to scanning every message in every
session on every keystroke. This is what ChatGPT and Claude do too.

Reasoning and tool output are deliberately **not** searched. A tool result is a
file's contents or a directory listing, so indexing it would mean typing a
filename matched every session that had ever listed the directory containing it.

Each hit carries a snippet showing why it matched, with the terms wrapped in
`<<`/`>>` rather than markup — `snippetLine` splits on those and builds
elements, because conversation text is the most untrusted string in the
appliance and a snippet built with `innerHTML` would make a session title an
injection site. Typing is debounced at 160ms so a burst of keystrokes is one
request, and `sessionsPaint` discards an answer a newer request has superseded.

The replay is **the conversation as it happened**, not the model's trimmed
context. It is built from the same `project()` the model path uses, but with
`for_display`: reader-only fields are added (a tool's name, its exit status, the
diff, the scratch paths, the chain of thought) and a compaction is **not**
applied. Compaction replaces the model's history with a summary and a tail, but
the event log keeps every original, so a reopened session shows every prompt and
every result, with a note where the model's view was shortened. Applying the
replacement to the reader was the bug: a reopened session showed only the tail,
the prompts it had folded were gone, and the `system` summary was never drawn at
all (N129). Governance records (tool proposals, approval decisions) are still
deliberately absent — they live in the audit chain, and `neuman-admin audit
search` is where the decisions are.

An assistant turn's chain of thought is carried on the display projection under a
reader-only `reasoning` field — never the provider's `reasoning_content` — and
`replay` draws it as the same thinking row a live turn did. It is reader-only for
the reason the diff is: a session being read back is bound for no provider, and
the model gets its thinking back only in the dialect that asks for it.

A reopened card's **body is deferred**: `replay` builds the row, its `thinking`
preview or tool head, and its outcome, but the arguments, the result, a write's
diff and the full reasoning text are built by `revealDetail` when the row is
first opened — staged live or inline (D60). `rememberScratch` is the one
result-side effect that stays eager, so a later `fs_read` of a scratch path can
still name the call that wrote it even
when that call's card was never opened (D47).

A session is named from its opening message — a whitespace-collapsed truncation
to 60 characters, broken on a word boundary. Derived rather than model-generated:
asking for a title costs a request per session, fails when the gateway is down,
and on a local model pays a cold VRAM load before the first real answer, all to
guess at what you meant. A truncation of what you actually said is honest, free,
and works offline. Hover a row and click `⋮` for **Edit name**, **Pin to top**
(or **Unpin**) and **Remove from list**. Renaming happens in place: Enter
commits, Escape reverts, and blur commits — clicking away from a field you have
just typed into means you meant it, and losing the edit is the one behaviour
nobody expects.

That menu exists because double-click cannot work here: the row opens a session
on `click`, so the first half of a double-click loads the transcript while the
title is being edited, and `stopPropagation` on `dblclick` is too late to stop it
(N53). A row has several actions and one target for them, so the menu names each
— it replaced a bare pencil once there was a second action, because two
unlabelled glyphs a pixel apart are worse than one menu that names both.

**Remove takes a session off your list for good, everywhere.** It calls
`POST /api/sessions/{id}/remove`, which sets `removed_at` and nothing else. The
session, its transcript and its audit chain stay on the appliance for an
operator to purge or keep.

Three properties follow from that being a server fact rather than a browser one:

- **It holds on every device.** The id used to go into `localStorage`, which
  made "removed" true of one browser — removed on the laptop, still there on the
  phone.
- **It frees a slot.** `list_for_account` filters before its `LIMIT`, so
  removing a session reveals the one behind the 50-row cap. Filtering in the
  browser happened *after* the limit, so the list just got shorter.
- **There is no un-remove, and no confirmation.** Deliberate on both counts: a
  user who removes a session is done with it, and the "Show N removed" footer
  this replaces could only restore *everything* at once — it cleared the whole
  stored list rather than toggling. A confirm dialog was tried in between and
  removed: this is a tidying gesture made often, and what the prompt guarded
  was the loss of a *row from a list*, not of the conversation, which stays on
  the appliance either way. A prompt on every cheap action teaches people to
  dismiss prompts.

Removing is **not** closing. `DELETE /api/sessions/{id}` sets `closed_at`, which
means the conversation is over and is what makes a row eligible for scheduled
retention. Tidying a sidebar must not arm a deletion timer on a transcript the
audit chain refers to, so the two stay separate. Removing while a turn is
running stops that turn — on every device, not only the one that removed it
(D147) — but leaves `closed_at` alone, so it does not start the retention
clock. Reconnecting to a removed session is refused (4404) so a stale tab on
another device cannot resurrect it.

The menu is positioned `fixed` from the row's own rect and parented to `body`,
because `#sessions-list` scrolls and clips — anchored inside a row it would be
cut off by the panel edge instead of overlapping it. That parenting is also why
the rail's dismissal has to treat a press inside it as a press inside the rail:
it runs on `pointerdown`, so without the exemption, removing a session would
close the overlay you were removing it from before the menu item's own `click`
ever fired.

A hand-chosen name is never overwritten by the derived one. That asymmetry is why
the store has two methods — `set_title` replaces, `title_if_unnamed` only fills a
blank — and it has a test, because the symptom of getting it wrong ("my rename
keeps vanishing") points nowhere near the cause.

The list is fetched on load and repainted after every turn and removal, not
cached across a long life. A second tab may have started a session, and a stale
list is worse than a brief wait.

## Branches

A session may hold several **branches**. A branch is one transcript with its
own working directory, attachments, tool selection, model, reasoning level and
approval mode; switching between them is moving between transcripts, not
opening another rail row. The row counts them (`⑂3`) and the status line's
branch chip is the branch glyph; it opens the switcher, whose rows carry the
titles. The chip's title names the branch on screen.

A fork is an **edit of a prompt**, made in place. Hovering a turn-opening user
message shows a pencil on the bubble's corner; pressing it turns that bubble
into a textarea. **Send** forks *before* that turn on the server and sends the
edited text into the new branch. The source branch is never rewritten — everything below the fork is
still there when you switch back — and the edited message is the new branch's
first new turn. **Cancel** (or Escape, or a press anywhere outside the bubble)
restores the original bubble. The action
is offered only on a prompt this branch wrote: the inherited prefix belongs to
another branch's history, a steering row does not open a turn, and the first
turn has no completed turn before it to fork at.

A fork point is drawn in the transcript: a centred node on a hairline at the
boundary. For the branch that begins there, its first new prompt sits immediately
below the node, so the transcript does not repeat that prompt as a second lane
title. Pressing the node opens the local tree for that boundary — the parent (the
branch whose turn ended there) and the branches that continue from it, with the
current branch and the path through it marked. The footer branch chip's menu is
the whole session's tree, drawn with the same dots and rails. A child forked at
a branch's first prompt is drawn as a sibling at the branch's own origin, because
the two share every word above it. The UI does not call a fork a rewind: the new
branch's transcript carries everything above the fork. The branch the rail opens
is the one with the newest activity; there is no branch pointer to go stale
(D83).

The rail still lists **sessions**, because that is the thing a person means by
"my conversations". Removing and closing are session-level; a branch has no
close of its own.

## The working directory

A per-branch setting. It tells the agent where the work is — and it is a
**hint, not a grant**: the server refuses a path outside what policy already
grants for reading, so typing one cannot widen what the account reaches. The
refusal is named (`outside_policy`, 403) rather than a generic 400, because the
user picked a real directory and the fix is an operator changing configuration.

Setting it also gives the model something it never had: the *list of paths it may
read at all*. Before this the system prompt said who the agent acts for and which
tools exist, but never where it was — so it had to guess a path or spend a turn
asking, and a wrong guess reads as a broken appliance rather than a missing
sentence.

Read per turn rather than cached, so changing it mid-session takes effect on the
next message — the same way policy does.

**It is a chip on the status line**, beside the machine and branch chips, and
it is the only control that opens the chooser: the folder button that used to
sit in the message field is gone, and the plus is the only control left on the
field. The chip is always drawn. With a directory it is the folder icon and at
most 20 characters of the path; with nothing set it is the folder icon alone,
not the words "no working directory" — a line stating a default nobody chose
costs the line room and says nothing.

The path is shortened in `abbreviatePath` before it is drawn. The rule is
tail-first: the last segment is the directory you are in, and every deep path in
an organisation shares its head, so the head is what goes when the budget is
short. A long segment is cut at the **middle** — `a-really-long-project-name`
reads `a-reall…t-name` — because its start and end identify it and dropping it
whole would make a deep path unreadable. The total is **20 characters including
the leading `…/`**. The full path, the machine and any environment state are on
the chip's `title` and accessible name; the 20 characters are the glance.

Twenty is the cap rather than a taste for short text: the status line also
carries the model, approval, reasoning, machine, branch, context and tools
chips. A 40-character path pushed the context gauge and the wrench onto a second
row, which made the card taller and the working-directory chooser shorter. The
stylesheet keeps `text-overflow: ellipsis` as a backstop for a window narrower
than the cap.

**Clearing it is a circled ✕ in the chooser's crumb row**, at the right of the
path it clears. It was a ✕ beside the path on the status line once; that was a
destructive target one stray click from the path it destroys, and a second
control on one setting. Behind the press that opened the chooser it is where you
have already gone on purpose, and it is drawn only while the branch has a
directory to clear. The ✕ is 18px, dim at rest and ink on hover rather than
accented: the accent already means "a directory is set", and this is the act of
unsetting it. It sits before `use this folder` because the use button is the
menu's one affirmative action; the ✕ must not compete with it.

The menu's footer row is gone. It cost a line of the panels and was one small act
in a row of empty space; the crumb row is present in every state of the chooser,
including the granted roots, where its path reads `granted on nemo`.

That button is the way to take the directory you are standing in without
climbing out to its parent, and since the panels arrived it also takes the row
you have highlighted — the label names which, `use this folder` or `use
contracts`, so the two targets never look alike.

### The environment outline

The chip carries a **border** when the directory has a development environment,
so "my project's own toolchain is live here" is readable without asking. Three
states, from `/api/environment`:

| Border | When | What it means |
|---|---|---|
| `--ok` | the environment resolved | `python` and `shell` run inside it |
| `--edge-warn` | unbuilt, stale, or garbage-collected | a project whose environment needs the user to re-enter the directory |
| `--bad` | the cache was not written by nix | reported rather than used |

The folder icon's accent is a separate signal: it is lit when a directory is
set at all, whether or not it has an environment. The border says what the
directory is; the icon says that there is one.

A directory with **no** environment gets no border at all. Most directories are
not projects — they hold the data a script is pointed at — and a folder of DICOM
files is not in a degraded state for failing to be a flake (N85). Marking every
one of them would make the outline mean nothing by being everywhere.

Four resolver states collapse into one amber because they differ in cause and
not in remedy: `env_unrealised`, `env_stale` and `env_collected` are all fixed by
the human re-entering the directory, and distinguishing them on screen would be
three colours for one action. `env_untrusted` is separate because it is not a
rebuild — the tool refuses that cache, and the answer is to report it.

**The border, not the text.** The path is eleven-pixel monospace and has to stay
readable as a path; recolouring it to carry a status is how a path stops being
one. And the colour is never the only carrier — `paintEnvironment` writes the
same sentence into the chip's `title` and its accessible name, because a hue is
not available to everyone reading it.

No sixth hue was added. The palette documents five and says a sixth would need a
sixth meaning; these three are success, "careful and reversible", and failure,
which are three of the five.

**It is never stored.** The state is a fact about the user's disk at this moment
— a `nix-collect-garbage` turns a resolved environment into `env_collected`
without the directory moving — so nothing persists it and the browser re-probes
on every change, guarded by a generation counter so two quick choices cannot let
the first answer land last. A probe that fails draws nothing: an unprobed
directory and one with no environment look the same, which is right, because
neither is a state to act on.

Behind it is a dispatch, not a read. A `.direnv` cache lives in the user's own
home, so the server cannot see it — the same reason the chooser lists
directories by dispatching `fs_list` (D33).

## The context card

Three layers, which is the whole of "what will this turn carry":

- **The attached files**, as chips *inside* the field and above the text they
  qualify. They were a bar of their own with the panel's background, which said
  the files belonged to the window; a chip on the field says they belong to the
  message.
- **The message**, with the one control that adds context to it — attach — on
  the field. The working directory is a chip on the status line below, where it
  is always on screen and states the scope the message is sent in.
- **The footer**: the chips that state what the next turn runs under on the
  left — approval, model, reasoning, machine, branch and the working directory —
  then the running-commands count, and what the last turn cost on the right. Two
  kinds of fact, two ends of one line, with the right-hand group — the token
  count and its gauge, then the tools chip — taking an auto margin rather than a
  spacer element between two groups.

**A running command is a chip with a count, not a row in the field.** The field
is the message being composed, and a job outlives the message that started it;
the attachment pill says "this message carries the thing", and a job is not
something the message carries. The chip is the shell mark and the number of
jobs, hidden at zero because an empty row is a line to read on every other turn.
Its menu opens above the chip like the branch and machine menus, so the list
belongs to the mark that states the fact rather than to the text beneath it.
Each row names the command, gives the elapsed time and what is left of its
lifetime, and carries its own Stop; the row is not a button, because the Stop is
the one act it has. The cost: the commands themselves are a press away rather
than always on screen, and the chip is one more mark on a line that already
wraps on a narrow window.

The footer paints no background of its own; a subtle top rule separates it from
the field above without dividing the card. The field itself is borderless and
unpadded inside `#context`, which owns the one `--float-panel` surface, the one
`--float-edge` border and the one `--float-radius` (18px) shared with the canvas
window. Before that, a panel card and a darker inset composer had nested radii
that disagreed, which read as a mistake rather than a card. `#status` keeps its
chips on that same surface, and the drop overlay is drawn by `#context.dropping`
so the border it dashes belongs to the card.

## Tool approval

A proposal renders the tool's name and a one-line summary of the call above
Approve and Deny, with the arguments as named fields — and a write's content as
code — on the same card. The summary is a convenience and never the only thing
available: what a person approves must be inspectable in full, which is why the
whole call is on the card. The raw JSON disclosure that used to sit under the
fields restated what they already showed and was removed; the diff arrives in
its place when a write is approved.

**A mutating write shows its diff instead**, replacing the arguments when the
approval frame arrives. The server resolves the write read-only first and sends
the patch with the frame, so what is on screen is the change that will happen
rather than the request that asked for it (N97).

The same card is drawn by a window that did not start the turn: the diff and the
arguments are served from the waiting call itself, and Approve/Deny there send
the verdict into the branch's inbox on a socket this window opens for it (D63).
The preview is never re-derived — a second dispatch would describe a write made
at a different moment.

There is no "Approve this call?" label. Two buttons reading Approve and Deny
already ask the question, and the row reads faster without the restatement.

Whether a proposal appears at all is policy, not client behaviour —
`auto_accept` decides, and `never` is what the demonstration image sets so the
approval is visible.

## Tests

`checks.vm-iso` covers what matters here: that the client is served, that it
does **not** shadow the API — a mount at `/` matches
everything, so serving HTML in response to `GET /api/me` is a total API failure
that looks like a working web server), and that the login handshake works —
including that a cookie without a CSRF token is refused.

There is no browser test of the JavaScript. What would be worth asserting
behaviourally — the handshake and the protocol mapping — is better checked
against the real server than against a mock of it; `checks.vm-iso` covers the
served page and the login handshake.

What *is* checked is the client's own structure, from the source, in
`neuman-client/tests/test_web.py` — because a rewrite is the expected fate of
this file and the properties a rewrite drops are the ones nothing else notices:
that no `$("id")` names an element that does not exist, that every top-level
function has a unique name (the file has one global scope, and a redeclared
function wins silently), that every card a control opens is in `CARDS` (so
Escape and `aria-expanded` reach it) while the settings modal is dismissed by
its scrim instead, that Settings has exactly one opener, that typing is routed
to the composer without stealing a field's keys, a keyboard command, or a
modal's, and that the approval picker offers exactly the modes the server has.
They are source assertions rather than browser tests, which is a real
limitation — none of them can see what the page looks like.
