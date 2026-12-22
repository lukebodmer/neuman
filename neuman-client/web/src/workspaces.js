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

// The switcher's order is a browser preference, like the rail's width: it
// describes how this person arranged their own side window, not a fact about
// the account, and another browser should not be rewritten by it (D53, D163).
const WORKSPACE_ORDER_STORAGE = "neuman.workspaces.order.v1";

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
  // The task chat card is part of the Tasks workspace's layout; leaving it on
  // while another workspace activates would be a class with no visual effect
  // that reappears as a surprise on the next Tasks visit (D167).
  if (name !== "tasks") document.body.classList.remove("task-chat");
  // The Security workspace's chat card is the same kind of state (D168).
  if (name !== "security") {
    if (typeof securityChatDetach === "function") securityChatDetach();
    else document.body.classList.remove("security-chat", "security-chat-folded");
  }
  if (name !== "tasks" && name !== "security") {
    if (typeof workspaceChatResizeHide === "function") workspaceChatResizeHide();
  }

  for (const [id, item] of Object.entries(WORKSPACES)) {
    const list = $(item.list);
    if (list) list.classList.toggle("hidden", id !== name);
    if (!item.view) continue;
    const view = $(item.view);
    if (view) view.classList.toggle("hidden", id !== name);
  }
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

function workspaceSaveOrder() {
  const foot = $("sessions-foot");
  if (!foot) return;
  const ids = [...foot.querySelectorAll(".workspace-row")]
    .map((row) => row.dataset.workspace)
    .filter(Boolean);
  try {
    localStorage.setItem(WORKSPACE_ORDER_STORAGE, JSON.stringify(ids));
  } catch {
    // A browser that refuses storage still keeps the order for this page.
  }
}

function workspaceOrderIds() {
  const extensionIds = [...workspaceExtensionSpaces.keys()].sort((left, right) =>
    String(WORKSPACES[left]?.label || left).localeCompare(
      String(WORKSPACES[right]?.label || right)
    )
  );
  const defaults = ["chat", "tasks", "extensions", ...extensionIds, "admin"];
  const known = new Set(defaults);
  let saved = [];
  try {
    const parsed = JSON.parse(localStorage.getItem(WORKSPACE_ORDER_STORAGE) || "[]");
    if (Array.isArray(parsed)) saved = parsed;
  } catch {
    saved = [];
  }
  const order = [];
  for (const id of saved) {
    if (known.has(id) && !order.includes(id)) order.push(id);
  }
  for (const id of defaults) {
    if (order.includes(id)) continue;
    const admin = order.indexOf("admin");
    if (admin >= 0 && !["chat", "tasks", "extensions"].includes(id)) {
      // A workspace contributed later joins before Manage Neuman by default,
      // leaving a person's existing arrangement alone.
      order.splice(admin, 0, id);
    } else {
      order.push(id);
    }
  }
  return order;
}

function workspaceApplyOrder() {
  const foot = $("sessions-foot");
  if (!foot) return;
  for (const id of workspaceOrderIds()) {
    const def = WORKSPACES[id];
    if (!def) continue;
    const link = $(def.link);
    const row = link && link.closest(".workspace-row");
    if (row) foot.append(row);
  }
}

function startWorkspaceDrag(event, row) {
  if (event.pointerType === "mouse" && event.button !== 0) return;
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  event.preventDefault();
  const foot = row.parentElement;
  if (!foot) return;
  const startY = event.clientY;
  let moved = false;
  row.classList.add("dragging");
  document.body.classList.add("workspace-reordering");
  const move = (moveEvent) => {
    if (!moved && Math.abs(moveEvent.clientY - startY) < 3) return;
    moved = true;
    const others = [...foot.querySelectorAll(".workspace-row")]
      .filter((other) => other !== row);
    let before = null;
    for (const other of others) {
      const rect = other.getBoundingClientRect();
      if (rect.height && moveEvent.clientY < rect.top + rect.height / 2) {
        before = other;
        break;
      }
    }
    if (before) foot.insertBefore(row, before);
    else foot.append(row);
  };
  const end = () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", end);
    window.removeEventListener("pointercancel", end);
    row.classList.remove("dragging");
    document.body.classList.remove("workspace-reordering");
    if (moved) workspaceSaveOrder();
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", end);
  window.addEventListener("pointercancel", end);
}

