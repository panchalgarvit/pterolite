/** PteroLite SPA — Client & Admin Server Control Panel. */

import { api, copyText, esc, fmtBytes, fmtDuration, fmtMb, fmtTime, toast } from "/js/api.js";

const state = {
  user: null,
  route: "servers", // servers | server-detail | account | admin-overview | admin-nodes | admin-servers | admin-users | admin-domains | admin-eggs | admin-activity
  authTab: "login",
  selectedServerId: null,
  serverTab: "console", // console | files | domains | startup | subusers | activity
  filePath: "/",
  editingFile: null,
  consoleSource: null,
  consoleLines: [],
  sidebarOpen: false,
  cache: {
    servers: [],
    currentServer: null,
    nodes: [],
    users: [],
    eggs: [],
    adminDomains: { base_domains: [], domains: [] },
    overview: null,
    activity: [],
    apiKeys: [],
  },
};

const appEl = document.getElementById("app");
const modalRoot = document.getElementById("modal-root");

function closeModal() {
  modalRoot.innerHTML = "";
}

function showModal(title, bodyHtml, wide = false) {
  modalRoot.innerHTML = `
    <div class="modal-backdrop" id="modal-backdrop">
      <div class="modal ${wide ? "modal-lg" : ""}">
        <div class="card-header">
          <h3 class="card-title">${esc(title)}</h3>
          <button class="btn btn-sm" id="modal-close-btn">✕</button>
        </div>
        <div id="modal-body">${bodyHtml}</div>
      </div>
    </div>
  `;
  document.getElementById("modal-close-btn").onclick = closeModal;
  document.getElementById("modal-backdrop").onclick = (e) => {
    if (e.target.id === "modal-backdrop") closeModal();
  };
}

function closeConsoleStream() {
  if (state.consoleSource) {
    state.consoleSource.close();
    state.consoleSource = null;
  }
}

function statusPill(status) {
  const s = String(status || "offline").toLowerCase();
  return `<span class="status-pill status-${esc(s)}"><span class="dot"></span>${esc(s)}</span>`;
}

async function boot() {
  try {
    const res = await api("/api/auth/me");
    state.user = res.user;
    await navigate(state.user.role === "admin" ? "admin-overview" : "servers");
  } catch {
    state.user = null;
    renderAuth();
  }
}

async function navigate(route, opts = {}) {
  closeConsoleStream();
  state.route = route;
  state.sidebarOpen = false;
  if (opts.serverId) {
    state.selectedServerId = opts.serverId;
    state.serverTab = opts.serverTab || "console";
    state.filePath = "/";
    state.editingFile = null;
  }
  renderShell();
  await loadRouteData();
}

async function loadRouteData() {
  try {
    if (state.route === "servers") {
      const res = await api("/api/servers");
      state.cache.servers = res.servers;
      renderShell();
    } else if (state.route === "server-detail" && state.selectedServerId) {
      const res = await api(`/api/servers/${state.selectedServerId}`);
      state.cache.currentServer = res.server;
      renderShell();
      await hydrateServerTab();
    } else if (state.route === "account") {
      const res = await api("/api/account/api-keys");
      state.cache.apiKeys = res.api_keys;
      renderShell();
    } else if (state.route === "admin-overview") {
      const [ov, nodes] = await Promise.all([api("/api/admin/overview"), api("/api/admin/nodes")]);
      state.cache.overview = ov;
      state.cache.nodes = nodes.nodes;
      renderShell();
    } else if (state.route === "admin-nodes") {
      const res = await api("/api/admin/nodes");
      state.cache.nodes = res.nodes;
      renderShell();
    } else if (state.route === "admin-servers") {
      const [srvs, users, nodes, eggs] = await Promise.all([
        api("/api/admin/servers"),
        api("/api/admin/users"),
        api("/api/admin/nodes"),
        api("/api/admin/eggs"),
      ]);
      state.cache.servers = srvs.servers;
      state.cache.users = users.users;
      state.cache.nodes = nodes.nodes;
      state.cache.eggs = eggs.eggs;
      renderShell();
    } else if (state.route === "admin-users") {
      const res = await api("/api/admin/users");
      state.cache.users = res.users;
      renderShell();
    } else if (state.route === "admin-domains") {
      const res = await api("/api/admin/domains");
      state.cache.adminDomains = res;
      renderShell();
    } else if (state.route === "admin-eggs") {
      const res = await api("/api/admin/eggs");
      state.cache.eggs = res.eggs;
      renderShell();
    } else if (state.route === "admin-activity") {
      const res = await api("/api/admin/activity");
      state.cache.activity = res.activity;
      renderShell();
    }
  } catch (err) {
    toast(err.message, "err");
  }
}

// ======================================================================
// Auth View
// ======================================================================
function renderAuth() {
  closeConsoleStream();
  const isLogin = state.authTab === "login";
  appEl.innerHTML = `
    <div class="auth-wrapper">
      <div class="auth-card">
        <div class="brand">
          <div class="brand-badge">P</div>
          <div>
            <div>PteroLite</div>
            <div style="font-size:12px;font-weight:400;color:var(--text-muted)">Lightweight Server & Node Panel</div>
          </div>
        </div>

        <div class="auth-tabs">
          <button class="auth-tab ${isLogin ? "active" : ""}" id="tab-login">Sign In</button>
          <button class="auth-tab ${!isLogin ? "active" : ""}" id="tab-register">Client Sign Up</button>
        </div>

        <form id="auth-form">
          ${
            isLogin
              ? `
            <div class="form-group">
              <label class="form-label">Username or Email</label>
              <input class="input" id="auth-ident" required placeholder="admin@pterolite.local" />
            </div>`
              : `
            <div class="form-group">
              <label class="form-label">Username</label>
              <input class="input" id="auth-username" required placeholder="myusername" />
            </div>
            <div class="form-group">
              <label class="form-label">Email</label>
              <input class="input" type="email" id="auth-email" required placeholder="you@example.com" />
            </div>`
          }
          <div class="form-group">
            <label class="form-label">Password</label>
            <input class="input" type="password" id="auth-pass" required placeholder="••••••••" />
          </div>
          <button class="btn btn-primary" style="width:100%" type="submit">
            ${isLogin ? "Sign In to Panel" : "Create Client Account"}
          </button>
        </form>

        ${
          isLogin
            ? `
          <div class="demo-pills">
            <span>Quick fill:</span>
            <div class="flex-row">
              <button type="button" class="btn btn-sm" id="fill-admin">Admin</button>
              <button type="button" class="btn btn-sm" id="fill-client">Client</button>
            </div>
          </div>`
            : ""
        }
      </div>
    </div>
  `;

  document.getElementById("tab-login").onclick = () => {
    state.authTab = "login";
    renderAuth();
  };
  document.getElementById("tab-register").onclick = () => {
    state.authTab = "register";
    renderAuth();
  };
  if (isLogin) {
    document.getElementById("fill-admin").onclick = () => {
      document.getElementById("auth-ident").value = "admin@pterolite.local";
      document.getElementById("auth-pass").value = "admin123";
    };
    document.getElementById("fill-client").onclick = () => {
      document.getElementById("auth-ident").value = "client@pterolite.local";
      document.getElementById("auth-pass").value = "client123";
    };
  }
  document.getElementById("auth-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      if (isLogin) {
        const res = await api("/api/auth/login", {
          method: "POST",
          body: {
            identifier: document.getElementById("auth-ident").value,
            password: document.getElementById("auth-pass").value,
          },
        });
        state.user = res.user;
      } else {
        const res = await api("/api/auth/register", {
          method: "POST",
          body: {
            username: document.getElementById("auth-username").value,
            email: document.getElementById("auth-email").value,
            password: document.getElementById("auth-pass").value,
          },
        });
        state.user = res.user;
      }
      toast(`Welcome, ${state.user.username}!`);
      await navigate(state.user.role === "admin" ? "admin-overview" : "servers");
    } catch (err) {
      toast(err.message, "err");
    }
  };
}

// ======================================================================
// Main App Shell
// ======================================================================
function routeTitle() {
  const map = {
    servers: "My Servers",
    "server-detail": state.cache.currentServer ? state.cache.currentServer.name : "Server",
    account: "Account & API Keys",
    "admin-overview": "Admin Overview",
    "admin-nodes": "Nodes & Node Linking",
    "admin-servers": "All Servers",
    "admin-users": "Client & Admin Accounts",
    "admin-domains": "Domain Management",
    "admin-eggs": "Eggs & Templates",
    "admin-activity": "Global Audit Log",
  };
  return map[state.route] || "PteroLite";
}

