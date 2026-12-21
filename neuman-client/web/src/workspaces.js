"use strict";

// Workspaces are the client's top-level places: Chat, Tasks, Extensions and
// Manage Neuman, plus extension-contributed workspaces that appear when their
// bundle is installed here and offered by the appliance (D157, D158).
//
// A workspace is presentation, not authority. Switching one changes the rail's
// list, the main view and the head controls, and never changes the tools,
// policy, model or approvals a turn uses. Each workspace module owns its data
// and painting; this file owns only the shared frame and the switcher.

const WORKSPACES = {
  chat: {
    label: "Chat",
    list: "sessions-list",
    view: null,
    link: "chat-link",
    newLabel: "New chat",
    placeholder: "Search conversations…",
    aria: "Search conversations",
  },
  tasks: {
    label: "Tasks",
    list: "tasks-list",
    view: "tasks-view",
    link: "tasks-link",
    newLabel: "New task",
    placeholder: "Search tasks…",
    aria: "Search tasks",
  },
  extensions: {
    label: "Extensions",
    list: "extensions-list",
    view: "extensions-view",
    link: "extensions-link",
    newLabel: "Install from file",
    placeholder: "Search extensions…",
    aria: "Search extensions",
  },
  admin: {
    label: "Manage Neuman",
    list: "admin-list",
    view: "admin-view",
    link: "admin-link",
    newLabel: "",
    placeholder: "Search settings…",
    aria: "Search settings",
  },
};

const workspaceState = {
  current: "chat",
  filters: { chat: "", tasks: "", extensions: "", admin: "" },
};

// Renderers are client-owned components keyed by the `renderer` name an
// extension declares in its [workspace] table. An extension cannot ship code;
// an unknown renderer is ignored (D151, D157).
const workspaceRenderers = {};
const workspaceExtensionSpaces = new Map();

function workspaceCurrent() {
  return workspaceState.current;
}

function workspaceRememberFilter() {
  const filter = $("sessions-filter");
  if (filter && WORKSPACES[workspaceState.current]) {
    workspaceState.filters[workspaceState.current] = filter.value;
  }
}

function workspaceActivate(name) {
  const def = WORKSPACES[name];
  if (!def) return;
  workspaceRememberFilter();
  workspaceState.current = name;

  document.body.dataset.workspace = name;
  for (const id of Object.keys(WORKSPACES)) {
    document.body.classList.remove(`workspace-${id}`);
  }
  document.body.classList.add(`workspace-${name}`);

  for (const [id, item] of Object.entries(WORKSPACES)) {
    const list = $(item.list);
    if (list) list.classList.toggle("hidden", id !== name);
    if (!item.view) continue;
    const view = $(item.view);
    if (view) view.classList.toggle("hidden", id !== name);
  }
  const dock = $("tasks-dock");
  if (dock) dock.classList.toggle("hidden", name !== "tasks");

  for (const [id, item] of Object.entries(WORKSPACES)) {
    const link = $(item.link);
    if (!link) continue;
    link.classList.toggle("active", id === name);
    if (id === name) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }

  const mode = $("rail-mode");
  if (mode) {
    mode.textContent = def.label;
    mode.classList.remove("hidden");
  }
  const newLabel = $("new-label");
  if (newLabel) newLabel.textContent = def.newLabel;
  const filter = $("sessions-filter");
  if (filter) {
    filter.value = workspaceState.filters[name] || "";
    filter.placeholder = def.placeholder;
    filter.setAttribute("aria-label", def.aria);
    filter.closest(".search")?.classList.toggle("hidden", name === "admin");
  }
  const newButton = $("new");
  if (newButton) newButton.classList.toggle("hidden", name === "admin");
}

function workspaceSwitch(name) {
  if (name === "chat") {
    if (typeof tasksIsOpen === "function" && tasksIsOpen()) return tasksClose();
    if (typeof extensionsIsOpen === "function" && extensionsIsOpen()) {
      return extensionsClose();
    }
    return workspaceActivate("chat");
  }
  if (name === "tasks") return tasksShow();
  if (name === "extensions") return extensionsShow();
  if (name === "admin") {
    if (window.AdminWorkspace && typeof window.AdminWorkspace.show === "function") {
      window.AdminWorkspace.show();
    }
    return workspaceActivate("admin");
  }
  if (workspaceExtensionSpaces.has(name)) return workspaceShowExtension(name);
}

function workspaceShowExtension(id) {
  if (typeof tasksIsOpen === "function" && tasksIsOpen()) tasksClose();
  if (typeof extensionsIsOpen === "function" && extensionsIsOpen()) extensionsClose();
  const ctx = workspaceExtensionSpaces.get(id);
  if (!ctx) return;
  workspaceActivate(id);
  if (ctx.renderer.show) ctx.renderer.show(ctx);
  else {
    ctx.renderer.paint(ctx);
    ctx.renderer.load(ctx);
  }
}

