/**
 * FlashForge Printers — Bundled Custom Lovelace Cards & Visual Config Editors (v2.1.0)
 * Automatically served and registered by `custom_components/flashforge`.
 *
 * Included Cards (6):
 *  1. custom:flashforge-mushroom-card  (Minimal Mushroom / Threedy 2.0 Tile Card w/ Tap Navigation)
 *  2. custom:flashforge-card           (Complete All-in-One Card)
 *  3. custom:flashforge-camera-card    (Camera HD/SD Remote Auto-Switch, Recording, Obico & Timelapse)
 *  4. custom:flashforge-ifs-card       (IFS / Active Spoolman & 3D Print Log Station Card)
 *  5. custom:flashforge-controls-card  (Smart Power, Filtration, Temps, Tuning & Jog)
 *  6. custom:flashforge-files-card     (Files, Multi-Color Tool Mapping & Direct Upload)
 */

const FF_CARD_VERSION = "2.1.0";
const FF_API_BASE = "/api/flashforge";

console.info(
  `%c FLASHFORGE-CARDS %c v${FF_CARD_VERSION} `,
  "background:#2563eb;color:#fff;font-weight:700;padding:2px 6px;border-radius:4px 0 0 4px;",
  "background:#1e293b;color:#93c5fd;font-weight:600;padding:2px 6px;border-radius:0 4px 4px 0;"
);

/* -------------------------------------------------------------------------- */
/* Shared Utilities, Theme Detection & Auto-Discovery                         */
/* -------------------------------------------------------------------------- */