function renderShell() {
  const u = state.user;
  const isAdmin = u && u.role === "admin";
  const navBtn = (id, label, icon) =>
    `<button class="nav-item ${state.route === id || (id === "servers" && state.route === "server-detail") ? "active" : ""}" data-nav="${id}">${icon} <span>${label}</span></button>`;

  appEl.innerHTML = `
    <div class="shell">
      <aside class="sidebar ${state.sidebarOpen ? "open" : ""}">
        <div class="brand" style="padding: 4px 8px;">
          <div class="brand-badge">P</div>
          <div>
            <div>PteroLite</div>
            <div style="font-size:11px;font-weight:500;color:var(--text-dim)">Control Panel</div>
          </div>
        </div>

        <div class="sidebar-section">
          <div class="sidebar-label">Client Portal</div>
          ${navBtn("servers", "My Servers", "🖥️")}
          ${navBtn("account", "Account & API", "🔑")}
        </div>

        ${
          isAdmin
            ? `
          <div class="sidebar-section">
            <div class="sidebar-label">Administration</div>
            ${navBtn("admin-overview", "Overview", "📊")}
            ${navBtn("admin-nodes", "Nodes & Linking", "🔗")}
            ${navBtn("admin-servers", "Servers", "⚙️")}
            ${navBtn("admin-users", "Users (Accounts)", "👥")}
            ${navBtn("admin-domains", "Domains", "🌐")}
            ${navBtn("admin-eggs", "Eggs / Templates", "🥚")}
            ${navBtn("admin-activity", "Audit Log", "📜")}
          </div>`
            : ""
        }

        <div class="sidebar-footer">
          <div class="user-chip">
            <div style="min-width:0">
              <div class="user-chip-name">${esc(u.username)}</div>
              <div style="font-size:11px;color:var(--text-dim);overflow:hidden;text-overflow:ellipsis">${esc(u.email)}</div>
            </div>
            <span class="role-badge role-${esc(u.role)}">${esc(u.role)}</span>
          </div>
          <button class="btn btn-sm" id="logout-btn" style="width:100%;margin-top:8px">Sign Out</button>
        </div>
      </aside>

      <div class="main-area">
        <header class="topbar">
          <div class="topbar-title">
            <button class="mobile-menu-btn" id="mobile-menu-btn">☰</button>
            <span>${esc(routeTitle())}</span>
          </div>
          <div class="flex-row">
            ${
              state.route === "server-detail"
                ? `<button class="btn btn-sm" id="back-to-servers">← All Servers</button>`
                : ""
            }
            <button class="btn btn-sm" id="refresh-btn">↻ Refresh</button>
          </div>
        </header>

        <main class="content" id="page-content">
          ${renderPageBody()}
        </main>
      </div>
    </div>
  `;

  document.querySelectorAll("[data-nav]").forEach((btn) => {
    btn.onclick = () => navigate(btn.getAttribute("data-nav"));
  });
  const menuBtn = document.getElementById("mobile-menu-btn");
  if (menuBtn) {
    menuBtn.onclick = () => {
      state.sidebarOpen = !state.sidebarOpen;
      renderShell();
    };
  }
  document.getElementById("refresh-btn").onclick = () => loadRouteData();
  const backBtn = document.getElementById("back-to-servers");
  if (backBtn) backBtn.onclick = () => navigate("servers");
  document.getElementById("logout-btn").onclick = async () => {
    await api("/api/auth/logout", { method: "POST" });
    state.user = null;
    renderAuth();
  };

  bindPageEvents();
}

function renderPageBody() {
  switch (state.route) {
    case "servers":
      return renderServersList();
    case "server-detail":
      return renderServerDetail();
    case "account":
      return renderAccount();
    case "admin-overview":
      return renderAdminOverview();
    case "admin-nodes":
      return renderAdminNodes();
    case "admin-servers":
      return renderAdminServers();
    case "admin-users":
      return renderAdminUsers();
    case "admin-domains":
      return renderAdminDomains();
    case "admin-eggs":
      return renderAdminEggs();
    case "admin-activity":
      return renderAdminActivity();
    default:
      return `<div class="card">Unknown route</div>`;
  }
}

// ======================================================================
// Client: Servers List & Detail
// ======================================================================
function renderServersList() {
  const srvs = state.cache.servers;
  if (!srvs.length) {
    return `
      <div class="empty-state">
        <h3>No servers assigned to your account yet</h3>
        <p>${
          state.user.role === "admin"
            ? "Create a server in Administration → Servers."
            : "Ask an administrator to provision a server for your account."
        }</p>
        ${
          state.user.role === "admin"
            ? `<button class="btn btn-primary mt-2" id="go-create-srv">Go to Admin Servers</button>`
            : ""
        }
      </div>
    `;
  }

  return `
    <div class="grid-2">
      ${srvs
        .map((s) => {
          const addr = s.primary_allocation
            ? `${s.node_fqdn}:${s.primary_allocation.port}`
            : s.node_fqdn;
          const domainBadge = s.domains?.length
            ? `<span class="status-pill status-verified">${esc(s.domains[0].domain_name)}</span>`
            : "";
          return `
            <div class="card server-card" data-open-server="${s.id}">
              <div class="flex-between">
                <div>
                  <div style="font-size:16px;font-weight:700">${esc(s.name)}</div>
                  <div class="muted" style="font-size:12px">${esc(s.egg_name)} • Node: ${esc(s.node_name)}</div>
                </div>
                <div class="flex-row">
                  ${s.suspended ? `<span class="status-pill status-suspended">Suspended</span>` : statusPill(s.status)}
                </div>
              </div>
              <div class="flex-row mt-2" style="font-size:12.5px">
                <span class="mono" style="background:var(--bg-root);padding:4px 8px;border-radius:6px;border:1px solid var(--border)">${esc(addr)}</span>
                ${domainBadge}
              </div>
              <div class="flex-between mt-2 muted" style="font-size:12px">
                <span>RAM: ${fmtMb(s.memory_mb)} • Disk: ${fmtMb(s.disk_mb)} • CPU: ${s.cpu_limit}%</span>
                <span style="color:var(--accent)">Manage →</span>
              </div>
            </div>
          `;
        })
        .join("")}
    </div>
  `;
}

