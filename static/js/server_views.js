/** Rainy Clouds — Server Workspace Views (Console, Pro Files, Modrinth, DBs, Schedules, Backups, Network, Startup, Subusers, Settings, Activity). */

import {
  api,
  copyText,
  esc,
  fmtBytes,
  fmtCount,
  fmtDuration,
  fmtMb,
  fmtTime,
  renderAnsiHtml,
  svgGauge,
  svgSparkline,
  toast,
} from "/js/api.js";
import { icons } from "/js/icons.js";
import { closeModal, showConfirm, showModal, showPrompt, state, statusPill } from "/js/nebula.js";

export function closeConsoleStream() {
  if (state.consoleSource) {
    state.consoleSource.close();
    state.consoleSource = null;
  }
}

export function renderServerDetail() {
  const s = state.cache.currentServer;
  if (!s) return `<div class="card">Loading server...</div>`;
  const addr = s.display_address || (s.primary_allocation ? `${s.node_fqdn}:${s.primary_allocation.port}` : s.node_fqdn);
  const isMc =
    (s.egg_name || "").toLowerCase().includes("minecraft") ||
    (s.startup_command || "").toLowerCase().includes("java");

  const tabBtn = (id, label, icon) =>
    `<button class="subnav-btn ${state.serverTab === id ? "active" : ""}" data-srv-tab="${id}">${icon}<span>${label}</span></button>`;

  const memUsed = Number(s.stats?.memory_mb || 0);
  const memPct = s.memory_mb ? Math.min(100, Math.round((memUsed / s.memory_mb) * 100)) : 0;
  const cpuPct = Number(s.stats?.cpu_percent || 0);
  const cpuGaugePct = s.cpu_limit ? Math.min(100, Math.round((cpuPct / s.cpu_limit) * 100)) : Math.min(100, cpuPct);

  let tabBody = "";
  if (state.serverTab === "console") {
    tabBody = `
      ${
        isMc
          ? `<div id="mc-java-banner" class="card" style="margin-bottom:14px;padding:12px 16px;display:none"></div>`
          : ""
      }
      <div class="grid-4" style="margin-bottom:16px">
        <div class="card" style="--stagger:0">
          <div class="kpi-label">Power & Node</div>
          <div class="mt-1" id="srv-live-status">${statusPill(s.status)}</div>
          <div class="kpi-sub">${esc(s.node_name)} (${esc(s.node_status)}) • PID <span id="srv-live-pid">${s.stats?.pid || "—"}</span></div>
        </div>
        <div class="card" style="--stagger:1">
          <div class="gauge-wrap">
            <div id="srv-mem-gauge">${svgGauge(memPct, 54)}</div>
            <div>
              <div class="kpi-label">Memory Usage</div>
              <div style="font-weight:800;font-size:16px" id="srv-live-mem">${memUsed} MB</div>
              <div class="kpi-sub">of ${fmtMb(s.memory_mb)}</div>
            </div>
          </div>
        </div>
        <div class="card" style="--stagger:2">
          <div class="gauge-wrap">
            <div id="srv-cpu-gauge">${svgGauge(cpuGaugePct, 54)}</div>
            <div>
              <div class="kpi-label">CPU Load</div>
              <div style="font-weight:800;font-size:16px" id="srv-live-cpu">${cpuPct}%</div>
              <div class="kpi-sub">Limit: ${s.cpu_limit}%</div>
            </div>
          </div>
        </div>
        <div class="card" style="--stagger:3">
          <div class="kpi-label">Live Memory Trend</div>
          <div id="srv-sparkline">${svgSparkline(state.memHistory)}</div>
          <div class="kpi-sub flex-between">
            <span>Uptime: <strong id="srv-live-uptime">${fmtDuration(s.stats?.uptime_seconds || 0)}</strong></span>
            <span>${esc(s.egg_name)}</span>
          </div>
        </div>
      </div>

      <div class="card" style="padding:16px;--stagger:4">
        <div class="flex-between" style="margin-bottom:12px">
          <div class="flex-row">
            <input class="input" id="console-filter-inp" value="${esc(state.consoleFilter)}" placeholder="Filter logs..." style="width:190px;padding:6px 10px" />
            <button class="btn btn-sm" id="console-pause-btn">${state.consolePaused ? "Resume Scroll" : "Pause Scroll"}</button>
            <button class="btn btn-sm" id="console-dl-btn">${icons.download(13)} Save Log</button>
            <button class="btn btn-sm" id="console-clr-btn">Clear</button>
          </div>
          <div class="flex-row">
            <button class="btn btn-sm quick-cmd-btn" data-cmd="help">help</button>
            <button class="btn btn-sm quick-cmd-btn" data-cmd="status">status</button>
            ${
              isMc
                ? `<button class="btn btn-sm btn-primary" id="open-modrinth-shortcut">${icons.sparkles(13)} Modrinth Plugins</button>`
                : `<button class="btn btn-sm" id="seed-demo-btn">${icons.sparkles(13)} Starter App</button>`
            }
          </div>
        </div>

        <div class="terminal-box">
          <div class="terminal-output" id="terminal-output"></div>
          <form class="terminal-input-row" id="console-cmd-form">
            <span class="terminal-prompt">❯</span>
            <input class="terminal-input" id="console-cmd-input" placeholder="Type a command and press Enter (Up/Down for history)..." autocomplete="off" />
          </form>
        </div>
      </div>
    `;
  } else if (state.serverTab === "files") {
    tabBody = `<div class="card" id="files-pane"><div class="muted">Loading files from node...</div></div>`;
  } else if (state.serverTab === "properties") {
    tabBody = `<div id="properties-pane"><div class="card muted">Loading server.properties...</div></div>`;
  } else if (state.serverTab === "modrinth") {
    tabBody = `<div id="modrinth-pane"><div class="card muted">Loading compatible Modrinth catalog...</div></div>`;
  } else if (state.serverTab === "databases") {
    tabBody = `<div class="card" id="databases-pane"><div class="muted">Loading databases...</div></div>`;
  } else if (state.serverTab === "schedules") {
    tabBody = `<div class="card" id="schedules-pane"><div class="muted">Loading schedules...</div></div>`;
  } else if (state.serverTab === "backups") {
    tabBody = `<div class="card" id="backups-pane"><div class="muted">Loading backups...</div></div>`;
  } else if (state.serverTab === "domains") {
    tabBody = `<div id="domains-pane"><div class="card muted">Loading network & domains...</div></div>`;
  } else if (state.serverTab === "startup") {
    const schema = s.env_schema || [];
    tabBody = `
      <div class="card">
        <div class="card-header">
          <h3 class="card-title">${icons.sliders(16)} Startup Configuration</h3>
          ${isMc ? `<button class="btn btn-sm" id="fix-java-btn">${icons.zap(13)} Check / Fix Java</button>` : ""}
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
  } else if (state.serverTab === "settings") {
    tabBody = `
      <div class="grid-2">
        <div class="card" style="--stagger:0">
          <div class="card-header"><h3 class="card-title">${icons.settings(16)} Server Details</h3></div>
          <form id="srv-settings-form">
            <div class="form-group">
              <label class="form-label">Server Name</label>
              <input class="input" id="ss-name" value="${esc(s.name)}" required />
            </div>
            <div class="form-group">
              <label class="form-label">Server Connect Address (Editable Subdomain)</label>
              <div class="flex-row">
                <input class="input mono" id="ss-subdomain" value="${esc(s.subdomain || "")}" placeholder="myserver" style="flex:1" pattern="[a-z0-9][a-z0-9-]{0,30}[a-z0-9]|[a-z0-9]" title="Lowercase letters, numbers, and hyphens" />
                <span class="mono muted">.${esc(s.public_domain || state.meta?.public_domain || "rainyclouds.sryze.cc")}</span>
              </div>
              <div class="kpi-sub">${s.srv_synced ? "Cloudflare SRV auto-synced — players can join without entering a port." : "Players connect using this custom hostname."}</div>
            </div>
            <div class="form-group">
              <label class="form-label">Playit.gg / Custom Display Address (optional override)</label>
              <input class="input mono" id="ss-custom-addr" value="${esc(s.custom_address || "")}" placeholder="e.g. cheerleader-keno.tun.ply.gg" />
              <div class="kpi-sub">Shown on your server card and Copy button. Leave blank to display your subdomain.</div>
            </div>
            <div class="form-group">
              <label class="form-label">External Tunnel / Playit Port (optional)</label>
              <input class="input mono" type="number" min="0" max="65535" id="ss-ext-port" value="${s.external_port || ""}" placeholder="Same as node port (e.g. Playit assigned port)" />
              <div class="kpi-sub">Set your Playit.gg or NAT external port so Cloudflare SRV routes there cleanly.</div>
            </div>
            <div class="form-group">
              <label class="form-label">Description</label>
              <input class="input" id="ss-desc" value="${esc(s.description || "")}" />
            </div>
            <button class="btn btn-primary" type="submit">Save Details & Address</button>
          </form>
        </div>

        <div class="card" style="--stagger:1">
          <div class="card-header"><h3 class="card-title">${icons.shield(16)} Node & Danger Zone</h3></div>
          <div class="form-group">
            <div class="kpi-label">Public Connect Address</div>
            <div class="mono mt-1"><strong>${esc(addr)}</strong></div>
          </div>
          <div class="form-group">
            <div class="kpi-label">Server UUID</div>
            <div class="flex-between mt-1">
              <code class="mono">${esc(s.uuid)}</code>
              <button class="btn btn-sm" id="copy-srv-uuid">${icons.copy(13)} Copy</button>
            </div>
          </div>
          <div class="form-group">
            <div class="kpi-label">Assigned Node</div>
            <div class="mt-1">${esc(s.node_name)}</div>
          </div>
          <hr style="border:none;border-top:1px solid var(--border);margin:14px 0" />
          <p class="muted" style="font-size:12.5px">Wiping removes all files inside this server's volume directory cleanly.</p>
          <button class="btn btn-danger" id="wipe-srv-btn">${icons.trash(14)} Wipe Server Volume</button>
        </div>
      </div>
    `;
  } else if (state.serverTab === "activity") {
    tabBody = `<div class="card" id="srv-activity-pane"><div class="muted">Loading activity...</div></div>`;
  }

  return `
    ${
      s.node_status !== "online"
        ? `<div class="card" style="border-color:rgba(245,158,11,0.5);background:rgba(245,158,11,0.09);margin-bottom:14px">
            <strong>Node '${esc(s.node_name)}' is ${esc(s.node_status)}.</strong>
            <span class="muted">Ensure <code>node_agent.py</code> is running on the node to execute commands and manage files.</span>
          </div>`
        : ""
    }
    <div class="server-hero">
      <div>
        <div class="flex-row">
          <h2 style="margin:0;font-size:20px;font-weight:800;letter-spacing:-0.02em">${esc(s.name)}</h2>
          ${s.suspended ? `<span class="status-pill status-suspended">Suspended</span>` : statusPill(s.status)}
        </div>
        <div class="flex-row mt-1 muted" style="font-size:12.5px">
          <span class="mono" style="cursor:pointer" id="hero-copy-addr" title="Copy address">${icons.copy(12)} ${esc(addr)}</span>
          <span>•</span>
          <span>${esc(s.egg_name)}</span>
          <span>•</span>
          <span>Node: ${esc(s.node_name)}</span>
        </div>
      </div>
      <div class="flex-row">
        <button class="btn btn-success btn-sm" data-power="start">${icons.play(13)} Start</button>
        <button class="btn btn-warning btn-sm" data-power="restart">${icons.refresh(13)} Restart</button>
        <button class="btn btn-danger btn-sm" data-power="stop">${icons.stop(13)} Stop</button>
        <button class="btn btn-danger btn-sm" data-power="kill">${icons.zap(13)} Kill</button>
      </div>
    </div>

    <div class="subnav">
      ${tabBtn("console", "Console", icons.terminal(14))}
      ${tabBtn("files", "Files", icons.folder(14))}
      ${isMc ? tabBtn("properties", "Properties", icons.sliders(14)) : ""}
      ${tabBtn("modrinth", "Plugins / Mods", icons.sparkles(14))}
      ${tabBtn("databases", "Databases", icons.database(14))}
      ${tabBtn("schedules", "Schedules", icons.clock(14))}
      ${tabBtn("backups", "Backups", icons.archive(14))}
      ${tabBtn("domains", "Network & Domains", icons.globe(14))}
      ${tabBtn("startup", "Startup", icons.sliders(14))}
      ${tabBtn("subusers", "Users", icons.users(14))}
      ${tabBtn("settings", "Settings", icons.settings(14))}
      ${tabBtn("activity", "Activity", icons.activity(14))}
    </div>
    ${tabBody}
  `;
}

export async function hydrateServerTab(onRefreshShell) {
  const s = state.cache.currentServer;
  if (!s) return;

  if (state.serverTab === "console") {
    startConsoleStream(s);
    const isMc =
      (s.egg_name || "").toLowerCase().includes("minecraft") ||
      (s.startup_command || "").toLowerCase().includes("java");
    if (isMc) checkJavaBanner(s);
  } else if (state.serverTab === "files") {
    await loadFilesPane(onRefreshShell);
  } else if (state.serverTab === "properties") {
    await loadPropertiesPane(onRefreshShell);
  } else if (state.serverTab === "modrinth") {
    await loadModrinthPane();
  } else if (state.serverTab === "databases") {
    await loadDatabasesPane();
  } else if (state.serverTab === "schedules") {
    await loadSchedulesPane();
  } else if (state.serverTab === "backups") {
    await loadBackupsPane();
  } else if (state.serverTab === "domains") {
    await loadDomainsPane();
  } else if (state.serverTab === "subusers") {
    await loadSubusersPane();
  } else if (state.serverTab === "activity") {
    const res = await api(`/api/servers/${s.id}/activity`);
    const pane = document.getElementById("srv-activity-pane");
    if (pane) {
      pane.innerHTML = `
        <h3 class="card-title" style="margin-bottom:12px">${icons.activity(16)} Server Activity</h3>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Event</th><th>User</th><th>Details</th><th>Time</th></tr></thead>
            <tbody>
              ${
                res.activity.length
                  ? res.activity
                      .map(
                        (a, i) =>
                          `<tr style="--stagger:${i}"><td class="mono">${esc(a.event)}</td><td>${esc(a.username || "system")}</td><td class="mono muted" style="font-size:11.5px">${esc(a.detail_json)}</td><td class="muted">${fmtTime(a.created_at)}</td></tr>`
                      )
                      .join("")
                  : `<tr><td colspan="4" class="muted">No activity recorded yet.</td></tr>`
              }
            </tbody>
          </table>
        </div>
      `;
    }
  }
  bindServerEvents(onRefreshShell);
}

async function checkJavaBanner(s) {
  const banner = document.getElementById("mc-java-banner");
  if (!banner) return;
  try {
    const res = await api(`/api/servers/${s.id}/java`);
    state.cache.javaStatus = res.java;
    const major = Number(res.java?.major || 0);
    if (!res.java?.installed || major < 25) {
      banner.style.display = "block";
      banner.style.borderColor = "rgba(244,63,94,0.5)";
      banner.style.background = "rgba(244,63,94,0.1)";
      banner.innerHTML = `
        <div class="flex-between">
          <div>
            <strong>${!res.java?.installed ? `Java runtime not found on node '${esc(s.node_name)}'.` : `Java ${major} detected on node '${esc(s.node_name)}' (Minecraft 26.x requires Java 25+).`}</strong>
            <div class="muted" style="font-size:12px">Click Fix / Install Java 25 (or Start server to auto-install Temurin Java 25 JRE).</div>
          </div>
          <button class="btn btn-primary btn-sm" id="banner-install-java">${icons.zap(13)} Install Java 25</button>
        </div>
      `;
      document.getElementById("banner-install-java").onclick = () => runJavaFix(s.id);
    } else {
      banner.style.display = "none";
    }
  } catch {
    banner.style.display = "none";
  }
}

async function runJavaFix(serverId) {
  toast("Installing Eclipse Temurin Java 25 JRE on node (may take ~15-30s)...");
  try {
    const res = await api(`/api/servers/${serverId}/java/install`, { method: "POST" });
    if (res.ok && res.java?.installed) {
      toast(`Java ${res.java.major || 25} ready: ${res.java.version}`);
      const banner = document.getElementById("mc-java-banner");
      if (banner && (res.java.major || 0) >= 25) banner.style.display = "none";
    } else {
      showModal("Java Installation Output", `<pre class="code-block">${esc(res.output || "Install did not complete.")}</pre>`);
    }
  } catch (err) {
    toast(err.message, "err");
  }
}

function appendTerminalLine(entry) {
  state.consoleLines.push(entry);
  if (state.consoleLines.length > 600) state.consoleLines.shift();
  const out = document.getElementById("terminal-output");
  if (!out) return;
  if (state.consoleFilter && !String(entry.text || "").toLowerCase().includes(state.consoleFilter.toLowerCase())) {
    return;
  }
  const line = document.createElement("div");
  const stream = entry.stream || "stdout";
  line.className = `log-line log-${stream}`;
  const ts = entry.ts ? new Date(entry.ts * 1000).toLocaleTimeString() : "";
  line.innerHTML = `<span class="log-ts">[${esc(ts)}]</span><span>${renderAnsiHtml(entry.text || "")}</span>`;
  out.appendChild(line);
  if (!state.consolePaused) out.scrollTop = out.scrollHeight;
}

function redrawFilteredTerminal() {
  const out = document.getElementById("terminal-output");
  if (!out) return;
  out.innerHTML = "";
  const f = state.consoleFilter.toLowerCase();
  for (const entry of state.consoleLines) {
    if (f && !String(entry.text || "").toLowerCase().includes(f)) continue;
    const line = document.createElement("div");
    const stream = entry.stream || "stdout";
    line.className = `log-line log-${stream}`;
    const ts = entry.ts ? new Date(entry.ts * 1000).toLocaleTimeString() : "";
    line.innerHTML = `<span class="log-ts">[${esc(ts)}]</span><span>${renderAnsiHtml(entry.text || "")}</span>`;
    out.appendChild(line);
  }
  if (!state.consolePaused) out.scrollTop = out.scrollHeight;
}

function startConsoleStream(s) {
  closeConsoleStream();
  state.consoleLines = [];
  const out = document.getElementById("terminal-output");
  if (out) out.innerHTML = "";
  const es = new EventSource(`/api/servers/${s.id}/console/stream`);
  state.consoleSource = es;

  es.addEventListener("init", (e) => {
    const data = JSON.parse(e.data);
    state.consoleLines = [];
    if (out) out.innerHTML = "";
    if (data.lines?.length) {
      data.lines.forEach(appendTerminalLine);
    } else {
      appendTerminalLine({
        ts: Math.floor(Date.now() / 1000),
        stream: "daemon",
        text: "[Rainy Clouds] Connected to live console stream.",
      });
    }
  });
  es.addEventListener("log", (e) => appendTerminalLine(JSON.parse(e.data)));
  es.addEventListener("status", (e) => {
    const data = JSON.parse(e.data);
    const el = document.getElementById("srv-live-status");
    if (el) el.innerHTML = statusPill(data.status);
  });
  es.addEventListener("stats", (e) => {
    const data = JSON.parse(e.data);
    const stEl = document.getElementById("srv-live-status");
    const upEl = document.getElementById("srv-live-uptime");
    const pidEl = document.getElementById("srv-live-pid");
    const memEl = document.getElementById("srv-live-mem");
    const cpuEl = document.getElementById("srv-live-cpu");
    const memGaugeEl = document.getElementById("srv-mem-gauge");
    const cpuGaugeEl = document.getElementById("srv-cpu-gauge");
    const sparkEl = document.getElementById("srv-sparkline");
    if (stEl && data.status) stEl.innerHTML = statusPill(data.status);
    if (upEl && data.stats) upEl.textContent = fmtDuration(data.stats.uptime_seconds || 0);
    if (pidEl && data.stats) pidEl.textContent = data.stats.pid || "—";
    if (data.stats && data.stats.memory_mb !== undefined) {
      const m = Number(data.stats.memory_mb || 0);
      const pct = s.memory_mb ? Math.min(100, Math.round((m / s.memory_mb) * 100)) : 0;
      if (memEl) memEl.textContent = `${m} MB`;
      if (memGaugeEl) memGaugeEl.innerHTML = svgGauge(pct, 54);
      state.memHistory = [...state.memHistory.slice(1), m];
      if (sparkEl) sparkEl.innerHTML = svgSparkline(state.memHistory);
    }
    if (data.stats && data.stats.cpu_percent !== undefined) {
      const c = Number(data.stats.cpu_percent || 0);
      const cpct = s.cpu_limit ? Math.min(100, Math.round((c / s.cpu_limit) * 100)) : Math.min(100, c);
      if (cpuEl) cpuEl.textContent = `${c}%`;
      if (cpuGaugeEl) cpuGaugeEl.innerHTML = svgGauge(cpct, 54);
    }
  });
}

// ======================================================================
// Modrinth Plugin & Mod Installer + Paper/Fabric 26.3 Server JAR Installer
// ======================================================================
async function loadModrinthPane() {
  const s = state.cache.currentServer;
  const pane = document.getElementById("modrinth-pane");
  if (!pane) return;

  try {
    const [profRes, javaRes] = await Promise.all([
      api(`/api/servers/${s.id}/modrinth/profile`),
      api(`/api/servers/${s.id}/java`).catch(() => ({ java: { installed: false, version: "" } })),
    ]);
    const prof = profRes.profile;
    const versions = profRes.mc_versions || ["26.3"];
    const installed = profRes.installed || [];
    const javaInfo = javaRes.java || { installed: false };

    const activeLoader = state.cache.modrinth?.loader || prof.loader;
    const activeVer = state.cache.modrinth?.mc_version || prof.mc_version || "26.3";

    pane.innerHTML = `
      <div class="grid-2" style="margin-bottom:16px">
        <div class="card" style="--stagger:0">
          <div class="card-header">
            <h3 class="card-title">${icons.server(16)} Paper / Fabric Server Setup</h3>
            <span class="role-badge role-client">Default: 26.3</span>
          </div>
          <div class="grid-2">
            <div class="form-group">
              <label class="form-label">Server Loader</label>
              <select class="select" id="mr-loader">
                <option value="paper" ${activeLoader === "paper" ? "selected" : ""}>Paper (Plugins → /plugins)</option>
                <option value="fabric" ${activeLoader === "fabric" ? "selected" : ""}>Fabric (Mods → /mods)</option>
              </select>
            </div>
            <div class="form-group">
              <label class="form-label">Minecraft Version</label>
              <select class="select mono" id="mr-version">
                ${versions.map((v) => `<option value="${esc(v)}" ${v === activeVer ? "selected" : ""}>${esc(v)}</option>`).join("")}
                <option value="any" ${activeVer === "any" ? "selected" : ""}>Any Version</option>
              </select>
            </div>
          </div>
          <div class="flex-between">
            <button class="btn btn-primary btn-sm" id="mr-install-jar-btn">${icons.download(13)} Install ${activeLoader === "fabric" ? "Fabric" : "Paper"} JAR + Accept EULA</button>
            <span class="muted" style="font-size:12px">
              Java: ${javaInfo.installed ? `<strong style="color:var(--success)">Ready</strong>` : `<a href="#" id="mr-fix-java">Missing (Fix Java)</a>`}
            </span>
          </div>
        </div>

        <div class="card" style="--stagger:1">
          <div class="card-header">
            <h3 class="card-title">${icons.archive(16)} Installed (${installed.length}) in <span class="mono">${activeLoader === "fabric" ? "/mods" : "/plugins"}</span></h3>
          </div>
          <div style="max-height:145px;overflow-y:auto">
            ${
              installed.length
                ? installed
                    .map(
                      (f) => `
                  <div class="flex-between" style="padding:6px 0;border-bottom:1px solid var(--border)">
                    <span class="mono" style="font-size:12.5px">${esc(f.name)} <span class="muted">(${fmtBytes(f.size)})</span></span>
                    <button class="btn btn-danger btn-sm mr-uninst-btn" data-name="${esc(f.name)}">${icons.trash(12)}</button>
                  </div>`
                    )
                    .join("")
                : `<div class="muted" style="font-size:12.5px">No .jar plugins/mods installed yet.</div>`
            }
          </div>
        </div>
      </div>

      <div class="card" style="--stagger:2">
        <div class="card-header">
          <div>
            <h3 class="card-title">${icons.sparkles(16)} Modrinth Catalog — Strictly Compatible Only</h3>
            <div class="muted" style="font-size:12px">Showing ONLY <strong class="mono">${esc(activeLoader)}</strong> ${activeLoader === "fabric" ? "mods" : "plugins"} verified for Minecraft <strong class="mono">${esc(activeVer)}</strong></div>
          </div>
          <form id="mr-search-form" class="flex-row">
            <input class="input" id="mr-query" value="${esc(state.cache.modrinth?.query || "")}" placeholder="Search LuckPerms, EssentialsX, Lithium..." style="width:260px" />
            <button class="btn btn-primary btn-sm" type="submit">${icons.search(13)} Search</button>
          </form>
        </div>
        <div id="mr-results" class="grid-3">
          <div class="muted">Searching Modrinth...</div>
        </div>
      </div>
    `;

    const fixLink = document.getElementById("mr-fix-java");
    if (fixLink) {
      fixLink.onclick = (e) => {
        e.preventDefault();
        runJavaFix(s.id);
      };
    }

    const runSearch = async () => {
      const loader = document.getElementById("mr-loader").value;
      const ver = document.getElementById("mr-version").value;
      const q = document.getElementById("mr-query").value;
      const box = document.getElementById("mr-results");
      box.innerHTML = `<div class="muted">Querying Modrinth for compatible ${esc(loader)} (${esc(ver)}) packages...</div>`;
      try {
        const res = await api(
          `/api/servers/${s.id}/modrinth/search?q=${encodeURIComponent(q)}&loader=${encodeURIComponent(loader)}&version=${encodeURIComponent(ver)}`
        );
        state.cache.modrinth = { loader, mc_version: ver, query: q, hits: res.hits || [] };
        if (!res.hits?.length) {
          box.innerHTML = `<div class="empty-state" style="grid-column:1/-1">No compatible ${esc(loader)} ${loader === "fabric" ? "mods" : "plugins"} found for Minecraft <strong>${esc(ver)}</strong>. Try switching Minecraft Version (e.g. 1.21.4) or search term.</div>`;
          return;
        }
        box.innerHTML = res.hits
          .map(
            (h, idx) => `
          <div class="card" style="padding:14px;--stagger:${idx}">
            <div class="flex-row" style="align-items:flex-start;flex-wrap:nowrap">
              <img src="${esc(h.icon_url || "")}" alt="" style="width:42px;height:42px;border-radius:10px;object-fit:cover;background:var(--bg-input);flex-shrink:0" onerror="this.style.display='none'" />
              <div style="min-width:0;flex:1">
                <div style="font-weight:700;font-size:14px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(h.title)}</div>
                <div class="muted" style="font-size:11.5px">by ${esc(h.author || "unknown")} • ${fmtCount(h.downloads)} DLs</div>
              </div>
            </div>
            <p class="muted mt-1" style="font-size:12px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;min-height:36px">${esc(h.description)}</p>
            <div class="flex-between mt-1">
              <span class="role-badge role-client">${esc(loader)}</span>
              <button class="btn btn-primary btn-sm mr-inst-btn" data-pid="${esc(h.project_id)}" data-title="${esc(h.title)}">${icons.download(12)} Install</button>
            </div>
          </div>
        `
          )
          .join("");

        document.querySelectorAll(".mr-inst-btn").forEach((btn) => {
          btn.onclick = async () => {
            btn.disabled = true;
            btn.textContent = "Installing...";
            try {
              const r = await api(`/api/servers/${s.id}/modrinth/install`, {
                method: "POST",
                body: {
                  project_id: btn.getAttribute("data-pid"),
                  loader,
                  mc_version: ver,
                },
              });
              toast(`Installed ${btn.getAttribute("data-title")} → ${r.path}`);
              loadModrinthPane();
            } catch (err) {
              toast(err.message, "err");
              btn.disabled = false;
              btn.innerHTML = `${icons.download(12)} Install`;
            }
          };
        });
      } catch (err) {
        box.innerHTML = `<div class="muted" style="grid-column:1/-1">${esc(err.message)}</div>`;
      }
    };

    document.getElementById("mr-loader").onchange = () => {
      state.cache.modrinth = {
        ...(state.cache.modrinth || {}),
        loader: document.getElementById("mr-loader").value,
        mc_version: document.getElementById("mr-version").value,
      };
      loadModrinthPane();
    };
    document.getElementById("mr-version").onchange = () => {
      state.cache.modrinth = {
        ...(state.cache.modrinth || {}),
        loader: document.getElementById("mr-loader").value,
        mc_version: document.getElementById("mr-version").value,
      };
      loadModrinthPane();
    };
    document.getElementById("mr-search-form").onsubmit = (e) => {
      e.preventDefault();
      runSearch();
    };
    document.getElementById("mr-install-jar-btn").onclick = async () => {
      const loader = document.getElementById("mr-loader").value;
      const ver = document.getElementById("mr-version").value;
      toast(`Installing ${loader} server JAR (${ver})...`);
      try {
        const res = await api(`/api/servers/${s.id}/modrinth/install-server`, {
          method: "POST",
          body: { loader, mc_version: ver, accept_eula: true },
        });
        toast(`Installed ${res.jar.detail} & accepted eula.txt!`);
      } catch (err) {
        toast(err.message, "err");
      }
    };
    document.querySelectorAll(".mr-uninst-btn").forEach((b) => {
      b.onclick = async () => {
        const dir = activeLoader === "fabric" ? "/mods" : "/plugins";
        await api(`/api/servers/${s.id}/files/action`, {
          method: "POST",
          body: { action: "delete", path: `${dir}/${b.getAttribute("data-name")}` },
        });
        toast("Removed JAR");
        loadModrinthPane();
      };
    });

    await runSearch();
  } catch (err) {
    pane.innerHTML = `<div class="card muted">${esc(err.message)}</div>`;
  }
}

// ======================================================================
// Visual Minecraft server.properties Editor
// ======================================================================
async function loadPropertiesPane(onRefreshShell) {
  const s = state.cache.currentServer;
  const pane = document.getElementById("properties-pane");
  if (!pane) return;

  try {
    const res = await api(`/api/servers/${s.id}/properties`);
    const props = { ...(res.properties || {}) };
    let showRaw = false;
    let searchFilter = "";

    const knownGroups = [
      {
        title: "Authentication & Access",
        icon: icons.shield(15),
        fields: [
          {
            key: "online-mode",
            label: "Online Mode (Mojang Auth)",
            type: "bool",
            hint: "Set to False for Offline / Cracked players. Automatically disables Enforce Secure Profile.",
          },
          {
            key: "enforce-secure-profile",
            label: "Enforce Secure Profile",
            type: "bool",
            hint: "Must be False when Online Mode is False, otherwise players get 'Invalid session / missing public key'.",
          },
          { key: "white-list", label: "Enable Whitelist", type: "bool" },
          { key: "enforce-whitelist", label: "Enforce Whitelist Immediately", type: "bool" },
          { key: "max-players", label: "Max Players", type: "number" },
          { key: "player-idle-timeout", label: "Idle Kick Timeout (min, 0=off)", type: "number" },
          { key: "hide-online-players", label: "Hide Player List", type: "bool" },
          { key: "enable-status", label: "Show in Server List", type: "bool" },
        ],
      },
      {
        title: "Gameplay & World",
        icon: icons.globe(15),
        fields: [
          { key: "motd", label: "Server MOTD", type: "text" },
          {
            key: "gamemode",
            label: "Default Gamemode",
            type: "select",
            options: ["survival", "creative", "adventure", "spectator"],
          },
          {
            key: "difficulty",
            label: "Difficulty",
            type: "select",
            options: ["peaceful", "easy", "normal", "hard"],
          },
          { key: "force-gamemode", label: "Force Gamemode on Join", type: "bool" },
          { key: "pvp", label: "Allow PvP", type: "bool" },
          { key: "hardcore", label: "Hardcore Mode", type: "bool" },
          { key: "allow-flight", label: "Allow Flight", type: "bool" },
          { key: "enable-command-block", label: "Enable Command Blocks", type: "bool" },
          { key: "allow-nether", label: "Allow Nether", type: "bool" },
          { key: "spawn-monsters", label: "Spawn Monsters", type: "bool" },
          { key: "spawn-animals", label: "Spawn Animals", type: "bool" },
          { key: "spawn-npcs", label: "Spawn Villagers / NPCs", type: "bool" },
        ],
      },
      {
        title: "Performance & World Gen",
        icon: icons.cpu(15),
        fields: [
          { key: "view-distance", label: "View Distance (chunks)", type: "number" },
          { key: "simulation-distance", label: "Simulation Distance (chunks)", type: "number" },
          { key: "spawn-protection", label: "Spawn Protection Radius", type: "number" },
          { key: "level-name", label: "World Folder Name", type: "text" },
          { key: "level-seed", label: "World Seed", type: "text" },
          {
            key: "level-type",
            label: "World Type",
            type: "select",
            options: ["minecraft:normal", "minecraft:flat", "minecraft:large_biomes", "minecraft:amplified"],
          },
          { key: "resource-pack", label: "Resource Pack URL", type: "text" },
          { key: "resource-pack-prompt", label: "Resource Pack Prompt", type: "text" },
        ],
      },
    ];

    const knownKeys = new Set(knownGroups.flatMap((g) => g.fields.map((f) => f.key)));
    knownKeys.add("server-port");
    knownKeys.add("server-ip");

    const renderField = (f) => {
      const val = props[f.key] ?? "";
      let control = "";
      if (f.type === "bool") {
        const isTrue = String(val).toLowerCase() === "true";
        control = `
          <select class="select mono prop-input" data-prop-key="${esc(f.key)}">
            <option value="true" ${isTrue ? "selected" : ""}>true (Enabled)</option>
            <option value="false" ${!isTrue ? "selected" : ""}>false (Disabled)</option>
          </select>
        `;
      } else if (f.type === "select") {
        const opts = f.options.includes(val) ? f.options : [...f.options, val].filter(Boolean);
        control = `
          <select class="select mono prop-input" data-prop-key="${esc(f.key)}">
            ${opts.map((o) => `<option value="${esc(o)}" ${val === o ? "selected" : ""}>${esc(o)}</option>`).join("")}
          </select>
        `;
      } else {
        control = `<input class="input ${f.key === "motd" || f.key === "resource-pack-prompt" ? "" : "mono"} prop-input" type="${f.type === "number" ? "number" : "text"}" data-prop-key="${esc(f.key)}" value="${esc(val)}" />`;
      }
      return `
        <div class="form-group">
          <label class="form-label">${esc(f.label)} <span class="mono muted" style="font-size:11px">(${esc(f.key)})</span></label>
          ${control}
          ${f.hint ? `<div class="kpi-sub">${esc(f.hint)}</div>` : ""}
        </div>
      `;
    };

    const draw = () => {
      const isOffline = String(props["online-mode"] || "true").toLowerCase() === "false";
      const extraKeys = Object.keys(props)
        .filter((k) => !knownKeys.has(k) && (!searchFilter || k.toLowerCase().includes(searchFilter) || String(props[k]).toLowerCase().includes(searchFilter)))
        .sort();

      pane.innerHTML = `
        <div class="card" style="margin-bottom:16px">
          <div class="flex-between">
            <div>
              <h3 class="card-title">${icons.sliders(16)} Minecraft server.properties Editor</h3>
              <div class="muted" style="font-size:12.5px">
                ${res.exists ? "Editing live <code>/server.properties</code>" : "Creating initial <code>/server.properties</code>"}
                • Assigned Port: <code class="mono">${res.assigned_port}</code> (auto-locked)
                • Status: <strong>${esc(s.status)}</strong>
              </div>
            </div>
            <div class="flex-row">
              <button type="button" class="btn btn-sm" id="prop-toggle-raw">${showRaw ? "Visual Editor" : "Raw Text"}</button>
              <button type="button" class="btn btn-sm" id="prop-save-btn">Save Properties</button>
              <button type="button" class="btn btn-primary btn-sm" id="prop-save-restart-btn">${icons.refresh(13)} Save & Restart Server</button>
            </div>
          </div>

          ${
            isOffline
              ? `<div style="margin-top:12px;padding:10px 14px;border-radius:10px;border:1px solid rgba(52,211,153,0.45);background:rgba(52,211,153,0.1);font-size:12.5px">
                  <strong>Offline / Cracked Mode Enabled:</strong> <code>online-mode=false</code> &amp; <code>enforce-secure-profile=false</code>.
                  ${s.status === "running" ? "<strong>Click 'Save &amp; Restart Server'</strong> so Paper/Fabric reloads this setting." : "Start the server to apply."}
                </div>`
              : `<div style="margin-top:12px;padding:10px 14px;border-radius:10px;border:1px solid var(--border);background:var(--bg-input);font-size:12.5px" class="muted">
                  Want to allow cracked/offline clients? Set <strong>Online Mode</strong> to <code>false</code> below (we will also disable <code>enforce-secure-profile</code> automatically) and click <strong>Save &amp; Restart Server</strong>.
                </div>`
          }
        </div>

        ${
          showRaw
            ? `<div class="card">
                <div class="form-group">
                  <label class="form-label">Raw <code>/server.properties</code></label>
                  <textarea class="textarea" id="prop-raw-area" rows="22" spellcheck="false">${esc(
                    Object.entries(props)
                      .sort(([a], [b]) => a.localeCompare(b))
                      .map(([k, v]) => `${k}=${v}`)
                      .join("\n")
                  )}</textarea>
                </div>
              </div>`
            : `
          ${knownGroups
            .map(
              (grp, idx) => `
            <div class="card" style="margin-bottom:16px;--stagger:${idx}">
              <div class="card-header"><h3 class="card-title">${grp.icon} ${esc(grp.title)}</h3></div>
              <div class="grid-3">
                ${grp.fields.map(renderField).join("")}
              </div>
            </div>
          `
            )
            .join("")}

          <div class="card">
            <div class="card-header">
              <h3 class="card-title">${icons.file(15)} Additional Properties (${extraKeys.length})</h3>
              <div class="flex-row">
                <input class="input" id="prop-search-inp" value="${esc(searchFilter)}" placeholder="Filter properties..." style="width:180px;padding:6px 10px" />
                <button type="button" class="btn btn-sm" id="prop-add-key-btn">+ Add Key</button>
              </div>
            </div>
            <div class="grid-3">
              ${
                extraKeys.length
                  ? extraKeys
                      .map(
                        (k) => `
                    <div class="form-group">
                      <label class="form-label mono" style="font-size:12px">${esc(k)}</label>
                      <input class="input mono prop-input" data-prop-key="${esc(k)}" value="${esc(props[k] ?? "")}" />
                    </div>
                  `
                      )
                      .join("")
                  : `<div class="muted">No extra custom properties matching filter.</div>`
              }
            </div>
          </div>
        `
        }
      `;

      pane.querySelectorAll(".prop-input").forEach((inp) => {
        inp.onchange = () => {
          const k = inp.getAttribute("data-prop-key");
          props[k] = inp.value;
          if (k === "online-mode" && inp.value === "false") {
            props["enforce-secure-profile"] = "false";
            toast("Set online-mode=false & enforce-secure-profile=false");
            draw();
          } else if (k === "online-mode") {
            draw();
          }
        };
      });

      const searchEl = pane.querySelector("#prop-search-inp");
      if (searchEl) {
        searchEl.oninput = () => {
          searchFilter = searchEl.value.trim().toLowerCase();
          draw();
          const nf = pane.querySelector("#prop-search-inp");
          if (nf) {
            nf.focus();
            nf.setSelectionRange(nf.value.length, nf.value.length);
          }
        };
      }

      const addKeyBtn = pane.querySelector("#prop-add-key-btn");
      if (addKeyBtn) {
        addKeyBtn.onclick = async () => {
          const k = await showPrompt("Property key (e.g. accepts-transfers):", "", {
            title: "Add server.properties Key",
            confirmText: "Add Property",
          });
          if (!k) return;
          const clean = k.trim();
          if (clean) {
            if (!(clean in props)) props[clean] = "";
            draw();
          }
        };
      }

      const toggleRawBtn = pane.querySelector("#prop-toggle-raw");
      if (toggleRawBtn) {
        toggleRawBtn.onclick = () => {
          if (showRaw) {
            const rawArea = pane.querySelector("#prop-raw-area");
            if (rawArea) {
              for (const line of rawArea.value.split("\n")) {
                const t = line.trim();
                if (!t || t.startsWith("#") || !t.includes("=")) continue;
                const idx = t.indexOf("=");
                const kk = t.slice(0, idx).trim();
                if (kk) props[kk] = t.slice(idx + 1).trim();
              }
            }
          }
          showRaw = !showRaw;
          draw();
        };
      }

      const saveProps = async (restartAfter) => {
        try {
          const payload = { restart: Boolean(restartAfter) };
          if (showRaw) {
            const rawArea = pane.querySelector("#prop-raw-area");
            payload.raw_text = rawArea ? rawArea.value : "";
          } else {
            pane.querySelectorAll(".prop-input").forEach((inp) => {
              props[inp.getAttribute("data-prop-key")] = inp.value;
            });
            payload.properties = props;
          }
          const saveRes = await api(`/api/servers/${s.id}/properties`, {
            method: "PUT",
            body: payload,
          });
          Object.assign(props, saveRes.properties || {});
          if (saveRes.restarted) {
            s.status = "starting";
            toast("Properties saved & server restarting!");
            if (onRefreshShell) {
              onRefreshShell();
              await hydrateServerTab(onRefreshShell);
              return;
            }
          } else if (saveRes.needs_restart) {
            toast("Properties saved! Restart the server so changes take effect.");
          } else {
            toast("server.properties saved!");
          }
          if (pane.isConnected) draw();
        } catch (err) {
          toast(err.message, "err");
        }
      };

      const saveBtn = pane.querySelector("#prop-save-btn");
      if (saveBtn) saveBtn.onclick = () => saveProps(false);
      const saveRestartBtn = pane.querySelector("#prop-save-restart-btn");
      if (saveRestartBtn) saveRestartBtn.onclick = () => saveProps(true);
    };

    draw();
  } catch (err) {
    pane.innerHTML = `<div class="card muted">${esc(err.message)}</div>`;
  }
}

// ======================================================================
// Pro File Manager (Editor, Binary Upload/Download, Zip, Bulk Actions)
// ======================================================================
async function loadFilesPane(onRefreshShell) {
  const s = state.cache.currentServer;
  const pane = document.getElementById("files-pane");
  if (!pane) return;

  if (state.editingFile !== null) {
    try {
      const res = await api(
        `/api/servers/${s.id}/files/content?path=${encodeURIComponent(state.editingFile)}`
      );
      const lineCount = (res.content || "").split("\n").length;
      pane.innerHTML = `
        <div class="flex-between" style="margin-bottom:12px">
          <div class="flex-row">
            <span class="mono" style="font-weight:700">${icons.file(15)} ${esc(state.editingFile)}</span>
            <span class="muted" style="font-size:12px" id="ed-lines">${lineCount} lines</span>
          </div>
          <div class="flex-row">
            ${
              state.editingFile.endsWith("/server.properties") || state.editingFile === "server.properties"
                ? `<button class="btn btn-sm" id="open-visual-props-btn">${icons.sliders(13)} Visual Properties Editor</button>`
                : ""
            }
            <button class="btn btn-sm" id="file-back-btn">← Back</button>
            <button class="btn btn-primary btn-sm" id="file-save-btn">Save File (Ctrl+S)</button>
          </div>
        </div>
        <textarea class="textarea" id="file-editor-area" rows="20" spellcheck="false">${esc(res.content)}</textarea>
      `;
      const vpBtn = document.getElementById("open-visual-props-btn");
      if (vpBtn) {
        vpBtn.onclick = () => {
          state.serverTab = "properties";
          state.editingFile = null;
          if (onRefreshShell) onRefreshShell();
          hydrateServerTab(onRefreshShell);
        };
      }
      const ed = document.getElementById("file-editor-area");
      const saveNow = async () => {
        try {
          await api(`/api/servers/${s.id}/files/content`, {
            method: "PUT",
            body: { path: state.editingFile, content: ed.value },
          });
          toast("File saved");
        } catch (err) {
          toast(err.message, "err");
        }
      };
      document.getElementById("file-back-btn").onclick = () => {
        state.editingFile = null;
        loadFilesPane();
      };
      document.getElementById("file-save-btn").onclick = saveNow;
      ed.oninput = () => {
        document.getElementById("ed-lines").textContent = `${ed.value.split("\n").length} lines`;
      };
      ed.onkeydown = (e) => {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
          e.preventDefault();
          saveNow();
        } else if (e.key === "Tab") {
          e.preventDefault();
          const start = ed.selectionStart;
          const end = ed.selectionEnd;
          ed.value = ed.value.substring(0, start) + "  " + ed.value.substring(end);
          ed.selectionStart = ed.selectionEnd = start + 2;
        }
      };
    } catch (err) {
      pane.innerHTML = `<div class="muted">${esc(err.message)}</div><button class="btn btn-sm mt-2" id="file-back-btn">← Back</button>`;
      document.getElementById("file-back-btn").onclick = () => {
        state.editingFile = null;
        loadFilesPane();
      };
    }
    return;
  }

  try {
    const res = await api(`/api/servers/${s.id}/files?path=${encodeURIComponent(state.filePath)}`);
    const allEntries = res.entries || [];
    const fq = state.fileSearch.trim().toLowerCase();
    const entries = fq ? allEntries.filter((e) => e.name.toLowerCase().includes(fq)) : allEntries;
    const segments = state.filePath.split("/").filter(Boolean);

    pane.innerHTML = `
      <div class="flex-between" style="margin-bottom:12px">
        <div class="flex-row mono" style="font-size:13px">
          <a href="#" class="bc-link" data-bc="/">/root</a>
          ${segments
            .map((seg, idx) => {
              const target = "/" + segments.slice(0, idx + 1).join("/");
              return `<span>/</span><a href="#" class="bc-link" data-bc="${esc(target)}">${esc(seg)}</a>`;
            })
            .join("")}
        </div>
        <div class="flex-row">
          <input class="input" id="file-search-inp" value="${esc(state.fileSearch)}" placeholder="Filter files..." style="width:170px;padding:6px 10px" />
          <input type="file" id="file-upload-inp" multiple style="display:none" />
          <button class="btn btn-sm" id="file-upload-btn">${icons.upload(13)} Upload</button>
          <button class="btn btn-sm" id="new-folder-btn">+ Folder</button>
          <button class="btn btn-primary btn-sm" id="new-file-btn">+ File</button>
        </div>
      </div>

      ${
        state.selectedFiles.size > 0
          ? `<div class="flex-between" style="padding:8px 12px;background:rgba(var(--accent-rgb),0.12);border:1px solid rgba(var(--accent-rgb),0.3);border-radius:9px;margin-bottom:10px">
              <span><strong>${state.selectedFiles.size}</strong> selected</span>
              <div class="flex-row">
                <button class="btn btn-sm" id="bulk-zip-btn">${icons.archive(13)} Archive .zip</button>
                <button class="btn btn-danger btn-sm" id="bulk-del-btn">${icons.trash(13)} Delete Selected</button>
              </div>
            </div>`
          : ""
      }

      <div class="dropzone" id="file-dropzone">
        Drop any files (.jar, .zip, .yml, .py, .js) here to upload into <span class="mono">${esc(state.filePath)}</span>
      </div>

      <div class="table-wrap">
        <table>
          <thead><tr><th style="width:32px"><input type="checkbox" id="file-chk-all" /></th><th>Name</th><th>Size</th><th>Modified</th><th>Actions</th></tr></thead>
          <tbody>
            ${
              entries.length
                ? entries
                    .map((entry, i) => {
                      const nextPath = (state.filePath === "/" ? "" : state.filePath) + "/" + entry.name;
                      const isZip = !entry.is_dir && entry.name.toLowerCase().endsWith(".zip");
                      const checked = state.selectedFiles.has(nextPath) ? "checked" : "";
                      return `
                        <tr style="--stagger:${i}">
                          <td><input type="checkbox" class="file-chk" data-path="${esc(nextPath)}" ${checked} /></td>
                          <td>
                            <a href="#" class="file-open-link flex-row" data-path="${esc(nextPath)}" data-dir="${entry.is_dir ? "1" : "0"}">
                              ${entry.is_dir ? icons.folder(15) : icons.file(15)} <span class="mono">${esc(entry.name)}</span>
                            </a>
                          </td>
                          <td class="muted">${entry.is_dir ? "—" : fmtBytes(entry.size)}</td>
                          <td class="muted">${fmtTime(entry.modified_at)}</td>
                          <td class="flex-row">
                            ${!entry.is_dir ? `<button class="btn btn-sm file-dl-btn" data-path="${esc(nextPath)}" data-name="${esc(entry.name)}" title="Download">${icons.download(12)}</button>` : ""}
                            ${isZip ? `<button class="btn btn-sm file-unzip-btn" data-path="${esc(nextPath)}">Unzip</button>` : ""}
                            <button class="btn btn-sm file-ren-btn" data-path="${esc(nextPath)}">Rename</button>
                            <button class="btn btn-sm file-cp-btn" data-path="${esc(nextPath)}">Copy</button>
                            <button class="btn btn-danger btn-sm file-del-btn" data-path="${esc(nextPath)}">${icons.trash(12)}</button>
                          </td>
                        </tr>
                      `;
                    })
                    .join("")
                : `<tr><td colspan="5" class="muted">Directory is empty.</td></tr>`
            }
          </tbody>
        </table>
      </div>
    `;

    const uploadFiles = async (fileList) => {
      for (const file of fileList) {
        const buf = await file.arrayBuffer();
        const bytes = new Uint8Array(buf);
        let binary = "";
        for (let i = 0; i < bytes.byteLength; i++) binary += String.fromCharCode(bytes[i]);
        const b64 = btoa(binary);
        const dest = (state.filePath === "/" ? "" : state.filePath) + "/" + file.name;
        await api(`/api/servers/${s.id}/files/upload`, {
          method: "POST",
          body: { path: dest, content_b64: b64 },
        });
      }
      toast(`Uploaded ${fileList.length} file(s)`);
      loadFilesPane();
    };

    document.getElementById("file-upload-btn").onclick = () =>
      document.getElementById("file-upload-inp").click();
    document.getElementById("file-upload-inp").onchange = (e) => {
      if (e.target.files?.length) uploadFiles(e.target.files);
    };
    const dz = document.getElementById("file-dropzone");
    dz.ondragover = (e) => {
      e.preventDefault();
      dz.classList.add("dragover");
    };
    dz.ondragleave = () => dz.classList.remove("dragover");
    dz.ondrop = (e) => {
      e.preventDefault();
      dz.classList.remove("dragover");
      if (e.dataTransfer.files?.length) uploadFiles(e.dataTransfer.files);
    };

    document.querySelectorAll(".bc-link").forEach((el) => {
      el.onclick = (e) => {
        e.preventDefault();
        state.filePath = el.getAttribute("data-bc");
        state.selectedFiles.clear();
        loadFilesPane();
      };
    });
    document.getElementById("file-search-inp").oninput = (e) => {
      state.fileSearch = e.target.value;
      loadFilesPane();
      const inp = document.getElementById("file-search-inp");
      if (inp) {
        inp.focus();
        inp.setSelectionRange(inp.value.length, inp.value.length);
      }
    };
    document.getElementById("file-chk-all").onchange = (e) => {
      if (e.target.checked) entries.forEach((en) => state.selectedFiles.add((state.filePath === "/" ? "" : state.filePath) + "/" + en.name));
      else state.selectedFiles.clear();
      loadFilesPane();
    };
    document.querySelectorAll(".file-chk").forEach((c) => {
      c.onchange = () => {
        const p = c.getAttribute("data-path");
        if (c.checked) state.selectedFiles.add(p);
        else state.selectedFiles.delete(p);
        loadFilesPane();
      };
    });
    const bulkDel = document.getElementById("bulk-del-btn");
    if (bulkDel) {
      bulkDel.onclick = async () => {
        if (
          !(await showConfirm(`Delete ${state.selectedFiles.size} selected item(s)?`, {
            title: "Delete Selected Files",
            confirmText: "Delete",
          }))
        ) {
          return;
        }
        await api(`/api/servers/${s.id}/files/action`, {
          method: "POST",
          body: { action: "bulk_delete", paths: Array.from(state.selectedFiles) },
        });
        state.selectedFiles.clear();
        toast("Deleted selected items");
        loadFilesPane();
      };
    }
    const bulkZip = document.getElementById("bulk-zip-btn");
    if (bulkZip) {
      bulkZip.onclick = async () => {
        const dest = (state.filePath === "/" ? "" : state.filePath) + `/archive-${Date.now()}.zip`;
        await api(`/api/servers/${s.id}/files/action`, {
          method: "POST",
          body: { action: "compress", paths: Array.from(state.selectedFiles), archive_path: dest },
        });
        state.selectedFiles.clear();
        toast(`Compressed to ${dest}`);
        loadFilesPane();
      };
    }

    document.querySelectorAll(".file-open-link").forEach((el) => {
      el.onclick = (e) => {
        e.preventDefault();
        const p = el.getAttribute("data-path");
        if (el.getAttribute("data-dir") === "1") {
          state.filePath = p;
          state.selectedFiles.clear();
        } else {
          state.editingFile = p;
        }
        loadFilesPane();
      };
    });
    document.querySelectorAll(".file-dl-btn").forEach((btn) => {
      btn.onclick = async () => {
        const res = await api(
          `/api/servers/${s.id}/files/download?path=${encodeURIComponent(btn.getAttribute("data-path"))}`
        );
        const raw = atob(res.content_b64);
        const arr = new Uint8Array(raw.length);
        for (let i = 0; i < raw.length; i++) arr[i] = raw.charCodeAt(i);
        const blob = new Blob([arr]);
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = btn.getAttribute("data-name");
        a.click();
      };
    });
    document.querySelectorAll(".file-unzip-btn").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/servers/${s.id}/files/action`, {
          method: "POST",
          body: { action: "extract", path: btn.getAttribute("data-path"), dest_path: state.filePath },
        });
        toast("Archive extracted");
        loadFilesPane();
      };
    });
    document.querySelectorAll(".file-ren-btn").forEach((btn) => {
      btn.onclick = async () => {
        const oldP = btn.getAttribute("data-path");
        const np = await showPrompt("New path/name:", oldP, { title: "Rename / Move", confirmText: "Rename" });
        if (!np || np === oldP) return;
        await api(`/api/servers/${s.id}/files/action`, {
          method: "POST",
          body: { action: "rename", path: oldP, new_path: np },
        });
        loadFilesPane();
      };
    });
    document.querySelectorAll(".file-cp-btn").forEach((btn) => {
      btn.onclick = async () => {
        const oldP = btn.getAttribute("data-path");
        const np = await showPrompt("Copy destination path:", `${oldP}.copy`, {
          title: "Copy File",
          confirmText: "Copy",
        });
        if (!np) return;
        await api(`/api/servers/${s.id}/files/action`, {
          method: "POST",
          body: { action: "copy", path: oldP, new_path: np },
        });
        toast("Copied");
        loadFilesPane();
      };
    });
    document.querySelectorAll(".file-del-btn").forEach((btn) => {
      btn.onclick = async () => {
        const p = btn.getAttribute("data-path");
        if (!(await showConfirm(`Delete ${p}?`, { title: "Delete Item", confirmText: "Delete" }))) return;
        await api(`/api/servers/${s.id}/files/action`, {
          method: "POST",
          body: { action: "delete", path: p },
        });
        toast("Deleted");
        loadFilesPane();
      };
    });
    document.getElementById("new-folder-btn").onclick = async () => {
      const name = await showPrompt("New folder name:", "", {
        title: "Create Folder",
        confirmText: "Create Folder",
        placeholder: "plugins",
      });
      if (!name) return;
      const p = (state.filePath === "/" ? "" : state.filePath) + "/" + name.trim();
      await api(`/api/servers/${s.id}/files/action`, {
        method: "POST",
        body: { action: "mkdir", path: p },
      });
      loadFilesPane();
    };
    document.getElementById("new-file-btn").onclick = async () => {
      const name = await showPrompt("New file name (e.g. server.properties):", "", {
        title: "Create File",
        confirmText: "Create File",
        placeholder: "server.properties",
      });
      if (!name) return;
      const p = (state.filePath === "/" ? "" : state.filePath) + "/" + name.trim();
      await api(`/api/servers/${s.id}/files/content`, { method: "PUT", body: { path: p, content: "" } });
      state.editingFile = p;
      loadFilesPane();
    };
  } catch (err) {
    pane.innerHTML = `<div class="muted">${esc(err.message)}</div>`;
  }
}

