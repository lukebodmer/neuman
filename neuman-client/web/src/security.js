"use strict";

// The Security workspace: the built-in home for security state (D157).
//
// Today it draws the Security extension's reports from this machine's
// extension data directory, the same data-only renderer the extension panel
// used (D155). The workspace lives in the core UI so it does not disappear when
// a scanner pack is uninstalled; the reports themselves are still the
// extension's files, and no extension code runs in this page.

const securityState = {
  open: false,
  files: [],
  showAllFindings: false,
  error: "",
  filter: "",
  netTargets: [],
  vulnTargets: [],
  request: 0,
};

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

function secIcon(paths) {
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

function securityAskScan(tool, targets) {
  const input = $("input");
  if (!input) return;
  const fallback = tool === "net_scan" ? "192.168.1.0/24" : "https://example.lan";
  const target = Array.isArray(targets) && targets.length ? targets[0] : fallback;
  securityClose();
  input.value =
    tool === "net_scan"
      ? `Use net_scan to scan ${target}.`
      : `Use vuln_scan to check ${target}.`;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.focus();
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
  const row = el("div", "ext-finding");
  row.append(el("span", `ext-sev ${severity}`, severity.toUpperCase()));
  const main = el("div", "ext-finding-main");
  main.append(el("div", "ext-finding-title", finding.name || finding.template || "Finding"));
  const meta = ["Nuclei", finding.template, generatedAt ? secWhen(generatedAt) : ""].filter(Boolean);
  main.append(el("div", "ext-finding-meta", meta.join(" · ")));
  row.append(main);
  if (finding.matched_at) {
    row.append(el("div", "ext-finding-target", String(finding.matched_at)));
  }
  return row;
}

function secDeviceRow(host, findings) {
  const row = el("div", "ext-device");
  const identity = el("div", "ext-host");
  const mark = el("div", "ext-host-mark");
  mark.append(
    secIcon([
      "M5 4h14v7H5z",
      "M5 13h14v7H5z",
      "M8 7.5h.01M8 16.5h.01",
    ])
  );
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

function secDashboard(net, vuln, files) {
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
    const shown = secState.showAllFindings ? sorted : sorted.slice(0, limit);
    for (const item of shown) list.append(secFindingRow(item.finding, vuln.generated_at));
    if (sorted.length > limit) {
      const more = el(
        "button",
        "ext-more",
        secState.showAllFindings
          ? "Show fewer"
          : `View all ${sorted.length} findings →`
      );
      more.type = "button";
      more.onclick = () => {
        secState.showAllFindings = !secState.showAllFindings;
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
  nodes.push(secRawFiles(files));
  return nodes;
}


function securitySignedOut() {
  securityState.files = [];
  securityState.error = "";
  securityState.filter = "";
  securityState.netTargets = [];
  securityState.vulnTargets = [];
  securityState.request += 1;
  securityClose();
}

function securitySignedIn() {
  if (securityState.open) securityLoad();
}

function securityIsOpen() {
  return securityState.open;
}

function securityShow() {
  if (typeof tasksIsOpen === "function" && tasksIsOpen()) tasksClose();
  if (typeof extensionsIsOpen === "function" && extensionsIsOpen()) extensionsClose();
  if (!securityState.open) {
    securityState.open = true;
    workspaceActivate("security");
    securityPaint();
    securityLoad();
  }
}

function securityClose() {
  if (!securityState.open) return;
  securityState.open = false;
  workspaceActivate("chat");
}

function securityFilter(text) {
  securityState.filter = text;
  workspaceState.filters.security = text;
  securityPaint();
}

function securityNew() {
  securityAskScan("net_scan", securityState.netTargets);
}

function securityButton(label, onClick, className = "") {
  const button = el("button", className, label);
  button.type = "button";
  button.addEventListener("click", onClick);
  return button;
}

function securityPaintRail() {
  const list = $("security-list");
  if (!list) return;
  list.replaceChildren();
  const row = el("div", "row ext-filter-row current");
  row.setAttribute("aria-current", "page");
  row.append(
    el("span", "dot"),
    el("span", "ext-filter-name", "Overview"),
    el("span", "ext-filter-count", String(securityState.files.length))
  );
  list.append(row);
}

async function securityLoad() {
  const request = ++securityState.request;
  try {
    const data = await api("GET", "/api/local/extensions/security/data");
    if (request !== securityState.request) return;
    securityState.files = (data && data.files) || [];
    securityState.error = "";
  } catch (error) {
    if (request !== securityState.request) return;
    securityState.files = [];
    securityState.error = error.message;
  }
  if (securityState.open) securityPaint();
}

function securityPaint() {
  if (!securityState.open) return;
  securityPaintRail();
  const content = $("security-content");
  if (!content) return;
  content.replaceChildren();

  const parsed = securityState.files.map((file) => ({
    file,
    data: secJsonReport(file),
  }));
  const net = (parsed.find((entry) => entry.data && entry.data.tool === "net_scan") || {}).data || null;
  const vuln = (parsed.find((entry) => entry.data && entry.data.tool === "vuln_scan") || {}).data || null;
  securityState.netTargets = (net && net.targets) || [];
  securityState.vulnTargets = (vuln && vuln.targets) || [];
  const dashboard = Boolean(net || vuln) && !securityState.filter.trim();
  $("security-view").classList.toggle("wide", dashboard);

  const head = el("div", "tasks-head");
  const titleRow = el("div", "tasks-title-row");
  titleRow.append(el("h1", "tasks-title", "Security"));
  titleRow.append(el("span", "tasks-spacer"));
  const actions = el("div", "panel-actions");
  actions.append(
    securityButton("New scan", () => securityAskScan("net_scan", securityState.netTargets)),
    securityButton("Scan URLs", () => securityAskScan("vuln_scan", securityState.vulnTargets)),
    securityButton("Refresh", () => securityLoad())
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

  if (securityState.error && !securityState.files.length) {
    const empty = el("div", "ext-empty");
    const mark = el("div", "ext-empty-icon");
    mark.append(
      secIcon([
        "M12 3l7 3v5.4c0 4.3-2.9 7.7-7 9.6-4.1-1.9-7-5.3-7-9.6V6z",
        "M9 12l2 2 4-4",
      ])
    );
    empty.append(
      mark,
      el("p", null, "The Security extension is not installed on this machine."),
      el("p", "ext-note", securityState.error)
    );
    empty.append(securityButton("Open Extensions", () => extensionsShow(), "primary"));
    content.append(empty);
    return;
  }

  const filter = securityState.filter.trim().toLowerCase();
  const files = filter
    ? securityState.files.filter((file) => {
        const haystack = [file.name, file.media_type, file.text].join(" ").toLowerCase();
        return haystack.includes(filter);
      })
    : securityState.files;

  if (!files.length) {
    const empty = el("div", "ext-empty");
    const mark = el("div", "ext-empty-icon");
    mark.append(
      secIcon([
        "M12 3l7 3v5.4c0 4.3-2.9 7.7-7 9.6-4.1-1.9-7-5.3-7-9.6V6z",
        "M9 12l2 2 4-4",
      ])
    );
    empty.append(
      mark,
      el("p", null, filter ? "No report matches that search." : "No reports yet. Ask Neuman to scan your network or check a URL."),
      el("p", "ext-note", "The results will appear here after the scan completes.")
    );
    content.append(empty);
    return;
  }
  if (dashboard) {
    for (const node of secDashboard(net, vuln, securityState.files)) content.append(node);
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
