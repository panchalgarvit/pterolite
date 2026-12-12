/** Rainy Clouds — Shared State, Admin-Controlled Global Theme Studio, Modals, and Command Palette. */

import { api, esc, setParticlesEnabled, toast } from "/js/api.js";
import { icons } from "/js/icons.js";

const PINNED_KEY = "rainy_clouds_pinned_v1";

export function loadPinned() {
  try {
    return JSON.parse(localStorage.getItem(PINNED_KEY) || "[]");
  } catch {
    return [];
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
    nebula_motion: "normal",
    nebula_blur: 18,
    nebula_particles: true,
    nebula_wallpaper_url: "",
    nebula_wallpaper_dim: 0.45,
    maintenance_message: "",
  },
  prefs: {
    pinnedServers: loadPinned(),
  },
  route: "servers",
  authTab: "login",
  pending2fa: null,
  serverFilter: "all",
  serverSearch: "",
  serverViewMode: "grid",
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
  shellUserId: null,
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

export function savePinned() {
  localStorage.setItem(PINNED_KEY, JSON.stringify(state.prefs.pinnedServers || []));
}

export function applyGlobalTheme() {
  const m = state.meta || {};
  const theme = m.default_theme || "cyan";
  const motion = m.nebula_motion || "normal";
  const blur = Number(m.nebula_blur ?? 18);
  const particles = m.nebula_particles !== false;
  const wallUrl = (m.nebula_wallpaper_url || "").trim();
  const wallDim = Number(m.nebula_wallpaper_dim ?? 0.45);

  document.documentElement.setAttribute("data-theme", theme);
  document.documentElement.setAttribute("data-motion", motion);
  document.documentElement.style.setProperty("--glass-blur", `${blur}px`);
  document.documentElement.style.setProperty("--wall-dim", String(wallDim));
  setParticlesEnabled(particles);

  const wall = document.getElementById("nebula-wallpaper");
  if (wall) {
    if (wallUrl) {
      wall.style.backgroundImage = `url("${wallUrl.replace(/"/g, '\\"')}")`;
      wall.classList.add("active");
    } else {
      wall.style.backgroundImage = "";
      wall.classList.remove("active");
    }
  }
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

export function showConfirm(message, opts = {}) {
  const {
    title = "Confirm Action",
    confirmText = "Confirm",
    cancelText = "Cancel",
    danger = true,
  } = opts;

  return new Promise((resolve) => {
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop confirm-backdrop";
    backdrop.innerHTML = `
      <div class="modal confirm-modal ${danger ? "confirm-danger" : ""}" role="dialog" aria-modal="true">
        <div class="confirm-head">
          <div class="confirm-icon ${danger ? "danger" : ""}">${danger ? icons.shield(18) : icons.sparkles(18)}</div>
          <div style="flex:1;min-width:0">
            <h3 class="card-title" style="margin:0 0 6px">${esc(title)}</h3>
            <p class="muted" style="margin:0;font-size:13.5px;line-height:1.5">${esc(message)}</p>
          </div>
        </div>
        <div class="confirm-actions">
          <button type="button" class="btn" id="cfm-cancel-btn">${esc(cancelText)}</button>
          <button type="button" class="btn ${danger ? "btn-danger" : "btn-primary"}" id="cfm-ok-btn">${esc(confirmText)}</button>
        </div>
      </div>
    `;
    document.body.appendChild(backdrop);

    let done = false;
    const finish = (val) => {
      if (done) return;
      done = true;
      window.removeEventListener("keydown", onKey);
      backdrop.remove();
      resolve(val);
    };
    const onKey = (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        finish(false);
      } else if (e.key === "Enter") {
        e.preventDefault();
        finish(true);
      }
    };
    window.addEventListener("keydown", onKey);
    backdrop.onclick = (e) => {
      if (e.target === backdrop) finish(false);
    };
    backdrop.querySelector("#cfm-cancel-btn").onclick = () => finish(false);
    const okBtn = backdrop.querySelector("#cfm-ok-btn");
    okBtn.onclick = () => finish(true);
    okBtn.focus();
  });
}

export function showPrompt(message, defaultValue = "", opts = {}) {
  const {
    title = "Enter Value",
    confirmText = "Continue",
    cancelText = "Cancel",
    placeholder = "",
    inputType = "text",
  } = opts;

  return new Promise((resolve) => {
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop confirm-backdrop";
    backdrop.innerHTML = `
      <div class="modal confirm-modal" role="dialog" aria-modal="true">
        <div class="confirm-head">
          <div class="confirm-icon">${icons.sliders(18)}</div>
          <div style="flex:1;min-width:0">
            <h3 class="card-title" style="margin:0 0 6px">${esc(title)}</h3>
            <p class="muted" style="margin:0;font-size:13px">${esc(message)}</p>
          </div>
        </div>
        <form id="prm-form">
          <input class="input ${inputType === "password" ? "" : "mono"}" type="${esc(inputType)}" id="prm-input" value="${esc(defaultValue)}" placeholder="${esc(placeholder)}" required />
          <div class="confirm-actions">
            <button type="button" class="btn" id="prm-cancel-btn">${esc(cancelText)}</button>
            <button type="submit" class="btn btn-primary">${esc(confirmText)}</button>
          </div>
        </form>
      </div>
    `;
    document.body.appendChild(backdrop);

    let done = false;
    const finish = (val) => {
      if (done) return;
      done = true;
      window.removeEventListener("keydown", onKey);
      backdrop.remove();
      resolve(val);
    };
    const onKey = (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        finish(null);
      }
    };
    window.addEventListener("keydown", onKey);
    backdrop.onclick = (e) => {
      if (e.target === backdrop) finish(null);
    };
    backdrop.querySelector("#prm-cancel-btn").onclick = () => finish(null);
    const inp = backdrop.querySelector("#prm-input");
    backdrop.querySelector("#prm-form").onsubmit = (e) => {
      e.preventDefault();
      finish(inp.value);
    };
    inp.focus();
    inp.select();
  });
}

