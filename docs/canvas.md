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
| `present` | Default `true`. Asks the client to open or expand; an explicit user collapse wins. |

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

**Wide:** a real column on the right. `body.canvas-open` adds a grid track; the
chat narrows but keeps its reading measure. The panel collapses to a grip on the
right edge. It is not an overlay, because an overlay wide enough to use would
cover the composer.

**Small:** a floating square above the composer. It opens a lightbox covering
most of the screen, and collapse returns it to the square. The square is a
static glyph, not a live thumbnail, so a closed canvas runs no scripts and plays
no audio. A dot marks a revision that arrived while collapsed.

The header is outside the iframe: `Canvas · generated`, title, revision, mode,
Source, Reload, Collapse. Source replaces the iframe with the fetched HTML as
`textContent` and stops the scripts; Preview reloads the shell. The generated
content can never cover the fact that it is generated.

`present=true` asks the client to open or expand if the user has not explicitly
collapsed this revision. A user collapse wins. `present=false` updates without
opening, and collapses a panel the model opened; the grip or square carries the
dot. On a small window the first canvas opens the lightbox; later revisions
badge the square instead of covering the composer.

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
