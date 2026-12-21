"use strict";

// The Extensions workspace: the one library where a person adds toolkits, tools
// and workspace UIs to Neuman (D157).
//
// The list is what the appliance offers this account, plus anything already
// installed on this machine. An extension the operator did not enable and grant
// is simply not here; there is no "available but not allowed" row. Installing
// is local to this computer, and the button flips to Uninstall on the same card.
// Extension UI is a declarative contribution, never code in this page (D151).

const extState = {
  open: false,
  status: "all",
  filter: "",
  offered: [],
  installed: [],
  available: [],
  pending: null, // { request, fingerprint, publisher, detail }
  message: "",
  error: "",
  busy: null,
};

function extensionsSignedOut() {
  extState.offered = [];
  extState.installed = [];
  extState.available = [];
  extState.pending = null;
  extState.message = "";
  extState.error = "";
  if (typeof workspaceSyncExtensions === "function") workspaceSyncExtensions([]);
  extensionsClose();
}

function extensionsSignedIn() {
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
    // store has none installed. Neither is a banner-worthy error.
    extState.offered = [];
    extState.installed = [];
    extState.available = [];
  }
  if (typeof workspaceSyncExtensions === "function") {
    workspaceSyncExtensions(extensionsEntries());
  }
  if (extState.open) extensionsPaint();
}

function extensionsIsOpen() {
  return extState.open;
}

function extensionsShow() {
  if (typeof tasksIsOpen === "function" && tasksIsOpen()) tasksClose();
  if (!extState.open) {
    extState.open = true;
    workspaceActivate("extensions");
    extensionsPaint();
    extensionsRefresh();
  }
}

function extensionsClose() {
  if (!extState.open) return;
  extState.open = false;
  workspaceActivate("chat");
}

function extensionsFilter(text) {
  extState.filter = text;
  workspaceState.filters.extensions = text;
  extensionsPaint();
}

function extensionIcon(id) {
  const paths = {
    security: [
      "M12 3l7 3v5.4c0 4.3-2.9 7.7-7 9.6-4.1-1.9-7-5.3-7-9.6V6z",
      "M9 12l2 2 4-4",
    ],
    home_lab: [
      "M4 11l8-7 8 7v9H4z",
      "M9.5 20v-6h5v6",
    ],
    blender: [
      "M12 4c3.3 0 6 2.7 6 6s-2.7 6-6 6-6-2.7-6-6 2.7-6 6-6z",
      "M5 20c1-4 3.8-6 7-6s6 2 7 6",
    ],
    slicer: [
      "M5 5h14v14H5z",
      "M9 12h6M12 9v6",
    ],
    change_review: [
      "M4 6h16v12H9l-5 3z",
      "M8 11h8M8 14h5",
    ],
  };
  const drawing = paths[id] || [
    "M7 5h10a2 2 0 0 1 2 2v7h-4.5a2 2 0 0 0 0 4H9a2 2 0 0 1-2-2V5z",
    "M7 9H4v8a2 2 0 0 0 2 2h7v-3",
  ];
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.7");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  for (const d of drawing) {
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", d);
    svg.appendChild(path);
  }
  return svg;
}

// An extension's mark, from `logos/` beside the model and toolkit marks. A
// program integration gets its own logo (Blender, 3D Slicer); an extension
// without one keeps the drawn symbol it had. `toolkitLogo` owns the lookup and
// its cache, so the two surfaces do not each maintain a logo table.
function extensionLogo(entry) {
  return toolkitLogo({ id: entry.id, title: entry.title }, extensionIcon(entry.id));
}

function extensionsEntries() {
  const byId = new Map();
  for (const offer of extState.offered) {
    byId.set(offer.id, {
      id: offer.id,
      title: offer.title || offer.id,
      version: offer.version || "",
      publisher: offer.publisher || "",
      summary: offer.summary || "",
      description: offer.description || "",
      source: offer.source || null,
      digest: offer.digest || "",
      toolkits: offer.toolkits || [],
      tools: offer.tools || [],
      requires: offer.requires || [],
      workspace: offer.workspace || null,
      offered: true,
      installed: false,
    });
  }
  for (const installed of extState.installed) {
    const base = byId.get(installed.id) || {};
    byId.set(installed.id, {
      ...base,
      ...installed,
      installed: true,
      offered: Boolean(base.offered),
      toolkits: base.toolkits || [],
      tools: base.tools || [],
      workspace: installed.workspace || base.workspace || null,
    });
  }
  return [...byId.values()].sort((left, right) =>
    String(left.title).localeCompare(String(right.title))
  );
}

