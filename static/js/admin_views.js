/** Rainy Clouds — Administration Views (Overview, Nodes & Java Fix, Servers, Users, Domains, Eggs, Settings, Audit). */

import { api, copyText, esc, fmtMb, fmtTime, svgGauge, toast } from "/js/api.js";
import { icons } from "/js/icons.js";
import { applyGlobalTheme, closeModal, openThemeModal, showConfirm, showModal, state, statusPill } from "/js/nebula.js";

export function renderAdminOverview() {
  const ov = state.cache.overview;
  if (!ov) return `<div class="card">Loading overview...</div>`;
  const st = ov.stats;
  const sec = ov.security || {};
  const memPct = st.total_memory_mb ? Math.min(100, Math.round((st.allocated_memory_mb / st.total_memory_mb) * 100)) : 0;
  const diskPct = st.total_disk_mb ? Math.min(100, Math.round((st.allocated_disk_mb / st.total_disk_mb) * 100)) : 0;
  const rootNodes = sec.nodes_running_as_root || [];
  const hasRootRisk = sec.panel_is_root || rootNodes.length > 0;

  return `
    ${
      hasRootRisk
        ? `<div class="card" style="margin-bottom:16px;border-color:rgba(244,63,94,0.55);background:rgba(244,63,94,0.1)">
            <div class="flex-between">
              <div>
                <strong>${icons.shield(15)} Security Notice: Running with Root Privileges</strong>
                <div class="muted" style="font-size:12.5px;margin-top:4px">
                  Panel user: <code class="mono">${esc(sec.panel_user || "root")}</code>
                  ${rootNodes.length ? ` • Root nodes: <code class="mono">${esc(rootNodes.join(", "))}</code>` : ""}.
                  Run <code class="mono">sudo bash scripts/harden_nonroot.sh</code> on your VPS to isolate under unprivileged user <code class="mono">rainyclouds</code>.
                </div>
              </div>
              <button class="btn btn-sm" id="copy-harden-cmd">Copy Fix Command</button>
            </div>
          </div>`
        : `<div class="card" style="margin-bottom:16px;padding:11px 16px;border-color:rgba(52,211,153,0.4);background:rgba(52,211,153,0.08)">
            <div class="flex-between" style="font-size:12.5px">
              <span>${icons.shield(14)} <strong>Non-Root Isolation Active</strong> — Panel running as unprivileged user <code class="mono">${esc(sec.panel_user || "non-root")}</code></span>
              <span class="status-pill status-verified">Hardened</span>
            </div>
          </div>`
    }
    <div class="grid-4">
      <div class="card" style="--stagger:0">
        <div class="kpi-label">Nodes Online</div>
        <div class="kpi-val">${st.nodes_online} / ${st.nodes_total}</div>
        <div class="kpi-sub">Linked daemon hosts</div>
      </div>
      <div class="card" style="--stagger:1">
        <div class="kpi-label">Running Servers</div>
        <div class="kpi-val">${st.servers_running} / ${st.servers_total}</div>
        <div class="kpi-sub">${st.allocations_used} / ${st.allocations_total} ports assigned</div>
      </div>
      <div class="card" style="--stagger:2">
        <div class="kpi-label">Accounts</div>
        <div class="kpi-val">${st.users}</div>
        <div class="kpi-sub">${st.clients} clients • ${st.admins} admins</div>
      </div>
      <div class="card" style="--stagger:3">
        <div class="kpi-label">Linked Domains</div>
        <div class="kpi-val">${st.domains_total}</div>
        <div class="kpi-sub">Custom & subdomains</div>
      </div>
    </div>

    <div class="grid-2 mt-3">
      <div class="card" style="--stagger:4">
        <h3 class="card-title">${icons.cpu(16)} Cluster Capacity</h3>
        <div class="grid-2 mt-2">
          <div class="gauge-wrap">
            ${svgGauge(memPct, 64)}
            <div>
              <div class="kpi-label">Memory</div>
              <strong>${fmtMb(st.allocated_memory_mb)}</strong>
              <div class="kpi-sub">of ${fmtMb(st.total_memory_mb)}</div>
            </div>
          </div>
          <div class="gauge-wrap">
            ${svgGauge(diskPct, 64)}
            <div>
              <div class="kpi-label">Disk Storage</div>
              <strong>${fmtMb(st.allocated_disk_mb)}</strong>
              <div class="kpi-sub">of ${fmtMb(st.total_disk_mb)}</div>
            </div>
          </div>
        </div>
        <div class="mt-3">
          <div class="flex-between"><span>RAM Allocation</span><span class="mono">${memPct}%</span></div>
          <div class="progress-bar"><div class="progress-fill" style="width:${memPct}%"></div></div>
        </div>
      </div>

      <div class="card" style="--stagger:5">
        <div class="card-header">
          <h3 class="card-title">${icons.link(16)} Node Health</h3>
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

    <div class="card mt-3" style="--stagger:6">
      <h3 class="card-title" style="margin-bottom:10px">${icons.activity(16)} Recent Cluster Activity</h3>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Event</th><th>User</th><th>Time</th></tr></thead>
          <tbody>
            ${(ov.recent_activity || [])
              .map(
                (a, i) =>
                  `<tr style="--stagger:${i}"><td class="mono">${esc(a.event)}</td><td>${esc(a.username || "system")}</td><td class="muted">${fmtTime(a.created_at)}</td></tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

export function renderAdminNodes() {
  const nodes = state.cache.nodes || [];
  return `
    <div class="flex-between" style="margin-bottom:16px">
      <div class="muted">Link local or remote machines running <code>node_agent.py</code> and manage Java/ports.</div>
      <button class="btn btn-primary" id="new-node-btn">${icons.plus(14)} Add & Link Node</button>
    </div>
    <div class="grid-2">
      ${nodes
        .map((n, idx) => {
          const tel = n.telemetry || {};
          const cpu = tel.cpu_percent !== undefined ? `${tel.cpu_percent}%` : "—";
          const ram = tel.memory_total_mb ? `${fmtMb(tel.memory_used_mb)} / ${fmtMb(tel.memory_total_mb)}` : `${fmtMb(n.memory_mb)} cap`;
          const java = tel.java;
          const javaMajor = Number(java?.major || 0);
          const javaLabel = java ? (java.installed ? `Java ${javaMajor || "?"}` : "Missing") : "Unknown";
          const javaColor = java?.installed && javaMajor >= 25 ? "var(--success)" : "var(--warning)";
          return `
            <div class="card" style="--stagger:${idx}">
              <div class="flex-between">
                <div>
                  <div style="font-size:16px;font-weight:700">${esc(n.name)}</div>
                  <div class="mono muted" style="font-size:12px">${esc(n.scheme)}://${esc(n.fqdn)}:${n.daemon_port}</div>
                </div>
                ${statusPill(n.status)}
              </div>
              <div class="grid-4 mt-2" style="font-size:12px;background:var(--bg-input);padding:10px;border-radius:10px;border:1px solid var(--border)">
                <div><div class="muted">CPU</div><strong>${esc(cpu)}</strong></div>
                <div><div class="muted">RAM</div><strong>${esc(ram)}</strong></div>
                <div><div class="muted">Ports</div><strong>${n.allocations_used}/${n.allocations_total}</strong></div>
                <div><div class="muted">Java</div><strong style="color:${javaColor}">${esc(javaLabel)}</strong></div>
              </div>
              <div class="muted mt-1" style="font-size:12px">
                OS: ${esc(tel.os || "Not linked yet")} • User: <span style="color:${tel.is_root ? "var(--danger)" : "var(--success)"}">${esc(tel.process_user || "—")}${tel.is_root ? " (ROOT!)" : ""}</span> • Servers: ${n.servers_count} • Last seen: ${fmtTime(n.last_seen_at)}
              </div>
              <div class="flex-row mt-2">
                <button class="btn btn-primary btn-sm node-link-btn" data-id="${n.id}">${icons.link(13)} Link / Token</button>
                <button class="btn btn-sm node-alloc-btn" data-id="${n.id}">${icons.sliders(13)} Allocations</button>
                <button class="btn btn-sm node-java-btn" data-id="${n.id}">${icons.zap(13)} Fix Java</button>
                <button class="btn btn-sm node-ping-btn" data-id="${n.id}">Ping</button>
                <button class="btn btn-danger btn-sm node-del-btn" data-id="${n.id}">${icons.trash(13)}</button>
              </div>
            </div>
          `;
        })
        .join("")}
    </div>
  `;
}

export function renderAdminServers() {
  const srvs = state.cache.servers || [];
  return `
    <div class="flex-between" style="margin-bottom:16px">
      <div class="muted">Provision and manage servers across all client accounts and nodes.</div>
      <button class="btn btn-primary" id="new-server-btn">${icons.plus(14)} Create Server</button>
    </div>
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Server</th><th>Owner</th><th>Address & Node</th><th>Egg</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>
            ${srvs
              .map((s, i) => {
                const addr = s.display_address || (s.primary_allocation ? `${s.node_fqdn}:${s.primary_allocation.port}` : s.node_fqdn);
                return `
                  <tr style="--stagger:${i}">
                    <td>
                      <a href="#" class="admin-open-srv" data-id="${s.id}"><strong>${esc(s.name)}</strong></a>
                      <div class="mono muted" style="font-size:11px">${esc(s.uuid.slice(0, 12))}</div>
                    </td>
                    <td>${esc(s.owner_username)}</td>
                    <td>
                      <div class="mono"><strong>${esc(addr)}</strong></div>
                      <div class="muted" style="font-size:11.5px">${esc(s.node_name)}</div>
                    </td>
                    <td>${esc(s.egg_name)}</td>
                    <td>${s.suspended ? `<span class="status-pill status-suspended">Suspended</span>` : statusPill(s.status)}</td>
                    <td class="flex-row">
                      <button class="btn btn-sm admin-open-srv" data-id="${s.id}">Console</button>
                      <button class="btn btn-sm srv-edit-btn" data-id="${s.id}">${icons.sliders(13)} Edit</button>
                      <button class="btn btn-warning btn-sm srv-susp-btn" data-id="${s.id}" data-susp="${s.suspended ? "1" : "0"}">${s.suspended ? "Unsuspend" : "Suspend"}</button>
                      <button class="btn btn-danger btn-sm srv-del-btn" data-id="${s.id}">${icons.trash(13)}</button>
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

export function renderAdminUsers() {
  const users = state.cache.users || [];
  return `
    <div class="flex-between" style="margin-bottom:16px">
      <div class="muted">Manage Client and Admin accounts, roles, suspension, and 2FA resets.</div>
      <button class="btn btn-primary" id="new-user-btn">${icons.plus(14)} Create Account</button>
    </div>
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>ID</th><th>Username</th><th>Email</th><th>Role</th><th>2FA</th><th>Servers</th><th>State</th><th>Actions</th></tr></thead>
          <tbody>
            ${users
              .map(
                (u, i) => `
              <tr style="--stagger:${i}">
                <td class="mono">#${u.id}</td>
                <td><strong>${esc(u.username)}</strong></td>
                <td class="muted">${esc(u.email)}</td>
                <td><span class="role-badge role-${esc(u.role)}">${esc(u.role)}</span></td>
                <td>${u.totp_enabled ? `<span class="status-pill status-online">2FA On</span>` : `<span class="muted">Off</span>`}</td>
                <td>${u.server_count}</td>
                <td>${u.suspended ? `<span class="status-pill status-suspended">Suspended</span>` : `<span class="status-pill status-online">Active</span>`}</td>
                <td class="flex-row">
                  <button class="btn btn-sm usr-role-btn" data-id="${u.id}" data-role="${u.role === "admin" ? "client" : "admin"}">
                    Make ${u.role === "admin" ? "Client" : "Admin"}
                  </button>
                  ${u.totp_enabled ? `<button class="btn btn-sm usr-2fa-btn" data-id="${u.id}">Reset 2FA</button>` : ""}
                  <button class="btn btn-warning btn-sm usr-susp-btn" data-id="${u.id}" data-susp="${u.suspended ? "1" : "0"}">
                    ${u.suspended ? "Unsuspend" : "Suspend"}
                  </button>
                  <button class="btn btn-danger btn-sm usr-del-btn" data-id="${u.id}">${icons.trash(13)}</button>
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

export function renderAdminDomains() {
  const { base_domains = [], domains = [] } = state.cache.adminDomains;
  return `
    <div class="grid-2">
      <div class="card" style="--stagger:0">
        <div class="card-header"><h3 class="card-title">${icons.globe(16)} Add Wildcard Base Domain</h3></div>
        <p class="muted" style="font-size:12.5px;margin-top:0">Clients can claim 1-click subdomains (e.g., <code>srv1.play.yourdomain.com</code>) under any base domain.</p>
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

      <div class="card" style="--stagger:1">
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
                <button class="btn btn-danger btn-sm bd-del-btn" data-id="${b.id}">${icons.trash(13)}</button>
              </div>
            `
                )
                .join("")
            : `<div class="muted">No base domains configured.</div>`
        }
      </div>
    </div>

    <div class="card mt-3" style="--stagger:2">
      <div class="card-header"><h3 class="card-title">All Linked Server Domains (${domains.length})</h3></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Domain</th><th>Server</th><th>Owner</th><th>Target</th><th>DNS Status</th><th>Actions</th></tr></thead>
          <tbody>
            ${
              domains.length
                ? domains
                    .map(
                      (d, i) => `
                  <tr style="--stagger:${i}">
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

export function renderAdminEggs() {
  const eggs = state.cache.eggs || [];
  return `
    <div class="flex-between" style="margin-bottom:16px">
      <div class="muted">Eggs define startup templates and environment variables (Paper & Fabric default to MC 26.3).</div>
      <button class="btn btn-primary" id="new-egg-btn">${icons.plus(14)} Create Egg</button>
    </div>
    <div class="grid-2">
      ${eggs
        .map(
          (e, idx) => `
        <div class="card" style="--stagger:${idx}">
          <div class="flex-between">
            <div>
              <div style="font-weight:700;font-size:15px">${esc(e.name)}</div>
              <div class="muted" style="font-size:12px">${esc(e.category)} • Default port ${e.default_port}</div>
            </div>
            <div class="flex-row">
              <button class="btn btn-sm egg-edit-btn" data-id="${e.id}">Edit</button>
              <button class="btn btn-danger btn-sm egg-del-btn" data-id="${e.id}">${icons.trash(13)}</button>
            </div>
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

export function renderAdminSettings() {
  const m = state.meta || {};
  return `
    <div class="card" style="max-width:740px">
      <div class="card-header">
        <h3 class="card-title">${icons.sliders(16)} Global Panel & Banner Settings</h3>
        <button class="btn btn-primary btn-sm" id="open-nebula-studio-btn">${icons.palette(14)} Theme Studio</button>
      </div>
      <form id="admin-settings-form">
        <div class="grid-2">
          <div class="form-group">
            <label class="form-label">Panel Brand Name</label>
            <input class="input" id="ps-name" value="${esc(m.panel_name || "Rainy Clouds")}" required />
          </div>
          <div class="form-group">
            <label class="form-label">Default Accent Theme</label>
            <select class="select" id="ps-theme">
              <option value="cyan" ${m.default_theme === "cyan" ? "selected" : ""}>Rainy Cyan</option>
              <option value="violet" ${m.default_theme === "violet" ? "selected" : ""}>Cosmic Violet</option>
              <option value="emerald" ${m.default_theme === "emerald" ? "selected" : ""}>Aurora Mint</option>
              <option value="rose" ${m.default_theme === "rose" ? "selected" : ""}>Crimson Eclipse</option>
              <option value="amber" ${m.default_theme === "amber" ? "selected" : ""}>Solar Amber</option>
            </select>
          </div>
        </div>

        <div class="grid-2">
          <div class="form-group">
            <label class="form-label">Global Announcement Banner (leave empty to hide)</label>
            <input class="input" id="ps-ann-text" value="${esc(m.announcement_text || "")}" placeholder="Scheduled maintenance tonight at 02:00 UTC" />
          </div>
          <div class="form-group">
            <label class="form-label">Banner Style</label>
            <select class="select" id="ps-ann-type">
              <option value="info" ${m.announcement_type === "info" ? "selected" : ""}>Info (Accent)</option>
              <option value="success" ${m.announcement_type === "success" ? "selected" : ""}>Success (Green)</option>
              <option value="warning" ${m.announcement_type === "warning" ? "selected" : ""}>Warning (Amber)</option>
              <option value="danger" ${m.announcement_type === "danger" ? "selected" : ""}>Alert (Red)</option>
            </select>
          </div>
        </div>

        <div class="form-group">
          <label class="flex-row" style="cursor:pointer">
            <input type="checkbox" id="ps-reg" ${m.allow_registration !== false ? "checked" : ""} />
            <span>Allow new clients to self-register on login screen</span>
          </label>
        </div>

        <hr style="border:none;border-top:1px solid var(--border);margin:18px 0" />
        <div class="flex-between" style="margin-bottom:10px">
          <h4 style="margin:0">${icons.globe(15)} Public Domain, IP Masking & Cloudflare SRV Sync</h4>
          <button type="button" class="btn btn-sm" id="cf-sync-all-btn">${icons.refresh(13)} Sync All Server SRV</button>
        </div>
        <p class="muted" style="font-size:12px;margin-top:0">
          Assigns <code>&lt;servername&gt;.${esc(m.public_domain || "rainyclouds.sryze.cc")}</code> to every server, hides raw VPS IPs from clients, and auto-creates Cloudflare <code>_minecraft._tcp</code> SRV records so players join without typing a port.
        </p>

        <div class="grid-2">
          <div class="form-group">
            <label class="form-label">Public Connect Domain</label>
            <input class="input mono" id="ps-pub-domain" value="${esc(m.public_domain || "rainyclouds.sryze.cc")}" placeholder="rainyclouds.sryze.cc" />
          </div>
          <div class="form-group">
            <label class="form-label">SRV Target Host (Grey-cloud A record)</label>
            <input class="input mono" id="ps-srv-target" value="${esc(m.public_srv_target || "")}" placeholder="play.rainyclouds.sryze.cc" />
          </div>
        </div>

        <div class="grid-2">
          <div class="form-group">
            <label class="form-label">Cloudflare Zone ID (optional)</label>
            <input class="input mono" id="ps-cf-zone" value="${esc(m.cf_zone_id || "")}" placeholder="32-char Cloudflare Zone ID" />
          </div>
          <div class="form-group">
            <label class="form-label">Cloudflare API Token (Zone → DNS → Edit)</label>
            <input class="input mono" type="password" id="ps-cf-token" value="" placeholder="${m.cf_api_token_set ? "•••••• (saved — leave blank to keep)" : "Paste API token"}" />
          </div>
        </div>

        <div class="form-group">
          <label class="flex-row" style="cursor:pointer">
            <input type="checkbox" id="ps-mask-ip" ${m.mask_node_ip !== false && m.mask_node_ip !== "0" ? "checked" : ""} />
            <span>Hide node/VPS IPs from client accounts and server API responses</span>
          </label>
        </div>

        <button class="btn btn-primary" type="submit">Save Panel Settings</button>
      </form>
    </div>
  `;
}

export function renderAdminActivity() {
  const logs = state.cache.activity || [];
  return `
    <div class="card">
      <div class="table-wrap">
        <table>
          <thead><tr><th>Event</th><th>User</th><th>IP</th><th>Details</th><th>Time</th></tr></thead>
          <tbody>
            ${logs
              .map(
                (a, i) => `
              <tr style="--stagger:${i}">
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

export function bindAdminEvents(navigateFn, loadRouteFn, onRefreshShell) {
  if (state.route === "admin-overview") {
    const goN = document.getElementById("ov-go-nodes");
    if (goN) goN.onclick = () => navigateFn("admin-nodes");
    const cpHarden = document.getElementById("copy-harden-cmd");
    if (cpHarden) cpHarden.onclick = () => copyText("sudo bash scripts/harden_nonroot.sh", "Hardening command copied");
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
        openNodeLinkModal(res.node, res.link, loadRouteFn);
        loadRouteFn();
      };
    };

    document.querySelectorAll(".node-link-btn").forEach((b) => {
      b.onclick = async () => {
        const res = await api(`/api/admin/nodes/${b.getAttribute("data-id")}/link-info`);
        openNodeLinkModal(res.node, res.link, loadRouteFn);
      };
    });
    document.querySelectorAll(".node-alloc-btn").forEach((b) => {
      b.onclick = () => openAllocationsModal(b.getAttribute("data-id"), loadRouteFn);
    });
    document.querySelectorAll(".node-java-btn").forEach((b) => {
      b.onclick = async () => {
        const nid = b.getAttribute("data-id");
        toast("Checking & installing Java on node...");
        try {
          const res = await api(`/api/admin/nodes/${nid}/java/install`, { method: "POST" });
          if (res.ok && res.java?.installed) toast(`Java ready: ${res.java.version}`);
          else showModal("Java Fix Output", `<pre class="code-block">${esc(res.output)}</pre>`);
          loadRouteFn();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });
    document.querySelectorAll(".node-ping-btn").forEach((b) => {
      b.onclick = async () => {
        try {
          await api(`/api/admin/nodes/${b.getAttribute("data-id")}/ping`, { method: "POST" });
          toast("Node is online and reachable!");
          loadRouteFn();
        } catch (err) {
          toast(err.message, "err");
          loadRouteFn();
        }
      };
    });
    document.querySelectorAll(".node-del-btn").forEach((b) => {
      b.onclick = async () => {
        if (!(await showConfirm("Delete this node?", { title: "Delete Node", confirmText: "Delete Node" }))) return;
        try {
          await api(`/api/admin/nodes/${b.getAttribute("data-id")}`, { method: "DELETE" });
          toast("Node deleted");
          loadRouteFn();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });
  }

  if (state.route === "admin-servers") {
    document.getElementById("new-server-btn").onclick = () => openCreateServerModal(loadRouteFn);
    document.querySelectorAll(".admin-open-srv").forEach((el) => {
      el.onclick = (e) => {
        e.preventDefault();
        navigateFn("server-detail", { serverId: el.getAttribute("data-id") });
      };
    });
    document.querySelectorAll(".srv-edit-btn").forEach((b) => {
      b.onclick = () => openEditServerModal(Number(b.getAttribute("data-id")), loadRouteFn);
    });
    document.querySelectorAll(".srv-susp-btn").forEach((b) => {
      b.onclick = async () => {
        const isSusp = b.getAttribute("data-susp") === "1";
        await api(`/api/admin/servers/${b.getAttribute("data-id")}/suspend`, {
          method: "POST",
          body: { suspended: !isSusp },
        });
        toast(!isSusp ? "Server suspended" : "Server unsuspended");
        loadRouteFn();
      };
    });
    document.querySelectorAll(".srv-del-btn").forEach((b) => {
      b.onclick = async () => {
        if (!(await showConfirm("Permanently delete this server and its files?", { title: "Delete Server", confirmText: "Delete Server" }))) return;
        await api(`/api/admin/servers/${b.getAttribute("data-id")}`, { method: "DELETE" });
        toast("Server deleted");
        loadRouteFn();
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
        loadRouteFn();
      };
    };
    document.querySelectorAll(".usr-role-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/admin/users/${b.getAttribute("data-id")}`, {
          method: "PUT",
          body: { role: b.getAttribute("data-role") },
        });
        toast("User role updated");
        loadRouteFn();
      };
    });
    document.querySelectorAll(".usr-2fa-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/admin/users/${b.getAttribute("data-id")}/disable-2fa`, { method: "POST" });
        toast("2FA reset for user");
        loadRouteFn();
      };
    });
    document.querySelectorAll(".usr-susp-btn").forEach((b) => {
      b.onclick = async () => {
        const isSusp = b.getAttribute("data-susp") === "1";
        await api(`/api/admin/users/${b.getAttribute("data-id")}`, {
          method: "PUT",
          body: { suspended: !isSusp },
        });
        toast(!isSusp ? "Account suspended" : "Account reactivated");
        loadRouteFn();
      };
    });
    document.querySelectorAll(".usr-del-btn").forEach((b) => {
      b.onclick = async () => {
        if (!(await showConfirm("Delete this user account and all of their servers?", { title: "Delete User", confirmText: "Delete User" }))) return;
        await api(`/api/admin/users/${b.getAttribute("data-id")}`, { method: "DELETE" });
        toast("Account deleted");
        loadRouteFn();
      };
    });
  }

  if (state.route === "admin-domains") {
    document.getElementById("base-domain-form").onsubmit = async (e) => {
      e.preventDefault();
      await api("/api/admin/base-domains", {
        method: "POST",
        body: {
          domain: document.getElementById("bd-domain").value,
          target_ip: document.getElementById("bd-ip").value,
          record_type: document.getElementById("bd-type").value,
        },
      });
      toast("Base domain added");
      loadRouteFn();
    };
    document.querySelectorAll(".bd-del-btn").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/admin/base-domains/${b.getAttribute("data-id")}`, { method: "DELETE" });
        loadRouteFn();
      };
    });
    document.querySelectorAll(".adm-dom-del").forEach((b) => {
      b.onclick = async () => {
        await api(`/api/admin/domains/${b.getAttribute("data-id")}`, { method: "DELETE" });
        loadRouteFn();
      };
    });
  }

  if (state.route === "admin-eggs") {
    document.getElementById("new-egg-btn").onclick = () => openEggModal(null, loadRouteFn);
    document.querySelectorAll(".egg-edit-btn").forEach((b) => {
      b.onclick = () => {
        const egg = (state.cache.eggs || []).find((x) => String(x.id) === b.getAttribute("data-id"));
        if (egg) openEggModal(egg, loadRouteFn);
      };
    });
    document.querySelectorAll(".egg-del-btn").forEach((b) => {
      b.onclick = async () => {
        try {
          await api(`/api/admin/eggs/${b.getAttribute("data-id")}`, { method: "DELETE" });
          toast("Egg deleted");
          loadRouteFn();
        } catch (err) {
          toast(err.message, "err");
        }
      };
    });
  }

  if (state.route === "admin-settings") {
    const studioBtn = document.getElementById("open-nebula-studio-btn");
    if (studioBtn) studioBtn.onclick = () => openThemeModal(onRefreshShell);
    const syncBtn = document.getElementById("cf-sync-all-btn");
    if (syncBtn) {
      syncBtn.onclick = async () => {
        syncBtn.disabled = true;
        try {
          const r = await api("/api/admin/cloudflare/sync-all", { method: "POST" });
          const failed = (r.results || []).filter((x) => !x.synced);
          if (failed.length) {
            toast(`Synced ${r.synced}/${r.total}: ${failed[0].detail}`, "err");
          } else {
            toast(`Synced ${r.synced}/${r.total} Cloudflare SRV records!`);
          }
        } catch (err) {
          toast(err.message, "err");
        } finally {
          syncBtn.disabled = false;
        }
      };
    }
    document.getElementById("admin-settings-form").onsubmit = async (e) => {
      e.preventDefault();
      const body = {
        panel_name: document.getElementById("ps-name").value,
        default_theme: document.getElementById("ps-theme").value,
        announcement_text: document.getElementById("ps-ann-text").value,
        announcement_type: document.getElementById("ps-ann-type").value,
        allow_registration: document.getElementById("ps-reg").checked ? "1" : "0",
        public_domain: document.getElementById("ps-pub-domain").value.trim(),
        public_srv_target: document.getElementById("ps-srv-target").value.trim(),
        cf_zone_id: document.getElementById("ps-cf-zone").value.trim(),
        mask_node_ip: document.getElementById("ps-mask-ip").checked ? "1" : "0",
      };
      const tokVal = document.getElementById("ps-cf-token").value.trim();
      if (tokVal) body.cf_api_token = tokVal;

      const res = await api("/api/admin/settings", {
        method: "PUT",
        body,
      });
      state.meta = {
        ...state.meta,
        ...res.settings,
        allow_registration: res.settings.allow_registration === "1",
        mask_node_ip: res.settings.mask_node_ip !== "0",
        nebula_particles: res.settings.nebula_particles !== "0",
        nebula_blur: Number(res.settings.nebula_blur ?? state.meta.nebula_blur ?? 18),
        nebula_wallpaper_dim: Number(res.settings.nebula_wallpaper_dim ?? state.meta.nebula_wallpaper_dim ?? 0.45),
      };
      applyGlobalTheme();
      toast("Panel settings saved globally for all users!");
      if (onRefreshShell) onRefreshShell();
    };
  }
}

function openEggModal(egg, loadRouteFn) {
  const isEdit = Boolean(egg);
  showModal(
    isEdit ? `Edit Egg — ${egg.name}` : "Create Egg Template",
    `
      <form id="egg-form">
        <div class="grid-2">
          <div class="form-group">
            <label class="form-label">Egg Name</label>
            <input class="input" id="eg-name" value="${esc(egg?.name || "")}" required placeholder="Go Web API" />
          </div>
          <div class="form-group">
            <label class="form-label">Category</label>
            <input class="input" id="eg-cat" value="${esc(egg?.category || "Runtime")}" />
          </div>
        </div>
        <div class="form-group">
          <label class="form-label">Description</label>
          <input class="input" id="eg-desc" value="${esc(egg?.description || "")}" />
        </div>
        <div class="form-group">
          <label class="form-label">Startup Command</label>
          <input class="input mono" id="eg-start" value="${esc(egg?.startup_command || "")}" required />
        </div>
        <div class="grid-2">
          <div class="form-group">
            <label class="form-label">Stop Command</label>
            <input class="input mono" id="eg-stop" value="${esc(egg?.stop_command || "__SIGINT__")}" />
          </div>
          <div class="form-group">
            <label class="form-label">Default Port</label>
            <input class="input mono" type="number" id="eg-port" value="${egg?.default_port || 8080}" />
          </div>
        </div>
        <button class="btn btn-primary" type="submit">${isEdit ? "Save Egg Changes" : "Create Egg"}</button>
      </form>
    `
  );
  document.getElementById("egg-form").onsubmit = async (e) => {
    e.preventDefault();
    const payload = {
      name: document.getElementById("eg-name").value,
      category: document.getElementById("eg-cat").value,
      description: document.getElementById("eg-desc").value,
      startup_command: document.getElementById("eg-start").value,
      stop_command: document.getElementById("eg-stop").value,
      default_port: Number(document.getElementById("eg-port").value),
    };
    if (isEdit) {
      await api(`/api/admin/eggs/${egg.id}`, { method: "PUT", body: payload });
      toast("Egg updated");
    } else {
      await api("/api/admin/eggs", { method: "POST", body: payload });
      toast("Egg created");
    }
    closeModal();
    loadRouteFn();
  };
}

function openNodeLinkModal(node, link, loadRouteFn) {
  const cfgStr = JSON.stringify(link.config_json, null, 2);
  showModal(
    `Link Node — ${node.name}`,
    `
      <p class="muted" style="margin-top:0">Run this command on the node machine to link it to ${esc(state.meta.panel_name)}:</p>
      <div class="form-group">
        <div class="flex-between"><label class="form-label">Linux / VPS Command</label><button class="btn btn-sm" id="cp-cli">Copy</button></div>
        <pre class="code-block">${esc(link.cli_command)}</pre>
      </div>
      ${
        link.cli_command_win
          ? `<div class="form-group">
              <div class="flex-between"><label class="form-label">Windows Command</label><button class="btn btn-sm" id="cp-cli-win">Copy</button></div>
              <pre class="code-block">${esc(link.cli_command_win)}</pre>
            </div>`
          : ""
      }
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
  document.getElementById("cp-cli").onclick = () => copyText(link.cli_command, "Linux CLI command copied");
  const cpWin = document.getElementById("cp-cli-win");
  if (cpWin) cpWin.onclick = () => copyText(link.cli_command_win, "Windows CLI command copied");
  document.getElementById("cp-cfg").onclick = () => copyText(cfgStr, "node_config.json copied");
  document.getElementById("regen-node-tok").onclick = async () => {
    if (!(await showConfirm("Regenerating the token will disconnect the current node until updated. Continue?", { title: "Rotate Node Token", confirmText: "Rotate Token" }))) return;
    const res = await api(`/api/admin/nodes/${node.id}/regenerate-token`, { method: "POST" });
    toast("Node token rotated");
    openNodeLinkModal(res.node, res.link, loadRouteFn);
    loadRouteFn();
  };
  document.getElementById("test-node-ping").onclick = async () => {
    try {
      await api(`/api/admin/nodes/${node.id}/ping`, { method: "POST" });
      toast("Node connected & healthy!");
      loadRouteFn();
    } catch (err) {
      toast(err.message, "err");
    }
  };
}

async function openAllocationsModal(nodeId, loadRouteFn) {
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
    await api(`/api/admin/nodes/${nodeId}/allocations`, {
      method: "POST",
      body: {
        ip: document.getElementById("al-ip").value,
        ports: document.getElementById("al-ports").value,
      },
    });
    toast("Allocations added");
    openAllocationsModal(nodeId, loadRouteFn);
    loadRouteFn();
  };
  document.querySelectorAll(".al-del-btn").forEach((b) => {
    b.onclick = async () => {
      await api(`/api/admin/nodes/${nodeId}/allocations/${b.getAttribute("data-id")}`, { method: "DELETE" });
      openAllocationsModal(nodeId, loadRouteFn);
      loadRouteFn();
    };
  });
}

