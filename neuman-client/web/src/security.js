"use strict";

// The Security workspace: the built-in home for security state (D157).
//
// Today it draws the Security extension's reports from this machine's
// extension data directory, the same data-only renderer the extension panel
// used (D155). The workspace lives in the core UI so it does not disappear when
// a scanner pack is uninstalled; the reports themselves are still the
// extension's files, and no extension code runs in this page.
//
// The dashboard sits above an ordinary Neuman chat anchored to this workspace
// (D168): the same `#log`, `#queued` and `#context` elements the Tasks workspace
// borrows (D167), in a bounded card. The card's header and suggested prompts
// are this workspace's chrome; framing, streaming, tool cards and the composer
// stay the shared chat window's.

const SEC_SECURITY_ID = "security";
// One bounded snapshot of the latest reports goes with each turn (D168). The
// server caps the wire field too; trimming here keeps the prompt useful instead
// of rejected when a scan found hundreds of hosts or findings.
const SEC_SNAPSHOT_MAX = 24000;
const SEC_SNAPSHOT_HARD_MAX = 32768;
const SEC_SEVERITY = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };
const SEC_RISKY_SERVICES = new Set([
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

const securityChat = {
  ctx: null,
  sessionId: null,
  token: 0,
  folded: false,
  files: [],
};

// The workspace's chat list is separate from the chat that is currently
// attached: a refresh can replace the rows while the open card keeps its
// session. `request` drops a slow read that lost the race.
const securityRail = { chats: [], request: 0 };

function secWhen(iso) {
  if (!iso) return "";
  const stamp = Date.parse(iso);
  if (!Number.isFinite(stamp)) return "";
  const seconds = Math.max(0, (Date.now() - stamp) / 1000);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

function secJsonReport(file) {
  if (!file || file.media_type !== "application/json") return null;
  try {
    const data = JSON.parse(file.text);
    return data && typeof data === "object" ? data : null;
  } catch {
    return null;
  }
}

function secSeverity(finding) {
  const raw = String((finding && finding.severity) || "info").toLowerCase();
  return Object.prototype.hasOwnProperty.call(SEC_SEVERITY, raw) ? raw : "info";
}

function secFindingHostName(finding) {
  const target = String((finding && finding.matched_at) || "").trim();
  if (!target) return null;
  try {
    return new URL(target).hostname.toLowerCase();
  } catch {
    const bare = target.replace(/^[a-z][a-z0-9+.-]*:\/\//i, "").split(/[/:]/)[0];
    return bare ? bare.toLowerCase() : null;
  }
}

function secFindingOnHost(finding, host) {
  const name = secFindingHostName(finding);
  if (!name) return false;
  const names = [host.address, ...(host.hostnames || [])]
    .filter(Boolean)
    .map((value) => String(value).toLowerCase());
  return names.includes(name);
}

function secServiceName(port) {
  return port.service ? String(port.service) : String(port.protocol || "tcp");
}

function secRiskyPort(port) {
  return SEC_RISKY_SERVICES.has(secServiceName(port).toLowerCase());
}

function secHostName(host) {
  return (host.hostnames && host.hostnames[0]) || host.address || "unknown host";
}

function secReports(files) {
  const parsed = (files || []).map((file) => ({ file, data: secJsonReport(file) }));
  const net =
    (parsed.find((entry) => entry.data && entry.data.tool === "net_scan") || {}).data ||
    null;
  const vuln =
    (parsed.find((entry) => entry.data && entry.data.tool === "vuln_scan") || {}).data ||
    null;
  return { parsed, net, vuln };
}

function secWhenScan(net, vuln) {
  return (
    [net && net.generated_at, vuln && vuln.generated_at]
      .filter(Boolean)
      .sort()
      .at(-1) || ""
  );
}

// Fill the shared composer from a dashboard control. The dashboard's actions and
// suggested questions all land here rather than switching to the Chat
// workspace, so the report the button is about stays on screen behind the
// message being written (D168).
async function securityAsk(text) {
  if (!securityChat.ctx) return;
  if (
    !document.body.classList.contains("security-chat") ||
    !currentView ||
    currentView.sessionId !== securityChat.sessionId
  ) {
    await securityChatSync();
  }
  if (securityChat.folded) securitySetFolded(false);
  const input = $("input");
  if (!input) return;
  input.value = text;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.focus();
}

function securityAskScan(tool, targets) {
  const fallback = tool === "net_scan" ? "192.168.1.0/24" : "https://example.lan";
  const target = Array.isArray(targets) && targets.length ? targets[0] : fallback;
  const prompt =
    tool === "net_scan"
      ? `Use net_scan to scan ${target}.`
      : `Use vuln_scan to check ${target}.`;
  securityAsk(prompt);
}

function secStat(label, value, detail, tone) {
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

function secFindingRow(finding, generatedAt) {
  const severity = secSeverity(finding);
  const item = el("div", "finding-item");
  const row = el("div", "ext-finding");
  row.tabIndex = 0;
  row.setAttribute("role", "button");
  row.setAttribute("aria-expanded", "false");
  row.append(el("span", `ext-sev ${severity}`, severity.toUpperCase()));
  const main = el("div", "ext-finding-main");
  const title = finding.name || finding.template || "Finding";
  main.append(el("div", "ext-finding-title", title));
  const meta = ["Nuclei", finding.template, generatedAt ? secWhen(generatedAt) : ""].filter(Boolean);
  main.append(el("div", "ext-finding-meta", meta.join(" · ")));
  row.append(main);
  if (finding.matched_at) {
    row.append(el("div", "ext-finding-target", String(finding.matched_at)));
  }

  const detail = el("div", "finding-detail");
  const facts = el("div", "finding-facts");
  const addFact = (label, value, mono) => {
    if (!value) return;
    const line = el("div", "finding-fact");
    line.append(el("span", null, label), el(mono ? "code" : "b", null, String(value)));
    facts.append(line);
  };
  addFact("Matched at", finding.matched_at, true);
  addFact("Template", finding.template, true);
  addFact("Type", finding.type, false);
  if (Array.isArray(finding.tags) && finding.tags.length) {
    addFact("Tags", finding.tags.join(", "), false);
  }
  if (facts.childNodes.length) detail.append(facts);
  const ask = el("button", "ask-btn", "Ask Neuman about this →");
  ask.type = "button";
  const question = `Explain the ${severity} finding "${title}"${
    finding.matched_at ? ` at ${finding.matched_at}` : ""
  } and how to fix it.`;
  ask.onclick = (event) => {
    event.stopPropagation();
    securityAsk(question);
  };
  detail.append(ask);

  const toggle = () => {
    const open = item.classList.toggle("open");
    row.setAttribute("aria-expanded", String(open));
  };
  row.onclick = toggle;
  row.onkeydown = (event) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    toggle();
  };
  item.append(row, detail);
  return item;
}

function secDeviceRow(host, findings) {
  const row = el("div", "ext-device");
  const identity = el("div", "ext-host");
  const mark = el("div", "ext-host-mark");
  mark.append(icon("servers"));
  const text = el("div");
  text.append(el("strong", null, secHostName(host)));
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
      const chip = el("span", `ext-port${secRiskyPort(port) ? " risky" : ""}`);
      chip.append(el("b", null, String(port.port)), `/${secServiceName(port)}`);
      ports.append(chip);
    }
    if (hostPorts.length > 8) {
      ports.append(el("span", "ext-port none", `+${hostPorts.length - 8} more`));
    }
  }

  const hostFindings = findings.filter((finding) => secFindingOnHost(finding, host));
  const side = el("div", "ext-device-side");
  if (hostFindings.length) {
    const worst = hostFindings
      .map(secSeverity)
      .sort((left, right) => SEC_SEVERITY[left] - SEC_SEVERITY[right])[0];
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

function secRawFiles(files) {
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

function secDashboard(net, vuln, files, state) {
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
  for (const finding of findings) counts[secSeverity(finding)] += 1;
  const highRisk = counts.critical + counts.high;
  const lastScan =
    [net && net.generated_at, vuln && vuln.generated_at]
      .filter(Boolean)
      .sort()
      .at(-1) || "";

  const stats = el("div", "ext-stats");
  stats.append(
    secStat(
      "Devices online",
      hosts.length,
      net ? "hosts responded" : "no network scan yet",
      ""
    ),
    secStat(
      "Open services",
      ports.length,
      ports.length ? `${new Set(ports.map(secServiceName)).size} service types` : "none found",
      ""
    ),
    secStat(
      "High-risk findings",
      highRisk,
      findings.length
        ? `${counts.critical} critical · ${counts.high} high · ${counts.medium} medium · ${counts.low + counts.info} low`
        : vuln
          ? "none in the last web scan"
          : "no web scan yet",
      highRisk ? "bad" : ""
    ),
    secStat(
      "Freshness",
      lastScan ? secWhen(lastScan) : "never",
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
      .map((finding) => ({ finding, severity: secSeverity(finding) }))
      .sort((left, right) => SEC_SEVERITY[left.severity] - SEC_SEVERITY[right.severity]);
    const limit = 5;
    const shown = state.showAllFindings ? sorted : sorted.slice(0, limit);
    for (const item of shown) list.append(secFindingRow(item.finding, vuln.generated_at));
    if (sorted.length > limit) {
      const more = el(
        "button",
        "ext-more",
        state.showAllFindings
          ? "Show fewer"
          : `View all ${sorted.length} findings →`
      );
      more.type = "button";
      more.onclick = () => {
        state.showAllFindings = !state.showAllFindings;
        state.repaint();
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
    for (const host of hosts) devices.append(secDeviceRow(host, findings));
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
      const name = secServiceName(port);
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
    const remote = ports.filter(secRiskyPort);
    const callout = el("div", `ext-callout ${remote.length ? "warn" : "ok"}`);
    if (remote.length) {
      callout.append("Remote access exposed on ");
      callout.append(
        el(
          "b",
          null,
          remote
            .slice(0, 3)
            .map((port) => `${secHostName(port.host)}:${port.port}`)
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
      el("time", null, secWhen(net.generated_at))
    );
    coverageBody.append(row);
  }
  if (vuln) {
    const row = el("div", "ext-coverage-row");
    const targets = vuln.targets || [];
    row.append(
      el("span", null, "Web"),
      el("b", null, targets.length ? `${targets.length} URL${targets.length === 1 ? "" : "s"}` : "—"),
      el("time", null, secWhen(vuln.generated_at))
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
  const netTarget = (net && net.targets && net.targets[0]) || "192.168.1.0/24";
  hint.append("To refresh, ask Neuman below: ");
  hint.append(
    secPromptControl(`Use net_scan on ${netTarget}`, `Use net_scan to scan ${netTarget}.`),
    " or ",
    secPromptControl(
      "Use vuln_scan on https://…",
      "Use vuln_scan to check https://example.lan."
    ),
    "."
  );
  coverage.append(hint);
  side.append(coverage);

  grid.append(side);
  nodes.push(grid);
  nodes.push(secRawFiles(files));
  return nodes;
}


function secPromptControl(label, prompt) {
  const button = el("button", "ext-prompt", label);
  button.type = "button";
  button.onclick = () => securityAsk(prompt);
  return button;
}

function securityButton(label, onClick, className = "") {
  const button = el("button", className, label);
  button.type = "button";
  button.addEventListener("click", onClick);
  return button;
}

function securityOpenChat(chat) {
  if (!chat || !chat.id || !securityChat.ctx) return;
  const ctx = securityChat.ctx;
  // A chat row can be reached while the Security search is filtering the
  // dashboard; choosing it asks for the scan it belongs to, so the filter that
  // was hiding that dashboard comes off.
  if (ctx.state.filter) {
    ctx.state.filter = "";
    if (typeof workspaceState !== "undefined" && workspaceState.filters) {
      workspaceState.filters[ctx.id] = "";
    }
    const input = $("sessions-filter");
    if (input) input.value = "";
    securityPaint(ctx);
  }
  securityChat.sessionId = chat.id;
  securityChat.folded = false;
  if (workspaceCurrent() === ctx.id) {
    securityPaintRail(ctx);
    securityChatSync();
  } else {
    workspaceSwitch(ctx.id);
  }
}

function securityPaintRail(ctx) {
  const rows = [];
  const overview = el("div", "row ext-filter-row");
  overview.append(
    el("span", `dot${ctx.state.files.length ? " ok" : ""}`),
    el("span", "ext-filter-name", "Overview"),
    el("span", "ext-filter-count", String(ctx.state.files.length))
  );
  rows.push(overview);

  const query = String(ctx.state.filter || "").trim().toLowerCase();
  const chats = securityRail.chats.filter((chat) => {
    if (!query) return true;
    return [chat.title || "", chat.workspace_machine || ""]
      .join(" ")
      .toLowerCase()
      .includes(query);
  });
  if (chats.length) {
    rows.push(el("div", "divide"));
    const head = el("div", "group chats");
    head.append(el("span", null, "Chats"), el("span", "group-note", String(chats.length)));
    rows.push(head);
    for (const chat of chats) rows.push(securityChatRailRow(chat));
  }
  ctx.list.replaceChildren(...rows);
}

function securityChatRailRow(chat) {
  const row = el("div", "row chat-row");
  const open = () => securityOpenChat(chat);
  row.tabIndex = 0;
  row.setAttribute("role", "button");
  row.addEventListener("click", open);
  row.addEventListener("keydown", (event) => {
    if (event.target !== row) return;
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      open();
    }
  });
  const current = Boolean(
    securityChat.sessionId && securityChat.sessionId === chat.id
  );
  row.classList.toggle("current", current);
  if (current) row.setAttribute("aria-current", "page");
  row.append(
    icon("chat"),
    el("span", `title${chat.title ? "" : " untitled"}`, chat.title || "Untitled chat"),
    el("span", "when", secWhen(chat.last_activity || chat.created_at)),
  );
  if (chat.workspace_machine) {
    row.append(
      el("span", "chat-meta", `${chat.workspace_machine} · this computer`)
    );
  }
  return row;
}

async function securityLoadChats(ctx) {
  const request = ++securityRail.request;
  if (!localMachine && typeof loadLink === "function") await loadLink();
  if (request !== securityRail.request) return;
  if (!localMachine) {
    securityRail.chats = [];
    if (workspaceCurrent() === ctx.id) securityPaintRail(ctx);
    return;
  }
  try {
    const data = await api(
      "GET",
      `/api/sessions?scope=workspace&workspace=${encodeURIComponent(ctx.id)}` +
        `&machine=${encodeURIComponent(localMachine)}&sort=used`
    );
    if (request !== securityRail.request) return;
    const chats = (data && data.sessions) || [];
    for (const chat of chats) {
      const known = sessions.get(chat.id);
      sessions.set(chat.id, {
        ...(known || {}),
        ...chat,
        branches: (known && known.branches) || [],
      });
    }
    securityRail.chats = chats;
  } catch {
    if (request !== securityRail.request) return;
  }
  if (workspaceCurrent() === ctx.id) securityPaintRail(ctx);
}

async function securityLoad(ctx) {
  const request = ++ctx.state.request;
  try {
    const data = await api(
      "GET",
      `/api/local/extensions/${encodeURIComponent(ctx.id)}/data`
    );
    if (request !== ctx.state.request) return;
    ctx.state.files = (data && data.files) || [];
    ctx.state.error = "";
  } catch (error) {
    if (request !== ctx.state.request) return;
    ctx.state.files = [];
    ctx.state.error = error.message;
  }
  securityChat.files = ctx.state.files;
  securityChatPaintChrome();
  if (workspaceCurrent() === ctx.id) securityPaint(ctx);
  securityLoadChats(ctx).catch(() => {});
}

function securityPaint(ctx) {
  securityPaintRail(ctx);
  const content = ctx.content;
  content.replaceChildren();
  const state = ctx.state;
  securityChat.files = state.files;
  securityChatPaintChrome();

  const { net, vuln } = secReports(state.files);
  state.netTargets = (net && net.targets) || [];
  state.vulnTargets = (vuln && vuln.targets) || [];
  const dashboard = Boolean(net || vuln) && !state.filter.trim();
  ctx.view.classList.toggle("wide", dashboard);

  const head = el("div", "tasks-head");
  const titleRow = el("div", "tasks-title-row");
  titleRow.append(el("h1", "tasks-title", ctx.title));
  titleRow.append(el("span", "tasks-spacer"));
  const actions = el("div", "panel-actions");
  actions.append(
    securityButton("New scan", () => securityAskScan("net_scan", state.netTargets)),
    securityButton("Scan URLs", () => securityAskScan("vuln_scan", state.vulnTargets)),
    securityButton("Refresh", () => securityLoad(ctx))
  );
  titleRow.append(actions);
  head.append(titleRow);
  if (dashboard) {
    const last = [net && net.generated_at, vuln && vuln.generated_at]
      .filter(Boolean)
      .sort()
      .at(-1);
    const target = net && net.targets && net.targets.length ? net.targets[0] : "";
    const sub = el("div", "tasks-sub");
    sub.append(
      el(
        "span",
        null,
        `Network health${target ? ` for ${target}` : ""}${last ? ` · last scan ${secWhen(last)}` : ""}`
      )
    );
    head.append(sub);
  }
  content.append(head);

  if (state.error && !state.files.length) {
    const empty = el("div", "ext-empty");
    const mark = el("div", "ext-empty-icon");
    mark.append(icon("shield-check"));
    empty.append(
      mark,
      el("p", null, "The Security extension is not available on this machine."),
      el("p", "ext-note", state.error)
    );
    empty.append(securityButton("Open Extensions", () => extensionsShow(), "primary"));
    content.append(empty);
    return;
  }

  const filter = state.filter.trim().toLowerCase();
  const files = filter
    ? state.files.filter((file) => {
        const haystack = [file.name, file.media_type, file.text].join(" ").toLowerCase();
        return haystack.includes(filter);
      })
    : state.files;

  if (!files.length) {
    const empty = el("div", "ext-empty");
    const mark = el("div", "ext-empty-icon");
    mark.append(icon("shield-check"));
    empty.append(
      mark,
      el(
        "p",
        null,
        filter
          ? "No report matches that search."
          : "No reports yet. Ask Neuman to scan your network or check a URL."
      ),
      el("p", "ext-note", "The results will appear here after the scan completes.")
    );
    content.append(empty);
    return;
  }
  if (dashboard) {
    for (const node of secDashboard(net, vuln, state.files, state)) content.append(node);
    return;
  }
  for (const file of files) {
    const report = el("div", "ext-report");
    report.append(el("h2", null, file.name));
    if (file.media_type === "text/markdown") {
      const body = el("div", "ext-report-body");
      renderMarkdown(file.text, body);
      report.append(body);
    } else {
      report.append(el("pre", null, file.text));
    }
    content.append(report);
  }
}

// -- the security chat -------------------------------------------------------------
//
// A Security chat is an ordinary session anchored to this workspace on this
// computer (D168). The dashboard does not draw a second chat: it borrows the
// chat window's own `#log`, `#queued` and `#context`, shown in the bottom card
// by `body.workspace-security.security-chat`, the same way the Tasks workspace
// does for a task (D167). This file therefore only finds or creates the
// session, keeps the card on it, and fills the shared composer from the
// dashboard's controls.

function securityChatWanted() {
  return Boolean(
    securityChat.ctx &&
    typeof workspaceCurrent === "function" &&
    workspaceCurrent() === securityChat.ctx.id
  );
}

function securityChatDetach() {
  securityChat.token += 1;
  document.body.classList.remove("security-chat", "security-chat-folded");
  if (typeof workspaceChatResizeHide === "function") workspaceChatResizeHide();
  if (typeof paintComposerMode === "function") paintComposerMode();
}

function securitySetFolded(folded) {
  securityChat.folded = Boolean(folded);
  document.body.classList.toggle(
    "security-chat-folded",
    securityChat.folded && document.body.classList.contains("security-chat")
  );
  const fold = $("security-chat-fold");
  if (!fold) return;
  const title = securityChat.folded ? "Expand chat" : "Collapse chat";
  fold.title = title;
  fold.setAttribute("aria-label", title);
  fold.setAttribute("aria-expanded", String(!securityChat.folded));
}

function securityChatPaintChrome() {
  const chip = $("security-chat-context");
  const prompts = $("security-prompts");
  if (!chip && !prompts) return;
  const { net, vuln } = secReports(securityChat.files || []);
  const latest = secWhenScan(net, vuln);
  const count = (net ? 1 : 0) + (vuln ? 1 : 0);
  if (chip) {
    chip.textContent = count
      ? `${count} report${count === 1 ? "" : "s"}${latest ? ` · ${secWhen(latest)}` : ""}`
      : "no reports yet";
    chip.title = count
      ? "Every turn gets the latest reports from this computer as context."
      : "No scan reports on this computer yet; ask Neuman to run one below.";
  }
  if (!prompts) return;
  prompts.replaceChildren();
  const add = (label, prompt) => {
    const button = el("button", "security-prompt", label);
    button.type = "button";
    button.onclick = () => securityAsk(prompt);
    prompts.append(button);
  };
  const findings = Array.isArray(vuln && vuln.findings) ? vuln.findings : [];
  const sorted = findings
    .map((finding) => ({ finding, severity: secSeverity(finding) }))
    .sort((left, right) => SEC_SEVERITY[left.severity] - SEC_SEVERITY[right.severity]);
  const netTarget = (net && net.targets && net.targets[0]) || "192.168.1.0/24";
  if (sorted.length) {
    add("What should I fix first?", "Review the latest security reports and tell me what to fix first.");
    const top = sorted[0];
    const title = top.finding.name || top.finding.template || "finding";
    add(
      `Explain the ${top.severity} finding`,
      `Explain the ${top.severity} finding "${title}"${
        top.finding.matched_at ? ` at ${top.finding.matched_at}` : ""
      } and how to fix it.`
    );
  }
  add(`Scan ${netTarget}`, `Use net_scan to scan ${netTarget}.`);
  const url =
    (vuln && Array.isArray(vuln.targets) && vuln.targets[0]) || null;
  add("Check a URL", url ? `Use vuln_scan to check ${url}.` : "Use vuln_scan to check https://");
}

function securityChatReveal() {
  if (!securityChatWanted()) return;
  if (!currentView || currentView.sessionId !== securityChat.sessionId) return;
  document.body.classList.add("security-chat");
  securitySetFolded(securityChat.folded);
  securityChatPaintChrome();
  if (securityChat.ctx) securityPaintRail(securityChat.ctx);
  if (typeof workspaceChatResizeShow === "function") workspaceChatResizeShow("security");
  if (typeof paintComposerMode === "function") paintComposerMode();
}

async function securityChatSync() {
  if (!securityChatWanted()) {
    securityChatDetach();
    return;
  }
  const token = ++securityChat.token;
  const same = Boolean(securityChat.sessionId);
  if (!same) document.body.classList.remove("security-chat", "security-chat-folded");
  try {
    if (same) {
      if (currentView && currentView.sessionId === securityChat.sessionId) {
        securityChatReveal();
        if (token !== securityChat.token) return;
        return;
      }
      const session = sessions.get(securityChat.sessionId);
      await openSession(
        securityChat.sessionId,
        session ? session.open_branch_id : null
      );
    } else {
      if (!localMachine && typeof loadLink === "function") await loadLink();
      if (token !== securityChat.token) return;
      const machine = localMachine;
      if (!machine) {
        note("This window has not heard which computer it is from yet. Try again in a moment.");
        return;
      }
      // The reports this chat answers about live on this computer, so the
      // workspace chat is anchored to `localMachine`, not to whichever machine
      // the previous chat view happened to name (D168, D176). Get-or-create on
      // the server keeps opening Security from another window on the same
      // conversation rather than minting a second one.
      const created = await api("POST", "/api/sessions", {
        workspace: securityChat.ctx.id,
        machine,
        title: securityChat.ctx.title,
      });
      if (token !== securityChat.token) return;
      securityChat.sessionId = created.id;
      securityLoadChats(securityChat.ctx).catch(() => {});
      await openSession(created.id, created.branch ? created.branch.id : null);
    }
    if (token !== securityChat.token) return;
    if (!securityChatWanted()) return;
    if (!currentView || currentView.sessionId !== securityChat.sessionId) return;
    securityChatReveal();
  } catch (error) {
    if (token !== securityChat.token) return;
    note(`Could not open the security chat: ${error.message}`);
  }
}

// The reports snapshot attached to each turn of a Security chat (D168). It is
// read from the local extension data directory on this computer — the core
// cannot read this directory — bounded, and sent as untrusted data in the turn
// frame. Read fresh at send time so a scan that just finished reaches the very
// next message.
function secSnapshot(files) {
  const { net, vuln } = secReports(files);
  if (!net && !vuln) return null;
  const snapshot = { workspace: SEC_SECURITY_ID, reports: [] };
  if (net) {
    const hosts = Array.isArray(net.hosts) ? net.hosts : [];
    snapshot.reports.push({
      tool: "net_scan",
      generated_at: net.generated_at || null,
      targets: (Array.isArray(net.targets) ? net.targets : []).slice(0, 16),
      hosts: hosts.slice(0, 24).map((host) => ({
        address: host.address || null,
        hostnames: (Array.isArray(host.hostnames) ? host.hostnames : []).slice(0, 4),
        ports: (Array.isArray(host.ports) ? host.ports : []).slice(0, 16).map((port) => {
          const entry = { port: port.port, protocol: port.protocol };
          if (port.service) entry.service = String(port.service);
          if (port.product) entry.product = String(port.product);
          if (port.version) entry.version = String(port.version);
          return entry;
        }),
      })),
    });
  }
  if (vuln) {
    const findings = Array.isArray(vuln.findings) ? vuln.findings : [];
    snapshot.reports.push({
      tool: "vuln_scan",
      generated_at: vuln.generated_at || null,
      targets: (Array.isArray(vuln.targets) ? vuln.targets : []).slice(0, 16),
      findings: findings.slice(0, 60).map((finding) => ({
        name: finding.name || null,
        template: finding.template || null,
        severity: secSeverity(finding),
        matched_at: finding.matched_at || null,
        type: finding.type || null,
        tags: (Array.isArray(finding.tags) ? finding.tags : []).slice(0, 8).map(String),
      })),
    });
  }
  return snapshot;
}

function secSnapshotText(snapshot) {
  let text = JSON.stringify(snapshot);
  if (text.length <= SEC_SNAPSHOT_MAX) return text;
  for (const report of snapshot.reports) {
    if (Array.isArray(report.findings)) report.findings = report.findings.slice(0, 20);
    if (Array.isArray(report.hosts)) {
      report.hosts = report.hosts.slice(0, 12).map((host) => ({
        ...host,
        ports: host.ports.slice(0, 8),
      }));
    }
  }
  snapshot.truncated = true;
  text = JSON.stringify(snapshot);
  if (text.length <= SEC_SNAPSHOT_HARD_MAX) return text;
  return JSON.stringify({
    workspace: SEC_SECURITY_ID,
    truncated: true,
    note: "The report snapshot is too large to send in full; use the dashboard or a scan tool call.",
    reports: snapshot.reports.map((report) => ({
      tool: report.tool,
      generated_at: report.generated_at,
      targets: report.targets,
    })),
  });
}

async function securityTurnContext(workspace) {
  if (workspace !== SEC_SECURITY_ID) return null;
  let files = securityChat.files || [];
  try {
    const data = await api(
      "GET",
      `/api/local/extensions/${encodeURIComponent(SEC_SECURITY_ID)}/data`
    );
    files = (data && data.files) || [];
    securityChat.files = files;
    securityChatPaintChrome();
  } catch {
    // The extension is not installed on this computer, or the local API did
    // not answer: use the last snapshot this page loaded, if any. The turn still
    // sends; the prompt says no snapshot was supplied.
  }
  const snapshot = secSnapshot(files);
  return snapshot ? secSnapshotText(snapshot) : null;
}

function securitySignedOut() {
  securityChat.token += 1;
  securityChat.ctx = null;
  securityChat.sessionId = null;
  securityChat.folded = false;
  securityChat.files = [];
  securityRail.chats = [];
  securityRail.request += 1;
  document.body.classList.remove("security-chat", "security-chat-folded");
  securityChatPaintChrome();
  if (typeof paintComposerMode === "function") paintComposerMode();
}

window.workspaceTurnContext = securityTurnContext;

window.workspaceRenderers.reports = {
  init(ctx) {
    securityChat.ctx = ctx;
    ctx.state.repaint = () => securityPaint(ctx);
  },
  show(ctx) {
    securityChat.ctx = ctx;
    securityPaint(ctx);
    securityLoad(ctx);
    securityChatSync();
  },
  load(ctx) {
    securityLoad(ctx);
  },
  paint(ctx) {
    securityPaint(ctx);
  },
  filter(ctx, text) {
    ctx.state.filter = text;
    securityPaint(ctx);
  },
  new(ctx) {
    securityAskScan("net_scan", ctx.state.netTargets);
  },
};

(function securityWireChatChrome() {
  const open = $("security-chat-open");
  if (open) {
    open.addEventListener("click", () => {
      if (typeof workspaceSwitch === "function") workspaceSwitch("chat");
    });
  }
  const fold = $("security-chat-fold");
  if (fold) {
    fold.addEventListener("click", () => securitySetFolded(!securityChat.folded));
  }
})();

if (typeof workspaceSyncExtensions === "function" && typeof extensionsEntries === "function") {
  workspaceSyncExtensions(extensionsEntries());
}