function escHtml(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function isDarkTheme(hass) {
  if (hass && hass.themes && typeof hass.themes.darkMode === "boolean") {
    return hass.themes.darkMode;
  }
  return Boolean(
    window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
  );
}

function isRemoteConnection() {
  try {
    const h = (window.location.hostname || "").toLowerCase();
    if (!h || h === "localhost" || h === "127.0.0.1" || h === "::1" || h.endsWith(".local")) {
      return false;
    }
    if (/^10\./.test(h) || /^192\.168\./.test(h) || /^172\.(1[6-9]|2\d|3[01])\./.test(h)) {
      return false;
    }
    return true;
  } catch (_e) {
    return false;
  }
}

function discoverFlashForgePrinters(hass) {
  if (!hass || !hass.states) return [];
  const map = new Map();
  for (const st of Object.values(hass.states)) {
    const entryId = st.attributes && st.attributes.ff_entry_id;
    const key = st.attributes && st.attributes.ff_key;
    if (!entryId || !key) continue;
    if (!map.has(entryId)) {
      map.set(entryId, { entryId, name: entryId, byKey: {} });
    }
    const rec = map.get(entryId);
    rec.byKey[key] = st;
    if (key === "status" && st.attributes.printer_name) {
      rec.name = st.attributes.printer_name;
    }
  }
  return Array.from(map.values());
}

function resolveFlashForgeContext(hass, preferredEntryId) {
  const printers = discoverFlashForgePrinters(hass);
  if (!printers.length) return null;
  const chosen =
    (preferredEntryId && printers.find((p) => p.entryId === preferredEntryId)) ||
    printers[0];
  const byKey = chosen.byKey;
  const statusSt = byKey.status || null;
  const attrs = (statusSt && statusSt.attributes) || {};
  const mod = attrs.module_config || {};

  const externalCam =
    mod.external_camera_entity ||
    (byKey.external_camera && byKey.external_camera.entity_id) ||
    "";
  const remoteCam = mod.external_camera_remote_entity || "";
  const nativeCam = (byKey.native_camera && byKey.native_camera.entity_id) || "";
  const obicoCam = mod.obico_camera_entity || "";
  const thumbEntity = (byKey.thumbnail && byKey.thumbnail.entity_id) || "";

  return {
    entryId: chosen.entryId,
    printerName: attrs.printer_name || chosen.name || "FlashForge Printer",
    modelLabel: attrs.model_label || "FlashForge",
    hasIfs: Boolean(attrs.has_ifs),
    slotCount: Number(attrs.slot_count || 1),
    supportsFiltration: Boolean(attrs.supports_filtration),
    online: Boolean(attrs.online),
    rawStatus: attrs.raw_status || "offline",
    statusLabel: statusSt ? statusSt.state : "Offline",
    statusAttrs: attrs,
    mod,
    byKey,
    cameras: {
      external: externalCam && hass.states[externalCam] ? externalCam : "",
      remote: remoteCam && hass.states[remoteCam] ? remoteCam : "",
      native: nativeCam && hass.states[nativeCam] ? nativeCam : "",
      obico: obicoCam && hass.states[obicoCam] ? obicoCam : "",
      thumbnail: thumbEntity && hass.states[thumbEntity] ? thumbEntity : "",
    },
  };
}

function computeContextSignature(hass, ctx) {
  const dark = isDarkTheme(hass);
  if (!ctx) return `empty|dark:${dark}`;
  const parts = [ctx.entryId, `dark:${dark}`];
  for (const [k, st] of Object.entries(ctx.byKey)) {
    parts.push(`${k}:${st.state}:${st.last_updated}`);
  }
  const extraIds = [
    ctx.mod.external_camera_entity,
    ctx.mod.external_camera_remote_entity,
    ctx.mod.external_camera_switch,
    ctx.mod.smart_plug_entity,
    ctx.mod.obico_camera_entity,
    ctx.mod.obico_switch_entity,
    ctx.mod.obico_error_binary_sensor,
    ctx.mod.obico_confidence_sensor,
  ];
  for (const eid of extraIds) {
    if (eid && hass.states[eid]) {
      const s = hass.states[eid];
      parts.push(`${eid}:${s.state}:${s.last_updated}`);
    }
  }
  return parts.join("|");
}

function statusAccentColor(rawStatus, online) {
  if (!online || rawStatus === "offline") return "#64748b";
  if (rawStatus === "printing") return "#03a9f4";
  if (rawStatus === "heating" || rawStatus === "calibrating" || rawStatus === "busy") return "#f59e0b";
  if (rawStatus === "paused" || rawStatus === "pausing") return "#eab308";
  if (rawStatus === "completed") return "#10b981";
  if (rawStatus === "error" || rawStatus === "cancel" || rawStatus === "cancelled") return "#ef4444";
  return "#10b981";
}

function navigateToPath(path) {
  if (!path) return;
  window.history.pushState(null, "", path);
  window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
}

function openMoreInfo(hostEl, entityId) {
  if (!entityId) return;
  hostEl.dispatchEvent(
    new CustomEvent("hass-more-info", {
      detail: { entityId },
      bubbles: true,
      composed: true,
    })
  );
}

function getPowerOffSafetyReason(ctx) {
  if (!ctx || !ctx.online) return null;
  const st = String(ctx.rawStatus || "").toLowerCase();
  if (["printing", "paused", "pausing", "heating"].includes(st)) {
    return `A print is currently active (${ctx.statusLabel}). Cutting power now will abort the job and may cause nozzle heat creep.`;
  }
  const coolCutoff = Number(
    (ctx.byKey.safe_power && ctx.byKey.safe_power.attributes && ctx.byKey.safe_power.attributes.cooldown_threshold_c) ??
      ctx.statusAttrs.cooldown_temp ??
      50
  );
  const extSt = ctx.byKey.extruder_temp;
  const extTemp =
    extSt && !["unknown", "unavailable"].includes(extSt.state)
      ? Number(extSt.state)
      : Number(ctx.statusAttrs.extruder_temp || 0);
  if (!Number.isNaN(extTemp) && extTemp >= coolCutoff) {
    return `The nozzle is still hot at ${extTemp}°C (safe cutoff: ${coolCutoff}°C). Turning off power before the hotend cools can cause heat creep and nozzle clogs.`;
  }
  return null;
}

function renderPowerOffSafetyModal(mountEl, hass, ctx, reason, onClose) {
  if (!mountEl) return;
  mountEl.innerHTML = `
    <div class="modal-backdrop" id="ffPowerBackdrop">
      <div class="modal-card" style="max-width:420px;">
        <div class="hdr" style="margin-bottom:8px;">
          <div class="hdr-title">⚠️ Not Safe to Power Off Yet</div>
          <button type="button" class="icon-btn" id="ffPowerClose">✕</button>
        </div>
        <p style="margin:0 0 14px;font-size:0.88rem;line-height:1.45;color:var(--ff-muted, var(--m-muted));">
          ${escHtml(reason)}
        </p>
        <div class="row" style="margin-bottom:10px;">
          <button type="button" class="icon-btn primary" id="ffPowerCoolBtn" style="flex:1;justify-content:center;padding:10px;">
            ❄️ Turn Off When Safe
          </button>
          <button type="button" class="icon-btn" id="ffPowerCancelBtn" style="padding:10px;">
            Cancel
          </button>
        </div>
        <div style="text-align:right;padding-top:6px;border-top:1px solid var(--ff-border, var(--m-divider));">
          <button type="button" class="icon-btn danger" id="ffPowerForceBtn" style="font-size:0.75rem;padding:5px 9px;">
            ⚠️ Force Off Now
          </button>
        </div>
      </div>
    </div>
  `;
  const close = () => {
    mountEl.innerHTML = "";
    if (onClose) onClose();
  };
  mountEl.querySelector("#ffPowerBackdrop").onclick = (ev) => {
    if (ev.target.id === "ffPowerBackdrop") close();
  };
  mountEl.querySelector("#ffPowerClose").onclick = close;
  mountEl.querySelector("#ffPowerCancelBtn").onclick = close;
  mountEl.querySelector("#ffPowerCoolBtn").onclick = () => {
    hass.callService("flashforge", "schedule_cooldown_power_off", { entry_id: ctx.entryId });
    close();
  };
  mountEl.querySelector("#ffPowerForceBtn").onclick = () => {
    hass.callService("flashforge", "force_power_off", { entry_id: ctx.entryId });
    close();
  };
}

/* -------------------------------------------------------------------------- */
/* Shared CSS Styles (Full Light & Dark Mode Harmony)                         */
/* -------------------------------------------------------------------------- */

const SHARED_STYLES = `
  :host {
    display: block;
    color-scheme: light;
    --ff-bg: var(--ha-card-background, var(--card-background-color, #ffffff));
    --ff-modal-bg: var(--ha-dialog-surface-background, var(--card-background-color, #ffffff));
    --ff-surface: rgba(15, 23, 42, 0.045);
    --ff-surface-elevated: #f8fafc;
    --ff-surface-hover: rgba(15, 23, 42, 0.09);
    --ff-input-bg: #ffffff;
    --ff-border: var(--divider-color, rgba(15, 23, 42, 0.14));
    --ff-swatch-border: rgba(15, 23, 42, 0.25);
    --ff-text: var(--primary-text-color, #0f172a);
    --ff-muted: var(--secondary-text-color, #475569);
    --ff-accent: var(--primary-color, #2563eb);
    --ff-ok: #10b981;
    --ff-warn: #d97706;
    --ff-danger: #dc2626;
    --ff-danger-text: #dc2626;
    --ff-code-bg: rgba(15, 23, 42, 0.06);
  }
  :host([data-theme="dark"]) {
    color-scheme: dark;
    --ff-bg: var(--ha-card-background, var(--card-background-color, #1c1f26));
    --ff-modal-bg: var(--ha-dialog-surface-background, var(--card-background-color, #1e222b));
    --ff-surface: rgba(255, 255, 255, 0.06);
    --ff-surface-elevated: rgba(255, 255, 255, 0.075);
    --ff-surface-hover: rgba(255, 255, 255, 0.13);
    --ff-input-bg: #11151d;
    --ff-border: var(--divider-color, rgba(255, 255, 255, 0.15));
    --ff-swatch-border: rgba(255, 255, 255, 0.35);
    --ff-text: var(--primary-text-color, #f1f5f9);
    --ff-muted: var(--secondary-text-color, #cbd5e1);
    --ff-accent: var(--primary-color, #3b82f6);
    --ff-ok: #10b981;
    --ff-warn: #f59e0b;
    --ff-danger: #ef4444;
    --ff-danger-text: #fca5a5;
    --ff-code-bg: rgba(0, 0, 0, 0.35);
  }
  ha-card {
    padding: 16px;
    color: var(--ff-text);
    overflow: hidden;
  }
  button { font-family: inherit; }
  .hdr {
    display: flex; align-items: center; justify-content: space-between;
    gap: 10px; margin-bottom: 12px; flex-wrap: wrap;
  }
  .hdr-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .hdr-title { font-size: 1.08rem; font-weight: 700; color: var(--ff-text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .badge {
    font-size: 0.72rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em;
    padding: 3px 9px; border-radius: 999px; color: #fff; white-space: nowrap;
  }
  .hdr-actions { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .icon-btn {
    border: 1px solid var(--ff-border); background: var(--ff-surface);
    color: var(--ff-text); border-radius: 10px; padding: 6px 10px;
    font-size: 0.82rem; font-weight: 600; cursor: pointer; display: inline-flex;
    align-items: center; gap: 5px; transition: 0.15s ease; text-decoration: none;
  }
  .icon-btn:hover { background: var(--ff-surface-hover); }
  .icon-btn.on { background: rgba(59, 130, 246, 0.2); border-color: var(--ff-accent); color: var(--ff-accent); }
  .icon-btn.ok { background: rgba(16, 185, 129, 0.18); border-color: var(--ff-ok); color: var(--ff-text); }
  .icon-btn.warn { background: rgba(245, 158, 11, 0.18); border-color: var(--ff-warn); color: var(--ff-text); }
  .icon-btn.danger { background: rgba(239, 68, 68, 0.14); border-color: var(--ff-danger); color: var(--ff-danger-text); }
  .icon-btn.primary { background: var(--ff-accent); border-color: var(--ff-accent); color: #fff; }
  .icon-btn:disabled { opacity: 0.45; cursor: not-allowed; }

  .section {
    background: var(--ff-surface); border: 1px solid var(--ff-border);
    border-radius: 12px; padding: 12px; margin-bottom: 12px; color: var(--ff-text);
  }
  .section:last-child { margin-bottom: 0; }
  .sec-title {
    font-size: 0.78rem; font-weight: 700; text-transform: uppercase;
    letter-spacing: 0.05em; color: var(--ff-muted); margin-bottom: 8px;
    display: flex; justify-content: space-between; align-items: center; gap: 8px;
  }

  .progress-wrap { margin-bottom: 12px; }
  .progress-top { display: flex; justify-content: space-between; gap: 8px; font-size: 0.85rem; margin-bottom: 5px; font-weight: 600; color: var(--ff-text); }
  .progress-bar { height: 8px; background: var(--ff-surface-hover); border-radius: 999px; overflow: hidden; }
  .progress-fill { height: 100%; background: linear-gradient(90deg, #3b82f6, #10b981); transition: width 0.35s ease; }
  .metrics-grid {
    display: grid; grid-template-columns: repeat(auto-fit, minmax(105px, 1fr));
    gap: 8px; margin-top: 8px;
  }
  .metric {
    background: var(--ff-surface-elevated); border: 1px solid var(--ff-border);
    border-radius: 9px; padding: 7px 9px;
  }
  .metric-lbl { font-size: 0.7rem; color: var(--ff-muted); }
  .metric-val { font-size: 0.9rem; font-weight: 700; color: var(--ff-text); margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  .tabs { display: flex; gap: 6px; margin-bottom: 12px; overflow-x: auto; padding-bottom: 2px; }
  .tab {
    flex: 1; text-align: center; padding: 7px 10px; border-radius: 9px;
    border: 1px solid var(--ff-border); background: var(--ff-surface);
    color: var(--ff-text); font-size: 0.82rem; font-weight: 600; cursor: pointer; white-space: nowrap;
  }
  .tab:hover { background: var(--ff-surface-hover); }
  .tab.active { background: var(--ff-accent); border-color: var(--ff-accent); color: #fff; }

  .cam-shell {
    position: relative; border-radius: 12px; overflow: hidden;
    background: #0b0e14; border: 1px solid var(--ff-border); margin-bottom: 10px;
  }
  .cam-viewport { width: 100%; aspect-ratio: 16 / 9; display: flex; align-items: center; justify-content: center; overflow: hidden; }
  .cam-viewport.ratio-4-3 { aspect-ratio: 4 / 3; }
  .cam-viewport img, .cam-viewport ha-camera-stream { width: 100%; height: 100%; object-fit: contain; display: block; }
  .cam-pills {
    display: flex; gap: 6px; flex-wrap: wrap; padding: 8px; align-items: center;
    background: rgba(15, 23, 42, 0.84); border-bottom: 1px solid rgba(255, 255, 255, 0.12);
  }
  .cam-pill {
    font-size: 0.75rem; font-weight: 600; padding: 4px 9px; border-radius: 999px;
    border: 1px solid rgba(255, 255, 255, 0.22); background: transparent; color: #e2e8f0; cursor: pointer;
  }
  .cam-pill.active { background: var(--ff-accent); border-color: var(--ff-accent); color: #fff; }

  .ifs-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .ifs-grid.single-slot { grid-template-columns: 1fr; }
  @media (min-width: 520px) {
    .ifs-grid:not(.single-slot) { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  }
  .slot-card {
    border: 1px solid var(--ff-border); border-radius: 11px; padding: 9px;
    background: var(--ff-surface-elevated); display: flex; flex-direction: column; gap: 6px; position: relative;
  }
  .slot-card.active-nozzle { border-color: var(--ff-ok); box-shadow: 0 0 0 1px var(--ff-ok); }
  .slot-top { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
  .swatch {
    width: 22px; height: 22px; border-radius: 50%; flex-shrink: 0;
    border: 2px solid var(--ff-swatch-border);
  }
  .slot-num { font-size: 0.8rem; font-weight: 700; color: var(--ff-text); }
  .slot-mat { font-size: 0.82rem; font-weight: 700; color: var(--ff-text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .slot-sub { font-size: 0.72rem; color: var(--ff-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-height: 1em; }
  .slot-btns { display: flex; gap: 4px; flex-wrap: wrap; margin-top: auto; }
  .slot-btns button {
    flex: 1; padding: 4px 6px; font-size: 0.72rem; border-radius: 7px;
    border: 1px solid var(--ff-border); background: var(--ff-surface);
    color: var(--ff-text); cursor: pointer; font-weight: 600;
  }
  .slot-btns button:hover { background: var(--ff-surface-hover); }

  .row { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .row + .row { margin-top: 8px; }
  input[type="number"], input[type="text"], select {
    background: var(--ff-input-bg); color: var(--ff-text);
    border: 1px solid var(--ff-border); border-radius: 8px;
    padding: 6px 8px; font-size: 0.85rem;
  }
  input[type="number"]::placeholder, input[type="text"]::placeholder { color: var(--ff-muted); opacity: 0.85; }
  select option { background: var(--ff-modal-bg); color: var(--ff-text); }
  input[type="range"] { flex: 1; accent-color: var(--ff-accent); }

  .jog-layout { display: grid; grid-template-columns: 1fr auto; gap: 12px; align-items: center; }
  .xy-pad {
    display: grid; grid-template-columns: repeat(3, 42px); grid-template-rows: repeat(3, 38px);
    gap: 5px; justify-content: center;
  }
  .z-pad { display: flex; flex-direction: column; gap: 5px; align-items: center; }
  .jog-btn {
    border: 1px solid var(--ff-border); background: var(--ff-surface-elevated);
    color: var(--ff-text); border-radius: 8px; font-weight: 700; font-size: 0.78rem;
    cursor: pointer; display: flex; align-items: center; justify-content: center;
    min-width: 42px; height: 38px;
  }
  .jog-btn:hover { background: var(--ff-surface-hover); }

  .modal-backdrop {
    position: fixed; inset: 0; background: rgba(0, 0, 0, 0.58);
    z-index: 9999; display: flex; align-items: center; justify-content: center; padding: 14px;
  }
  .modal-card {
    background: var(--ff-modal-bg); color: var(--ff-text);
    border: 1px solid var(--ff-border); border-radius: 16px;
    width: 100%; max-width: 500px; max-height: 90vh; overflow-y: auto; padding: 16px;
    box-shadow: 0 20px 50px rgba(0, 0, 0, 0.45);
  }
  .spool-list { max-height: 240px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; margin: 8px 0; }
  .spool-row {
    display: flex; align-items: center; gap: 10px; padding: 8px 10px;
    border: 1px solid var(--ff-border); border-radius: 9px; cursor: pointer;
    background: var(--ff-surface-elevated); color: var(--ff-text);
  }
  .spool-row:hover { background: var(--ff-surface-hover); }
  .spool-row.selected { border-color: var(--ff-accent); background: rgba(59, 130, 246, 0.18); }
  .spool-row-title { font-weight: 700; font-size: 0.86rem; color: var(--ff-text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .spool-row-sub { font-size: 0.74rem; color: var(--ff-muted); }
  .banner { padding: 8px 10px; border-radius: 8px; font-size: 0.8rem; margin-bottom: 8px; color: var(--ff-text); }
  .banner.info { background: rgba(59, 130, 246, 0.16); border: 1px solid var(--ff-accent); }
  .banner.ok { background: rgba(16, 185, 129, 0.16); border: 1px solid var(--ff-ok); }
  .banner.warn { background: rgba(245, 158, 11, 0.16); border: 1px solid var(--ff-warn); }
  .banner.err { background: rgba(239, 68, 68, 0.16); border: 1px solid var(--ff-danger); }
`;

/* -------------------------------------------------------------------------- */
/* 1. Minimal Mushroom / Threedy 2.0 Tile Card (`flashforge-mushroom-card`)   */
/* -------------------------------------------------------------------------- */

const MUSHROOM_DEFAULTS = {
  title: "",
  entry_id: "",
  tap_action: "navigate",
  navigation_path: "/lovelace/printer",
  show_action_buttons: true,
  show_nozzle_chip: true,
  show_bed_chip: true,
  show_time_remaining_chip: true,
  show_layer_chip: false,
  show_filament_chip: false,
};

const MUSHROOM_STYLES = `
  :host {
    display: block;
    color-scheme: light;
    --m-text: var(--primary-text-color, #111827);
    --m-muted: var(--secondary-text-color, #6b7280);
    --m-divider: var(--divider-color, rgba(0, 0, 0, 0.1));
    --m-chip-bg: rgba(15, 23, 42, 0.06);
    --m-btn-bg: rgba(15, 23, 42, 0.08);
    --m-btn-hover: rgba(15, 23, 42, 0.14);
    --m-stop-bg: rgba(239, 68, 68, 0.14);
    --m-stop-fg: #dc2626;
  }
  :host([data-theme="dark"]) {
    color-scheme: dark;
    --m-text: var(--primary-text-color, #f3f4f6);
    --m-muted: var(--secondary-text-color, #9ca3af);
    --m-divider: var(--divider-color, rgba(255, 255, 255, 0.1));
    --m-chip-bg: rgba(255, 255, 255, 0.07);
    --m-btn-bg: rgba(255, 255, 255, 0.09);
    --m-btn-hover: rgba(255, 255, 255, 0.16);
    --m-stop-bg: rgba(239, 68, 68, 0.22);
    --m-stop-fg: #ef4444;
  }
  ha-card {
    padding: 14px 16px;
    color: var(--m-text);
    transition: background 0.15s ease;
  }
  ha-card.clickable { cursor: pointer; }
  ha-card.clickable:hover { filter: brightness(1.03); }
  .top-row {
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
  }
  .left-group { display: flex; align-items: center; gap: 13px; min-width: 0; flex: 1; }
  .ring-wrap {
    position: relative; width: 46px; height: 46px; flex-shrink: 0;
    display: flex; align-items: center; justify-content: center;
  }
  .ring-wrap svg {
    position: absolute; inset: 0; width: 46px; height: 46px; transform: rotate(-90deg);
  }
  .ring-icon {
    position: relative; z-index: 1; display: flex; align-items: center; justify-content: center;
    --mdc-icon-size: 22px;
  }
  .info { min-width: 0; }
  .title {
    font-size: 1rem; font-weight: 700; line-height: 1.25; color: var(--m-text);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .subtitle {
    font-size: 0.85rem; font-weight: 600; color: var(--m-muted); margin-top: 2px;
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
  }
  .actions { display: flex; gap: 8px; flex-shrink: 0; }
  .act-btn {
    width: 42px; height: 42px; border-radius: 12px; border: none;
    background: var(--m-btn-bg); color: var(--m-text);
    display: inline-flex; align-items: center; justify-content: center;
    cursor: pointer; transition: 0.15s ease; --mdc-icon-size: 20px;
  }
  .act-btn:hover { background: var(--m-btn-hover); }
  .act-btn.stop { background: var(--m-stop-bg); color: var(--m-stop-fg); }
  .act-btn.power-on { background: rgba(16, 185, 129, 0.18); color: #10b981; }
  .divider { height: 1px; background: var(--m-divider); margin: 12px 0; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .chip {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 6px 12px; border-radius: 999px;
    background: var(--m-chip-bg); color: var(--m-text);
    font-size: 0.84rem; font-weight: 700; --mdc-icon-size: 16px;
  }
  .chip-dot { width: 12px; height: 12px; border-radius: 50%; border: 1px solid rgba(127,127,127,0.4); }
  .modal-backdrop {
    position: fixed; inset: 0; background: rgba(0, 0, 0, 0.58);
    z-index: 9999; display: flex; align-items: center; justify-content: center; padding: 14px;
  }
  .modal-card {
    background: var(--ha-dialog-surface-background, var(--card-background-color, #ffffff));
    color: var(--m-text); border: 1px solid var(--m-divider); border-radius: 16px;
    width: 100%; max-width: 420px; padding: 16px; box-shadow: 0 20px 50px rgba(0,0,0,0.45);
  }
  .hdr { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  .hdr-title { font-size: 1rem; font-weight: 700; color: var(--m-text); }
  .row { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .icon-btn {
    border: 1px solid var(--m-divider); background: var(--m-btn-bg); color: var(--m-text);
    border-radius: 10px; padding: 6px 10px; font-size: 0.84rem; font-weight: 600;
    cursor: pointer; display: inline-flex; align-items: center; gap: 5px;
  }
  .icon-btn.primary { background: var(--primary-color, #2563eb); border-color: var(--primary-color, #2563eb); color: #fff; }
  .icon-btn.danger { background: var(--m-stop-bg); border-color: var(--m-stop-fg); color: var(--m-stop-fg); }
`;

class FlashForgeMushroomCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = { ...MUSHROOM_DEFAULTS };
    this._lastSig = "";
  }
  static getConfigElement() {
    return document.createElement("flashforge-mushroom-card-editor");
  }
  static getStubConfig() {
    return { ...MUSHROOM_DEFAULTS };
  }
  setConfig(config) {
    this._config = { ...MUSHROOM_DEFAULTS, ...(config || {}) };
    if (this._hass) this._render();
  }
  getCardSize() {
    return 2;
  }
  set hass(hass) {
    this._hass = hass;
    this.setAttribute("data-theme", isDarkTheme(hass) ? "dark" : "light");
    const ctx = resolveFlashForgeContext(hass, this._config.entry_id);
    const sig = computeContextSignature(hass, ctx);
    if (sig !== this._lastSig) {
      this._lastSig = sig;
      this._render(ctx);
    }
  }

  _render(passedCtx) {
    if (!this._hass) return;
    const ctx = passedCtx || resolveFlashForgeContext(this._hass, this._config.entry_id);
    if (!ctx) {
      this.shadowRoot.innerHTML = `<style>${MUSHROOM_STYLES}</style><ha-card>No FlashForge printer found.</ha-card>`;
      return;
    }

    const c = this._config;
    const title = c.title || ctx.printerName;
    const prog = Math.min(100, Math.max(0, Number((ctx.byKey.print_progress && ctx.byKey.print_progress.state) || 0)));
    const isActiveJob = ctx.online && ["printing", "paused", "pausing", "heating"].includes(ctx.rawStatus);
    const accent = statusAccentColor(ctx.rawStatus, ctx.online);

    // SVG circular progress ring math (r=20 -> circumference ~ 125.66)
    const radius = 20;
    const circ = 2 * Math.PI * radius;
    const ringPct = isActiveJob ? prog : (ctx.online ? 100 : 0);
    const dashOffset = circ * (1 - ringPct / 100);

    const subtitle = isActiveJob
      ? `${ctx.statusLabel} • ${prog}%`
      : (ctx.statusAttrs.waiting_for_cooldown ? `${ctx.statusLabel} • Cooling to power off` : ctx.statusLabel);

    const extSt = ctx.byKey.extruder_temp;
    const bedSt = ctx.byKey.bed_temp;
    const remSt = ctx.byKey.time_remaining;
    const layerSt = ctx.byKey.layer_progress;
    const activeSlotNum = Number(ctx.statusAttrs.current_load_slot || 1);
    const slotSt = ctx.byKey[`ifs_slot_${activeSlotNum}`] || ctx.byKey.ifs_slot_1;

    const extVal = extSt && !["unknown", "unavailable"].includes(extSt.state) ? `${extSt.state}°C` : "--";
    const bedVal = bedSt && !["unknown", "unavailable"].includes(bedSt.state) ? `${bedSt.state}°C` : "--";
    const remVal = remSt && remSt.state && remSt.state !== "--" ? remSt.state : "--";

    const chips = [];
    if (c.show_nozzle_chip) {
      chips.push(`<span class="chip"><ha-icon icon="mdi:printer-3d-nozzle-heat"></ha-icon><span>${escHtml(extVal)}</span></span>`);
    }
    if (c.show_bed_chip) {
      chips.push(`<span class="chip"><ha-icon icon="mdi:radiator"></ha-icon><span>${escHtml(bedVal)}</span></span>`);
    }
    if (c.show_time_remaining_chip && (isActiveJob || remVal !== "--")) {
      chips.push(`<span class="chip"><ha-icon icon="mdi:timer-outline"></ha-icon><span>${escHtml(remVal)}</span></span>`);
    }
    if (c.show_layer_chip && layerSt && layerSt.state !== "-- / --") {
      chips.push(`<span class="chip"><ha-icon icon="mdi:layers-triple"></ha-icon><span>${escHtml(layerSt.state)}</span></span>`);
    }
    if (c.show_filament_chip && slotSt) {
      const col = (slotSt.attributes && slotSt.attributes.display_color) || "#64748b";
      const mat = (slotSt.attributes && slotSt.attributes.material) || slotSt.state;
      chips.push(`<span class="chip"><span class="chip-dot" style="background:${escHtml(col)}"></span><span>${escHtml(mat)}</span></span>`);
    }

    let actionHtml = "";
    if (c.show_action_buttons) {
      if (isActiveJob) {
        const isPaused = ctx.rawStatus === "paused";
        actionHtml = `
          <div class="actions">
            <button type="button" class="act-btn" data-mact="${isPaused ? "resume_print" : "pause_print"}" title="${isPaused ? "Resume" : "Pause"}">
              <ha-icon icon="${isPaused ? "mdi:play" : "mdi:pause"}"></ha-icon>
            </button>
            <button type="button" class="act-btn stop" data-mact="cancel_print" title="Cancel Print">
              <ha-icon icon="mdi:alert-octagon"></ha-icon>
            </button>
          </div>`;
      } else if (ctx.byKey.safe_power) {
        const pOn = ctx.byKey.safe_power.state === "on";
        actionHtml = `
          <div class="actions">
            <button type="button" class="act-btn ${pOn ? "power-on" : ""}" data-mact="toggle_power" title="Toggle Safe Printer Power">
              <ha-icon icon="mdi:power"></ha-icon>
            </button>
          </div>`;
      }
    }

    const clickable = c.tap_action && c.tap_action !== "none";

    this.shadowRoot.innerHTML = `
      <style>${MUSHROOM_STYLES}</style>
      <ha-card class="${clickable ? "clickable" : ""}" id="tileRoot">
        <div class="top-row">
          <div class="left-group">
            <div class="ring-wrap">
              <svg viewBox="0 0 46 46">
                <circle cx="23" cy="23" r="${radius}" fill="${accent}22" stroke="${accent}38" stroke-width="3.2"></circle>
                <circle cx="23" cy="23" r="${radius}" fill="none" stroke="${accent}" stroke-width="3.2"
                  stroke-linecap="round" stroke-dasharray="${circ.toFixed(2)}" stroke-dashoffset="${dashOffset.toFixed(2)}"></circle>
              </svg>
              <span class="ring-icon" style="color:${accent};">
                <ha-icon icon="mdi:printer-3d-nozzle"></ha-icon>
              </span>
            </div>
            <div class="info">
              <div class="title">${escHtml(title)}</div>
              <div class="subtitle">${escHtml(subtitle)}</div>
            </div>
          </div>
          ${actionHtml}
        </div>
        ${chips.length ? `<div class="divider"></div><div class="chips">${chips.join("")}</div>` : ""}
      </ha-card>
      <div id="mModalMount"></div>
    `;

    const tile = this.shadowRoot.getElementById("tileRoot");
    if (tile && clickable) {
      tile.onclick = (ev) => {
        if (ev.target && ev.target.closest && ev.target.closest("button")) return;
        if (c.tap_action === "navigate" && c.navigation_path) {
          navigateToPath(c.navigation_path);
        } else if (c.tap_action === "more-info" && ctx.byKey.status) {
          openMoreInfo(this, ctx.byKey.status.entity_id);
        }
      };
    }

    this.shadowRoot.querySelectorAll("[data-mact]").forEach((btn) => {
      btn.onclick = (ev) => {
        ev.stopPropagation();
        const act = btn.dataset.mact;
        if (act === "toggle_power" && ctx.byKey.safe_power) {
          const powerOn = ctx.byKey.safe_power.state === "on";
          if (!powerOn) {
            this._hass.callService("switch", "turn_on", { entity_id: ctx.byKey.safe_power.entity_id });
          } else {
            const reason = getPowerOffSafetyReason(ctx);
            if (reason) {
              renderPowerOffSafetyModal(
                this.shadowRoot.getElementById("mModalMount"),
                this._hass,
                ctx,
                reason
              );
            } else {
              this._hass.callService("switch", "turn_off", { entity_id: ctx.byKey.safe_power.entity_id });
            }
          }
        } else if (ctx.byKey[act]) {
          this._hass.callService("button", "press", { entity_id: ctx.byKey[act].entity_id });
        }
      };
    });
  }
}

