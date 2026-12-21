"use strict";

// Workspaces are the client's top-level places: Chat, Tasks, Security and
// Extensions, plus the administration page outside this window (D157).
//
// A workspace is presentation, not authority. Switching one changes the rail's
// list, the main view and the head controls, and never changes the tools,
// policy, model or approvals a turn uses. Each workspace module owns its data
// and painting; this file owns only the shared frame and the footer switcher,
// so the rail stops being "Chat's sidebar that other modes borrow".

const WORKSPACES = {
  chat: {
    label: "Chat",
    list: "sessions-list",
    view: null,
    newLabel: "New chat",
    placeholder: "Search conversations…",
    aria: "Search conversations",
  },
  tasks: {
    label: "Tasks",
    list: "tasks-list",
    view: "tasks-view",
    newLabel: "New task",
    placeholder: "Search tasks…",
    aria: "Search tasks",
  },
  security: {
    label: "Security",
    list: "security-list",
    view: "security-view",
    newLabel: "New scan",
    placeholder: "Search security reports…",
    aria: "Search security reports",
  },
  extensions: {
    label: "Extensions",
    list: "extensions-list",
    view: "extensions-view",
    newLabel: "Install from file",
    placeholder: "Search extensions…",
    aria: "Search extensions",
  },
};

const workspaceState = {
  current: "chat",
  filters: { chat: "", tasks: "", security: "", extensions: "" },
};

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

  const links = {
    chat: "chat-link",
    tasks: "tasks-link",
    security: "security-link",
    extensions: "extensions-link",
  };
  for (const [id, elementId] of Object.entries(links)) {
    const link = $(elementId);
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
  }
}

// The footer is the workspace switcher. Each target is a module function that
// sets its own open state and then calls workspaceActivate; the chat path
// closes whichever workspace is open first, because "Chat" is the absence of
// another workspace's view.
function workspaceSwitch(name) {
  if (name === "chat") {
    if (typeof tasksIsOpen === "function" && tasksIsOpen()) return tasksClose();
    if (typeof securityIsOpen === "function" && securityIsOpen()) return securityClose();
    if (typeof extensionsIsOpen === "function" && extensionsIsOpen()) {
      return extensionsClose();
    }
    return workspaceActivate("chat");
  }
  if (name === "tasks") return tasksShow();
  if (name === "security") return securityShow();
  if (name === "extensions") return extensionsShow();
}


$("chat-link").addEventListener("click", () => workspaceSwitch("chat"));
$("tasks-link").addEventListener("click", () => workspaceSwitch("tasks"));
$("security-link").addEventListener("click", () => workspaceSwitch("security"));
$("extensions-link").addEventListener("click", () => workspaceSwitch("extensions"));

workspaceActivate("chat");