function openCreateServerModal(loadRouteFn) {
  const users = state.cache.users || [];
  const nodes = state.cache.nodes || [];
  const eggs = state.cache.eggs || [];
  showModal(
    "Provision New Server",
    `
      <form id="create-srv-form">
        <div class="grid-2">
          <div class="form-group">
            <label class="form-label">Server Name</label>
            <input class="input" id="cs-name" required placeholder="Survival SMP 26.3" />
          </div>
          <div class="form-group">
            <label class="form-label">Owner Account</label>
            <select class="select" id="cs-owner">
              ${users.map((u) => `<option value="${u.id}">${esc(u.username)} (${esc(u.role)})</option>`).join("")}
            </select>
          </div>
        </div>
        <div class="form-group">
          <label class="form-label">Connect Address Subdomain (optional — auto-generated from name)</label>
          <div class="flex-row">
            <input class="input mono" id="cs-subdomain" placeholder="survival" style="flex:1" />
            <span class="mono muted">.${esc(state.meta?.public_domain || "rainyclouds.sryze.cc")}</span>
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
            <input class="input" type="number" id="cs-mem" value="2048" />
          </div>
          <div class="form-group">
            <label class="form-label">Disk (MB)</label>
            <input class="input" type="number" id="cs-disk" value="10240" />
          </div>
          <div class="form-group">
            <label class="form-label">CPU Limit (%)</label>
            <input class="input" type="number" id="cs-cpu" value="200" />
          </div>
        </div>
        <button class="btn btn-primary" type="submit">Provision Server</button>
      </form>
    `
  );
  document.getElementById("create-srv-form").onsubmit = async (e) => {
    e.preventDefault();
    await api("/api/admin/servers", {
      method: "POST",
      body: {
        name: document.getElementById("cs-name").value,
        subdomain: document.getElementById("cs-subdomain").value,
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
    loadRouteFn();
  };
}

async function openEditServerModal(serverId, loadRouteFn) {
  const s = (state.cache.servers || []).find((x) => x.id === serverId);
  if (!s) return;
  const allocRes = await api(`/api/admin/nodes/${s.node_id}/allocations`);
  const freeOrMine = (allocRes.allocations || []).filter((a) => !a.server_id || a.server_id === s.id);
  const currentAllocId = s.primary_allocation?.id || "";

  showModal(
    `Edit Server — ${s.name}`,
    `
      <form id="edit-srv-form">
        <div class="grid-2">
          <div class="form-group">
            <label class="form-label">Server Name</label>
            <input class="input" id="es-name" value="${esc(s.name)}" required />
          </div>
          <div class="form-group">
            <label class="form-label">Subdomain</label>
            <div class="flex-row">
              <input class="input mono" id="es-subdomain" value="${esc(s.subdomain || "")}" style="flex:1" required />
              <span class="mono muted">.${esc(s.public_domain || state.meta?.public_domain || "rainyclouds.sryze.cc")}</span>
            </div>
          </div>
        </div>
        <div class="grid-2">
          <div class="form-group">
            <label class="form-label">Port Allocation (on ${esc(s.node_name)})</label>
            <select class="select mono" id="es-alloc">
              ${freeOrMine
                .map(
                  (a) =>
                    `<option value="${a.id}" ${a.id === currentAllocId ? "selected" : ""}>Port ${a.port}${a.id === currentAllocId ? " (Current)" : ""}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="form-group">
            <label class="form-label">External Tunnel / Playit Port (optional)</label>
            <input class="input mono" type="number" min="0" max="65535" id="es-ext-port" value="${s.external_port || ""}" placeholder="Same as node port" />
            <div class="kpi-sub">Set your Playit.gg tunnel port so SRV redirects there while keeping local port.</div>
          </div>
        </div>
        <div class="form-group">
          <label class="form-label">Playit.gg / Custom Display Address (optional override)</label>
          <input class="input mono" id="es-custom-addr" value="${esc(s.custom_address || "")}" placeholder="e.g. cheerleader-keno.tun.ply.gg" />
        </div>
        <div class="grid-3">
          <div class="form-group">
            <label class="form-label">Memory (MB)</label>
            <input class="input" type="number" id="es-mem" value="${s.memory_mb}" required />
          </div>
          <div class="form-group">
            <label class="form-label">Disk (MB)</label>
            <input class="input" type="number" id="es-disk" value="${s.disk_mb}" required />
          </div>
          <div class="form-group">
            <label class="form-label">CPU Limit (%)</label>
            <input class="input" type="number" id="es-cpu" value="${s.cpu_limit}" required />
          </div>
        </div>
        <button class="btn btn-primary" type="submit">Save & Sync DNS</button>
      </form>
    `
  );
  document.getElementById("edit-srv-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const allocVal = document.getElementById("es-alloc").value;
      const res = await api(`/api/admin/servers/${s.id}`, {
        method: "PUT",
        body: {
          name: document.getElementById("es-name").value,
          subdomain: document.getElementById("es-subdomain").value,
          custom_address: document.getElementById("es-custom-addr").value.trim(),
          allocation_id: allocVal ? Number(allocVal) : undefined,
          external_port: Number(document.getElementById("es-ext-port").value || 0),
          memory_mb: Number(document.getElementById("es-mem").value),
          disk_mb: Number(document.getElementById("es-disk").value),
          cpu_limit: Number(document.getElementById("es-cpu").value),
        },
      });
      toast(res.dns_sync?.synced ? `Updated & SRV synced → ${res.dns_sync.fqdn}` : "Server updated!");
      closeModal();
      loadRouteFn();
    } catch (err) {
      toast(err.message, "err");
    }
  };
}
