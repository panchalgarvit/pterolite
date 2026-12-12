/** API client, Nebula canvas engine, SVG gauges, and UI helpers for Rainy Clouds. */

export async function api(path, options = {}) {
  const opts = {
    method: options.method || "GET",
    headers: {
      Accept: "application/json",
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {}),
    },
    credentials: "same-origin",
  };
  if (options.body !== undefined) {
    opts.body = typeof options.body === "string" ? options.body : JSON.stringify(options.body);
  }
  const resp = await fetch(path, opts);
  let data = {};
  try {
    data = await resp.json();
  } catch {
    data = { ok: false, error: `HTTP ${resp.status}` };
  }
  if (!resp.ok || data.ok === false) {
    const err = new Error(data.error || `Request failed (${resp.status})`);
    err.status = resp.status;
    throw err;
  }
  return data;
}

export function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function fmtBytes(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
}

export function fmtMb(mb) {
  const n = Number(mb || 0);
  if (n >= 1024) return `${(n / 1024).toFixed(1)} GB`;
  return `${n} MB`;
}

export function fmtTime(ts) {
  if (!ts) return "Never";
  return new Date(Number(ts) * 1000).toLocaleString();
}

export function fmtDuration(sec) {
  const s = Math.max(0, Math.floor(Number(sec || 0)));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  if (h > 0) return `${h}h ${m}m ${r}s`;
  if (m > 0) return `${m}m ${r}s`;
  return `${r}s`;
}

