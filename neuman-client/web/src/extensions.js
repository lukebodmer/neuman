"use strict";

// Extensions and their panels, inside the chat window (D150, D151).
//
// The rail's foot gets an Extensions entry. Extensions is a rail mode like
// Tasks: the rail holds a searchable extension list with an Overview row, the
// main region shows the overview, an extension's detail, or its panel, and the
// Tasks entry stays in the footer alongside Sessions. The client draws
// everything from data, and no extension code ever runs in this page.

const extState = {
  open: false,
  view: "catalog",
  selected: null,
  filter: "",
  sessionsFilter: "",
  offered: [],
  installed: [],
  available: [],
  panel: null, // {extension, title}
  files: [],
  showAllFindings: false,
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
  if (extState.open) extPaint();
}

function extensionsIsOpen() {
  return extState.open;
}

function panelOpen() {
  if (typeof tasksIsOpen === "function" && tasksIsOpen()) tasksClose();
  if (!extState.open) extState.sessionsFilter = $("sessions-filter").value;
  extState.open = true;
  document.body.classList.add("panel-mode");
  $("tasks-view").classList.add("hidden");
  $("tasks-dock").classList.add("hidden");
  $("tasks-list").classList.add("hidden");
  $("panel-view").classList.remove("hidden");
  // The rail becomes the Extensions list, modelled on the Tasks rail: brand
  // and mode, the search and New act belong to this list, and the session list
  // gives way. Tasks stays in the footer; Sessions is the way back to chat.
  $("sessions-list").classList.add("hidden");
  $("extensions-list").classList.remove("hidden");
  $("tasks-link").classList.remove("hidden");
  $("sessions-link").classList.remove("hidden");
  $("rail-mode").textContent = "Extensions";
  $("rail-mode").classList.remove("hidden");
  const filter = $("sessions-filter");
  filter.value = extState.filter;
  filter.placeholder = "Search extensions…";
  filter.setAttribute("aria-label", "Search extensions");
  $("new-label").textContent = "Install extension";
}

function panelClose() {
  if (!extState.open) return;
  extState.open = false;
  document.body.classList.remove("panel-mode");
  $("panel-view").classList.add("hidden");
  $("panel-content").replaceChildren();
  $("panel-view").classList.remove("wide");
  $("extensions-list").classList.add("hidden");
  $("sessions-list").classList.remove("hidden");
  $("sessions-link").classList.add("hidden");
  $("rail-mode").classList.add("hidden");
  $("new-label").textContent = "New session";
  const filter = $("sessions-filter");
  filter.value = extState.sessionsFilter;
  filter.placeholder = "Search sessions…";
  filter.setAttribute("aria-label", "Search sessions");
  extState.view = "catalog";
  extState.selected = null;
  extState.panel = null;
  extState.files = [];
  extState.showAllFindings = false;
}

function extensionsOverview() {
  panelOpen();
  extState.view = "catalog";
  extState.selected = null;
  extState.panel = null;
  extState.pending = null;
  extState.message = "";
  extState.error = "";
  extPaint();
}

async function extensionsShowCatalog() {
  panelOpen();
  extState.view = "catalog";
  extState.selected = null;
  extState.panel = null;
  extState.pending = null;
  extState.message = "";
  extState.error = "";
  extPaint();
  await extensionsRefresh();
}

function extensionsShowExtension(extensionId) {
  panelOpen();
  extState.view = "catalog";
  extState.selected = extensionId;
  extState.panel = null;
  extState.message = "";
  extState.error = "";
  extPaint();
  extensionsRefresh();
}

function extensionsFilter(text) {
  extState.filter = text;
  extensionsPaintRail();
}

function extensionsNew() {
  installExtensionDialog();
}

async function extensionsShowPanel(extensionId, title) {
  panelOpen();
  extState.view = "panel";
  extState.selected = extensionId;
  extState.panel = { extension: extensionId, title };
  extState.files = [];
  extState.showAllFindings = false;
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

function extensionsPressable(node, onPress) {
  node.tabIndex = 0;
  node.setAttribute("role", "button");
  node.addEventListener("click", onPress);
  node.addEventListener("keydown", (event) => {
    if (event.target !== node) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onPress(event);
    }
  });
  return node;
}