function workspaceRow(button, id) {
  const row = el("div", "workspace-row");
  row.dataset.workspace = id;
  const label = (WORKSPACES[id] && WORKSPACES[id].label) || id;
  const grip = el("button", "workspace-grip");
  grip.type = "button";
  grip.title = `Reorder ${label}`;
  grip.setAttribute("aria-label", `Reorder ${label}`);
  grip.append(icon("grip"));
  grip.addEventListener("pointerdown", (event) => startWorkspaceDrag(event, row));
  grip.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    const foot = row.parentElement;
    if (!foot) return;
    const rows = [...foot.querySelectorAll(".workspace-row")];
    const index = rows.indexOf(row);
    const target = event.key === "ArrowUp" ? index - 1 : index + 1;
    if (target < 0 || target >= rows.length) return;
    if (event.key === "ArrowUp") foot.insertBefore(row, rows[target]);
    else foot.insertBefore(row, rows[target].nextSibling);
    workspaceSaveOrder();
    grip.focus({ preventScroll: true });
  });
  row.append(grip);
  if (button.parentNode) {
    button.parentNode.insertBefore(row, button);
    row.append(button);
  } else {
    row.append(button);
  }
  return row;
}

function workspaceEnsureRows() {
  for (const id of ["chat", "tasks", "extensions", "admin"]) {
    const button = $(WORKSPACES[id].link);
    if (!button || button.closest(".workspace-row")) continue;
    workspaceRow(button, id);
  }
}

function extensionWorkspaceButton(def) {
  const button = el("button", "workspace-extension-link");
  button.type = "button";
  button.id = def.link;
  button.append(icon("shield"), el("span", null, def.label));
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
  const row = workspaceRow(button, id);
  const foot = $("sessions-foot");
  const admin = $("admin-link")?.closest(".workspace-row") || null;
  if (foot) foot.insertBefore(row, admin);

  // Every workspace's scrolling middle shares the chat rail's recessed well
  // and fixed-end shadows, including extension-contributed ones (D175).
  const list = el("div", "hidden rail-list");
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
  workspaceApplyOrder();
  if (ctx.renderer.init) ctx.renderer.init(ctx);
}