function renderServerDetail() {
  const s = state.cache.currentServer;
  if (!s) return `<div class="card">Loading server...</div>`;
  const addr = s.primary_allocation ? `${s.node_fqdn}:${s.primary_allocation.port}` : s.node_fqdn;
  const tabBtn = (id, label) =>
    `<button class="subnav-btn ${state.serverTab === id ? "active" : ""}" data-srv-tab="${id}">${label}</button>`;

  let tabBody = "";
  if (state.serverTab === "console") {
    tabBody = `
      <div class="grid-4" style="margin-bottom:16px">
        <div class="card">
          <div class="kpi-label">Power Status</div>
          <div class="mt-1" id="srv-live-status">${statusPill(s.status)}</div>
          <div class="kpi-sub">Node: ${esc(s.node_name)} (${esc(s.node_status)})</div>
        </div>
        <div class="card">
          <div class="kpi-label">Connection Address</div>
          <div class="mono mt-1" style="font-weight:700;font-size:14px">${esc(addr)}</div>
          <div class="kpi-sub"><a href="#" id="copy-addr">Copy Address</a></div>
        </div>
        <div class="card">
          <div class="kpi-label">Limits</div>
          <div style="font-weight:700;font-size:15px" class="mt-1">${fmtMb(s.memory_mb)} / ${s.cpu_limit}% CPU</div>
          <div class="kpi-sub">Disk: ${fmtMb(s.disk_mb)}</div>
        </div>
        <div class="card">
          <div class="kpi-label">Uptime</div>
          <div style="font-weight:700;font-size:15px" class="mt-1" id="srv-live-uptime">${fmtDuration(s.stats?.uptime_seconds || 0)}</div>
          <div class="kpi-sub">Egg: ${esc(s.egg_name)}</div>
        </div>
      </div>

      <div class="card" style="padding:14px">
        <div class="flex-between" style="margin-bottom:12px">
          <div class="flex-row">
            <button class="btn btn-success btn-sm" data-power="start">▶ Start</button>
            <button class="btn btn-warning btn-sm" data-power="restart">↻ Restart</button>
            <button class="btn btn-danger btn-sm" data-power="stop">■ Stop</button>
            <button class="btn btn-danger btn-sm" data-power="kill">✕ Kill</button>
          </div>
          <button class="btn btn-sm" id="seed-demo-btn" title="Write a starter script in the server volume">✨ Create Starter App</button>
        </div>

        <div class="terminal-box">
          <div class="terminal-output" id="terminal-output"></div>
          <form class="terminal-input-row" id="console-cmd-form">
            <span class="terminal-prompt">&gt;</span>
            <input class="terminal-input" id="console-cmd-input" placeholder="Type a command and press Enter..." autocomplete="off" />
          </form>
        </div>
      </div>
    `;
  } else if (state.serverTab === "files") {
    tabBody = `<div class="card" id="files-pane"><div class="muted">Loading files from node...</div></div>`;
  } else if (state.serverTab === "domains") {
    tabBody = `<div id="domains-pane"><div class="card muted">Loading domain links...</div></div>`;
  } else if (state.serverTab === "startup") {
    const schema = s.env_schema || [];
    tabBody = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Startup Configuration</h3>
        </div>
        <form id="startup-form">
          <div class="form-group">
            <label class="form-label">Startup Command Template</label>
            <input class="input mono" id="startup-cmd" value="${esc(s.startup_command)}" />
            <div class="kpi-sub">Resolved preview: <code class="mono">${esc(s.resolved_startup_command)}</code></div>
          </div>
          <div class="grid-2">
            ${schema
              .map(
                (item) => `
              <div class="form-group">
                <label class="form-label">${esc(item.name)} (<span class="mono">${esc(item.env_var)}</span>)</label>
                <input class="input mono env-var-input" data-env="${esc(item.env_var)}" value="${esc(s.env?.[item.env_var] ?? item.default_value ?? "")}" />
                <div class="kpi-sub">${esc(item.description || "")}</div>
              </div>
            `
              )
              .join("")}
          </div>
          <button class="btn btn-primary" type="submit">Save Startup Settings</button>
        </form>
      </div>
    `;
  } else if (state.serverTab === "subusers") {
    tabBody = `<div class="card" id="subusers-pane"><div class="muted">Loading subusers...</div></div>`;
  } else if (state.serverTab === "activity") {
    tabBody = `<div class="card" id="srv-activity-pane"><div class="muted">Loading activity...</div></div>`;
  }

  return `
    ${
      s.node_status !== "online"
        ? `<div class="card" style="border-color:rgba(245,158,11,0.5);background:rgba(245,158,11,0.08);margin-bottom:14px">
            <strong>Node '${esc(s.node_name)}' is ${esc(s.node_status)}.</strong>
            <span class="muted">Start or link <code>node_agent.py</code> to run commands and manage files on this server.</span>
          </div>`
        : ""
    }
    <div class="subnav">
      ${tabBtn("console", "Console")}
      ${tabBtn("files", "File Manager")}
      ${tabBtn("domains", "Domain Linking")}
      ${tabBtn("startup", "Startup")}
      ${tabBtn("subusers", "Subusers")}
      ${tabBtn("activity", "Activity")}
    </div>
    ${tabBody}
  `;
}

async function hydrateServerTab() {
  const s = state.cache.currentServer;
  if (!s) return;

  if (state.serverTab === "console") {
    startConsoleStream(s);
  } else if (state.serverTab === "files") {
    await loadFilesPane();
  } else if (state.serverTab === "domains") {
    await loadDomainsPane();
  } else if (state.serverTab === "subusers") {
    await loadSubusersPane();
  } else if (state.serverTab === "activity") {
    const res = await api(`/api/servers/${s.id}/activity`);
    const pane = document.getElementById("srv-activity-pane");
    if (pane) {
      pane.innerHTML = `
        <h3 class="card-title" style="margin-bottom:12px">Server Activity</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Event</th><th>User</th><th>Time</th></tr></thead>
            <tbody>
              ${
                res.activity.length
                  ? res.activity
                      .map(
                        (a) =>
                          `<tr><td class="mono">${esc(a.event)}</td><td>${esc(a.username || "system")}</td><td class="muted">${fmtTime(a.created_at)}</td></tr>`
                      )
                      .join("")
                  : `<tr><td colspan="3" class="muted">No activity recorded yet.</td></tr>`
              }
            </tbody>
          </table>
        </div>
      `;
    }
  }
}

function appendTerminalLine(entry) {
  const out = document.getElementById("terminal-output");
  if (!out) return;
  const line = document.createElement("div");
  const stream = entry.stream || "stdout";
  line.className = `log-line log-${stream}`;
  const ts = entry.ts ? new Date(entry.ts * 1000).toLocaleTimeString() : "";
  line.innerHTML = `<span class="log-ts">[${esc(ts)}]</span><span>${esc(entry.text || "")}</span>`;
  out.appendChild(line);
  out.scrollTop = out.scrollHeight;
}

function startConsoleStream(s) {
  closeConsoleStream();
  const out = document.getElementById("terminal-output");
  if (out) out.innerHTML = "";
  const es = new EventSource(`/api/servers/${s.id}/console/stream`);
  state.consoleSource = es;

  es.addEventListener("init", (e) => {
    const data = JSON.parse(e.data);
    if (out) out.innerHTML = "";
    if (data.lines?.length) {
      data.lines.forEach(appendTerminalLine);
    } else {
      appendTerminalLine({
        ts: Math.floor(Date.now() / 1000),
        stream: "daemon",
        text: "[Panel] Connected to live console stream. Press Start to boot server.",
      });
    }
  });
  es.addEventListener("log", (e) => {
    appendTerminalLine(JSON.parse(e.data));
  });
  es.addEventListener("status", (e) => {
    const data = JSON.parse(e.data);
    const el = document.getElementById("srv-live-status");
    if (el) el.innerHTML = statusPill(data.status);
  });
  es.addEventListener("stats", (e) => {
    const data = JSON.parse(e.data);
    const stEl = document.getElementById("srv-live-status");
    const upEl = document.getElementById("srv-live-uptime");
    if (stEl && data.status) stEl.innerHTML = statusPill(data.status);
    if (upEl && data.stats) upEl.textContent = fmtDuration(data.stats.uptime_seconds || 0);
  });
}

async function loadFilesPane() {
  const s = state.cache.currentServer;
  const pane = document.getElementById("files-pane");
  if (!pane) return;

  if (state.editingFile !== null) {
    try {
      const res = await api(
        `/api/servers/${s.id}/files/content?path=${encodeURIComponent(state.editingFile)}`
      );
      pane.innerHTML = `
        <div class="flex-between" style="margin-bottom:12px">
          <div class="mono" style="font-weight:700">Editing: ${esc(state.editingFile)}</div>
          <div class="flex-row">
            <button class="btn btn-sm" id="file-back-btn">← Back</button>
            <button class="btn btn-primary btn-sm" id="file-save-btn">Save File</button>
          </div>
        </div>
        <textarea class="textarea" id="file-editor-area" rows="18">${esc(res.content)}</textarea>
      `;
      document.getElementById("file-back-btn").onclick = () => {
        state.editingFile = null;
        loadFilesPane();
      };
      document.getElementById("file-save-btn").onclick = async () => {
        try {
          await api(`/api/servers/${s.id}/files/content`, {
            method: "PUT",
            body: {
              path: state.editingFile,
              content: document.getElementById("file-editor-area").value,
            },
          });
          toast("File saved");
        } catch (err) {
          toast(err.message, "err");
        }
      };
    } catch (err) {
      pane.innerHTML = `<div class="danger">${esc(err.message)}</div><button class="btn btn-sm mt-2" id="file-back-btn">← Back</button>`;
      document.getElementById("file-back-btn").onclick = () => {
        state.editingFile = null;
        loadFilesPane();
      };
    }
    return;
  }

  try {
    const res = await api(`/api/servers/${s.id}/files?path=${encodeURIComponent(state.filePath)}`);
    const entries = res.entries || [];
    const parentPath =
      state.filePath === "/"
        ? null
        : "/" + state.filePath.split("/").filter(Boolean).slice(0, -1).join("/");

    pane.innerHTML = `
      <div class="flex-between" style="margin-bottom:12px">
        <div class="flex-row">
          <span class="mono" style="font-weight:700">Path: ${esc(state.filePath)}</span>
          ${parentPath !== null ? `<button class="btn btn-sm" id="file-up-btn">↑ Up</button>` : ""}
        </div>
        <div class="flex-row">
          <button class="btn btn-sm" id="new-folder-btn">+ Folder</button>
          <button class="btn btn-primary btn-sm" id="new-file-btn">+ New File</button>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Name</th><th>Size</th><th>Modified</th><th>Actions</th></tr></thead>
          <tbody>
            ${
              entries.length
                ? entries
                    .map((entry) => {
                      const nextPath = (state.filePath === "/" ? "" : state.filePath) + "/" + entry.name;
                      return `
                        <tr>
                          <td>
                            <a href="#" class="file-open-link" data-path="${esc(nextPath)}" data-dir="${entry.is_dir ? "1" : "0"}">
                              ${entry.is_dir ? "📁" : "📄"} <span class="mono">${esc(entry.name)}</span>
                            </a>
                          </td>
                          <td class="muted">${entry.is_dir ? "—" : fmtBytes(entry.size)}</td>
                          <td class="muted">${fmtTime(entry.modified_at)}</td>
                          <td>
                            <button class="btn btn-danger btn-sm file-del-btn" data-path="${esc(nextPath)}">Delete</button>
                          </td>
                        </tr>
                      `;
                    })
                    .join("")
                : `<tr><td colspan="4" class="muted">Directory is empty. Create a file or click "Create Starter App" in Console.</td></tr>`
            }
          </tbody>
        </table>
      </div>
    `;

    const upBtn = document.getElementById("file-up-btn");
    if (upBtn) {
      upBtn.onclick = () => {
        state.filePath = parentPath || "/";
        loadFilesPane();
      };
    }
    document.querySelectorAll(".file-open-link").forEach((el) => {
      el.onclick = (e) => {
        e.preventDefault();
        const p = el.getAttribute("data-path");
        if (el.getAttribute("data-dir") === "1") {
          state.filePath = p;
        } else {
          state.editingFile = p;
        }
        loadFilesPane();
      };
    });
    document.querySelectorAll(".file-del-btn").forEach((btn) => {
      btn.onclick = async () => {
        const p = btn.getAttribute("data-path");
        if (!confirm(`Delete ${p}?`)) return;
        try {
          await api(`/api/servers/${s.id}/files/action`, {
            method: "POST",
            body: { action: "delete", path: p },
          });
          toast("Deleted");
          loadFilesPane();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });
    document.getElementById("new-folder-btn").onclick = async () => {
      const name = prompt("New folder name:");
      if (!name) return;
      const p = (state.filePath === "/" ? "" : state.filePath) + "/" + name.trim();
      try {
        await api(`/api/servers/${s.id}/files/action`, {
          method: "POST",
          body: { action: "mkdir", path: p },
        });
        loadFilesPane();
      } catch (err) {
        toast(err.message, "err");
      }
    };
    document.getElementById("new-file-btn").onclick = () => {
      const name = prompt("New file name (e.g. main.py):");
      if (!name) return;
      const p = (state.filePath === "/" ? "" : state.filePath) + "/" + name.trim();
      api(`/api/servers/${s.id}/files/content`, {
        method: "PUT",
        body: { path: p, content: "" },
      })
        .then(() => {
          state.editingFile = p;
          loadFilesPane();
        })
        .catch((err) => toast(err.message, "err"));
    };
  } catch (err) {
    pane.innerHTML = `<div class="muted">${esc(err.message)}</div>`;
  }
}

async function loadDomainsPane() {
  const s = state.cache.currentServer;
  const pane = document.getElementById("domains-pane");
  if (!pane) return;

  try {
    const res = await api(`/api/servers/${s.id}/domains`);
    const domains = res.domains || [];
    const baseDomains = res.base_domains || [];
    const defaultPort = s.primary_allocation?.port || 8080;

    pane.innerHTML = `
      <div class="grid-2" style="margin-bottom:16px">
        <div class="card">
          <div class="card-header"><h3 class="card-title">Link Custom Domain</h3></div>
          <form id="custom-domain-form">
            <div class="form-group">
              <label class="form-label">Domain / Hostname</label>
              <input class="input mono" id="cd-name" required placeholder="play.yourdomain.com" />
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label class="form-label">Link Mode</label>
                <select class="select" id="cd-type">
                  <option value="http_proxy">HTTP Reverse Proxy</option>
                  <option value="srv">Game SRV Record</option>
                  <option value="a_record">Direct A Record</option>
                  <option value="cname">CNAME Alias</option>
                </select>
              </div>
              <div class="form-group">
                <label class="form-label">Target Port</label>
                <input class="input mono" type="number" id="cd-port" value="${defaultPort}" />
              </div>
            </div>
            <button class="btn btn-primary" type="submit">Link Custom Domain</button>
          </form>
        </div>

        <div class="card">
          <div class="card-header"><h3 class="card-title">Claim Free Subdomain</h3></div>
          ${
            baseDomains.length
              ? `
            <form id="subdomain-form">
              <div class="form-group">
                <label class="form-label">Subdomain Prefix</label>
                <div class="flex-row">
                  <input class="input mono" id="sd-label" required placeholder="myserver" style="flex:1" />
                  <select class="select mono" id="sd-base" style="flex:1">
                    ${baseDomains.map((b) => `<option value="${b.id}">.${esc(b.domain)}</option>`).join("")}
                  </select>
                </div>
              </div>
              <div class="grid-2">
                <div class="form-group">
                  <label class="form-label">Link Mode</label>
                  <select class="select" id="sd-type">
                    <option value="http_proxy">HTTP Reverse Proxy</option>
                    <option value="srv">Game SRV Record</option>
                  </select>
                </div>
                <div class="form-group">
                  <label class="form-label">Target Port</label>
                  <input class="input mono" type="number" id="sd-port" value="${defaultPort}" />
                </div>
              </div>
              <button class="btn btn-primary" type="submit">Claim Subdomain</button>
            </form>`
              : `<div class="muted">No base domains configured by an administrator yet.</div>`
          }
        </div>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Linked Domains (${domains.length})</h3></div>
        ${
          domains.length
            ? domains
                .map(
                  (d) => `
            <div style="border:1px solid var(--border);border-radius:8px;padding:14px;margin-bottom:12px;background:var(--bg-root)">
              <div class="flex-between">
                <div class="flex-row">
                  <span class="mono" style="font-size:15px;font-weight:700">${esc(d.domain_name)}</span>
                  <span class="role-badge role-client">${esc(d.link_type)}</span>
                  ${statusPill(d.dns_status)}
                </div>
                <div class="flex-row">
                  <button class="btn btn-sm dom-verify-btn" data-id="${d.id}">Check DNS</button>
                  <button class="btn btn-sm dom-cfg-btn" data-id="${d.id}">Proxy / DNS Config</button>
                  <button class="btn btn-danger btn-sm dom-del-btn" data-id="${d.id}">Unlink</button>
                </div>
              </div>
              <div class="muted mt-1" style="font-size:12.5px">
                Target: <span class="mono">${esc(s.node_fqdn)}:${d.target_port}</span> — ${esc(d.dns_detail)}
              </div>
            </div>
          `
                )
                .join("")
            : `<div class="muted">No domains linked to this server yet.</div>`
        }
      </div>
    `;

    document.getElementById("custom-domain-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api(`/api/servers/${s.id}/domains`, {
          method: "POST",
          body: {
            domain_name: document.getElementById("cd-name").value,
            link_type: document.getElementById("cd-type").value,
            target_port: Number(document.getElementById("cd-port").value),
          },
        });
        toast("Domain linked!");
        loadDomainsPane();
      } catch (err) {
        toast(err.message, "err");
      }
    };

    const sdForm = document.getElementById("subdomain-form");
    if (sdForm) {
      sdForm.onsubmit = async (e) => {
        e.preventDefault();
        try {
          await api(`/api/servers/${s.id}/domains`, {
            method: "POST",
            body: {
              subdomain: document.getElementById("sd-label").value,
              base_domain_id: Number(document.getElementById("sd-base").value),
              link_type: document.getElementById("sd-type").value,
              target_port: Number(document.getElementById("sd-port").value),
            },
          });
          toast("Subdomain claimed and linked!");
          loadDomainsPane();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    }

    document.querySelectorAll(".dom-verify-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const r = await api(`/api/servers/${s.id}/domains/${btn.getAttribute("data-id")}/verify`, {
            method: "POST",
          });
          toast(r.dns.verified ? "DNS verified!" : `DNS status: ${r.dns.dns_status}`, r.dns.verified ? "ok" : "err");
          loadDomainsPane();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });

    document.querySelectorAll(".dom-del-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/servers/${s.id}/domains/${btn.getAttribute("data-id")}`, { method: "DELETE" });
          toast("Domain unlinked");
          loadDomainsPane();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });

    document.querySelectorAll(".dom-cfg-btn").forEach((btn) => {
      btn.onclick = () => {
        const dom = domains.find((x) => String(x.id) === btn.getAttribute("data-id"));
        if (!dom) return;
        showModal(
          `DNS & Proxy Config — ${dom.domain_name}`,
          `
            <div class="form-group">
              <div class="flex-between"><label class="form-label">DNS Records</label><button class="btn btn-sm" id="cp-dns">Copy</button></div>
              <pre class="code-block">${esc(dom.configs.dns)}</pre>
            </div>
            <div class="form-group">
              <div class="flex-between"><label class="form-label">Nginx Reverse Proxy</label><button class="btn btn-sm" id="cp-nginx">Copy</button></div>
              <pre class="code-block">${esc(dom.configs.nginx)}</pre>
            </div>
            <div class="form-group">
              <div class="flex-between"><label class="form-label">Caddyfile</label><button class="btn btn-sm" id="cp-caddy">Copy</button></div>
              <pre class="code-block">${esc(dom.configs.caddy)}</pre>
            </div>
          `,
          true
        );
        document.getElementById("cp-dns").onclick = () => copyText(dom.configs.dns);
        document.getElementById("cp-nginx").onclick = () => copyText(dom.configs.nginx);
        document.getElementById("cp-caddy").onclick = () => copyText(dom.configs.caddy);
      };
    });
  } catch (err) {
    pane.innerHTML = `<div class="card">${esc(err.message)}</div>`;
  }
}