function extButton(label, onClick, className = "") {
  const button = el("button", className, label);
  button.type = "button";
  button.addEventListener("click", onClick);
  return button;
}

function extensionsEntries() {
  const byId = new Map();
  for (const offer of extState.offered) {
    byId.set(offer.id, {
      id: offer.id,
      title: offer.title || offer.id,
      version: offer.version || "",
      publisher: offer.publisher || "",
      license: offer.license || "",
      summary: offer.summary || "",
      description: offer.description || "",
      panel: offer.panel || null,
      fingerprint: offer.fingerprint || "",
      digest: offer.digest || "",
      homepage: offer.homepage || null,
      source: offer.source || null,
      toolkits: offer.toolkits || [],
      tools: offer.tools || [],
      installed: false,
    });
  }
  for (const installed of extState.installed) {
    const base = byId.get(installed.id) || {};
    byId.set(installed.id, {
      ...base,
      ...installed,
      installed: true,
      toolkits: base.toolkits || [],
      tools: base.tools || [],
    });
  }
  return [...byId.values()].sort((left, right) =>
    String(left.title).localeCompare(String(right.title))
  );
}

function extensionInstallOptions(entry) {
  const bundled = extState.available.find((item) => item.id === entry.id);
  const matching = bundled && entry.digest && bundled.digest === entry.digest ? bundled : null;
  return { bundled: matching, url: entry.source || null };
}

function extensionPanelOffered(entry) {
  return Boolean(
    entry.installed &&
      entry.panel &&
      (entry.toolkits || []).includes(entry.panel.toolkit)
  );
}

function extensionsSection(label, children) {
  const section = el("section", "tasks-section");
  section.append(el("div", "tasks-label", label), ...children);
  return section;
}

function extensionNotice(entry) {
  const row = extensionsPressable(
    el("div", `tasks-notice tone-${entry.installed ? "ok" : "live"}`),
    () => extensionsShowExtension(entry.id)
  );
  const title = el("span", "tasks-notice-title", entry.title);
  const meta = entry.installed
    ? [entry.version, entry.publisher].filter(Boolean).join(" · ")
    : "offered by the appliance";
  if (meta) title.append(el("span", "dim", ` ${meta}`));
  row.append(
    el("span", "dot"),
    title,
    el("span", "tasks-notice-go", entry.installed ? "Open" : "View")
  );
  const why = entry.summary || entry.description || "";
  if (why) row.append(el("span", "tasks-notice-why", why));
  return row;
}

function extensionRailRow(entry) {
  const row = extensionsPressable(
    el("div", `row ext-rail-row tone-${entry.installed ? "ok" : "live"}`),
    () => extensionsShowExtension(entry.id)
  );
  const current =
    extState.view === "panel"
      ? Boolean(extState.panel && extState.panel.extension === entry.id)
      : extState.selected === entry.id;
  row.classList.toggle("current", current);
  row.append(
    el("span", "dot"),
    el("span", "title", entry.title),
    el("span", "when", entry.installed ? entry.version || "installed" : "available"),
    el("span", "snippet", entry.summary || entry.description || "")
  );
  return row;
}

