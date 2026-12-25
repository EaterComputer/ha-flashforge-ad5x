"""Number platform for FlashForge temperatures, print overrides, cooldown, recording retention, purge, and Obico."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfLength, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import FlashForgeCoordinator


def _detail(coord: FlashForgeCoordinator) -> dict[str, Any]:
    return (coord.data or {}).get("detail") or {}


def _cur_print_params(coord: FlashForgeCoordinator) -> tuple[float, int, int]:
    d = _detail(coord)
    return (
        round(float(d.get("zAxisCompensation") or 0.0), 3),
        int(float(d.get("printSpeedAdjust") or 100)),
        int(float(d.get("coolingFanSpeed") or 0)),
    )


async def _set_extruder_target(c: FlashForgeCoordinator, val: float) -> None:
    c.manual_extruder_target = int(round(val))
    await c.api.async_set_extruder_temp(int(round(val)))
    await c.async_request_refresh()


async def _set_bed_target(c: FlashForgeCoordinator, val: float) -> None:
    c.manual_bed_target = int(round(val))
    await c.api.async_set_bed_temp(int(round(val)))
    await c.async_request_refresh()


async def _set_speed_pct(c: FlashForgeCoordinator, val: float) -> None:
    z_off, _speed, fan = _cur_print_params(c)
    await c.api.async_set_print_params(z_offset=z_off, speed_pct=int(round(val)), cooling_fan_pct=fan)
    await c.async_request_refresh()


async def _set_fan_pct(c: FlashForgeCoordinator, val: float) -> None:
    z_off, speed, _fan = _cur_print_params(c)
    await c.api.async_set_print_params(z_offset=z_off, speed_pct=speed, cooling_fan_pct=int(round(val)))
    await c.async_request_refresh()


async def _set_z_offset(c: FlashForgeCoordinator, val: float) -> None:
    _z_off, speed, fan = _cur_print_params(c)
    await c.api.async_set_print_params(z_offset=round(float(val), 3), speed_pct=speed, cooling_fan_pct=fan)
    await c.async_request_refresh()


@dataclass(frozen=True, kw_only=True)
class FlashForgeNumberDescription(NumberEntityDescription):
    value_fn: Callable[[FlashForgeCoordinator], float | None]
    set_fn: Callable[[FlashForgeCoordinator, float], Awaitable[None]]
    require_online: bool = True
    enabled_fn: Callable[[FlashForgeCoordinator], bool] = lambda _c: True


NUMBERS: tuple[FlashForgeNumberDescription, ...] = (
    FlashForgeNumberDescription(
        key="target_extruder_temp",
        name="Target Extruder Temperature",
        icon="mdi:printer-3d-nozzle-heat",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_min_value=0,
        native_max_value=330,
        native_step=1,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.BOX,
        value_fn=lambda c: round(float(_detail(c).get("rightTargetTemp") or 0.0), 0) if c.printer_online else None,
        set_fn=_set_extruder_target,
    ),
    FlashForgeNumberDescription(
        key="target_bed_temp",
        name="Target Bed Temperature",
        icon="mdi:radiator",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_min_value=0,
        native_max_value=130,
        native_step=1,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.BOX,
        value_fn=lambda c: round(float(_detail(c).get("platTargetTemp") or 0.0), 0) if c.printer_online else None,
        set_fn=_set_bed_target,
    ),
    FlashForgeNumberDescription(
        key="print_speed_pct",
        name="Print Speed Override",
        icon="mdi:speedometer",
        native_min_value=10,
        native_max_value=200,
        native_step=5,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        value_fn=lambda c: float(int(float(_detail(c).get("printSpeedAdjust") or 100))) if c.printer_online else None,
        set_fn=_set_speed_pct,
    ),
    FlashForgeNumberDescription(
        key="cooling_fan_pct",
        name="Part Cooling Fan",
        icon="mdi:fan",
        native_min_value=0,
        native_max_value=100,
        native_step=5,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        value_fn=lambda c: float(int(float(_detail(c).get("coolingFanSpeed") or 0))) if c.printer_online else None,
        set_fn=_set_fan_pct,
    ),
    FlashForgeNumberDescription(
        key="z_offset",
        name="Z-Offset Compensation",
        icon="mdi:arrow-expand-vertical",
        native_min_value=-2.0,
        native_max_value=2.0,
        native_step=0.005,
        native_unit_of_measurement=UnitOfLength.MILLIMETERS,
        mode=NumberMode.BOX,
        value_fn=lambda c: round(float(_detail(c).get("zAxisCompensation") or 0.0), 3) if c.printer_online else None,
        set_fn=_set_z_offset,
    ),
    FlashForgeNumberDescription(
        key="cooldown_temp",
        name="Cooldown Power-Off Threshold",
        icon="mdi:thermometer-chevron-down",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_min_value=30,
        native_max_value=80,
        native_step=1,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.SLIDER,
        require_online=False,
        value_fn=lambda c: round(c.power_manager.cooldown_temp, 0),
        set_fn=lambda c, v: c.power_manager.async_set_cooldown_temp(v),
        enabled_fn=lambda c: c.power_manager.has_smart_plug,
    ),
    FlashForgeNumberDescription(
        key="recording_retention_days",
        name="Print Recording Retention",
        icon="mdi:calendar-clock",
        native_min_value=1,
        native_max_value=60,
        native_step=1,
        native_unit_of_measurement=UnitOfTime.DAYS,
        mode=NumberMode.BOX,
        require_online=False,
        value_fn=lambda c: float(c.recorder_manager.retention_days),
        set_fn=lambda c, v: c.async_update_persistent_state({"recording_retention_days": int(round(v))}),
        enabled_fn=lambda c: c.recorder_manager.enabled,
    ),
    FlashForgeNumberDescription(
        key="purge_mm_per_swap",
        name="IFS Purge Waste per Swap",
        icon="mdi:printer-3d-nozzle-alert-outline",
        native_min_value=0,
        native_max_value=1500,
        native_step=10,
        native_unit_of_measurement=UnitOfLength.MILLIMETERS,
        mode=NumberMode.BOX,
        require_online=False,
        value_fn=lambda c: round(c.purge_mm_per_swap, 0),
        set_fn=lambda c, v: c.async_update_persistent_state({"purge_mm_per_swap": round(float(v), 1)}),
        enabled_fn=lambda c: c.spoolman_enabled and c.capabilities.has_ifs,
    ),
    FlashForgeNumberDescription(
        key="obico_confidence_threshold",
        name="Obico Alert Confidence Threshold",
        icon="mdi:shield-alert-outline",
        native_min_value=10,
        native_max_value=100,
        native_step=5,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        require_online=False,
        value_fn=lambda c: round(c.obico_manager.confidence_threshold, 0),
        set_fn=lambda c, v: c.async_update_persistent_state({"obico_confidence_threshold": float(v)}),
        enabled_fn=lambda c: c.obico_manager.enabled,
    ),
    FlashForgeNumberDescription(
        key="obico_cooldown_min",
        name="Obico Alert Cooldown",
        icon="mdi:timer-sand",
        native_min_value=1,
        native_max_value=60,
        native_step=1,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        mode=NumberMode.SLIDER,
        require_online=False,
        value_fn=lambda c: round(c.obico_manager.cooldown_minutes, 0),
        set_fn=lambda c, v: c.async_update_persistent_state({"obico_cooldown_min": float(v)}),
        enabled_fn=lambda c: c.obico_manager.enabled,
    ),
)


class FlashForgeNumberEntity(CoordinatorEntity[FlashForgeCoordinator], NumberEntity):
    entity_description: FlashForgeNumberDescription
    _attr_has_entity_name = True

    def __init__(
        self, coordinator: FlashForgeCoordinator, description: FlashForgeNumberDescription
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

    @property
    def native_value(self) -> float | None:
        return self.entity_description.value_fn(self.coordinator)

    async def async_set_native_value(self, value: float) -> None:
        await self.entity_description.set_fn(self.coordinator, value)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "ff_entry_id": self.coordinator.entry.entry_id,
            "ff_key": self.entity_description.key,
        }


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: FlashForgeCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            FlashForgeNumberEntity(coordinator, desc)
            for desc in NUMBERS
            if desc.enabled_fn(coordinator)
        ]
    )
