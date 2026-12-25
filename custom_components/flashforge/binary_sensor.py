"""Binary sensor platform for FlashForge connectivity, IFS slots, recording state, and insufficient filament."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import FlashForgeCoordinator


class FlashForgeOnlineBinarySensor(CoordinatorEntity[FlashForgeCoordinator], BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Connectivity"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator: FlashForgeCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_online"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool:
        return self.coordinator.printer_online

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"ff_entry_id": self.coordinator.entry.entry_id, "ff_key": "online"}


class FlashForgeInsufficientFilamentBinarySensor(
    CoordinatorEntity[FlashForgeCoordinator], BinarySensorEntity
):
    """Problem sensor turning ON when the active job needs more filament than loaded (+ matching backup spools)."""

    _attr_has_entity_name = True
    _attr_name = "Insufficient Filament Warning"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:spool"

    def __init__(self, coordinator: FlashForgeCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_insufficient_filament"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool:
        return not bool(self.coordinator.last_filament_check.get("sufficient", True))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "ff_entry_id": self.coordinator.entry.entry_id,
            "ff_key": "insufficient_filament",
            **self.coordinator.last_filament_check,
        }


class FlashForgeRecordingBinarySensor(
    CoordinatorEntity[FlashForgeCoordinator], BinarySensorEntity
):
    _attr_has_entity_name = True
    _attr_name = "Full-Print Recording Active"
    _attr_icon = "mdi:video-outline"

    def __init__(self, coordinator: FlashForgeCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_recording_active"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool:
        return self.coordinator.recorder_manager.is_recording

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "ff_entry_id": self.coordinator.entry.entry_id,
            "ff_key": "recording_active",
            "current_path": self.coordinator.recorder_manager.current_recording_path,
        }


class FlashForgeSlotFilamentBinarySensor(
    CoordinatorEntity[FlashForgeCoordinator], BinarySensorEntity
):
    _attr_has_entity_name = True
    _attr_icon = "mdi:check-circle-outline"

    def __init__(self, coordinator: FlashForgeCoordinator, slot_id: int) -> None:
        super().__init__(coordinator)
        self.slot_id = slot_id
        self._attr_name = f"IFS Slot {slot_id} Filament Detected"
        self._attr_unique_id = f"{coordinator.entry.entry_id}_slot_{slot_id}_has_filament"
        self._attr_device_info = coordinator.device_info

    @property
    def is_on(self) -> bool:
        detail = (self.coordinator.data or {}).get("detail") or {}
        matl = detail.get("matlStationInfo") or {}
        for item in matl.get("slotInfos") or []:
            if isinstance(item, dict) and int(item.get("slotId") or 0) == self.slot_id:
                return bool(item.get("hasFilament", False))
        return False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "ff_entry_id": self.coordinator.entry.entry_id,
            "ff_key": f"slot_{self.slot_id}_has_filament",
            "slot": self.slot_id,
        }


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: FlashForgeCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[BinarySensorEntity] = [FlashForgeOnlineBinarySensor(coordinator)]

    if coordinator.spoolman_enabled and coordinator.insufficient_filament_check_enabled:
        entities.append(FlashForgeInsufficientFilamentBinarySensor(coordinator))
    if coordinator.recorder_manager.enabled:
        entities.append(FlashForgeRecordingBinarySensor(coordinator))
    if coordinator.capabilities.has_ifs:
        for slot_id in coordinator.slot_ids:
            entities.append(FlashForgeSlotFilamentBinarySensor(coordinator, slot_id))

    async_add_entities(entities)
