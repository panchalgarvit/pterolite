/** Rainy Clouds — Core Router, Split Nebula Auth, Dock/Rail Shell & Account Security. */

import {
  api,
  cloudLogoSvg,
  copyText,
  esc,
  fmtMb,
  fmtTime,
  initGlobalRipple,
  initNebulaCanvas,
  toast,
} from "/js/api.js";
import { icons } from "/js/icons.js";
import {
  applyPrefs,
  openCommandPalette,
  openThemeModal,
  savePrefs,
  showModal,
  state,
  statusPill,
} from "/js/nebula.js";
import {
  closeConsoleStream,
  hydrateServerTab,
  renderServerDetail,
} from "/js/server_views.js";
import {
  bindAdminEvents,
  renderAdminActivity,
  renderAdminDomains,
  renderAdminEggs,
  renderAdminNodes,
  renderAdminOverview,
  renderAdminServers,
  renderAdminSettings,
  renderAdminUsers,
} from "/js/admin_views.js";

const appEl = document.getElementById("app");
const paletteRoot = document.getElementById("palette-root");

async function boot() {
  applyPrefs();
  initNebulaCanvas();
  initGlobalRipple();

  window.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openCommandPalette(navigate, renderShell);
    } else if (e.key === "Escape") {
      if (paletteRoot) paletteRoot.innerHTML = "";
    }
  });

  try {
    const meta = await api("/api/panel/meta");
    state.meta = meta;
    document.title = `${meta.panel_name || "Rainy Clouds"} — Nebula Control Panel`;
  } catch {
    // Fallback to defaults
  }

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
    state.fileSearch = "";
    state.selectedFiles.clear();
    state.editingFile = null;
    state.memHistory = [0, 0, 0, 0, 0, 0, 0, 0];
    state.cache.modrinth = null;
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
      await hydrateServerTab(renderShell);
    } else if (state.route === "account") {
      const [keys, sess, act] = await Promise.all([
        api("/api/account/api-keys"),
        api("/api/account/sessions"),
        api("/api/account/activity"),
      ]);
      state.cache.apiKeys = keys.api_keys;
      state.cache.sessions = sess.sessions;
      state.cache.activity = act.activity;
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
    } else if (state.route === "admin-settings") {
      const res = await api("/api/admin/settings");
      state.meta = {
        ...res.settings,
        allow_registration: res.settings.allow_registration === "1",
      };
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
// Split-Screen Nebula Auth (with 2FA TOTP Support)
// ======================================================================
function renderAuth() {
  closeConsoleStream();
  const isLogin = state.authTab === "login";
  const allowReg = state.meta.allow_registration !== false;
  const brandName = state.meta.panel_name || "Rainy Clouds";

  appEl.innerHTML = `
    <div class="auth-wrapper">
      <div class="auth-grid">
        <div class="auth-hero">
          <div>
            <div class="auth-hero-pill">${icons.sparkles(13)} Nebula Control Environment</div>
            <h1 style="font-size:32px;font-weight:800;margin:18px 0 10px;letter-spacing:-0.03em" class="brand-text-grad">${esc(brandName)}</h1>
            <p class="muted" style="font-size:14px;max-width:340px">
              Ultra-lightweight server & node orchestration with live Modrinth Paper/Fabric installers, real-time console telemetry, automated schedules, and domain proxying.
            </p>
          </div>
          <div style="display:grid;gap:10px;font-size:12.5px" class="muted">
            <div class="flex-row">${icons.zap(15)} <span>Zero-lag SSE Console & Live Gauges</span></div>
            <div class="flex-row">${icons.sparkles(15)} <span>Modrinth Compatible Plugin/Mod Browser (MC 26.3)</span></div>
            <div class="flex-row">${icons.shield(15)} <span>2FA Authenticator, Subusers & Zip Backups</span></div>
          </div>
        </div>

        <div class="auth-card">
          <div class="brand">
            <div class="brand-badge">${cloudLogoSvg(24)}</div>
            <div>
              <div class="brand-text-grad">${esc(brandName)}</div>
              <div style="font-size:12px;font-weight:500;color:var(--text-muted)">Sign in to continue</div>
            </div>
          </div>

          ${
            allowReg
              ? `<div class="auth-tabs">
                  <button class="auth-tab ${isLogin ? "active" : ""}" id="tab-login">Sign In</button>
                  <button class="auth-tab ${!isLogin ? "active" : ""}" id="tab-register">Client Sign Up</button>
                </div>`
              : `<div style="height:18px"></div>`
          }

          <form id="auth-form">
            ${
              state.pending2fa
                ? `
              <div class="card" style="padding:12px;margin-bottom:14px;background:rgba(var(--accent-rgb),0.08)">
                <strong>Two-Factor Authentication Required</strong>
                <div class="muted" style="font-size:12px">Enter the 6-digit code from your authenticator app for <strong>${esc(state.pending2fa.identifier)}</strong>.</div>
              </div>
              <div class="form-group">
                <label class="form-label">6-Digit TOTP Code</label>
                <input class="input mono" id="auth-totp" required placeholder="123456" maxlength="6" autofocus />
              </div>
              <button class="btn btn-primary" style="width:100%" type="submit">Verify & Sign In →</button>
              <button type="button" class="btn btn-sm mt-2" id="cancel-2fa-btn" style="width:100%">← Back</button>
              `
                : `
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
                ${isLogin ? "Launch Console →" : "Create Client Account →"}
              </button>`
            }
          </form>

          ${
            isLogin && !state.pending2fa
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
    </div>
  `;

  const tLogin = document.getElementById("tab-login");
  const tReg = document.getElementById("tab-register");
  if (tLogin) tLogin.onclick = () => { state.authTab = "login"; renderAuth(); };
  if (tReg) tReg.onclick = () => { state.authTab = "register"; renderAuth(); };

  const c2fa = document.getElementById("cancel-2fa-btn");
  if (c2fa) {
    c2fa.onclick = () => {
      state.pending2fa = null;
      renderAuth();
    };
  }
  if (isLogin && !state.pending2fa) {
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
      if (state.pending2fa) {
        const res = await api("/api/auth/login", {
          method: "POST",
          body: {
            identifier: state.pending2fa.identifier,
            password: state.pending2fa.password,
            totp_code: document.getElementById("auth-totp").value,
          },
        });
        state.pending2fa = null;
        state.user = res.user;
      } else if (isLogin) {
        const identifier = document.getElementById("auth-ident").value;
        const password = document.getElementById("auth-pass").value;
        const res = await api("/api/auth/login", {
          method: "POST",
          body: { identifier, password },
        });
        if (res.requires_2fa) {
          state.pending2fa = { identifier, password };
          renderAuth();
          return;
        }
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
      toast(`Welcome to ${brandName}, ${state.user.username}!`);
      await navigate(state.user.role === "admin" ? "admin-overview" : "servers");
    } catch (err) {
      toast(err.message, "err");
    }
  };
}

// ======================================================================
// Nebula Shell (Sidebar Rail + Bottom Floating Dock)
// ======================================================================
function routeTitle() {
  const map = {
    servers: "My Servers",
    "server-detail": state.cache.currentServer ? state.cache.currentServer.name : "Server",
    account: "Account & Security",
    "admin-overview": "Cluster Overview",
    "admin-nodes": "Nodes & Linking",
    "admin-servers": "All Servers",
    "admin-users": "Accounts",
    "admin-domains": "Domain Management",
    "admin-eggs": "Eggs & Templates",
    "admin-settings": "Panel Settings",
    "admin-activity": "Global Audit Log",
  };
  return map[state.route] || state.meta.panel_name || "Rainy Clouds";
}

function renderShell() {
  const u = state.user;
  const isAdmin = u && u.role === "admin";
  const isCompact = state.prefs.dock === "compact";
  const brandName = state.meta.panel_name || "Rainy Clouds";

  const navBtn = (id, label, icon) =>
    `<button class="nav-item ${state.route === id || (id === "servers" && state.route === "server-detail") ? "active" : ""}" data-nav="${id}" title="${label}">
      <span class="nav-icon">${icon}</span>
      <span class="hide-compact">${label}</span>
    </button>`;

  const dockBtn = (id, label, icon) =>
    `<button class="dock-btn ${state.route === id || (id === "servers" && state.route === "server-detail") ? "active" : ""}" data-nav="${id}" title="${label}">${icon}</button>`;

  const annText = (state.meta.announcement_text || "").trim();
  const annType = state.meta.announcement_type || "info";

  appEl.innerHTML = `
    <div class="shell">
      <aside class="sidebar ${state.sidebarOpen ? "open" : ""} ${isCompact ? "compact" : ""}">
        <div class="brand" style="padding: 2px 4px;">
          <div class="brand-badge">${cloudLogoSvg(24)}</div>
          <div class="hide-compact">
            <div class="brand-text-grad">${esc(brandName)}</div>
            <div style="font-size:11px;font-weight:500;color:var(--text-dim)">Nebula Control</div>
          </div>
        </div>

        <div class="sidebar-section">
          <div class="sidebar-label hide-compact">Client Area</div>
          ${navBtn("servers", "My Servers", icons.server(17))}
          ${navBtn("account", "Account & 2FA", icons.key(17))}
        </div>

        ${
          isAdmin
            ? `
          <div class="sidebar-section">
            <div class="sidebar-label hide-compact">Administration</div>
            ${navBtn("admin-overview", "Overview", icons.activity(17))}
            ${navBtn("admin-nodes", "Nodes & Linking", icons.link(17))}
            ${navBtn("admin-servers", "Servers", icons.settings(17))}
            ${navBtn("admin-users", "Users", icons.users(17))}
            ${navBtn("admin-domains", "Domains", icons.globe(17))}
            ${navBtn("admin-eggs", "Eggs / Templates", icons.layers(17))}
            ${navBtn("admin-settings", "Panel Settings", icons.sliders(17))}
            ${navBtn("admin-activity", "Audit Log", icons.shield(17))}
          </div>`
            : ""
        }

        <div class="sidebar-footer">
          <button class="nav-item" id="theme-open-btn" title="Nebula Theme Studio">
            <span class="nav-icon">${icons.palette(17)}</span>
            <span class="hide-compact">Nebula Studio</span>
          </button>
          <button class="nav-item" id="toggle-rail-btn" title="Toggle Compact Sidebar">
            <span class="nav-icon">${icons.grid(17)}</span>
            <span class="hide-compact">${isCompact ? "Expand Rail" : "Compact Rail"}</span>
          </button>
          <div class="user-chip mt-1">
            <div class="hide-compact" style="min-width:0">
              <div class="user-chip-name">${esc(u.username)}</div>
              <div style="font-size:11px;color:var(--text-dim);overflow:hidden;text-overflow:ellipsis">${esc(u.email)}</div>
            </div>
            <span class="role-badge role-${esc(u.role)}">${esc(u.role)}</span>
          </div>
          <button class="btn btn-sm" id="logout-btn" style="width:100%;margin-top:8px">
            ${icons.logout(15)}
            <span class="hide-compact">Sign Out</span>
          </button>
        </div>
      </aside>

      <div class="main-area">
        ${
          annText
            ? `<div class="announcement-bar ann-${esc(annType)}">${icons.bell(15)} <span>${esc(annText)}</span></div>`
            : ""
        }
        <header class="topbar">
          <div class="topbar-title">
            <button class="mobile-menu-btn" id="mobile-menu-btn">☰</button>
            <span>${esc(routeTitle())}</span>
          </div>
          <div class="flex-row">
            <button class="cmd-k-trigger" id="cmd-k-btn">
              ${icons.search(14)}
              <span class="hide-sm">Quick Jump...</span>
              <span class="kbd">Ctrl+K</span>
            </button>
            <button class="btn btn-sm" id="top-theme-btn" title="Nebula Theme Studio">${icons.palette(15)}</button>
            ${
              state.route === "server-detail"
                ? `<button class="btn btn-sm" id="back-to-servers">← All Servers</button>`
                : ""
            }
            <button class="btn btn-sm" id="refresh-btn">${icons.refresh(14)} <span class="hide-sm">Refresh</span></button>
          </div>
        </header>

        <main class="content" id="page-content">
          ${renderPageBody()}
        </main>
      </div>

      <!-- Nebula Floating Bottom Dock -->
      <nav class="nebula-dock" aria-label="Nebula Floating Dock">
        ${dockBtn("servers", "My Servers", icons.server(18))}
        ${dockBtn("account", "Account & 2FA", icons.key(18))}
        ${
          isAdmin
            ? `<span class="dock-sep"></span>
               ${dockBtn("admin-overview", "Overview", icons.activity(18))}
               ${dockBtn("admin-nodes", "Nodes & Linking", icons.link(18))}
               ${dockBtn("admin-servers", "Servers", icons.settings(18))}
               ${dockBtn("admin-users", "Users", icons.users(18))}
               ${dockBtn("admin-domains", "Domains", icons.globe(18))}
               ${dockBtn("admin-eggs", "Eggs", icons.layers(18))}
               ${dockBtn("admin-settings", "Panel Settings", icons.sliders(18))}`
            : ""
        }
        <span class="dock-sep"></span>
        <button class="dock-btn" id="dock-theme-btn" title="Nebula Theme Studio">${icons.palette(18)}</button>
        <button class="dock-btn" id="dock-logout-btn" title="Sign Out">${icons.logout(18)}</button>
      </nav>
    </div>
  `;

  document.querySelectorAll("[data-nav]").forEach((btn) => {
    btn.onclick = () => navigate(btn.getAttribute("data-nav"));
  });
  document.getElementById("theme-open-btn").onclick = () => openThemeModal(renderShell);
  document.getElementById("top-theme-btn").onclick = () => openThemeModal(renderShell);
  document.getElementById("dock-theme-btn").onclick = () => openThemeModal(renderShell);
  document.getElementById("toggle-rail-btn").onclick = () => {
    state.prefs.dock = state.prefs.dock === "compact" ? "rail" : "compact";
    applyPrefs();
    renderShell();
  };
  document.getElementById("cmd-k-btn").onclick = () => openCommandPalette(navigate, renderShell);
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

  const doLogout = async () => {
    await api("/api/auth/logout", { method: "POST" });
    state.user = null;
    renderAuth();
  };
  document.getElementById("logout-btn").onclick = doLogout;
  document.getElementById("dock-logout-btn").onclick = doLogout;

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
    case "admin-settings":
      return renderAdminSettings();
    case "admin-activity":
      return renderAdminActivity();
    default:
      return `<div class="card">Unknown route</div>`;
  }
}

