"""Setup Wizard, DHCP/LAN Auto-Discovery, and Menu-Driven Options Flow for FlashForge Printers."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    FlashForgeApiClient,
    FlashForgeAuthError,
    FlashForgeConnectionError,
)
from .const import (
    CAMERA_MODE_BOTH,
    CAMERA_MODE_EXTERNAL,
    CAMERA_MODE_NATIVE,
    CONF_AUTO_POWER_OFF_AFTER_PRINT,
    CONF_CAMERA_MODE,
    CONF_CHECK_CODE,
    CONF_COOLDOWN_TEMP,
    CONF_DISCOVERED_PRINTER,
    CONF_ENABLE_CAMERA,
    CONF_ENABLE_ESPHOME_NFC,
    CONF_ENABLE_FILES,
    CONF_ENABLE_GCODE_CONSOLE,
    CONF_ENABLE_INSUFFICIENT_FILAMENT,
    CONF_ENABLE_OBICO,
    CONF_ENABLE_RECORDING,
    CONF_ENABLE_SPOOLMAN,
    CONF_ENABLE_TIMELAPSE,
    CONF_ESPHOME_NFC_DEVICE_ID,
    CONF_EXTERNAL_CAMERA_ENTITY,
    CONF_EXTERNAL_CAMERA_REMOTE_ENTITY,
    CONF_EXTERNAL_CAMERA_SWITCH,
    CONF_EXTERNAL_STREAM_URL,
    CONF_EXTERNAL_URL_OVERRIDE,
    CONF_FILAMENT_AUTO_PAUSE,
    CONF_FILAMENT_PROVIDER,
    CONF_FILAMENT_SAFETY_MARGIN_G,
    CONF_HOST,
    CONF_IDLE_POWER_OFF_ENABLED,
    CONF_IDLE_POWER_OFF_MINUTES,
    CONF_NAME,
    CONF_NATIVE_STREAM_OVERRIDE,
    CONF_NOTIFY_ATTACH_SNAPSHOT,
    CONF_NOTIFY_AUTO_POWER_OFF,
    CONF_NOTIFY_FILAMENT_LOADED,
    CONF_NOTIFY_INSUFFICIENT_FILAMENT,
    CONF_NOTIFY_OBICO_ALERT,
    CONF_NOTIFY_PRINT_CANCELED,
    CONF_NOTIFY_PRINT_COMPLETED,
    CONF_NOTIFY_PRINT_PAUSED,
    CONF_NOTIFY_PRINT_STARTED,
    CONF_NOTIFY_TARGETS,
    CONF_NOTIFY_TIMELAPSE_READY,
    CONF_OBICO_ADDON_SLUG,
    CONF_OBICO_CAMERA_ENTITY,
    CONF_OBICO_CONFIDENCE_SENSOR,
    CONF_OBICO_ERROR_BINARY_SENSOR,
    CONF_OBICO_STOP_DELAY_SEC,
    CONF_OBICO_SWITCH_ENTITY,
    CONF_ORCA_WIDGETS,
    CONF_PRINTER_MODEL,
    CONF_PURGE_MM_PER_SWAP,
    CONF_RECORDING_CAMERA_SOURCE,
    CONF_RECORDING_OUTPUT_DIR,
    CONF_RECORDING_RETENTION_DAYS,
    CONF_RELOAD_CAMERA_DELAY_SEC,
    CONF_RELOAD_CAMERA_ON_POWER,
    CONF_SERIAL_NUMBER,
    CONF_SMART_PLUG_ENTITY,
    CONF_SNAP_PRINTER_COLORS,
    CONF_SPOOLMAN_LOCATION_PREFIX,
    CONF_SPOOLMAN_URL,
    CONF_TIMELAPSE_CROP,
    CONF_TIMELAPSE_FPS,
    CONF_TIMELAPSE_OUTPUT_DIR,
    CONF_VALIDATE_NOW,
    DEFAULT_COOLDOWN_TEMP,
    DEFAULT_FILAMENT_SAFETY_MARGIN_G,
    DEFAULT_IDLE_POWER_OFF_MINUTES,
    DEFAULT_NAME,
    DEFAULT_OBICO_STOP_DELAY_SEC,
    DEFAULT_ORCA_WIDGETS,
    DEFAULT_PURGE_MM_PER_SWAP,
    DEFAULT_RECORDING_OUTPUT_DIR,
    DEFAULT_RECORDING_RETENTION_DAYS,
    DEFAULT_RELOAD_CAMERA_DELAY_SEC,
    DEFAULT_SPOOLMAN_LOCATION_PREFIX,
    DEFAULT_TIMELAPSE_FPS,
    DEFAULT_TIMELAPSE_OUTPUT_DIR,
    DOMAIN,
    MODEL_AD5M,
    MODEL_AD5M_PRO,
    MODEL_AD5X,
    MODEL_AUTO,
    MODEL_CREATOR_5,
    MODEL_CREATOR_5_PRO,
    PROVIDER_3DPRINTLOG,
    PROVIDER_SPOOLMAN,
)
from .discovery import DiscoveredFlashForgePrinter, async_discover_printers
from .spoolman import SpoolmanClient, SpoolmanError


def _opt_entity_key(key: str, current: dict[str, Any]) -> vol.Optional:
    val = current.get(key)
    if val:
        return vol.Optional(key, default=val)
    return vol.Optional(key)


def _discover_notify_options(hass: HomeAssistant) -> list[selector.SelectOptionDict]:
    notify_svcs = hass.services.async_services().get("notify", {})
    options: list[selector.SelectOptionDict] = []
    for svc_name in sorted(
        notify_svcs.keys(),
        key=lambda s: (0 if s.startswith("mobile_app_") else 1, s),
    ):
        if svc_name in ("send_message", "persistent_notification"):
            continue
        label = (
            f"📱 {svc_name.replace('mobile_app_', '').replace('_', ' ').title()} (notify.{svc_name})"
            if svc_name.startswith("mobile_app_")
            else f"notify.{svc_name}"
        )
        options.append(selector.SelectOptionDict(value=f"notify.{svc_name}", label=label))
    return options


def _model_selector() -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value=MODEL_AUTO, label="Auto-Detect Model"),
                selector.SelectOptionDict(value=MODEL_AD5X, label="Adventurer 5X (AD5X — 4-Slot IFS)"),
                selector.SelectOptionDict(value=MODEL_AD5M, label="Adventurer 5M"),
                selector.SelectOptionDict(value=MODEL_AD5M_PRO, label="Adventurer 5M Pro (Air Filtration)"),
                selector.SelectOptionDict(value=MODEL_CREATOR_5, label="Creator 5 (HTTP Only)"),
                selector.SelectOptionDict(value=MODEL_CREATOR_5_PRO, label="Creator 5 Pro (HTTP Only)"),
            ],
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _orca_widgets_selector() -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value="camera", label="📷 Live Camera & Stream Switcher"),
                selector.SelectOptionDict(value="progress", label="📊 Progress, Percent, Time Remaining & Job Controls"),
                selector.SelectOptionDict(value="power", label="🔌 Power & Chamber Light"),
                selector.SelectOptionDict(value="temps", label="🌡️ Nozzle & Bed Temperature Controls"),
                selector.SelectOptionDict(value="tuning", label="🎛️ Speed, Cooling Fan & Z-Offset Sliders"),
                selector.SelectOptionDict(value="ifs", label="🧵 Filament Slots & Spoolman / 3D Print Log Picker"),
                selector.SelectOptionDict(value="files", label="📂 Stored Files & File Upload"),
                selector.SelectOptionDict(value="jog", label="🕹️ XYZ Jog Pad, Homing & Calibration"),
                selector.SelectOptionDict(value="console", label="💻 Raw G-Code Console"),
            ],
            multiple=True,
            mode=selector.SelectSelectorMode.LIST,
        )
    )


def _build_power_schema(current: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            _opt_entity_key(CONF_SMART_PLUG_ENTITY, current): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="switch")
            ),
            vol.Optional(
                CONF_COOLDOWN_TEMP,
                default=current.get(CONF_COOLDOWN_TEMP, DEFAULT_COOLDOWN_TEMP),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=30, max=80, step=1, unit_of_measurement="°C", mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Optional(
                CONF_AUTO_POWER_OFF_AFTER_PRINT,
                default=current.get(CONF_AUTO_POWER_OFF_AFTER_PRINT, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_IDLE_POWER_OFF_ENABLED,
                default=current.get(CONF_IDLE_POWER_OFF_ENABLED, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_IDLE_POWER_OFF_MINUTES,
                default=current.get(CONF_IDLE_POWER_OFF_MINUTES, DEFAULT_IDLE_POWER_OFF_MINUTES),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=5, max=480, step=5, unit_of_measurement="min", mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Optional(
                CONF_RELOAD_CAMERA_ON_POWER,
                default=current.get(CONF_RELOAD_CAMERA_ON_POWER, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_RELOAD_CAMERA_DELAY_SEC,
                default=current.get(CONF_RELOAD_CAMERA_DELAY_SEC, DEFAULT_RELOAD_CAMERA_DELAY_SEC),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=5, max=120, step=5, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX
                )
            ),
        }
    )


def _build_modules_schema(
    hass: HomeAssistant, current: dict[str, Any], include_plug: bool = True
) -> vol.Schema:
    fields: dict[Any, Any] = {}
    if include_plug:
        fields.update(_build_power_schema(current).schema)
        notify_opts = _discover_notify_options(hass)
        if notify_opts:
            fields[
                vol.Optional(CONF_NOTIFY_TARGETS, default=current.get(CONF_NOTIFY_TARGETS, []))
            ] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=notify_opts,
                    multiple=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )

    fields.update(
        {
            vol.Optional(
                CONF_ENABLE_SPOOLMAN,
                default=current.get(CONF_ENABLE_SPOOLMAN, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENABLE_CAMERA,
                default=current.get(CONF_ENABLE_CAMERA, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENABLE_TIMELAPSE,
                default=current.get(CONF_ENABLE_TIMELAPSE, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENABLE_RECORDING,
                default=current.get(CONF_ENABLE_RECORDING, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENABLE_OBICO,
                default=current.get(CONF_ENABLE_OBICO, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENABLE_FILES,
                default=current.get(CONF_ENABLE_FILES, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENABLE_GCODE_CONSOLE,
                default=current.get(CONF_ENABLE_GCODE_CONSOLE, False),
            ): selector.BooleanSelector(),
        }
    )
    return vol.Schema(fields)


def _build_filament_schema(current: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_FILAMENT_PROVIDER,
                default=current.get(CONF_FILAMENT_PROVIDER, PROVIDER_SPOOLMAN),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        selector.SelectOptionDict(
                            value=PROVIDER_SPOOLMAN,
                            label="Spoolman (Self-Hosted — e.g. http://192.168.1.50:7912)",
                        ),
                        selector.SelectOptionDict(
                            value=PROVIDER_3DPRINTLOG,
                            label="3D Print Log (https://printer-id:secret@api.3dprintlog.com/spoolman)",
                        ),
                    ],
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(
                CONF_SPOOLMAN_URL,
                default=current.get(CONF_SPOOLMAN_URL, "http://192.168.1.10:7912"),
            ): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
            ),
            vol.Optional(
                CONF_ENABLE_INSUFFICIENT_FILAMENT,
                default=current.get(CONF_ENABLE_INSUFFICIENT_FILAMENT, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_FILAMENT_AUTO_PAUSE,
                default=current.get(CONF_FILAMENT_AUTO_PAUSE, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_FILAMENT_SAFETY_MARGIN_G,
                default=current.get(
                    CONF_FILAMENT_SAFETY_MARGIN_G, DEFAULT_FILAMENT_SAFETY_MARGIN_G
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=200, step=5, unit_of_measurement="g", mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Optional(
                CONF_PURGE_MM_PER_SWAP,
                default=current.get(CONF_PURGE_MM_PER_SWAP, DEFAULT_PURGE_MM_PER_SWAP),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=1500, step=10, unit_of_measurement="mm", mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Optional(
                CONF_SNAP_PRINTER_COLORS,
                default=current.get(CONF_SNAP_PRINTER_COLORS, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_SPOOLMAN_LOCATION_PREFIX,
                default=current.get(
                    CONF_SPOOLMAN_LOCATION_PREFIX, DEFAULT_SPOOLMAN_LOCATION_PREFIX
                ),
            ): selector.TextSelector(),
            vol.Optional(
                CONF_ENABLE_ESPHOME_NFC,
                default=current.get(CONF_ENABLE_ESPHOME_NFC, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ESPHOME_NFC_DEVICE_ID,
                default=current.get(CONF_ESPHOME_NFC_DEVICE_ID, ""),
            ): selector.TextSelector(),
        }
    )


def _build_camera_schema(
    current: dict[str, Any],
    include_timelapse: bool,
    include_recording: bool,
) -> vol.Schema:
    fields: dict[Any, Any] = {
        vol.Required(
            CONF_CAMERA_MODE,
            default=current.get(CONF_CAMERA_MODE, CAMERA_MODE_EXTERNAL),
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[
                    selector.SelectOptionDict(
                        value=CAMERA_MODE_EXTERNAL,
                        label="External Camera Only (HA Camera Entity or RTSP URL)",
                    ),
                    selector.SelectOptionDict(
                        value=CAMERA_MODE_NATIVE,
                        label="Native Printer Camera Only",
                    ),
                    selector.SelectOptionDict(
                        value=CAMERA_MODE_BOTH,
                        label="Both External & Native Cameras",
                    ),
                ],
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        _opt_entity_key(CONF_EXTERNAL_CAMERA_ENTITY, current): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="camera")
        ),
        _opt_entity_key(CONF_EXTERNAL_CAMERA_REMOTE_ENTITY, current): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="camera")
        ),
        vol.Optional(
            CONF_EXTERNAL_STREAM_URL,
            default=current.get(CONF_EXTERNAL_STREAM_URL, ""),
        ): selector.TextSelector(),
        _opt_entity_key(CONF_EXTERNAL_CAMERA_SWITCH, current): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="switch")
        ),
        vol.Optional(
            CONF_NATIVE_STREAM_OVERRIDE,
            default=current.get(CONF_NATIVE_STREAM_OVERRIDE, ""),
        ): selector.TextSelector(),
    }

    if include_timelapse:
        fields.update(
            {
                vol.Optional(
                    CONF_TIMELAPSE_FPS,
                    default=current.get(CONF_TIMELAPSE_FPS, DEFAULT_TIMELAPSE_FPS),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=60, step=1, unit_of_measurement="fps", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_TIMELAPSE_OUTPUT_DIR,
                    default=current.get(CONF_TIMELAPSE_OUTPUT_DIR, DEFAULT_TIMELAPSE_OUTPUT_DIR),
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_TIMELAPSE_CROP,
                    default=current.get(CONF_TIMELAPSE_CROP, ""),
                ): selector.TextSelector(),
            }
        )

    if include_recording:
        fields.update(
            {
                vol.Optional(
                    CONF_RECORDING_CAMERA_SOURCE,
                    default=current.get(CONF_RECORDING_CAMERA_SOURCE, "external"),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(value="external", label="External Camera (Main Stream)"),
                            selector.SelectOptionDict(value="native", label="Native Printer Camera"),
                        ],
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(
                    CONF_RECORDING_RETENTION_DAYS,
                    default=current.get(
                        CONF_RECORDING_RETENTION_DAYS, DEFAULT_RECORDING_RETENTION_DAYS
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=60, step=1, unit_of_measurement="days", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Optional(
                    CONF_RECORDING_OUTPUT_DIR,
                    default=current.get(CONF_RECORDING_OUTPUT_DIR, DEFAULT_RECORDING_OUTPUT_DIR),
                ): selector.TextSelector(),
            }
        )
    return vol.Schema(fields)


def _build_obico_schema(hass: HomeAssistant, current: dict[str, Any]) -> vol.Schema:
    fields: dict[Any, Any] = {}
    if "hassio" in hass.config.components:
        fields[_opt_entity_key(CONF_OBICO_ADDON_SLUG, current)] = selector.AddonSelector()
    else:
        fields[
            vol.Optional(CONF_OBICO_ADDON_SLUG, default=current.get(CONF_OBICO_ADDON_SLUG, ""))
        ] = selector.TextSelector()

    fields.update(
        {
            _opt_entity_key(CONF_OBICO_CAMERA_ENTITY, current): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="camera")
            ),
            _opt_entity_key(CONF_OBICO_SWITCH_ENTITY, current): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="switch")
            ),
            _opt_entity_key(CONF_OBICO_ERROR_BINARY_SENSOR, current): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor")
            ),
            _opt_entity_key(CONF_OBICO_CONFIDENCE_SENSOR, current): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_OBICO_STOP_DELAY_SEC,
                default=current.get(CONF_OBICO_STOP_DELAY_SEC, DEFAULT_OBICO_STOP_DELAY_SEC),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=10, max=1800, step=10, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX
                )
            ),
        }
    )
    return vol.Schema(fields)


def _build_notifications_schema(hass: HomeAssistant, current: dict[str, Any]) -> vol.Schema:
    notify_opts = _discover_notify_options(hass)
    fields: dict[Any, Any] = {}
    if notify_opts:
        fields[
            vol.Optional(CONF_NOTIFY_TARGETS, default=current.get(CONF_NOTIFY_TARGETS, []))
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=notify_opts,
                multiple=True,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
    fields.update(
        {
            vol.Optional(
                CONF_NOTIFY_ATTACH_SNAPSHOT,
                default=current.get(CONF_NOTIFY_ATTACH_SNAPSHOT, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NOTIFY_PRINT_STARTED,
                default=current.get(CONF_NOTIFY_PRINT_STARTED, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NOTIFY_PRINT_COMPLETED,
                default=current.get(CONF_NOTIFY_PRINT_COMPLETED, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NOTIFY_PRINT_PAUSED,
                default=current.get(CONF_NOTIFY_PRINT_PAUSED, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NOTIFY_PRINT_CANCELED,
                default=current.get(CONF_NOTIFY_PRINT_CANCELED, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NOTIFY_FILAMENT_LOADED,
                default=current.get(CONF_NOTIFY_FILAMENT_LOADED, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NOTIFY_INSUFFICIENT_FILAMENT,
                default=current.get(CONF_NOTIFY_INSUFFICIENT_FILAMENT, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NOTIFY_OBICO_ALERT,
                default=current.get(CONF_NOTIFY_OBICO_ALERT, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NOTIFY_TIMELAPSE_READY,
                default=current.get(CONF_NOTIFY_TIMELAPSE_READY, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_NOTIFY_AUTO_POWER_OFF,
                default=current.get(CONF_NOTIFY_AUTO_POWER_OFF, True),
            ): selector.BooleanSelector(),
        }
    )
    return vol.Schema(fields)


class FlashForgeConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Setup wizard supporting DHCP & LAN Auto-Discovery directly on the Devices & Services page."""

    VERSION = 1

    def __init__(self) -> None:
        self._config: dict[str, Any] = {}
        self._discovered: dict[str, DiscoveredFlashForgePrinter] = {}
        self._discovery_done: bool = False
        self._pending_disc: DiscoveredFlashForgePrinter | None = None

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        return FlashForgeOptionsFlow(config_entry)

    async def async_step_dhcp(self, discovery_info: Any) -> FlowResult:
        """Auto-discover FlashForge printers on Home Assistant's Devices & Services page via DHCP."""
        ip = str(getattr(discovery_info, "ip", "") or "")
        hostname = str(getattr(discovery_info, "hostname", "") or "")
        mac = str(getattr(discovery_info, "macaddress", "") or "").upper()

        # Probe UDP discovery to verify FlashForge printer & grab exact Serial Number and Model
        printers = await async_discover_printers(self.hass, timeout=2.0)
        matched = next((p for p in printers if p.ip_address == ip), None)

        if matched:
            await self.async_set_unique_id(matched.serial_number.upper())
            self._abort_if_unique_id_configured(updates={CONF_HOST: matched.ip_address})
            self._pending_disc = matched
            self.context["title_placeholders"] = {
                "name": f"{matched.model_label} ({matched.ip_address})"
            }
            return await self.async_step_discovery_confirm()

        if not ip:
            return self.async_abort(reason="cannot_connect")

        # Fallback if printer is still booting or UDP blocked: create discovery card using MAC/IP
        fallback_uid = mac.replace(":", "") or ip
        await self.async_set_unique_id(fallback_uid)
        self._abort_if_unique_id_configured(updates={CONF_HOST: ip})
        self._pending_disc = DiscoveredFlashForgePrinter(
            ip_address=ip,
            serial_number="",
            name=hostname or "FlashForge Printer",
            model_key=MODEL_AUTO,
            model_label="FlashForge Printer",
        )
        self.context["title_placeholders"] = {"name": f"FlashForge ({ip})"}
        return await self.async_step_discovery_confirm()

    async def async_step_integration_discovery(
        self, discovery_info: dict[str, Any]
    ) -> FlowResult:
        """Handle LAN UDP background discovery pushed from `async_setup`."""
        serial = str(discovery_info.get("serial_number") or "").strip()
        ip = str(discovery_info.get("ip_address") or "").strip()
        if not serial or not ip:
            return self.async_abort(reason="cannot_connect")

        await self.async_set_unique_id(serial.upper())
        self._abort_if_unique_id_configured(updates={CONF_HOST: ip})

        self._pending_disc = DiscoveredFlashForgePrinter(
            ip_address=ip,
            serial_number=serial,
            name=str(discovery_info.get("name") or DEFAULT_NAME),
            model_key=str(discovery_info.get("model_key") or MODEL_AUTO),
            model_label=str(discovery_info.get("model_label") or "FlashForge Printer"),
            http_port=int(discovery_info.get("http_port") or 8898),
            tcp_port=int(discovery_info.get("tcp_port") or 8899),
        )
        self.context["title_placeholders"] = {
            "name": f"{self._pending_disc.name} ({ip})"
        }
        return await self.async_step_discovery_confirm()

    async def async_step_discovery_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Confirm an auto-discovered printer by entering its 8-character LAN Check Code."""
        errors: dict[str, str] = {}
        disc = self._pending_disc
        if not disc:
            return await self.async_step_user()

        if user_input is not None:
            serial = str(user_input.get(CONF_SERIAL_NUMBER) or disc.serial_number).strip()
            code = str(user_input.get(CONF_CHECK_CODE) or "").strip()
            name = str(user_input.get(CONF_NAME) or disc.name or DEFAULT_NAME).strip()
            model = str(user_input.get(CONF_PRINTER_MODEL) or disc.model_key or MODEL_AUTO)
            validate_now = bool(user_input.get(CONF_VALIDATE_NOW, True))

            if not serial:
                errors["base"] = "missing_host_or_serial"
            else:
                await self.async_set_unique_id(serial.upper())
                self._abort_if_unique_id_configured()
                if validate_now:
                    client = FlashForgeApiClient(
                        session=async_get_clientsession(self.hass),
                        host=disc.ip_address,
                        serial_number=serial,
                        check_code=code,
                        http_port=disc.http_port,
                        tcp_port=disc.tcp_port,
                    )
                    try:
                        await client.async_get_detail(timeout=5.0)
                    except FlashForgeAuthError:
                        errors["base"] = "invalid_auth"
                    except FlashForgeConnectionError:
                        errors["base"] = "cannot_connect"

            if not errors:
                self._config.update(
                    {
                        CONF_HOST: disc.ip_address,
                        CONF_SERIAL_NUMBER: serial,
                        CONF_CHECK_CODE: code,
                        CONF_NAME: name,
                        CONF_PRINTER_MODEL: model,
                    }
                )
                return await self.async_step_modules()

        fields: dict[Any, Any] = {
            vol.Required(
                CONF_CHECK_CODE, default=(user_input or {}).get(CONF_CHECK_CODE, "")
            ): selector.TextSelector(),
        }
        if not disc.serial_number:
            fields[
                vol.Required(
                    CONF_SERIAL_NUMBER,
                    default=(user_input or {}).get(CONF_SERIAL_NUMBER, ""),
                )
            ] = selector.TextSelector()
        fields[
            vol.Optional(
                CONF_PRINTER_MODEL,
                default=(user_input or {}).get(CONF_PRINTER_MODEL, disc.model_key),
            )
        ] = _model_selector()
        fields[
            vol.Optional(
                CONF_NAME,
                default=(user_input or {}).get(CONF_NAME, disc.name),
            )
        ] = selector.TextSelector()
        fields[
            vol.Optional(
                CONF_VALIDATE_NOW,
                default=(user_input or {}).get(CONF_VALIDATE_NOW, True),
            )
        ] = selector.BooleanSelector()

        return self.async_show_form(
            step_id="discovery_confirm",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={
                "model": disc.model_label,
                "host": disc.ip_address,
                "serial": disc.serial_number or "(Enter below)",
            },
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}

        if not self._discovery_done:
            self._discovery_done = True
            existing_ids = self._async_current_ids()
            for p in await async_discover_printers(self.hass):
                if p.serial_number.upper() not in existing_ids:
                    self._discovered[p.serial_number] = p

        if user_input is not None:
            chosen_sn = str(user_input.get(CONF_DISCOVERED_PRINTER) or "")
            disc = (
                self._discovered.get(chosen_sn)
                if chosen_sn and chosen_sn != "manual"
                else None
            )
            host = disc.ip_address if disc else str(user_input.get(CONF_HOST) or "").strip()
            serial = disc.serial_number if disc else str(user_input.get(CONF_SERIAL_NUMBER) or "").strip()
            code = str(user_input.get(CONF_CHECK_CODE) or "").strip()
            model_choice = str(user_input.get(CONF_PRINTER_MODEL) or MODEL_AUTO)
            if model_choice == MODEL_AUTO and disc:
                model_choice = disc.model_key
            raw_name = str(user_input.get(CONF_NAME) or "").strip()
            name = (
                raw_name
                if raw_name and raw_name != DEFAULT_NAME
                else (disc.name if disc and disc.name else (raw_name or DEFAULT_NAME))
            )
            validate_now = bool(user_input.get(CONF_VALIDATE_NOW, True))

            if not host or not serial:
                errors["base"] = "missing_host_or_serial"
            else:
                await self.async_set_unique_id(serial.upper())
                self._abort_if_unique_id_configured()

                if validate_now:
                    client = FlashForgeApiClient(
                        session=async_get_clientsession(self.hass),
                        host=host,
                        serial_number=serial,
                        check_code=code,
                        http_port=disc.http_port if disc else 8898,
                        tcp_port=disc.tcp_port if disc else 8899,
                    )
                    try:
                        detail = await client.async_get_detail(timeout=5.0)
                        if name == DEFAULT_NAME and detail.get("name"):
                            name = str(detail["name"])
                    except FlashForgeAuthError:
                        errors["base"] = "invalid_auth"
                    except FlashForgeConnectionError:
                        errors["base"] = "cannot_connect"

            if not errors:
                self._config.update(
                    {
                        CONF_HOST: host,
                        CONF_SERIAL_NUMBER: serial,
                        CONF_CHECK_CODE: code,
                        CONF_NAME: name,
                        CONF_PRINTER_MODEL: model_choice,
                    }
                )
                return await self.async_step_modules()

        fields: dict[Any, Any] = {}
        first_disc = next(iter(self._discovered.values()), None)
        if self._discovered:
            disc_opts = [
                selector.SelectOptionDict(
                    value=p.serial_number,
                    label=f"🖨️ {p.model_label} — {p.name} ({p.ip_address} • SN: {p.serial_number})",
                )
                for p in self._discovered.values()
            ]
            disc_opts.append(
                selector.SelectOptionDict(
                    value="manual", label="✏️ Enter IP Address & Serial Number manually"
                )
            )
            fields[
                vol.Required(
                    CONF_DISCOVERED_PRINTER,
                    default=(user_input or {}).get(
                        CONF_DISCOVERED_PRINTER,
                        first_disc.serial_number if first_disc else "manual",
                    ),
                )
            ] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=disc_opts, mode=selector.SelectSelectorMode.DROPDOWN
                )
            )
            fields[
                vol.Required(
                    CONF_CHECK_CODE,
                    default=(user_input or {}).get(CONF_CHECK_CODE, ""),
                )
            ] = selector.TextSelector()
            fields[
                vol.Optional(
                    CONF_HOST,
                    default=(user_input or {}).get(
                        CONF_HOST, first_disc.ip_address if first_disc else ""
                    ),
                )
            ] = selector.TextSelector()
            fields[
                vol.Optional(
                    CONF_SERIAL_NUMBER,
                    default=(user_input or {}).get(
                        CONF_SERIAL_NUMBER, first_disc.serial_number if first_disc else ""
                    ),
                )
            ] = selector.TextSelector()
        else:
            fields[
                vol.Required(CONF_HOST, default=(user_input or {}).get(CONF_HOST, ""))
            ] = selector.TextSelector()
            fields[
                vol.Required(
                    CONF_SERIAL_NUMBER,
                    default=(user_input or {}).get(CONF_SERIAL_NUMBER, ""),
                )
            ] = selector.TextSelector()
            fields[
                vol.Required(
                    CONF_CHECK_CODE,
                    default=(user_input or {}).get(CONF_CHECK_CODE, ""),
                )
            ] = selector.TextSelector()

        fields[
            vol.Optional(
                CONF_PRINTER_MODEL,
                default=(user_input or {}).get(
                    CONF_PRINTER_MODEL, first_disc.model_key if first_disc else MODEL_AUTO
                ),
            )
        ] = _model_selector()
        fields[
            vol.Optional(
                CONF_NAME,
                default=(user_input or {}).get(
                    CONF_NAME, first_disc.name if first_disc else DEFAULT_NAME
                ),
            )
        ] = selector.TextSelector()
        fields[
            vol.Optional(
                CONF_VALIDATE_NOW,
                default=(user_input or {}).get(CONF_VALIDATE_NOW, True),
            )
        ] = selector.BooleanSelector()

        return self.async_show_form(
            step_id="user", data_schema=vol.Schema(fields), errors=errors
        )

    async def async_step_modules(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            self._config[CONF_SMART_PLUG_ENTITY] = user_input.get(CONF_SMART_PLUG_ENTITY, "")
            self._config.update(user_input)
            return await self._async_route_next(after="modules")

        return self.async_show_form(
            step_id="modules",
            data_schema=_build_modules_schema(self.hass, self._config, include_plug=True),
        )

    async def async_step_spoolman(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = str(user_input[CONF_SPOOLMAN_URL]).strip()
            provider = str(user_input.get(CONF_FILAMENT_PROVIDER, PROVIDER_SPOOLMAN))
            sm = SpoolmanClient(async_get_clientsession(self.hass), url, provider=provider)
            try:
                await sm.async_get_info()
            except SpoolmanError:
                errors["base"] = "spoolman_unreachable"

            if not errors:
                self._config.update(user_input)
                return await self._async_route_next(after="spoolman")

        return self.async_show_form(
            step_id="spoolman",
            data_schema=_build_filament_schema(user_input or self._config),
            errors=errors,
        )

    async def async_step_camera(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            for key in (
                CONF_EXTERNAL_CAMERA_ENTITY,
                CONF_EXTERNAL_CAMERA_REMOTE_ENTITY,
                CONF_EXTERNAL_CAMERA_SWITCH,
            ):
                self._config[key] = user_input.get(key, "")
            self._config.update(user_input)
            return await self._async_route_next(after="camera")

        return self.async_show_form(
            step_id="camera",
            data_schema=_build_camera_schema(
                self._config,
                include_timelapse=bool(self._config.get(CONF_ENABLE_TIMELAPSE)),
                include_recording=bool(self._config.get(CONF_ENABLE_RECORDING)),
            ),
        )

    async def async_step_obico(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            for key in (
                CONF_OBICO_ADDON_SLUG,
                CONF_OBICO_CAMERA_ENTITY,
                CONF_OBICO_SWITCH_ENTITY,
                CONF_OBICO_ERROR_BINARY_SENSOR,
                CONF_OBICO_CONFIDENCE_SENSOR,
            ):
                self._config[key] = user_input.get(key, "")
            self._config.update(user_input)
            return await self._async_route_next(after="obico")

        return self.async_show_form(
            step_id="obico",
            data_schema=_build_obico_schema(self.hass, self._config),
        )

    async def _async_route_next(self, after: str) -> FlowResult:
        order = ["modules", "spoolman", "camera", "obico"]
        idx = order.index(after)
        for step in order[idx + 1 :]:
            if step == "spoolman" and self._config.get(CONF_ENABLE_SPOOLMAN):
                return await self.async_step_spoolman()
            if step == "camera" and self._config.get(CONF_ENABLE_CAMERA):
                return await self.async_step_camera()
            if step == "obico" and self._config.get(CONF_ENABLE_OBICO):
                return await self.async_step_obico()

        return self.async_create_entry(
            title=str(self._config.get(CONF_NAME, DEFAULT_NAME)),
            data=self._config,
        )


class FlashForgeOptionsFlow(config_entries.OptionsFlow):
    """Menu-driven Options Flow: jump straight to the exact settings section you want."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._entry = config_entry
        self._options: dict[str, Any] = {
            **config_entry.data,
            **config_entry.options,
        }

    def _save(self, updates: dict[str, Any]) -> FlowResult:
        merged = {**self._options, **updates}
        return self.async_create_entry(title="", data=merged)

    async def async_step_init(
        self, _user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "connection",
                "power",
                "filament",
                "camera",
                "obico",
                "notifications",
                "orca_device",
                "modules",
            ],
        )

    async def async_step_connection(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self._save(user_input)

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_HOST, default=self._options.get(CONF_HOST, "")
                ): selector.TextSelector(),
                vol.Required(
                    CONF_CHECK_CODE, default=self._options.get(CONF_CHECK_CODE, "")
                ): selector.TextSelector(),
                vol.Optional(
                    CONF_PRINTER_MODEL,
                    default=self._options.get(CONF_PRINTER_MODEL, MODEL_AUTO),
                ): _model_selector(),
                vol.Optional(
                    CONF_EXTERNAL_URL_OVERRIDE,
                    default=self._options.get(CONF_EXTERNAL_URL_OVERRIDE, ""),
                ): selector.TextSelector(
                    selector.TextSelectorConfig(type=selector.TextSelectorType.URL)
                ),
            }
        )
        return self.async_show_form(step_id="connection", data_schema=schema)

    async def async_step_power(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            coord = self.hass.data.get(DOMAIN, {}).get(self._entry.entry_id)
            if coord is not None and CONF_AUTO_POWER_OFF_AFTER_PRINT in user_input:
                await coord.power_manager.async_set_auto_power_off(
                    bool(user_input[CONF_AUTO_POWER_OFF_AFTER_PRINT])
                )
            cleaned = {
                **user_input,
                CONF_SMART_PLUG_ENTITY: user_input.get(CONF_SMART_PLUG_ENTITY, ""),
            }
            return self._save(cleaned)

        return self.async_show_form(
            step_id="power", data_schema=_build_power_schema(self._options)
        )

    async def async_step_filament(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            enabled = bool(user_input.get(CONF_ENABLE_SPOOLMAN, True))
            if enabled:
                url = str(user_input.get(CONF_SPOOLMAN_URL, "")).strip()
                provider = str(user_input.get(CONF_FILAMENT_PROVIDER, PROVIDER_SPOOLMAN))
                sm = SpoolmanClient(async_get_clientsession(self.hass), url, provider=provider)
                try:
                    await sm.async_get_info()
                except SpoolmanError:
                    errors["base"] = "spoolman_unreachable"
            if not errors:
                return self._save(user_input)

        base = _build_filament_schema(user_input or self._options).schema
        fields: dict[Any, Any] = {
            vol.Optional(
                CONF_ENABLE_SPOOLMAN,
                default=(user_input or self._options).get(CONF_ENABLE_SPOOLMAN, True),
            ): selector.BooleanSelector(),
        }
        fields.update(base)
        return self.async_show_form(
            step_id="filament", data_schema=vol.Schema(fields), errors=errors
        )

    async def async_step_camera(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            cleaned = {
                **user_input,
                CONF_EXTERNAL_CAMERA_ENTITY: user_input.get(CONF_EXTERNAL_CAMERA_ENTITY, ""),
                CONF_EXTERNAL_CAMERA_REMOTE_ENTITY: user_input.get(
                    CONF_EXTERNAL_CAMERA_REMOTE_ENTITY, ""
                ),
                CONF_EXTERNAL_CAMERA_SWITCH: user_input.get(CONF_EXTERNAL_CAMERA_SWITCH, ""),
            }
            return self._save(cleaned)

        base = _build_camera_schema(
            self._options, include_timelapse=True, include_recording=True
        ).schema
        fields: dict[Any, Any] = {
            vol.Optional(
                CONF_ENABLE_CAMERA,
                default=self._options.get(CONF_ENABLE_CAMERA, True),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENABLE_TIMELAPSE,
                default=self._options.get(CONF_ENABLE_TIMELAPSE, False),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_ENABLE_RECORDING,
                default=self._options.get(CONF_ENABLE_RECORDING, False),
            ): selector.BooleanSelector(),
        }
        fields.update(base)
        return self.async_show_form(step_id="camera", data_schema=vol.Schema(fields))

    async def async_step_obico(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            cleaned = {**user_input}
            for key in (
                CONF_OBICO_ADDON_SLUG,
                CONF_OBICO_CAMERA_ENTITY,
                CONF_OBICO_SWITCH_ENTITY,
                CONF_OBICO_ERROR_BINARY_SENSOR,
                CONF_OBICO_CONFIDENCE_SENSOR,
            ):
                cleaned[key] = user_input.get(key, "")
            return self._save(cleaned)

        base = _build_obico_schema(self.hass, self._options).schema
        fields: dict[Any, Any] = {
            vol.Optional(
                CONF_ENABLE_OBICO,
                default=self._options.get(CONF_ENABLE_OBICO, False),
            ): selector.BooleanSelector(),
        }
        fields.update(base)
        return self.async_show_form(step_id="obico", data_schema=vol.Schema(fields))

    async def async_step_notifications(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self._save(user_input)
        return self.async_show_form(
            step_id="notifications",
            data_schema=_build_notifications_schema(self.hass, self._options),
        )

    async def async_step_orca_device(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        coord = self.hass.data.get(DOMAIN, {}).get(self._entry.entry_id)
        if user_input is not None:
            if coord is not None and CONF_ORCA_WIDGETS in user_input:
                await coord.async_update_persistent_state(
                    {"orca_widgets": list(user_input[CONF_ORCA_WIDGETS])}
                )
            return self._save(user_input)

        device_url = coord.build_device_url() if coord else "(Available after setup)"
        cur_widgets = (
            coord.orca_widgets
            if coord
            else self._options.get(CONF_ORCA_WIDGETS, DEFAULT_ORCA_WIDGETS)
        )
        schema = vol.Schema(
            {
                vol.Optional(CONF_ORCA_WIDGETS, default=cur_widgets): _orca_widgets_selector(),
            }
        )
        return self.async_show_form(
            step_id="orca_device",
            data_schema=schema,
            description_placeholders={"device_url": device_url},
        )

    async def async_step_modules(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self._save(user_input)
        return self.async_show_form(
            step_id="modules",
            data_schema=_build_modules_schema(self.hass, self._options, include_plug=False),
        )
