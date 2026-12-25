"""Button platform for FlashForge job controls, scheduled cooldown power-off, camera reload, and IFS."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_EXTERNAL_CAMERA_ENTITY, DOMAIN
from .coordinator import FlashForgeCoordinator


@dataclass(frozen=True, kw_only=True)
class FlashForgeButtonDescription(ButtonEntityDescription):
    press_fn: Callable[[FlashForgeCoordinator], Awaitable[Any]]
    require_online: bool = True
    enabled_fn: Callable[[FlashForgeCoordinator], bool] = lambda _c: True


async def _start_selected_print(c: FlashForgeCoordinator) -> None:
    opts = c.persistent_state.get("print_options") or {}
    mappings = c.build_material_mappings(filename=c.selected_file)
    await c.api.async_start_print(
        filename=c.selected_file,
        material_mappings=mappings,
        leveling_before_print=bool(opts.get("leveling", True)),
        flow_calibration=bool(opts.get("flow", False)),
        first_layer_inspection=bool(opts.get("inspection", False)),
        use_matl_station=c.capabilities.has_ifs,
    )
    await c.async_request_refresh()


async def _reload_camera_btn(c: FlashForgeCoordinator) -> None:
    cam_ent = str(c.get_conf(CONF_EXTERNAL_CAMERA_ENTITY, "") or "").strip()
    if cam_ent:
        await c.power_manager._async_reload_camera_entries([cam_ent])


BUTTONS: tuple[FlashForgeButtonDescription, ...] = (
    FlashForgeButtonDescription(
        key="pause_print",
        name="Pause Print",
        icon="mdi:pause-circle-outline",
        press_fn=lambda c: c.api.async_job_control("pause"),
    ),
    FlashForgeButtonDescription(
        key="resume_print",
        name="Resume Print",
        icon="mdi:play-circle-outline",
        press_fn=lambda c: c.api.async_job_control("continue"),
    ),
    FlashForgeButtonDescription(
        key="cancel_print",
        name="Cancel Print",
        icon="mdi:stop-circle-outline",
        press_fn=lambda c: c.api.async_job_control("cancel"),
    ),
    FlashForgeButtonDescription(
        key="clear_bed",
        name="Clear Build Plate Status",
        icon="mdi:tray-remove",
        press_fn=lambda c: c.api.async_clear_platform(),
    ),
    FlashForgeButtonDescription(
        key="home_axes",
        name="Home All Axes",
        icon="mdi:home-import-outline",
        press_fn=lambda c: c.api.async_home(),
    ),
    FlashForgeButtonDescription(
        key="calibrate_bed",
        name="Run Bed Leveling Calibration",
        icon="mdi:tray-arrow-down",
        press_fn=lambda c: c.api.async_calibrate(leveling=True, vibration=False),
    ),
    FlashForgeButtonDescription(
        key="calibrate_vibration",
        name="Run Vibration Compensation",
        icon="mdi:vibrate",
        press_fn=lambda c: c.api.async_calibrate(leveling=False, vibration=True),
    ),
    FlashForgeButtonDescription(
        key="schedule_cooldown_power_off",
        name="Schedule Power-Off When Cooled",
        icon="mdi:power-sleep",
        press_fn=lambda c: c.power_manager.async_schedule_cooldown_power_off(),
        require_online=False,
        enabled_fn=lambda c: c.power_manager.has_smart_plug,
    ),
    FlashForgeButtonDescription(
        key="reload_camera",
        name="Refresh External Camera Integration",
        icon="mdi:camera-retake-outline",
        press_fn=_reload_camera_btn,
        require_online=False,
        enabled_fn=lambda c: bool(c.get_conf(CONF_EXTERNAL_CAMERA_ENTITY)),
    ),
    FlashForgeButtonDescription(
        key="start_selected_file",
        name="Print Selected File",
        icon="mdi:printer-3d-nozzle-alert",
        press_fn=_start_selected_print,
        enabled_fn=lambda c: c.files_enabled,
    ),
    FlashForgeButtonDescription(
        key="refresh_spoolman",
        name="Refresh Filament Inventory",
        icon="mdi:database-sync-outline",
        press_fn=lambda c: c.async_refresh_spoolman_cache(),
        require_online=False,
        enabled_fn=lambda c: c.spoolman_enabled,
    ),
)


class FlashForgeActionButton(CoordinatorEntity[FlashForgeCoordinator], ButtonEntity):
    entity_description: FlashForgeButtonDescription
    _attr_has_entity_name = True

    def __init__(
        self, coordinator: FlashForgeCoordinator, description: FlashForgeButtonDescription
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{description.key}"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        if self.entity_description.require_online:
            return self.coordinator.printer_online
        return True

    async def async_press(self) -> None:
        await self.entity_description.press_fn(self.coordinator)
        if self.coordinator.printer_online:
            await self.coordinator.async_request_refresh()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "ff_entry_id": self.coordinator.entry.entry_id,
            "ff_key": self.entity_description.key,
        }


class FlashForgeIfsSlotLoadUnloadButton(
    CoordinatorEntity[FlashForgeCoordinator], ButtonEntity
):
    _attr_has_entity_name = True

    def __init__(self, coordinator: FlashForgeCoordinator, slot_id: int, unload: bool) -> None:
        super().__init__(coordinator)
        self.slot_id = slot_id
        self.unload = unload
        op = "unload" if unload else "load"
        self._key = f"ifs_slot_{slot_id}_{op}"
        self._attr_name = f"IFS Slot {slot_id} {'Unload' if unload else 'Load'}"
        self._attr_icon = "mdi:tray-arrow-up" if unload else "mdi:tray-arrow-down"
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{self._key}"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        return self.coordinator.printer_online

    async def async_press(self) -> None:
        await self.coordinator.api.async_ifs_load_unload(self.slot_id, unload=self.unload)
        await self.coordinator.async_request_refresh()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "ff_entry_id": self.coordinator.entry.entry_id,
            "ff_key": self._key,
            "slot": self.slot_id,
        }


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: FlashForgeCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[ButtonEntity] = [
        FlashForgeActionButton(coordinator, desc)
        for desc in BUTTONS
        if desc.enabled_fn(coordinator)
    ]

    if coordinator.capabilities.has_ifs:
        for slot_id in coordinator.slot_ids:
            entities.append(FlashForgeIfsSlotLoadUnloadButton(coordinator, slot_id, unload=False))
            entities.append(FlashForgeIfsSlotLoadUnloadButton(coordinator, slot_id, unload=True))

    async_add_entities(entities)
