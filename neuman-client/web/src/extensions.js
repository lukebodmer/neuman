"use strict";

// Extensions and their panels, inside the chat window (D150, D151).
//
// The rail's foot gets an Extensions entry, and one entry per installed
// extension panel that is both offered (its toolkit enabled and granted) and
// present on this machine. The main region shows the catalog or the panel's
// reports; the client draws everything from data, and no extension code ever
// runs in this page.

const extState = {
  open: false,
  view: "catalog",
  offered: [],
  installed: [],
  available: [],
  panel: null, // {extension, title}
  files: [],
  pending: null, // {source, fingerprint, publisher, detail}
  message: "",
  error: "",
};

function extensionsSignedOut() {
  extState.offered = [];
  extState.installed = [];
  extState.available = [];
  const link = $("extensions-link");
  if (link) link.classList.add("hidden");
  const host = $("extension-panel-links");
  if (host) host.replaceChildren();
  panelClose();
}

function extensionsSignedIn() {
  const link = $("extensions-link");
  if (link) link.classList.remove("hidden");
  extensionsRefresh();
}

async function extensionsRefresh() {
  try {
    const [offered, local] = await Promise.all([
      api("GET", "/api/extensions"),
      api("GET", "/api/local/extensions"),
    ]);
    extState.offered = (offered && offered.extensions) || [];
    extState.installed = (local && local.installed) || [];
    extState.available = (local && local.available) || [];
  } catch {
    // An appliance without the route offers nothing; a UI with no extension
    // store has none installed. Neither is an error worth a banner.
    extState.offered = [];
    extState.installed = [];
    extState.available = [];
  }
  extensionsPaintLinks();
  if (extState.open) extPaint();
}

function extensionsPaintLinks() {
  const host = $("extension-panel-links");
  if (!host) return;
  host.replaceChildren();
  const offered = new Map(extState.offered.map((item) => [item.id, item]));
  for (const installed of extState.installed) {
    const panel = installed.panel;
    if (!panel) continue;
    const offer = offered.get(installed.id);
    if (!offer || !(offer.toolkits || []).includes(panel.toolkit)) continue;
    const button = el("button", "extension-panel-link", panel.title);
    button.type = "button";
    button.id = `panel-link-${installed.id}`;
    button.addEventListener("click", () => extensionsShowPanel(installed.id, panel.title));
    host.appendChild(button);
  }
}

function panelOpen() {
  if (typeof tasksIsOpen === "function" && tasksIsOpen()) tasksClose();
  extState.open = true;
  document.body.classList.add("panel-mode");
  $("tasks-view").classList.add("hidden");
  $("tasks-dock").classList.add("hidden");
  $("panel-view").classList.remove("hidden");
  // The rail's foot swaps Tasks for Sessions, as it does in task mode, and the
  // session list gives way so a click cannot land on a hidden transcript.
  $("sessions-list").classList.add("hidden");
  $("tasks-link").classList.add("hidden");
  $("sessions-link").classList.remove("hidden");
  $("rail-mode").textContent = "Extensions";
  $("rail-mode").classList.remove("hidden");
}

function panelClose() {
  if (!extState.open) return;
  extState.open = false;
  document.body.classList.remove("panel-mode");
  $("panel-view").classList.add("hidden");
  $("panel-content").replaceChildren();
  extState.view = "catalog";
  extState.panel = null;
  extState.files = [];
  $("sessions-link").classList.add("hidden");
  $("rail-mode").classList.add("hidden");
  $("sessions-list").classList.remove("hidden");
  $("tasks-link").classList.remove("hidden");
}

async function extensionsShowCatalog() {
  panelOpen();
  extState.view = "catalog";
  extState.panel = null;
  extState.pending = null;
  extState.message = "";
  extPaint();
  await extensionsRefresh();
}