export function statusPill(status) {
  const s = String(status || "offline").toLowerCase();
  return `<span class="status-pill status-${esc(s)}"><span class="dot"></span>${esc(s)}</span>`;
}

export function openThemeModal(onShellRefresh) {
  if (!state.user || state.user.role !== "admin") {
    toast("Theme customization is managed by administrators.", "err");
    return;
  }
  const m = state.meta;
  const presets = [
    { id: "cyan", name: "Rainy Cyan", color: "#38bdf8" },
    { id: "violet", name: "Cosmic Violet", color: "#c084fc" },
    { id: "emerald", name: "Aurora Mint", color: "#34d399" },
    { id: "rose", name: "Crimson Eclipse", color: "#fb7185" },
    { id: "amber", name: "Solar Amber", color: "#fbbf24" },
  ];

  showModal(
    `${m.panel_name || "Rainy Clouds"} — Global Theme Studio (All Users)`,
    `
      <p class="muted" style="margin-top:0;font-size:12.5px">Changes saved here apply globally for all client & admin accounts.</p>
      <div class="form-group">
        <label class="form-label">Global Accent Preset</label>
        <div class="swatch-grid">
          ${presets
            .map(
              (pr) => `
            <button type="button" class="swatch-btn ${m.default_theme === pr.id ? "active" : ""}" data-set-theme="${pr.id}">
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
          <label class="form-label">Animation Speed</label>
          <select class="select" id="pref-motion">
            <option value="normal" ${m.nebula_motion === "normal" ? "selected" : ""}>Smooth (Default)</option>
            <option value="hyper" ${m.nebula_motion === "hyper" ? "selected" : ""}>Hyper Snappy</option>
            <option value="reduced" ${m.nebula_motion === "reduced" ? "selected" : ""}>Reduced Motion</option>
          </select>
        </div>
        <div class="form-group">
          <label class="form-label">Glass Blur (<span id="blur-val">${m.nebula_blur ?? 18}</span>px)</label>
          <input type="range" min="0" max="30" value="${m.nebula_blur ?? 18}" id="pref-blur" style="width:100%;margin-top:8px" />
        </div>
      </div>

      <div class="grid-2">
        <div class="form-group">
          <label class="form-label">Custom Wallpaper URL (optional)</label>
          <input class="input mono" id="pref-wall" value="${esc(m.nebula_wallpaper_url || "")}" placeholder="https://images.unsplash.com/..." />
        </div>
        <div class="form-group">
          <label class="form-label">Wallpaper Dimness (<span id="dim-val">${Math.round((m.nebula_wallpaper_dim ?? 0.45) * 100)}</span>%)</label>
          <input type="range" min="10" max="90" value="${Math.round((m.nebula_wallpaper_dim ?? 0.45) * 100)}" id="pref-dim" style="width:100%;margin-top:8px" />
        </div>
      </div>

      <div class="flex-between mt-2">
        <label class="flex-row" style="cursor:pointer">
          <input type="checkbox" id="pref-particles" ${m.nebula_particles !== false ? "checked" : ""} />
          <span>Animated Rain & Starfield Canvas</span>
        </label>
        <div class="flex-row">
          <button type="button" class="btn btn-sm" id="clear-wall-btn">Clear Wallpaper</button>
          <button type="button" class="btn btn-primary btn-sm" id="theme-save-btn">Save Global Theme</button>
        </div>
      </div>
    `
  );

  const preview = () => {
    m.nebula_motion = document.getElementById("pref-motion").value;
    m.nebula_blur = Number(document.getElementById("pref-blur").value);
    m.nebula_wallpaper_url = document.getElementById("pref-wall").value.trim();
    m.nebula_wallpaper_dim = Number(document.getElementById("pref-dim").value) / 100;
    m.nebula_particles = document.getElementById("pref-particles").checked;
    applyGlobalTheme();
  };

  document.querySelectorAll("[data-set-theme]").forEach((b) => {
    b.onclick = () => {
      m.default_theme = b.getAttribute("data-set-theme");
      applyGlobalTheme();
      openThemeModal(onShellRefresh);
    };
  });
  document.getElementById("pref-motion").onchange = preview;
  document.getElementById("pref-blur").oninput = () => {
    document.getElementById("blur-val").textContent = document.getElementById("pref-blur").value;
    preview();
  };
  document.getElementById("pref-dim").oninput = () => {
    document.getElementById("dim-val").textContent = document.getElementById("pref-dim").value;
    preview();
  };
  document.getElementById("pref-wall").onchange = preview;
  document.getElementById("pref-particles").onchange = preview;
  document.getElementById("clear-wall-btn").onclick = () => {
    document.getElementById("pref-wall").value = "";
    preview();
  };

  document.getElementById("theme-save-btn").onclick = async () => {
    preview();
    try {
      await api("/api/admin/settings", {
        method: "PUT",
        body: {
          default_theme: m.default_theme,
          nebula_motion: m.nebula_motion,
          nebula_blur: String(m.nebula_blur),
          nebula_particles: m.nebula_particles ? "1" : "0",
          nebula_wallpaper_url: m.nebula_wallpaper_url,
          nebula_wallpaper_dim: String(m.nebula_wallpaper_dim),
        },
      });
      toast("Global theme saved for all users!");
      closeModal();
      if (onShellRefresh) onShellRefresh();
    } catch (err) {
      toast(err.message, "err");
    }
  };
}

export function openCommandPalette(navigateFn, refreshFn) {
  if (!state.user) return;
  const paletteRoot = document.getElementById("palette-root");
  const items = [
    { label: "My Servers", hint: "Client Portal", icon: icons.server(15), action: () => navigateFn("servers") },
    { label: "Account, 2FA & API Keys", hint: "Security", icon: icons.key(15), action: () => navigateFn("account") },
  ];
  if (state.user.role === "admin") {
    items.push(
      { label: "Global Theme Studio", hint: "Admin Appearance", icon: icons.palette(15), action: () => openThemeModal(refreshFn) },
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
            <input class="terminal-input" id="palette-input" value="${esc(q)}" placeholder="Jump to server or page..." autofocus style="padding:4px 0" />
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