/* -------------------------------------------------------------------------- */
/* Reusable Base Class for Full & Modular Cards                               */
/* -------------------------------------------------------------------------- */

class FlashForgeCardBase extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = {};
    this._lastSig = "";
    this._selectedFeed = "";
    this._mountedCamKey = "";
    this._mountedCamEl = null;
    this._activeTab = "overview";
    this._toolMappings = {};
    this._pickerOpen = false;
    this._pickerSlot = 1;
    this._pickerState = null;
    this._pickerSelectedSpool = null;
    this._pickerSearch = "";
    this._pickerBindUid = "";
    this._pickerBanner = null;
    this._qrStream = null;
    this._qrRaf = null;
    this._pickerPollTimer = null;
    this._lastSeenTagTs = 0;
    this._uploadStatus = "";
    this._shellInitialized = false;
  }

  disconnectedCallback() {
    this._stopQrScanner();
    if (this._pickerPollTimer) {
      clearInterval(this._pickerPollTimer);
      this._pickerPollTimer = null;
    }
  }

  _ensureShell() {
    if (this._shellInitialized) return;
    this.shadowRoot.innerHTML = `
      <style>${SHARED_STYLES}</style>
      <ha-card>
        <div id="topMount"></div>
        <div id="cameraShell" class="cam-shell" style="display:none;">
          <div id="cameraPills" class="cam-pills" style="display:none;"></div>
          <div id="cameraViewport" class="cam-viewport"></div>
        </div>
        <div id="bodyMount"></div>
      </ha-card>
      <div id="modalMount"></div>
    `;
    this._shellInitialized = true;
  }

  set hass(hass) {
    this._hass = hass;
    this.setAttribute("data-theme", isDarkTheme(hass) ? "dark" : "light");
    this._ensureShell();
    const ctx = resolveFlashForgeContext(hass, this._config.entry_id);
    this._syncMountedCameraProps(ctx);

    const activeEl = this.shadowRoot.activeElement;
    const bodyMount = this.shadowRoot.getElementById("bodyMount");
    if (activeEl && bodyMount && bodyMount.contains(activeEl)) {
      const tag = activeEl.tagName;
      if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
    }

    const sig = computeContextSignature(hass, ctx);
    if (sig !== this._lastSig) {
      this._lastSig = sig;
      this._renderCard(ctx);
    }
  }

  _forceRender() {
    if (!this._hass) return;
    const ctx = resolveFlashForgeContext(this._hass, this._config.entry_id);
    this._lastSig = computeContextSignature(this._hass, ctx);
    this._renderCard(ctx);
  }

  _availableCameraFeeds(ctx) {
    if (!ctx) return [];
    const feeds = [];
    if (ctx.cameras.external) feeds.push({ id: "external", label: "📷 HD", entityId: ctx.cameras.external, kind: "camera" });
    if (ctx.cameras.remote) feeds.push({ id: "remote", label: "📶 SD (Mobile)", entityId: ctx.cameras.remote, kind: "camera" });
    if (ctx.cameras.native) feeds.push({ id: "native", label: "🎥 Native", entityId: ctx.cameras.native, kind: "camera" });
    if (ctx.cameras.obico) feeds.push({ id: "obico", label: "🧠 Obico ML", entityId: ctx.cameras.obico, kind: "camera" });
    if (ctx.cameras.thumbnail) feeds.push({ id: "thumbnail", label: "🧊 3D Preview", entityId: ctx.cameras.thumbnail, kind: "image" });
    return feeds;
  }

  _resolveActiveFeed(ctx, defaultFeedPref = "auto") {
    const feeds = this._availableCameraFeeds(ctx);
    if (!feeds.length) return null;
    if (this._selectedFeed && feeds.some((f) => f.id === this._selectedFeed)) {
      return feeds.find((f) => f.id === this._selectedFeed);
    }
    // Auto-switch to optimized SD / Profile 1 when accessing Home Assistant remotely!
    if ((!defaultFeedPref || defaultFeedPref === "auto") && isRemoteConnection()) {
      const remoteFeed = feeds.find((f) => f.id === "remote");
      if (remoteFeed) return remoteFeed;
    }
    if (defaultFeedPref && defaultFeedPref !== "auto") {
      const match = feeds.find((f) => f.id === defaultFeedPref);
      if (match) return match;
    }
    return feeds[0];
  }

  _updateCameraSection(ctx, { visible, showPills = true, defaultFeed = "auto", aspect43 = false } = {}) {
    const shell = this.shadowRoot.getElementById("cameraShell");
    const pillsEl = this.shadowRoot.getElementById("cameraPills");
    const viewport = this.shadowRoot.getElementById("cameraViewport");
    if (!shell || !viewport) return;

    const feeds = this._availableCameraFeeds(ctx);
    const active = visible ? this._resolveActiveFeed(ctx, defaultFeed) : null;
    if (!visible || !active) {
      shell.style.display = "none";
      viewport.innerHTML = "";
      this._mountedCamKey = "";
      this._mountedCamEl = null;
      return;
    }

    shell.style.display = "block";
    viewport.classList.toggle("ratio-4-3", Boolean(aspect43));

    const canReloadCam = Boolean(ctx.byKey.reload_camera);
    if (showPills && (feeds.length > 1 || canReloadCam)) {
      pillsEl.style.display = "flex";
      pillsEl.innerHTML =
        feeds
          .map(
            (f) =>
              `<button type="button" class="cam-pill ${f.id === active.id ? "active" : ""}" data-feed="${escHtml(f.id)}">${escHtml(f.label)}</button>`
          )
          .join("") +
        (canReloadCam
          ? `<button type="button" class="cam-pill" id="btnReloadCamPill" style="margin-left:auto;" title="Refresh ONVIF / External Camera Integration">🔄 Refresh</button>`
          : "");
      pillsEl.querySelectorAll("[data-feed]").forEach((btn) => {
        btn.onclick = () => {
          this._selectedFeed = btn.dataset.feed;
          this._updateCameraSection(ctx, { visible, showPills, defaultFeed, aspect43 });
        };
      });
      const reloadBtn = pillsEl.querySelector("#btnReloadCamPill");
      if (reloadBtn) {
        reloadBtn.onclick = () => this._pressButton(ctx, "reload_camera");
      }
    } else {
      pillsEl.style.display = "none";
    }

    const mountKey = `${active.kind}:${active.entityId}`;
    const stObj = this._hass.states[active.entityId];
    if (!stObj) return;

    if (this._mountedCamKey !== mountKey) {
      viewport.innerHTML = "";
      this._mountedCamKey = mountKey;
      if (active.kind === "camera" && customElements.get("ha-camera-stream")) {
        const el = document.createElement("ha-camera-stream");
        el.muted = true;
        el.controls = false;
        el.allowExoPlayer = true;
        el.hass = this._hass;
        el.stateObj = stObj;
        viewport.appendChild(el);
        this._mountedCamEl = el;
      } else {
        const img = document.createElement("img");
        img.alt = active.label;
        img.src = this._entityImageUrl(active, stObj);
        viewport.appendChild(img);
        this._mountedCamEl = img;
      }
    } else {
      this._syncMountedCameraProps(ctx);
    }
  }

  _entityImageUrl(feed, stObj) {
    if (feed.kind === "camera") {
      const tok = stObj.attributes && stObj.attributes.access_token;
      return tok
        ? `/api/camera_proxy_stream/${feed.entityId}?token=${encodeURIComponent(tok)}`
        : stObj.attributes.entity_picture || "";
    }
    return (stObj.attributes && stObj.attributes.entity_picture) || "";
  }

  _syncMountedCameraProps(ctx) {
    if (!this._mountedCamEl || !this._mountedCamKey || !this._hass) return;
    const [kind, entityId] = this._mountedCamKey.split(":");
    const stObj = this._hass.states[entityId];
    if (!stObj) return;
    if (kind === "camera" && this._mountedCamEl.tagName === "HA-CAMERA-STREAM") {
      this._mountedCamEl.hass = this._hass;
      this._mountedCamEl.stateObj = stObj;
    } else if (kind === "image" && this._mountedCamEl.tagName === "IMG") {
      const pic = stObj.attributes && stObj.attributes.entity_picture;
      if (pic && this._mountedCamEl.getAttribute("src") !== pic) {
        this._mountedCamEl.setAttribute("src", pic);
      }
    }
  }

  _pressButton(ctx, key) {
    const st = ctx.byKey[key];
    if (st) this._hass.callService("button", "press", { entity_id: st.entity_id });
  }
  _toggleSwitch(ctx, key) {
    const st = ctx.byKey[key];
    if (st) this._hass.callService("switch", "toggle", { entity_id: st.entity_id });
  }
  _setNumber(ctx, key, value) {
    const st = ctx.byKey[key];
    if (st && !Number.isNaN(Number(value))) {
      this._hass.callService("number", "set_value", { entity_id: st.entity_id, value: Number(value) });
    }
  }
  _selectOption(ctx, key, option) {
    const st = ctx.byKey[key];
    if (st && option) {
      this._hass.callService("select", "select_option", { entity_id: st.entity_id, option });
    }
  }

  /* ---- Reusable Section HTML Builders ---- */

  _htmlHeader(ctx, titleOverride, showPowerAndLight = true) {
    const title = titleOverride || ctx.printerName;
    const badgeBg = statusAccentColor(ctx.rawStatus, ctx.online);
    const lightSt = ctx.byKey.light;
    const powerSt = ctx.byKey.safe_power;
    const lightOn = lightSt && lightSt.state === "on";
    const powerOn = powerSt && powerSt.state === "on";
    const recOn = Boolean(ctx.statusAttrs.is_recording);
    const waitingCool = Boolean(ctx.statusAttrs.waiting_for_cooldown);

    return `
      <div class="hdr">
        <div class="hdr-left">
          <div class="hdr-title">${escHtml(title)}</div>
          <span class="badge" style="background:${badgeBg}">${escHtml(ctx.statusLabel)}</span>
          ${recOn ? `<span class="badge" style="background:#dc2626;">🔴 REC</span>` : ""}
          ${waitingCool ? `<span class="badge" style="background:#0284c7;">❄️ Cooling → Off</span>` : ""}
        </div>
        ${
          showPowerAndLight
            ? `<div class="hdr-actions">
                ${
                  lightSt
                    ? `<button type="button" class="icon-btn ${lightOn ? "on" : ""}" data-act="toggle-switch" data-key="light" ${!ctx.online ? "disabled" : ""} title="Chamber LED">💡 ${lightOn ? "On" : "Off"}</button>`
                    : ""
                }
                ${
                  powerSt
                    ? `<button type="button" class="icon-btn ${powerOn ? "ok" : "danger"}" data-act="smart-power" title="Safe Smart Plug Power">🔌 ${powerOn ? "On" : "Off"}</button>`
                    : ""
                }
              </div>`
            : ""
        }
      </div>
    `;
  }

  _htmlProgress(ctx) {
    const prog = Number((ctx.byKey.print_progress && ctx.byKey.print_progress.state) || 0);
    const timeRem = (ctx.byKey.time_remaining && ctx.byKey.time_remaining.state) || "--";
    const file = (ctx.byKey.current_file && ctx.byKey.current_file.state) || "Idle";
    const layers = (ctx.byKey.layer_progress && ctx.byKey.layer_progress.state) || "-- / --";
    const speed = (ctx.byKey.print_speed && ctx.byKey.print_speed.state) || "0";
    const ext = ctx.byKey.extruder_temp;
    const bed = ctx.byKey.bed_temp;
    const extStr = ext && !["unavailable", "unknown"].includes(ext.state)
      ? `${ext.state}°C / ${ext.attributes.target_temp ?? 0}°C` : "--";
    const bedStr = bed && !["unavailable", "unknown"].includes(bed.state)
      ? `${bed.state}°C / ${bed.attributes.target_temp ?? 0}°C` : "--";

    const lowFilSt = ctx.byKey.insufficient_filament;
    const lowFilOn = lowFilSt && lowFilSt.state === "on";
    const lowIssues = (lowFilSt && lowFilSt.attributes && lowFilSt.attributes.issues) || [];

    const showJobBar =
      ctx.online && ["printing", "paused", "pausing", "heating", "completed"].includes(ctx.rawStatus);

    return `
      ${
        lowFilOn && lowIssues.length
          ? `<div class="banner warn">
              ⚠️ <strong>Insufficient Filament Warning:</strong>
              ${lowIssues
                .map(
                  (i) =>
                    `Slot ${i.slot} (${escHtml(i.material)}): needs ${i.required_g}g, only ${i.available_g}g available${
                      i.backup_slots && i.backup_slots.length ? ` (incl. backup Slot ${i.backup_slots.join(", ")})` : ""
                    }`
                )
                .join(" • ")}
            </div>`
          : ""
      }
      <div class="section">
        ${
          showJobBar
            ? `<div class="progress-wrap">
                <div class="progress-top">
                  <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">📄 ${escHtml(file)}</span>
                  <span style="white-space:nowrap;">${prog}%${timeRem !== "--" ? ` • ⏱️ ${escHtml(timeRem)}` : ""}</span>
                </div>
                <div class="progress-bar"><div class="progress-fill" style="width:${Math.min(100, Math.max(0, prog))}%"></div></div>
              </div>
              <div class="row" style="margin-bottom:8px;">
                ${
                  ctx.rawStatus === "paused"
                    ? `<button type="button" class="icon-btn primary" data-act="press-btn" data-key="resume_print">▶️ Resume</button>`
                    : `<button type="button" class="icon-btn" data-act="press-btn" data-key="pause_print">⏸️ Pause</button>`
                }
                <button type="button" class="icon-btn danger" data-act="press-btn" data-key="cancel_print">⏹️ Cancel</button>
                ${
                  ctx.rawStatus === "completed"
                    ? `<button type="button" class="icon-btn ok" data-act="press-btn" data-key="clear_bed">🧹 Clear Plate</button>`
                    : ""
                }
              </div>`
            : ""
        }
        <div class="metrics-grid">
          <div class="metric"><div class="metric-lbl">Hotend</div><div class="metric-val">🔥 ${escHtml(extStr)}</div></div>
          <div class="metric"><div class="metric-lbl">Build Plate</div><div class="metric-val">♨️ ${escHtml(bedStr)}</div></div>
          <div class="metric"><div class="metric-lbl">Remaining</div><div class="metric-val">⏱️ ${escHtml(timeRem)}</div></div>
          <div class="metric"><div class="metric-lbl">Progress</div><div class="metric-val">${prog}% (${escHtml(layers)})</div></div>
          <div class="metric"><div class="metric-lbl">Speed</div><div class="metric-val">${escHtml(speed)} mm/s</div></div>
        </div>
      </div>
    `;
  }

  _htmlObicoBar(ctx) {
    if (!ctx.mod.obico) return "";
    const swId = ctx.mod.obico_switch_entity;
    const errId = ctx.mod.obico_error_binary_sensor;
    const confId = ctx.mod.obico_confidence_sensor;
    const swSt = swId ? this._hass.states[swId] : null;
    const errSt = errId ? this._hass.states[errId] : null;
    const confSt = confId ? this._hass.states[confId] : null;
    const notifySw = ctx.byKey.obico_notify;
    const pauseSw = ctx.byKey.obico_auto_pause;
    const threshNum = ctx.byKey.obico_confidence_threshold;

    const alertActive = errSt && errSt.state === "on";
    const confLabel = confSt && !["unknown", "unavailable"].includes(confSt.state) ? `${confSt.state}%` : "--";

    return `
      <div class="section">
        <div class="sec-title">
          <span>🧠 Obico AI Guard</span>
          <span style="color:${alertActive ? "var(--ff-danger)" : "var(--ff-ok)"};">
            ${alertActive ? "⚠️ ISSUE DETECTED" : `Confidence: ${escHtml(confLabel)}`}
          </span>
        </div>
        <div class="row">
          ${swSt ? `<button type="button" class="icon-btn ${swSt.state === "on" ? "on" : ""}" data-act="toggle-ext-switch" data-entity="${escHtml(swId)}">📡 Detection: ${swSt.state === "on" ? "Active" : "Idle"}</button>` : ""}
          ${notifySw ? `<button type="button" class="icon-btn ${notifySw.state === "on" ? "on" : ""}" data-act="toggle-switch" data-key="obico_notify">🔔 Notify</button>` : ""}
          ${pauseSw ? `<button type="button" class="icon-btn ${pauseSw.state === "on" ? "on" : ""}" data-act="toggle-switch" data-key="obico_auto_pause">⏸️ Auto-Pause</button>` : ""}
          ${threshNum ? `<span style="font-size:0.78rem;color:var(--ff-muted);">Alert ≥ <input type="number" min="10" max="100" step="5" style="width:58px;" value="${escHtml(threshNum.state)}" data-act="set-num" data-key="obico_confidence_threshold" />%</span>` : ""}
        </div>
      </div>
    `;
  }

  _htmlRecordingAndTimelapseBar(ctx, { showTimelapse = true, showRecording = true } = {}) {
    let out = "";

    if (showRecording && ctx.mod.recording && ctx.byKey.recording_status) {
      const recSt = ctx.byKey.recording_status;
      const recSw = ctx.byKey.record_prints;
      const retNum = ctx.byKey.recording_retention_days;
      out += `
        <div class="section">
          <div class="sec-title">
            <span>🎥 Full-Print Video Recording</span>
            <span>${escHtml(recSt.state)}</span>
          </div>
          <div class="row">
            ${recSw ? `<button type="button" class="icon-btn ${recSw.state === "on" ? "on" : ""}" data-act="toggle-switch" data-key="record_prints">🔴 Record Prints: ${recSw.state === "on" ? "On" : "Off"}</button>` : ""}
            ${retNum ? `<span style="font-size:0.78rem;color:var(--ff-muted);">Keep: <input type="number" min="1" max="60" style="width:54px;" value="${escHtml(retNum.state)}" data-act="set-num" data-key="recording_retention_days" /> days</span>` : ""}
          </div>
        </div>
      `;
    }

    if (showTimelapse && ctx.mod.timelapse) {
      const channels = ["external", "native"].filter((ch) => ctx.byKey[`timelapse_summary_${ch}`]);
      if (channels.length) {
        out += `
          <div class="section">
            <div class="sec-title">
              <span>🎬 Timelapse Studio</span>
              <button type="button" class="icon-btn" style="padding:4px 9px;font-size:0.75rem;" data-act="open-media">🎬 Watch Timelapses ↗</button>
            </div>
            ${channels
              .map((ch) => {
                const sum = ctx.byKey[`timelapse_summary_${ch}`];
                const sel = ctx.byKey[`timelapse_mode_${ch}`];
                const opts = (sel && sel.attributes.options) || ["By Layer", "Every 15s", "Every 30s", "Every 60s", "Disabled"];
                const label = channels.length > 1 ? `${ch.toUpperCase()}: ` : "";
                return `
                  <div class="row" style="margin-bottom:4px;">
                    <span style="font-size:0.82rem;font-weight:600;">${escHtml(label)}${escHtml(sum ? sum.state : "0 frames")}</span>
                    ${
                      sel
                        ? `<select data-act="set-select" data-key="timelapse_mode_${ch}">
                            ${opts.map((o) => `<option value="${escHtml(o)}" ${sel.state === o ? "selected" : ""}>${escHtml(o)}</option>`).join("")}
                          </select>`
                        : ""
                    }
                  </div>
                `;
              })
              .join("")}
            <div style="font-size:0.72rem;color:var(--ff-muted);margin-top:4px;">
              Auto-converts to MP4 when a print finishes or is canceled.
            </div>
          </div>
        `;
      }
    }
    return out;
  }

  _htmlIfsSection(ctx, { showStatus = true, showLoadUnload = true, showWeights = true } = {}) {
    if (!ctx.hasIfs && !ctx.mod.spoolman) return "";
    const ifsAction = ctx.statusAttrs.ifs_action || "Idle";
    const ifsStep = ctx.statusAttrs.ifs_step || "Idle";
    const spoolmanOn = Boolean(ctx.mod.spoolman);
    const providerLabel = ctx.statusAttrs.provider_label || "Spoolman";

    const slotNums = Array.from({ length: ctx.slotCount }, (_, i) => i + 1);
    const cards = slotNums
      .map((slot) => {
        const st = ctx.byKey[`ifs_slot_${slot}`];
        const a = (st && st.attributes) || {};
        const color = a.display_color || "#64748b";
        const activeNozzle = Boolean(a.active_in_extruder);
        const hasFil = Boolean(a.has_filament);
        const title = a.spool_id
          ? `#${a.spool_id} ${a.material || ""}`
          : hasFil ? (a.printer_material || "Loaded") : (ctx.hasIfs ? "Empty" : "Unassigned");
        const sub = a.spool_id
          ? `${a.vendor || ""} ${showWeights && a.remaining_weight_g != null ? `• ${a.remaining_weight_g}g` : ""}`
          : hasFil ? "No spool assigned" : "Select spool";

        return `
          <div class="slot-card ${activeNozzle ? "active-nozzle" : ""}">
            <div class="slot-top">
              <span class="slot-num">${ctx.slotCount > 1 ? `Slot ${slot}` : "Active Spool"}${activeNozzle ? " ⚡" : ""}</span>
              <span class="swatch" style="background:${escHtml(color)}"></span>
            </div>
            <div class="slot-mat" title="${escHtml(title)}">${escHtml(title)}</div>
            <div class="slot-sub" title="${escHtml(sub)}">${escHtml(sub)}</div>
            <div class="slot-btns">
              ${spoolmanOn ? `<button type="button" data-act="open-picker" data-slot="${slot}">🧵 Spool</button>` : ""}
              ${
                ctx.hasIfs && showLoadUnload
                  ? `<button type="button" data-act="press-btn" data-key="ifs_slot_${slot}_load" ${!ctx.online ? "disabled" : ""} title="Load">⬇️</button>
                     <button type="button" data-act="press-btn" data-key="ifs_slot_${slot}_unload" ${!ctx.online ? "disabled" : ""} title="Unload">⬆️</button>`
                  : ""
              }
            </div>
          </div>
        `;
      })
      .join("");

    return `
      <div class="section">
        <div class="sec-title">
          <span>🎨 ${ctx.hasIfs ? "IFS 4-Slot Filament Station" : `Filament & ${escHtml(providerLabel)}`}</span>
          ${ctx.hasIfs && showStatus ? `<span>${escHtml(ifsAction)}${ifsStep !== "Idle" ? ` • ${escHtml(ifsStep)}` : ""}</span>` : ""}
        </div>
        <div class="ifs-grid ${ctx.slotCount === 1 ? "single-slot" : ""}">${cards}</div>
        ${
          spoolmanOn
            ? `<div class="row" style="margin-top:10px;font-size:0.78rem;color:var(--ff-muted);">
                ${
                  ctx.statusAttrs.spoolman_create_url
                    ? `<a href="${escHtml(ctx.statusAttrs.spoolman_create_url)}" target="_blank" rel="noopener" style="color:var(--ff-accent);text-decoration:none;font-weight:600;">➕ Open ${escHtml(providerLabel)} ↗</a>`
                    : `<span></span>`
                }
                <button type="button" class="icon-btn" style="padding:4px 8px;font-size:0.74rem;" data-act="press-btn" data-key="refresh_spoolman">🔄 Sync</button>
              </div>`
            : ""
        }
      </div>
    `;
  }

  _htmlTemperaturesAndTuning(ctx, { showTemps = true, showTuning = true } = {}) {
    const extTarget = ctx.byKey.target_extruder_temp;
    const bedTarget = ctx.byKey.target_bed_temp;
    const speedNum = ctx.byKey.print_speed_pct;
    const fanNum = ctx.byKey.cooling_fan_pct;
    const zNum = ctx.byKey.z_offset;
    const filtInt = ctx.byKey.filtration_internal;
    const filtExt = ctx.byKey.filtration_external;

    return `
      ${
        showTemps
          ? `<div class="section">
              <div class="sec-title"><span>🌡️ Temperature Controls</span></div>
              <div class="row">
                <span style="font-size:0.84rem;">🔥 Nozzle Target (°C)</span>
                <div style="display:flex;gap:5px;align-items:center;">
                  <input type="number" min="0" max="330" style="width:70px;" value="${escHtml(extTarget ? extTarget.state : 0)}" data-act="set-num" data-key="target_extruder_temp" ${!ctx.online ? "disabled" : ""} />
                  <button type="button" class="icon-btn" data-act="quick-num" data-key="target_extruder_temp" data-val="0" ${!ctx.online ? "disabled" : ""}>Off</button>
                  <button type="button" class="icon-btn" data-act="quick-num" data-key="target_extruder_temp" data-val="215" ${!ctx.online ? "disabled" : ""}>PLA</button>
                  <button type="button" class="icon-btn" data-act="quick-num" data-key="target_extruder_temp" data-val="240" ${!ctx.online ? "disabled" : ""}>PETG</button>
                </div>
              </div>
              <div class="row">
                <span style="font-size:0.84rem;">♨️ Bed Target (°C)</span>
                <div style="display:flex;gap:5px;align-items:center;">
                  <input type="number" min="0" max="130" style="width:70px;" value="${escHtml(bedTarget ? bedTarget.state : 0)}" data-act="set-num" data-key="target_bed_temp" ${!ctx.online ? "disabled" : ""} />
                  <button type="button" class="icon-btn" data-act="quick-num" data-key="target_bed_temp" data-val="0" ${!ctx.online ? "disabled" : ""}>Off</button>
                  <button type="button" class="icon-btn" data-act="quick-num" data-key="target_bed_temp" data-val="60" ${!ctx.online ? "disabled" : ""}>60°</button>
                  <button type="button" class="icon-btn" data-act="quick-num" data-key="target_bed_temp" data-val="80" ${!ctx.online ? "disabled" : ""}>80°</button>
                </div>
              </div>
              ${
                filtInt || filtExt
                  ? `<div class="row" style="padding-top:8px;border-top:1px solid var(--ff-border);">
                      ${filtInt ? `<button type="button" class="icon-btn ${filtInt.state === "on" ? "on" : ""}" data-act="toggle-switch" data-key="filtration_internal" ${!ctx.online ? "disabled" : ""}>🌬️ Internal Filter</button>` : ""}
                      ${filtExt ? `<button type="button" class="icon-btn ${filtExt.state === "on" ? "on" : ""}" data-act="toggle-switch" data-key="filtration_external" ${!ctx.online ? "disabled" : ""}>💨 External Exhaust</button>` : ""}
                    </div>`
                  : ""
              }
            </div>`
          : ""
      }
      ${
        showTuning
          ? `<div class="section">
              <div class="sec-title"><span>🎛️ Live Print Tuning</span></div>
              <div class="row">
                <span style="font-size:0.84rem;min-width:110px;">⚡ Speed (${escHtml(speedNum ? speedNum.state : 100)}%)</span>
                <input type="range" min="10" max="200" step="5" value="${escHtml(speedNum ? speedNum.state : 100)}" data-act="set-num" data-key="print_speed_pct" ${!ctx.online ? "disabled" : ""} />
              </div>
              <div class="row">
                <span style="font-size:0.84rem;min-width:110px;">🌀 Fan (${escHtml(fanNum ? fanNum.state : 0)}%)</span>
                <input type="range" min="0" max="100" step="5" value="${escHtml(fanNum ? fanNum.state : 0)}" data-act="set-num" data-key="cooling_fan_pct" ${!ctx.online ? "disabled" : ""} />
              </div>
              <div class="row">
                <span style="font-size:0.84rem;">📏 Z-Offset (mm)</span>
                <input type="number" min="-2" max="2" step="0.005" style="width:88px;" value="${escHtml(zNum ? zNum.state : 0)}" data-act="set-num" data-key="z_offset" ${!ctx.online ? "disabled" : ""} />
              </div>
            </div>`
          : ""
      }
    `;
  }

  _htmlJogAndCalibration(ctx, { showJog = true, showCalibration = true, showConsole = false } = {}) {
    const jogSel = ctx.byKey.jog_step;
    const stepMm = (jogSel && jogSel.attributes.step_mm) || 10;
    const coords = (ctx.byKey.coordinates && ctx.byKey.coordinates.state) || "X:0 Y:0 Z:0";
    const gcodeResp = (ctx.byKey.gcode_response && ctx.byKey.gcode_response.state) || "";

    return `
      ${
        showJog
          ? `<div class="section">
              <div class="sec-title">
                <span>🕹️ XYZ Motion & Homing</span>
                <span>${escHtml(coords)}</span>
              </div>
              <div class="jog-layout">
                <div class="xy-pad">
                  <div></div>
                  <button type="button" class="jog-btn" data-act="jog" data-axis="y" data-dir="1" ${!ctx.online ? "disabled" : ""}>Y+</button>
                  <div></div>
                  <button type="button" class="jog-btn" data-act="jog" data-axis="x" data-dir="-1" ${!ctx.online ? "disabled" : ""}>X-</button>
                  <button type="button" class="jog-btn" data-act="press-btn" data-key="home_axes" ${!ctx.online ? "disabled" : ""} title="Home XYZ">🏠</button>
                  <button type="button" class="jog-btn" data-act="jog" data-axis="x" data-dir="1" ${!ctx.online ? "disabled" : ""}>X+</button>
                  <div></div>
                  <button type="button" class="jog-btn" data-act="jog" data-axis="y" data-dir="-1" ${!ctx.online ? "disabled" : ""}>Y-</button>
                  <div></div>
                </div>
                <div class="z-pad">
                  <button type="button" class="jog-btn" data-act="jog" data-axis="z" data-dir="-1" ${!ctx.online ? "disabled" : ""}>Z▲</button>
                  ${
                    jogSel
                      ? `<select data-act="set-select" data-key="jog_step" style="width:74px;text-align:center;">
                          ${(jogSel.attributes.options || ["1 mm", "10 mm", "50 mm", "100 mm"]).map((o) => `<option value="${escHtml(o)}" ${jogSel.state === o ? "selected" : ""}>${escHtml(o)}</option>`).join("")}
                        </select>`
                      : `<span>${stepMm}mm</span>`
                  }
                  <button type="button" class="jog-btn" data-act="jog" data-axis="z" data-dir="1" ${!ctx.online ? "disabled" : ""}>Z▼</button>
                </div>
              </div>
              ${
                showCalibration
                  ? `<div class="row" style="margin-top:10px;padding-top:8px;border-top:1px solid var(--ff-border);">
                      <button type="button" class="icon-btn" data-act="press-btn" data-key="calibrate_bed" ${!ctx.online ? "disabled" : ""}>📐 Bed Leveling</button>
                      <button type="button" class="icon-btn" data-act="press-btn" data-key="calibrate_vibration" ${!ctx.online ? "disabled" : ""}>〰️ Vibration Cal</button>
                    </div>`
                  : ""
              }
            </div>`
          : ""
      }
      ${
        showConsole && ctx.mod.gcode_console
          ? `<div class="section">
              <div class="sec-title"><span>💻 Raw TCP G-Code Console (:8899)</span></div>
              <div class="row">
                <input type="text" id="gcodeCmdInput" placeholder="e.g. M115 or M105" style="flex:1;" ${!ctx.online ? "disabled" : ""} />
                <button type="button" class="icon-btn primary" data-act="send-gcode" ${!ctx.online ? "disabled" : ""}>Send</button>
              </div>
              ${
                gcodeResp && gcodeResp !== "Idle"
                  ? `<pre style="margin:8px 0 0;padding:8px;border-radius:8px;background:var(--ff-code-bg);color:var(--ff-text);font-size:0.75rem;overflow-x:auto;white-space:pre-wrap;">${escHtml(gcodeResp)}</pre>`
                  : ""
              }
            </div>`
          : ""
      }
    `;
  }

  _htmlFilesAndUpdates(ctx, { showToolMapping = true, showPrintOptions = true, showUpload = true, showThumbnail = false } = {}) {
    const fileSel = ctx.byKey.selected_gcode_file;
    const selectedFile = (fileSel && fileSel.state) || ctx.statusAttrs.selected_file || "";
    const details = ctx.statusAttrs.gcode_details || [];
    const matchedDetail = details.find((d) => d.gcodeFileName === selectedFile);
    const toolDatas = (matchedDetail && matchedDetail.gcodeToolDatas) || [];

    const lvlSw = ctx.byKey.print_leveling;
    const flowSw = ctx.byKey.print_flow;
    const inspSw = ctx.byKey.print_inspection;
    const thumbSt = ctx.byKey.thumbnail;

    return `
      ${
        ctx.mod.files
          ? `<div class="section">
              <div class="sec-title"><span>📂 Print Files${ctx.hasIfs ? " & Multi-Color Mapping" : ""}</span></div>
              ${
                showThumbnail && thumbSt && thumbSt.attributes.entity_picture
                  ? `<div style="text-align:center;margin-bottom:8px;">
                      <img src="${escHtml(thumbSt.attributes.entity_picture)}" alt="Preview" style="max-height:130px;border-radius:10px;border:1px solid var(--ff-border);" />
                    </div>`
                  : ""
              }
              <div class="row">
                ${
                  fileSel
                    ? `<select data-act="set-select" data-key="selected_gcode_file" style="flex:1;min-width:160px;">
                        ${(fileSel.attributes.options || ["No files"]).map((f) => `<option value="${escHtml(f)}" ${fileSel.state === f ? "selected" : ""}>${escHtml(f)}</option>`).join("")}
                      </select>`
                    : `<span>No files available</span>`
                }
                <button type="button" class="icon-btn primary" data-act="start-print" ${!ctx.online || !selectedFile || selectedFile === "No files" ? "disabled" : ""}>🚀 Start Print</button>
              </div>
              ${
                ctx.hasIfs && showToolMapping && toolDatas.length > 0
                  ? `<div style="margin-top:10px;padding-top:8px;border-top:1px solid var(--ff-border);">
                      <div style="font-size:0.75rem;color:var(--ff-muted);margin-bottom:6px;">File Extruder Tool → IFS Slot Mapping:</div>
                      ${toolDatas
                        .map((td, idx) => {
                          const tid = td.toolId ?? idx;
                          const defSlot = this._toolMappings[tid] || Math.min(4, (idx % 4) + 1);
                          return `
                            <div class="row" style="margin-bottom:4px;font-size:0.82rem;">
                              <span style="display:flex;align-items:center;gap:6px;">
                                <span style="width:14px;height:14px;border-radius:50%;background:${escHtml(td.materialColor || "#fff")};display:inline-block;border:1px solid var(--ff-swatch-border);"></span>
                                Tool ${tid + 1} (${escHtml(td.materialName || "Filament")})
                              </span>
                              <select data-act="map-tool" data-tool="${tid}">
                                ${[1, 2, 3, 4].map((s) => `<option value="${s}" ${Number(defSlot) === s ? "selected" : ""}>IFS Slot ${s}</option>`).join("")}
                              </select>
                            </div>
                          `;
                        })
                        .join("")}
                    </div>`
                  : ""
              }
              ${
                showPrintOptions
                  ? `<div class="row" style="margin-top:10px;">
                      ${lvlSw ? `<button type="button" class="icon-btn ${lvlSw.state === "on" ? "on" : ""}" data-act="toggle-switch" data-key="print_leveling">📐 Leveling</button>` : ""}
                      ${flowSw ? `<button type="button" class="icon-btn ${flowSw.state === "on" ? "on" : ""}" data-act="toggle-switch" data-key="print_flow">💧 Flow Cal</button>` : ""}
                      ${inspSw ? `<button type="button" class="icon-btn ${inspSw.state === "on" ? "on" : ""}" data-act="toggle-switch" data-key="print_inspection">🔍 1st Layer</button>` : ""}
                    </div>`
                  : ""
              }
              ${
                showUpload
                  ? `<div style="margin-top:10px;padding-top:8px;border-top:1px solid var(--ff-border);">
                      <div class="row">
                        <input type="file" id="uploadFileInput" accept=".gcode,.3mf,.gx" style="font-size:0.78rem;flex:1;" ${!ctx.online ? "disabled" : ""} />
                        <button type="button" class="icon-btn" data-act="upload-browser-file" data-print="0" ${!ctx.online ? "disabled" : ""}>⬆️ Upload</button>
                        <button type="button" class="icon-btn primary" data-act="upload-browser-file" data-print="1" ${!ctx.online ? "disabled" : ""}>⬆️ & Print</button>
                      </div>
                      ${this._uploadStatus ? `<div style="font-size:0.76rem;color:var(--ff-muted);margin-top:4px;">${escHtml(this._uploadStatus)}</div>` : ""}
                    </div>`
                  : ""
              }
            </div>`
          : ""
      }
    `;
  }

  _htmlLifetimeStats(ctx) {
    const hrs = ctx.byKey.total_print_time;
    const fil = ctx.byKey.total_filament;
    const disk = ctx.byKey.free_disk_space;
    const noz = ctx.byKey.nozzle_model;
    return `
      <div class="section">
        <div class="sec-title">
          <span>📊 Machine Info (${escHtml(ctx.modelLabel)})</span>
          ${ctx.statusAttrs.device_url ? `<a href="${escHtml(ctx.statusAttrs.device_url)}" target="_blank" rel="noopener" style="color:var(--ff-accent);text-decoration:none;">🐋 Orca Device Page ↗</a>` : ""}
        </div>
        <div class="metrics-grid">
          <div class="metric"><div class="metric-lbl">Lifetime Hours</div><div class="metric-val">${escHtml(hrs ? `${hrs.state} h` : "--")}</div></div>
          <div class="metric"><div class="metric-lbl">Lifetime Filament</div><div class="metric-val">${escHtml(fil ? `${fil.state} m` : "--")}</div></div>
          <div class="metric"><div class="metric-lbl">Free Storage</div><div class="metric-val">${escHtml(disk ? `${disk.state} GB` : "--")}</div></div>
          <div class="metric"><div class="metric-lbl">Nozzle</div><div class="metric-val">${escHtml(noz ? noz.state : "--")}</div></div>
        </div>
      </div>
    `;
  }

  _bindActions(rootEl, ctx) {
    if (!rootEl || !ctx) return;

    rootEl.querySelectorAll("[data-act]").forEach((el) => {
      const act = el.dataset.act;
      if (act === "press-btn") {
        el.onclick = () => this._pressButton(ctx, el.dataset.key);
      } else if (act === "toggle-switch") {
        el.onclick = () => this._toggleSwitch(ctx, el.dataset.key);
      } else if (act === "smart-power") {
        el.onclick = () => {
          const powerSt = ctx.byKey.safe_power;
          if (!powerSt) return;
          const powerOn = powerSt.state === "on";
          if (!powerOn) {
            this._hass.callService("switch", "turn_on", { entity_id: powerSt.entity_id });
            return;
          }
          const reason = getPowerOffSafetyReason(ctx);
          if (reason) {
            renderPowerOffSafetyModal(
              this.shadowRoot.getElementById("modalMount"),
              this._hass,
              ctx,
              reason
            );
          } else {
            this._hass.callService("switch", "turn_off", { entity_id: powerSt.entity_id });
          }
        };
      } else if (act === "open-media") {
        el.onclick = () => navigateToPath("/media-browser");
      } else if (act === "toggle-ext-switch") {
        el.onclick = () => {
          if (el.dataset.entity) this._hass.callService("switch", "toggle", { entity_id: el.dataset.entity });
        };
      } else if (act === "quick-num") {
        el.onclick = () => this._setNumber(ctx, el.dataset.key, Number(el.dataset.val));
      } else if (act === "set-num") {
        el.onchange = () => this._setNumber(ctx, el.dataset.key, Number(el.value));
      } else if (act === "set-select") {
        el.onchange = () => this._selectOption(ctx, el.dataset.key, el.value);
      } else if (act === "jog") {
        el.onclick = () => {
          const step = Number((ctx.byKey.jog_step && ctx.byKey.jog_step.attributes.step_mm) || 10);
          this._hass.callService("flashforge", "jog", {
            entry_id: ctx.entryId,
            axis: el.dataset.axis,
            distance: step * Number(el.dataset.dir || 1),
          });
        };
      } else if (act === "send-gcode") {
        el.onclick = () => {
          const inp = rootEl.querySelector("#gcodeCmdInput");
          if (inp && inp.value.trim()) {
            this._hass.callService("flashforge", "send_gcode", {
              entry_id: ctx.entryId,
              command: inp.value.trim(),
            });
            inp.value = "";
          }
        };
      } else if (act === "map-tool") {
        el.onchange = () => { this._toolMappings[Number(el.dataset.tool)] = Number(el.value); };
      } else if (act === "start-print") {
        el.onclick = () => {
          const fileSel = ctx.byKey.selected_gcode_file;
          const filename = (fileSel && fileSel.state) || ctx.statusAttrs.selected_file;
          const payload = { entry_id: ctx.entryId, filename };
          if (Object.keys(this._toolMappings).length > 0) payload.tool_mappings = this._toolMappings;
          this._hass.callService("flashforge", "start_print", payload);
        };
      } else if (act === "upload-browser-file") {
        el.onclick = async () => {
          const inp = rootEl.querySelector("#uploadFileInput");
          const file = inp && inp.files && inp.files[0];
          if (!file) { this._uploadStatus = "Select a .gcode or .3mf file first."; this._forceRender(); return; }
          this._uploadStatus = `Uploading ${file.name}...`;
          this._forceRender();
          const fd = new FormData();
          fd.append("entry_id", ctx.entryId);
          fd.append("print_now", el.dataset.print === "1" ? "true" : "false");
          fd.append("file", file, file.name);
          try {
            const resp = await this._hass.fetchWithAuth(`${FF_API_BASE}/upload`, { method: "POST", body: fd });
            const data = await resp.json();
            this._uploadStatus = data.ok
              ? `✅ Uploaded ${file.name}${el.dataset.print === "1" ? " & started print!" : "!"}`
              : `❌ ${data.error || "Upload failed"}`;
          } catch (err) {
            this._uploadStatus = `❌ Upload error: ${err}`;
          }
          this._forceRender();
        };
      } else if (act === "open-picker") {
        el.onclick = () => this._openSpoolPickerModal(ctx, Number(el.dataset.slot || 1));
      } else if (act === "switch-tab") {
        el.onclick = () => { this._activeTab = el.dataset.tab; this._forceRender(); };
      }
    });
  }

  /* ---- Inline Spool Picker Modal (Light/Dark + HTTPS QR Link + optional ESPHome NFC) ---- */

  async _openSpoolPickerModal(ctx, slot) {
    this._pickerOpen = true;
    this._pickerSlot = slot;
    this._pickerBindUid = "";
    this._pickerBanner = { kind: "info", text: "Loading spool inventory..." };
    this._renderPickerModal(ctx);

    try {
      const resp = await this._hass.fetchWithAuth(
        `${FF_API_BASE}/spool_action?entry_id=${encodeURIComponent(ctx.entryId)}&refresh=1&active_slot=${slot}`
      );
      this._pickerState = await resp.json();
      this._lastSeenTagTs =
        (this._pickerState.last_scanned_tag && this._pickerState.last_scanned_tag.timestamp) || 0;
      const curSlotObj = (this._pickerState.slots || []).find((s) => s.slot === slot);
      this._pickerSelectedSpool = curSlotObj && curSlotObj.assigned_spool ? curSlotObj.assigned_spool.id : null;
      this._pickerBanner = null;
    } catch (err) {
      this._pickerBanner = { kind: "err", text: `Failed loading inventory: ${err}` };
    }
    this._renderPickerModal(ctx);

    if (this._pickerPollTimer) clearInterval(this._pickerPollTimer);
    if (ctx.mod.esphome_nfc) {
      this._pickerPollTimer = setInterval(async () => {
        if (!this._pickerOpen) return;
        try {
          const r = await this._hass.fetchWithAuth(
            `${FF_API_BASE}/spool_action?entry_id=${encodeURIComponent(ctx.entryId)}&active_slot=${this._pickerSlot}`
          );
          if (!r.ok) return;
          const fresh = await r.json();
          if (fresh.last_scanned_tag && fresh.last_scanned_tag.timestamp > this._lastSeenTagTs) {
            this._lastSeenTagTs = fresh.last_scanned_tag.timestamp;
            this._pickerState = fresh;
            const scan = fresh.last_scanned_tag;
            if (scan.matched_spool) {
              this._pickerSelectedSpool = scan.matched_spool.id;
              this._pickerBanner = { kind: "ok", text: `ESPHome NFC matched Spool #${scan.matched_spool.id}!` };
            } else {
              this._pickerBindUid = scan.uid;
              this._pickerBanner = { kind: "warn", text: `New ESPHome NFC tag (${scan.uid}). Select a spool & tap Bind & Assign.` };
            }
            this._renderPickerModal(ctx);
          }
        } catch (_e) {}
      }, 2500);
    }
  }

  _closeSpoolPickerModal() {
    this._pickerOpen = false;
    this._stopQrScanner();
    if (this._pickerPollTimer) { clearInterval(this._pickerPollTimer); this._pickerPollTimer = null; }
    const modalMount = this.shadowRoot.getElementById("modalMount");
    if (modalMount) modalMount.innerHTML = "";
  }

  async _pickerPost(ctx, payload) {
    const resp = await this._hass.fetchWithAuth(`${FF_API_BASE}/spool_action`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ entry_id: ctx.entryId, ...payload }),
    });
    return await resp.json();
  }

  _stopQrScanner() {
    if (this._qrRaf) cancelAnimationFrame(this._qrRaf);
    this._qrRaf = null;
    if (this._qrStream) { this._qrStream.getTracks().forEach((t) => t.stop()); this._qrStream = null; }
  }

  _renderPickerModal(ctx) {
    const mount = this.shadowRoot.getElementById("modalMount");
    if (!mount) return;
    if (!this._pickerOpen) { mount.innerHTML = ""; return; }

    const st = this._pickerState || { slots: [], spools: [], provider_label: "Spoolman" };
    const providerLabel = st.provider_label || ctx.statusAttrs.provider_label || "Spoolman";
    const q = this._pickerSearch.trim().toLowerCase();
    const filtered = (st.spools || []).filter((sp) => {
      if (!q) return true;
      return `#${sp.id} ${sp.vendor} ${sp.material} ${sp.name} ${sp.location}`.toLowerCase().includes(q);
    });

    const slotNums = Array.from({ length: ctx.slotCount }, (_, i) => i + 1);
    const httpsQrUrl = (ctx.statusAttrs.picker_https_url || "").replace("slot=1", `slot=${this._pickerSlot}`);
    const isSecure = Boolean(window.isSecureContext);

    mount.innerHTML = `
      <div class="modal-backdrop" id="pickerBackdrop">
        <div class="modal-card">
          <div class="hdr" style="margin-bottom:8px;">
            <div class="hdr-title">🧵 ${ctx.slotCount > 1 ? `Slot ${this._pickerSlot}` : "Active Spool"} — ${escHtml(providerLabel)}</div>
            <button type="button" class="icon-btn" id="pickerCloseBtn">✕</button>
          </div>

          ${
            ctx.slotCount > 1
              ? `<div class="tabs">
                  ${slotNums.map((s) => `<button type="button" class="tab ${this._pickerSlot === s ? "active" : ""}" data-pslot="${s}">Slot ${s}</button>`).join("")}
                </div>`
              : ""
          }

          ${this._pickerBanner ? `<div class="banner ${escHtml(this._pickerBanner.kind)}">${escHtml(this._pickerBanner.text)}</div>` : ""}

          <div class="row" style="margin-bottom:8px;">
            ${
              !isSecure && httpsQrUrl.startsWith("https://")
                ? `<a class="icon-btn primary" href="${escHtml(httpsQrUrl)}" target="_blank" rel="noopener" style="flex:1;justify-content:center;">📷 Scan QR (HTTPS ↗)</a>`
                : `<button type="button" class="icon-btn" id="pickerQrBtn" style="flex:1;justify-content:center;">📷 Scan QR</button>`
            }
            ${
              ctx.mod.esphome_nfc
                ? `<button type="button" class="icon-btn" id="pickerNfcBtn" style="flex:1;justify-content:center;">📡 ESPHome NFC</button>`
                : ""
            }
            <button type="button" class="icon-btn" id="pickerRefreshBtn">🔄 Refresh</button>
          </div>

          <div id="pickerQrArea" style="display:none;margin-bottom:8px;">
            <video id="pickerQrVideo" playsinline muted style="width:100%;max-height:210px;border-radius:10px;background:#000;object-fit:cover;"></video>
            ${
              httpsQrUrl.startsWith("https://")
                ? `<div style="margin-top:6px;text-align:center;"><a href="${escHtml(httpsQrUrl)}" target="_blank" rel="noopener" style="color:var(--ff-accent);font-size:0.8rem;font-weight:700;text-decoration:none;">📷 Open External HTTPS QR Scanner ↗</a></div>`
                : ""
            }
            <div class="row" style="margin-top:6px;">
              <input type="text" id="pickerManualQr" placeholder="Or paste WEB+SPOOLMAN:S-12" style="flex:1;" />
              <button type="button" class="icon-btn primary" id="pickerManualQrBtn">Match</button>
            </div>
          </div>

          ${
            ctx.mod.esphome_nfc
              ? `<div id="pickerNfcArea" style="display:none;margin-bottom:8px;" class="banner info">
                  <div>Tap a spool tag on your ESPHome NFC reader, or enter UID manually:</div>
                  <div class="row" style="margin-top:6px;">
                    <input type="text" id="pickerManualUid" placeholder="NFC UID (e.g. 04:A1:B2...)" style="flex:1;" />
                    <button type="button" class="icon-btn primary" id="pickerManualUidBtn">Lookup</button>
                  </div>
                </div>`
              : ""
          }

          <input type="text" id="pickerSearchInp" placeholder="🔍 Search by #ID, vendor, material, color name..." value="${escHtml(this._pickerSearch)}" style="width:100%;box-sizing:border-box;" />

          <div class="spool-list">
            ${
              filtered.length
                ? filtered
                    .map(
                      (sp) => `
                    <div class="spool-row ${this._pickerSelectedSpool === sp.id ? "selected" : ""}" data-spoolid="${sp.id}">
                      <span class="swatch" style="background:${escHtml(sp.color_hex || "#fff")}"></span>
                      <div style="flex:1;min-width:0;">
                        <div class="spool-row-title">#${sp.id} — ${escHtml(sp.vendor)} ${escHtml(sp.material)} (${escHtml(sp.name)})</div>
                        <div class="spool-row-sub">
                          ⚖️ ${sp.remaining_weight != null ? `${sp.remaining_weight}g` : "N/A"}
                          ${sp.remaining_length_m != null ? `(${sp.remaining_length_m}m)` : ""}
                          ${sp.location ? ` • 📍 ${escHtml(sp.location)}` : ""}
                        </div>
                      </div>
                    </div>`
                    )
                    .join("")
                : `<div style="padding:14px;text-align:center;color:var(--ff-muted);font-size:0.84rem;">No matching spools found.</div>`
            }
          </div>

          ${
            st.spoolman_create_url
              ? `<div class="row" style="font-size:0.8rem;margin-bottom:10px;">
                  <span style="color:var(--ff-muted);">Spool not in library yet?</span>
                  <a href="${escHtml(st.spoolman_create_url)}" target="_blank" rel="noopener" style="color:var(--ff-accent);font-weight:700;text-decoration:none;">➕ Open ${escHtml(providerLabel)} ↗</a>
                </div>`
              : ""
          }

          <div class="row">
            <button type="button" class="icon-btn primary" id="pickerAssignBtn" style="flex:1;justify-content:center;padding:10px;">
              ${this._pickerBindUid ? `🔗 Bind NFC & Assign` : `✅ Assign to ${ctx.slotCount > 1 ? `Slot ${this._pickerSlot}` : "Printer"}`}
            </button>
            <button type="button" class="icon-btn danger" id="pickerClearBtn" style="padding:10px;">Clear</button>
          </div>
        </div>
      </div>
    `;

    mount.querySelector("#pickerBackdrop").onclick = (ev) => {
      if (ev.target.id === "pickerBackdrop") this._closeSpoolPickerModal();
    };
    mount.querySelector("#pickerCloseBtn").onclick = () => this._closeSpoolPickerModal();

    mount.querySelectorAll("[data-pslot]").forEach((btn) => {
      btn.onclick = () => { this._pickerSlot = Number(btn.dataset.pslot); this._renderPickerModal(ctx); };
    });

    mount.querySelectorAll("[data-spoolid]").forEach((row) => {
      row.onclick = () => { this._pickerSelectedSpool = Number(row.dataset.spoolid); this._renderPickerModal(ctx); };
    });

    const searchInp = mount.querySelector("#pickerSearchInp");
    searchInp.oninput = () => {
      this._pickerSearch = searchInp.value;
      const pos = searchInp.selectionStart;
      this._renderPickerModal(ctx);
      const nextInp = mount.querySelector("#pickerSearchInp");
      if (nextInp) { nextInp.focus(); nextInp.setSelectionRange(pos, pos); }
    };

    mount.querySelector("#pickerRefreshBtn").onclick = async () => {
      this._pickerBanner = { kind: "info", text: "Refreshing inventory..." };
      this._renderPickerModal(ctx);
      const res = await this._pickerPost(ctx, { action: "refresh" });
      if (res.state) this._pickerState = res.state;
      this._pickerBanner = { kind: "ok", text: "Inventory refreshed!" };
      this._renderPickerModal(ctx);
    };

    mount.querySelector("#pickerAssignBtn").onclick = async () => {
      if (!this._pickerSelectedSpool) {
        this._pickerBanner = { kind: "warn", text: "Select a spool first." };
        this._renderPickerModal(ctx);
        return;
      }
      const res = await this._pickerPost(ctx, {
        action: "assign",
        slot: this._pickerSlot,
        spool_id: this._pickerSelectedSpool,
        bind_uid: this._pickerBindUid || undefined,
      });
      if (res.ok) this._closeSpoolPickerModal();
      else { this._pickerBanner = { kind: "err", text: res.error || "Failed assigning spool." }; this._renderPickerModal(ctx); }
    };

    mount.querySelector("#pickerClearBtn").onclick = async () => {
      await this._pickerPost(ctx, { action: "unassign", slot: this._pickerSlot });
      this._closeSpoolPickerModal();
    };

    const handleQrText = async (rawText) => {
      this._stopQrScanner();
      const res = await this._pickerPost(ctx, { action: "parse_qr", qr: rawText });
      if (res.ok && res.spool) {
        this._pickerSelectedSpool = res.spool.id;
        this._pickerBanner = { kind: "ok", text: `QR matched Spool #${res.spool.id}: ${res.spool.vendor} ${res.spool.material}! Tap Assign.` };
      } else {
        this._pickerBanner = { kind: "err", text: res.error || "Unrecognized QR code." };
      }
      this._renderPickerModal(ctx);
    };

    const qrBtn = mount.querySelector("#pickerQrBtn");
    if (qrBtn) {
      qrBtn.onclick = async () => {
        const area = mount.querySelector("#pickerQrArea");
        if (area.style.display !== "none") { this._stopQrScanner(); area.style.display = "none"; return; }
        area.style.display = "block";
        const video = mount.querySelector("#pickerQrVideo");
        try {
          this._qrStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } });
          video.srcObject = this._qrStream;
          await video.play();
          if ("BarcodeDetector" in window) {
            const detector = new BarcodeDetector({ formats: ["qr_code"] });
            const scanLoop = async () => {
              if (!this._qrStream) return;
              if (video.readyState === video.HAVE_ENOUGH_DATA) {
                try {
                  const barcodes = await detector.detect(video);
                  if (barcodes.length > 0 && barcodes[0].rawValue) { await handleQrText(barcodes[0].rawValue); return; }
                } catch (_e) {}
              }
              this._qrRaf = requestAnimationFrame(scanLoop);
            };
            this._qrRaf = requestAnimationFrame(scanLoop);
          }
        } catch (_err) {
          this._pickerBanner = { kind: "warn", text: "Camera unavailable on HTTP — use the External HTTPS QR link or paste the code below." };
          this._renderPickerModal(ctx);
        }
      };
    }

    const manQrBtn = mount.querySelector("#pickerManualQrBtn");
    if (manQrBtn) {
      manQrBtn.onclick = () => {
        const v = mount.querySelector("#pickerManualQr").value.trim();
        if (v) handleQrText(v);
      };
    }

    const nfcBtn = mount.querySelector("#pickerNfcBtn");
    if (nfcBtn) {
      nfcBtn.onclick = () => {
        const area = mount.querySelector("#pickerNfcArea");
        area.style.display = area.style.display === "none" ? "block" : "none";
      };
    }

    const uidBtn = mount.querySelector("#pickerManualUidBtn");
    if (uidBtn) {
      uidBtn.onclick = async () => {
        const uid = mount.querySelector("#pickerManualUid").value.trim();
        if (!uid) return;
        const res = await this._pickerPost(ctx, { action: "scan_nfc", uid, slot: this._pickerSlot });
        if (res.state) this._pickerState = res.state;
        if (res.scan && res.scan.matched_spool) {
          this._pickerSelectedSpool = res.scan.matched_spool.id;
          this._pickerBanner = { kind: "ok", text: `UID matched Spool #${res.scan.matched_spool.id}!` };
        } else if (res.scan) {
          this._pickerBindUid = res.scan.uid;
          this._pickerBanner = { kind: "warn", text: `UID ${res.scan.uid} not linked yet. Pick a spool to bind it.` };
        }
        this._renderPickerModal(ctx);
      };
    }
  }
}

