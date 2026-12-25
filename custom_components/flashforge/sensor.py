"""Sensor platform for FlashForge telemetry, Time Remaining, filament slots, recordings, and timelapses."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfLength, UnitOfMass, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_CAMERA_MODE,
    CONF_ENABLE_CAMERA,
    CONF_EXTERNAL_CAMERA_ENTITY,
    CONF_EXTERNAL_CAMERA_REMOTE_ENTITY,
    CONF_EXTERNAL_CAMERA_SWITCH,
    CONF_OBICO_CAMERA_ENTITY,
    CONF_OBICO_CONFIDENCE_SENSOR,
    CONF_OBICO_ERROR_BINARY_SENSOR,
    CONF_OBICO_SWITCH_ENTITY,
    CONF_SMART_PLUG_ENTITY,
    DOMAIN,
    IFS_STATE_ACTIONS,
    IFS_STATE_STEPS,
    PRINTER_STATUS_LABELS,
    normalize_hex_color,
)
from .coordinator import FlashForgeCoordinator


def _detail(coord: FlashForgeCoordinator) -> dict[str, Any]:
    return (coord.data or {}).get("detail") or {}


def _fmt_hms(seconds: float | int | None) -> str:
    sec = max(0, int(float(seconds or 0)))
    return f"{sec // 3600:02d}h {(sec % 3600) // 60:02d}m {sec % 60:02d}s"


@dataclass(frozen=True, kw_only=True)
class FlashForgeSensorDescription(SensorEntityDescription):
    value_fn: Callable[[FlashForgeCoordinator], Any]
    attrs_fn: Callable[[FlashForgeCoordinator], dict[str, Any]] | None = None
    enabled_fn: Callable[[FlashForgeCoordinator], bool] = lambda _c: True


def _status_attrs(coord: FlashForgeCoordinator) -> dict[str, Any]:
    d = _detail(coord)
    matl = d.get("matlStationInfo") or {}
    action_id = int(matl.get("stateAction", 0)) if isinstance(matl, dict) else 0
    step_id = int(matl.get("stateStep", 0)) if isinstance(matl, dict) else 0

    raw_slots = {
        int(s["slotId"]): s
        for s in (matl.get("slotInfos") or [])
        if isinstance(s, dict) and s.get("slotId") in (1, 2, 3, 4)
    }
    slots_summary = []
    for s_num in coord.slot_ids:
        si = raw_slots.get(s_num) or {}
        sp = coord.get_assigned_spool(s_num)
        slots_summary.append(
            {
                "slot": s_num,
                "has_filament": bool(si.get("hasFilament", False)) if raw_slots else (sp is not None),
                "printer_material": si.get("materialName") or "",
                "printer_color": normalize_hex_color(si.get("materialColor"), "#888888")
                if si.get("materialColor")
                else "",
                "spool": sp,
            }
        )

    return {
        "raw_status": coord.printer_status,
        "online": coord.printer_online,
        "printer_name": coord.printer_name,
        "model_key": coord.model_key,
        "model_label": coord.capabilities.display_name,
        "has_ifs": coord.capabilities.has_ifs,
        "slot_count": coord.capabilities.slot_count,
        "supports_filtration": coord.capabilities.supports_filtration,
        "ip_address": d.get("ipAddr") or coord.api.host,
        "mac_address": d.get("macAddr") or "",
        "firmware_version": d.get("firmwareVersion") or "",
        "nozzle_model": d.get("nozzleModel") or "",
        "ifs_action": IFS_STATE_ACTIONS.get(action_id, f"Action {action_id}") if matl else "Idle",
        "ifs_step": IFS_STATE_STEPS.get(step_id, f"Step {step_id}") if matl else "Idle",
        "current_load_slot": int(matl.get("currentLoadSlot") or 0) if isinstance(matl, dict) else 0,
        "waiting_for_cooldown": coord.power_manager.waiting_for_cooldown,
        "is_recording": coord.recorder_manager.is_recording,
        "filament_check": coord.last_filament_check,
        "slots_summary": slots_summary,
        "gcode_files": coord.gcode_files if coord.files_enabled else [],
        "gcode_details": coord.gcode_details if coord.files_enabled else [],
        "selected_file": coord.selected_file,
        "provider_label": coord.spoolman.provider_label if coord.spoolman else "Spoolman",
        "spoolman_ui_url": coord.spoolman.ui_base_url if coord.spoolman else "",
        "spoolman_create_url": coord.spoolman.create_spool_url if coord.spoolman else "",
        "picker_https_url": coord.build_picker_url(slot=1, prefer_external=True, auto_qr=True),
        "device_url": coord.build_device_url(),
        "module_config": {
            "smart_plug": bool(coord.power_manager.has_smart_plug),
            "smart_plug_entity": coord.get_conf(CONF_SMART_PLUG_ENTITY) or "",
            "spoolman": coord.spoolman_enabled,
            "esphome_nfc": coord.esphome_nfc_enabled,
            "camera": bool(coord.get_conf(CONF_ENABLE_CAMERA, False)),
            "camera_mode": coord.get_conf(CONF_CAMERA_MODE) or "external",
            "external_camera_entity": coord.get_conf(CONF_EXTERNAL_CAMERA_ENTITY) or "",
            "external_camera_remote_entity": coord.get_conf(CONF_EXTERNAL_CAMERA_REMOTE_ENTITY) or "",
            "external_camera_switch": coord.get_conf(CONF_EXTERNAL_CAMERA_SWITCH) or "",
            "timelapse": coord.timelapse_manager.enabled,
            "recording": coord.recorder_manager.enabled,
            "obico": coord.obico_manager.enabled,
            "obico_camera_entity": coord.get_conf(CONF_OBICO_CAMERA_ENTITY) or "",
            "obico_switch_entity": coord.get_conf(CONF_OBICO_SWITCH_ENTITY) or "",
            "obico_error_binary_sensor": coord.get_conf(CONF_OBICO_ERROR_BINARY_SENSOR) or "",
            "obico_confidence_sensor": coord.get_conf(CONF_OBICO_CONFIDENCE_SENSOR) or "",
            "files": coord.files_enabled,
            "gcode_console": coord.gcode_console_enabled,
            "firmware_check": coord.firmware_check_enabled,
        },
    }


SENSORS: tuple[FlashForgeSensorDescription, ...] = (
    FlashForgeSensorDescription(
        key="status",
        name="Status",
        icon="mdi:printer-3d",
        value_fn=lambda c: PRINTER_STATUS_LABELS.get(
            c.printer_status, c.printer_status.capitalize()
        ),
        attrs_fn=_status_attrs,
    ),
    FlashForgeSensorDescription(
        key="print_progress",
        name="Print Progress",
        icon="mdi:progress-check",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: (
            round(float(_detail(c).get("printProgress") or 0.0) * 100)
            if c.printer_online and _detail(c).get("printProgress") is not None
            else 0
        ),
    ),
    FlashForgeSensorDescription(
        key="time_remaining",
        name="Time Remaining",
        icon="mdi:timer-sand",
        value_fn=lambda c: c.time_remaining_str,
        attrs_fn=lambda c: {
            "remaining_seconds": c.remaining_seconds,
            "eta_iso": c.eta_iso,
        },
    ),
    FlashForgeSensorDescription(
        key="extruder_temp",
        name="Extruder Temperature",
        icon="mdi:printer-3d-nozzle-heat",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: round(c.extruder_temp, 1) if c.printer_online else None,
        attrs_fn=lambda c: {
            "target_temp": round(float(_detail(c).get("rightTargetTemp") or 0.0), 1)
        },
    ),
    FlashForgeSensorDescription(
        key="bed_temp",
        name="Bed Temperature",
        icon="mdi:radiator",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: round(c.bed_temp, 1) if c.printer_online else None,
        attrs_fn=lambda c: {
            "target_temp": round(float(_detail(c).get("platTargetTemp") or 0.0), 1)
        },
    ),
    FlashForgeSensorDescription(
        key="current_file",
        name="Current File",
        icon="mdi:file-cad",
        value_fn=lambda c: (_detail(c).get("printFileName") or "Idle") if c.printer_online else "Offline",
    ),
    FlashForgeSensorDescription(
        key="layer_progress",
        name="Layer Progress",
        icon="mdi:layers-triple",
        value_fn=lambda c: (
            f"{int(_detail(c).get('printLayer') or 0)} / {int(_detail(c).get('targetPrintLayer') or 0)}"
            if int(_detail(c).get("targetPrintLayer") or 0) > 0
            else "-- / --"
        ),
        attrs_fn=lambda c: {
            "current_layer": int(_detail(c).get("printLayer") or 0),
            "total_layers": int(_detail(c).get("targetPrintLayer") or 0),
        },
    ),
    FlashForgeSensorDescription(
        key="print_time",
        name="Print Time",
        icon="mdi:timer-outline",
        value_fn=lambda c: (
            f"{_fmt_hms(_detail(c).get('printDuration'))} / {_fmt_hms(_detail(c).get('estimatedTime'))}"
            if (
                int(float(_detail(c).get("printDuration") or 0)) > 0
                or int(float(_detail(c).get("estimatedTime") or 0)) > 0
            )
            else "-- / --"
        ),
        attrs_fn=lambda c: {
            "elapsed_seconds": int(float(_detail(c).get("printDuration") or 0)),
            "estimated_seconds": int(float(_detail(c).get("estimatedTime") or 0)),
            "remaining_seconds": c.remaining_seconds,
        },
    ),
    FlashForgeSensorDescription(
        key="print_speed",
        name="Current Print Speed",
        icon="mdi:speedometer",
        native_unit_of_measurement="mm/s",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: int(float(_detail(c).get("currentPrintSpeed") or 0)) if c.printer_online else 0,
        attrs_fn=lambda c: {
            "speed_adjust_pct": int(float(_detail(c).get("printSpeedAdjust") or 100)),
            "cooling_fan_pct": int(float(_detail(c).get("coolingFanSpeed") or 0)),
        },
    ),
    FlashForgeSensorDescription(
        key="infill",
        name="Current Infill",
        icon="mdi:texture-box",
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda c: int(float(_detail(c).get("fillAmount") or 0)) if c.printer_online else 0,
    ),
    FlashForgeSensorDescription(
        key="coordinates",
        name="XYZ Coordinates",
        icon="mdi:axis-arrow",
        value_fn=lambda c: (
            f"X:{round(float(_detail(c)['coordinate'][0]), 1)} "
            f"Y:{round(float(_detail(c)['coordinate'][1]), 1)} "
            f"Z:{round(float(_detail(c)['coordinate'][2]), 2)}"
            if isinstance(_detail(c).get("coordinate"), list) and len(_detail(c)["coordinate"]) >= 3
            else "Unknown"
        ),
        attrs_fn=lambda c: (
            {
                "x": round(float(_detail(c)["coordinate"][0]), 2),
                "y": round(float(_detail(c)["coordinate"][1]), 2),
                "z": round(float(_detail(c)["coordinate"][2]), 2),
            }
            if isinstance(_detail(c).get("coordinate"), list) and len(_detail(c)["coordinate"]) >= 3
            else {"x": 0, "y": 0, "z": 0}
        ),
    ),
    FlashForgeSensorDescription(
        key="job_filament_estimate",
        name="Job Estimated Filament",
        icon="mdi:spool",
        native_unit_of_measurement=UnitOfMass.GRAMS,
        value_fn=lambda c: round(float(_detail(c).get("estimatedRightWeight") or 0.0), 1),
        attrs_fn=lambda c: {
            "estimated_meters": round(float(_detail(c).get("estimatedRightLen") or 0.0) / 1000.0, 2)
        },
    ),
    FlashForgeSensorDescription(
        key="total_print_time",
        name="Lifetime Print Time",
        icon="mdi:clock-check-outline",
        native_unit_of_measurement=UnitOfTime.HOURS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda c: (
            round(float(_detail(c).get("cumulativePrintTime") or 0.0) / 60.0, 1)
            if c.printer_online
            else None
        ),
    ),
    FlashForgeSensorDescription(
        key="total_filament",
        name="Lifetime Filament Used",
        icon="mdi:printer-3d-nozzle",
        native_unit_of_measurement=UnitOfLength.METERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda c: (
            round(float(_detail(c).get("cumulativeFilament") or 0.0), 2)
            if c.printer_online
            else None
        ),
    ),
    FlashForgeSensorDescription(
        key="free_disk_space",
        name="Free Disk Space",
        icon="mdi:database-check",
        native_unit_of_measurement="GB",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: (
            round(float(_detail(c).get("remainingDiskSpace") or 0.0), 2)
            if c.printer_online
            else None
        ),
    ),
    FlashForgeSensorDescription(
        key="nozzle_model",
        name="Nozzle",
        icon="mdi:printer-3d-nozzle-outline",
        value_fn=lambda c: str(_detail(c).get("nozzleModel") or "0.4mm") if c.printer_online else None,
    ),
    FlashForgeSensorDescription(
        key="recording_status",
        name="Print Recording Status",
        icon="mdi:record-rec",
        value_fn=lambda c: (
            "Recording"
            if c.recorder_manager.is_recording
            else f"Idle ({c.recorder_manager.recording_count} saved)"
        ),
        attrs_fn=lambda c: {
            "is_recording": c.recorder_manager.is_recording,
            "current_path": c.recorder_manager.current_recording_path,
            "last_path": c.recorder_manager.last_recording_path,
            "recording_count": c.recorder_manager.recording_count,
            "retention_days": c.recorder_manager.retention_days,
        },
        enabled_fn=lambda c: c.recorder_manager.enabled,
    ),
    FlashForgeSensorDescription(
        key="gcode_response",
        name="Console Response",
        icon="mdi:console-line",
        value_fn=lambda c: (c.last_gcode_response[:250] if c.last_gcode_response else "Idle"),
        attrs_fn=lambda c: {"full_response": c.last_gcode_response},
        enabled_fn=lambda c: c.gcode_console_enabled,
    ),
    FlashForgeSensorDescription(
        key="firmware_status",
        name="Firmware Update Status",
        icon="mdi:package-up",
        value_fn=lambda c: (
            "Up to date"
            if c.firmware_info.get("up_to_date", True)
            else f"{len(c.firmware_info.get('packages', {}))} update(s) available"
        ),
        attrs_fn=lambda c: {
            "installed_version": _detail(c).get("firmwareVersion") or "",
            "packages": c.firmware_info.get("packages") or {},
            "release_notes": c.firmware_info.get("release_notes") or "",
        },
        enabled_fn=lambda c: c.firmware_check_enabled,
    ),
)


class FlashForgeBaseSensor(CoordinatorEntity[FlashForgeCoordinator], SensorEntity):
    entity_description: FlashForgeSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self, coordinator: FlashForgeCoordinator, description: FlashForgeSensorDescription
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{description.key}"
        self._attr_device_info = coordinator.device_info

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        base = {
            "ff_entry_id": self.coordinator.entry.entry_id,
            "ff_key": self.entity_description.key,
        }
        if self.entity_description.attrs_fn:
            base.update(self.entity_description.attrs_fn(self.coordinator))
        return base


class FlashForgeFilamentSlotSensor(CoordinatorEntity[FlashForgeCoordinator], SensorEntity):
    """Unified filament slot sensor (IFS Slot 1-4 on AD5X, or Active Spool on 5M/5M Pro)."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:printer-3d-nozzle-outline"

    def __init__(self, coordinator: FlashForgeCoordinator, slot_id: int) -> None:
        super().__init__(coordinator)
        self.slot_id = slot_id
        self._attr_name = (
            f"IFS Slot {slot_id}"
            if coordinator.capabilities.has_ifs
            else (f"Tool {slot_id} Filament" if coordinator.capabilities.slot_count > 1 else "Active Filament")
        )
        self._attr_unique_id = f"{coordinator.entry.entry_id}_ifs_slot_{slot_id}"
        self._attr_device_info = coordinator.device_info

    def _raw_slot(self) -> dict[str, Any]:
        matl = _detail(self.coordinator).get("matlStationInfo") or {}
        for item in matl.get("slotInfos") or []:
            if isinstance(item, dict) and int(item.get("slotId") or 0) == self.slot_id:
                return item
        return {}

    @property
    def native_value(self) -> str:
        raw = self._raw_slot()
        spool = self.coordinator.get_assigned_spool(self.slot_id)
        has_fil = bool(raw.get("hasFilament", False))
        if spool:
            return f"{spool['vendor']} {spool['material']} ({spool['remaining_weight']}g)"
        if has_fil:
            return str(raw.get("materialName") or "Loaded")
        return "Empty" if self.coordinator.capabilities.has_ifs else "Unassigned"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        raw = self._raw_slot()
        spool = self.coordinator.get_assigned_spool(self.slot_id)
        matl = _detail(self.coordinator).get("matlStationInfo") or {}
        is_loaded = (
            int(matl.get("currentLoadSlot") or 0) == self.slot_id
            if self.coordinator.capabilities.has_ifs
            else (self.slot_id == 1)
        )
        printer_col = raw.get("materialColor") or ""
        display_col = (
            spool["color_hex"]
            if spool
            else (normalize_hex_color(printer_col) if printer_col else "#64748b")
        )
        return {
            "ff_entry_id": self.coordinator.entry.entry_id,
            "ff_key": f"ifs_slot_{self.slot_id}",
            "slot": self.slot_id,
            "has_filament": bool(raw.get("hasFilament", False)) if raw else (spool is not None),
            "active_in_extruder": is_loaded,
            "printer_material": raw.get("materialName") or "",
            "printer_color": printer_col,
            "display_color": display_col,
            "spool_id": spool.get("id") if spool else None,
            "vendor": spool.get("vendor") if spool else None,
            "material": spool.get("material") if spool else (raw.get("materialName") or None),
            "filament_name": spool.get("name") if spool else None,
            "remaining_weight_g": spool.get("remaining_weight") if spool else None,
            "remaining_length_m": spool.get("remaining_length_m") if spool else None,
            "location": spool.get("location") if spool else None,
            "tags": spool.get("tags", []) if spool else [],
        }