async function extensionsShowPanel(extensionId, title) {
  panelOpen();
  extState.view = "panel";
  extState.panel = { extension: extensionId, title };
  extState.files = [];
  extState.error = "";
  extPaint();
  try {
    const data = await api(
      "GET",
      `/api/local/extensions/${encodeURIComponent(extensionId)}/data`
    );
    extState.files = (data && data.files) || [];
  } catch (error) {
    extState.error = error.message;
  }
  if (extState.open && extState.panel && extState.panel.extension === extensionId) {
    extPaint();
  }
}

async function extensionsInstall(source, trust) {
  extState.message = "";
  extState.error = "";
  try {
    await api("POST", "/api/local/extensions/install", { source, trust: trust || null });
    extState.pending = null;
    extState.message = "Installed on this machine. The client is reconnecting to advertise its tools.";
    await extensionsRefresh();
  } catch (error) {
    if (error.code === "untrusted_key" && error.payload) {
      extState.pending = {
        source,
        fingerprint: error.payload.fingerprint,
        publisher: error.payload.publisher || "",
        detail: error.message,
      };
    } else {
      extState.error = error.message;
    }
    extPaint();
  }
}

async function extensionsInstallCatalog(extensionId) {
  extState.message = "";
  extState.error = "";
  try {
    await api("POST", "/api/local/extensions/install", { catalog: extensionId });
    extState.pending = null;
    extState.message = "Installed on this machine. The client is reconnecting to advertise its tools.";
    await extensionsRefresh();
  } catch (error) {
    extState.error = error.message;
    extPaint();
  }
}

async function extensionsRemove(extensionId) {
  if (!window.confirm(`Remove the ${extensionId} extension from this machine?`)) return;
  extState.message = "";
  extState.error = "";
  try {
    await api("POST", "/api/local/extensions/remove", { id: extensionId });
    extState.message = "Removed. The client is reconnecting.";
    await extensionsRefresh();
  } catch (error) {
    extState.error = error.message;
  }
  extPaint();
}

function extCard(title, meta, body) {
  const card = el("div", "ext-card");
  card.appendChild(el("h2", null, title));
  if (meta) card.appendChild(el("div", "ext-meta", meta));
  for (const node of body) {
    if (node) card.appendChild(node);
  }
  return card;
}

function extButton(label, onClick) {
  const button = el("button", null, label);
  button.type = "button";
  button.addEventListener("click", onClick);
  return button;
}