/* -------------------------------------------------------------------------- */
/* 2. Complete All-in-One Card (`flashforge-card`)                            */
/* -------------------------------------------------------------------------- */

const COMPLETE_DEFAULTS = {
  title: "",
  entry_id: "",
  layout_mode: "tabs",
  show_header_power: true,
  show_progress: true,
  show_camera: true,
  show_recording: true,
  show_timelapse: true,
  show_obico: true,
  show_ifs: true,
  show_temperatures: true,
  show_tuning: true,
  show_jog: true,
  show_files: true,
  show_gcode_console: true,
  show_lifetime_stats: true,
};

class FlashForgeCompleteCard extends FlashForgeCardBase {
  static getConfigElement() { return document.createElement("flashforge-card-editor"); }
  static getStubConfig() { return { ...COMPLETE_DEFAULTS }; }
  setConfig(config) { this._config = { ...COMPLETE_DEFAULTS, ...(config || {}) }; this._forceRender(); }
  getCardSize() { return 8; }

  _renderCard(ctx) {
    const topMount = this.shadowRoot.getElementById("topMount");
    const bodyMount = this.shadowRoot.getElementById("bodyMount");
    if (!ctx) {
      this._updateCameraSection(null, { visible: false });
      topMount.innerHTML = `<div style="padding:12px;color:var(--ff-muted);">No FlashForge integration detected yet.</div>`;
      bodyMount.innerHTML = "";
      return;
    }

    const c = this._config;
    topMount.innerHTML =
      this._htmlHeader(ctx, c.title, c.show_header_power) +
      (c.show_progress ? this._htmlProgress(ctx) : "");

    this._updateCameraSection(ctx, { visible: Boolean(c.show_camera), showPills: true });

    const isTabbed = c.layout_mode !== "stacked";
    const tabsHtml = isTabbed
      ? `<div class="tabs">
          <button type="button" class="tab ${this._activeTab === "overview" ? "active" : ""}" data-act="switch-tab" data-tab="overview">🧵 Filament & AI</button>
          <button type="button" class="tab ${this._activeTab === "controls" ? "active" : ""}" data-act="switch-tab" data-tab="controls">🎛️ Controls & Jog</button>
          <button type="button" class="tab ${this._activeTab === "files" ? "active" : ""}" data-act="switch-tab" data-tab="files">📂 Files & System</button>
        </div>`
      : "";

    const showOv = !isTabbed || this._activeTab === "overview";
    const showCt = !isTabbed || this._activeTab === "controls";
    const showFl = !isTabbed || this._activeTab === "files";

    bodyMount.innerHTML = `
      ${tabsHtml}
      ${showOv && c.show_obico ? this._htmlObicoBar(ctx) : ""}
      ${showOv ? this._htmlRecordingAndTimelapseBar(ctx, { showTimelapse: c.show_timelapse, showRecording: c.show_recording }) : ""}
      ${showOv && c.show_ifs ? this._htmlIfsSection(ctx) : ""}
      ${showCt ? this._htmlTemperaturesAndTuning(ctx, { showTemps: c.show_temperatures, showTuning: c.show_tuning }) : ""}
      ${showCt ? this._htmlJogAndCalibration(ctx, { showJog: c.show_jog, showCalibration: c.show_jog, showConsole: c.show_gcode_console }) : ""}
      ${showFl ? this._htmlFilesAndUpdates(ctx, { showToolMapping: c.show_files, showPrintOptions: c.show_files, showUpload: c.show_files }) : ""}
      ${showFl && c.show_lifetime_stats ? this._htmlLifetimeStats(ctx) : ""}
    `;
    this._bindActions(topMount, ctx);
    this._bindActions(bodyMount, ctx);
  }
}