function extensionsPaintRail() {
  const list = $("extensions-list");
  if (!list) return;
  const rows = [];
  const overview = extensionsPressable(el("div", "row overview"), () => extensionsOverview());
  overview.classList.toggle(
    "current",
    extState.view === "catalog" && !extState.selected
  );
  overview.append(
    extIcon([
      "M4 4h6v6H4z",
      "M14 4h6v6h-6z",
      "M4 14h6v6H4z",
      "M14 14h6v6h-6z",
    ]),
    el("span", "title", "Overview")
  );
  rows.push(overview);

  const query = extState.filter.trim().toLowerCase();
  const entries = extensionsEntries();
  const matches = (entry) =>
    !query ||
    [entry.title, entry.id, entry.publisher, entry.summary, entry.description]
      .filter(Boolean)
      .join(" ")
      .toLowerCase()
      .includes(query);
  const installed = entries.filter((entry) => entry.installed && matches(entry));
  const available = entries.filter((entry) => !entry.installed && matches(entry));
  if (installed.length) {
    rows.push(el("div", "group active", "Installed"));
    for (const entry of installed) rows.push(extensionRailRow(entry));
  }
  if (available.length) {
    rows.push(el("div", "group", "Available"));
    for (const entry of available) rows.push(extensionRailRow(entry));
  }
  if (!installed.length && !available.length) {
    rows.push(
      el(
        "p",
        "tasks-rail-empty",
        entries.length ? "No extension matches." : "No extensions yet."
      )
    );
  }
  list.replaceChildren(...rows);
}

function extPendingNotice(pending) {
  const box = el("div", "ext-pending");
  box.append(
    el("div", "ext-pending-title", "Trust this publisher?"),
    el(
      "p",
      null,
      `This bundle is signed by ${pending.publisher || "an unnamed publisher"}. ` +
        "Install it only if you trust that key to put programs on this machine."
    ),
    el("div", "ext-fingerprint", `key fingerprint: ${pending.fingerprint}`)
  );
  const actions = el("div", "panel-actions");
  actions.append(
    extButton("Trust and install", () => extensionsInstall(pending.source, pending.fingerprint)),
    extButton("Cancel", () => {
      extState.pending = null;
      extPaint();
    })
  );
  box.append(actions);
  return box;
}

