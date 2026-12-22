# Canvas

Canvas is the one page of model-authored HTML a branch can show beside its
conversation. It is not a drawing surface, not a browser tab and not a file
viewer. It is a generated document in a sandbox, with one page per branch and
one revision per `canvas` call.

The decision is D148; the security claims are in
[security-model.md](security-model.md), and the UI reasoning is in
[the web client's README](../neuman-client/web/README.md).

## The tool

`canvas` is `server-native`: the decision core answers it, no client dispatch is
involved. It is `mutating = false`, `critical = false`, and `needs = []`. Grant
it in the account's role like any other tool; there is no client executable to
install. The demo appliance role ships with it; an existing role must add it
explicitly.

**The model learns it can draw from the tool schema, not a separate alert.** It
is in the advertisement on every step while a client that carries the manifest
is connected, and the manifest description says when a visual or interactive
surface is better than prose. A server-native tool has no executable on the
client, so the handshake lists the names the client's registry and UI can
present, not only the ones it can run; a client that predates the manifest does
not offer it, and is not shown a canvas it cannot draw (N229). The model decides
like it decides to call `browse` or `fs_read`; the user can deselect it in the
branch if it overuses it. The one-`show`-per-response rule is enforced by the
harness, not only requested in the description.

| Argument | Meaning |
|---|---|
| `action` | `show` creates or replaces the branch's canvas; `read` returns the current source. |
| `html` | For `show`: a complete HTML document, at most 64 KiB. Inline CSS and JavaScript; no external URLs. |
| `title` | Header and card title, at most 120 characters. Defaults to `Canvas`. |
| `interactive` | Default `false`. `true` allows inline JavaScript and the `window.neuman.send` bridge. |
| `assets` | Up to eight local media files, each `{name, path}`. Reference them as `assets/<name>`. |
| `present` | Default `true`. Asks the client to open; a reader's explicit minimize wins. |

One `show` is accepted per assistant response. A second is answered with a
no-op sentence rather than another revision; the model can `read` and wait for
the next turn. Across turns, every `show` replaces the one canvas and increments
the revision.

The `show` result content is short and carries the operator's next move:

```
Canvas "Trip planner" is showing, revision 2, static.
Scripts are disabled. Set interactive=true if the canvas needs buttons or JavaScript.
Local assets: route (assets/route). The client serves them from the user's disk only if the paths are readable.
Do not call canvas again in this response unless the user asks for changes. ...
```

The `tool_result` payload carries `canvas = {revision, title, interactive,
assets, bytes, present}`. It never carries the HTML. The transcript card and the
source route use the tool-call id to fetch the document again.

### Why the event log is the store

The model's document is text model output, so it belongs in the tool call the
log already records. There is no canvas table and no migration. The source route
reads the `tool_proposal` arguments and checks the matching `tool_result`; a
fork inherits both; a purge removes both. The cost is one 64 KiB document in the
event row, paid once, and an extra `read` when the model needs to edit a page
whose HTML has been masked out of its history.

`projection.py` and the `tool_proposal` frame replace `html` with a pointer.
`canvas action="read"` returns the source from the raw rows. The result content
is wrapped as untrusted data like every other tool output.

## The browser path

```
model
  └─ canvas tool (server-native)
       ├─ tool_proposal: full HTML in the event log
       ├─ tool_result.canvas: revision, title, mode, assets
       └─ projections: HTML masked

browser
  └─ card ─▶ GET /api/branches/{b}/tools/{call}/canvas/{token}/
                └─ fixed shell, own CSP, nonce in static mode
                     └─ iframe sandbox="allow-scripts" (no allow-same-origin)
                          └─ document from /canvas-source, posted by the parent
```

**The shell is fixed; the document is data.** The client serves the shell at
the canvas URL. The parent fetches `/api/branches/{b}/tools/{call}/canvas-source`
from the core (authenticated, `visible_to`) and posts the document into the
shell, which writes it with `document.open/write/close`. This is not `srcdoc`:
that would inherit the chat page's `script-src 'self'` and could never run an
inline canvas script. The shell route carries no auth token; in-frame code can
read its own URL, and the shell is static. The source fetch carries the loopback
cookie.

The shell URL ends in `/{token}/` so a relative `assets/<name>` resolves to the
asset route under that token. The token is minted per open; the shell route
registers it, and the asset route refuses one it did not see.

**The event bridge is a private port, not `window.postMessage`.** The shell hands
the parent one end of a `MessageChannel` with its ready message; the document
and its event/error reports travel over that port. The model's document shares
the window but not the port, so it cannot forge an event by posting to the
parent; it can only call `window.neuman.send`, whose gesture check is in the
shell closure. A canvas that calls `parent.postMessage` with an event is ignored.

### CSP

Static, the default:

```
default-src 'none';
script-src 'nonce-<per-load>';
style-src 'unsafe-inline';
img-src data: blob: <client-origin>;
media-src data: blob: <client-origin>;
font-src data: <client-origin>;
connect-src 'none';
form-action 'none';
base-uri 'none';
frame-src 'none';
object-src 'none';
worker-src 'none';
sandbox allow-scripts;
frame-ancestors 'self';
```

The shell's own script has the nonce; the model's scripts do not, so static
mode has no model code even though `document.write` parses it. CSS, SVG, images,
audio and video still work.

Interactive replaces the script directive with
`script-src 'unsafe-inline' 'unsafe-eval'`. The sandbox, no-network and
no-same-origin rules are unchanged. There is no mode that allows a network
request or host DOM access.

The iframe repeats `sandbox="allow-scripts"` and has no `allow-same-origin`; the
response's CSP `sandbox` directive is the second layer. If either were dropped,
the other still holds, and both are asserted by tests.

### Local assets

The tool may name media files:

```json
"assets": [{"name": "route", "path": "route.gif"}]
```

The HTML references `assets/route`. The client asset route checks, in order:

1. the URL token was minted by a shell it served for this exact branch/call;
2. the name is in the completed canvas result's asset list;
3. the path, relative to the branch working directory or absolute, resolves
   with `realpath` inside the branch's expanded `files_read` surfaces;
4. it is a regular file, under 32 MiB, with a media extension.

It is read-only. `.html`, `.js` and `.css` are refused; scripts and styles stay
inline and under the shell's CSP. SVG is served as an image with a sandboxed
response, so a direct navigation cannot run it. The bytes never reach the core
or the model; an animation made by `python` or `ffmpeg` is saved on disk and
shown by path.

The asset route re-reads the source metadata at request time, so a revoked read
surface stops the next asset rather than only the next canvas open. It also
checks the branch's machine: a conversation can be read on another computer, but
its local media is on the computer that ran the tool, and the other computer
must not serve its own file at the same path. Assets are therefore missing, not
wrong, when a branch is viewed elsewhere.

## The window

**Wide:** a floating window over the chat (D165). It is pinned by default
(D172, D173). Pinned, the window snaps into the right margin: its right edge is
anchored 24px from the viewport edge, its header does not drag, and the
right-edge resize handles are hidden while the left edge and top/bottom still
resize it. The lane it reserves spends the chat's existing right margin first —
the space between the centred 88ch chat column and the window edge — and adds
padding-right only for the overflow beyond that margin (twice the overflow
while the column is at its measure, because padding shifts a centred column by
half; the column's 16px edge inset once it is narrower than its measure).
Dragging a floating window near the right edge shows a dock hint and pins it on
release. Unpinning sets the lane to zero and leaves the window as a pure
overlay: dragging or resizing it no longer moves the chat. Floating, the header
drags the window and all eight resize handles resize it; double-clicking the
header fits it to the viewport and restores it; Escape or the one minimize
button collapses it. There is no close button: the canvas is a persistent
surface, and minimizing returns it to the easel chip in the composer's status
line.

**The launcher is always there.** The easel is a quiet status-line chip
(`#canvas-launcher`) in the composer footer, between the context gauge and the
tools chip, on wide and small windows and in the draft. It stays visible while
the window is open, where pressing it minimizes with the same reader dismissal
as the window's minus button; when closed it opens an empty canvas if the
branch has no Show — a minimal empty state with three example prompts — so the
surface does not depend on the model having used it first. It is a static
glyph, not a live thumbnail, so a minimized canvas runs no scripts and plays no
audio. The accent tint and a dot mark a revision that arrived while minimized.
The icon is one SVG symbol reused by the launcher, the window mark and the
empty state (D165, D170).

**Small:** the same window as a sheet, inset 8px on every side with a scrim;
minimize returns it to the same launcher. A sheet has no side lane to reserve,
so it is always a free-floating frame and has no pin control (D172, D173); the
stored pin preference is left untouched for the next wide window. The header
stays host chrome in both layouts: the easel mark, the document title, Source,
Reload, pin (wide only) and minimize. There is no footer chrome and no
`Generated HTML` status line; the header itself, outside the iframe, is the
generated-content warning. The empty state shows only the easel mark and the
example prompts, with no explanatory heading, paragraph or footer copy. Source
replaces the iframe with the fetched HTML as `textContent` and stops the
scripts; Reload reloads the shell. The generated content can never cover the
fact that it is generated.

**Geometry and open state persist per browser.** `localStorage` key
`neuman.canvas.window.v1` stores `{rect, open, dismissed, pinned}`. The rect is
clamped on read (anchored to the right margin while pinned) and again when a
smaller window applies it; `open` restores the window on the draft and on the
next session opened; `dismissed` records that the reader chose minimize;
`pinned` defaults to true so preferences saved before the pin keep the lane they
had. A stored open window reloads the branch's canvas when that branch is
opened; replay remembers each tool result's `canvas` metadata before any
deferred card is expanded, otherwise a reopened session would start with an
empty launcher and no way to restore the window.

`present=true` asks the client to open the window if the reader has not
explicitly minimized it. A reader's minimize wins until they press the launcher.
`present=false` minimizes an open window without setting `dismissed`; the
launcher carries the dot, and a later `present=true` may open it again. On a
small window the first canvas auto-opens as the sheet; later revisions badge the
launcher instead of covering the composer. An open window loads a revision in
place.

## Errors

The shell posts uncaught errors, rejected promises, `console.error` and
CSP-blocked resources to the parent with a load version and the per-open token.
The parent validates the source, origin, token and version, then shows a note
with a **Fix with Neuman** button. The button stages a message quoting the error
as data; it never sends by itself. A blocked external image is reported the same
way, so a canvas that forgot it has no network does not fail silently.

## Limits and costs

- **64 KiB per document; eight assets; 32 MiB per asset.** Video works for a
  small clip; a large file should be opened in the real browser or split.
- **No external resources.** No CDN libraries, remote images, fonts or live
  pages. `browse` is the browser; Canvas is the generated surface.
- **One canvas per branch.** Put sections or tabs in one page. The transcript
  cards are the version history. A gallery would need an id, a picker and a
  second focus model.
- **The canvas is not a confidentiality boundary.** CSP denies `connect-src`
  and ordinary resource loads, but a followed link can navigate the frame and
  browser channels outside CSP (WebRTC, navigation) are not governed. Do not ask
  for passwords or secrets in a canvas. The generated-content header is the
  warning; a second load (a followed link or a meta refresh) raises a host note.
- **Same-origin GETs are host-scoped, not path-scoped.** CSP source expressions
  name a host, not a path, so `img-src`/`media-src` allow the shell to request
  any same-origin image/media URL, not only its declared assets. The opaque
  origin cannot read those responses and no state-changing route is a GET, but
  the requests are visible to the client. The asset route itself still requires
  the per-canvas token. A separate asset origin would narrow this to one route;
  it is the next hardening step if the host-scoped allowance becomes a problem.
- **Local assets are read reach.** A canvas can display any media file the
  model can already read. The source view names the declared paths; the route
  cannot write, list directories or serve code.

## Testing

- `neuman-server/tests/test_canvas.py` — validation, revisions, `read`,
  `source_for`, size and asset-type refusals.
- `neuman-server/tests/test_http_surface.py` — source route ownership and 404s.
- `neuman-client/tests/test_ui.py` — static/interactive CSP, route shapes,
  asset serving, media-only allowlist.
- `neuman-client/tests/test_web.py` — the iframe's sandbox and the source view's
  use of text, not markup.
- The shell was exercised in Chromium with both modes: static reports
  `script-src-elem` for the model's inline script and `img-src` for a remote
  image; interactive runs the inline script and exposes `window.neuman`; a
  `neuman.send` on load returns false without a gesture; a relative
  `assets/pic` loads from the token-scoped route; and the private port carries
  the rendered/error messages. The probe is a manual check, not a CI browser
  dependency.
