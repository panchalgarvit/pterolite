/** Rainy Clouds — Shared State, Nebula Theme Studio, Modals, and Command Palette. */

import { esc, setParticlesEnabled } from "/js/api.js";
import { icons } from "/js/icons.js";

const PREFS_KEY = "rainy_clouds_nebula_v2";

export function loadPrefs() {
  try {
    return {
      theme: "cyan",
      motion: "normal",
      dock: "rail", // "rail" | "bottom" | "compact"
      blur: 18,
      particles: true,
      wallpaperUrl: "",
      wallpaperDim: 0.45,
      pinnedServers: [],
      ...JSON.parse(localStorage.getItem(PREFS_KEY) || "{}"),
    };
  } catch {
    return {
      theme: "cyan",
      motion: "normal",
      dock: "rail",
      blur: 18,
      particles: true,
      wallpaperUrl: "",
      wallpaperDim: 0.45,
      pinnedServers: [],
    };
  }
}

export const state = {
  user: null,
  meta: {
    panel_name: "Rainy Clouds",
    announcement_text: "",
    announcement_type: "info",
    allow_registration: true,
    default_theme: "cyan",
    maintenance_message: "",
  },
  prefs: loadPrefs(),
  route: "servers",
  authTab: "login",
  pending2fa: null,
  serverFilter: "all",
  serverSearch: "",
  serverViewMode: "grid", // "grid" | "list"
  selectedServerId: null,
  serverTab: "console",
  filePath: "/",
  fileSearch: "",
  selectedFiles: new Set(),
  editingFile: null,
  consoleSource: null,
  consolePaused: false,
  consoleFilter: "",
  consoleLines: [],
  cmdHistory: [],
  cmdHistoryIdx: -1,
  memHistory: [0, 0, 0, 0, 0, 0, 0, 0],
  cpuHistory: [0, 0, 0, 0, 0, 0, 0, 0],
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
    sessions: [],
    schedules: [],
    backups: [],
    databases: [],
    modrinth: null,
    javaStatus: null,
  },
};

export function savePrefs() {
  localStorage.setItem(PREFS_KEY, JSON.stringify(state.prefs));
}

export function applyPrefs() {
  const p = state.prefs;
  document.documentElement.setAttribute("data-theme", p.theme);
  document.documentElement.setAttribute("data-motion", p.motion);
  document.documentElement.setAttribute("data-dock", p.dock === "bottom" ? "bottom" : "rail");
  document.documentElement.style.setProperty("--glass-blur", `${p.blur}px`);
  document.documentElement.style.setProperty("--wall-dim", String(p.wallpaperDim ?? 0.45));
  setParticlesEnabled(p.particles);

  const wall = document.getElementById("nebula-wallpaper");
  if (wall) {
    if (p.wallpaperUrl && p.wallpaperUrl.trim()) {
      wall.style.backgroundImage = `url("${p.wallpaperUrl.replace(/"/g, '\\"')}")`;
      wall.classList.add("active");
    } else {
      wall.style.backgroundImage = "";
      wall.classList.remove("active");
    }
  }
  savePrefs();
}

export function closeModal() {
  const mr = document.getElementById("modal-root");
  if (mr) mr.innerHTML = "";
}