function extensionMatchesFilter(entry) {
  const text = extState.filter.trim().toLowerCase();
  if (!text) return true;
  const haystack = [
    entry.id,
    entry.title,
    entry.publisher,
    entry.summary,
    entry.description,
    ...(entry.toolkits || []),
  ]
    .join(" ")
    .toLowerCase();
  return haystack.includes(text);
}

function extensionInstallOptions(entry) {
  const bundled = extState.available.find((item) => item.id === entry.id);
  const matching = bundled && entry.digest && bundled.digest === entry.digest ? bundled : null;
  return { bundled: matching, url: entry.source || null };
}

function extButton(label, onClick, className = "") {
  const button = el("button", className, label);
  button.type = "button";
  button.addEventListener("click", onClick);
  return button;
}

function extBadge(installed) {
  return el("span", `ext-pill ${installed ? "installed" : "available"}`, installed ? "Installed" : "Available");
}

function extensionCard(entry) {
  const card = el("article", `ext-card${entry.installed ? " installed" : ""}`);
  // The card is a logo, a name and one action: the section it sits in says
  // what kind of extension it is. What it needs and what it does stay on the
  // hover title rather than becoming a paragraph in the library.
  const needs = (entry.requires || [])
    .map((item) => item && item.name)
    .filter(Boolean);
  const details = [
    entry.summary || entry.description || "",
    needs.length ? `Needs ${needs.join(", ")} on this computer.` : "",
  ]
    .filter(Boolean)
    .join("\n");
  if (details) card.title = details;

  const mark = el("div", "ext-card-mark");
  mark.append(extensionLogo(entry));
  card.append(mark);

  const body = el("div", "ext-card-body");
  const title = el("div", "ext-card-title");
  title.append(el("span", null, entry.title), extBadge(entry.installed));
  body.append(title);

  const foot = el("div", "ext-card-foot");
  if (entry.installed) {
    const remove = extButton("Uninstall", () => extensionsRemove(entry.id), "ext-button");
    remove.setAttribute("aria-label", `Uninstall ${entry.title}`);
    if (extState.busy === entry.id) remove.disabled = true;
    foot.append(remove);
  } else {
    const { bundled, url } = extensionInstallOptions(entry);
    const install = extButton(
      extState.busy === entry.id ? "Installing…" : "Install",
      () => {
        if (bundled) extensionsInstallCatalog(entry.id);
        else if (url) extensionsInstallRequest({ source: url }, null);
      },
      "ext-button primary"
    );
    install.setAttribute("aria-label", `Install ${entry.title}`);
    if (!bundled && !url) {
      install.disabled = true;
      install.title = "This extension has no download address on this machine.";
    }
    if (extState.busy === entry.id) install.disabled = true;
    foot.append(install);
  }
  body.append(foot);
  card.append(body);
  return card;
}

function extensionsSection(label, entries) {
  const section = el("section", "ext-section");
  const heading = el("div", "ext-section-head");
  heading.append(el("span", "ext-section-title", label));
  heading.append(el("span", "ext-section-count", String(entries.length)));
  section.append(heading);
  const grid = el("div", "ext-grid");
  for (const entry of entries) grid.append(extensionCard(entry));
  section.append(grid);
  return section;
}

function extPendingNotice(pending) {
  const box = el("div", "ext-pending");
  const body = el("div", "ext-pending-body");
  body.append(
    el("div", "ext-pending-title", "Trust this publisher?"),
    el(
      "p",
      null,
      `This bundle is signed by ${pending.publisher || "an unnamed publisher"}. ` +
        "Install it only if you trust that key to put programs on this machine."
    ),
    el("div", "ext-fingerprint", `key fingerprint: ${pending.fingerprint}`)
  );
  box.append(body);
  const actions = el("div", "ext-pending-actions");
  actions.append(
    extButton("Trust and install", () =>
      extensionsInstallRequest(pending.request, pending.fingerprint)
    ),
    extButton("Cancel", () => {
      extState.pending = null;
      extensionsPaint();
    })
  );
  box.append(actions);
  return box;
}

function extensionsPaintRail() {
  const list = $("extensions-list");
  if (!list) return;
  list.replaceChildren();
  const entries = extensionsEntries();
  const counts = {
    all: entries.length,
    installed: entries.filter((entry) => entry.installed).length,
    available: entries.filter((entry) => !entry.installed).length,
  };
  const filters = [
    ["all", "All extensions"],
    ["installed", "Installed"],
    ["available", "Available"],
  ];
  for (const [id, label] of filters) {
    const row = el("div", `row ext-filter-row${extState.status === id ? " current" : ""}`);
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.setAttribute("aria-pressed", extState.status === id ? "true" : "false");
    const press = () => {
      extState.status = id;
      extensionsPaint();
    };
    row.addEventListener("click", press);
    row.addEventListener("keydown", (event) => {
      if (event.target !== row) return;
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        press();
      }
    });
    row.append(el("span", "dot"), el("span", "ext-filter-name", label));
    row.append(el("span", "ext-filter-count", String(counts[id])));
    list.append(row);
  }
}