class FlashForgeTimelapseSummarySensor(CoordinatorEntity[FlashForgeCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_icon = "mdi:movie-open-outline"

    def __init__(self, coordinator: FlashForgeCoordinator, channel_key: str) -> None:
        super().__init__(coordinator)
        self.channel_key = channel_key
        ch = coordinator.timelapse_manager.channels[channel_key]
        suffix = f" ({ch.label})" if len(coordinator.timelapse_manager.channels) > 1 else ""
        self._attr_name = f"Timelapse Summary{suffix}"
        self._attr_unique_id = f"{coordinator.entry.entry_id}_timelapse_summary_{channel_key}"
        self._attr_device_info = coordinator.device_info

    @property
    def native_value(self) -> str:
        ch = self.coordinator.timelapse_manager.channels.get(self.channel_key)
        if not ch:
            return "0 frames | 0.0s"
        if ch.is_compiling:
            return "Compiling MP4..."
        secs = round(ch.frame_count / max(1, self.coordinator.timelapse_manager.fps), 1)
        return f"{ch.frame_count} frames | ~{secs}s"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        ch = self.coordinator.timelapse_manager.channels.get(self.channel_key)
        return {
            "ff_entry_id": self.coordinator.entry.entry_id,
            "ff_key": f"timelapse_summary_{self.channel_key}",
            "channel": self.channel_key,
            "frame_count": ch.frame_count if ch else 0,
            "fps": self.coordinator.timelapse_manager.fps,
            "mode": ch.mode if ch else "Disabled",
            "is_compiling": ch.is_compiling if ch else False,
            "last_video_path": ch.last_video_path if ch else None,
        }


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: FlashForgeCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SensorEntity] = [
        FlashForgeBaseSensor(coordinator, desc)
        for desc in SENSORS
        if desc.enabled_fn(coordinator)
    ]

    if coordinator.capabilities.has_ifs or coordinator.spoolman_enabled:
        for slot_id in coordinator.slot_ids:
            entities.append(FlashForgeFilamentSlotSensor(coordinator, slot_id))

    if coordinator.timelapse_manager.enabled:
        for ch_key in coordinator.timelapse_manager.channels:
            entities.append(FlashForgeTimelapseSummarySensor(coordinator, ch_key))

    async_add_entities(entities)
