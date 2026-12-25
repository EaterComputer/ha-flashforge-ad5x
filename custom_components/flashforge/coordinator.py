"""Central DataUpdateCoordinator for FlashForge printers (AD5X, 5M, 5M Pro, Creator 5)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import logging
from pathlib import Path
import secrets
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .api import (
    FlashForgeApiClient,
    FlashForgeAuthError,
    FlashForgeConnectionError,
    FlashForgeError,
)
from .const import (
    ACTION_FILAMENT_PAUSE,
    API_BASE,
    CONF_CHECK_CODE,
    CONF_ENABLE_ESPHOME_NFC,
    CONF_ENABLE_FILES,
    CONF_ENABLE_FIRMWARE_CHECK,
    CONF_ENABLE_GCODE_CONSOLE,
    CONF_ENABLE_SPOOLMAN,
    CONF_ESPHOME_NFC_DEVICE_ID,
    CONF_EXTERNAL_CAMERA_ENTITY,
    CONF_EXTERNAL_URL_OVERRIDE,
    CONF_FILAMENT_PROVIDER,
    CONF_FILAMENT_SAFETY_MARGIN_G,
    CONF_HOST,
    CONF_NAME,
    CONF_NATIVE_STREAM_OVERRIDE,
    CONF_NOTIFY_ATTACH_SNAPSHOT,
    CONF_NOTIFY_FILAMENT_LOADED,
    CONF_NOTIFY_INSUFFICIENT_FILAMENT,
    CONF_NOTIFY_PRINT_CANCELED,
    CONF_NOTIFY_PRINT_COMPLETED,
    CONF_NOTIFY_PRINT_PAUSED,
    CONF_NOTIFY_PRINT_STARTED,
    CONF_NOTIFY_TARGETS,
    CONF_ORCA_WIDGETS,
    CONF_PRINTER_MODEL,
    CONF_PURGE_MM_PER_SWAP,
    CONF_SERIAL_NUMBER,
    CONF_SNAP_PRINTER_COLORS,
    CONF_SPOOLMAN_LOCATION_PREFIX,
    CONF_SPOOLMAN_URL,
    DEFAULT_FILAMENT_SAFETY_MARGIN_G,
    DEFAULT_NAME,
    DEFAULT_ORCA_WIDGETS,
    DEFAULT_PURGE_MM_PER_SWAP,
    DEFAULT_SPOOLMAN_LOCATION_PREFIX,
    DOMAIN,
    MODEL_AUTO,
    MODEL_CAPABILITIES,
    POLL_INTERVAL_IDLE,
    POLL_INTERVAL_OFFLINE,
    POLL_INTERVAL_PRINTING,
    PROVIDER_SPOOLMAN,
    PrinterModelCapabilities,
    STORAGE_KEY_PREFIX,
    STORAGE_VERSION,
    detect_model_from_info,
    format_duration_short,
    normalize_hex_color,
    snap_to_ad5x_palette,
)
from .discovery import async_discover_printers
from .obico import ObicoManager
from .power import SmartPlugPowerManager
from .recorder import PrintRecorderManager
from .spoolman import SpoolmanClient, SpoolmanError, normalize_tag_uid
from .timelapse import TimelapseManager

_LOGGER = logging.getLogger(__name__)

# Notification defaults when a user hasn't opened Notification Settings yet
_DEFAULT_NOTIFY_ENABLED: dict[str, bool] = {
    CONF_NOTIFY_PRINT_STARTED: False,
    CONF_NOTIFY_PRINT_COMPLETED: True,
    CONF_NOTIFY_PRINT_PAUSED: True,
    CONF_NOTIFY_PRINT_CANCELED: True,
    CONF_NOTIFY_FILAMENT_LOADED: True,
    CONF_NOTIFY_INSUFFICIENT_FILAMENT: True,
}


class FlashForgeCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Central coordinator orchestrating polling, multi-model features, filament, power, cameras, and alerts."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        session = async_get_clientsession(hass)

        self.api = FlashForgeApiClient(
            session=session,
            host=str(self.get_conf(CONF_HOST, "")),
            serial_number=str(self.get_conf(CONF_SERIAL_NUMBER, "")),
            check_code=str(self.get_conf(CONF_CHECK_CODE, "")),
        )

        self.spoolman: SpoolmanClient | None = None
        if self.spoolman_enabled and self.get_conf(CONF_SPOOLMAN_URL):
            self.spoolman = SpoolmanClient(
                session=session,
                base_url=str(self.get_conf(CONF_SPOOLMAN_URL)),
                provider=str(self.get_conf(CONF_FILAMENT_PROVIDER, PROVIDER_SPOOLMAN)),
            )

        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{STORAGE_KEY_PREFIX}_{entry.entry_id}"
        )
        self.persistent_state: dict[str, Any] = {}

        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.entry_id}",
            update_interval=timedelta(seconds=POLL_INTERVAL_IDLE),
        )

        self.power_manager = SmartPlugPowerManager(hass, self)
        self.obico_manager = ObicoManager(hass, self)
        self.timelapse_manager = TimelapseManager(hass, self)
        self.recorder_manager = PrintRecorderManager(hass, self)

        self.printer_online: bool = False
        self._logged_offline: bool = False
        self._first_online_poll_done: bool = False

        # Detected model key (refined automatically on first `/detail` response)
        self._detected_model: str = detect_model_from_info(
            configured_model=self.get_conf(CONF_PRINTER_MODEL, MODEL_AUTO),
            name=str(self.get_conf(CONF_NAME, DEFAULT_NAME)),
        )

        # Auxiliary cached state
        self.spools_cache: dict[int, dict[str, Any]] = {}
        self.gcode_files: list[str] = []
        self.gcode_details: list[dict[str, Any]] = []
        self.selected_file: str = ""
        self.thumbnail_bytes: bytes | None = None
        self.thumbnail_filename: str = ""
        self.last_gcode_response: str = ""
        self.firmware_info: dict[str, Any] = {"up_to_date": True, "packages": {}, "release_notes": ""}
        self.last_filament_check: dict[str, Any] = {"sufficient": True, "checked_file": "", "issues": []}
        self.manual_extruder_target: int = 0
        self.manual_bed_target: int = 0
        self.jog_step_mm: float = 10.0

        # IFS & Filament tracking state
        self._prev_slot_has_filament: dict[int, bool] = {}
        self.pending_filament_slot: int | None = None
        self.pending_filament_timestamp: float = 0.0
        self.active_picker_slot: int | None = None
        self.last_scanned_tag: dict[str, Any] | None = None
        self._unsub_tag_scanned: Any = None
        self._unsub_mobile_actions: Any = None

        # Active print tracking
        self._prev_status: str = "offline"
        self._prev_layer: int = 0
        self._print_active_slot: int = 0
        self._checked_print_job_id: str = ""
        self._prev_cumulative_m: float | None = None
        self._prev_est_progress_mm: float = 0.0
        self._pending_usage_mm: dict[int, float] = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0}
        self._last_usage_flush_mono: float = 0.0
        self._last_aux_refresh_mono: float = 0.0
        self._last_ip_rescan_mono: float = 0.0

    def get_conf(self, key: str, default: Any = None) -> Any:
        if key in self.entry.options:
            return self.entry.options[key]
        return self.entry.data.get(key, default)

    @property
    def model_key(self) -> str:
        override = self.get_conf(CONF_PRINTER_MODEL, MODEL_AUTO)
        if override and override in MODEL_CAPABILITIES:
            return str(override)
        return self._detected_model

    @property
    def capabilities(self) -> PrinterModelCapabilities:
        return MODEL_CAPABILITIES[self.model_key]

    @property
    def slot_ids(self) -> tuple[int, ...]:
        return tuple(range(1, self.capabilities.slot_count + 1))

    @property
    def printer_name(self) -> str:
        detail_name = (self.data or {}).get("detail", {}).get("name")
        if detail_name:
            return str(detail_name)
        return str(self.get_conf(CONF_NAME, DEFAULT_NAME))

    @property
    def device_info(self) -> DeviceInfo:
        detail = (self.data or {}).get("detail") or {}
        return DeviceInfo(
            identifiers={(DOMAIN, str(self.get_conf(CONF_SERIAL_NUMBER, self.entry.entry_id)))},
            name=str(self.get_conf(CONF_NAME, DEFAULT_NAME)),
            manufacturer="FlashForge",
            model=self.capabilities.display_name,
            sw_version=detail.get("firmwareVersion") or None,
            configuration_url=self.build_device_url(),
        )

    @property
    def spoolman_enabled(self) -> bool:
        return bool(self.get_conf(CONF_ENABLE_SPOOLMAN, False) and self.get_conf(CONF_SPOOLMAN_URL))

    @property
    def esphome_nfc_enabled(self) -> bool:
        return bool(self.spoolman_enabled and self.get_conf(CONF_ENABLE_ESPHOME_NFC, False))

    @property
    def files_enabled(self) -> bool:
        return bool(self.get_conf(CONF_ENABLE_FILES, True))

    @property
    def gcode_console_enabled(self) -> bool:
        return bool(
            self.capabilities.supports_tcp_gcode
            and self.get_conf(CONF_ENABLE_GCODE_CONSOLE, False)
        )

    @property
    def firmware_check_enabled(self) -> bool:
        return bool(self.get_conf(CONF_ENABLE_FIRMWARE_CHECK, False))

    @property
    def snap_printer_colors(self) -> bool:
        if "snap_printer_colors" in self.persistent_state:
            return bool(self.persistent_state["snap_printer_colors"])
        return bool(self.get_conf(CONF_SNAP_PRINTER_COLORS, True))

    @property
    def purge_mm_per_swap(self) -> float:
        if "purge_mm_per_swap" in self.persistent_state:
            return float(self.persistent_state["purge_mm_per_swap"])
        return float(self.get_conf(CONF_PURGE_MM_PER_SWAP, DEFAULT_PURGE_MM_PER_SWAP))

    @property
    def filament_safety_margin_g(self) -> float:
        return float(
            self.get_conf(CONF_FILAMENT_SAFETY_MARGIN_G, DEFAULT_FILAMENT_SAFETY_MARGIN_G)
        )

    @property
    def filament_auto_pause_enabled(self) -> bool:
        return bool(self.persistent_state.get("filament_auto_pause", False))

    @property
    def orca_widgets(self) -> list[str]:
        stored = self.persistent_state.get("orca_widgets")
        if isinstance(stored, list) and stored:
            return [str(w) for w in stored]
        conf_w = self.get_conf(CONF_ORCA_WIDGETS)
        if isinstance(conf_w, list) and conf_w:
            return [str(w) for w in conf_w]
        return list(DEFAULT_ORCA_WIDGETS)

    @property
    def printer_status(self) -> str:
        if not self.printer_online:
            return "offline"
        return str((self.data or {}).get("detail", {}).get("status") or "unknown").lower()

    @property
    def is_printing(self) -> bool:
        return self.printer_online and self.printer_status in ("printing", "heating", "calibrating")

    @property
    def extruder_temp(self) -> float:
        detail = (self.data or {}).get("detail") or {}
        try:
            return float(detail.get("rightTemp") or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @property
    def bed_temp(self) -> float:
        detail = (self.data or {}).get("detail") or {}
        try:
            return float(detail.get("platTemp") or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @property
    def remaining_seconds(self) -> int:
        """Compute accurate remaining print time in seconds."""
        if not self.printer_online:
            return 0
        d = (self.data or {}).get("detail") or {}
        if self.printer_status not in ("printing", "paused", "pausing", "heating"):
            return 0
        est_total = int(float(d.get("estimatedTime") or 0))
        elapsed = int(float(d.get("printDuration") or 0))
        if est_total > 0:
            return max(0, est_total - elapsed)
        prog = float(d.get("printProgress") or 0.0)
        if 0.02 <= prog < 1.0 and elapsed > 10:
            est_from_prog = elapsed / prog
            return max(0, int(est_from_prog - elapsed))
        return 0

    @property
    def time_remaining_str(self) -> str:
        rem = self.remaining_seconds
        if rem <= 0:
            return "--"
        return format_duration_short(rem)

    @property
    def eta_iso(self) -> str | None:
        rem = self.remaining_seconds
        if rem <= 0:
            return None
        return (datetime.now() + timedelta(seconds=rem)).isoformat(timespec="minutes")

    @property
    def native_camera_stream_url(self) -> str | None:
        override = str(self.get_conf(CONF_NATIVE_STREAM_OVERRIDE, "") or "").strip()
        if override:
            return override
        detail = (self.data or {}).get("detail") or {}
        url = str(detail.get("cameraStreamUrl") or "").strip()
        if url and url.lower() not in ("none", "null", "unknown"):
            return url
        if detail.get("camera") == 1 and self.api.host:
            return f"http://{self.api.host}:8080/?action=stream"
        return None

    @property
    def picker_token(self) -> str:
        tok = self.persistent_state.get("picker_token")
        if not tok:
            tok = secrets.token_urlsafe(24)
            self.persistent_state["picker_token"] = tok
        return str(tok)

    def _get_base_ha_url(self, prefer_external: bool = False) -> str:
        """Resolve external HTTPS or internal HA base URL (respecting custom override)."""
        if prefer_external:
            override = str(self.get_conf(CONF_EXTERNAL_URL_OVERRIDE, "") or "").strip().rstrip("/")
            if override:
                return override
            try:
                return get_url(self.hass, prefer_external=True, allow_internal=False).rstrip("/")
            except NoURLAvailableError:
                pass
        try:
            return get_url(self.hass, prefer_external=prefer_external).rstrip("/")
        except NoURLAvailableError:
            return ""

    def build_picker_url(
        self,
        slot: int = 1,
        relative: bool = False,
        prefer_external: bool = True,
        auto_qr: bool = False,
    ) -> str:
        """Construct URL to the Spool Picker Web UI (using External HTTPS when available for QR camera!)."""
        rel = (
            f"{API_BASE}/picker"
            f"?entry_id={self.entry.entry_id}&slot={int(slot)}&token={self.picker_token}"
        )
        if auto_qr:
            rel += "&qr=1"
        if relative:
            return rel
        base = self._get_base_ha_url(prefer_external=prefer_external)
        return f"{base}{rel}" if base else rel

    def build_device_url(self, prefer_external: bool = False) -> str:
        """Construct standalone customizable OrcaSlicer Device Page URL."""
        rel = f"{API_BASE}/device?entry_id={self.entry.entry_id}&token={self.picker_token}"
        base = self._get_base_ha_url(prefer_external=prefer_external)
        return f"{base}{rel}" if base else rel

    async def async_initialize(self) -> None:
        loaded = await self._store.async_load()
        self.persistent_state = dict(loaded) if isinstance(loaded, dict) else {}

        if "picker_token" not in self.persistent_state:
            self.persistent_state["picker_token"] = secrets.token_urlsafe(24)
        self.persistent_state.setdefault("slot_spools", {})
        self.persistent_state.setdefault("previous_locations", {})
        self.persistent_state.setdefault("queued_slot_configs", {})
        self.persistent_state.setdefault(
            "print_options",
            {
                "leveling": True,
                "flow": False,
                "inspection": False,
                "print_now": True,
            },
        )
        await self._store.async_save(self.persistent_state)

        await self.power_manager.async_setup()
        await self.timelapse_manager.async_setup()
        await self.recorder_manager.async_setup()
        await self.obico_manager.async_setup()

        if self._unsub_tag_scanned:
            self._unsub_tag_scanned()
            self._unsub_tag_scanned = None
        if self.esphome_nfc_enabled:
            self._unsub_tag_scanned = self.hass.bus.async_listen(
                "tag_scanned", self._handle_ha_tag_scanned
            )

        if self._unsub_mobile_actions:
            self._unsub_mobile_actions()
        self._unsub_mobile_actions = self.hass.bus.async_listen(
            "mobile_app_notification_action", self._handle_filament_notification_action
        )

        if self.spoolman:
            await self.async_refresh_spoolman_cache()

    async def async_shutdown_managers(self) -> None:
        if self._unsub_tag_scanned:
            self._unsub_tag_scanned()
            self._unsub_tag_scanned = None
        if self._unsub_mobile_actions:
            self._unsub_mobile_actions()
            self._unsub_mobile_actions = None
        self.power_manager.async_unload()
        self.obico_manager.async_unload()
        self.timelapse_manager.async_unload()
        await self.recorder_manager.async_unload()

    @callback
    def _handle_filament_notification_action(self, event: Event) -> None:
        action = str(event.data.get("action") or "")
        if action == f"{ACTION_FILAMENT_PAUSE}_{self.entry.entry_id}":
            self.hass.async_create_task(self.api.async_job_control("pause"))

    async def async_update_persistent_state(self, updates: dict[str, Any]) -> None:
        self.persistent_state.update(updates)
        await self._store.async_save(self.persistent_state)
        self.async_update_listeners()

    async def _async_heal_dhcp_ip(self) -> None:
        target_sn = self.api.serial_number.strip().upper()
        if not target_sn:
            return
        for p in await async_discover_printers(self.hass, timeout=1.5):
            if p.serial_number.upper() == target_sn and p.ip_address != self.api.host:
                _LOGGER.info(
                    "Detected FlashForge (%s) moved to new LAN IP %s (was %s); updating automatically.",
                    target_sn,
                    p.ip_address,
                    self.api.host,
                )
                self.api.host = p.ip_address
                new_data = {**self.entry.data, CONF_HOST: p.ip_address}
                new_opts = (
                    {**self.entry.options, CONF_HOST: p.ip_address}
                    if CONF_HOST in self.entry.options
                    else dict(self.entry.options)
                )
                self.hass.config_entries.async_update_entry(
                    self.entry, data=new_data, options=new_opts
                )
                await self.async_request_refresh()
                return

    async def async_on_plug_power_changed(self, powered_on: bool) -> None:
        if not powered_on:
            if self._pending_usage_mm and any(v > 0 for v in self._pending_usage_mm.values()):
                await self._async_flush_spoolman_usage()
            if self.recorder_manager.is_recording:
                await self.recorder_manager.async_stop_recording()
            self.printer_online = False
            self._prev_status = "offline"
            await self.obico_manager.async_on_printer_offline(immediate=True)
            self.data = {"online": False, "detail": {}}
            self.update_interval = None
            self.async_update_listeners()
        else:
            await self.obico_manager.async_on_printer_online()
            self.update_interval = timedelta(seconds=POLL_INTERVAL_IDLE)
            await self.async_request_refresh()

    async def _async_update_data(self) -> dict[str, Any]:
        if self.power_manager.is_plug_off():
            self.printer_online = False
            self.update_interval = None
            return {"online": False, "detail": {}}

        try:
            detail = await self.api.async_get_detail(timeout=2.5)
        except FlashForgeAuthError as err:
            _LOGGER.error("FlashForge authentication rejected: %s", err)
            self.printer_online = False
            self.update_interval = timedelta(seconds=POLL_INTERVAL_OFFLINE)
            return {"online": False, "detail": {}, "auth_error": str(err)}
        except FlashForgeConnectionError as err:
            if self.printer_online or not self._logged_offline:
                _LOGGER.info(
                    "FlashForge printer at %s is offline (%s); polling every %ss.",
                    self.api.host,
                    err,
                    POLL_INTERVAL_OFFLINE,
                )
                self._logged_offline = True
            was_online = self.printer_online
            self.printer_online = False
            self.update_interval = timedelta(seconds=POLL_INTERVAL_OFFLINE)
            if was_online:
                await self.obico_manager.async_on_printer_offline(immediate=False)
                if self.recorder_manager.is_recording:
                    await self.recorder_manager.async_stop_recording()
            now_m = time.monotonic()
            if (now_m - self._last_ip_rescan_mono) >= 300.0:
                self._last_ip_rescan_mono = now_m
                self.hass.async_create_task(self._async_heal_dhcp_ip())
            return {"online": False, "detail": {}}

        just_came_online = not self.printer_online
        self.printer_online = True
        self._detected_model = detect_model_from_info(
            configured_model=self.get_conf(CONF_PRINTER_MODEL, MODEL_AUTO),
            detail=detail,
            name=str(self.get_conf(CONF_NAME, DEFAULT_NAME)),
        )

        if just_came_online:
            self._logged_offline = False
            _LOGGER.info(
                "Connected to FlashForge %s (%s)",
                self.capabilities.display_name,
                self.api.host,
            )
            await self.obico_manager.async_on_printer_online()
            if not self.power_manager.has_smart_plug:
                self.power_manager.schedule_camera_integration_reload()

        status = str(detail.get("status") or "ready").lower()
        fast_states = ("printing", "pausing", "heating", "calibrating", "busy")
        self.update_interval = timedelta(
            seconds=POLL_INTERVAL_PRINTING if status in fast_states else POLL_INTERVAL_IDLE
        )

        await self._async_process_status_and_layers(detail, status)
        await self._async_process_ifs_slots(detail, status)
        await self._async_track_filament_usage(detail, status)

        now_mono = time.monotonic()
        if just_came_online or (now_mono - self._last_aux_refresh_mono) >= 60.0:
            self._last_aux_refresh_mono = now_mono
            self.hass.async_create_task(self._async_refresh_auxiliary_data(detail))

        return {"online": True, "detail": detail}

    async def _async_capture_notification_snapshot(self) -> str | None:
        """Capture external/native camera snapshot into `/config/www/` for push notifications."""
        if not self.get_conf(CONF_NOTIFY_ATTACH_SNAPSHOT, True):
            return None
        cam_ent = str(self.get_conf(CONF_EXTERNAL_CAMERA_ENTITY, "") or "").strip()
        if not cam_ent:
            return None
        try:
            from homeassistant.components.camera import async_get_image

            img = await async_get_image(self.hass, cam_ent)
            if img and img.content:
                www_dir = Path(self.hass.config.path("www"))
                out_file = www_dir / f"flashforge_snap_{self.entry.entry_id}.jpg"
                await asyncio.to_thread(www_dir.mkdir, parents=True, exist_ok=True)
                await asyncio.to_thread(out_file.write_bytes, img.content)
                return f"/local/{out_file.name}?t={int(time.time())}"
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Notification snapshot capture skipped: %s", err)
        return None

    async def _async_process_status_and_layers(
        self, detail: dict[str, Any], status: str
    ) -> None:
        prev = self._prev_status
        self._prev_status = status

        layer = int(detail.get("printLayer") or 0)
        if layer != self._prev_layer:
            if layer > self._prev_layer and status == "printing":
                self.timelapse_manager.on_layer_changed(layer)
            self._prev_layer = layer

        print_file = str(detail.get("printFileName") or "")

        if prev != status:
            if status == "printing":
                self.power_manager.on_print_started()
                await self.obico_manager.async_on_print_state_changed(True)
                if print_file:
                    self.hass.async_create_task(self.async_refresh_thumbnail(print_file))
                if self.recorder_manager.enabled:
                    self.hass.async_create_task(
                        self.recorder_manager.async_start_recording(print_file)
                    )

                if prev not in ("paused", "pausing"):
                    # Brand-new print job started!
                    est_str = format_duration_short(detail.get("estimatedTime"))
                    await self.async_notify_event(
                        CONF_NOTIFY_PRINT_STARTED,
                        title=f"🖨️ Print Started — {self.printer_name}",
                        message=f"Printing **{print_file or 'job'}**"
                        + (f" (est. {est_str})." if est_str != "0m" else "."),
                        tag=f"flashforge_job_{self.entry.entry_id}",
                    )
                    # Check filament sufficiency (considering matching backup spools!)
                    job_sig = f"{print_file}:{int(detail.get('estimatedTime') or 0)}"
                    if job_sig != self._checked_print_job_id:
                        self._checked_print_job_id = job_sig
                        self.hass.async_create_task(
                            self.async_check_filament_sufficiency(detail=detail, notify=True)
                        )
                else:
                    await self.async_notify_event(
                        CONF_NOTIFY_PRINT_PAUSED,
                        title=f"▶️ Print Resumed — {self.printer_name}",
                        message=f"Resumed printing **{print_file or 'job'}**.",
                        tag=f"flashforge_job_{self.entry.entry_id}",
                    )

            elif status in ("paused", "pausing") and prev == "printing":
                await self.async_notify_event(
                    CONF_NOTIFY_PRINT_PAUSED,
                    title=f"⏸️ Print Paused — {self.printer_name}",
                    message=f"Paused **{print_file or 'job'}** at {round(float(detail.get('printProgress') or 0) * 100)}%.",
                    tag=f"flashforge_job_{self.entry.entry_id}",
                )

            elif prev in ("printing", "paused", "pausing") and status in (
                "completed",
                "cancel",
                "cancelled",
                "error",
                "ready",
            ):
                self._checked_print_job_id = ""
                await self.obico_manager.async_on_print_state_changed(False)
                if self.recorder_manager.is_recording:
                    self.hass.async_create_task(self.recorder_manager.async_stop_recording())

                if status == "completed":
                    self.timelapse_manager.on_print_completed()
                    self.power_manager.on_print_completed()
                    snap = await self._async_capture_notification_snapshot()
                    elapsed_str = format_duration_short(detail.get("printDuration"))
                    await self.async_notify_event(
                        CONF_NOTIFY_PRINT_COMPLETED,
                        title=f"✅ Print Completed — {self.printer_name}",
                        message=f"Finished **{print_file or 'print job'}** in {elapsed_str}!",
                        tag=f"flashforge_job_{self.entry.entry_id}",
                        image=snap,
                    )
                elif status in ("cancel", "cancelled", "error"):
                    snap = await self._async_capture_notification_snapshot()
                    label = "Print Error" if status == "error" else "Print Canceled"
                    await self.async_notify_event(
                        CONF_NOTIFY_PRINT_CANCELED,
                        title=f"🛑 {label} — {self.printer_name}",
                        message=f"**{print_file or 'Job'}** stopped ({label.lower()}) at {round(float(detail.get('printProgress') or 0) * 100)}%.",
                        tag=f"flashforge_job_{self.entry.entry_id}",
                        image=snap,
                    )

    async def async_check_filament_sufficiency(
        self,
        detail: dict[str, Any] | None = None,
        filename: str | None = None,
        notify: bool = True,
    ) -> dict[str, Any]:
        """Check if loaded spools (+ matching backup spools of same color & material) can finish the print."""
        if not self.spoolman_enabled:
            return {"sufficient": True, "checked_file": filename or "", "issues": []}

        d = detail if isinstance(detail, dict) else ((self.data or {}).get("detail") or {})
        job_file = filename or str(d.get("printFileName") or self.selected_file or "")
        matl = d.get("matlStationInfo") or {}
        raw_slots: dict[int, dict[str, Any]] = {}
        for item in matl.get("slotInfos") or []:
            if isinstance(item, dict) and item.get("slotId") in (1, 2, 3, 4):
                raw_slots[int(item["slotId"])] = item

        def _slot_profile(slot_num: int) -> dict[str, Any]:
            sp = self.get_assigned_spool(slot_num)
            si = raw_slots.get(slot_num) or {}
            has_fil = bool(si.get("hasFilament", True)) if raw_slots else (sp is not None)
            mat = (
                (str(sp.get("material")) if sp else "")
                or str(si.get("materialName") or "")
            ).strip().upper()
            raw_col = (
                (sp.get("color_hex") if sp else None)
                or si.get("materialColor")
                or "#FFFFFF"
            )
            snapped = snap_to_ad5x_palette(raw_col)
            rem_g: float | None = None
            if sp:
                if sp.get("remaining_weight") is not None:
                    rem_g = float(sp["remaining_weight"])
                elif sp.get("remaining_length_mm") is not None:
                    dens = float(sp.get("density") or 1.24)
                    diam = float(sp.get("diameter") or 1.75)
                    area_mm2 = 3.14159265 * (diam / 2.0) ** 2
                    rem_g = (float(sp["remaining_length_mm"]) * area_mm2 / 1000.0) * dens
            return {
                "slot": slot_num,
                "has_filament": has_fil,
                "spool": sp,
                "material": mat,
                "snapped_color": snapped,
                "remaining_g": rem_g,
            }

        profiles = {s: _slot_profile(s) for s in self.slot_ids}

        # Group slots by (material, snapped_color) so AD5X automatic same-color/type backup spools are pooled!
        def _pooled_available_for_slot(primary_slot: int) -> tuple[float | None, list[int]]:
            p = profiles.get(primary_slot)
            if not p or p["remaining_g"] is None:
                return None, []
            total = p["remaining_g"]
            backups: list[int] = []
            if self.capabilities.has_ifs and p["material"]:
                for other_slot, op in profiles.items():
                    if other_slot == primary_slot:
                        continue
                    if (
                        op["has_filament"]
                        and op["remaining_g"] is not None
                        and op["material"] == p["material"]
                        and op["snapped_color"] == p["snapped_color"]
                    ):
                        total += op["remaining_g"]
                        backups.append(other_slot)
            return round(total, 1), backups

        # Determine required grams per slot (per-tool if gcodeToolDatas exposes per-tool weights, else total estimate)
        est_weight_g = float(d.get("estimatedRightWeight") or 0.0)
        est_len_mm = float(d.get("estimatedRightLen") or 0.0)
        if est_weight_g <= 0.0 and est_len_mm > 0.0:
            est_weight_g = (est_len_mm * 2.40528 / 1000.0) * 1.24

        margin = max(0.0, self.filament_safety_margin_g)
        issues: list[dict[str, Any]] = []

        # Check multi-tool breakdown if available in gcode_details
        matched_detail = next(
            (g for g in self.gcode_details if g.get("gcodeFileName") == job_file), None
        )
        tool_datas = (
            matched_detail.get("gcodeToolDatas")
            if isinstance(matched_detail, dict) and isinstance(matched_detail.get("gcodeToolDatas"), list)
            else []
        )
        per_tool_weights = [
            float(td.get("materialWeight") or td.get("filamentWeight") or 0.0)
            for td in tool_datas
        ]

        if tool_datas and sum(per_tool_weights) > 0:
            mappings = self.build_material_mappings(filename=job_file)
            need_by_slot: dict[int, float] = {}
            for idx, mp in enumerate(mappings):
                s_id = int(mp["slotId"])
                w = per_tool_weights[idx] if idx < len(per_tool_weights) else 0.0
                if w > 0:
                    need_by_slot[s_id] = need_by_slot.get(s_id, 0.0) + w

            checked_groups: set[tuple[str, str]] = set()
            for s_id, req_g in need_by_slot.items():
                p = profiles.get(s_id)
                if not p:
                    continue
                grp_key = (p["material"], p["snapped_color"])
                if grp_key in checked_groups:
                    continue
                checked_groups.add(grp_key)
                # Sum demand across any slots sharing this exact (material, color) pool
                group_req_g = sum(
                    w
                    for os_id, w in need_by_slot.items()
                    if profiles.get(os_id)
                    and (profiles[os_id]["material"], profiles[os_id]["snapped_color"]) == grp_key
                )
                avail_g, backups = _pooled_available_for_slot(s_id)
                if avail_g is not None and avail_g < (group_req_g + margin):
                    issues.append(
                        {
                            "slot": s_id,
                            "backup_slots": backups,
                            "material": p["material"],
                            "color": p["snapped_color"],
                            "required_g": round(group_req_g, 1),
                            "available_g": avail_g,
                            "shortfall_g": round((group_req_g + margin) - avail_g, 1),
                        }
                    )
        elif est_weight_g > 0:
            active_slot = int(matl.get("currentLoadSlot") or 0)
            if active_slot not in self.slot_ids:
                active_slot = self._print_active_slot if self._print_active_slot in self.slot_ids else 1
            avail_g, backups = _pooled_available_for_slot(active_slot)
            if avail_g is not None and avail_g < (est_weight_g + margin):
                p = profiles[active_slot]
                issues.append(
                    {
                        "slot": active_slot,
                        "backup_slots": backups,
                        "material": p["material"],
                        "color": p["snapped_color"],
                        "required_g": round(est_weight_g, 1),
                        "available_g": avail_g,
                        "shortfall_g": round((est_weight_g + margin) - avail_g, 1),
                    }
                )

        result = {
            "sufficient": len(issues) == 0,
            "checked_file": job_file,
            "margin_g": margin,
            "issues": issues,
        }
        self.last_filament_check = result
        self.async_update_listeners()

        if issues and notify:
            paused_auto = False
            if self.filament_auto_pause_enabled and self.is_printing:
                try:
                    await self.api.async_job_control("pause")
                    paused_auto = True
                except FlashForgeError as err:
                    _LOGGER.warning("Failed to auto-pause on insufficient filament: %s", err)

            lines = []
            for iss in issues:
                bk_txt = (
                    f" (incl. matching backup Slot {', '.join(map(str, iss['backup_slots']))})"
                    if iss["backup_slots"]
                    else ""
                )
                lines.append(
                    f"Slot {iss['slot']} ({iss['material']}): needs ~{iss['required_g']}g, "
                    f"only {iss['available_g']}g left{bk_txt}."
                )

            entry_suffix = f"_{self.entry.entry_id}"
            actions = (
                []
                if paused_auto
                else [
                    {"action": f"{ACTION_FILAMENT_PAUSE}{entry_suffix}", "title": "Pause Print"},
                    {"action": f"FLASHFORGE_FILAMENT_IGNORE{entry_suffix}", "title": "Ignore"},
                ]
            )
            await self.async_notify_event(
                CONF_NOTIFY_INSUFFICIENT_FILAMENT,
                title=(
                    f"⚠️ Print Auto-Paused: Not Enough Filament"
                    if paused_auto
                    else f"⚠️ Insufficient Filament Warning — {self.printer_name}"
                ),
                message=" ".join(lines)
                + (" Print was paused automatically." if paused_auto else " Load a fuller spool or matching backup spool!"),
                tag=f"flashforge_low_filament_{self.entry.entry_id}",
                actions=actions or None,
            )

        return result

    async def _async_process_ifs_slots(
        self, detail: dict[str, Any], status: str
    ) -> None:
        if not self.capabilities.has_ifs:
            return

        matl = detail.get("matlStationInfo")
        if isinstance(matl, dict) and isinstance(matl.get("slotInfos"), list):
            for item in matl["slotInfos"]:
                if not isinstance(item, dict):
                    continue
                slot_id = int(item.get("slotId") or 0)
                if slot_id not in (1, 2, 3, 4):
                    continue
                has_fil = bool(item.get("hasFilament", False))

                if not self._first_online_poll_done:
                    self._prev_slot_has_filament[slot_id] = has_fil
                    continue

                prev_fil = self._prev_slot_has_filament.get(slot_id, has_fil)
                self._prev_slot_has_filament[slot_id] = has_fil

                if not prev_fil and has_fil:
                    await self._async_on_new_filament_inserted(slot_id, item)
                elif prev_fil and not has_fil and status not in ("printing", "paused"):
                    if self.get_assigned_spool_id(slot_id) is not None:
                        await self.async_unassign_spool(slot_id, clear_printer=False)

            self._first_online_poll_done = True

        queued: dict[str, Any] = dict(self.persistent_state.get("queued_slot_configs") or {})
        if status == "ready" and queued:
            remaining: dict[str, Any] = {}
            for slot_str, cfg in queued.items():
                try:
                    await self.api.async_configure_ifs_slot(
                        int(slot_str), cfg["material"], cfg["color"]
                    )
                except FlashForgeError:
                    remaining[slot_str] = cfg
            if remaining != queued:
                await self.async_update_persistent_state({"queued_slot_configs": remaining})

    async def _async_on_new_filament_inserted(
        self, slot_id: int, slot_info: dict[str, Any]
    ) -> None:
        self.pending_filament_slot = slot_id
        self.pending_filament_timestamp = time.time()

        if not self.spoolman_enabled:
            return

        # Use External HTTPS URL so mobile QR scanner works out of the box!
        picker_https = self.build_picker_url(slot=slot_id, relative=False, prefer_external=True)
        picker_rel = self.build_picker_url(slot=slot_id, relative=True)
        mat_hint = slot_info.get("materialName") or "Unknown"
        provider_name = self.spoolman.provider_label if self.spoolman else "Spoolman"

        await self.async_notify_event(
            CONF_NOTIFY_FILAMENT_LOADED,
            title=f"🧵 Filament Loaded in IFS Slot {slot_id}",
            message=(
                f"Detected filament in Slot {slot_id} ({mat_hint}). "
                f"Tap to choose your spool from {provider_name} or scan its QR code."
            ),
            tag=f"flashforge_filament_slot_{slot_id}_{self.entry.entry_id}",
            click_url=picker_https if picker_https.startswith("https://") else picker_rel,
            persistent_markdown=(
                f"New filament detected in **IFS Slot {slot_id}** (`{mat_hint}`).\n\n"
                f"👉 **[Open {provider_name} Picker / QR Scanner]({picker_https})**"
            ),
            extra_url=picker_https,
        )

    async def _async_track_filament_usage(
        self, detail: dict[str, Any], status: str
    ) -> None:
        if not self.spoolman:
            return

        matl = detail.get("matlStationInfo") or {}
        load_slot = int(matl.get("currentLoadSlot") or 0) if self.capabilities.has_ifs else 1
        cum_m_raw = detail.get("cumulativeFilament")
        cum_m = float(cum_m_raw) if cum_m_raw is not None else None

        est_len_mm = float(detail.get("estimatedRightLen") or 0.0)
        progress = max(0.0, min(1.0, float(detail.get("printProgress") or 0.0)))
        est_sofar_mm = est_len_mm * progress if est_len_mm > 0 else 0.0

        if status == "printing":
            if load_slot in self.slot_ids:
                if (
                    self.capabilities.has_ifs
                    and self._print_active_slot in self.slot_ids
                    and load_slot != self._print_active_slot
                ):
                    await self._async_flush_spoolman_usage()
                    purge_mm = max(0.0, self.purge_mm_per_swap)
                    if purge_mm > 0:
                        self._pending_usage_mm[load_slot] = (
                            self._pending_usage_mm.get(load_slot, 0.0) + purge_mm
                        )
                elif self.capabilities.has_ifs and self._print_active_slot == 0:
                    purge_mm = max(0.0, self.purge_mm_per_swap)
                    if purge_mm > 0 and progress < 0.05:
                        self._pending_usage_mm[load_slot] = (
                            self._pending_usage_mm.get(load_slot, 0.0) + purge_mm
                        )
                self._print_active_slot = load_slot

            target_slot = self._print_active_slot or load_slot
            delta_mm = 0.0

            if cum_m is not None and self._prev_cumulative_m is not None:
                diff_m = cum_m - self._prev_cumulative_m
                if 0.0 < diff_m < 50.0:
                    delta_mm = diff_m * 1000.0

            if delta_mm == 0.0 and est_sofar_mm > self._prev_est_progress_mm:
                est_diff = est_sofar_mm - self._prev_est_progress_mm
                if 0.0 < est_diff < 50000.0:
                    delta_mm = est_diff

            if delta_mm > 0.0 and target_slot in self.slot_ids:
                self._pending_usage_mm[target_slot] = (
                    self._pending_usage_mm.get(target_slot, 0.0) + delta_mm
                )

            if cum_m is not None:
                self._prev_cumulative_m = cum_m
            if est_sofar_mm > 0:
                self._prev_est_progress_mm = est_sofar_mm

            now_mono = time.monotonic()
            if (now_mono - self._last_usage_flush_mono) >= 60.0 and any(
                mm >= 25.0 for mm in self._pending_usage_mm.values()
            ):
                await self._async_flush_spoolman_usage()
        else:
            if any(mm > 0.5 for mm in self._pending_usage_mm.values()):
                await self._async_flush_spoolman_usage()

            if status not in ("paused", "pausing"):
                self._print_active_slot = 0
                self._prev_est_progress_mm = 0.0
                if cum_m is not None:
                    self._prev_cumulative_m = cum_m

    async def _async_flush_spoolman_usage(self) -> None:
        self._last_usage_flush_mono = time.monotonic()
        if not self.spoolman:
            self._pending_usage_mm = {1: 0.0, 2: 0.0, 3: 0.0, 4: 0.0}
            return

        for slot_id in self.slot_ids:
            mm = self._pending_usage_mm.get(slot_id, 0.0)
            if mm <= 0.5:
                continue
            self._pending_usage_mm[slot_id] = 0.0
            spool_id = self.get_assigned_spool_id(slot_id)
            if spool_id is None:
                continue
            try:
                updated = await self.spoolman.async_use_filament(
                    spool_id=spool_id, use_length_mm=mm
                )
                if updated:
                    self.spools_cache[spool_id] = updated
            except SpoolmanError as err:
                _LOGGER.warning("Could not report %.1fmm usage for spool %s: %s", mm, spool_id, err)
                self._pending_usage_mm[slot_id] += mm

    async def _async_refresh_auxiliary_data(self, detail: dict[str, Any]) -> None:
        if self.files_enabled and self.printer_online:
            try:
                glist = await self.api.async_get_gcode_list()
                self.gcode_files = [str(f) for f in glist.get("files", [])]
                self.gcode_details = [
                    d for d in glist.get("details", []) if isinstance(d, dict)
                ]
                if not self.selected_file and self.gcode_files:
                    self.selected_file = self.gcode_files[0]
            except FlashForgeError:
                pass

        active_file = str(detail.get("printFileName") or "") or self.selected_file
        if active_file and active_file != self.thumbnail_filename:
            await self.async_refresh_thumbnail(active_file)

        if self.spoolman:
            await self.async_refresh_spoolman_cache()

        self.async_update_listeners()

    async def async_refresh_thumbnail(self, filename: str | None = None) -> None:
        target = filename or self.selected_file
        img_bytes: bytes | None = None
        if target:
            img_bytes = await self.api.async_get_gcode_thumb(target)
        if not img_bytes and self.is_printing:
            img_bytes = await self.api.async_get_active_thumb()
        if img_bytes:
            self.thumbnail_bytes = img_bytes
            self.thumbnail_filename = target or "active_print"
            self.async_update_listeners()

    async def async_refresh_spoolman_cache(self) -> list[dict[str, Any]]:
        if not self.spoolman:
            return []
        try:
            spools = await self.spoolman.async_get_spools(allow_archived=False)
            self.spools_cache = {s["id"]: s for s in spools}
            for slot_id in self.slot_ids:
                sid = self.get_assigned_spool_id(slot_id)
                if sid and sid not in self.spools_cache:
                    single = await self.spoolman.async_get_spool(sid)
                    if single:
                        self.spools_cache[sid] = single
            self.async_update_listeners()
            return list(self.spools_cache.values())
        except SpoolmanError as err:
            _LOGGER.debug("Spool inventory refresh failed: %s", err)
            return list(self.spools_cache.values())

    def get_assigned_spool_id(self, slot_id: int) -> int | None:
        mapping = self.persistent_state.get("slot_spools") or {}
        raw = mapping.get(str(slot_id))
        if raw is None:
            return None
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None

    def get_assigned_spool(self, slot_id: int) -> dict[str, Any] | None:
        sid = self.get_assigned_spool_id(slot_id)
        return self.spools_cache.get(sid) if sid is not None else None

    async def async_assign_spool_to_slot(
        self,
        slot_id: int,
        spool_id: int,
        bind_nfc_uid: str | None = None,
        push_to_printer: bool = True,
    ) -> dict[str, Any]:
        if slot_id not in self.slot_ids:
            raise HomeAssistantError(f"Invalid slot {slot_id} for {self.capabilities.display_name}.")
        if not self.spoolman:
            raise HomeAssistantError("Filament tracking (Spoolman / 3D Print Log) is not enabled.")

        spool = await self.spoolman.async_get_spool(spool_id)
        if not spool:
            raise HomeAssistantError(f"Spool #{spool_id} was not found.")

        if bind_nfc_uid:
            await self.spoolman.async_bind_tag_to_spool(spool_id, bind_nfc_uid)
            spool = await self.spoolman.async_get_spool(spool_id) or spool

        slot_spools = dict(self.persistent_state.get("slot_spools") or {})
        prev_locs = dict(self.persistent_state.get("previous_locations") or {})

        old_spool_id = slot_spools.get(str(slot_id))
        if old_spool_id is not None and int(old_spool_id) != int(spool_id):
            await self._async_restore_spool_location(int(old_spool_id), prev_locs)

        for other_slot in [str(s) for s in self.slot_ids]:
            if other_slot != str(slot_id) and slot_spools.get(other_slot) == int(spool_id):
                slot_spools.pop(other_slot, None)

        prefix = str(
            self.get_conf(CONF_SPOOLMAN_LOCATION_PREFIX, DEFAULT_SPOOLMAN_LOCATION_PREFIX)
        ).strip()
        target_loc = f"{prefix} {slot_id}" if self.capabilities.slot_count > 1 else prefix
        current_loc = spool.get("location") or ""
        if not current_loc.startswith(prefix):
            prev_locs[str(spool_id)] = current_loc

        updated_spool = await self.spoolman.async_update_spool_location(spool_id, target_loc)
        if updated_spool:
            spool = updated_spool
        self.spools_cache[int(spool_id)] = spool

        slot_spools[str(slot_id)] = int(spool_id)
        if self.pending_filament_slot == slot_id:
            self.pending_filament_slot = None

        queued = dict(self.persistent_state.get("queued_slot_configs") or {})
        if push_to_printer and self.capabilities.has_ifs:
            raw_hex = normalize_hex_color(spool.get("color_hex"), "#FFFFFF")
            printer_hex = snap_to_ad5x_palette(raw_hex) if self.snap_printer_colors else raw_hex
            material = str(spool.get("material") or "PLA")

            if self.printer_online and self.printer_status == "ready":
                try:
                    await self.api.async_configure_ifs_slot(slot_id, material, printer_hex)
                    queued.pop(str(slot_id), None)
                except FlashForgeError:
                    queued[str(slot_id)] = {"material": material, "color": printer_hex}
            else:
                queued[str(slot_id)] = {"material": material, "color": printer_hex}

        await self.async_update_persistent_state(
            {
                "slot_spools": slot_spools,
                "previous_locations": prev_locs,
                "queued_slot_configs": queued,
            }
        )
        if self.printer_online:
            self.hass.async_create_task(self.async_request_refresh())
        return spool

    async def async_unassign_spool(
        self, slot_id: int, clear_printer: bool = False
    ) -> None:
        slot_spools = dict(self.persistent_state.get("slot_spools") or {})
        prev_locs = dict(self.persistent_state.get("previous_locations") or {})
        queued = dict(self.persistent_state.get("queued_slot_configs") or {})

        old_id = slot_spools.pop(str(slot_id), None)
        queued.pop(str(slot_id), None)

        if old_id is not None and self.spoolman:
            await self._async_restore_spool_location(int(old_id), prev_locs)

        await self.async_update_persistent_state(
            {
                "slot_spools": slot_spools,
                "previous_locations": prev_locs,
                "queued_slot_configs": queued,
            }
        )
        if clear_printer and self.capabilities.has_ifs and self.printer_online and self.printer_status == "ready":
            try:
                await self.api.async_ifs_load_unload(slot_id, unload=True)
            except FlashForgeError:
                pass

    async def _async_restore_spool_location(
        self, spool_id: int, prev_locs: dict[str, Any]
    ) -> None:
        if not self.spoolman:
            return
        prior = str(prev_locs.pop(str(spool_id), "") or "")
        updated = await self.spoolman.async_update_spool_location(spool_id, prior)
        if updated:
            self.spools_cache[spool_id] = updated

    @callback
    def _handle_ha_tag_scanned(self, event: Event) -> None:
        """Handle ESPHome NFC reader `tag_scanned` events (Advanced option)."""
        if not self.esphome_nfc_enabled:
            return
        expected_dev = str(self.get_conf(CONF_ESPHOME_NFC_DEVICE_ID, "") or "").strip()
        if expected_dev:
            evt_dev = str(event.data.get("device_id") or "").strip()
            if evt_dev != expected_dev:
                return
        raw_tag = str(event.data.get("tag_id") or "").strip()
        if raw_tag:
            self.hass.async_create_task(self.async_process_nfc_scan(raw_tag))

    async def async_process_nfc_scan(
        self, raw_uid: str, explicit_slot: int | None = None
    ) -> dict[str, Any]:
        norm_uid = normalize_tag_uid(raw_uid)
        matched_spool: dict[str, Any] | None = None
        if self.spoolman:
            try:
                matched_spool = await self.spoolman.async_find_spool_by_tag(norm_uid)
            except SpoolmanError as err:
                _LOGGER.warning("Tag lookup failed for %s: %s", norm_uid, err)

        target_slot = explicit_slot
        if target_slot is None:
            if (
                self.pending_filament_slot in self.slot_ids
                and (time.time() - self.pending_filament_timestamp) <= 600.0
            ):
                target_slot = self.pending_filament_slot
            elif self.active_picker_slot in self.slot_ids:
                target_slot = self.active_picker_slot
            elif self.capabilities.slot_count == 1:
                target_slot = 1

        scan_record: dict[str, Any] = {
            "uid": norm_uid,
            "raw_uid": raw_uid,
            "timestamp": time.time(),
            "matched_spool": matched_spool,
            "auto_assigned_slot": None,
        }

        if matched_spool and target_slot in self.slot_ids:
            await self.async_assign_spool_to_slot(target_slot, matched_spool["id"])
            scan_record["auto_assigned_slot"] = target_slot
            await self.async_notify_event(
                CONF_NOTIFY_FILAMENT_LOADED,
                title=f"✅ Assigned to Slot {target_slot}",
                message=(
                    f"ESPHome NFC tag {norm_uid} matched Spool #{matched_spool['id']} "
                    f"({matched_spool['vendor']} {matched_spool['material']}) → Slot {target_slot}."
                ),
                tag=f"flashforge_filament_slot_{target_slot}_{self.entry.entry_id}",
            )
        elif matched_spool:
            picker_url = self.build_picker_url(slot=1, prefer_external=True) + f"&spool_id={matched_spool['id']}"
            await self.async_notify_event(
                CONF_NOTIFY_FILAMENT_LOADED,
                title=f"🏷️ Spool #{matched_spool['id']} Scanned",
                message=f"{matched_spool['vendor']} {matched_spool['material']} — tap to choose which slot.",
                tag=f"flashforge_nfc_{self.entry.entry_id}",
                click_url=picker_url,
            )
        else:
            slot_for_link = target_slot or 1
            picker_url = (
                self.build_picker_url(slot=slot_for_link, prefer_external=True)
                + f"&bind_uid={norm_uid}"
            )
            await self.async_notify_event(
                CONF_NOTIFY_FILAMENT_LOADED,
                title="🆕 Unrecognized ESPHome NFC Tag",
                message=f"Tag UID {norm_uid} is not linked yet. Tap to bind it to a spool.",
                tag=f"flashforge_nfc_{self.entry.entry_id}",
                click_url=picker_url,
            )

        self.last_scanned_tag = scan_record
        self.async_update_listeners()
        return scan_record

    def build_material_mappings(
        self,
        filename: str | None = None,
        explicit_tool_to_slot: dict[int, int] | None = None,
        default_slot: int = 1,
    ) -> list[dict[str, Any]]:
        if not self.capabilities.has_ifs:
            return []

        detail = (self.data or {}).get("detail") or {}
        matl = detail.get("matlStationInfo") or {}
        slot_infos: dict[int, dict[str, Any]] = {}
        for item in matl.get("slotInfos") or []:
            if isinstance(item, dict) and item.get("slotId") in (1, 2, 3, 4):
                slot_infos[int(item["slotId"])] = item

        def _slot_meta(slot_num: int) -> tuple[str, str]:
            spool = self.get_assigned_spool(slot_num)
            s_info = slot_infos.get(slot_num) or {}
            mat = (
                str(s_info.get("materialName") or "")
                or (str(spool.get("material")) if spool else "")
                or "PLA"
            )
            col = normalize_hex_color(
                s_info.get("materialColor") or (spool.get("color_hex") if spool else None),
                "#FFFFFF",
            )
            return mat, col

        tool_datas: list[dict[str, Any]] = []
        if filename:
            for item in self.gcode_details:
                if item.get("gcodeFileName") == filename and isinstance(
                    item.get("gcodeToolDatas"), list
                ):
                    tool_datas = item["gcodeToolDatas"]
                    break

        if not tool_datas:
            slot_num = (
                explicit_tool_to_slot.get(0, default_slot)
                if explicit_tool_to_slot
                else default_slot
            )
            mat, col = _slot_meta(slot_num)
            return [
                {
                    "toolId": 0,
                    "slotId": int(slot_num),
                    "materialName": mat,
                    "toolMaterialColor": col,
                    "slotMaterialColor": col,
                }
            ]

        mappings: list[dict[str, Any]] = []
        for idx, tdata in enumerate(tool_datas):
            tool_id = int(tdata.get("toolId", idx))
            tool_color = normalize_hex_color(tdata.get("materialColor"), "#FFFFFF")
            tool_mat = str(tdata.get("materialName") or "PLA")

            if explicit_tool_to_slot and tool_id in explicit_tool_to_slot:
                chosen_slot = int(explicit_tool_to_slot[tool_id])
            else:
                chosen_slot = min(4, max(1, (idx % 4) + 1))
                best_score = 10**9
                for s_num in (1, 2, 3, 4):
                    s_info = slot_infos.get(s_num) or {}
                    if not s_info.get("hasFilament", True):
                        continue
                    s_mat, s_col = _slot_meta(s_num)
                    mat_penalty = 0 if s_mat.upper() == tool_mat.upper() else 50000
                    r1, g1, b1 = int(tool_color[1:3], 16), int(tool_color[3:5], 16), int(tool_color[5:7], 16)
                    r2, g2, b2 = int(s_col[1:3], 16), int(s_col[3:5], 16), int(s_col[5:7], 16)
                    score = mat_penalty + (r1 - r2) ** 2 + (g1 - g2) ** 2 + (b1 - b2) ** 2
                    if score < best_score:
                        best_score = score
                        chosen_slot = s_num

            s_mat, s_col = _slot_meta(chosen_slot)
            mappings.append(
                {
                    "toolId": tool_id,
                    "slotId": chosen_slot,
                    "materialName": s_mat,
                    "toolMaterialColor": tool_color,
                    "slotMaterialColor": s_col,
                }
            )
        return mappings

    def is_notification_enabled(self, event_conf_key: str) -> bool:
        default_val = _DEFAULT_NOTIFY_ENABLED.get(event_conf_key, True)
        return bool(self.get_conf(event_conf_key, default_val))

    async def async_notify_event(
        self,
        event_conf_key: str,
        title: str,
        message: str,
        tag: str | None = None,
        click_url: str | None = None,
        extra_url: str | None = None,
        image: str | None = None,
        video: str | None = None,
        actions: list[dict[str, str]] | None = None,
        persistent_markdown: str | None = None,
    ) -> None:
        """Send notification only if the user enabled this specific notification event."""
        if not self.is_notification_enabled(event_conf_key):
            return
        await self.async_send_notification(
            title=title,
            message=message,
            tag=tag,
            click_url=click_url,
            extra_url=extra_url,
            image=image,
            video=video,
            actions=actions,
            persistent_markdown=persistent_markdown,
        )

    async def async_send_notification(
        self,
        title: str,
        message: str,
        tag: str | None = None,
        click_url: str | None = None,
        extra_url: str | None = None,
        image: str | None = None,
        video: str | None = None,
        actions: list[dict[str, str]] | None = None,
        persistent_markdown: str | None = None,
    ) -> None:
        targets: list[str] = list(self.get_conf(CONF_NOTIFY_TARGETS) or [])

        mobile_data: dict[str, Any] = {}
        if tag:
            mobile_data["tag"] = tag
            mobile_data["priority"] = "high"
            mobile_data["importance"] = "high"
            mobile_data["ttl"] = 0
        if click_url:
            mobile_data["url"] = click_url
            mobile_data["clickAction"] = click_url
        if image:
            mobile_data["image"] = image
        if video:
            mobile_data["video"] = video
        if actions:
            mobile_data["actions"] = actions

        for target in targets:
            svc_name = target.strip()
            if svc_name.startswith("notify."):
                svc_name = svc_name.split(".", 1)[1]
            if not svc_name or not self.hass.services.has_service("notify", svc_name):
                continue
            payload: dict[str, Any] = {"title": title, "message": message}
            if mobile_data:
                payload["data"] = mobile_data
            try:
                await self.hass.services.async_call("notify", svc_name, payload, blocking=False)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Notification to notify.%s failed: %s", svc_name, err)

        if self.hass.services.has_service("persistent_notification", "create"):
            p_msg = persistent_markdown or message
            if click_url and not persistent_markdown:
                p_msg = f"{message}\n\n[Open Action]({extra_url or click_url})"
            await self.hass.services.async_call(
                "persistent_notification",
                "create",
                {
                    "title": title,
                    "message": p_msg,
                    "notification_id": tag or f"{DOMAIN}_{self.entry.entry_id}",
                },
                blocking=False,
            )
