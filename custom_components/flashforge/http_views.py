"""HTTP Views: HTTPS Spool Picker (QR + optional ESPHome NFC), Browser Upload, and Customizable OrcaSlicer Device Page."""

from __future__ import annotations

import hmac
import html
import json
import logging
from typing import TYPE_CHECKING, Any

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import (
    API_BASE,
    CONF_EXTERNAL_CAMERA_ENTITY,
    CONF_EXTERNAL_CAMERA_REMOTE_ENTITY,
    CONF_OBICO_CAMERA_ENTITY,
    DOMAIN,
    PRINTER_STATUS_LABELS,
    normalize_hex_color,
)
from .spoolman import parse_spoolman_qr

if TYPE_CHECKING:
    from .coordinator import FlashForgeCoordinator

_LOGGER = logging.getLogger(__name__)


def _resolve_authorized_coordinator(
    hass: HomeAssistant, request: web.Request, entry_id: str | None, token: str | None
) -> FlashForgeCoordinator | None:
    entries_map: dict[str, FlashForgeCoordinator] = hass.data.get(DOMAIN, {})
    if not entries_map:
        return None
    coord = entries_map.get(entry_id) if entry_id else next(iter(entries_map.values()))
    if not coord:
        return None
    if request.get("hass_user") is not None:
        return coord
    if token and hmac.compare_digest(str(token), coord.picker_token):
        return coord
    return None


def _build_picker_state_payload(coord: FlashForgeCoordinator) -> dict[str, Any]:
    detail = (coord.data or {}).get("detail") or {}
    matl = detail.get("matlStationInfo") or {}
    raw_slots = {
        int(s["slotId"]): s
        for s in (matl.get("slotInfos") or [])
        if isinstance(s, dict) and s.get("slotId") in (1, 2, 3, 4)
    }

    slots: list[dict[str, Any]] = []
    for slot_num in coord.slot_ids:
        s_info = raw_slots.get(slot_num) or {}
        assigned = coord.get_assigned_spool(slot_num)
        slots.append(
            {
                "slot": slot_num,
                "has_filament": bool(s_info.get("hasFilament", False)) if raw_slots else (assigned is not None),
                "printer_material": s_info.get("materialName") or "",
                "printer_color": normalize_hex_color(s_info.get("materialColor"), "#64748b")
                if s_info.get("materialColor")
                else "",
                "assigned_spool": assigned,
            }
        )

    spools = sorted(
        coord.spools_cache.values(),
        key=lambda s: (s.get("vendor", "").lower(), s.get("material", "").lower(), s["id"]),
    )

    return {
        "entry_id": coord.entry.entry_id,
        "printer_name": coord.printer_name,
        "model": coord.capabilities.display_name,
        "has_ifs": coord.capabilities.has_ifs,
        "slot_count": coord.capabilities.slot_count,
        "printer_online": coord.printer_online,
        "printer_status": coord.printer_status,
        "spoolman_enabled": coord.spoolman_enabled,
        "provider_label": coord.spoolman.provider_label if coord.spoolman else "Spoolman",
        "spoolman_ui_url": coord.spoolman.ui_base_url if coord.spoolman else "",
        "spoolman_create_url": coord.spoolman.create_spool_url if coord.spoolman else "",
        "esphome_nfc_enabled": coord.esphome_nfc_enabled,
        "slots": slots,
        "spools": spools,
        "last_scanned_tag": coord.last_scanned_tag if coord.esphome_nfc_enabled else None,
    }


def _build_device_state_payload(coord: FlashForgeCoordinator) -> dict[str, Any]:
    """Serialize full telemetry, slots, files, cameras, and widget layout for OrcaSlicer Device Page."""
    d = (coord.data or {}).get("detail") or {}
    picker = _build_picker_state_payload(coord)
    prog = round(float(d.get("printProgress") or 0.0) * 100) if coord.printer_online else 0

    cams = []
    if coord.get_conf(CONF_EXTERNAL_CAMERA_ENTITY):
        cams.append({"id": "external", "label": "📷 External HD"})
    if coord.get_conf(CONF_EXTERNAL_CAMERA_REMOTE_ENTITY):
        cams.append({"id": "remote", "label": "📶 External SD"})
    if coord.native_camera_stream_url:
        cams.append({"id": "native", "label": "🎥 Native"})
    if coord.get_conf(CONF_OBICO_CAMERA_ENTITY):
        cams.append({"id": "obico", "label": "🧠 Obico ML"})
    if coord.thumbnail_bytes:
        cams.append({"id": "thumbnail", "label": "🧊 3D Preview"})

    return {
        **picker,
        "status_label": PRINTER_STATUS_LABELS.get(
            coord.printer_status, coord.printer_status.capitalize()
        ),
        "progress_pct": prog,
        "time_remaining": coord.time_remaining_str,
        "eta_iso": coord.eta_iso,
        "current_file": d.get("printFileName") or "Idle",
        "layer": int(d.get("printLayer") or 0),
        "total_layers": int(d.get("targetPrintLayer") or 0),
        "nozzle_temp": round(coord.extruder_temp, 1),
        "nozzle_target": round(float(d.get("rightTargetTemp") or 0.0), 0),
        "bed_temp": round(coord.bed_temp, 1),
        "bed_target": round(float(d.get("platTargetTemp") or 0.0), 0),
        "speed_pct": int(float(d.get("printSpeedAdjust") or 100)),
        "fan_pct": int(float(d.get("coolingFanSpeed") or 0)),
        "z_offset": round(float(d.get("zAxisCompensation") or 0.0), 3),
        "light_on": str(d.get("lightStatus") or "").lower() == "open",
        "has_smart_plug": coord.power_manager.has_smart_plug,
        "plug_on": coord.power_manager.is_plug_on(),
        "waiting_for_cooldown": coord.power_manager.waiting_for_cooldown,
        "auto_power_off": coord.power_manager.auto_power_off_enabled,
        "cooldown_temp": coord.power_manager.cooldown_temp,
        "supports_tcp_gcode": coord.gcode_console_enabled,
        "last_gcode_response": coord.last_gcode_response,
        "files_enabled": coord.files_enabled,
        "gcode_files": coord.gcode_files,
        "selected_file": coord.selected_file,
        "cameras": cams,
        "widgets": coord.orca_widgets,
        "filament_check": coord.last_filament_check,
        "is_recording": coord.recorder_manager.is_recording,
    }