function extDetail(entry) {
  const content = $("panel-content");
  content.replaceChildren();
  $("panel-view").classList.remove("wide");
  const head = el("div", "tasks-head");
  const titleRow = el("div", "tasks-title-row");
  titleRow.append(el("h1", "tasks-title", entry.title));
  titleRow.append(
    el(
      "span",
      `tasks-chip tone-${entry.installed ? "ok" : "live"}`,
      entry.installed ? "installed" : "available"
    )
  );
  titleRow.append(el("span", "tasks-spacer"));
  const actions = el("div", "panel-actions");
  const { bundled, url } = extensionInstallOptions(entry);
  if (entry.installed) {
    if (extensionPanelOffered(entry)) {
      actions.append(
        extButton(`Open ${entry.panel.title}`, () =>
          extensionsShowPanel(entry.id, entry.panel.title)
        )
      );
    }
    actions.append(extButton("Remove", () => extensionsRemove(entry.id)));
  } else if (bundled) {
    actions.append(extButton("Install", () => extensionsInstallCatalog(entry.id), "primary"));
  } else if (url) {
    actions.append(extButton("Install", () => extensionsInstall(url, null), "primary"));
  }
  titleRow.append(actions);
  head.append(titleRow);

  const sub = el("div", "tasks-sub");
  sub.append(el("span", null, `by ${entry.publisher || "unknown publisher"}`));
  if (entry.license) sub.append(el("span", null, entry.license));
  if (entry.homepage) {
    const link = el("a", "ext-home", entry.homepage.replace(/^https:\/\//, ""));
    link.href = entry.homepage;
    link.target = "_blank";
    link.rel = "noreferrer";
    sub.append(link);
  }
  head.append(sub);
  content.append(head);
  if (extState.message) content.append(el("p", "ext-note", extState.message));
  if (extState.error) content.append(el("p", "ext-error", extState.error));
  if (extState.pending) content.append(extPendingNotice(extState.pending));
  const prose = entry.description || entry.summary || "";
  if (prose) content.append(el("p", "ext-detail-desc", prose));

  const fields = el("dl", "tasks-fields inset");
  const addField = (label, value, className) => {
    fields.append(el("dt", null, label), el("dd", className || null, value));
  };
  addField("Version", entry.version || "—");
  addField("Publisher", entry.publisher || "unknown");
  addField("License", entry.license || "—");
  if (entry.panel) {
    addField("Client panel", `${entry.panel.title} (toolkit ${entry.panel.toolkit})`);
  }
  const fingerprint = el("dd", "mono", entry.fingerprint || "—");
  fields.append(el("dt", null, "Signing key"), fingerprint);
  if ((entry.toolkits || []).length) {
    const list = el("dd");
    const chips = el("div", "tasks-chips");
    for (const id of entry.toolkits) chips.append(el("span", "tasks-tag", id));
    list.append(chips);
    fields.append(el("dt", null, "Toolkits"), list);
  }
  if ((entry.tools || []).length) {
    const list = el("dd");
    const chips = el("div", "tasks-chips");
    for (const id of entry.tools) chips.append(el("span", "tasks-tag", id));
    list.append(chips);
    fields.append(el("dt", null, "Tools"), list);
  }
  content.append(extensionsSection("Details", [fields]));

  if (!entry.installed && !bundled && !url) {
    content.append(
      el(
        "p",
        "ext-note",
        "This extension has no download address and is not bundled with this client. " +
          "Install it from a file on this machine: neuman-client extension install <bundle>"
      )
    );
  }
}

function extCatalog() {
  const content = $("panel-content");
  content.replaceChildren();
  $("panel-view").classList.remove("wide");
  const entries = extensionsEntries();
  const installed = entries.filter((entry) => entry.installed);
  const available = entries.filter((entry) => !entry.installed);

  const head = el("div", "tasks-head");
  const titleRow = el("div", "tasks-title-row");
  titleRow.append(el("h1", "tasks-title", "Extensions"));
  head.append(titleRow);
  const sub = el("div", "tasks-sub");
  sub.append(
    el("span", null, "Installed on this machine and signed by their publisher."),
    el("span", null, "Only extensions your operator enabled and granted to you are offered.")
  );
  head.append(sub);
  content.append(head);
  if (extState.message) content.append(el("p", "ext-note", extState.message));
  if (extState.error) content.append(el("p", "ext-error", extState.error));
  if (extState.pending) content.append(extPendingNotice(extState.pending));

  const stats = el("div", "tasks-stats");
  const panelCount = installed.filter((entry) => entry.panel).length;
  for (const [value, label] of [
    [String(installed.length), "installed"],
    [String(available.length), "offered by the appliance"],
    [String(panelCount), `panel${panelCount === 1 ? "" : "s"}`],
    [String(extState.available.length), "bundled with this client"],
  ]) {
    const stat = el("div", "tasks-stat");
    stat.append(el("b", null, value), el("span", null, label));
    stats.append(stat);
  }
  content.append(stats);

  if (!entries.length) {
    const empty = el("div", "tasks-empty");
    empty.append(
      el(
        "p",
        null,
        "Extensions add toolkits, tools and panels to Neuman. The appliance offers the ones " +
          "shipped with its release; install one to run its tools on this computer."
      )
    );
    empty.append(extButton("Install from file", () => installExtensionDialog(), "primary"));
    content.append(empty);
    return;
  }
  if (installed.length) {
    content.append(extensionsSection("Installed", installed.map(extensionNotice)));
  }
  if (available.length) {
    content.append(extensionsSection("Available", available.map(extensionNotice)));
  }
}

const EXT_SEVERITY = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };
const EXT_RISKY_SERVICES = new Set([
  "ssh",
  "smb",
  "microsoft-ds",
  "netbios-ssn",
  "ms-wbt-server",
  "rdp",
  "telnet",
  "ftp",
  "rtsp",
  "vnc",
]);

function extIcon(paths) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.7");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  for (const d of paths) {
    const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
    path.setAttribute("d", d);
    svg.appendChild(path);
  }
  return svg;
}