// ======================================================================
// Databases Pane
// ======================================================================
async function loadDatabasesPane() {
  const s = state.cache.currentServer;
  const pane = document.getElementById("databases-pane");
  if (!pane) return;
  try {
    const res = await api(`/api/servers/${s.id}/databases`);
    const dbs = res.databases || [];
    pane.innerHTML = `
      <div class="card-header">
        <div>
          <h3 class="card-title">${icons.database(16)} Server Databases (Isolated SQLite)</h3>
          <div class="muted" style="font-size:12px">Create per-server databases, inspect tables, and run SQL queries directly from the panel.</div>
        </div>
        <button class="btn btn-primary btn-sm" id="new-db-btn">+ Create Database</button>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Name</th><th>Type</th><th>Created</th><th>Actions</th></tr></thead>
          <tbody>
            ${
              dbs.length
                ? dbs
                    .map(
                      (d, i) => `
                  <tr style="--stagger:${i}">
                    <td class="mono"><strong>${esc(d.name)}</strong></td>
                    <td><span class="role-badge role-client">${esc(d.db_type)}</span></td>
                    <td class="muted">${fmtTime(d.created_at)}</td>
                    <td class="flex-row">
                      <button class="btn btn-primary btn-sm db-sql-btn" data-id="${d.id}" data-name="${esc(d.name)}">SQL Console</button>
                      <button class="btn btn-danger btn-sm db-del-btn" data-id="${d.id}">Delete</button>
                    </td>
                  </tr>
                `
                    )
                    .join("")
                : `<tr><td colspan="4" class="muted">No databases created yet.</td></tr>`
            }
          </tbody>
        </table>
      </div>
    `;
    document.getElementById("new-db-btn").onclick = async () => {
      const name = await showPrompt("Database name (alphanumeric, _, -):", "app_data", {
        title: "Create Database",
        confirmText: "Create Database",
      });
      if (!name) return;
      try {
        await api(`/api/servers/${s.id}/databases`, { method: "POST", body: { name } });
        toast("Database created");
        loadDatabasesPane();
      } catch (err) {
        toast(err.message, "err");
      }
    };
    document.querySelectorAll(".db-del-btn").forEach((b) => {
      b.onclick = async () => {
        if (!(await showConfirm("Delete this database permanently?", { title: "Delete Database", confirmText: "Delete" }))) return;
        await api(`/api/servers/${s.id}/databases/${b.getAttribute("data-id")}`, { method: "DELETE" });
        loadDatabasesPane();
      };
    });
    document.querySelectorAll(".db-sql-btn").forEach((b) => {
      b.onclick = async () => {
        const did = b.getAttribute("data-id");
        const dname = b.getAttribute("data-name");
        const info = await api(`/api/servers/${s.id}/databases/${did}/inspect`, { method: "POST" });
        showModal(
          `SQL Console — ${dname}`,
          `
            <div class="muted" style="font-size:12px;margin-bottom:10px">
              Tables: <span class="mono">${esc((info.tables || []).join(", ") || "none")}</span> • Size: ${fmtBytes(info.size_bytes)}
            </div>
            <form id="db-q-form">
              <textarea class="textarea" id="db-sql-inp" rows="4" placeholder="CREATE TABLE IF NOT EXISTS players (id INTEGER PRIMARY KEY, name TEXT);"></textarea>
              <button class="btn btn-primary btn-sm mt-1" type="submit">Run SQL</button>
            </form>
            <div id="db-q-out" class="mt-2"></div>
          `,
          true
        );
        document.getElementById("db-q-form").onsubmit = async (e) => {
          e.preventDefault();
          const out = document.getElementById("db-q-out");
          try {
            const r = await api(`/api/servers/${s.id}/databases/${did}/query`, {
              method: "POST",
              body: { sql: document.getElementById("db-sql-inp").value },
            });
            if (r.columns?.length) {
              out.innerHTML = `<div class="table-wrap"><table><thead><tr>${r.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${r.rows.map((row) => `<tr>${row.map((cell) => `<td class="mono">${esc(cell)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
            } else {
              out.innerHTML = `<div class="status-pill status-online">Executed (rows affected: ${r.rowcount})</div>`;
            }
          } catch (err) {
            out.innerHTML = `<div class="status-pill status-offline">${esc(err.message)}</div>`;
          }
        };
      };
    });
  } catch (err) {
    pane.innerHTML = `<div class="muted">${esc(err.message)}</div>`;
  }
}

// ======================================================================
// Schedules, Backups, Domains & Subusers Panes
// ======================================================================
async function loadSchedulesPane() {
  const s = state.cache.currentServer;
  const pane = document.getElementById("schedules-pane");
  if (!pane) return;
  try {
    const res = await api(`/api/servers/${s.id}/schedules`);
    const items = res.schedules || [];
    pane.innerHTML = `
      <div class="card-header">
        <div>
          <h3 class="card-title">${icons.clock(16)} Automated Schedules</h3>
          <div class="muted" style="font-size:12px">Run recurring power actions or console commands automatically.</div>
        </div>
        <button class="btn btn-primary btn-sm" id="new-sched-btn">+ Create Schedule</button>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Name</th><th>Action</th><th>Interval</th><th>Last Run</th><th>State</th><th>Actions</th></tr></thead>
          <tbody>
            ${
              items.length
                ? items
                    .map(
                      (sc, i) => `
                  <tr style="--stagger:${i}">
                    <td><strong>${esc(sc.name)}</strong></td>
                    <td class="mono">${esc(sc.action)}${sc.payload ? `: ${esc(sc.payload)}` : ""}</td>
                    <td>Every ${sc.interval_minutes} min</td>
                    <td class="muted">${fmtTime(sc.last_run_at)}</td>
                    <td>${sc.enabled ? `<span class="status-pill status-online">Enabled</span>` : `<span class="status-pill status-offline">Paused</span>`}</td>
                    <td class="flex-row">
                      <button class="btn btn-success btn-sm sc-run-btn" data-id="${sc.id}">Run Now</button>
                      <button class="btn btn-sm sc-tog-btn" data-id="${sc.id}" data-en="${sc.enabled ? "1" : "0"}">${sc.enabled ? "Pause" : "Enable"}</button>
                      <button class="btn btn-danger btn-sm sc-del-btn" data-id="${sc.id}">Delete</button>
                    </td>
                  </tr>
                `
                    )
                    .join("")
                : `<tr><td colspan="6" class="muted">No schedules created yet.</td></tr>`
            }
          </tbody>
        </table>
      </div>
    `;
    document.getElementById("new-sched-btn").onclick = () => {
      showModal(
        "Create Automated Schedule",
        `
          <form id="sched-form">
            <div class="form-group">
              <label class="form-label">Schedule Name</label>
              <input class="input" id="sc-name" required placeholder="Auto-Restart Every 6 Hours" />
            </div>
            <div class="grid-2">
              <div class="form-group">
                <label class="form-label">Action</label>
                <select class="select" id="sc-action">
                  <option value="restart">Restart Server</option>
                  <option value="start">Start Server</option>
                  <option value="stop">Stop Server</option>
                  <option value="command">Send Console Command</option>
                </select>
              </div>
              <div class="form-group">
                <label class="form-label">Interval (Minutes)</label>
                <input class="input" type="number" id="sc-int" value="360" min="1" required />
              </div>
            </div>
            <div class="form-group">
              <label class="form-label">Console Command (if action = command)</label>
              <input class="input mono" id="sc-payload" placeholder="say Scheduled restart complete" />
            </div>
            <button class="btn btn-primary" type="submit">Create Schedule</button>
          </form>
        `
      );
      document.getElementById("sched-form").onsubmit = async (e) => {
        e.preventDefault();
        await api(`/api/servers/${s.id}/schedules`, {
          method: "POST",
          body: {
            name: document.getElementById("sc-name").value,
            action: document.getElementById("sc-action").value,
            interval_minutes: Number(document.getElementById("sc-int").value),
            payload: document.getElementById("sc-payload").value,
          },
        });
        toast("Schedule created");
        closeModal();
        loadSchedulesPane();
      };
    };
    document.querySelectorAll(".sc-run-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/servers/${s.id}/schedules/${b.getAttribute("data-id")}/run`, { method: "POST" });
        toast("Schedule executed!");
        loadSchedulesPane();
      };
    });
    document.querySelectorAll(".sc-tog-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/servers/${s.id}/schedules/${b.getAttribute("data-id")}`, {
          method: "PUT",
          body: { enabled: b.getAttribute("data-en") !== "1" },
        });
        loadSchedulesPane();
      };
    });
    document.querySelectorAll(".sc-del-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/servers/${s.id}/schedules/${b.getAttribute("data-id")}`, { method: "DELETE" });
        loadSchedulesPane();
      };
    });
  } catch (err) {
    pane.innerHTML = `<div class="muted">${esc(err.message)}</div>`;
  }
}

