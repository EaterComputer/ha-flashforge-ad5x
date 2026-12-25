"""Switch platform for FlashForge light, filtration (5M Pro), safe power, recording, filament auto-pause, and Obico."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import FlashForgeCoordinator


class FlashForgeLightSwitch(CoordinatorEntity[FlashForgeCoordinator], SwitchEntity):
    _attr_has_entity_name = True
    _attr_name = "Chamber Light"

    def __init__(self, coordinator: FlashForgeCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_light"
        self._attr_device_info = coordinator.device_info

    @property
    def icon(self) -> str:
        return "mdi:lightbulb-on" if self.is_on else "mdi:lightbulb-outline"

    @property
    def available(self) -> bool:
        return self.coordinator.printer_online

    @property
    def is_on(self) -> bool:
        detail = (self.coordinator.data or {}).get("detail") or {}
        return str(detail.get("lightStatus") or "").lower() == "open"

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.api.async_set_light(True)
        await self.coordinator.async_request_refresh()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.api.async_set_light(False)
        await self.coordinator.async_request_refresh()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"ff_entry_id": self.coordinator.entry.entry_id, "ff_key": "light"}


class FlashForgeFiltrationSwitch(CoordinatorEntity[FlashForgeCoordinator], SwitchEntity):
    """Internal or External Air Filtration fan control (5M Pro / Creator 5 Pro)."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:air-filter"

    def __init__(self, coordinator: FlashForgeCoordinator, mode: str) -> None:
        super().__init__(coordinator)
        self._mode = mode  # "internal" or "external"
        self._key = f"filtration_{mode}"
        self._attr_name = f"Air Filtration ({mode.capitalize()})"
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{self._key}"
        self._attr_device_info = coordinator.device_info

    @property
    def available(self) -> bool:
        return self.coordinator.printer_online

    @property
    def is_on(self) -> bool:
        d = (self.coordinator.data or {}).get("detail") or {}
        field = "internalFanStatus" if self._mode == "internal" else "externalFanStatus"
        return str(d.get(field) or "").lower() == "open"

    async def _apply(self, enable: bool) -> None:
        d = (self.coordinator.data or {}).get("detail") or {}
        cur_int = str(d.get("internalFanStatus") or "").lower() == "open"
        cur_ext = str(d.get("externalFanStatus") or "").lower() == "open"
        if self._mode == "internal":
            await self.coordinator.api.async_set_filtration(enable, False if enable else cur_ext)
        else:
            await self.coordinator.api.async_set_filtration(False if enable else cur_int, enable)
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._apply(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._apply(False)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"ff_entry_id": self.coordinator.entry.entry_id, "ff_key": self._key}


class FlashForgeSafePowerSwitch(CoordinatorEntity[FlashForgeCoordinator], SwitchEntity):
    _attr_has_entity_name = True
    _attr_name = "Safe Printer Power"
    _attr_icon = "mdi:power-plug"

    def __init__(self, coordinator: FlashForgeCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_safe_power"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool:
        return self.coordinator.power_manager.is_plug_on()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.power_manager.async_turn_on()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.power_manager.async_safe_turn_off(force=False)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "ff_entry_id": self.coordinator.entry.entry_id,
            "ff_key": "safe_power",
            "smart_plug_entity": self.coordinator.power_manager.smart_plug_entity,
            "cooldown_threshold_c": self.coordinator.power_manager.cooldown_temp,
            "waiting_for_cooldown": self.coordinator.power_manager.waiting_for_cooldown,
        }