/* -------------------------------------------------------------------------- */
/* 3. Camera, Recording, Obico & Timelapse Card (`flashforge-camera-card`)    */
/* -------------------------------------------------------------------------- */

const CAMERA_CARD_DEFAULTS = {
  title: "",
  entry_id: "",
  default_feed: "auto",
  aspect_ratio: "16:9",
  show_feed_tabs: true,
  show_recording_controls: true,
  show_obico_controls: true,
  show_timelapse_controls: true,
};

class FlashForgeCameraCard extends FlashForgeCardBase {
  static getConfigElement() { return document.createElement("flashforge-camera-card-editor"); }
  static getStubConfig() { return { ...CAMERA_CARD_DEFAULTS }; }
  setConfig(config) { this._config = { ...CAMERA_CARD_DEFAULTS, ...(config || {}) }; this._forceRender(); }
  getCardSize() { return 5; }

  _renderCard(ctx) {
    const topMount = this.shadowRoot.getElementById("topMount");
    const bodyMount = this.shadowRoot.getElementById("bodyMount");
    if (!ctx) {
      this._updateCameraSection(null, { visible: false });
      topMount.innerHTML = `<div style="padding:12px;color:var(--ff-muted);">No FlashForge printer detected.</div>`;
      bodyMount.innerHTML = "";
      return;
    }
    const c = this._config;
    topMount.innerHTML = this._htmlHeader(ctx, c.title || `${ctx.printerName} — Camera`, false);
    this._updateCameraSection(ctx, {
      visible: true,
      showPills: Boolean(c.show_feed_tabs),
      defaultFeed: c.default_feed || "auto",
      aspect43: c.aspect_ratio === "4:3",
    });
    bodyMount.innerHTML =
      (c.show_obico_controls ? this._htmlObicoBar(ctx) : "") +
      this._htmlRecordingAndTimelapseBar(ctx, {
        showTimelapse: c.show_timelapse_controls,
        showRecording: c.show_recording_controls,
      });
    this._bindActions(topMount, ctx);
    this._bindActions(bodyMount, ctx);
  }
}