async function loadSubusersPane() {
  const s = state.cache.currentServer;
  const pane = document.getElementById("subusers-pane");
  if (!pane) return;
  try {
    const res = await api(`/api/servers/${s.id}/subusers`);
    const subs = res.subusers || [];
    pane.innerHTML = `
      <div class="card-header">
        <h3 class="card-title">Subusers</h3>
      </div>
      <form id="subuser-form" class="flex-row" style="margin-bottom:14px">
        <input class="input" id="sub-ident" required placeholder="Username or email of client account" style="max-width:340px" />
        <button class="btn btn-primary" type="submit">Add Subuser</button>
      </form>
      <div class="table-wrap">
        <table>
          <thead><tr><th>User</th><th>Email</th><th>Permissions</th><th>Actions</th></tr></thead>
          <tbody>
            ${
              subs.length
                ? subs
                    .map(
                      (sub) => `
                  <tr>
                    <td>${esc(sub.username)}</td>
                    <td class="muted">${esc(sub.email)}</td>
                    <td class="mono" style="font-size:12px">${esc(sub.permissions.join(", "))}</td>
                    <td><button class="btn btn-danger btn-sm sub-del-btn" data-id="${sub.id}">Remove</button></td>
                  </tr>
                `
                    )
                    .join("")
                : `<tr><td colspan="4" class="muted">No subusers added.</td></tr>`
            }
          </tbody>
        </table>
      </div>
    `;
    document.getElementById("subuser-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api(`/api/servers/${s.id}/subusers`, {
          method: "POST",
          body: { identifier: document.getElementById("sub-ident").value },
        });
        toast("Subuser added");
        loadSubusersPane();
      } catch (err) {
        toast(err.message, "err");
      }
    };
    document.querySelectorAll(".sub-del-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/servers/${s.id}/subusers/${b.getAttribute("data-id")}`, { method: "DELETE" });
        loadSubusersPane();
      };
    });
  } catch (err) {
    pane.innerHTML = `<div class="muted">${esc(err.message)}</div>`;
  }
}