function extCatalog() {
  const content = $("panel-content");
  content.replaceChildren();

  const head = el("div", "tasks-head");
  const titleRow = el("div", "tasks-title-row");
  titleRow.appendChild(el("h1", "tasks-title", "Extensions"));
  head.appendChild(titleRow);
  content.appendChild(head);
  content.appendChild(
    el(
      "p",
      "ext-note",
      "Extensions are installed on this machine and signed by their publisher. " +
        "Only extensions your operator has enabled and granted to you appear here."
    )
  );
  if (extState.message) content.appendChild(el("p", "ext-note", extState.message));
  if (extState.error) content.appendChild(el("p", "ext-error", extState.error));

  if (extState.pending) {
    const pending = extState.pending;
    const card = extCard("Trust this publisher?", "", [
      el(
        "p",
        "ext-note",
        `This bundle is signed by ${pending.publisher || "an unnamed publisher"}. ` +
          "Install it only if you trust that key to put programs on this machine."
      ),
      el("div", "ext-fingerprint", `key fingerprint: ${pending.fingerprint}`),
      extButton("Trust and install", () =>
        extensionsInstall(pending.source, pending.fingerprint)
      ),
      extButton("Cancel", () => {
        extState.pending = null;
        extPaint();
      }),
    ]);
    content.appendChild(card);
  }

  const offeredById = new Map(extState.offered.map((item) => [item.id, item]));
  const availableById = new Map(extState.available.map((item) => [item.id, item]));
  const installedIds = new Set();

  for (const installed of extState.installed) {
    installedIds.add(installed.id);
    const meta = `${installed.version} · ${installed.publisher} · ${installed.license || "no licence"}`;
    const body = [
      el("p", "ext-note", installed.description || installed.summary || ""),
      el("div", "ext-fingerprint", `key fingerprint: ${installed.fingerprint}`),
    ];
    const actions = el("div", "panel-actions");
    if (installed.panel) {
      const offer = offeredById.get(installed.id);
      if (offer && (offer.toolkits || []).includes(installed.panel.toolkit)) {
        actions.appendChild(
          extButton("Open " + installed.panel.title, () =>
            extensionsShowPanel(installed.id, installed.panel.title)
          )
        );
      }
    }
    actions.appendChild(extButton("Remove", () => extensionsRemove(installed.id)));
    body.push(actions);
    content.appendChild(extCard(installed.title, meta, body));
  }

  for (const offer of extState.offered) {
    if (installedIds.has(offer.id)) continue;
    const meta = `${offer.version} · ${offer.publisher} · ${offer.license || "no licence"}`;
    const body = [
      el("p", "ext-note", offer.description || offer.summary || ""),
      el("div", "ext-fingerprint", `key fingerprint: ${offer.fingerprint}`),
    ];
    const bundled = availableById.get(offer.id);
    if (bundled && bundled.digest === offer.digest) {
      const actions = el("div", "panel-actions");
      actions.appendChild(
        extButton("Install", () => extensionsInstallCatalog(offer.id))
      );
      body.push(actions);
    } else if (offer.source) {
      const actions = el("div", "panel-actions");
      actions.appendChild(extButton("Install", () => extensionsInstall(offer.source, null)));
      body.push(actions);
    } else {
      body.push(
        el(
          "p",
          "ext-note",
          bundled
            ? "This client's bundled copy differs from the version the appliance offers. " +
              "Install the matching bundle from a file on this machine: " +
              "neuman-client extension install <bundle>"
            : "This extension has no download address and is not bundled with this client. " +
              "Install it from a file on this machine: neuman-client extension install <bundle>"
        )
      );
    }
    content.appendChild(extCard(offer.title, meta, body));
  }

  if (!extState.installed.length && !extState.offered.length) {
    content.appendChild(
      el("p", "ext-note", "No extensions are installed or offered to this account.")
    );
  }
}

function extPanel() {
  const content = $("panel-content");
  content.replaceChildren();
  const panel = extState.panel;
  if (!panel) return;

  const head = el("div", "tasks-head");
  const titleRow = el("div", "tasks-title-row");
  titleRow.appendChild(el("h1", "tasks-title", panel.title));
  titleRow.appendChild(el("span", "tasks-spacer"));
  const actions = el("div", "panel-actions");
  actions.appendChild(extButton("Extensions", () => extensionsShowCatalog()));
  actions.appendChild(
    extButton("Refresh", () => extensionsShowPanel(panel.extension, panel.title))
  );
  titleRow.appendChild(actions);
  head.appendChild(titleRow);
  content.appendChild(head);
  if (extState.error) {
    content.appendChild(el("p", "ext-error", extState.error));
    return;
  }
  if (!extState.files.length) {
    content.appendChild(
      el(
        "p",
        "ext-note",
        "No reports yet. Ask the agent to run one of this extension's scan tools; " +
          "its report is written here."
      )
    );
    return;
  }
  for (const file of extState.files) {
    const report = el("div", "ext-report");
    report.appendChild(el("h2", null, file.name));
    if (file.media_type === "text/markdown") {
      const body = el("div", "ext-report-body");
      renderMarkdown(file.text, body);
      report.appendChild(body);
    } else {
      report.appendChild(el("pre", null, file.text));
    }
    content.appendChild(report);
  }
}

function extPaint() {
  if (!extState.open) return;
  if (extState.view === "panel") extPanel();
  else extCatalog();
}

$("extensions-link").addEventListener("click", () => extensionsShowCatalog());
$("sessions-link").addEventListener("click", () => panelClose());
const extensionPanelHost = document.createElement("span");
extensionPanelHost.id = "extension-panel-links";
$("sessions-foot").insertBefore(extensionPanelHost, $("admin-link"));