/* -------------------------------------------------------------------------- */
/* 4. IFS & Filament Station Card (`flashforge-ifs-card`)                     */
/* -------------------------------------------------------------------------- */

const IFS_CARD_DEFAULTS = {
  title: "",
  entry_id: "",
  show_ifs_status: true,
  show_load_unload_buttons: true,
  show_spoolman_weights: true,
};

class FlashForgeIfsCard extends FlashForgeCardBase {
  static getConfigElement() { return document.createElement("flashforge-ifs-card-editor"); }
  static getStubConfig() { return { ...IFS_CARD_DEFAULTS }; }
  setConfig(config) { this._config = { ...IFS_CARD_DEFAULTS, ...(config || {}) }; this._forceRender(); }
  getCardSize() { return 4; }

  _renderCard(ctx) {
    const topMount = this.shadowRoot.getElementById("topMount");
    const bodyMount = this.shadowRoot.getElementById("bodyMount");
    this._updateCameraSection(null, { visible: false });
    if (!ctx) {
      topMount.innerHTML = `<div style="padding:12px;color:var(--ff-muted);">No FlashForge printer detected.</div>`;
      bodyMount.innerHTML = "";
      return;
    }
    const c = this._config;
    topMount.innerHTML = this._htmlHeader(ctx, c.title || `${ctx.printerName} — Filament`, false);
    bodyMount.innerHTML = this._htmlIfsSection(ctx, {
      showStatus: c.show_ifs_status,
      showLoadUnload: c.show_load_unload_buttons,
      showWeights: c.show_spoolman_weights,
    });
    this._bindActions(topMount, ctx);
    this._bindActions(bodyMount, ctx);
  }
}