function extWhen(iso) {
  if (!iso) return "";
  const stamp = Date.parse(iso);
  if (!Number.isFinite(stamp)) return "";
  const seconds = Math.max(0, (Date.now() - stamp) / 1000);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

function extJsonReport(file) {
  if (!file || file.media_type !== "application/json") return null;
  try {
    const data = JSON.parse(file.text);
    return data && typeof data === "object" ? data : null;
  } catch {
    return null;
  }
}

function extSeverity(finding) {
  const raw = String((finding && finding.severity) || "info").toLowerCase();
  return Object.prototype.hasOwnProperty.call(EXT_SEVERITY, raw) ? raw : "info";
}

function extFindingHostName(finding) {
  const target = String((finding && finding.matched_at) || "").trim();
  if (!target) return null;
  try {
    return new URL(target).hostname.toLowerCase();
  } catch {
    const bare = target.replace(/^[a-z][a-z0-9+.-]*:\/\//i, "").split(/[/:]/)[0];
    return bare ? bare.toLowerCase() : null;
  }
}

function extFindingOnHost(finding, host) {
  const name = extFindingHostName(finding);
  if (!name) return false;
  const names = [host.address, ...(host.hostnames || [])]
    .filter(Boolean)
    .map((value) => String(value).toLowerCase());
  return names.includes(name);
}

function extServiceName(port) {
  return port.service ? String(port.service) : String(port.protocol || "tcp");
}

function extRiskyPort(port) {
  return EXT_RISKY_SERVICES.has(extServiceName(port).toLowerCase());
}

function extHostName(host) {
  return (host.hostnames && host.hostnames[0]) || host.address || "unknown host";
}

function extAskScan(tool, targets) {
  const input = $("input");
  if (!input) return;
  const fallback = tool === "net_scan" ? "192.168.1.0/24" : "https://example.lan";
  const target = Array.isArray(targets) && targets.length ? targets[0] : fallback;
  panelClose();
  input.value =
    tool === "net_scan"
      ? `Use net_scan to scan ${target}.`
      : `Use vuln_scan to check ${target}.`;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.focus();
}

function extStat(label, value, detail, tone) {
  const stat = el("div", "ext-stat");
  const heading = el("div", `ext-stat-label ${tone || ""}`.trim());
  heading.append(el("i"), document.createTextNode(label));
  stat.append(
    heading,
    el("strong", tone || "", String(value)),
    el("small", null, detail)
  );
  return stat;
}

function extFindingRow(finding, generatedAt) {
  const severity = extSeverity(finding);
  const row = el("div", "ext-finding");
  row.append(el("span", `ext-sev ${severity}`, severity.toUpperCase()));
  const main = el("div", "ext-finding-main");
  main.append(el("div", "ext-finding-title", finding.name || finding.template || "Finding"));
  const meta = ["Nuclei", finding.template, generatedAt ? extWhen(generatedAt) : ""].filter(Boolean);
  main.append(el("div", "ext-finding-meta", meta.join(" · ")));
  row.append(main);
  if (finding.matched_at) {
    row.append(el("div", "ext-finding-target", String(finding.matched_at)));
  }
  return row;
}

function extDeviceRow(host, findings) {
  const row = el("div", "ext-device");
  const identity = el("div", "ext-host");
  const mark = el("div", "ext-host-mark");
  mark.append(
    extIcon([
      "M5 4h14v7H5z",
      "M5 13h14v7H5z",
      "M8 7.5h.01M8 16.5h.01",
    ])
  );
  const text = el("div");
  text.append(el("strong", null, extHostName(host)));
  const address =
    host.hostnames && host.hostnames.length && host.address
      ? String(host.address)
      : String(host.address_type || "");
  if (address) text.append(el("span", null, address));
  identity.append(mark, text);

  const ports = el("div", "ext-ports");
  const hostPorts = Array.isArray(host.ports) ? host.ports : [];
  if (!hostPorts.length) {
    ports.append(el("span", "ext-port none", "no open ports"));
  } else {
    for (const port of hostPorts.slice(0, 8)) {
      const chip = el("span", `ext-port${extRiskyPort(port) ? " risky" : ""}`);
      chip.append(el("b", null, String(port.port)), `/${extServiceName(port)}`);
      ports.append(chip);
    }
    if (hostPorts.length > 8) {
      ports.append(el("span", "ext-port none", `+${hostPorts.length - 8} more`));
    }
  }

  const hostFindings = findings.filter((finding) => extFindingOnHost(finding, host));
  const side = el("div", "ext-device-side");
  if (hostFindings.length) {
    const worst = hostFindings
      .map(extSeverity)
      .sort((left, right) => EXT_SEVERITY[left] - EXT_SEVERITY[right])[0];
    side.append(
      el(
        "span",
        "ext-finding-count",
        `${hostFindings.length} finding${hostFindings.length === 1 ? "" : "s"}`
      )
    );
    side.append(el("span", `ext-dot ${worst === "medium" ? "medium" : "high"}`));
  } else {
    side.append(el("span", "ext-finding-count clean", "no findings"));
    side.append(el("span", "ext-dot"));
  }
  row.append(identity, ports, side);
  return row;
}

function extRawFiles(files) {
  const details = el("details", "ext-raw");
  details.append(el("summary", null, `Raw report files (${files.length})`));
  for (const file of files) {
    const report = el("div", "ext-raw-file");
    report.append(el("h3", null, file.name));
    if (file.media_type === "text/markdown") {
      const body = el("div", "ext-report-body");
      renderMarkdown(file.text, body);
      report.append(body);
    } else {
      report.append(el("pre", null, file.text));
    }
    details.append(report);
  }
  return details;
}

function extDashboard(net, vuln, files) {
  const nodes = [];
  const hosts = net && Array.isArray(net.hosts) ? net.hosts : [];
  const findings = vuln && Array.isArray(vuln.findings) ? vuln.findings : [];
  const ports = [];
  for (const host of hosts) {
    for (const port of Array.isArray(host.ports) ? host.ports : []) {
      ports.push({ ...port, host });
    }
  }
  const counts = { critical: 0, high: 0, medium: 0, low: 0, info: 0 };
  for (const finding of findings) counts[extSeverity(finding)] += 1;
  const highRisk = counts.critical + counts.high;
  const lastScan =
    [net && net.generated_at, vuln && vuln.generated_at]
      .filter(Boolean)
      .sort()
      .at(-1) || "";

  const stats = el("div", "ext-stats");
  stats.append(
    extStat(
      "Devices online",
      hosts.length,
      net ? "hosts responded" : "no network scan yet",
      ""
    ),
    extStat(
      "Open services",
      ports.length,
      ports.length ? `${new Set(ports.map(extServiceName)).size} service types` : "none found",
      ""
    ),
    extStat(
      "High-risk findings",
      highRisk,
      findings.length
        ? `${counts.critical} critical · ${counts.high} high · ${counts.medium} medium · ${counts.low + counts.info} low`
        : vuln
          ? "none in the last web scan"
          : "no web scan yet",
      highRisk ? "bad" : ""
    ),
    extStat(
      "Freshness",
      lastScan ? extWhen(lastScan) : "never",
      "since the latest scan",
      ""
    )
  );
  nodes.push(stats);

  const attention = el("section", "ext-section");
  const attentionHead = el("div", "ext-section-head");
  attentionHead.append(el("h2", null, "Needs attention"));
  if (findings.length) {
    attentionHead.append(
      el(
        "span",
        "ext-aside",
        `${counts.critical + counts.high} high · ${counts.medium} medium · ${counts.low + counts.info} low`
      )
    );
  }
  attention.append(attentionHead);
  const list = el("div", "ext-findings");
  if (!findings.length) {
    list.append(
      el(
        "div",
        "ext-empty-row",
        vuln
          ? "No web findings in the last scan."
          : "No web scan yet. Ask Neuman to run vuln_scan on a URL to check it."
      )
    );
  } else {
    const sorted = findings
      .map((finding) => ({ finding, severity: extSeverity(finding) }))
      .sort((left, right) => EXT_SEVERITY[left.severity] - EXT_SEVERITY[right.severity]);
    const limit = 5;
    const shown = extState.showAllFindings ? sorted : sorted.slice(0, limit);
    for (const item of shown) list.append(extFindingRow(item.finding, vuln.generated_at));
    if (sorted.length > limit) {
      const more = el(
        "button",
        "ext-more",
        extState.showAllFindings
          ? "Show fewer"
          : `View all ${sorted.length} findings →`
      );
      more.type = "button";
      more.onclick = () => {
        extState.showAllFindings = !extState.showAllFindings;
        extPaint();
      };
      list.append(more);
    }
  }
  attention.append(list);
  nodes.push(attention);

  const grid = el("div", "ext-dash-grid");

  const devices = el("section", "ext-dash-card");
  const devicesHead = el("div", "ext-dash-card-head");
  devicesHead.append(el("h2", null, "Devices"), el("span", "ext-aside", `${hosts.length} online`));
  devices.append(devicesHead);
  if (!net) {
    devices.append(
      el("div", "ext-empty-row", "No network scan yet. Ask Neuman to run net_scan on a subnet or host.")
    );
  } else if (!hosts.length) {
    devices.append(el("div", "ext-empty-row", "No hosts answered in the last network scan."));
  } else {
    for (const host of hosts) devices.append(extDeviceRow(host, findings));
  }
  grid.append(devices);

  const side = el("div", "ext-dash-side");

  const surface = el("section", "ext-dash-card");
  const surfaceHead = el("div", "ext-dash-card-head");
  surfaceHead.append(
    el("h2", null, "Attack surface"),
    el("span", "ext-aside", `${ports.length} service${ports.length === 1 ? "" : "s"}`)
  );
  surface.append(surfaceHead);
  if (!ports.length) {
    surface.append(el("div", "ext-empty-row", "No open services in the last network scan."));
  } else {
    const byService = new Map();
    for (const port of ports) {
      const name = extServiceName(port);
      byService.set(name, (byService.get(name) || 0) + 1);
    }
    const sortedServices = [...byService.entries()].sort(
      (left, right) => right[1] - left[1] || left[0].localeCompare(right[0])
    );
    const top = Math.max(...sortedServices.map((entry) => entry[1]));
    const serviceList = el("div", "ext-service-list");
    for (const [name, count] of sortedServices.slice(0, 6)) {
      const row = el("div", "ext-service-row");
      const bar = el("div", "ext-bar");
      const fill = el("i");
      fill.style.width = `${Math.round((count / top) * 100)}%`;
      bar.append(fill);
      row.append(el("span", null, name), bar, el("b", null, String(count)));
      serviceList.append(row);
    }
    surface.append(serviceList);
    const remote = ports.filter(extRiskyPort);
    const callout = el("div", `ext-callout ${remote.length ? "warn" : "ok"}`);
    if (remote.length) {
      callout.append("Remote access exposed on ");
      callout.append(
        el(
          "b",
          null,
          remote
            .slice(0, 3)
            .map((port) => `${extHostName(port.host)}:${port.port}`)
            .join(", ")
        )
      );
      callout.append(". Restrict these services or disable them if they are not needed.");
    } else {
      callout.append("No remote-access services found in the last scan.");
    }
    surface.append(callout);
  }
  side.append(surface);

  const coverage = el("section", "ext-dash-card");
  const coverageHead = el("div", "ext-dash-card-head");
  coverageHead.append(el("h2", null, "Scan coverage"));
  coverage.append(coverageHead);
  const coverageBody = el("div", "ext-coverage");
  if (net) {
    const row = el("div", "ext-coverage-row");
    row.append(
      el("span", null, "Network"),
      el("b", null, (net.targets || []).join(", ") || "—"),
      el("time", null, extWhen(net.generated_at))
    );
    coverageBody.append(row);
  }
  if (vuln) {
    const row = el("div", "ext-coverage-row");
    const targets = vuln.targets || [];
    row.append(
      el("span", null, "Web"),
      el("b", null, targets.length ? `${targets.length} URL${targets.length === 1 ? "" : "s"}` : "—"),
      el("time", null, extWhen(vuln.generated_at))
    );
    coverageBody.append(row);
  }
  const summaryRow = el("div", "ext-coverage-row");
  summaryRow.append(
    el("span", null, "Coverage"),
    el(
      "b",
      null,
      `${hosts.length} device${hosts.length === 1 ? "" : "s"} · ${ports.length} service${ports.length === 1 ? "" : "s"} · ${findings.length} finding${findings.length === 1 ? "" : "s"}`
    )
  );
  coverageBody.append(summaryRow);
  coverage.append(coverageBody);
  const hint = el("p", "ext-hint");
  hint.append("To refresh, ask Neuman in chat: ");
  hint.append(
    el("code", null, `Use net_scan on ${(net && net.targets && net.targets[0]) || "192.168.1.0/24"}`),
    " or ",
    el("code", null, "Use vuln_scan on https://…"),
    "."
  );
  coverage.append(hint);
  side.append(coverage);

  grid.append(side);
  nodes.push(grid);
  nodes.push(extRawFiles(files));
  return nodes;
}

function extPanel() {
  const content = $("panel-content");
  content.replaceChildren();
  const panel = extState.panel;
  if (!panel) return;
  const parsed = extState.files.map((file) => ({ file, data: extJsonReport(file) }));
  const net = (parsed.find((entry) => entry.data && entry.data.tool === "net_scan") || {}).data || null;
  const vuln = (parsed.find((entry) => entry.data && entry.data.tool === "vuln_scan") || {}).data || null;
  const dashboard = Boolean(net || vuln);
  $("panel-view").classList.toggle("wide", dashboard);

  const head = el("div", "tasks-head");
  const titleRow = el("div", "tasks-title-row");
  titleRow.appendChild(el("h1", "tasks-title", panel.title));
  titleRow.appendChild(el("span", "tasks-spacer"));
  const actions = el("div", "panel-actions");
  if (panel.extension === "security") {
    actions.appendChild(extButton("New scan", () => extAskScan("net_scan", net && net.targets)));
    actions.appendChild(extButton("Scan URLs", () => extAskScan("vuln_scan", vuln && vuln.targets)));
  }
  actions.appendChild(
    extButton("Refresh", () => extensionsShowPanel(panel.extension, panel.title))
  );
  titleRow.appendChild(actions);
  head.appendChild(titleRow);
  if (dashboard) {
    const last = [net && net.generated_at, vuln && vuln.generated_at]
      .filter(Boolean)
      .sort()
      .at(-1);
    const target = net && net.targets && net.targets.length ? net.targets[0] : "";
    const sub = el("div", "tasks-sub");
    sub.appendChild(
      el(
        "span",
        null,
        `Network health${target ? ` for ${target}` : ""}${last ? ` · last scan ${extWhen(last)}` : ""}`
      )
    );
    head.appendChild(sub);
  }
  content.appendChild(head);
  if (extState.error) {
    content.appendChild(el("p", "ext-error", extState.error));
    return;
  }
  if (!extState.files.length) {
    const empty = el("div", "ext-empty");
    const mark = el("div", "ext-empty-icon");
    mark.append(
      extIcon([
        "M12 3l7 3v5.4c0 4.3-2.9 7.7-7 9.6-4.1-1.9-7-5.3-7-9.6V6z",
        "M9 12l2 2 4-4",
      ])
    );
    empty.append(
      mark,
      el("p", null, "No reports yet. Ask Neuman to scan your network or check a URL."),
      el("p", "ext-note", "The results will appear here after the scan completes.")
    );
    content.appendChild(empty);
    return;
  }
  if (dashboard) {
    for (const node of extDashboard(net, vuln, extState.files)) content.appendChild(node);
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
  if (
    extState.view !== "panel" &&
    extState.selected &&
    !extensionsEntries().some((item) => item.id === extState.selected)
  ) {
    extState.selected = null;
  }
  extensionsPaintRail();
  if (extState.view === "panel") {
    extPanel();
    return;
  }
  const entry = extState.selected
    ? extensionsEntries().find((item) => item.id === extState.selected)
    : null;
  if (entry) extDetail(entry);
  else extCatalog();
}

$("extensions-link").addEventListener("click", () => extensionsShowCatalog());
$("sessions-link").addEventListener("click", () => panelClose());