class FlashForgeSpoolPickerPageView(HomeAssistantView):
    """Serves the responsive Light/Dark Spool Picker (Dropdown + HTTPS QR + optional ESPHome NFC)."""

    url = f"{API_BASE}/picker"
    name = f"api:{DOMAIN}:picker"
    requires_auth = False

    async def get(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        entry_id = request.query.get("entry_id")
        token = request.query.get("token")
        raw_slot = request.query.get("slot", "1")
        slot = int(raw_slot) if raw_slot.isdigit() else 1
        preselect_spool = request.query.get("spool_id", "")
        bind_uid = request.query.get("bind_uid", "")
        auto_qr = request.query.get("qr") == "1"

        coord = _resolve_authorized_coordinator(hass, request, entry_id, token)
        if not coord:
            return web.Response(status=401, text="Unauthorized: invalid or missing token.")

        slot = min(coord.capabilities.slot_count, max(1, slot))
        coord.active_picker_slot = slot
        await coord.async_refresh_spoolman_cache()
        initial_state = _build_picker_state_payload(coord)

        page_html = _render_picker_html(
            initial_state_json=json.dumps(initial_state),
            entry_id=html.escape(coord.entry.entry_id),
            token=html.escape(token or coord.picker_token),
            initial_slot=slot,
            preselect_spool=html.escape(preselect_spool),
            bind_uid=html.escape(bind_uid),
            auto_qr=auto_qr,
        )
        return web.Response(text=page_html, content_type="text/html")


class FlashForgeSpoolPickerApiView(HomeAssistantView):
    """JSON endpoint backing the standalone Picker, OrcaSlicer Device Page, and Lovelace card modal."""

    url = f"{API_BASE}/spool_action"
    name = f"api:{DOMAIN}:spool_action"
    requires_auth = False

    async def get(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        coord = _resolve_authorized_coordinator(
            hass, request, request.query.get("entry_id"), request.query.get("token")
        )
        if not coord:
            return self.json_message("Unauthorized", status_code=401)

        active_slot = request.query.get("active_slot")
        if active_slot and active_slot.isdigit() and int(active_slot) in coord.slot_ids:
            coord.active_picker_slot = int(active_slot)
        if request.query.get("refresh") == "1":
            await coord.async_refresh_spoolman_cache()

        return self.json(_build_picker_state_payload(coord))

    async def post(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        try:
            body = await request.json()
        except ValueError:
            return self.json_message("Invalid JSON", status_code=400)

        coord = _resolve_authorized_coordinator(
            hass, request, body.get("entry_id"), body.get("token")
        )
        if not coord:
            return self.json_message("Unauthorized", status_code=401)

        action = body.get("action")
        try:
            if action == "assign":
                slot = int(body["slot"])
                spool_id = int(body["spool_id"])
                bind_uid = str(body.get("bind_uid") or "").strip() or None
                spool = await coord.async_assign_spool_to_slot(
                    slot_id=slot, spool_id=spool_id, bind_nfc_uid=bind_uid
                )
                return self.json(
                    {"ok": True, "assigned": spool, "state": _build_picker_state_payload(coord)}
                )

            if action == "unassign":
                await coord.async_unassign_spool(slot_id=int(body["slot"]))
                return self.json({"ok": True, "state": _build_picker_state_payload(coord)})

            if action == "parse_qr":
                raw_qr = str(body.get("qr") or "")
                spool_id = parse_spoolman_qr(raw_qr)
                if spool_id is None:
                    return self.json({"ok": False, "error": f"Unrecognized QR code: {raw_qr}"})
                if spool_id not in coord.spools_cache and coord.spoolman:
                    single = await coord.spoolman.async_get_spool(spool_id)
                    if single:
                        coord.spools_cache[spool_id] = single
                spool = coord.spools_cache.get(spool_id)
                if not spool:
                    return self.json(
                        {"ok": False, "spool_id": spool_id, "error": f"Spool #{spool_id} not found."}
                    )
                return self.json({"ok": True, "spool": spool})

            if action == "scan_nfc":
                uid = str(body.get("uid") or "").strip()
                slot_opt = int(body["slot"]) if str(body.get("slot", "")).isdigit() else None
                res = await coord.async_process_nfc_scan(uid, explicit_slot=slot_opt)
                return self.json(
                    {"ok": True, "scan": res, "state": _build_picker_state_payload(coord)}
                )

            if action == "refresh":
                await coord.async_refresh_spoolman_cache()
                return self.json({"ok": True, "state": _build_picker_state_payload(coord)})

            return self.json_message(f"Unknown action: {action}", status_code=400)
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("Spool picker action %s failed", action)
            return self.json({"ok": False, "error": str(err)}, status_code=400)


class FlashForgeFileUploadApiView(HomeAssistantView):
    """Multipart upload endpoint for Lovelace cards and OrcaSlicer Device Page."""

    url = f"{API_BASE}/upload"
    name = f"api:{DOMAIN}:upload"
    requires_auth = False

    async def post(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        reader = await request.multipart()
        entry_id: str | None = None
        token: str | None = None
        slot = 1
        print_now = False
        filename = "upload.gcode"
        file_bytes: bytes | None = None

        while True:
            part = await reader.next()
            if part is None:
                break
            if part.name == "entry_id":
                entry_id = (await part.text()).strip()
            elif part.name == "token":
                token = (await part.text()).strip()
            elif part.name == "slot":
                raw_slot = (await part.text()).strip()
                if raw_slot.isdigit():
                    slot = min(4, max(1, int(raw_slot)))
            elif part.name == "print_now":
                print_now = (await part.text()).strip().lower() in ("1", "true", "yes")
            elif part.name == "file":
                filename = part.filename or filename
                file_bytes = await part.read(decode=False)

        coord = _resolve_authorized_coordinator(hass, request, entry_id, token)
        if not coord:
            return self.json({"ok": False, "error": "Unauthorized"}, status_code=401)
        if not file_bytes:
            return self.json({"ok": False, "error": "No file payload received."}, status_code=400)

        opts = coord.persistent_state.get("print_options") or {}
        mappings = coord.build_material_mappings(default_slot=slot)
        try:
            res = await coord.api.async_upload_gcode_bytes(
                filename=filename,
                file_bytes=file_bytes,
                material_mappings=mappings,
                print_now=print_now,
                leveling_before_print=bool(opts.get("leveling", True)),
                flow_calibration=bool(opts.get("flow", False)),
                first_layer_inspection=bool(opts.get("inspection", False)),
                use_matl_station=coord.capabilities.has_ifs,
            )
            coord.selected_file = filename
            await coord.async_request_refresh()
            return self.json({"ok": True, "filename": filename, "response": res})
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("Direct file upload failed")
            return self.json({"ok": False, "error": str(err)}, status_code=400)


class FlashForgeDevicePageView(HomeAssistantView):
    """Serves the customizable standalone OrcaSlicer Device Page (`/api/flashforge/device`)."""

    url = f"{API_BASE}/device"
    name = f"api:{DOMAIN}:device"
    requires_auth = False

    async def get(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        entry_id = request.query.get("entry_id")
        token = request.query.get("token")
        coord = _resolve_authorized_coordinator(hass, request, entry_id, token)
        if not coord:
            return web.Response(
                status=401,
                text="Unauthorized: Copy the full OrcaSlicer Device URL from FlashForge Integration Options.",
            )

        state = _build_device_state_payload(coord)
        page = _render_device_html(
            initial_state_json=json.dumps(state),
            entry_id=html.escape(coord.entry.entry_id),
            token=html.escape(token or coord.picker_token),
        )
        return web.Response(text=page, content_type="text/html")


class FlashForgeDeviceApiView(HomeAssistantView):
    """Token-authenticated JSON control & telemetry API for OrcaSlicer Device Page."""

    url = f"{API_BASE}/device_api"
    name = f"api:{DOMAIN}:device_api"
    requires_auth = False

    async def get(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        coord = _resolve_authorized_coordinator(
            hass, request, request.query.get("entry_id"), request.query.get("token")
        )
        if not coord:
            return self.json_message("Unauthorized", status_code=401)
        return self.json(_build_device_state_payload(coord))

    async def post(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        try:
            body = await request.json()
        except ValueError:
            return self.json_message("Invalid JSON", status_code=400)

        coord = _resolve_authorized_coordinator(
            hass, request, body.get("entry_id"), body.get("token")
        )
        if not coord:
            return self.json_message("Unauthorized", status_code=401)

        cmd = str(body.get("cmd") or "")
        try:
            if cmd == "pause":
                await coord.api.async_job_control("pause")
            elif cmd == "resume":
                await coord.api.async_job_control("continue")
            elif cmd == "cancel":
                await coord.api.async_job_control("cancel")
            elif cmd == "clear_bed":
                await coord.api.async_clear_platform()
            elif cmd == "home":
                await coord.api.async_home()
            elif cmd == "light":
                await coord.api.async_set_light(bool(body.get("on")))
            elif cmd == "power":
                if body.get("on"):
                    await coord.power_manager.async_turn_on()
                else:
                    await coord.power_manager.async_safe_turn_off(force=False)
            elif cmd == "schedule_cooldown_off":
                await coord.power_manager.async_schedule_cooldown_power_off()
            elif cmd == "force_power_off":
                await coord.power_manager.async_safe_turn_off(force=True)
            elif cmd == "set_nozzle":
                await coord.api.async_set_extruder_temp(int(float(body["temp"])))
            elif cmd == "set_bed":
                await coord.api.async_set_bed_temp(int(float(body["temp"])))
            elif cmd == "set_params":
                d = (coord.data or {}).get("detail") or {}
                z = float(body.get("z_offset", d.get("zAxisCompensation") or 0.0))
                spd = int(float(body.get("speed_pct", d.get("printSpeedAdjust") or 100)))
                fan = int(float(body.get("fan_pct", d.get("coolingFanSpeed") or 0)))
                await coord.api.async_set_print_params(z_offset=z, speed_pct=spd, cooling_fan_pct=fan)
            elif cmd == "jog":
                await coord.api.async_move(str(body["axis"]), float(body["distance"]))
            elif cmd == "calibrate":
                await coord.api.async_calibrate(
                    leveling=bool(body.get("leveling", True)),
                    vibration=bool(body.get("vibration", False)),
                )
            elif cmd == "ifs_load":
                await coord.api.async_ifs_load_unload(int(body["slot"]), unload=False)
            elif cmd == "ifs_unload":
                await coord.api.async_ifs_load_unload(int(body["slot"]), unload=True)
            elif cmd == "start_print":
                fn = str(body.get("filename") or coord.selected_file)
                opts = coord.persistent_state.get("print_options") or {}
                mappings = coord.build_material_mappings(filename=fn)
                await coord.api.async_start_print(
                    filename=fn,
                    material_mappings=mappings,
                    leveling_before_print=bool(opts.get("leveling", True)),
                    flow_calibration=bool(opts.get("flow", False)),
                    first_layer_inspection=bool(opts.get("inspection", False)),
                    use_matl_station=coord.capabilities.has_ifs,
                )
            elif cmd == "gcode":
                resp = await coord.api.async_send_raw_gcode(str(body["command"]))
                coord.last_gcode_response = resp
            elif cmd == "save_widgets":
                widgets = [str(w) for w in (body.get("widgets") or [])]
                await coord.async_update_persistent_state({"orca_widgets": widgets})
                return self.json({"ok": True, "state": _build_device_state_payload(coord)})
            else:
                return self.json({"ok": False, "error": f"Unknown cmd: {cmd}"}, status_code=400)

            await coord.async_request_refresh()
            return self.json({"ok": True, "state": _build_device_state_payload(coord)})
        except Exception as err:  # noqa: BLE001
            return self.json({"ok": False, "error": str(err)}, status_code=400)


class FlashForgeDeviceCameraProxyView(HomeAssistantView):
    """Serves live camera snapshots to the token-authenticated OrcaSlicer Device Page."""

    url = f"{API_BASE}/device_camera"
    name = f"api:{DOMAIN}:device_camera"
    requires_auth = False

    async def get(self, request: web.Request) -> web.Response:
        hass: HomeAssistant = request.app["hass"]
        coord = _resolve_authorized_coordinator(
            hass, request, request.query.get("entry_id"), request.query.get("token")
        )
        if not coord:
            return web.Response(status=401, text="Unauthorized")

        feed = request.query.get("feed", "external")
        if feed == "thumbnail" and coord.thumbnail_bytes:
            ctype = "image/png" if coord.thumbnail_bytes.startswith(b"\x89PNG") else "image/jpeg"
            return web.Response(body=coord.thumbnail_bytes, content_type=ctype)

        cam_entity = ""
        if feed == "external":
            cam_entity = str(coord.get_conf(CONF_EXTERNAL_CAMERA_ENTITY, "") or "")
        elif feed == "remote":
            cam_entity = str(coord.get_conf(CONF_EXTERNAL_CAMERA_REMOTE_ENTITY, "") or "")
        elif feed == "obico":
            cam_entity = str(coord.get_conf(CONF_OBICO_CAMERA_ENTITY, "") or "")

        if cam_entity:
            try:
                from homeassistant.components.camera import async_get_image

                img = await async_get_image(hass, cam_entity)
                if img and img.content:
                    return web.Response(
                        body=img.content,
                        content_type=img.content_type or "image/jpeg",
                        headers={"Cache-Control": "no-store"},
                    )
            except Exception:  # noqa: BLE001
                pass

        if feed == "native" and coord.native_camera_stream_url:
            from homeassistant.helpers.aiohttp_client import async_get_clientsession
            from .camera import _extract_jpeg_from_mjpeg

            frame = await _extract_jpeg_from_mjpeg(
                async_get_clientsession(hass), coord.native_camera_stream_url
            )
            if frame:
                return web.Response(
                    body=frame, content_type="image/jpeg", headers={"Cache-Control": "no-store"}
                )

        return web.Response(status=404, text="Camera frame unavailable")


def _render_picker_html(
    initial_state_json: str,
    entry_id: str,
    token: str,
    initial_slot: int,
    preselect_spool: str,
    bind_uid: str,
    auto_qr: bool = False,
) -> str:
    """Render standalone responsive HTML5 Spool Picker (Light/Dark + HTTPS QR + optional ESPHome NFC)."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1" />
  <title>FlashForge — Select Filament Spool</title>
  <script src="https://cdn.jsdelivr.net/npm/jsqr@1.4.0/dist/jsQR.min.js" defer></script>
  <style>
    :root {{
      color-scheme: light;
      --bg: #f4f6fa;
      --card: #ffffff;
      --border: #d8dee9;
      --text: #0f172a;
      --muted: #475569;
      --btn-bg: #eef2f7;
      --btn-hover: #e2e8f0;
      --input-bg: #ffffff;
      --item-bg: #f8fafc;
      --accent: #2563eb;
      --link: #2563eb;
      --success: #10b981;
      --warn: #d97706;
      --danger: #dc2626;
      --danger-text: #dc2626;
      --swatch-border: rgba(15, 23, 42, 0.25);
    }}
    @media (prefers-color-scheme: dark) {{
      :root:not([data-theme="light"]) {{
        color-scheme: dark;
        --bg: #111318;
        --card: #1b1f27;
        --border: #313847;
        --text: #f1f5f9;
        --muted: #b8c2d4;
        --btn-bg: #262d3b;
        --btn-hover: #323b4d;
        --input-bg: #131720;
        --item-bg: #161b24;
        --accent: #3b82f6;
        --link: #60a5fa;
        --success: #10b981;
        --warn: #f59e0b;
        --danger: #ef4444;
        --danger-text: #fca5a5;
        --swatch-border: rgba(255, 255, 255, 0.35);
      }}
    }}
    :root[data-theme="dark"] {{
      color-scheme: dark;
      --bg: #111318;
      --card: #1b1f27;
      --border: #313847;
      --text: #f1f5f9;
      --muted: #b8c2d4;
      --btn-bg: #262d3b;
      --btn-hover: #323b4d;
      --input-bg: #131720;
      --item-bg: #161b24;
      --accent: #3b82f6;
      --link: #60a5fa;
      --success: #10b981;
      --warn: #f59e0b;
      --danger: #ef4444;
      --danger-text: #fca5a5;
      --swatch-border: rgba(255, 255, 255, 0.35);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 16px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg); color: var(--text);
      max-width: 580px; margin-inline: auto;
    }}
    .top-bar {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; }}
    .theme-toggle {{
      flex: 0 0 auto; padding: 6px 10px; font-size: 0.85rem; border-radius: 999px;
      background: var(--btn-bg); color: var(--text); border: 1px solid var(--border); cursor: pointer;
    }}
    h1 {{ font-size: 1.25rem; margin: 0 0 4px; display: flex; align-items: center; gap: 8px; color: var(--text); }}
    .sub {{ color: var(--muted); font-size: 0.85rem; margin-bottom: 16px; }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 14px; margin-bottom: 14px; }}
    .slot-tabs {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(80px, 1fr)); gap: 8px; margin-bottom: 14px; }}
    .slot-tab {{
      background: var(--card); border: 2px solid var(--border); color: var(--text);
      border-radius: 12px; padding: 10px 6px; text-align: center; cursor: pointer;
    }}
    .slot-tab.active {{ border-color: var(--accent); background: rgba(59, 130, 246, 0.14); }}
    .slot-dot {{ width: 18px; height: 18px; border-radius: 50%; margin: 0 auto 5px; border: 1px solid var(--swatch-border); }}
    .slot-label {{ font-weight: 600; font-size: 0.85rem; color: var(--text); }}
    .slot-meta {{ font-size: 0.72rem; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .btn-row {{ display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }}
    button, .btn-link {{
      appearance: none; border: 1px solid var(--border); background: var(--btn-bg);
      color: var(--text); padding: 10px 14px; border-radius: 10px; font-size: 0.9rem;
      font-weight: 600; cursor: pointer; text-decoration: none; display: inline-flex;
      align-items: center; justify-content: center; gap: 6px; flex: 1;
    }}
    button:hover {{ background: var(--btn-hover); }}
    button.primary {{ background: var(--accent); border-color: var(--accent); color: #fff; }}
    button.danger {{ background: rgba(239,68,68,0.14); border-color: var(--danger); color: var(--danger-text); }}
    input[type="text"] {{
      width: 100%; padding: 10px 12px; border-radius: 10px;
      border: 1px solid var(--border); background: var(--input-bg); color: var(--text);
      font-size: 0.95rem; margin-bottom: 10px;
    }}
    input[type="text"]::placeholder {{ color: var(--muted); opacity: 0.85; }}
    .spool-list {{ max-height: 310px; overflow-y: auto; display: flex; flex-direction: column; gap: 6px; }}
    .spool-item {{
      display: flex; align-items: center; gap: 10px; padding: 10px;
      border: 1px solid var(--border); border-radius: 10px; cursor: pointer;
      background: var(--item-bg); color: var(--text);
    }}
    .spool-item.selected {{ border-color: var(--accent); background: rgba(59,130,246,0.16); }}
    .swatch {{ width: 28px; height: 28px; border-radius: 50%; flex-shrink: 0; border: 1px solid var(--swatch-border); }}
    .spool-info {{ flex: 1; min-width: 0; }}
    .spool-title {{ font-weight: 600; font-size: 0.92rem; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
    .spool-sub {{ font-size: 0.78rem; color: var(--muted); }}
    .banner {{ padding: 10px 12px; border-radius: 10px; font-size: 0.86rem; margin-bottom: 12px; display: none; color: var(--text); }}
    .banner.info {{ display: block; background: rgba(59,130,246,0.15); border: 1px solid var(--accent); }}
    .banner.ok {{ display: block; background: rgba(16,185,129,0.16); border: 1px solid var(--success); }}
    .banner.warn {{ display: block; background: rgba(245,158,11,0.16); border: 1px solid var(--warn); }}
    .banner.err {{ display: block; background: rgba(239,68,68,0.16); border: 1px solid var(--danger); }}
    video {{ width: 100%; border-radius: 10px; background: #000; max-height: 260px; object-fit: cover; }}
    .create-row {{
      display: flex; justify-content: space-between; align-items: center; gap: 8px;
      margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border); font-size: 0.84rem;
    }}
    .create-row a {{ color: var(--link); text-decoration: none; font-weight: 600; }}
  </style>
</head>
<body>
  <div class="top-bar">
    <h1>🧵 Select Filament Spool</h1>
    <button type="button" class="theme-toggle" id="btnTheme" title="Switch Light / Dark Mode">🌓</button>
  </div>
  <div class="sub" id="printerHeader">Loading printer...</div>
  <div id="statusBanner" class="banner"></div>
  <div class="slot-tabs" id="slotTabs"></div>

  <div class="card">
    <div class="btn-row">
      <button type="button" id="btnQr">📷 Scan QR Code</button>
      <button type="button" id="btnNfc" style="display:none;">📡 ESPHome NFC</button>
    </div>

    <div id="qrBox" style="display:none; margin-bottom:10px;">
      <video id="qrVideo" playsinline muted></video>
      <canvas id="qrCanvas" style="display:none;"></canvas>
      <div style="display:flex; gap:6px; margin-top:6px;">
        <input type="text" id="manualQr" placeholder="Or paste WEB+SPOOLMAN:S-12" style="margin:0;" />
        <button type="button" id="btnParseQr" style="flex:0 0 auto;">Find</button>
      </div>
    </div>

    <div id="nfcBox" style="display:none; margin-bottom:10px;" class="banner info">
      <div>Tap a spool tag on your ESPHome NFC reader, or enter UID manually:</div>
      <div style="display:flex; gap:6px; margin-top:8px;">
        <input type="text" id="manualUid" placeholder="NFC UID (e.g. 04:A2:B3...)" style="margin:0;" />
        <button type="button" id="btnLookupUid" style="flex:0 0 auto;">Lookup</button>
      </div>
    </div>

    <input type="text" id="searchInput" placeholder="🔍 Search spools by ID, vendor, material, name..." />
    <div class="spool-list" id="spoolList"></div>

    <div class="create-row">
      <span id="providerPrompt">Spool not in library yet?</span>
      <div style="display:flex; gap:10px; align-items:center;">
        <a id="createSpoolLink" href="#" target="_blank" rel="noopener">➕ Open Spoolman ↗</a>
        <button type="button" id="btnRefresh" style="padding:6px 10px; font-size:0.8rem; flex:0 0 auto;">🔄 Refresh</button>
      </div>
    </div>
  </div>

  <div class="btn-row">
    <button type="button" class="primary" id="btnAssign">✅ Assign Selected Spool</button>
    <button type="button" class="danger" id="btnUnassign" style="flex:0 0 auto;">Clear Slot</button>
  </div>

  <script>
    const ENTRY_ID = "{entry_id}";
    const TOKEN = "{token}";
    const API_URL = "{API_BASE}/spool_action";
    const AUTO_QR = {"true" if auto_qr else "false"};
    let appState = {initial_state_json};
    let selectedSlot = {initial_slot};
    let selectedSpoolId = "{preselect_spool}" ? parseInt("{preselect_spool}", 10) : null;
    let pendingBindUid = "{bind_uid}" || "";
    let lastSeenScanTs = (appState.last_scanned_tag && appState.last_scanned_tag.timestamp) || 0;
    let qrStream = null;
    let qrRaf = null;

    function detectInitialTheme() {{
      try {{
        const haThemeRaw = localStorage.getItem("selectedTheme");
        if (haThemeRaw) {{
          const parsed = JSON.parse(haThemeRaw);
          if (parsed && typeof parsed.dark === "boolean") return parsed.dark ? "dark" : "light";
        }}
      }} catch (_e) {{}}
      return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }}
    function applyTheme(theme) {{
      document.documentElement.setAttribute("data-theme", theme);
      document.getElementById("btnTheme").textContent = theme === "dark" ? "☀️" : "🌙";
    }}
    applyTheme(detectInitialTheme());
    document.getElementById("btnTheme").onclick = () => {{
      const cur = document.documentElement.getAttribute("data-theme") || "dark";
      applyTheme(cur === "dark" ? "light" : "dark");
    }};

    function showBanner(msg, kind = "info") {{
      const el = document.getElementById("statusBanner");
      el.className = "banner " + kind;
      el.textContent = msg;
    }}

    function render() {{
      document.getElementById("printerHeader").textContent =
        `${{appState.printer_name}} (${{appState.model}}) • ${{appState.printer_online ? appState.printer_status.toUpperCase() : "OFFLINE"}}`;

      const createLink = document.getElementById("createSpoolLink");
      if (appState.spoolman_create_url) {{
        createLink.href = appState.spoolman_create_url;
        createLink.textContent = `➕ Open ${{appState.provider_label || "Spoolman"}} ↗`;
      }}

      document.getElementById("btnNfc").style.display = appState.esphome_nfc_enabled ? "inline-flex" : "none";

      if (pendingBindUid) {{
        showBanner(`Linking ESPHome NFC UID ${{pendingBindUid}}: select a spool below then tap Assign.`, "warn");
      }}

      const tabs = document.getElementById("slotTabs");
      tabs.innerHTML = "";
      (appState.slots || []).forEach(s => {{
        const div = document.createElement("div");
        div.className = "slot-tab" + (s.slot === selectedSlot ? " active" : "");
        const col = (s.assigned_spool && s.assigned_spool.color_hex) || s.printer_color || "#64748b";
        const meta = s.assigned_spool
          ? `#${{s.assigned_spool.id}} ${{s.assigned_spool.material}}`
          : (s.has_filament ? (s.printer_material || "Loaded") : "Empty");
        div.innerHTML = `
          <div class="slot-dot" style="background:${{col}}"></div>
          <div class="slot-label">${{appState.slot_count > 1 ? `Slot ${{s.slot}}` : "Active Spool"}}</div>
          <div class="slot-meta">${{meta}}</div>
        `;
        div.onclick = () => {{
          selectedSlot = s.slot;
          if (s.assigned_spool && !pendingBindUid) selectedSpoolId = s.assigned_spool.id;
          fetch(`${{API_URL}}?entry_id=${{encodeURIComponent(ENTRY_ID)}}&token=${{encodeURIComponent(TOKEN)}}&active_slot=${{selectedSlot}}`);
          render();
        }};
        tabs.appendChild(div);
      }});

      const q = document.getElementById("searchInput").value.trim().toLowerCase();
      const listEl = document.getElementById("spoolList");
      listEl.innerHTML = "";
      const filtered = (appState.spools || []).filter(sp => {{
        if (!q) return true;
        return `#${{sp.id}} ${{sp.vendor}} ${{sp.material}} ${{sp.name}} ${{sp.location}}`.toLowerCase().includes(q);
      }});

      if (!filtered.length) {{
        listEl.innerHTML = `<div style="color:var(--muted);padding:14px;text-align:center;">No matching spools found.</div>`;
      }} else {{
        filtered.forEach(sp => {{
          const row = document.createElement("div");
          row.className = "spool-item" + (sp.id === selectedSpoolId ? " selected" : "");
          const remW = sp.remaining_weight != null ? `${{sp.remaining_weight}}g` : "N/A";
          const remM = sp.remaining_length_m != null ? `${{sp.remaining_length_m}}m` : "";
          const loc = sp.location ? ` • 📍 ${{sp.location}}` : "";
          row.innerHTML = `
            <div class="swatch" style="background:${{sp.color_hex}}"></div>
            <div class="spool-info">
              <div class="spool-title">#${{sp.id}} — ${{sp.vendor}} ${{sp.material}} (${{sp.name}})</div>
              <div class="spool-sub">⚖️ ${{remW}} ${{remM ? `(${{remM}})` : ""}}${{loc}}</div>
            </div>
          `;
          row.onclick = () => {{ selectedSpoolId = sp.id; render(); }};
          listEl.appendChild(row);
        }});
      }}

      const slotLabel = appState.slot_count > 1 ? `Slot ${{selectedSlot}}` : "Printer";
      document.getElementById("btnAssign").textContent = pendingBindUid
        ? `🔗 Bind NFC & Assign to ${{slotLabel}}`
        : `✅ Assign to ${{slotLabel}}`;
    }}

    async function apiPost(payload) {{
      const res = await fetch(API_URL, {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ entry_id: ENTRY_ID, token: TOKEN, ...payload }}),
      }});
      return await res.json();
    }}

    document.getElementById("searchInput").addEventListener("input", render);
    document.getElementById("btnRefresh").onclick = async () => {{
      showBanner("Refreshing spool inventory...", "info");
      const data = await apiPost({{ action: "refresh" }});
      if (data.state) appState = data.state;
      showBanner("Spool list updated!", "ok");
      render();
    }};

    document.getElementById("btnAssign").onclick = async () => {{
      if (!selectedSpoolId) {{ showBanner("Select a spool first.", "warn"); return; }}
      const data = await apiPost({{
        action: "assign", slot: selectedSlot, spool_id: selectedSpoolId,
        bind_uid: pendingBindUid || undefined,
      }});
      if (data.ok) {{
        pendingBindUid = "";
        appState = data.state;
        showBanner(`Assigned Spool #${{selectedSpoolId}} (${{data.assigned.vendor}} ${{data.assigned.material}})!`, "ok");
        render();
      }} else {{
        showBanner(data.error || "Failed to assign spool.", "err");
      }}
    }};

    document.getElementById("btnUnassign").onclick = async () => {{
      const data = await apiPost({{ action: "unassign", slot: selectedSlot }});
      if (data.ok) {{ appState = data.state; showBanner("Cleared slot assignment.", "info"); render(); }}
    }};

    async function stopQrScanner() {{
      if (qrRaf) cancelAnimationFrame(qrRaf);
      qrRaf = null;
      if (qrStream) {{ qrStream.getTracks().forEach(t => t.stop()); qrStream = null; }}
    }}

    async function handleDecodedQr(rawText) {{
      await stopQrScanner();
      document.getElementById("qrBox").style.display = "none";
      const data = await apiPost({{ action: "parse_qr", qr: rawText }});
      if (data.ok && data.spool) {{
        selectedSpoolId = data.spool.id;
        showBanner(`QR matched Spool #${{data.spool.id}}: ${{data.spool.vendor}} ${{data.spool.material}}! Tap Assign.`, "ok");
        render();
      }} else {{
        showBanner(data.error || "Could not match QR code.", "err");
      }}
    }}

    async function startQrScanner() {{
      const box = document.getElementById("qrBox");
      box.style.display = "block";
      const video = document.getElementById("qrVideo");
      const canvas = document.getElementById("qrCanvas");
      const ctx = canvas.getContext("2d", {{ willReadFrequently: true }});
      try {{
        qrStream = await navigator.mediaDevices.getUserMedia({{ video: {{ facingMode: "environment" }} }});
        video.srcObject = qrStream;
        await video.play();
        const detector = ("BarcodeDetector" in window) ? new BarcodeDetector({{ formats: ["qr_code"] }}) : null;
        const tick = async () => {{
          if (!qrStream) return;
          if (video.readyState === video.HAVE_ENOUGH_DATA) {{
            if (detector) {{
              try {{
                const codes = await detector.detect(video);
                if (codes.length > 0 && codes[0].rawValue) {{ await handleDecodedQr(codes[0].rawValue); return; }}
              }} catch (_e) {{}}
            }}
            if (window.jsQR) {{
              canvas.width = video.videoWidth; canvas.height = video.videoHeight;
              ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
              const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
              const code = window.jsQR(imgData.data, imgData.width, imgData.height);
              if (code && code.data) {{ await handleDecodedQr(code.data); return; }}
            }}
          }}
          qrRaf = requestAnimationFrame(tick);
        }};
        qrRaf = requestAnimationFrame(tick);
      }} catch (err) {{
        showBanner("Camera requires HTTPS! Make sure your Home Assistant External HTTPS URL is configured, or paste the QR text below.", "warn");
      }}
    }}

    document.getElementById("btnQr").onclick = async () => {{
      const box = document.getElementById("qrBox");
      if (box.style.display !== "none") {{ await stopQrScanner(); box.style.display = "none"; return; }}
      await startQrScanner();
    }};

    document.getElementById("btnParseQr").onclick = () => {{
      const val = document.getElementById("manualQr").value.trim();
      if (val) handleDecodedQr(val);
    }};

    document.getElementById("btnNfc").onclick = () => {{
      const box = document.getElementById("nfcBox");
      box.style.display = box.style.display === "none" ? "block" : "none";
    }};

    document.getElementById("btnLookupUid").onclick = async () => {{
      const uid = document.getElementById("manualUid").value.trim();
      if (!uid) return;
      const data = await apiPost({{ action: "scan_nfc", uid, slot: selectedSlot }});
      if (data.state) appState = data.state;
      if (data.scan && data.scan.matched_spool) {{
        selectedSpoolId = data.scan.matched_spool.id;
        showBanner(`NFC UID matched Spool #${{selectedSpoolId}}!`, "ok");
      }} else if (data.scan) {{
        pendingBindUid = data.scan.uid;
      }}
      render();
    }};

    if (appState.esphome_nfc_enabled) {{
      setInterval(async () => {{
        try {{
          const res = await fetch(`${{API_URL}}?entry_id=${{encodeURIComponent(ENTRY_ID)}}&token=${{encodeURIComponent(TOKEN)}}&active_slot=${{selectedSlot}}`);
          if (!res.ok) return;
          const fresh = await res.json();
          if (fresh.last_scanned_tag && fresh.last_scanned_tag.timestamp > lastSeenScanTs) {{
            lastSeenScanTs = fresh.last_scanned_tag.timestamp;
            appState = fresh;
            const scan = fresh.last_scanned_tag;
            if (scan.matched_spool) {{
              selectedSpoolId = scan.matched_spool.id;
              showBanner(`ESPHome NFC matched Spool #${{selectedSpoolId}}!`, "ok");
            }} else {{
              pendingBindUid = scan.uid;
            }}
            render();
          }}
        }} catch (_e) {{}}
      }}, 2500);
    }}

    render();
    if (AUTO_QR) {{ startQrScanner(); }}
  </script>
</body>
</html>"""


def _render_device_html(initial_state_json: str, entry_id: str, token: str) -> str:
    """Render standalone customizable OrcaSlicer Device Page (`/api/flashforge/device`)."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>FlashForge — OrcaSlicer Device Dashboard</title>
  <style>
    :root {{
      color-scheme: dark;
      --bg: #11141b; --card: #1a1f29; --surface: #222936; --border: #2e3748;
      --text: #f1f5f9; --muted: #94a3b8; --accent: #3b82f6; --ok: #10b981; --warn: #f59e0b; --danger: #ef4444;
    }}
    :root[data-theme="light"] {{
      color-scheme: light;
      --bg: #f1f5f9; --card: #ffffff; --surface: #f8fafc; --border: #cbd5e1;
      --text: #0f172a; --muted: #475569; --accent: #2563eb; --ok: #059669; --warn: #d97706; --danger: #dc2626;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 14px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg); color: var(--text);
    }}
    .topbar {{
      display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px;
      background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 12px 16px; margin-bottom: 14px;
    }}
    .brand {{ display: flex; align-items: center; gap: 10px; font-weight: 800; font-size: 1.08rem; }}
    .badge {{ padding: 3px 10px; border-radius: 999px; font-size: 0.74rem; font-weight: 700; background: var(--accent); color: #fff; text-transform: uppercase; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(330px, 1fr)); gap: 14px; }}
    .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 14px; }}
    .card h2 {{ margin: 0 0 10px; font-size: 0.85rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); display: flex; justify-content: space-between; align-items: center; }}
    .row {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }}
    button {{
      border: 1px solid var(--border); background: var(--surface); color: var(--text);
      padding: 7px 11px; border-radius: 9px; font-size: 0.82rem; font-weight: 600; cursor: pointer;
    }}
    button:hover {{ filter: brightness(1.1); }}
    button.primary {{ background: var(--accent); border-color: var(--accent); color: #fff; }}
    button.ok {{ background: rgba(16,185,129,0.2); border-color: var(--ok); }}
    button.danger {{ background: rgba(239,68,68,0.18); border-color: var(--danger); color: var(--danger); }}
    input, select {{
      background: var(--surface); color: var(--text); border: 1px solid var(--border);
      border-radius: 8px; padding: 6px 8px; font-size: 0.84rem;
    }}
    .cam-img {{ width: 100%; aspect-ratio: 16/9; object-fit: contain; background: #000; border-radius: 10px; display: block; }}
    .pbar {{ height: 9px; background: var(--surface); border-radius: 999px; overflow: hidden; margin: 6px 0 10px; }}
    .pfill {{ height: 100%; background: linear-gradient(90deg, #3b82f6, #10b981); transition: width 0.3s; }}
    .metrics {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }}
    .metric {{ background: var(--surface); border: 1px solid var(--border); border-radius: 9px; padding: 8px; }}
    .metric .lbl {{ font-size: 0.7rem; color: var(--muted); }}
    .metric .val {{ font-size: 0.92rem; font-weight: 700; margin-top: 2px; }}
    .slots {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; }}
    .slot {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 9px; }}
    .swatch {{ width: 18px; height: 18px; border-radius: 50%; display: inline-block; border: 1px solid rgba(255,255,255,0.35); }}
    .customizer {{ background: var(--card); border: 1px solid var(--accent); border-radius: 14px; padding: 14px; margin-bottom: 14px; display: none; }}
    .chk-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 8px; margin: 10px 0; }}
    .chk-item {{ display: flex; align-items: center; gap: 8px; background: var(--surface); padding: 7px 10px; border-radius: 8px; font-size: 0.82rem; cursor: pointer; }}
    .xy {{ display: grid; grid-template-columns: repeat(3, 44px); gap: 5px; }}
    .modal-backdrop {{
      position: fixed; inset: 0; background: rgba(0, 0, 0, 0.62); z-index: 999;
      display: none; align-items: center; justify-content: center; padding: 16px;
    }}
    .modal-backdrop.open {{ display: flex; }}
    .modal-box {{
      background: var(--card); border: 1px solid var(--border); border-radius: 16px;
      padding: 18px; width: 100%; max-width: 420px; box-shadow: 0 20px 50px rgba(0,0,0,0.45);
    }}
  </style>
</head>
<body>
  <div class="topbar">
    <div class="brand">
      <span id="pName">FlashForge</span>
      <span class="badge" id="pBadge">Loading</span>
      <span id="pModel" style="font-size:0.78rem;color:var(--muted);font-weight:500;"></span>
    </div>
    <div style="display:flex;gap:8px;align-items:center;">
      <a id="openPickerLink" href="#" target="_blank" style="color:var(--accent);font-size:0.82rem;font-weight:700;text-decoration:none;">🧵 Spool Picker ↗</a>
      <button type="button" id="btnCustomize">⚙️ Customize Layout</button>
      <button type="button" id="btnTheme">☀️ / 🌙</button>
    </div>
  </div>

  <div class="customizer" id="customizerBox">
    <div class="row"><strong>Customize OrcaSlicer Device Widgets</strong><button type="button" class="primary" id="btnSaveWidgets">💾 Save Layout</button></div>
    <div class="chk-grid" id="widgetCheckboxes"></div>
  </div>

  <div class="grid" id="widgetGrid">
    <div class="card" id="cameraWidgetCard" style="display:none;">
      <h2><span>📷 Live View</span><span id="camRecBadge"></span></h2>
      <div class="row" id="camPillsRow"></div>
      <img id="liveCamImg" class="cam-img" alt="Camera" />
    </div>
    <div id="dynamicWidgets" style="display:contents;"></div>
  </div>

  <div class="modal-backdrop" id="powerOffModal">
    <div class="modal-box">
      <h2 style="margin:0 0 8px;font-size:1rem;">⚠️ Not Safe to Power Off Yet</h2>
      <p id="powerOffReason" style="margin:0 0 14px;font-size:0.88rem;color:var(--muted);line-height:1.45;"></p>
      <div class="row" style="margin-bottom:10px;">
        <button type="button" class="primary" id="btnModalCoolOff" style="flex:1;">❄️ Turn Off When Safe</button>
        <button type="button" id="btnModalCancel">Cancel</button>
      </div>
      <div style="text-align:right;">
        <button type="button" class="danger" id="btnModalForceOff" style="font-size:0.76rem;padding:5px 9px;">⚠️ Force Off Now</button>
      </div>
    </div>
  </div>

  <script>
    const ENTRY_ID = "{entry_id}";
    const TOKEN = "{token}";
    const API_URL = "{API_BASE}/device_api";
    const CAM_URL = "{API_BASE}/device_camera";
    const UPLOAD_URL = "{API_BASE}/upload";
    const PICKER_URL = "{API_BASE}/picker?entry_id=" + encodeURIComponent(ENTRY_ID) + "&token=" + encodeURIComponent(TOKEN);
    const ALL_WIDGETS = [
      ["camera", "📷 Live Camera"],
      ["progress", "📊 Progress & Job Controls"],
      ["power", "🔌 Power & Chamber Light"],
      ["temps", "🌡️ Temperatures"],
      ["tuning", "🎛️ Live Speed / Fan / Z-Offset"],
      ["ifs", "🧵 Filament Slots & Spoolman"],
      ["files", "📂 Stored Files & Upload"],
      ["jog", "🕹️ XYZ Jog & Calibration"],
      ["console", "💻 G-Code Console"],
    ];

    let state = {initial_state_json};
    let activeCam = (state.cameras && state.cameras[0] && state.cameras[0].id) || "external";
    let camLoading = false;
    let lastCamPillsSig = "";

    document.getElementById("openPickerLink").href = PICKER_URL;
    const savedTheme = localStorage.getItem("ff_device_theme") || "dark";
    document.documentElement.setAttribute("data-theme", savedTheme);
    document.getElementById("btnTheme").onclick = () => {{
      const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
      document.documentElement.setAttribute("data-theme", next);
      localStorage.setItem("ff_device_theme", next);
    }};

    async function sendCmd(cmd, extra = {{}}) {{
      const res = await fetch(API_URL, {{
        method: "POST",
        headers: {{ "Content-Type": "application/json" }},
        body: JSON.stringify({{ entry_id: ENTRY_ID, token: TOKEN, cmd, ...extra }}),
      }});
      const data = await res.json();
      if (data.state) {{ state = data.state; render(); }}
      else if (data.error) alert(data.error);
    }}

    function closePowerModal() {{
      document.getElementById("powerOffModal").classList.remove("open");
    }}
    document.getElementById("btnModalCancel").onclick = closePowerModal;
    document.getElementById("powerOffModal").onclick = (ev) => {{
      if (ev.target.id === "powerOffModal") closePowerModal();
    }};
    document.getElementById("btnModalCoolOff").onclick = async () => {{
      closePowerModal();
      await sendCmd("schedule_cooldown_off");
    }};
    document.getElementById("btnModalForceOff").onclick = async () => {{
      closePowerModal();
      await sendCmd("force_power_off");
    }};

    window._toggleSmartPower = () => {{
      if (!state.plug_on) {{
        sendCmd("power", {{ on: true }});
        return;
      }}
      const st = String(state.printer_status || "").toLowerCase();
      const coolCutoff = Number(state.cooldown_temp || 50);
      const noz = Number(state.nozzle_temp || 0);
      let reason = "";
      if (state.printer_online && ["printing", "paused", "pausing", "heating"].includes(st)) {{
        reason = `A print is currently active (${{state.status_label}}). Cutting power now will abort the job and may cause nozzle heat creep.`;
      }} else if (state.printer_online && noz >= coolCutoff) {{
        reason = `The nozzle is still hot at ${{noz}}°C (safe cutoff: ${{coolCutoff}}°C). Cutting power before the hotend cools can cause heat creep and clogs.`;
      }}
      if (reason) {{
        document.getElementById("powerOffReason").textContent = reason;
        document.getElementById("powerOffModal").classList.add("open");
      }} else {{
        sendCmd("power", {{ on: false }});
      }}
    }};

    function refreshCameraFrame(force = false) {{
      const card = document.getElementById("cameraWidgetCard");
      const img = document.getElementById("liveCamImg");
      if (!card || !img || card.style.display === "none") return;
      if (camLoading && !force) return;
      camLoading = true;
      const url = `${{CAM_URL}}?entry_id=${{encodeURIComponent(ENTRY_ID)}}&token=${{encodeURIComponent(TOKEN)}}&feed=${{encodeURIComponent(activeCam)}}&t=${{Date.now()}}`;
      const pre = new Image();
      pre.onload = () => {{
        img.src = pre.src;
        camLoading = false;
      }};
      pre.onerror = () => {{
        camLoading = false;
      }};
      pre.src = url;
    }}

    document.getElementById("btnCustomize").onclick = () => {{
      const box = document.getElementById("customizerBox");
      box.style.display = box.style.display === "block" ? "none" : "block";
      const cur = new Set(state.widgets || []);
      document.getElementById("widgetCheckboxes").innerHTML = ALL_WIDGETS.map(([id, lbl]) => `
        <label class="chk-item">
          <input type="checkbox" value="${{id}}" ${{cur.has(id) ? "checked" : ""}} />
          <span>${{lbl}}</span>
        </label>
      `).join("");
    }};

    document.getElementById("btnSaveWidgets").onclick = async () => {{
      const checked = Array.from(document.querySelectorAll("#widgetCheckboxes input:checked")).map(i => i.value);
      await sendCmd("save_widgets", {{ widgets: checked }});
      document.getElementById("customizerBox").style.display = "none";
    }};

    function hasW(id) {{ return (state.widgets || []).includes(id); }}

    function renderCameraCardInPlace() {{
      const camCard = document.getElementById("cameraWidgetCard");
      const showCam = hasW("camera") && state.cameras && state.cameras.length > 0;
      if (!showCam) {{
        camCard.style.display = "none";
        return;
      }}
      if (!state.cameras.some(c => c.id === activeCam)) {{
        activeCam = state.cameras[0].id;
      }}
      const wasHidden = camCard.style.display === "none";
      camCard.style.display = "block";
      document.getElementById("camRecBadge").textContent = state.is_recording ? "🔴 REC" : "";

      const pillsSig = activeCam + "|" + state.cameras.map(c => c.id).join(",");
      if (pillsSig !== lastCamPillsSig) {{
        lastCamPillsSig = pillsSig;
        document.getElementById("camPillsRow").innerHTML = state.cameras
          .map(c => `<button type="button" class="${{c.id === activeCam ? "primary" : ""}}" onclick="window._setCam('${{c.id}}')">${{c.label}}</button>`)
          .join("");
      }}
      if (wasHidden) {{
        refreshCameraFrame(true);
      }}
    }}

    function render() {{
      document.getElementById("pName").textContent = state.printer_name || "FlashForge";
      document.getElementById("pBadge").textContent = state.status_label || "Offline";
      document.getElementById("pModel").textContent = state.model || "";

      renderCameraCardInPlace();

      const dyn = document.getElementById("dynamicWidgets");
      const cards = [];

      if (hasW("progress")) {{
        cards.push(`
          <div class="card">
            <h2><span>📊 Print Job</span><span>${{state.progress_pct}}% • ETA ${{state.time_remaining}}</span></h2>
            <div style="font-weight:700;font-size:0.9rem;margin-bottom:4px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">📄 ${{state.current_file}}</div>
            <div class="pbar"><div class="pfill" style="width:${{state.progress_pct}}%"></div></div>
            <div class="metrics" style="margin-bottom:10px;">
              <div class="metric"><div class="lbl">Progress</div><div class="val">${{state.progress_pct}}%</div></div>
              <div class="metric"><div class="lbl">Remaining</div><div class="val">${{state.time_remaining}}</div></div>
              <div class="metric"><div class="lbl">Layers</div><div class="val">${{state.layer}} / ${{state.total_layers || "--"}}</div></div>
            </div>
            <div class="row">
              <button type="button" onclick="window._cmd('pause')">⏸️ Pause</button>
              <button type="button" class="primary" onclick="window._cmd('resume')">▶️ Resume</button>
              <button type="button" class="danger" onclick="window._cmd('cancel')">⏹️ Cancel</button>
              <button type="button" class="ok" onclick="window._cmd('clear_bed')">🧹 Clear Plate</button>
            </div>
          </div>
        `);
      }}

      if (hasW("power")) {{
        cards.push(`
          <div class="card">
            <h2><span>🔌 Power & Lighting</span><span>${{state.waiting_for_cooldown ? "❄️ Cooling → Off..." : ""}}</span></h2>
            <div class="row">
              <button type="button" class="${{state.light_on ? "primary" : ""}}" onclick="window._cmd('light', {{on: ${{!state.light_on}}}})">💡 Light: ${{state.light_on ? "ON" : "OFF"}}</button>
              ${{state.has_smart_plug ? `
                <button type="button" class="${{state.plug_on ? "ok" : "danger"}}" onclick="window._toggleSmartPower()">🔌 Power: ${{state.plug_on ? "ON" : "OFF"}}</button>
              ` : ""}}
            </div>
          </div>
        `);
      }}

      if (hasW("temps")) {{
        cards.push(`
          <div class="card">
            <h2><span>🌡️ Temperatures</span></h2>
            <div class="row">
              <span>🔥 Nozzle: <strong>${{state.nozzle_temp}}°C</strong> / ${{state.nozzle_target}}°C</span>
              <div>
                <input type="number" id="inNoz" value="${{state.nozzle_target}}" style="width:66px;" />
                <button type="button" onclick="window._cmd('set_nozzle', {{temp: document.getElementById('inNoz').value}})">Set</button>
                <button type="button" onclick="window._cmd('set_nozzle', {{temp: 0}})">Off</button>
              </div>
            </div>
            <div class="row">
              <span>♨️ Bed: <strong>${{state.bed_temp}}°C</strong> / ${{state.bed_target}}°C</span>
              <div>
                <input type="number" id="inBed" value="${{state.bed_target}}" style="width:66px;" />
                <button type="button" onclick="window._cmd('set_bed', {{temp: document.getElementById('inBed').value}})">Set</button>
                <button type="button" onclick="window._cmd('set_bed', {{temp: 0}})">Off</button>
              </div>
            </div>
          </div>
        `);
      }}

      if (hasW("tuning")) {{
        cards.push(`
          <div class="card">
            <h2><span>🎛️ Live Print Tuning</span></h2>
            <div class="row"><span>⚡ Speed (${{state.speed_pct}}%)</span><input type="range" min="10" max="200" step="5" value="${{state.speed_pct}}" onchange="window._cmd('set_params', {{speed_pct: this.value}})" /></div>
            <div class="row"><span>🌀 Fan (${{state.fan_pct}}%)</span><input type="range" min="0" max="100" step="5" value="${{state.fan_pct}}" onchange="window._cmd('set_params', {{fan_pct: this.value}})" /></div>
            <div class="row"><span>📏 Z-Offset (mm)</span><input type="number" step="0.005" value="${{state.z_offset}}" style="width:88px;" onchange="window._cmd('set_params', {{z_offset: this.value}})" /></div>
          </div>
        `);
      }}

      if (hasW("ifs") && state.slots && state.slots.length) {{
        const slotCards = state.slots.map(s => {{
          const sp = s.assigned_spool;
          const col = (sp && sp.color_hex) || s.printer_color || "#64748b";
          const title = sp ? `#${{sp.id}} ${{sp.material}}` : (s.has_filament ? (s.printer_material || "Loaded") : "Empty");
          const sub = sp ? `${{sp.vendor}} • ${{sp.remaining_weight ?? "?"}}g` : "Unassigned";
          return `
            <div class="slot">
              <div class="row" style="margin-bottom:4px;"><strong>Slot ${{s.slot}}</strong><span class="swatch" style="background:${{col}}"></span></div>
              <div style="font-size:0.84rem;font-weight:700;">${{title}}</div>
              <div style="font-size:0.74rem;color:var(--muted);margin-bottom:6px;">${{sub}}</div>
              <div class="row" style="margin:0;">
                <a href="${{PICKER_URL}}&slot=${{s.slot}}" target="_blank" style="color:var(--accent);font-size:0.76rem;font-weight:700;text-decoration:none;">🧵 Pick</a>
                ${{state.has_ifs ? `<button type="button" onclick="window._cmd('ifs_load', {{slot:${{s.slot}}}})">⬇️</button><button type="button" onclick="window._cmd('ifs_unload', {{slot:${{s.slot}}}})">⬆️</button>` : ""}}
              </div>
            </div>`;
        }}).join("");
        cards.push(`<div class="card"><h2><span>🧵 Filament & ${{state.provider_label}}</span></h2><div class="slots">${{slotCards}}</div></div>`);
      }}

      if (hasW("files") && state.files_enabled) {{
        const opts = (state.gcode_files || []).map(f => `<option value="${{f}}" ${{f === state.selected_file ? "selected" : ""}}>${{f}}</option>`).join("");
        cards.push(`
          <div class="card">
            <h2><span>📂 Files & Upload</span></h2>
            <div class="row">
              <select id="selFile" style="flex:1;">${{opts || "<option>No files</option>"}}</select>
              <button type="button" class="primary" onclick="window._cmd('start_print', {{filename: document.getElementById('selFile').value}})">🚀 Print</button>
            </div>
            <div class="row">
              <input type="file" id="upFile" accept=".gcode,.3mf,.gx" style="flex:1;" />
              <button type="button" onclick="window._upload(false)">⬆️ Upload</button>
              <button type="button" class="primary" onclick="window._upload(true)">⬆️ & Print</button>
            </div>
          </div>
        `);
      }}

      if (hasW("jog")) {{
        cards.push(`
          <div class="card">
            <h2><span>🕹️ Motion & Calibration</span></h2>
            <div class="row">
              <div class="xy">
                <div></div><button onclick="window._cmd('jog',{{axis:'y',distance:10}})">Y+</button><div></div>
                <button onclick="window._cmd('jog',{{axis:'x',distance:-10}})">X-</button><button onclick="window._cmd('home')">🏠</button><button onclick="window._cmd('jog',{{axis:'x',distance:10}})">X+</button>
                <div></div><button onclick="window._cmd('jog',{{axis:'y',distance:-10}})">Y-</button><div></div>
              </div>
              <div style="display:flex;flex-direction:column;gap:6px;">
                <button onclick="window._cmd('jog',{{axis:'z',distance:-10}})">Z ▲ 10mm</button>
                <button onclick="window._cmd('jog',{{axis:'z',distance:10}})">Z ▼ 10mm</button>
                <button onclick="window._cmd('calibrate',{{leveling:true,vibration:false}})">📐 Level Bed</button>
              </div>
            </div>
          </div>
        `);
      }}

      if (hasW("console") && state.supports_tcp_gcode) {{
        cards.push(`
          <div class="card">
            <h2><span>💻 Raw G-Code Console</span></h2>
            <div class="row">
              <input type="text" id="inGcode" placeholder="e.g. M115 or M105" style="flex:1;" />
              <button type="button" class="primary" onclick="window._cmd('gcode', {{command: document.getElementById('inGcode').value}})">Send</button>
            </div>
            <pre style="background:var(--surface);padding:8px;border-radius:8px;font-size:0.76rem;white-space:pre-wrap;margin:0;">${{state.last_gcode_response || "Ready"}}</pre>
          </div>
        `);
      }}

      dyn.innerHTML = cards.join("");
    }}

    window._cmd = sendCmd;
    window._setCam = (id) => {{
      activeCam = id;
      renderCameraCardInPlace();
      refreshCameraFrame(true);
    }};
    window._upload = async (printNow) => {{
      const f = document.getElementById("upFile").files[0];
      if (!f) return alert("Choose a file first.");
      const fd = new FormData();
      fd.append("entry_id", ENTRY_ID);
      fd.append("token", TOKEN);
      fd.append("print_now", printNow ? "true" : "false");
      fd.append("file", f, f.name);
      const r = await fetch(UPLOAD_URL, {{ method: "POST", body: fd }});
      const d = await r.json();
      alert(d.ok ? "Uploaded " + f.name : (d.error || "Upload failed"));
    }};

    render();
    refreshCameraFrame(true);
    // Double-buffered flicker-free camera loop (offscreen Image preload swaps atomically)
    setInterval(() => refreshCameraFrame(false), 1200);
    // Telemetry refresh every 3s without ever touching the live camera <img> DOM element
    setInterval(async () => {{
      const activeTag = document.activeElement && document.activeElement.tagName;
      if (activeTag === "INPUT" || activeTag === "SELECT") return;
      try {{
        const res = await fetch(`${{API_URL}}?entry_id=${{encodeURIComponent(ENTRY_ID)}}&token=${{encodeURIComponent(TOKEN)}}`);
        if (res.ok) {{ state = await res.json(); render(); }}
      }} catch (_e) {{}}
    }}, 3000);
  </script>
</body>
</html>"""