function extensionsPaint() {
  if (!extState.open) return;
  extensionsPaintRail();
  const content = $("extensions-content");
  if (!content) return;
  content.replaceChildren();

  const head = el("div", "tasks-head ext-head");
  const titleRow = el("div", "tasks-title-row");
  titleRow.append(el("h1", "tasks-title", "Extensions"));
  head.append(titleRow);
  const sub = el("div", "tasks-sub");
  sub.append(
    el(
      "span",
      null,
      "Add toolkits, tools and workspace UIs. Enabling a toolkit and granting its tools happens in Manage Neuman."
    )
  );
  head.append(sub);
  content.append(head);

  if (extState.message) content.append(el("p", "ext-note", extState.message));
  if (extState.error) content.append(el("p", "ext-error", extState.error));
  if (extState.pending) content.append(extPendingNotice(extState.pending));

  const entries = extensionsEntries()
    .filter(extensionMatchesFilter)
    .filter((entry) => {
      if (extState.status === "installed") return entry.installed;
      if (extState.status === "available") return !entry.installed;
      return true;
    });

  if (!entries.length) {
    content.append(
      el(
        "p",
        "ext-empty",
        extState.filter
          ? "No extension matches that search."
          : "No extensions are available to this account."
      )
    );
    return;
  }
  // A program integration is a toolkit; an extension that draws its own
  // workspace is a workspace. Grouping by what it contributes keeps the
  // library self-describing without a paragraph on every card.
  const sections = [
    ["Toolkits", entries.filter((entry) => !entry.workspace)],
    ["Workspaces", entries.filter((entry) => entry.workspace)],
  ];
  for (const [label, group] of sections) {
    if (group.length) content.append(extensionsSection(label, group));
  }
}

async function extensionsInstallRequest(request, trust) {
  extState.message = "";
  extState.error = "";
  try {
    await api("POST", "/api/local/extensions/install", { ...request, trust: trust || null });
    extState.pending = null;
    extState.message = "Installed on this machine. The client is reconnecting to advertise its tools.";
    await extensionsRefresh();
  } catch (error) {
    if (error.code === "untrusted_key" && error.payload) {
      extState.pending = {
        request,
        fingerprint: error.payload.fingerprint,
        publisher: error.payload.publisher || "",
        detail: error.message,
      };
    } else {
      extState.error = error.message;
    }
  }
  extensionsPaint();
}

async function extensionsInstallCatalog(extensionId) {
  extState.message = "";
  extState.error = "";
  extState.busy = extensionId;
  extensionsPaint();
  try {
    await api("POST", "/api/local/extensions/install", { catalog: extensionId });
    extState.message = "Installed on this machine. The client is reconnecting to advertise its tools.";
    await extensionsRefresh();
  } catch (error) {
    extState.error = error.message;
  } finally {
    extState.busy = null;
    extensionsPaint();
  }
}

async function extensionsRemove(extensionId) {
  if (!window.confirm(`Remove the ${extensionId} extension from this machine?`)) return;
  extState.message = "";
  extState.error = "";
  extState.busy = extensionId;
  extensionsPaint();
  try {
    await api("POST", "/api/local/extensions/remove", { id: extensionId });
    extState.message = "Removed. The client is reconnecting.";
    await extensionsRefresh();
  } catch (error) {
    extState.error = error.message;
  } finally {
    extState.busy = null;
    extensionsPaint();
  }
}

function extensionsInstallFromFile() {
  const picker = document.createElement("input");
  picker.type = "file";
  picker.accept = ".tar.gz,.tgz,application/gzip";
  picker.addEventListener("change", () => {
    const file = picker.files && picker.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const bytes = new Uint8Array(reader.result);
      let binary = "";
      const step = 0x8000;
      for (let index = 0; index < bytes.length; index += step) {
        binary += String.fromCharCode(...bytes.subarray(index, index + step));
      }
      extensionsInstallRequest({ archive: btoa(binary) }, null);
    };
    reader.onerror = () => {
      extState.error = "The chosen file could not be read.";
      extensionsPaint();
    };
    reader.readAsArrayBuffer(file);
  });
  picker.click();
}

function extensionsNew() {
  extensionsInstallFromFile();
}