function removeExtensionWorkspace(id) {
  const ctx = workspaceExtensionSpaces.get(id);
  if (!ctx) return;
  if (workspaceState.current === id) workspaceSwitch("chat");
  delete WORKSPACES[id];
  const row = $(ctx.def.link)?.closest(".workspace-row");
  if (row) row.remove();
  else $(ctx.def.link)?.remove();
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

// -- resizable workspace chat cards ------------------------------------------
//
// The Tasks and Security chats share the chat window's `#log` and `#context`
// in a bottom card. That card starts at the width of the workspace content
// above it, and can be resized vertically and horizontally; the size is a
// browser preference like the rail width (D53, D174). The card stays centred,
// so dragging a side edge moves both edges by half the width change.

const WORKSPACE_CHAT_SIZE = "neuman.workspace.chat.size.v1";
const workspaceChatResizeState = { id: null, handles: false, drag: null };

function readWorkspaceChatSizes() {
  try {
    const parsed = JSON.parse(localStorage.getItem(WORKSPACE_CHAT_SIZE) || "{}");
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return {};
    const sizes = {};
    for (const [id, value] of Object.entries(parsed)) {
      if (!value || typeof value !== "object") continue;
      const width = Number(value.width);
      const height = Number(value.height);
      if (Number.isFinite(width) && width > 0 && Number.isFinite(height) && height > 0) {
        sizes[id] = { width, height };
      }
    }
    return sizes;
  } catch {
    return {};
  }
}

const workspaceChatSizes = readWorkspaceChatSizes();

function saveWorkspaceChatSizes() {
  try {
    localStorage.setItem(WORKSPACE_CHAT_SIZE, JSON.stringify(workspaceChatSizes));
  } catch {
    // A browser that refuses storage still gets the size for this page.
  }
}

function workspaceChatLimits() {
  const maxW = Math.max(240, window.innerWidth - 32);
  const maxH = Math.max(120, window.innerHeight - 96);
  return {
    minW: Math.min(360, maxW),
    maxW,
    minH: Math.min(150, maxH),
    maxH,
  };
}

function workspaceChatSurface() {
  return $("chat-surface");
}

function workspaceChatApplySize() {
  const id = workspaceChatResizeState.id;
  const surface = workspaceChatSurface();
  if (!id || !surface) return;
  const saved = workspaceChatSizes[id];
  if (!saved) {
    for (const key of ["width", "height", "max-width", "max-height"]) {
      surface.style.removeProperty(key);
    }
    return;
  }
  const { minW, maxW, minH, maxH } = workspaceChatLimits();
  const width = Math.round(Math.min(maxW, Math.max(minW, saved.width)));
  const height = Math.round(Math.min(maxH, Math.max(minH, saved.height)));
  saved.width = width;
  saved.height = height;
  surface.style.width = `${width}px`;
  surface.style.maxWidth = "none";
  surface.style.height = `${height}px`;
  surface.style.maxHeight = "none";
}

function workspaceChatEnsureHandles() {
  if (workspaceChatResizeState.handles) return;
  const surface = workspaceChatSurface();
  if (!surface) return;
  for (const dir of ["n", "w", "e", "nw", "ne"]) {
    const handle = el("div", `chat-resize ${dir}`);
    handle.dataset.dir = dir;
    handle.setAttribute("aria-hidden", "true");
    handle.addEventListener("pointerdown", startWorkspaceChatResize);
    surface.append(handle);
  }
  workspaceChatResizeState.handles = true;
}

function startWorkspaceChatResize(event) {
  const id = workspaceChatResizeState.id;
  const surface = workspaceChatSurface();
  if (!id || !surface || event.button !== 0) return;
  const rect = surface.getBoundingClientRect();
  workspaceChatResizeState.drag = {
    id,
    pointerId: event.pointerId,
    dir: event.currentTarget.dataset.dir || "",
    x: event.clientX,
    y: event.clientY,
    width: rect.width,
    height: rect.height,
  };
  document.body.classList.add("chat-resizing");
  event.preventDefault();
  event.stopPropagation();
}

function workspaceChatResizeShow(id) {
  workspaceChatEnsureHandles();
  workspaceChatResizeState.id = id;
  document.body.classList.add("chat-resizable");
  workspaceChatApplySize();
}

function workspaceChatResizeHide() {
  workspaceChatResizeState.drag = null;
  workspaceChatResizeState.id = null;
  document.body.classList.remove("chat-resizing", "chat-resizable");
  const surface = workspaceChatSurface();
  if (!surface) return;
  for (const key of ["width", "height", "max-width", "max-height"]) {
    surface.style.removeProperty(key);
  }
}

window.addEventListener("pointermove", (event) => {
  const drag = workspaceChatResizeState.drag;
  if (!drag || event.pointerId !== drag.pointerId) return;
  const surface = workspaceChatSurface();
  if (!surface) return;
  const dx = event.clientX - drag.x;
  const dy = event.clientY - drag.y;
  let width = drag.width;
  let height = drag.height;
  if (drag.dir.includes("e")) width = drag.width + 2 * dx;
  if (drag.dir.includes("w")) width = drag.width - 2 * dx;
  if (drag.dir.includes("n")) height = drag.height - dy;
  const { minW, maxW, minH, maxH } = workspaceChatLimits();
  width = Math.round(Math.min(maxW, Math.max(minW, width)));
  height = Math.round(Math.min(maxH, Math.max(minH, height)));
  workspaceChatSizes[drag.id] = { width, height };
  surface.style.width = `${width}px`;
  surface.style.maxWidth = "none";
  surface.style.height = `${height}px`;
  surface.style.maxHeight = "none";
});

function endWorkspaceChatResize(event) {
  const drag = workspaceChatResizeState.drag;
  if (!drag || event.pointerId !== drag.pointerId) return;
  workspaceChatResizeState.drag = null;
  document.body.classList.remove("chat-resizing");
  saveWorkspaceChatSizes();
}

window.addEventListener("pointerup", endWorkspaceChatResize);
window.addEventListener("pointercancel", endWorkspaceChatResize);
window.addEventListener("resize", () => {
  if (workspaceChatResizeState.id) workspaceChatApplySize();
});

window.workspaceRenderers = workspaceRenderers;
window.workspaceSyncExtensions = workspaceSyncExtensions;
window.workspaceChatResizeShow = workspaceChatResizeShow;
window.workspaceChatResizeHide = workspaceChatResizeHide;

workspaceEnsureRows();
$("chat-link").addEventListener("click", () => workspaceSwitch("chat"));
$("tasks-link").addEventListener("click", () => workspaceSwitch("tasks"));
$("extensions-link").addEventListener("click", () => workspaceSwitch("extensions"));
$("admin-link").addEventListener("click", (event) => {
  event.preventDefault();
  workspaceSwitch("admin");
});
workspaceApplyOrder();

workspaceActivate("chat");