// ======================================================================
// Client Servers List (Favorites, Grid/List Toggle, Search, Quick Power)
// ======================================================================
function renderServersList() {
  const all = state.cache.servers || [];
  if (!all.length) {
    return `
      <div class="empty-state">
        <h3>No servers assigned yet</h3>
        <p>${
          state.user.role === "admin"
            ? "Provision your first server under Administration → Servers."
            : "Ask an administrator to assign a server to your account."
        }</p>
        ${
          state.user.role === "admin"
            ? `<button class="btn btn-primary mt-2" id="go-create-srv">Go to Admin Servers →</button>`
            : ""
        }
      </div>
    `;
  }

  const pinnedSet = new Set(state.prefs.pinnedServers || []);
  const q = state.serverSearch.trim().toLowerCase();
  const filtered = all
    .filter((s) => {
      const matchFilter =
        state.serverFilter === "all" ||
        (state.serverFilter === "pinned" && pinnedSet.has(s.id)) ||
        (state.serverFilter === s.status && !s.suspended);
      const matchQuery =
        !q ||
        s.name.toLowerCase().includes(q) ||
        (s.node_name || "").toLowerCase().includes(q) ||
        (s.egg_name || "").toLowerCase().includes(q);
      return matchFilter && matchQuery;
    })
    .sort((a, b) => Number(pinnedSet.has(b.id)) - Number(pinnedSet.has(a.id)));

  const pill = (id, label) =>
    `<button class="filter-pill ${state.serverFilter === id ? "active" : ""}" data-srv-filter="${id}">${label}</button>`;

  return `
    <div class="card" style="margin-bottom:18px;padding:14px 16px">
      <div class="flex-between">
        <div class="flex-row" style="flex:1;min-width:240px">
          <input class="input" id="srv-search" value="${esc(state.serverSearch)}" placeholder="Search servers by name, node, or egg..." style="max-width:280px" />
          <div class="flex-row">
            ${pill("all", `All (${all.length})`)}
            ${pill("running", `Online (${all.filter((s) => s.status === "running").length})`)}
            ${pill("offline", `Offline (${all.filter((s) => s.status === "offline").length})`)}
            ${pill("pinned", `Pinned (${all.filter((s) => pinnedSet.has(s.id)).length})`)}
          </div>
        </div>
        <div class="flex-row">
          <button class="btn btn-sm" id="toggle-srv-view" title="Switch Grid/List">${state.serverViewMode === "grid" ? icons.list(14) : icons.grid(14)}</button>
          <button class="btn btn-success btn-sm" id="bulk-start-btn">${icons.play(12)} Start All</button>
          <button class="btn btn-danger btn-sm" id="bulk-stop-btn">${icons.stop(12)} Stop All</button>
        </div>
      </div>
    </div>

    ${
      state.serverViewMode === "list"
        ? `
      <div class="card">
        <div class="table-wrap">
          <table>
            <thead><tr><th></th><th>Server</th><th>Address</th><th>Egg</th><th>RAM</th><th>Status</th><th>Quick Power</th></tr></thead>
            <tbody>
              ${filtered
                .map((s, idx) => {
                  const addr = s.primary_allocation ? `${s.node_fqdn}:${s.primary_allocation.port}` : s.node_fqdn;
                  return `
                    <tr style="--stagger:${idx}">
                      <td><button class="star-btn ${pinnedSet.has(s.id) ? "pinned" : ""}" data-pin="${s.id}">${icons.star(14)}</button></td>
                      <td><a href="#" data-open-server="${s.id}"><strong>${esc(s.name)}</strong></a><div class="muted" style="font-size:11.5px">${esc(s.node_name)}</div></td>
                      <td class="mono">${esc(addr)}</td>
                      <td>${esc(s.egg_name)}</td>
                      <td class="mono">${fmtMb(s.memory_mb)}</td>
                      <td>${s.suspended ? `<span class="status-pill status-suspended">Suspended</span>` : statusPill(s.status)}</td>
                      <td class="flex-row">
                        <button class="btn btn-success btn-sm qp-btn" data-id="${s.id}" data-act="start">${icons.play(12)}</button>
                        <button class="btn btn-danger btn-sm qp-btn" data-id="${s.id}" data-act="stop">${icons.stop(12)}</button>
                      </td>
                    </tr>
                  `;
                })
                .join("")}
            </tbody>
          </table>
        </div>
      </div>
      `
        : `
      <div class="grid-2">
        ${filtered
          .map((s, idx) => {
            const addr = s.primary_allocation ? `${s.node_fqdn}:${s.primary_allocation.port}` : s.node_fqdn;
            const memUsed = Number(s.stats?.memory_mb || 0);
            const memPct = s.memory_mb ? Math.min(100, Math.round((memUsed / s.memory_mb) * 100)) : 0;
            const domainBadge = s.domains?.length
              ? `<span class="status-pill status-verified">${esc(s.domains[0].domain_name)}</span>`
              : "";
            return `
              <div class="card server-card" data-open-server="${s.id}" style="--stagger:${idx}">
                <div class="flex-between">
                  <div>
                    <div class="flex-row">
                      <button class="star-btn ${pinnedSet.has(s.id) ? "pinned" : ""}" data-pin="${s.id}" title="Pin server">${icons.star(14)}</button>
                      <span style="font-size:16.5px;font-weight:800">${esc(s.name)}</span>
                    </div>
                    <div class="muted" style="font-size:12px">${esc(s.egg_name)} • Node: ${esc(s.node_name)}</div>
                  </div>
                  <div class="flex-row">
                    ${s.suspended ? `<span class="status-pill status-suspended">Suspended</span>` : statusPill(s.status)}
                  </div>
                </div>
                <div class="flex-between mt-2" style="font-size:12.5px">
                  <div class="flex-row">
                    <span class="mono" style="background:var(--bg-input);padding:4px 9px;border-radius:7px;border:1px solid var(--border)">${esc(addr)}</span>
                    ${domainBadge}
                  </div>
                  <div class="flex-row">
                    <button class="btn btn-success btn-sm qp-btn" data-id="${s.id}" data-act="start" title="Start">${icons.play(12)}</button>
                    <button class="btn btn-danger btn-sm qp-btn" data-id="${s.id}" data-act="stop" title="Stop">${icons.stop(12)}</button>
                  </div>
                </div>
                <div class="mt-2">
                  <div class="flex-between muted" style="font-size:11.5px">
                    <span>RAM: ${memUsed} / ${fmtMb(s.memory_mb)} (${memPct}%)</span>
                    <span>Disk: ${fmtMb(s.disk_mb)} • CPU: ${s.cpu_limit}%</span>
                  </div>
                  <div class="progress-bar"><div class="progress-fill" style="width:${s.status === "running" ? Math.max(4, memPct) : 0}%"></div></div>
                </div>
              </div>
            `;
          })
          .join("")}
      </div>`
    }
  `;
}