async function loadBackupsPane() {
  const s = state.cache.currentServer;
  const pane = document.getElementById("backups-pane");
  if (!pane) return;
  try {
    const res = await api(`/api/servers/${s.id}/backups`);
    const items = res.backups || [];
    pane.innerHTML = `
      <div class="card-header">
        <div>
          <h3 class="card-title">${icons.archive(16)} Volume Backups (.zip Snapshots)</h3>
          <div class="muted" style="font-size:12px">Create, lock, download, or restore compressed volume archives.</div>
        </div>
        <button class="btn btn-primary btn-sm" id="create-bkp-btn">+ Create Backup</button>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Name</th><th>Size</th><th>Status</th><th>Created</th><th>Actions</th></tr></thead>
          <tbody>
            ${
              items.length
                ? items
                    .map(
                      (b, i) => `
                  <tr style="--stagger:${i}">
                    <td><strong>${b.locked ? "🔒 " : ""}${esc(b.name)}</strong><div class="mono muted" style="font-size:11px">${esc(b.uuid.slice(0, 12))}</div></td>
                    <td class="mono">${fmtBytes(b.size_bytes)}</td>
                    <td>${statusPill(b.status)}</td>
                    <td class="muted">${fmtTime(b.created_at)}</td>
                    <td class="flex-row">
                      <button class="btn btn-sm bkp-dl-btn" data-id="${b.id}" data-name="${esc(b.name)}">${icons.download(12)} Download</button>
                      <button class="btn btn-sm bkp-lock-btn" data-id="${b.id}" data-lock="${b.locked ? "1" : "0"}">${icons.lock(12)} ${b.locked ? "Unlock" : "Lock"}</button>
                      <button class="btn btn-warning btn-sm bkp-rest-btn" data-id="${b.id}">↺ Restore</button>
                      <button class="btn btn-danger btn-sm bkp-del-btn" data-id="${b.id}" ${b.locked ? "disabled" : ""}>${icons.trash(12)}</button>
                    </td>
                  </tr>
                `
                    )
                    .join("")
                : `<tr><td colspan="5" class="muted">No backups created yet.</td></tr>`
            }
          </tbody>
        </table>
      </div>
    `;
    document.getElementById("create-bkp-btn").onclick = async () => {
      const name = await showPrompt("Backup label:", `Snapshot ${new Date().toLocaleTimeString()}`, {
        title: "Create Backup",
        confirmText: "Create Backup",
      });
      if (!name) return;
      await api(`/api/servers/${s.id}/backups`, { method: "POST", body: { name } });
      toast("Backup snapshot created!");
      loadBackupsPane();
    };
    document.querySelectorAll(".bkp-dl-btn").forEach((b) => {
      b.onclick = async () => {
        const r = await api(`/api/servers/${s.id}/backups/${b.getAttribute("data-id")}/download`);
        const raw = atob(r.content_b64);
        const arr = new Uint8Array(raw.length);
        for (let i = 0; i < raw.length; i++) arr[i] = raw.charCodeAt(i);
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([arr], { type: "application/zip" }));
        a.download = `${b.getAttribute("data-name").replace(/[^a-zA-Z0-9_-]/g, "_")}.zip`;
        a.click();
      };
    });
    document.querySelectorAll(".bkp-lock-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/servers/${s.id}/backups/${b.getAttribute("data-id")}/lock`, {
          method: "POST",
          body: { locked: b.getAttribute("data-lock") !== "1" },
        });
        loadBackupsPane();
      };
    });
    document.querySelectorAll(".bkp-rest-btn").forEach((b) => {
      b.onclick = async () => {
        if (
          !(await showConfirm("Restoring will stop the server and overwrite its current files. Continue?", {
            title: "Restore Backup",
            confirmText: "Restore",
          }))
        ) {
          return;
        }
        await api(`/api/servers/${s.id}/backups/${b.getAttribute("data-id")}/restore`, { method: "POST" });
        toast("Backup restored!");
      };
    });
    document.querySelectorAll(".bkp-del-btn").forEach((b) => {
      b.onclick = async () => {
        try {
          await api(`/api/servers/${s.id}/backups/${b.getAttribute("data-id")}`, { method: "DELETE" });
          toast("Backup deleted");
          loadBackupsPane();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });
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
      <div class="card" style="margin-bottom:16px">
        <div class="card-header"><h3 class="card-title">${icons.server(16)} Assigned Port Allocations</h3></div>
        <div class="flex-row">
          ${(s.allocations || [])
            .map(
              (a, i) => `
            <div style="background:var(--bg-input);border:1px solid var(--border);padding:8px 12px;border-radius:9px" class="mono">
              ${esc(s.node_fqdn)}:${a.port} ${i === 0 ? `<span class="role-badge role-client">Primary</span>` : ""}
            </div>
          `
            )
            .join("")}
        </div>
      </div>

      <div class="grid-2" style="margin-bottom:16px">
        <div class="card">
          <div class="card-header"><h3 class="card-title">${icons.globe(16)} Link Custom Domain</h3></div>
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
          <div class="card-header"><h3 class="card-title">${icons.link(16)} Claim Free Subdomain</h3></div>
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
            <div style="border:1px solid var(--border);border-radius:10px;padding:14px;margin-bottom:12px;background:var(--bg-input)">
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
                Target: <span class="mono">${esc(s.public_hostname || s.node_fqdn)} (port ${d.target_port})</span> — ${esc(d.dns_detail)}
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
    };
    const sdForm = document.getElementById("subdomain-form");
    if (sdForm) {
      sdForm.onsubmit = async (e) => {
        e.preventDefault();
        await api(`/api/servers/${s.id}/domains`, {
          method: "POST",
          body: {
            subdomain: document.getElementById("sd-label").value,
            base_domain_id: Number(document.getElementById("sd-base").value),
            link_type: document.getElementById("sd-type").value,
            target_port: Number(document.getElementById("sd-port").value),
          },
        });
        toast("Subdomain claimed!");
        loadDomainsPane();
      };
    }
    document.querySelectorAll(".dom-verify-btn").forEach((btn) => {
      btn.onclick = async () => {
        const r = await api(`/api/servers/${s.id}/domains/${btn.getAttribute("data-id")}/verify`, { method: "POST" });
        toast(r.dns.verified ? "DNS verified!" : `DNS status: ${r.dns.dns_status}`, r.dns.verified ? "ok" : "err");
        loadDomainsPane();
      };
    });
    document.querySelectorAll(".dom-del-btn").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/servers/${s.id}/domains/${btn.getAttribute("data-id")}`, { method: "DELETE" });
        toast("Domain unlinked");
        loadDomainsPane();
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
  const permOpts = ["console", "power", "files", "databases", "schedules", "backups", "startup", "domains", "settings", "activity"];
  try {
    const res = await api(`/api/servers/${s.id}/subusers`);
    const subs = res.subusers || [];
    pane.innerHTML = `
      <div class="card-header"><h3 class="card-title">${icons.users(16)} Subusers & Permissions</h3></div>
      <form id="subuser-form" style="margin-bottom:16px;padding:14px;background:var(--bg-input);border:1px solid var(--border);border-radius:10px">
        <div class="flex-row" style="margin-bottom:10px">
          <input class="input" id="sub-ident" required placeholder="Username or email of client account" style="max-width:340px" />
          <button class="btn btn-primary" type="submit">Add Subuser</button>
        </div>
        <div class="flex-row" style="font-size:12px">
          ${permOpts
            .map(
              (p) => `<label class="flex-row" style="gap:4px;cursor:pointer"><input type="checkbox" class="sub-perm-chk" value="${p}" ${["console", "power", "files"].includes(p) ? "checked" : ""} /> <span>${p}</span></label>`
            )
            .join("")}
        </div>
      </form>
      <div class="table-wrap">
        <table>
          <thead><tr><th>User</th><th>Email</th><th>Permissions</th><th>Actions</th></tr></thead>
          <tbody>
            ${
              subs.length
                ? subs
                    .map(
                      (sub, i) => `
                  <tr style="--stagger:${i}">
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
      const selectedPerms = Array.from(document.querySelectorAll(".sub-perm-chk:checked")).map((c) => c.value);
      try {
        await api(`/api/servers/${s.id}/subusers`, {
          method: "POST",
          body: { identifier: document.getElementById("sub-ident").value, permissions: selectedPerms },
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

function bindServerEvents(onRefreshShell) {
  const s = state.cache.currentServer;
  if (!s) return;

  const heroCopy = document.getElementById("hero-copy-addr");
  if (heroCopy) {
    heroCopy.onclick = () => {
      const addr = s.display_address || (s.primary_allocation ? `${s.node_fqdn}:${s.primary_allocation.port}` : s.node_fqdn);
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

  document.querySelectorAll("[data-srv-tab]").forEach((btn) => {
    btn.onclick = () => {
      state.serverTab = btn.getAttribute("data-srv-tab");
      if (state.serverTab !== "console") closeConsoleStream();
      if (onRefreshShell) onRefreshShell();
      hydrateServerTab(onRefreshShell);
    };
  });

  if (state.serverTab === "console") {
    const fInp = document.getElementById("console-filter-inp");
    if (fInp) {
      fInp.oninput = (e) => {
        state.consoleFilter = e.target.value;
        redrawFilteredTerminal();
      };
    }
    const pBtn = document.getElementById("console-pause-btn");
    if (pBtn) {
      pBtn.onclick = () => {
        state.consolePaused = !state.consolePaused;
        pBtn.textContent = state.consolePaused ? "Resume Scroll" : "Pause Scroll";
      };
    }
    const dlBtn = document.getElementById("console-dl-btn");
    if (dlBtn) {
      dlBtn.onclick = () => {
        const text = state.consoleLines.map((l) => `[${new Date((l.ts || 0) * 1000).toISOString()}] ${l.text}`).join("\n");
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
        a.download = `${s.name.replace(/[^a-zA-Z0-9_-]/g, "_")}-console.log`;
        a.click();
      };
    }
    const clrBtn = document.getElementById("console-clr-btn");
    if (clrBtn) {
      clrBtn.onclick = () => {
        state.consoleLines = [];
        const out = document.getElementById("terminal-output");
        if (out) out.innerHTML = "";
      };
    }
    const modShortcut = document.getElementById("open-modrinth-shortcut");
    if (modShortcut) {
      modShortcut.onclick = () => {
        state.serverTab = "modrinth";
        closeConsoleStream();
        if (onRefreshShell) onRefreshShell();
        hydrateServerTab(onRefreshShell);
      };
    }
    document.querySelectorAll(".quick-cmd-btn").forEach((btn) => {
      btn.onclick = async () => {
        try {
          await api(`/api/servers/${s.id}/command`, { method: "POST", body: { command: btn.getAttribute("data-cmd") } });
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });
    const cmdForm = document.getElementById("console-cmd-form");
    const cmdInp = document.getElementById("console-cmd-input");
    if (cmdForm && cmdInp) {
      cmdInp.onkeydown = (e) => {
        if (e.key === "ArrowUp") {
          e.preventDefault();
          if (state.cmdHistory.length) {
            state.cmdHistoryIdx = Math.min(state.cmdHistory.length - 1, state.cmdHistoryIdx + 1);
            cmdInp.value = state.cmdHistory[state.cmdHistoryIdx];
          }
        } else if (e.key === "ArrowDown") {
          e.preventDefault();
          if (state.cmdHistoryIdx > 0) {
            state.cmdHistoryIdx -= 1;
            cmdInp.value = state.cmdHistory[state.cmdHistoryIdx];
          } else {
            state.cmdHistoryIdx = -1;
            cmdInp.value = "";
          }
        }
      };
      cmdForm.onsubmit = async (e) => {
        e.preventDefault();
        const cmd = cmdInp.value;
        if (!cmd.trim()) return;
        state.cmdHistory.unshift(cmd);
        state.cmdHistoryIdx = -1;
        cmdInp.value = "";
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
        const demoCode = `import http.server, os, sys, threading\n\nport = int(os.environ.get("SERVER_PORT", "8090"))\nprint(f"[Rainy Clouds App] Booting on port {port}...", flush=True)\n\nclass Handler(http.server.BaseHTTPRequestHandler):\n    def do_GET(self):\n        body = b"Hello from Rainy Clouds!\\n"\n        self.send_response(200)\n        self.send_header("Content-Type", "text/plain")\n        self.send_header("Content-Length", str(len(body)))\n        self.end_headers()\n        self.wfile.write(body)\n\nhttpd = http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler)\nthreading.Thread(target=httpd.serve_forever, daemon=True).start()\nprint(f"HTTP listener active at http://127.0.0.1:{port}", flush=True)\n\nfor line in sys.stdin:\n    cmd = line.strip()\n    print(f"Executed console command: {cmd}", flush=True)\n    if cmd in ("stop", "quit", "exit"):\n        break\n`;
        await api(`/api/servers/${s.id}/files/content`, {
          method: "PUT",
          body: { path: "/main.py", content: demoCode },
        });
        toast("Starter main.py created! Click Start to boot it.");
      };
    }
  }

  if (state.serverTab === "startup") {
    const fixBtn = document.getElementById("fix-java-btn");
    if (fixBtn) fixBtn.onclick = () => runJavaFix(s.id);
    const form = document.getElementById("startup-form");
    if (form) {
      form.onsubmit = async (e) => {
        e.preventDefault();
        const env = {};
        document.querySelectorAll(".env-var-input").forEach((inp) => {
          env[inp.getAttribute("data-env")] = inp.value;
        });
        const res = await api(`/api/servers/${s.id}/startup`, {
          method: "PUT",
          body: { startup_command: document.getElementById("startup-cmd").value, env },
        });
        state.cache.currentServer = res.server;
        toast("Startup configuration saved");
        if (onRefreshShell) onRefreshShell();
      };
    }
  }

  if (state.serverTab === "settings") {
    const sf = document.getElementById("srv-settings-form");
    if (sf) {
      sf.onsubmit = async (e) => {
        e.preventDefault();
        try {
          const res = await api(`/api/servers/${s.id}/settings`, {
            method: "PUT",
            body: {
              name: document.getElementById("ss-name").value,
              subdomain: document.getElementById("ss-subdomain").value,
              custom_address: document.getElementById("ss-custom-addr").value.trim(),
              external_port: Number(document.getElementById("ss-ext-port").value || 0),
              description: document.getElementById("ss-desc").value,
            },
          });
          state.cache.currentServer = res.server;
          if (res.dns_sync?.synced) {
            toast(`Saved! Cloudflare SRV synced → ${res.dns_sync.fqdn}`);
          } else if (res.dns_sync?.configured && !res.dns_sync?.synced) {
            toast(`Details saved, but SRV sync failed: ${res.dns_sync.detail}`, "err");
          } else {
            toast("Server details & address updated");
          }
          if (onRefreshShell) onRefreshShell();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    }
    const cu = document.getElementById("copy-srv-uuid");
    if (cu) cu.onclick = () => copyText(s.uuid);
    const wb = document.getElementById("wipe-srv-btn");
    if (wb) {
      wb.onclick = async () => {
        if (
          !(await showConfirm("Wipe ALL files inside this server's volume? This cannot be undone.", {
            title: "Wipe Server Volume",
            confirmText: "Wipe Volume",
          }))
        ) {
          return;
        }
        await api(`/api/servers/${s.id}/wipe`, { method: "POST" });
        toast("Server volume wiped cleanly");
      };
    }
  }
}