/* -------------------------------------------------------------------------- */
/* 5. Controls, Temps & Jog Card (`flashforge-controls-card`)                 */
/* -------------------------------------------------------------------------- */

const CONTROLS_CARD_DEFAULTS = {
  title: "",
  entry_id: "",
  show_power_and_light: true,
  show_job_buttons: true,
  show_temperatures: true,
  show_tuning: true,
  show_jog: true,
  show_calibration: true,
  show_gcode_console: false,
};

class FlashForgeControlsCard extends FlashForgeCardBase {
  static getConfigElement() { return document.createElement("flashforge-controls-card-editor"); }
  static getStubConfig() { return { ...CONTROLS_CARD_DEFAULTS }; }
  setConfig(config) { this._config = { ...CONTROLS_CARD_DEFAULTS, ...(config || {}) }; this._forceRender(); }
  getCardSize() { return 6; }

  _renderCard(ctx) {
    const topMount = this.shadowRoot.getElementById("topMount");
    const bodyMount = this.shadowRoot.getElementById("bodyMount");
    this._updateCameraSection(null, { visible: false });
    if (!ctx) {
      topMount.innerHTML = `<div style="padding:12px;color:var(--ff-muted);">No FlashForge printer detected.</div>`;
      bodyMount.innerHTML = "";
      return;
    }
    const c = this._config;
    topMount.innerHTML =
      this._htmlHeader(ctx, c.title || `${ctx.printerName} — Controls`, c.show_power_and_light) +
      (c.show_job_buttons ? this._htmlProgress(ctx) : "");
    bodyMount.innerHTML =
      this._htmlTemperaturesAndTuning(ctx, { showTemps: c.show_temperatures, showTuning: c.show_tuning }) +
      this._htmlJogAndCalibration(ctx, { showJog: c.show_jog, showCalibration: c.show_calibration, showConsole: c.show_gcode_console });
    this._bindActions(topMount, ctx);
    this._bindActions(bodyMount, ctx);
  }
}