export function showModal(title, bodyHtml, wide = false) {
  const mr = document.getElementById("modal-root");
  if (!mr) return;
  mr.innerHTML = `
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

export function statusPill(status) {
  const s = String(status || "offline").toLowerCase();
  return `<span class="status-pill status-${esc(s)}"><span class="dot"></span>${esc(s)}</span>`;
}

export function openThemeModal(onShellRefresh) {
  const presets = [
    { id: "cyan", name: "Rainy Cyan", color: "#38bdf8" },
    { id: "violet", name: "Nebula Violet", color: "#c084fc" },
    { id: "emerald", name: "Aurora Mint", color: "#34d399" },
    { id: "rose", name: "Crimson Eclipse", color: "#fb7185" },
    { id: "amber", name: "Solar Amber", color: "#fbbf24" },
  ];
  showModal(
    `${state.meta.panel_name} — Nebula Theme Studio`,
    `
      <div class="form-group">
        <label class="form-label">Nebula Accent Preset</label>
        <div class="swatch-grid">
          ${presets
            .map(
              (pr) => `
            <button type="button" class="swatch-btn ${state.prefs.theme === pr.id ? "active" : ""}" data-set-theme="${pr.id}">
              <span class="swatch-dot" style="background:${pr.color};box-shadow:0 0 10px ${pr.color}"></span>
              ${pr.name}
            </button>
          `
            )
            .join("")}
        </div>
      </div>

      <div class="grid-2 mt-2">
        <div class="form-group">
          <label class="form-label">Navigation Layout</label>
          <select class="select" id="pref-dock">
            <option value="rail" ${state.prefs.dock === "rail" ? "selected" : ""}>Sidebar Rail (Expanded)</option>
            <option value="compact" ${state.prefs.dock === "compact" ? "selected" : ""}>Compact Icon Rail</option>
            <option value="bottom" ${state.prefs.dock === "bottom" ? "selected" : ""}>Nebula Floating Bottom Dock</option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label">Animation Speed</label>
          <select class="select" id="pref-motion">
            <option value="normal" ${state.prefs.motion === "normal" ? "selected" : ""}>Smooth (Default)</option>
            <option value="hyper" ${state.prefs.motion === "hyper" ? "selected" : ""}>Hyper Snappy</option>
            <option value="reduced" ${state.prefs.motion === "reduced" ? "selected" : ""}>Reduced Motion</option>
          </select>
        </div>
      </div>

      <div class="grid-2">
        <div class="form-group">
          <label class="form-label">Glass Blur (<span id="blur-val">${state.prefs.blur}</span>px)</label>
          <input type="range" min="0" max="30" value="${state.prefs.blur}" id="pref-blur" style="width:100%;margin-top:8px" />
        </div>
        <div class="form-group">
          <label class="form-label">Wallpaper Dimness (<span id="dim-val">${Math.round((state.prefs.wallpaperDim ?? 0.45) * 100)}</span>%)</label>
          <input type="range" min="10" max="90" value="${Math.round((state.prefs.wallpaperDim ?? 0.45) * 100)}" id="pref-dim" style="width:100%;margin-top:8px" />
        </div>
      </div>

      <div class="form-group">
        <label class="form-label">Custom Nebula Wallpaper URL (optional)</label>
        <div class="flex-row">
          <input class="input mono" id="pref-wall" value="${esc(state.prefs.wallpaperUrl || "")}" placeholder="https://images.unsplash.com/..." style="flex:1" />
          <button type="button" class="btn btn-sm" id="clear-wall-btn">Clear</button>
        </div>
      </div>

      <div class="flex-between mt-2">
        <label class="flex-row" style="cursor:pointer">
          <input type="checkbox" id="pref-particles" ${state.prefs.particles ? "checked" : ""} />
          <span>Animated Rain & Starfield Canvas</span>
        </label>
        <button type="button" class="btn btn-primary btn-sm" id="theme-done-btn">Done</button>
      </div>
    `
  );

  document.querySelectorAll("[data-set-theme]").forEach((b) => {
    b.onclick = () => {
      state.prefs.theme = b.getAttribute("data-set-theme");
      applyPrefs();
      openThemeModal(onShellRefresh);
    };
  });
  document.getElementById("pref-dock").onchange = (e) => {
    state.prefs.dock = e.target.value;
    applyPrefs();
    if (onShellRefresh) onShellRefresh();
  };
  document.getElementById("pref-motion").onchange = (e) => {
    state.prefs.motion = e.target.value;
    applyPrefs();
  };
  document.getElementById("pref-blur").oninput = (e) => {
    state.prefs.blur = Number(e.target.value);
    document.getElementById("blur-val").textContent = String(state.prefs.blur);
    applyPrefs();
  };
  document.getElementById("pref-dim").oninput = (e) => {
    state.prefs.wallpaperDim = Number(e.target.value) / 100;
    document.getElementById("dim-val").textContent = String(e.target.value);
    applyPrefs();
  };
  document.getElementById("pref-wall").onchange = (e) => {
    state.prefs.wallpaperUrl = e.target.value.trim();
    applyPrefs();
  };
  document.getElementById("clear-wall-btn").onclick = () => {
    state.prefs.wallpaperUrl = "";
    document.getElementById("pref-wall").value = "";
    applyPrefs();
  };
  document.getElementById("pref-particles").onchange = (e) => {
    state.prefs.particles = e.target.checked;
    applyPrefs();
  };
  document.getElementById("theme-done-btn").onclick = closeModal;
}

export function openCommandPalette(navigateFn, refreshFn) {
  if (!state.user) return;
  const paletteRoot = document.getElementById("palette-root");
  const items = [
    { label: "My Servers", hint: "Client Portal", icon: icons.server(15), action: () => navigateFn("servers") },
    { label: "Account, 2FA & API Keys", hint: "Security", icon: icons.key(15), action: () => navigateFn("account") },
    { label: "Nebula Theme Studio", hint: "Appearance & Dock", icon: icons.palette(15), action: () => openThemeModal(refreshFn) },
  ];
  if (state.user.role === "admin") {
    items.push(
      { label: "Admin Overview", hint: "Cluster KPIs", icon: icons.activity(15), action: () => navigateFn("admin-overview") },
      { label: "Nodes & Node Linking", hint: "Daemon Hosts & Java", icon: icons.link(15), action: () => navigateFn("admin-nodes") },
      { label: "All Servers", hint: "Provisioning", icon: icons.settings(15), action: () => navigateFn("admin-servers") },
      { label: "Users (Client & Admin)", hint: "Accounts", icon: icons.users(15), action: () => navigateFn("admin-users") },
      { label: "Domains & Wildcards", hint: "DNS & Proxy", icon: icons.globe(15), action: () => navigateFn("admin-domains") },
      { label: "Eggs / Templates", hint: "Paper, Fabric 26.3", icon: icons.layers(15), action: () => navigateFn("admin-eggs") },
      { label: "Panel Settings", hint: "Banner & Registration", icon: icons.sliders(15), action: () => navigateFn("admin-settings") },
      { label: "Global Audit Log", hint: "Activity", icon: icons.shield(15), action: () => navigateFn("admin-activity") }
    );
  }
  for (const s of state.cache.servers || []) {
    items.push({
      label: `Server: ${s.name}`,
      hint: `${s.status} • ${s.node_name}`,
      icon: icons.terminal(15),
      action: () => navigateFn("server-detail", { serverId: s.id }),
    });
  }

  function renderPalette(q = "") {
    const query = q.trim().toLowerCase();
    const filtered = items.filter(
      (i) => i.label.toLowerCase().includes(query) || i.hint.toLowerCase().includes(query)
    );
    paletteRoot.innerHTML = `
      <div class="modal-backdrop" id="palette-backdrop">
        <div class="palette-box">
          <div style="padding:12px 16px;border-bottom:1px solid var(--border);display:flex;align-items:center;gap:10px">
            <span style="color:var(--accent)">${icons.search(16)}</span>
            <input class="terminal-input" id="palette-input" value="${esc(q)}" placeholder="Jump to server, page, or Nebula Studio..." autofocus style="padding:4px 0" />
            <span class="kbd">ESC</span>
          </div>
          <div style="max-height:380px;overflow-y:auto">
            ${
              filtered.length
                ? filtered
                    .map(
                      (it, idx) => `
                  <div class="palette-item" data-pidx="${idx}">
                    <span class="flex-row">${it.icon} <strong>${esc(it.label)}</strong></span>
                    <span class="muted" style="font-size:12px">${esc(it.hint)}</span>
                  </div>
                `
                    )
                    .join("")
                : `<div style="padding:24px;text-align:center" class="muted">No matching commands</div>`
            }
          </div>
        </div>
      </div>
    `;
    const inp = document.getElementById("palette-input");
    inp.focus();
    inp.setSelectionRange(inp.value.length, inp.value.length);
    inp.oninput = (e) => renderPalette(e.target.value);
    document.getElementById("palette-backdrop").onclick = (e) => {
      if (e.target.id === "palette-backdrop") paletteRoot.innerHTML = "";
    };
    document.querySelectorAll("[data-pidx]").forEach((el) => {
      el.onclick = () => {
        const idx = Number(el.getAttribute("data-pidx"));
        paletteRoot.innerHTML = "";
        filtered[idx].action();
      };
    });
  }
  renderPalette("");
}