// ======================================================================
// Account Security View (Profile, Password, 2FA TOTP, Sessions, API Keys)
// ======================================================================
function renderAccount() {
  const u = state.user;
  const keys = state.cache.apiKeys || [];
  const sessions = state.cache.sessions || [];
  const activity = state.cache.activity || [];

  return `
    <div class="grid-3">
      <div class="card" style="--stagger:0">
        <div class="card-header"><h3 class="card-title">${icons.users(16)} Profile</h3></div>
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

      <div class="card" style="--stagger:1">
        <div class="card-header"><h3 class="card-title">${icons.lock(16)} Password</h3></div>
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

      <div class="card" style="--stagger:2">
        <div class="card-header">
          <h3 class="card-title">${icons.shield(16)} Two-Factor (2FA)</h3>
          ${u.totp_enabled ? `<span class="status-pill status-online">Enabled</span>` : `<span class="status-pill status-offline">Off</span>`}
        </div>
        <p class="muted" style="font-size:12.5px">Protect your account with a 6-digit TOTP authenticator app (Google Authenticator / Authy / Bitwarden).</p>
        ${
          u.totp_enabled
            ? `<button class="btn btn-danger" id="disable-2fa-btn">Disable 2FA</button>`
            : `<button class="btn btn-primary" id="setup-2fa-btn">Enable 2FA Authenticator</button>`
        }
      </div>
    </div>

    <div class="grid-2 mt-3">
      <div class="card" style="--stagger:3">
        <div class="card-header">
          <h3 class="card-title">${icons.key(16)} API Keys</h3>
          <button class="btn btn-primary btn-sm" id="create-key-btn">+ Generate Key</button>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Name</th><th>Prefix</th><th>Scope</th><th>Last Used</th><th></th></tr></thead>
            <tbody>
              ${
                keys.length
                  ? keys
                      .map(
                        (k, i) => `
                    <tr style="--stagger:${i}">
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

      <div class="card" style="--stagger:4">
        <div class="card-header"><h3 class="card-title">${icons.activity(16)} Active Sessions (${sessions.length})</h3></div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>IP</th><th>Client</th><th>Created</th><th></th></tr></thead>
            <tbody>
              ${sessions
                .map(
                  (se, i) => `
                <tr style="--stagger:${i}">
                  <td class="mono">${esc(se.ip_address)}</td>
                  <td class="muted" style="max-width:170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(se.user_agent)}</td>
                  <td class="muted">${fmtTime(se.created_at)}</td>
                  <td>${se.is_current ? `<span class="role-badge role-client">Current</span>` : `<button class="btn btn-danger btn-sm sess-rev-btn" data-pref="${esc(se.id_prefix)}">Revoke</button>`}</td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>
    </div>

    <div class="card mt-3" style="--stagger:5">
      <div class="card-header"><h3 class="card-title">Recent Account Activity</h3></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Event</th><th>IP</th><th>Time</th></tr></thead>
          <tbody>
            ${
              activity.length
                ? activity
                    .map(
                      (a, i) =>
                        `<tr style="--stagger:${i}"><td class="mono">${esc(a.event)}</td><td class="mono muted">${esc(a.ip_address || "—")}</td><td class="muted">${fmtTime(a.created_at)}</td></tr>`
                    )
                    .join("")
                : `<tr><td colspan="3" class="muted">No activity recorded yet.</td></tr>`
            }
          </tbody>
        </table>
      </div>
    </div>
  `;
}

// ======================================================================
// Page Events Binding
// ======================================================================
function bindPageEvents() {
  if (state.route === "servers") {
    const searchEl = document.getElementById("srv-search");
    if (searchEl) {
      searchEl.oninput = (e) => {
        state.serverSearch = e.target.value;
        renderShell();
        const nextInp = document.getElementById("srv-search");
        if (nextInp) {
          nextInp.focus();
          nextInp.setSelectionRange(nextInp.value.length, nextInp.value.length);
        }
      };
    }
    document.querySelectorAll("[data-srv-filter]").forEach((b) => {
      b.onclick = () => {
        state.serverFilter = b.getAttribute("data-srv-filter");
        renderShell();
      };
    });
    const tv = document.getElementById("toggle-srv-view");
    if (tv) {
      tv.onclick = () => {
        state.serverViewMode = state.serverViewMode === "grid" ? "list" : "grid";
        renderShell();
      };
    }
    document.querySelectorAll("[data-pin]").forEach((b) => {
      b.onclick = (e) => {
        e.stopPropagation();
        const sid = Number(b.getAttribute("data-pin"));
        const arr = new Set(state.prefs.pinnedServers || []);
        if (arr.has(sid)) arr.delete(sid);
        else arr.add(sid);
        state.prefs.pinnedServers = Array.from(arr);
        savePrefs();
        renderShell();
      };
    });
    document.querySelectorAll(".qp-btn").forEach((b) => {
      b.onclick = async (e) => {
        e.stopPropagation();
        const sid = b.getAttribute("data-id");
        const act = b.getAttribute("data-act");
        try {
          await api(`/api/servers/${sid}/power`, { method: "POST", body: { action: act } });
          toast(`Power '${act}' sent`);
          loadRouteData();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });
    const bs = document.getElementById("bulk-start-btn");
    const bp = document.getElementById("bulk-stop-btn");
    if (bs) {
      bs.onclick = async () => {
        await api("/api/servers/bulk-power", { method: "POST", body: { action: "start" } });
        toast("Sent start command to all eligible servers");
        loadRouteData();
      };
    }
    if (bp) {
      bp.onclick = async () => {
        await api("/api/servers/bulk-power", { method: "POST", body: { action: "stop" } });
        toast("Sent stop command to all eligible servers");
        loadRouteData();
      };
    }
    document.querySelectorAll("[data-open-server]").forEach((el) => {
      el.onclick = (e) => {
        e.preventDefault();
        navigate("server-detail", { serverId: el.getAttribute("data-open-server") });
      };
    });
    const goCreate = document.getElementById("go-create-srv");
    if (goCreate) goCreate.onclick = () => navigate("admin-servers");
  }

  if (state.route === "account") {
    document.getElementById("profile-form").onsubmit = async (e) => {
      e.preventDefault();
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
    };
    document.getElementById("pw-form").onsubmit = async (e) => {
      e.preventDefault();
      await api("/api/account/password", {
        method: "PUT",
        body: {
          current_password: document.getElementById("pw-cur").value,
          new_password: document.getElementById("pw-new").value,
        },
      });
      toast("Password updated");
      e.target.reset();
    };

    const s2fa = document.getElementById("setup-2fa-btn");
    if (s2fa) {
      s2fa.onclick = async () => {
        const res = await api("/api/account/2fa/setup", { method: "POST" });
        showModal(
          "Enable 2FA Authenticator",
          `
            <p class="muted" style="margin-top:0">Add this Base32 Secret Key (or URI) to Google Authenticator / Authy / Bitwarden:</p>
            <div class="form-group">
              <div class="flex-between"><label class="form-label">Secret Key</label><button class="btn btn-sm" id="cp-2fa-sec">Copy</button></div>
              <pre class="code-block">${esc(res.secret)}</pre>
            </div>
            <div class="form-group">
              <label class="form-label">otpauth URI</label>
              <pre class="code-block" style="font-size:11px">${esc(res.otpauth_uri)}</pre>
            </div>
            <form id="enable-2fa-form">
              <div class="form-group">
                <label class="form-label">Enter 6-Digit Verification Code</label>
                <input class="input mono" id="totp-verify-code" required maxlength="6" placeholder="123456" />
              </div>
              <button class="btn btn-primary" type="submit">Verify & Enable 2FA</button>
            </form>
          `
        );
        document.getElementById("cp-2fa-sec").onclick = () => copyText(res.secret, "Secret copied");
        document.getElementById("enable-2fa-form").onsubmit = async (e) => {
          e.preventDefault();
          try {
            await api("/api/account/2fa/enable", {
              method: "POST",
              body: { code: document.getElementById("totp-verify-code").value },
            });
            state.user.totp_enabled = true;
            toast("Two-Factor Authentication enabled!");
            document.getElementById("modal-root").innerHTML = "";
            renderShell();
          } catch (err) {
            toast(err.message, "err");
          }
        };
      };
    }

    const d2fa = document.getElementById("disable-2fa-btn");
    if (d2fa) {
      d2fa.onclick = async () => {
        const pw = prompt("Enter your account password to disable 2FA:");
        if (!pw) return;
        try {
          await api("/api/account/2fa/disable", { method: "POST", body: { password: pw } });
          state.user.totp_enabled = false;
          toast("2FA disabled");
          renderShell();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    }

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
      };
    };
    document.querySelectorAll(".key-del-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/account/api-keys/${b.getAttribute("data-id")}`, { method: "DELETE" });
        toast("API key revoked");
        loadRouteData();
      };
    });
    document.querySelectorAll(".sess-rev-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/account/sessions/${b.getAttribute("data-pref")}`, { method: "DELETE" });
        toast("Session revoked");
        loadRouteData();
      };
    });
  }

  if (state.route.startsWith("admin-")) {
    bindAdminEvents(navigate, loadRouteData, renderShell);
  }
}

boot();