/* -------------------------------------------------------------------------- */
/* 6. Files & Upload Card (`flashforge-files-card`)                           */
/* -------------------------------------------------------------------------- */

const FILES_CARD_DEFAULTS = {
  title: "",
  entry_id: "",
  show_thumbnail: true,
  show_tool_mapping: true,
  show_print_options: true,
  show_browser_upload: true,
};

class FlashForgeFilesCard extends FlashForgeCardBase {
  static getConfigElement() { return document.createElement("flashforge-files-card-editor"); }
  static getStubConfig() { return { ...FILES_CARD_DEFAULTS }; }
  setConfig(config) { this._config = { ...FILES_CARD_DEFAULTS, ...(config || {}) }; this._forceRender(); }
  getCardSize() { return 5; }

  _renderCard(ctx) {
    const topMount = this.shadowRoot.getElementById("topMount");
    const bodyMount = this.shadowRoot.getElementById("bodyMount");
    this._updateCameraSection(null, { visible: false });
    if (!ctx) {
      topMount.innerHTML = `<div style="padding:12px;color:var(--ff-muted);">No FlashForge printer detected.</div>`;
      bodyMount.innerHTML = "";
      return;
    }
    const c = this._config;
    topMount.innerHTML = this._htmlHeader(ctx, c.title || `${ctx.printerName} — Files`, false);
    bodyMount.innerHTML = this._htmlFilesAndUpdates(ctx, {
      showThumbnail: c.show_thumbnail,
      showToolMapping: c.show_tool_mapping,
      showPrintOptions: c.show_print_options,
      showUpload: c.show_browser_upload,
    });
    this._bindActions(topMount, ctx);
    this._bindActions(bodyMount, ctx);
  }
}

/* -------------------------------------------------------------------------- */
/* Declarative Visual Config Editor Factory                                   */
/* -------------------------------------------------------------------------- */

function createVisualEditorClass(defaults, fields) {
  return class extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._hass = null;
      this._config = { ...defaults };
    }
    setConfig(config) { this._config = { ...defaults, ...(config || {}) }; this._render(); }
    set hass(hass) {
      const dark = isDarkTheme(hass);
      const prevTheme = this.getAttribute("data-theme");
      this.setAttribute("data-theme", dark ? "dark" : "light");
      const first = !this._hass;
      this._hass = hass;
      if (first || prevTheme !== (dark ? "dark" : "light")) this._render();
    }
    _emit(updated) {
      this._config = updated;
      this.dispatchEvent(new CustomEvent("config-changed", { detail: { config: updated }, bubbles: true, composed: true }));
    }
    _render() {
      if (!this.shadowRoot) return;
      const printers = discoverFlashForgePrinters(this._hass);
      const dark = isDarkTheme(this._hass);

      this.shadowRoot.innerHTML = `
        <style>
          :host { color-scheme: ${dark ? "dark" : "light"}; }
          .ed { display:flex; flex-direction:column; gap:12px; padding:8px 2px; font-family:inherit; color:var(--primary-text-color, ${dark ? "#f1f5f9" : "#0f172a"}); }
          .field { display:flex; flex-direction:column; gap:4px; }
          .field label { font-size:0.84rem; font-weight:600; }
          .chk { display:flex; align-items:center; justify-content:space-between; gap:10px; padding:6px 10px; border-radius:8px; background:${dark ? "rgba(255,255,255,0.06)" : "rgba(15,23,42,0.05)"}; }
          input[type="text"], select { padding:8px 10px; border-radius:8px; border:1px solid var(--divider-color, ${dark ? "#3b4252" : "#cbd5e1"}); background:var(--card-background-color, ${dark ? "#1e222b" : "#ffffff"}); color:var(--primary-text-color, ${dark ? "#f1f5f9" : "#0f172a"}); font-size:0.9rem; }
          select option { background:var(--card-background-color, ${dark ? "#1e222b" : "#ffffff"}); color:var(--primary-text-color, ${dark ? "#f1f5f9" : "#0f172a"}); }
          input[type="checkbox"] { width:18px; height:18px; accent-color:var(--primary-color, #3b82f6); cursor:pointer; }
        </style>
        <div class="ed">
          <div class="field">
            <label>Custom Card Title (optional)</label>
            <input type="text" id="ed_title" value="${escHtml(this._config.title || "")}" placeholder="Auto (Printer Name)" />
          </div>
          ${
            printers.length > 1
              ? `<div class="field">
                  <label>FlashForge Printer</label>
                  <select id="ed_entry">
                    <option value="">Auto (First Printer)</option>
                    ${printers.map((p) => `<option value="${escHtml(p.entryId)}" ${this._config.entry_id === p.entryId ? "selected" : ""}>${escHtml(p.name)}</option>`).join("")}
                  </select>
                </div>`
              : ""
          }
          ${fields
            .map((f) => {
              if (f.type === "select") {
                return `
                  <div class="field">
                    <label>${escHtml(f.label)}</label>
                    <select data-fkey="${escHtml(f.key)}">
                      ${f.options.map((o) => `<option value="${escHtml(o.value)}" ${this._config[f.key] === o.value ? "selected" : ""}>${escHtml(o.label)}</option>`).join("")}
                    </select>
                  </div>`;
              }
              if (f.type === "text") {
                return `
                  <div class="field">
                    <label>${escHtml(f.label)}</label>
                    <input type="text" data-fkey="${escHtml(f.key)}" value="${escHtml(this._config[f.key] || "")}" placeholder="${escHtml(f.placeholder || "")}" />
                  </div>`;
              }
              return `
                <label class="chk">
                  <span>${escHtml(f.label)}</span>
                  <input type="checkbox" data-fkey="${escHtml(f.key)}" ${this._config[f.key] ? "checked" : ""} />
                </label>`;
            })
            .join("")}
        </div>
      `;

      const titleInp = this.shadowRoot.getElementById("ed_title");
      if (titleInp) titleInp.onchange = () => this._emit({ ...this._config, title: titleInp.value });
      const entrySel = this.shadowRoot.getElementById("ed_entry");
      if (entrySel) entrySel.onchange = () => this._emit({ ...this._config, entry_id: entrySel.value });
      this.shadowRoot.querySelectorAll("[data-fkey]").forEach((el) => {
        const key = el.dataset.fkey;
        el.onchange = () => {
          const val = el.type === "checkbox" ? el.checked : el.value;
          this._emit({ ...this._config, [key]: val });
        };
      });
    }
  };
}

/* -------------------------------------------------------------------------- */
/* Register Custom Elements & Lovelace Card Picker Metadata                   */
/* -------------------------------------------------------------------------- */

function defineOnce(tag, cls) {
  if (!customElements.get(tag)) customElements.define(tag, cls);
}

defineOnce("flashforge-mushroom-card", FlashForgeMushroomCard);
defineOnce(
  "flashforge-mushroom-card-editor",
  createVisualEditorClass(MUSHROOM_DEFAULTS, [
    {
      key: "tap_action",
      label: "Tap Action (Clicking the Card)",
      type: "select",
      options: [
        { value: "navigate", label: "Navigate to Dashboard Path" },
        { value: "more-info", label: "Open Printer Status More-Info" },
        { value: "none", label: "No Action" },
      ],
    },
    {
      key: "navigation_path",
      label: "Navigation Path (e.g. /lovelace/printer)",
      type: "text",
      placeholder: "/lovelace/printer",
    },
    { key: "show_action_buttons", label: "Show Quick Pause/Cancel (or Power) Buttons" },
    { key: "show_nozzle_chip", label: "Show Nozzle Temperature Chip" },
    { key: "show_bed_chip", label: "Show Bed Temperature Chip" },
    { key: "show_time_remaining_chip", label: "Show Time Remaining Chip" },
    { key: "show_layer_chip", label: "Show Layer Progress Chip" },
    { key: "show_filament_chip", label: "Show Active Filament Color Chip" },
  ])
);

defineOnce("flashforge-card", FlashForgeCompleteCard);
defineOnce(
  "flashforge-card-editor",
  createVisualEditorClass(COMPLETE_DEFAULTS, [
    {
      key: "layout_mode",
      label: "Card Layout Style",
      type: "select",
      options: [
        { value: "tabs", label: "Compact Tabs (Filament / Controls / Files)" },
        { value: "stacked", label: "Expanded Stacked View" },
      ],
    },
    { key: "show_header_power", label: "Show Safe Power & Chamber Light Buttons" },
    { key: "show_progress", label: "Show Progress, Percent & Time Remaining" },
    { key: "show_camera", label: "Show Camera (HD/SD Auto-Switch) / Obico / 3D Preview" },
    { key: "show_recording", label: "Show Full-Print Recording Controls (if enabled)" },
    { key: "show_obico", label: "Show Obico ML Controls (if enabled)" },
    { key: "show_timelapse", label: "Show Timelapse Controls (if enabled)" },
    { key: "show_ifs", label: "Show Filament / IFS & Spoolman Station" },
    { key: "show_temperatures", label: "Show Nozzle/Bed Temps & Filtration" },
    { key: "show_tuning", label: "Show Speed, Fan & Z-Offset Sliders" },
    { key: "show_jog", label: "Show XYZ Jog Pad & Calibration" },
    { key: "show_files", label: "Show Print Files, Multi-Color Mapping & Upload" },
    { key: "show_gcode_console", label: "Show Raw G-Code Console (if supported)" },
    { key: "show_lifetime_stats", label: "Show Lifetime Stats & OrcaSlicer Device Link" },
  ])
);

defineOnce("flashforge-camera-card", FlashForgeCameraCard);
defineOnce(
  "flashforge-camera-card-editor",
  createVisualEditorClass(CAMERA_CARD_DEFAULTS, [
    {
      key: "default_feed",
      label: "Default Video Feed",
      type: "select",
      options: [
        { value: "auto", label: "Auto (HD on LAN, SD Profile 1 when Remote)" },
        { value: "external", label: "External Main Camera (HD / Profile 0)" },
        { value: "remote", label: "External Remote Camera (SD / Profile 1)" },
        { value: "native", label: "Native Printer Camera" },
        { value: "obico", label: "Obico ML Annotated Stream" },
        { value: "thumbnail", label: "3D Model Preview Thumbnail" },
      ],
    },
    {
      key: "aspect_ratio",
      label: "Viewport Aspect Ratio",
      type: "select",
      options: [
        { value: "16:9", label: "16:9 Widescreen" },
        { value: "4:3", label: "4:3 Standard" },
      ],
    },
    { key: "show_feed_tabs", label: "Show Feed Switcher & ONVIF Refresh Pills" },
    { key: "show_recording_controls", label: "Show Full-Print Recording Controls" },
    { key: "show_obico_controls", label: "Show Obico ML Guard Controls" },
    { key: "show_timelapse_controls", label: "Show Timelapse Studio Controls" },
  ])
);

defineOnce("flashforge-ifs-card", FlashForgeIfsCard);
defineOnce(
  "flashforge-ifs-card-editor",
  createVisualEditorClass(IFS_CARD_DEFAULTS, [
    { key: "show_ifs_status", label: "Show IFS State & Step Header" },
    { key: "show_load_unload_buttons", label: "Show Load / Unload Buttons (IFS models)" },
    { key: "show_spoolman_weights", label: "Show Remaining Spool Grams" },
  ])
);

defineOnce("flashforge-controls-card", FlashForgeControlsCard);
defineOnce(
  "flashforge-controls-card-editor",
  createVisualEditorClass(CONTROLS_CARD_DEFAULTS, [
    { key: "show_power_and_light", label: "Show Smart Safe Power & Chamber Light" },
    { key: "show_job_buttons", label: "Show Progress, Time Remaining & Job Controls" },
    { key: "show_temperatures", label: "Show Nozzle, Bed & Filtration Controls" },
    { key: "show_tuning", label: "Show Speed, Fan & Z-Offset Sliders" },
    { key: "show_jog", label: "Show XYZ Jog Pad & Homing" },
    { key: "show_calibration", label: "Show Bed Leveling & Vibration Buttons" },
    { key: "show_gcode_console", label: "Show Raw G-Code Console" },
  ])
);

defineOnce("flashforge-files-card", FlashForgeFilesCard);
defineOnce(
  "flashforge-files-card-editor",
  createVisualEditorClass(FILES_CARD_DEFAULTS, [
    { key: "show_thumbnail", label: "Show 3D Model Preview Thumbnail" },
    { key: "show_tool_mapping", label: "Show Multi-Color Tool → IFS Slot Mapper" },
    { key: "show_print_options", label: "Show Leveling / Flow / 1st Layer Toggles" },
    { key: "show_browser_upload", label: "Show Direct Browser File Upload" },
  ])
);

window.customCards = window.customCards || [];
const CARD_CATALOG = [
  {
    type: "flashforge-mushroom-card",
    name: "FlashForge — Minimal Mushroom Tile Card",
    description: "Threedy 2.0 inspired minimal dashboard tile with circular progress ring, time remaining, temps, quick actions, and tap navigation.",
    preview: true,
  },
  {
    type: "flashforge-card",
    name: "FlashForge — Complete Printer Card",
    description: "All-in-one card for telemetry, HD/SD cameras, recordings, IFS/Spoolman/3D Print Log, controls, and files.",
    preview: true,
  },
  {
    type: "flashforge-camera-card",
    name: "FlashForge — Camera, Recording, Obico & Timelapse",
    description: "Auto-switching LAN HD / Remote SD camera card with ONVIF refresh, full-print recording, Timelapse Studio & Obico ML.",
    preview: true,
  },
  {
    type: "flashforge-ifs-card",
    name: "FlashForge — Filament & Spoolman / 3D Print Log",
    description: "4-slot IFS or single-spool station with HTTPS QR picker, insufficient-filament checks, and Load/Unload.",
    preview: true,
  },
  {
    type: "flashforge-controls-card",
    name: "FlashForge — Controls, Temps & Jog",
    description: "Smart safe power pop-up, filtration, temperatures, tuning, XYZ jog, and G-code console.",
    preview: true,
  },
  {
    type: "flashforge-files-card",
    name: "FlashForge — Files & Upload",
    description: "Stored G-code/3MF launcher, multi-color tool mapping, and direct browser upload.",
    preview: true,
  },
];

for (const entry of CARD_CATALOG) {
  if (!window.customCards.some((c) => c.type === entry.type)) {
    window.customCards.push(entry);
  }
}