function workspaceFilter(text) {
  const ctx = workspaceExtensionSpaces.get(workspaceState.current);
  if (!ctx || !ctx.renderer.filter) return false;
  workspaceState.filters[ctx.id] = text;
  ctx.renderer.filter(ctx, text);
  return true;
}

function workspaceNew() {
  const ctx = workspaceExtensionSpaces.get(workspaceState.current);
  if (!ctx) return false;
  if (ctx.renderer.new) ctx.renderer.new(ctx);
  return true;
}

function extensionWorkspaceButton(def) {
  const button = el("button", "workspace-extension-link");
  button.type = "button";
  button.id = def.link;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", "M8 2.3 13.2 4v3.6c0 3.2-2.1 5.1-5.2 6.1-3.1-1-5.2-2.9-5.2-6.1V4z");
  path.setAttribute("fill", "none");
  path.setAttribute("stroke", "currentColor");
  path.setAttribute("stroke-width", "1.4");
  path.setAttribute("stroke-linejoin", "round");
  svg.append(path);
  button.append(svg, el("span", null, def.label));
  button.addEventListener("click", () => workspaceSwitch(def.id));
  return button;
}

function addExtensionWorkspace(info) {
  const id = info.workspace.id;
  const title = info.workspace.title || info.title || id;
  const def = {
    id,
    label: title,
    list: `workspace-list-${id}`,
    view: `workspace-view-${id}`,
    link: `workspace-link-${id}`,
    newLabel: "New",
    placeholder: `Search ${title.toLowerCase()}…`,
    aria: `Search ${title}`,
    extension: true,
  };
  WORKSPACES[id] = def;
  workspaceState.filters[id] = workspaceState.filters[id] || "";

  const button = extensionWorkspaceButton(def);
  const foot = $("sessions-foot");
  const before = $("extensions-link");
  if (foot) foot.insertBefore(button, before || null);

  const list = el("div", "hidden");
  list.id = def.list;
  const lists = $("extensions-list");
  if (lists && lists.parentElement) lists.parentElement.insertBefore(list, lists.nextSibling);

  const view = el("main", "workspace-extension-view hidden");
  view.id = def.view;
  view.setAttribute("aria-label", title);
  const content = el("div", "workspace-extension-content");
  content.id = `workspace-content-${id}`;
  view.append(content);
  content.dataset.extensionId = id;
  const anchor = $("extensions-view");
  if (anchor && anchor.parentElement) anchor.parentElement.insertBefore(view, anchor.nextSibling);
  else document.body.append(view);

  const ctx = {
    id,
    title,
    def,
    workspace: info.workspace,
    extension: info,
    list,
    view,
    content,
    state: { files: [], error: "", filter: "", showAllFindings: false, request: 0, netTargets: [], vulnTargets: [] },
    renderer: workspaceRenderers[info.workspace.renderer] || null,
  };
  if (!ctx.renderer) return; // declared renderer not in this client
  workspaceExtensionSpaces.set(id, ctx);
  if (ctx.renderer.init) ctx.renderer.init(ctx);
}

function removeExtensionWorkspace(id) {
  const ctx = workspaceExtensionSpaces.get(id);
  if (!ctx) return;
  if (workspaceState.current === id) workspaceSwitch("chat");
  delete WORKSPACES[id];
  $(ctx.def.link)?.remove();
  ctx.list.remove();
  ctx.view.remove();
  workspaceExtensionSpaces.delete(id);
}

// Called by extensions.js after every catalog refresh. An extension workspace
// exists only while the bundle is both offered by the appliance and installed
// on this computer; uninstalling it (or losing the grant) removes the place.
function workspaceSyncExtensions(entries) {
  const desired = new Map();
  for (const entry of entries || []) {
    const workspace = entry.workspace;
    if (!workspace || !entry.installed || !entry.offered) continue;
    if (!workspaceRenderers[workspace.renderer]) continue;
    desired.set(workspace.id, entry);
  }
  for (const id of [...workspaceExtensionSpaces.keys()]) {
    if (!desired.has(id)) removeExtensionWorkspace(id);
  }
  for (const [id, entry] of desired) {
    if (!workspaceExtensionSpaces.has(id)) addExtensionWorkspace(entry);
    else workspaceExtensionSpaces.get(id).extension = entry;
  }
}

window.workspaceRenderers = workspaceRenderers;
window.workspaceSyncExtensions = workspaceSyncExtensions;

$("chat-link").addEventListener("click", () => workspaceSwitch("chat"));
$("tasks-link").addEventListener("click", () => workspaceSwitch("tasks"));
$("extensions-link").addEventListener("click", () => workspaceSwitch("extensions"));
$("admin-link").addEventListener("click", (event) => {
  event.preventDefault();
  workspaceSwitch("admin");
});

workspaceActivate("chat");