class FlashForgePersistentToggleSwitch(CoordinatorEntity[FlashForgeCoordinator], SwitchEntity):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: FlashForgeCoordinator,
        key: str,
        name: str,
        icon: str,
        state_key: str,
        default: bool = False,
        nested_dict: str | None = None,
    ) -> None:
        super().__init__(coordinator)
        self._key = key
        self._state_key = state_key
        self._default = default
        self._nested_dict = nested_dict
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{key}"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool:
        if self._nested_dict:
            sub = self.coordinator.persistent_state.get(self._nested_dict) or {}
            return bool(sub.get(self._state_key, self._default))
        return bool(self.coordinator.persistent_state.get(self._state_key, self._default))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)

    async def _set(self, val: bool) -> None:
        if self._key == "auto_power_off":
            await self.coordinator.power_manager.async_set_auto_power_off(val)
            return
        if self._nested_dict:
            sub = dict(self.coordinator.persistent_state.get(self._nested_dict) or {})
            sub[self._state_key] = val
            await self.coordinator.async_update_persistent_state({self._nested_dict: sub})
        else:
            await self.coordinator.async_update_persistent_state({self._state_key: val})

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"ff_entry_id": self.coordinator.entry.entry_id, "ff_key": self._key}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: FlashForgeCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[SwitchEntity] = [FlashForgeLightSwitch(coordinator)]

    if coordinator.capabilities.supports_filtration:
        entities.append(FlashForgeFiltrationSwitch(coordinator, "internal"))
        entities.append(FlashForgeFiltrationSwitch(coordinator, "external"))

    if coordinator.power_manager.has_smart_plug:
        entities.append(FlashForgeSafePowerSwitch(coordinator))
        entities.append(
            FlashForgePersistentToggleSwitch(
                coordinator,
                key="auto_power_off",
                name="Auto Power-Off After Print & Cooldown",
                icon="mdi:timer-off-outline",
                state_key="auto_power_off",
                default=False,
            )
        )

    if coordinator.recorder_manager.enabled:
        entities.append(
            FlashForgePersistentToggleSwitch(
                coordinator,
                key="record_prints",
                name="Record Full Prints",
                icon="mdi:record-circle-outline",
                state_key="record_prints",
                default=True,
            )
        )

    if coordinator.spoolman_enabled:
        entities.append(
            FlashForgePersistentToggleSwitch(
                coordinator,
                key="filament_auto_pause",
                name="Auto-Pause on Insufficient Filament",
                icon="mdi:pause-octagon",
                state_key="filament_auto_pause",
                default=False,
            )
        )
        if coordinator.capabilities.has_ifs:
            entities.append(
                FlashForgePersistentToggleSwitch(
                    coordinator,
                    key="snap_printer_colors",
                    name="Snap Spool Colors to AD5X Palette",
                    icon="mdi:palette",
                    state_key="snap_printer_colors",
                    default=True,
                )
            )

    if coordinator.files_enabled:
        entities.extend(
            [
                FlashForgePersistentToggleSwitch(
                    coordinator,
                    key="print_leveling",
                    name="Level Before Print",
                    icon="mdi:format-align-bottom",
                    state_key="leveling",
                    default=True,
                    nested_dict="print_options",
                ),
                FlashForgePersistentToggleSwitch(
                    coordinator,
                    key="print_flow",
                    name="Flow Calibration Before Print",
                    icon="mdi:water-percent",
                    state_key="flow",
                    default=False,
                    nested_dict="print_options",
                ),
                FlashForgePersistentToggleSwitch(
                    coordinator,
                    key="print_inspection",
                    name="First Layer Inspection",
                    icon="mdi:magnify-scan",
                    state_key="inspection",
                    default=False,
                    nested_dict="print_options",
                ),
            ]
        )

    if coordinator.obico_manager.enabled:
        entities.extend(
            [
                FlashForgePersistentToggleSwitch(
                    coordinator,
                    key="obico_notify",
                    name="Notify on Obico Alert",
                    icon="mdi:bell-alert-outline",
                    state_key="obico_notify",
                    default=True,
                ),
                FlashForgePersistentToggleSwitch(
                    coordinator,
                    key="obico_auto_pause",
                    name="Auto-Pause on Obico Alert",
                    icon="mdi:pause-octagon-outline",
                    state_key="obico_auto_pause",
                    default=False,
                ),
            ]
        )

    async_add_entities(entities)