// ======================================================================
// Client: Account & API Keys
// ======================================================================
function renderAccount() {
  const u = state.user;
  const keys = state.cache.apiKeys || [];
  return `
    <div class="grid-2">
      <div class="card">
        <div class="card-header"><h3 class="card-title">Profile Settings</h3></div>
        <form id="profile-form">
          <div class="form-group">
            <label class="form-label">Username</label>
            <input class="input" id="prof-user" value="${esc(u.username)}" required />
          </div>
          <div class="form-group">
            <label class="form-label">Email</label>
            <input class="input" type="email" id="prof-email" value="${esc(u.email)}" required />
          </div>
          <button class="btn btn-primary" type="submit">Update Profile</button>
        </form>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Change Password</h3></div>
        <form id="pw-form">
          <div class="form-group">
            <label class="form-label">Current Password</label>
            <input class="input" type="password" id="pw-cur" required />
          </div>
          <div class="form-group">
            <label class="form-label">New Password</label>
            <input class="input" type="password" id="pw-new" required minlength="6" />
          </div>
          <button class="btn btn-primary" type="submit">Update Password</button>
        </form>
      </div>
    </div>

    <div class="card mt-3">
      <div class="card-header">
        <h3 class="card-title">API Keys</h3>
        <button class="btn btn-primary btn-sm" id="create-key-btn">+ Generate API Key</button>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Name</th><th>Prefix</th><th>Scope</th><th>Last Used</th><th>Actions</th></tr></thead>
          <tbody>
            ${
              keys.length
                ? keys
                    .map(
                      (k) => `
                  <tr>
                    <td>${esc(k.name)}</td>
                    <td class="mono">${esc(k.key_prefix)}...</td>
                    <td><span class="role-badge role-${esc(k.role_scope)}">${esc(k.role_scope)}</span></td>
                    <td class="muted">${fmtTime(k.last_used_at)}</td>
                    <td><button class="btn btn-danger btn-sm key-del-btn" data-id="${k.id}">Revoke</button></td>
                  </tr>`
                    )
                    .join("")
                : `<tr><td colspan="5" class="muted">No API keys created yet.</td></tr>`
            }
          </tbody>
        </table>
      </div>
    </div>
  `;
}