export function fmtCount(n) {
  const num = Number(n || 0);
  if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(1)}M`;
  if (num >= 1_000) return `${(num / 1_000).toFixed(1)}K`;
  return String(num);
}

export function renderAnsiHtml(rawText) {
  const escaped = esc(rawText || "");
  const ansiRe = /\u001b\[([0-9;]+)m/g;
  let out = "";
  let lastIdx = 0;
  let openSpan = false;
  let match;
  while ((match = ansiRe.exec(escaped)) !== null) {
    out += escaped.slice(lastIdx, match.index);
    if (openSpan) {
      out += "</span>";
      openSpan = false;
    }
    const codes = match[1].split(";").map(Number);
    if (!codes.includes(0)) {
      const classes = [];
      for (const c of codes) {
        if (c === 1) classes.push("ansi-bold");
        else if ((c >= 31 && c <= 36) || c === 90) classes.push(`ansi-${c}`);
      }
      if (classes.length) {
        out += `<span class="${classes.join(" ")}">`;
        openSpan = true;
      }
    }
    lastIdx = ansiRe.lastIndex;
  }
  out += escaped.slice(lastIdx);
  if (openSpan) out += "</span>";
  return out;
}

export function toast(message, type = "ok") {
  const box = document.getElementById("toast-container");
  if (!box) return;
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  box.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transform = "translateX(20px)";
    el.style.transition = "all 0.22s ease";
    setTimeout(() => el.remove(), 240);
  }, 3800);
}

export async function copyText(text, label = "Copied to clipboard") {
  try {
    await navigator.clipboard.writeText(text);
    toast(label, "ok");
  } catch {
    toast("Copy failed — select manually", "err");
  }
}

export function cloudLogoSvg(size = 24) {
  return `
    <svg viewBox="0 0 64 64" width="${size}" height="${size}" class="cloud-svg">
      <defs>
        <linearGradient id="rcLogoGrad" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="var(--accent)" />
          <stop offset="100%" stop-color="var(--accent-2)" />
        </linearGradient>
      </defs>
      <path class="cloud-body" fill="url(#rcLogoGrad)" d="M48 36H18a10 10 0 0 1-1.4-19.9A13 13 0 0 1 41.7 13a11 11 0 0 1 6.3 23Z"/>
      <line class="rain-drop drop-1" x1="22" y1="42" x2="19" y2="52" stroke="var(--accent)" stroke-width="3.2" stroke-linecap="round"/>
      <line class="rain-drop drop-2" x1="33" y1="42" x2="30" y2="55" stroke="var(--accent-2)" stroke-width="3.2" stroke-linecap="round"/>
      <line class="rain-drop drop-3" x1="44" y1="42" x2="41" y2="52" stroke="var(--accent)" stroke-width="3.2" stroke-linecap="round"/>
    </svg>
  `;
}

export function svgGauge(percent, size = 54) {
  const pct = Math.max(0, Math.min(100, Number(percent || 0)));
  const r = (size - 10) / 2;
  const circ = 2 * Math.PI * r;
  const offset = circ - (pct / 100) * circ;
  return `
    <svg width="${size}" height="${size}" class="gauge-svg">
      <circle class="gauge-track" cx="${size / 2}" cy="${size / 2}" r="${r}" />
      <circle class="gauge-fill" cx="${size / 2}" cy="${size / 2}" r="${r}"
        stroke-dasharray="${circ.toFixed(1)}"
        stroke-dashoffset="${offset.toFixed(1)}" />
    </svg>
  `;
}

export function svgSparkline(values = []) {
  const pts = values.length >= 2 ? values : [0, 0, 0, 0];
  const max = Math.max(10, ...pts);
  const w = 180;
  const h = 40;
  const step = w / Math.max(1, pts.length - 1);
  const coords = pts.map((v, i) => [i * step, h - (Math.max(0, v) / max) * (h - 6) - 3]);
  const lineD = coords.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const areaD = `${lineD} L${w},${h} L0,${h} Z`;
  const last = coords[coords.length - 1];
  return `
    <svg viewBox="0 0 ${w} ${h}" class="sparkline-svg" preserveAspectRatio="none">
      <defs>
        <linearGradient id="sparkGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="var(--accent)" stop-opacity="0.55" />
          <stop offset="100%" stop-color="var(--accent)" stop-opacity="0" />
        </linearGradient>
      </defs>
      <path d="${areaD}" class="spark-area" />
      <path d="${lineD}" class="spark-line" />
      <circle cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="3.2" fill="var(--accent)" />
    </svg>
  `;
}

export function initGlobalRipple() {
  document.addEventListener("click", (e) => {
    const btn = e.target.closest(".btn");
    if (!btn || btn.disabled) return;
    const rect = btn.getBoundingClientRect();
    const wave = document.createElement("span");
    const size = Math.max(rect.width, rect.height);
    wave.className = "ripple-wave";
    wave.style.width = `${size}px`;
    wave.style.height = `${size}px`;
    wave.style.left = `${e.clientX - rect.left - size / 2}px`;
    wave.style.top = `${e.clientY - rect.top - size / 2}px`;
    btn.appendChild(wave);
    setTimeout(() => wave.remove(), 560);
  });
}

export function initCardSpotlight() {
  if (
    window.matchMedia("(hover: none)").matches ||
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  ) {
    return;
  }
  const selector = ".card, .server-hero, .auth-card, .subnav, .swatch-btn";
  document.addEventListener(
    "mousemove",
    (e) => {
      const card = e.target.closest(selector);
      if (!card) return;
      const r = card.getBoundingClientRect();
      if (!r.width || !r.height) return;
      const mx = (((e.clientX - r.left) / r.width) * 100).toFixed(2) + "%";
      const my = (((e.clientY - r.top) / r.height) * 100).toFixed(2) + "%";
      card.style.setProperty("--mx", mx);
      card.style.setProperty("--my", my);
    },
    { passive: true }
  );
}

let particlesEnabled = true;
export function setParticlesEnabled(flag) {
  particlesEnabled = Boolean(flag);
  const canvas = document.getElementById("nebula-canvas");
  if (canvas) canvas.style.opacity = particlesEnabled ? "1" : "0";
}

export function initNebulaCanvas() {
  const canvas = document.getElementById("nebula-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  let width = 0;
  let height = 0;
  const stars = Array.from({ length: 65 }, () => ({
    x: Math.random(),
    y: Math.random(),
    r: Math.random() * 1.6 + 0.4,
    phase: Math.random() * Math.PI * 2,
    speed: Math.random() * 0.015 + 0.005,
  }));
  const raindrops = Array.from({ length: 34 }, () => ({
    x: Math.random(),
    y: Math.random(),
    len: Math.random() * 16 + 10,
    speed: Math.random() * 0.005 + 0.003,
    alpha: Math.random() * 0.2 + 0.06,
  }));

  function resize() {
    width = canvas.width = window.innerWidth;
    height = canvas.height = window.innerHeight;
  }
  resize();
  window.addEventListener("resize", resize);

  function frame() {
    if (particlesEnabled && width > 0 && height > 0) {
      ctx.clearRect(0, 0, width, height);
      const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#38bdf8";

      for (const s of stars) {
        s.phase += s.speed;
        const alpha = 0.18 + Math.sin(s.phase) * 0.18;
        ctx.fillStyle = `rgba(226, 232, 240, ${Math.max(0.05, alpha)})`;
        ctx.beginPath();
        ctx.arc(s.x * width, s.y * height, s.r, 0, Math.PI * 2);
        ctx.fill();
      }

      ctx.strokeStyle = accent;
      ctx.lineWidth = 1;
      for (const d of raindrops) {
        d.y += d.speed;
        d.x -= d.speed * 0.18;
        if (d.y > 1.05) {
          d.y = -0.05;
          d.x = Math.random();
        }
        ctx.globalAlpha = d.alpha;
        ctx.beginPath();
        ctx.moveTo(d.x * width, d.y * height);
        ctx.lineTo(d.x * width - 3, d.y * height + d.len);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
}