// ======================================================================
// Admin Views
// ======================================================================
function renderAdminOverview() {
  const ov = state.cache.overview;
  if (!ov) return `<div class="card">Loading overview...</div>`;
  const st = ov.stats;
  const memPct = st.total_memory_mb ? Math.min(100, Math.round((st.allocated_memory_mb / st.total_memory_mb) * 100)) : 0;
  const diskPct = st.total_disk_mb ? Math.min(100, Math.round((st.allocated_disk_mb / st.total_disk_mb) * 100)) : 0;

  return `
    <div class="grid-4">
      <div class="card">
        <div class="kpi-label">Nodes Online</div>
        <div class="kpi-val">${st.nodes_online} / ${st.nodes_total}</div>
        <div class="kpi-sub">Linked daemon hosts</div>
      </div>
      <div class="card">
        <div class="kpi-label">Active Servers</div>
        <div class="kpi-val">${st.servers_running} / ${st.servers_total}</div>
        <div class="kpi-sub">${st.allocations_used} / ${st.allocations_total} ports assigned</div>
      </div>
      <div class="card">
        <div class="kpi-label">Accounts</div>
        <div class="kpi-val">${st.users}</div>
        <div class="kpi-sub">${st.clients} clients • ${st.admins} admins</div>
      </div>
      <div class="card">
        <div class="kpi-label">Linked Domains</div>
        <div class="kpi-val">${st.domains_total}</div>
        <div class="kpi-sub">Custom & subdomains</div>
      </div>
    </div>

    <div class="grid-2 mt-3">
      <div class="card">
        <h3 class="card-title">Cluster Capacity</h3>
        <div class="mt-2">
          <div class="flex-between"><span>Memory Allocated</span><span class="mono">${fmtMb(st.allocated_memory_mb)} / ${fmtMb(st.total_memory_mb)} (${memPct}%)</span></div>
          <div class="progress-bar"><div class="progress-fill" style="width:${memPct}%"></div></div>
        </div>
        <div class="mt-3">
          <div class="flex-between"><span>Disk Allocated</span><span class="mono">${fmtMb(st.allocated_disk_mb)} / ${fmtMb(st.total_disk_mb)} (${diskPct}%)</span></div>
          <div class="progress-bar"><div class="progress-fill" style="width:${diskPct}%"></div></div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <h3 class="card-title">Node Health</h3>
          <button class="btn btn-sm" id="ov-go-nodes">Manage Nodes →</button>
        </div>
        ${state.cache.nodes
          .map(
            (n) => `
          <div class="flex-between" style="padding:8px 0;border-bottom:1px solid var(--border)">
            <div>
              <strong>${esc(n.name)}</strong>
              <div class="mono muted" style="font-size:12px">${esc(n.scheme)}://${esc(n.fqdn)}:${n.daemon_port}</div>
            </div>
            ${statusPill(n.status)}
          </div>
        `
          )
          .join("")}
      </div>
    </div>

    <div class="card mt-3">
      <h3 class="card-title" style="margin-bottom:10px">Recent Audit Activity</h3>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Event</th><th>User</th><th>Time</th></tr></thead>
          <tbody>
            ${(ov.recent_activity || [])
              .map(
                (a) =>
                  `<tr><td class="mono">${esc(a.event)}</td><td>${esc(a.username || "system")}</td><td class="muted">${fmtTime(a.created_at)}</td></tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderAdminNodes() {
  const nodes = state.cache.nodes || [];
  return `
    <div class="flex-between" style="margin-bottom:16px">
      <div class="muted">Link local or remote machines running <code>node_agent.py</code>.</div>
      <button class="btn btn-primary" id="new-node-btn">+ Add & Link Node</button>
    </div>
    <div class="grid-2">
      ${nodes
        .map((n) => {
          const tel = n.telemetry || {};
          const cpu = tel.cpu_percent !== undefined ? `${tel.cpu_percent}%` : "—";
          const ram = tel.memory_total_mb ? `${fmtMb(tel.memory_used_mb)} / ${fmtMb(tel.memory_total_mb)}` : `${fmtMb(n.memory_mb)} cap`;
          return `
            <div class="card">
              <div class="flex-between">
                <div>
                  <div style="font-size:16px;font-weight:700">${esc(n.name)}</div>
                  <div class="mono muted" style="font-size:12px">${esc(n.scheme)}://${esc(n.fqdn)}:${n.daemon_port}</div>
                </div>
                ${statusPill(n.status)}
              </div>
              <div class="grid-3 mt-2" style="font-size:12px;background:var(--bg-root);padding:10px;border-radius:8px;border:1px solid var(--border)">
                <div><div class="muted">CPU</div><strong>${esc(cpu)}</strong></div>
                <div><div class="muted">RAM</div><strong>${esc(ram)}</strong></div>
                <div><div class="muted">Ports</div><strong>${n.allocations_used}/${n.allocations_total} used</strong></div>
              </div>
              <div class="muted mt-1" style="font-size:12px">
                OS: ${esc(tel.os || "Not linked yet")} • Servers: ${n.servers_count} • Last seen: ${fmtTime(n.last_seen_at)}
              </div>
              <div class="flex-row mt-2">
                <button class="btn btn-primary btn-sm node-link-btn" data-id="${n.id}">🔗 Link / Token</button>
                <button class="btn btn-sm node-alloc-btn" data-id="${n.id}">🔌 Allocations</button>
                <button class="btn btn-sm node-ping-btn" data-id="${n.id}">Ping</button>
                <button class="btn btn-danger btn-sm node-del-btn" data-id="${n.id}">Delete</button>
              </div>
            </div>
          `;
        })
        .join("")}
    </div>
  `;
}

function renderAdminServers() {
  const srvs = state.cache.servers || [];
  return `
    <div class="flex-between" style="margin-bottom:16px">
      <div class="muted">Provision and manage servers across all client accounts and nodes.</div>
      <button class="btn btn-primary" id="new-server-btn">+ Create Server</button>
    </div>
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Server</th><th>Owner</th><th>Node & Port</th><th>Egg</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>
            ${srvs
              .map((s) => {
                const port = s.primary_allocation ? `:${s.primary_allocation.port}` : "";
                return `
                  <tr>
                    <td>
                      <a href="#" class="admin-open-srv" data-id="${s.id}"><strong>${esc(s.name)}</strong></a>
                      <div class="mono muted" style="font-size:11px">${esc(s.uuid.slice(0, 12))}</div>
                    </td>
                    <td>${esc(s.owner_username)}</td>
                    <td class="mono">${esc(s.node_name)} (${esc(s.node_fqdn)}${esc(port)})</td>
                    <td>${esc(s.egg_name)}</td>
                    <td>${s.suspended ? `<span class="status-pill status-suspended">Suspended</span>` : statusPill(s.status)}</td>
                    <td class="flex-row">
                      <button class="btn btn-sm admin-open-srv" data-id="${s.id}">Console</button>
                      <button class="btn btn-warning btn-sm srv-susp-btn" data-id="${s.id}" data-susp="${s.suspended ? "1" : "0"}">${s.suspended ? "Unsuspend" : "Suspend"}</button>
                      <button class="btn btn-danger btn-sm srv-del-btn" data-id="${s.id}">Delete</button>
                    </td>
                  </tr>
                `;
              })
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderAdminUsers() {
  const users = state.cache.users || [];
  return `
    <div class="flex-between" style="margin-bottom:16px">
      <div class="muted">Manage Client and Admin accounts.</div>
      <button class="btn btn-primary" id="new-user-btn">+ Create Account</button>
    </div>
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>ID</th><th>Username</th><th>Email</th><th>Role</th><th>Servers</th><th>State</th><th>Actions</th></tr></thead>
          <tbody>
            ${users
              .map(
                (u) => `
              <tr>
                <td class="mono">#${u.id}</td>
                <td><strong>${esc(u.username)}</strong></td>
                <td class="muted">${esc(u.email)}</td>
                <td><span class="role-badge role-${esc(u.role)}">${esc(u.role)}</span></td>
                <td>${u.server_count}</td>
                <td>${u.suspended ? `<span class="status-pill status-suspended">Suspended</span>` : `<span class="status-pill status-online">Active</span>`}</td>
                <td class="flex-row">
                  <button class="btn btn-sm usr-role-btn" data-id="${u.id}" data-role="${u.role === "admin" ? "client" : "admin"}">
                    Make ${u.role === "admin" ? "Client" : "Admin"}
                  </button>
                  <button class="btn btn-warning btn-sm usr-susp-btn" data-id="${u.id}" data-susp="${u.suspended ? "1" : "0"}">
                    ${u.suspended ? "Unsuspend" : "Suspend"}
                  </button>
                  <button class="btn btn-danger btn-sm usr-del-btn" data-id="${u.id}">Delete</button>
                </td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderAdminDomains() {
  const { base_domains = [], domains = [] } = state.cache.adminDomains;
  return `
    <div class="grid-2">
      <div class="card">
        <div class="card-header"><h3 class="card-title">Add Wildcard Base Domain</h3></div>
        <p class="muted" style="font-size:12.5px;margin-top:0">Clients can claim 1-click subdomains (e.g., <code>srv1.play.yourdomain.com</code>) under any base domain listed here.</p>
        <form id="base-domain-form">
          <div class="form-group">
            <label class="form-label">Base Domain</label>
            <input class="input mono" id="bd-domain" required placeholder="play.yourdomain.com" />
          </div>
          <div class="grid-2">
            <div class="form-group">
              <label class="form-label">Target IP / Host</label>
              <input class="input mono" id="bd-ip" placeholder="127.0.0.1" />
            </div>
            <div class="form-group">
              <label class="form-label">Record Type</label>
              <select class="select" id="bd-type">
                <option value="A">A Record</option>
                <option value="SRV">SRV Record</option>
                <option value="CNAME">CNAME</option>
              </select>
            </div>
          </div>
          <button class="btn btn-primary" type="submit">Add Base Domain</button>
        </form>
      </div>

      <div class="card">
        <div class="card-header"><h3 class="card-title">Configured Base Domains</h3></div>
        ${
          base_domains.length
            ? base_domains
                .map(
                  (b) => `
              <div class="flex-between" style="padding:8px 0;border-bottom:1px solid var(--border)">
                <div>
                  <span class="mono" style="font-weight:700">*.${esc(b.domain)}</span>
                  <div class="muted" style="font-size:12px">${esc(b.record_type)} → ${esc(b.target_ip || "Node IP")}</div>
                </div>
                <button class="btn btn-danger btn-sm bd-del-btn" data-id="${b.id}">Delete</button>
              </div>
            `
                )
                .join("")
            : `<div class="muted">No base domains configured.</div>`
        }
      </div>
    </div>

    <div class="card mt-3">
      <div class="card-header"><h3 class="card-title">All Linked Server Domains (${domains.length})</h3></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Domain</th><th>Server</th><th>Owner</th><th>Target</th><th>DNS Status</th><th>Actions</th></tr></thead>
          <tbody>
            ${
              domains.length
                ? domains
                    .map(
                      (d) => `
                  <tr>
                    <td class="mono"><strong>${esc(d.domain_name)}</strong></td>
                    <td>${esc(d.server_name)}</td>
                    <td>${esc(d.owner_username)}</td>
                    <td class="mono">${esc(d.node_fqdn)}:${d.target_port}</td>
                    <td>${statusPill(d.dns_status)}</td>
                    <td><button class="btn btn-danger btn-sm adm-dom-del" data-id="${d.id}">Unlink</button></td>
                  </tr>
                `
                    )
                    .join("")
                : `<tr><td colspan="6" class="muted">No client domains linked yet.</td></tr>`
            }
          </tbody>
        </table>
      </div>
    </div>
  `;
}

function renderAdminEggs() {
  const eggs = state.cache.eggs || [];
  return `
    <div class="flex-between" style="margin-bottom:16px">
      <div class="muted">Eggs define startup templates and environment variables for servers.</div>
      <button class="btn btn-primary" id="new-egg-btn">+ Create Egg</button>
    </div>
    <div class="grid-2">
      ${eggs
        .map(
          (e) => `
        <div class="card">
          <div class="flex-between">
            <div>
              <div style="font-weight:700;font-size:15px">${esc(e.name)}</div>
              <div class="muted" style="font-size:12px">${esc(e.category)} • Default port ${e.default_port}</div>
            </div>
            <button class="btn btn-danger btn-sm egg-del-btn" data-id="${e.id}">Delete</button>
          </div>
          <p class="muted" style="font-size:12.5px">${esc(e.description)}</p>
          <div class="code-block">${esc(e.startup_command)}</div>
        </div>
      `
        )
        .join("")}
    </div>
  `;
}

function renderAdminActivity() {
  const logs = state.cache.activity || [];
  return `
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Event</th><th>User</th><th>IP</th><th>Details</th><th>Time</th></tr></thead>
          <tbody>
            ${logs
              .map(
                (a) => `
              <tr>
                <td class="mono">${esc(a.event)}</td>
                <td>${esc(a.username || "system")}</td>
                <td class="mono muted">${esc(a.ip_address || "—")}</td>
                <td class="mono muted" style="font-size:11.5px">${esc(a.detail_json)}</td>
                <td class="muted">${fmtTime(a.created_at)}</td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

// ======================================================================
// Event Binding & Modals
// ======================================================================
function bindPageEvents() {
  if (state.route === "servers") {
    document.querySelectorAll("[data-open-server]").forEach((el) => {
      el.onclick = () => navigate("server-detail", { serverId: el.getAttribute("data-open-server") });
    });
    const goCreate = document.getElementById("go-create-srv");
    if (goCreate) goCreate.onclick = () => navigate("admin-servers");
  }

  if (state.route === "server-detail") {
    const s = state.cache.currentServer;
    document.querySelectorAll("[data-srv-tab]").forEach((btn) => {
      btn.onclick = () => {
        state.serverTab = btn.getAttribute("data-srv-tab");
        if (state.serverTab !== "console") closeConsoleStream();
        renderShell();
        hydrateServerTab();
      };
    });

    if (state.serverTab === "console" && s) {
      const cpAddr = document.getElementById("copy-addr");
      if (cpAddr) {
        cpAddr.onclick = (e) => {
          e.preventDefault();
          const addr = s.primary_allocation ? `${s.node_fqdn}:${s.primary_allocation.port}` : s.node_fqdn;
          copyText(addr);
        };
      }
      document.querySelectorAll("[data-power]").forEach((btn) => {
        btn.onclick = async () => {
          const action = btn.getAttribute("data-power");
          try {
            await api(`/api/servers/${s.id}/power`, { method: "POST", body: { action } });
            toast(`Power action '${action}' sent`);
          } catch (err) {
            toast(err.message, "err");
          }
        };
      });
      const cmdForm = document.getElementById("console-cmd-form");
      if (cmdForm) {
        cmdForm.onsubmit = async (e) => {
          e.preventDefault();
          const inp = document.getElementById("console-cmd-input");
          const cmd = inp.value;
          if (!cmd.trim()) return;
          inp.value = "";
          try {
            await api(`/api/servers/${s.id}/command`, { method: "POST", body: { command: cmd } });
          } catch (err) {
            toast(err.message, "err");
          }
        };
      }
      const seedBtn = document.getElementById("seed-demo-btn");
      if (seedBtn) {
        seedBtn.onclick = async () => {
          const demoCode = `import http.server, os, sys, threading, time\n\nport = int(os.environ.get("SERVER_PORT", "8090"))\nprint(f"Demo server booting on port {port}...", flush=True)\n\nclass Handler(http.server.BaseHTTPRequestHandler):\n    def do_GET(self):\n        body = b"Hello from PteroLite Server!\\n"\n        self.send_response(200)\n        self.send_header("Content-Type", "text/plain")\n        self.send_header("Content-Length", str(len(body)))\n        self.end_headers()\n        self.wfile.write(body)\n\nhttpd = http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler)\nthreading.Thread(target=httpd.serve_forever, daemon=True).start()\nprint(f"HTTP listener active at http://127.0.0.1:{port}", flush=True)\n\nfor line in sys.stdin:\n    cmd = line.strip()\n    print(f"Executed console command: {cmd}", flush=True)\n    if cmd in ("stop", "quit", "exit"):\n        break\n`;
          try {
            await api(`/api/servers/${s.id}/files/content`, {
              method: "PUT",
              body: { path: "/main.py", content: demoCode },
            });
            toast("Starter main.py created! Click Start to run it.");
          } catch (err) {
            toast(err.message, "err");
          }
        };
      }
    }

    if (state.serverTab === "startup" && s) {
      const form = document.getElementById("startup-form");
      if (form) {
        form.onsubmit = async (e) => {
          e.preventDefault();
          const env = {};
          document.querySelectorAll(".env-var-input").forEach((inp) => {
            env[inp.getAttribute("data-env")] = inp.value;
          });
          try {
            const res = await api(`/api/servers/${s.id}/startup`, {
              method: "PUT",
              body: { startup_command: document.getElementById("startup-cmd").value, env },
            });
            state.cache.currentServer = res.server;
            toast("Startup configuration saved");
            renderShell();
          } catch (err) {
            toast(err.message, "err");
          }
        };
      }
    }
  }

  if (state.route === "account") {
    document.getElementById("profile-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await api("/api/account/profile", {
          method: "PUT",
          body: {
            username: document.getElementById("prof-user").value,
            email: document.getElementById("prof-email").value,
          },
        });
        state.user = res.user;
        toast("Profile updated");
        renderShell();
      } catch (err) {
        toast(err.message, "err");
      }
    };
    document.getElementById("pw-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/account/password", {
          method: "PUT",
          body: {
            current_password: document.getElementById("pw-cur").value,
            new_password: document.getElementById("pw-new").value,
          },
        });
        toast("Password updated");
        e.target.reset();
      } catch (err) {
        toast(err.message, "err");
      }
    };
    document.getElementById("create-key-btn").onclick = () => {
      showModal(
        "Create API Key",
        `
          <form id="api-key-form">
            <div class="form-group">
              <label class="form-label">Key Name</label>
              <input class="input" id="ak-name" required placeholder="CI/CD Deploy Script" />
            </div>
            ${
              state.user.role === "admin"
                ? `
              <div class="form-group">
                <label class="form-label">Scope</label>
                <select class="select" id="ak-scope">
                  <option value="client">Client (ptlc_)</option>
                  <option value="admin">Admin (ptla_)</option>
                </select>
              </div>`
                : ""
            }
            <button class="btn btn-primary" type="submit">Generate Key</button>
          </form>
        `
      );
      document.getElementById("api-key-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
          const scopeEl = document.getElementById("ak-scope");
          const res = await api("/api/account/api-keys", {
            method: "POST",
            body: {
              name: document.getElementById("ak-name").value,
              role_scope: scopeEl ? scopeEl.value : "client",
            },
          });
          showModal(
            "API Key Created (Save Now)",
            `
              <p class="muted">Copy this secret now — it will not be shown again.</p>
              <pre class="code-block">${esc(res.secret)}</pre>
              <button class="btn btn-primary mt-2" id="cp-ak">Copy Secret</button>
            `
          );
          document.getElementById("cp-ak").onclick = () => copyText(res.secret);
          loadRouteData();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    };
    document.querySelectorAll(".key-del-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/account/api-keys/${b.getAttribute("data-id")}`, { method: "DELETE" });
        toast("API key revoked");
        loadRouteData();
      };
    });
  }

  if (state.route === "admin-overview") {
    const goN = document.getElementById("ov-go-nodes");
    if (goN) goN.onclick = () => navigate("admin-nodes");
  }

  if (state.route === "admin-nodes") {
    document.getElementById("new-node-btn").onclick = () => {
      showModal(
        "Add & Link New Node",
        `
          <form id="create-node-form">
            <div class="grid-2">
              <div class="form-group">
                <label class="form-label">Node Name</label>
                <input class="input" id="n-name" required placeholder="EU-Frankfurt-01" />
              </div>
              <div class="form-group">
                <label class="form-label">FQDN or IP Address</label>
                <input class="input mono" id="n-fqdn" required placeholder="127.0.0.1" />
              </div>
            </div>
            <div class="grid-3">
              <div class="form-group">
                <label class="form-label">Scheme</label>
                <select class="select" id="n-scheme"><option value="http">http</option><option value="https">https</option></select>
              </div>
              <div class="form-group">
                <label class="form-label">Daemon Port</label>
                <input class="input mono" type="number" id="n-port" value="8085" />
              </div>
              <div class="form-group">
                <label class="form-label">CPU Cores</label>
                <input class="input" type="number" id="n-cpu" value="4" />
              </div>
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label class="form-label">Total RAM (MB)</label>
                <input class="input" type="number" id="n-mem" value="8192" />
              </div>
              <div class="form-group">
                <label class="form-label">Total Disk (MB)</label>
                <input class="input" type="number" id="n-disk" value="51200" />
              </div>
            </div>
            <button class="btn btn-primary" type="submit">Create Node & Generate Link Token</button>
          </form>
        `
      );
      document.getElementById("create-node-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
          const res = await api("/api/admin/nodes", {
            method: "POST",
            body: {
              name: document.getElementById("n-name").value,
              fqdn: document.getElementById("n-fqdn").value,
              scheme: document.getElementById("n-scheme").value,
              daemon_port: Number(document.getElementById("n-port").value),
              cpu_cores: Number(document.getElementById("n-cpu").value),
              memory_mb: Number(document.getElementById("n-mem").value),
              disk_mb: Number(document.getElementById("n-disk").value),
            },
          });
          toast("Node created!");
          openNodeLinkModal(res.node, res.link);
          loadRouteData();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    };

    document.querySelectorAll(".node-link-btn").forEach((b) => {
      b.onclick = async () => {
        const res = await api(`/api/admin/nodes/${b.getAttribute("data-id")}/link-info`);
        openNodeLinkModal(res.node, res.link);
      };
    });

    document.querySelectorAll(".node-alloc-btn").forEach((b) => {
      b.onclick = () => openAllocationsModal(b.getAttribute("data-id"));
    });

    document.querySelectorAll(".node-ping-btn").forEach((b) => {
      b.onclick = async () => {
        try {
          await api(`/api/admin/nodes/${b.getAttribute("data-id")}/ping`, { method: "POST" });
          toast("Node is online and reachable!");
          loadRouteData();
        } catch (err) {
          toast(err.message, "err");
          loadRouteData();
        }
      };
    });

    document.querySelectorAll(".node-del-btn").forEach((b) => {
      b.onclick = async () => {
        if (!confirm("Delete this node?")) return;
        try {
          await api(`/api/admin/nodes/${b.getAttribute("data-id")}`, { method: "DELETE" });
          toast("Node deleted");
          loadRouteData();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });
  }

  if (state.route === "admin-servers") {
    document.getElementById("new-server-btn").onclick = openCreateServerModal;
    document.querySelectorAll(".admin-open-srv").forEach((el) => {
      el.onclick = (e) => {
        e.preventDefault();
        navigate("server-detail", { serverId: el.getAttribute("data-id") });
      };
    });
    document.querySelectorAll(".srv-susp-btn").forEach((b) => {
      b.onclick = async () => {
        const isSusp = b.getAttribute("data-susp") === "1";
        await api(`/api/admin/servers/${b.getAttribute("data-id")}/suspend`, {
          method: "POST",
          body: { suspended: !isSusp },
        });
        toast(!isSusp ? "Server suspended" : "Server unsuspended");
        loadRouteData();
      };
    });
    document.querySelectorAll(".srv-del-btn").forEach((b) => {
      b.onclick = async () => {
        if (!confirm("Permanently delete this server and its files?")) return;
        await api(`/api/admin/servers/${b.getAttribute("data-id")}`, { method: "DELETE" });
        toast("Server deleted");
        loadRouteData();
      };
    });
  }

  if (state.route === "admin-users") {
    document.getElementById("new-user-btn").onclick = () => {
      showModal(
        "Create Account",
        `
          <form id="create-user-form">
            <div class="form-group">
              <label class="form-label">Username</label>
              <input class="input" id="u-name" required />
            </div>
            <div class="form-group">
              <label class="form-label">Email</label>
              <input class="input" type="email" id="u-email" required />
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label class="form-label">Role</label>
                <select class="select" id="u-role">
                  <option value="client">Client Account</option>
                  <option value="admin">Admin Account</option>
                </select>
              </div>
              <div class="form-group">
                <label class="form-label">Password</label>
                <input class="input" type="password" id="u-pass" required minlength="6" />
              </div>
            </div>
            <button class="btn btn-primary" type="submit">Create Account</button>
          </form>
        `
      );
      document.getElementById("create-user-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
          await api("/api/admin/users", {
            method: "POST",
            body: {
              username: document.getElementById("u-name").value,
              email: document.getElementById("u-email").value,
              role: document.getElementById("u-role").value,
              password: document.getElementById("u-pass").value,
            },
          });
          toast("Account created");
          closeModal();
          loadRouteData();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    };

    document.querySelectorAll(".usr-role-btn").forEach((b) => {
      b.onclick = async () => {
        try {
          await api(`/api/admin/users/${b.getAttribute("data-id")}`, {
            method: "PUT",
            body: { role: b.getAttribute("data-role") },
          });
          toast("User role updated");
          loadRouteData();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });
    document.querySelectorAll(".usr-susp-btn").forEach((b) => {
      b.onclick = async () => {
        const isSusp = b.getAttribute("data-susp") === "1";
        try {
          await api(`/api/admin/users/${b.getAttribute("data-id")}`, {
            method: "PUT",
            body: { suspended: !isSusp },
          });
          toast(!isSusp ? "Account suspended" : "Account reactivated");
          loadRouteData();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });
    document.querySelectorAll(".usr-del-btn").forEach((b) => {
      b.onclick = async () => {
        if (!confirm("Delete this user account and all of their servers?")) return;
        try {
          await api(`/api/admin/users/${b.getAttribute("data-id")}`, { method: "DELETE" });
          toast("Account deleted");
          loadRouteData();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });
  }

  if (state.route === "admin-domains") {
    document.getElementById("base-domain-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/admin/base-domains", {
          method: "POST",
          body: {
            domain: document.getElementById("bd-domain").value,
            target_ip: document.getElementById("bd-ip").value,
            record_type: document.getElementById("bd-type").value,
          },
        });
        toast("Base domain added");
        loadRouteData();
      } catch (err) {
        toast(err.message, "err");
      }
    };
    document.querySelectorAll(".bd-del-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/admin/base-domains/${b.getAttribute("data-id")}`, { method: "DELETE" });
        loadRouteData();
      };
    });
    document.querySelectorAll(".adm-dom-del").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/admin/domains/${b.getAttribute("data-id")}`, { method: "DELETE" });
        loadRouteData();
      };
    });
  }

  if (state.route === "admin-eggs") {
    document.getElementById("new-egg-btn").onclick = () => {
      showModal(
        "Create Egg Template",
        `
          <form id="create-egg-form">
            <div class="grid-2">
              <div class="form-group">
                <label class="form-label">Egg Name</label>
                <input class="input" id="eg-name" required placeholder="Go Web API" />
              </div>
              <div class="form-group">
                <label class="form-label">Category</label>
                <input class="input" id="eg-cat" value="Runtime" />
              </div>
            </div>
            <div class="form-group">
              <label class="form-label">Description</label>
              <input class="input" id="eg-desc" placeholder="Custom application template" />
            </div>
            <div class="form-group">
              <label class="form-label">Startup Command</label>
              <input class="input mono" id="eg-start" required placeholder="./server --port {{SERVER_PORT}}" />
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label class="form-label">Stop Command</label>
                <input class="input mono" id="eg-stop" value="__SIGINT__" />
              </div>
              <div class="form-group">
                <label class="form-label">Default Port</label>
                <input class="input mono" type="number" id="eg-port" value="8080" />
              </div>
            </div>
            <button class="btn btn-primary" type="submit">Create Egg</button>
          </form>
        `
      );
      document.getElementById("create-egg-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
          await api("/api/admin/eggs", {
            method: "POST",
            body: {
              name: document.getElementById("eg-name").value,
              category: document.getElementById("eg-cat").value,
              description: document.getElementById("eg-desc").value,
              startup_command: document.getElementById("eg-start").value,
              stop_command: document.getElementById("eg-stop").value,
              default_port: Number(document.getElementById("eg-port").value),
            },
          });
          toast("Egg created");
          closeModal();
          loadRouteData();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    };
    document.querySelectorAll(".egg-del-btn").forEach((b) => {
      b.onclick = async () => {
        try {
          await api(`/api/admin/eggs/${b.getAttribute("data-id")}`, { method: "DELETE" });
          toast("Egg deleted");
          loadRouteData();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });
  }
}

function openNodeLinkModal(node, link) {
  const cfgStr = JSON.stringify(link.config_json, null, 2);
  showModal(
    `Link Node — ${node.name}`,
    `
      <p class="muted" style="margin-top:0">Run this single command on the node machine to link it to this panel immediately:</p>
      <div class="form-group">
        <div class="flex-between"><label class="form-label">One-Line CLI Link Command</label><button class="btn btn-sm" id="cp-cli">Copy</button></div>
        <pre class="code-block">${esc(link.cli_command)}</pre>
      </div>
      <div class="form-group">
        <div class="flex-between"><label class="form-label">node_config.json</label><button class="btn btn-sm" id="cp-cfg">Copy JSON</button></div>
        <pre class="code-block">${esc(cfgStr)}</pre>
      </div>
      <div class="flex-between mt-2">
        <button class="btn btn-warning btn-sm" id="regen-node-tok">Regenerate Token</button>
        <button class="btn btn-primary btn-sm" id="test-node-ping">Test Connection</button>
      </div>
    `,
    true
  );
  document.getElementById("cp-cli").onclick = () => copyText(link.cli_command, "CLI command copied");
  document.getElementById("cp-cfg").onclick = () => copyText(cfgStr, "node_config.json copied");
  document.getElementById("regen-node-tok").onclick = async () => {
    if (!confirm("Regenerating the token will disconnect the current node until updated. Continue?")) return;
    const res = await api(`/api/admin/nodes/${node.id}/regenerate-token`, { method: "POST" });
    toast("Node token rotated");
    openNodeLinkModal(res.node, res.link);
    loadRouteData();
  };
  document.getElementById("test-node-ping").onclick = async () => {
    try {
      await api(`/api/admin/nodes/${node.id}/ping`, { method: "POST" });
      toast("Node connected & healthy!");
      loadRouteData();
    } catch (err) {
      toast(err.message, "err");
    }
  };
}

async function openAllocationsModal(nodeId) {
  const res = await api(`/api/admin/nodes/${nodeId}/allocations`);
  const allocs = res.allocations || [];
  showModal(
    "Node Port Allocations",
    `
      <form id="add-alloc-form" class="grid-3" style="margin-bottom:14px">
        <input class="input mono" id="al-ip" value="127.0.0.1" placeholder="IP" required />
        <input class="input mono" id="al-ports" placeholder="25570 or 25570-25575" required />
        <button class="btn btn-primary" type="submit">+ Add Ports</button>
      </form>
      <div class="table-wrap">
        <table>
          <thead><tr><th>IP</th><th>Port</th><th>Assigned Server</th><th>Actions</th></tr></thead>
          <tbody>
            ${allocs
              .map(
                (a) => `
              <tr>
                <td class="mono">${esc(a.ip)}</td>
                <td class="mono"><strong>${a.port}</strong></td>
                <td>${a.server_name ? esc(a.server_name) : `<span class="muted">Available</span>`}</td>
                <td>${a.server_id ? "" : `<button class="btn btn-danger btn-sm al-del-btn" data-id="${a.id}">Delete</button>`}</td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    `,
    true
  );
  document.getElementById("add-alloc-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api(`/api/admin/nodes/${nodeId}/allocations`, {
        method: "POST",
        body: {
          ip: document.getElementById("al-ip").value,
          ports: document.getElementById("al-ports").value,
        },
      });
      toast("Allocations added");
      openAllocationsModal(nodeId);
      loadRouteData();
    } catch (err) {
      toast(err.message, "err");
    }
  };
  document.querySelectorAll(".al-del-btn").forEach((b) => {
    b.onclick = async () => {
      await api(`/api/admin/nodes/${nodeId}/allocations/${b.getAttribute("data-id")}`, {
        method: "DELETE",
      });
      openAllocationsModal(nodeId);
      loadRouteData();
    };
  });
}

function openCreateServerModal() {
  const users = state.cache.users || [];
  const nodes = state.cache.nodes || [];
  const eggs = state.cache.eggs || [];
  showModal(
    "Create Server",
    `
      <form id="create-srv-form">
        <div class="grid-2">
          <div class="form-group">
            <label class="form-label">Server Name</label>
            <input class="input" id="cs-name" required placeholder="Survival SMP" />
          </div>
          <div class="form-group">
            <label class="form-label">Owner Account</label>
            <select class="select" id="cs-owner">
              ${users.map((u) => `<option value="${u.id}">${esc(u.username)} (${esc(u.role)})</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="grid-2">
          <div class="form-group">
            <label class="form-label">Node</label>
            <select class="select" id="cs-node">
              ${nodes.map((n) => `<option value="${n.id}">${esc(n.name)} (${esc(n.fqdn)})</option>`).join("")}
            </select>
          </div>
          <div class="form-group">
            <label class="form-label">Egg / Template</label>
            <select class="select" id="cs-egg">
              ${eggs.map((e) => `<option value="${e.id}">${esc(e.name)}</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="grid-3">
          <div class="form-group">
            <label class="form-label">Memory (MB)</label>
            <input class="input" type="number" id="cs-mem" value="512" />
          </div>
          <div class="form-group">
            <label class="form-label">Disk (MB)</label>
            <input class="input" type="number" id="cs-disk" value="2048" />
          </div>
          <div class="form-group">
            <label class="form-label">CPU Limit (%)</label>
            <input class="input" type="number" id="cs-cpu" value="100" />
          </div>
        </div>
        <button class="btn btn-primary" type="submit">Provision Server</button>
      </form>
    `
  );
  document.getElementById("create-srv-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("/api/admin/servers", {
        method: "POST",
        body: {
          name: document.getElementById("cs-name").value,
          owner_id: Number(document.getElementById("cs-owner").value),
          node_id: Number(document.getElementById("cs-node").value),
          egg_id: Number(document.getElementById("cs-egg").value),
          memory_mb: Number(document.getElementById("cs-mem").value),
          disk_mb: Number(document.getElementById("cs-disk").value),
          cpu_limit: Number(document.getElementById("cs-cpu").value),
        },
      });
      toast("Server provisioned!");
      closeModal();
      loadRouteData();
    } catch (err) {
      toast(err.message, "err");
    }
  };
}

boot();
