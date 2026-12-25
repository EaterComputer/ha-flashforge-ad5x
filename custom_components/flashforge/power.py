"""Smart plug power management, cooldown scheduling, and ONVIF camera auto-reload on power-on."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Callable

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from .const import (
    CONF_AUTO_POWER_OFF_AFTER_PRINT,
    CONF_COOLDOWN_TEMP,
    CONF_EXTERNAL_CAMERA_ENTITY,
    CONF_EXTERNAL_CAMERA_REMOTE_ENTITY,
    CONF_IDLE_POWER_OFF_ENABLED,
    CONF_IDLE_POWER_OFF_MINUTES,
    CONF_NOTIFY_AUTO_POWER_OFF,
    CONF_RELOAD_CAMERA_DELAY_SEC,
    CONF_RELOAD_CAMERA_ON_POWER,
    CONF_SMART_PLUG_ENTITY,
    DEFAULT_COOLDOWN_TEMP,
    DEFAULT_IDLE_POWER_OFF_MINUTES,
    DEFAULT_RELOAD_CAMERA_DELAY_SEC,
)

if TYPE_CHECKING:
    from .coordinator import FlashForgeCoordinator

_LOGGER = logging.getLogger(__name__)


class SmartPlugPowerManager:
    """Manages optional smart plug interlocks, scheduled cooldown power-off, and camera reload."""

    def __init__(self, hass: HomeAssistant, coordinator: FlashForgeCoordinator) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self._unsub_state: Callable[[], None] | None = None
        self._unsub_boot_polls: list[Callable[[], None]] = []
        self._unsub_cam_reload: Callable[[], None] | None = None
        self._cooldown_task: asyncio.Task[None] | None = None
        self.waiting_for_cooldown: bool = False
        self._idle_since_monotonic: float | None = None
        self._idle_poweroff_triggered: bool = False

    @property
    def smart_plug_entity(self) -> str | None:
        val = self.coordinator.get_conf(CONF_SMART_PLUG_ENTITY)
        return str(val).strip() if val else None

    @property
    def has_smart_plug(self) -> bool:
        return bool(self.smart_plug_entity)

    @property
    def cooldown_temp(self) -> float:
        stored = self.coordinator.persistent_state.get("cooldown_temp")
        if stored is not None:
            return float(stored)
        return float(self.coordinator.get_conf(CONF_COOLDOWN_TEMP, DEFAULT_COOLDOWN_TEMP))

    @property
    def auto_power_off_enabled(self) -> bool:
        if "auto_power_off" in self.coordinator.persistent_state:
            return bool(self.coordinator.persistent_state["auto_power_off"])
        return bool(self.coordinator.get_conf(CONF_AUTO_POWER_OFF_AFTER_PRINT, False))

    @property
    def idle_power_off_enabled(self) -> bool:
        return bool(self.coordinator.get_conf(CONF_IDLE_POWER_OFF_ENABLED, False))

    @property
    def idle_power_off_minutes(self) -> int:
        return max(
            1,
            int(
                self.coordinator.get_conf(
                    CONF_IDLE_POWER_OFF_MINUTES, DEFAULT_IDLE_POWER_OFF_MINUTES
                )
            ),
        )

    @property
    def reload_camera_on_power(self) -> bool:
        return bool(self.coordinator.get_conf(CONF_RELOAD_CAMERA_ON_POWER, False))

    @property
    def reload_camera_delay_sec(self) -> int:
        return max(
            5,
            int(
                self.coordinator.get_conf(
                    CONF_RELOAD_CAMERA_DELAY_SEC, DEFAULT_RELOAD_CAMERA_DELAY_SEC
                )
            ),
        )

    def is_plug_off(self) -> bool:
        entity_id = self.smart_plug_entity
        if not entity_id:
            return False
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return False
        return state.state == STATE_OFF

    def is_plug_on(self) -> bool:
        entity_id = self.smart_plug_entity
        if not entity_id:
            return True
        state = self.hass.states.get(entity_id)
        return state is not None and state.state == STATE_ON

    async def async_setup(self) -> None:
        self.async_unload()
        entity_id = self.smart_plug_entity
        if not entity_id:
            return

        @callback
        def _handle_plug_change(event: Event) -> None:
            new_state = event.data.get("new_state")
            old_state = event.data.get("old_state")
            if new_state is None:
                return
            old_val = old_state.state if old_state else None
            new_val = new_state.state
            if old_val == new_val:
                return

            if new_val == STATE_OFF:
                self._cancel_boot_polls()
                self._cancel_camera_reload()
                self._cancel_cooldown_task()
                self.hass.async_create_task(
                    self.coordinator.async_on_plug_power_changed(False)
                )
            elif new_val == STATE_ON:
                self.hass.async_create_task(
                    self.coordinator.async_on_plug_power_changed(True)
                )
                self._schedule_boot_polls()
                self.schedule_camera_integration_reload()

        self._unsub_state = async_track_state_change_event(
            self.hass, [entity_id], _handle_plug_change
        )

    def schedule_camera_integration_reload(self) -> None:
        """Schedule reloading the external camera integration (e.g. ONVIF) after printer power-on."""
        if not self.reload_camera_on_power:
            return
        cam_entities = [
            str(self.coordinator.get_conf(k, "") or "").strip()
            for k in (CONF_EXTERNAL_CAMERA_ENTITY, CONF_EXTERNAL_CAMERA_REMOTE_ENTITY)
        ]
        cam_entities = [e for e in cam_entities if e]
        if not cam_entities:
            return

        self._cancel_camera_reload()
        delay = float(self.reload_camera_delay_sec)

        @callback
        def _trigger_reload(_now: object) -> None:
            self._unsub_cam_reload = None
            self.hass.async_create_task(self._async_reload_camera_entries(cam_entities))

        _LOGGER.debug(
            "Scheduled camera integration reload for %s in %.0fs after printer power-on.",
            cam_entities,
            delay,
        )
        self._unsub_cam_reload = async_call_later(self.hass, delay, _trigger_reload)

    async def _async_reload_camera_entries(self, camera_entities: list[str]) -> None:
        """Reload unique ConfigEntries owning the configured external camera entities."""
        try:
            ent_reg = er.async_get(self.hass)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Entity registry unavailable for camera reload: %s", err)
            return

        entry_ids: set[str] = set()
        for eid in camera_entities:
            ent = ent_reg.async_get(eid)
            if ent and ent.config_entry_id:
                entry_ids.add(ent.config_entry_id)

        for cid in entry_ids:
            try:
                _LOGGER.info(
                    "Reloading external camera integration config entry %s after printer power-on.",
                    cid,
                )
                await self.hass.config_entries.async_reload(cid)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Failed reloading camera config entry %s: %s", cid, err)

    def _cancel_camera_reload(self) -> None:
        if self._unsub_cam_reload:
            self._unsub_cam_reload()
            self._unsub_cam_reload = None

    def _schedule_boot_polls(self) -> None:
        self._cancel_boot_polls()
        for delay in (4.0, 12.0, 25.0, 40.0):

            @callback
            def _wake(_now: object) -> None:
                self.hass.async_create_task(self.coordinator.async_request_refresh())

            self._unsub_boot_polls.append(async_call_later(self.hass, delay, _wake))

    def _cancel_boot_polls(self) -> None:
        while self._unsub_boot_polls:
            unsub = self._unsub_boot_polls.pop()
            unsub()

    def _cancel_cooldown_task(self) -> None:
        if self._cooldown_task and not self._cooldown_task.done():
            self._cooldown_task.cancel()
        self._cooldown_task = None
        self.waiting_for_cooldown = False

    async def async_set_auto_power_off(self, enabled: bool) -> None:
        if not enabled:
            self._cancel_cooldown_task()
        await self.coordinator.async_update_persistent_state({"auto_power_off": bool(enabled)})

    async def async_set_cooldown_temp(self, temp: float) -> None:
        await self.coordinator.async_update_persistent_state(
            {"cooldown_temp": round(float(temp), 1)}
        )

    async def async_turn_on(self) -> None:
        entity_id = self.smart_plug_entity
        if not entity_id:
            raise HomeAssistantError("No smart plug switch is configured for this printer.")
        await self.hass.services.async_call(
            "switch", "turn_on", {"entity_id": entity_id}, blocking=True
        )

    async def async_safe_turn_off(self, force: bool = False) -> None:
        entity_id = self.smart_plug_entity
        if not entity_id:
            raise HomeAssistantError("No smart plug switch is configured for this printer.")

        if not force and self.coordinator.printer_online:
            if self.coordinator.is_printing or self.coordinator.printer_status in ("paused", "pausing"):
                raise HomeAssistantError(
                    "Refusing to cut power while a print job is active or paused. Cancel the print first."
                )
            nozzle_temp = self.coordinator.extruder_temp
            threshold = self.cooldown_temp
            if nozzle_temp >= threshold:
                raise HomeAssistantError(
                    f"Nozzle is still hot ({nozzle_temp:.1f}°C >= {threshold:.0f}°C). "
                    "Use 'Schedule Power-Off When Cooled' or wait for cooldown."
                )

        self._cancel_cooldown_task()
        await self.hass.services.async_call(
            "switch", "turn_off", {"entity_id": entity_id}, blocking=True
        )

    async def async_schedule_cooldown_power_off(self) -> str:
        """One-tap button action: turn off immediately once cooled (or after active print + cooldown)."""
        if not self.has_smart_plug:
            raise HomeAssistantError("No smart plug switch is configured for this printer.")
        if self.is_plug_off():
            return "already_off"

        # If currently printing, arm Auto Power-Off so it waits for print completion + cooldown
        if self.coordinator.is_printing or self.coordinator.printer_status in ("paused", "pausing"):
            await self.async_set_auto_power_off(True)
            _LOGGER.info("Scheduled power-off after active print finishes and cools down.")
            return "armed_after_print"

        # If idle/completed, immediately start cooldown watcher (turns off as soon as nozzle < threshold)
        self._cancel_cooldown_task()
        self.waiting_for_cooldown = True
        self.coordinator.async_update_listeners()
        self._cooldown_task = self.hass.async_create_task(
            self._async_cooldown_and_shutdown(one_shot=True)
        )
        return "waiting_for_cooldown"

    def on_print_completed(self) -> None:
        if not self.has_smart_plug or not self.auto_power_off_enabled:
            return
        self._cancel_cooldown_task()
        self.waiting_for_cooldown = True
        self.coordinator.async_update_listeners()
        self._cooldown_task = self.hass.async_create_task(
            self._async_cooldown_and_shutdown(one_shot=False)
        )

    def on_print_started(self) -> None:
        self._idle_since_monotonic = None
        self._idle_poweroff_triggered = False
        if self.waiting_for_cooldown:
            self._cancel_cooldown_task()
            self.coordinator.async_update_listeners()

    def on_telemetry_update(self, status: str) -> None:
        """Track continuous idle duration and safely power off when idle timeout + cooldown are met."""
        if not self.has_smart_plug or not self.idle_power_off_enabled:
            self._idle_since_monotonic = None
            return

        if status not in ("ready", "completed", "cancel", "cancelled"):
            self._idle_since_monotonic = None
            self._idle_poweroff_triggered = False
            return

        if self.waiting_for_cooldown or self._idle_poweroff_triggered:
            return

        now = time.monotonic()
        if self._idle_since_monotonic is None:
            self._idle_since_monotonic = now
            return

        idle_sec = self.idle_power_off_minutes * 60.0
        if (now - self._idle_since_monotonic) >= idle_sec:
            if self.coordinator.extruder_temp < self.cooldown_temp:
                self._idle_poweroff_triggered = True
                self.hass.async_create_task(self._async_execute_idle_power_off())

    async def _async_execute_idle_power_off(self) -> None:
        try:
            temp = self.coordinator.extruder_temp
            await self.async_safe_turn_off(force=False)
            await self.coordinator.async_notify_event(
                CONF_NOTIFY_AUTO_POWER_OFF,
                title=f"🔌 {self.coordinator.printer_name} Idle Auto Power-Off",
                message=(
                    f"Printer was idle for {self.idle_power_off_minutes} min "
                    f"(nozzle {temp:.1f}°C < {self.cooldown_temp:.0f}°C) and has been powered off."
                ),
                tag=f"flashforge_power_off_{self.coordinator.entry.entry_id}",
            )
        except Exception as err:  # noqa: BLE001
            self._idle_poweroff_triggered = False
            _LOGGER.warning("Idle auto power-off skipped/failed: %s", err)

    async def _async_cooldown_and_shutdown(self, one_shot: bool = False) -> None:
        """Wait for extruder temperature < cooldown_temp for 60s (or 15s for already-cool one-shot), then power off."""
        _LOGGER.info(
            "Cooldown shutdown active for %s; waiting for nozzle < %.1f°C",
            self.coordinator.printer_name,
            self.cooldown_temp,
        )
        below_since: float | None = None
        hold_sec = 15.0 if (one_shot and self.coordinator.extruder_temp < self.cooldown_temp) else 60.0
        loop = asyncio.get_running_loop()
        try:
            while self.has_smart_plug and (one_shot or self.auto_power_off_enabled):
                if self.coordinator.is_printing:
                    _LOGGER.info("New print started; aborting scheduled cooldown power-off.")
                    return
                if not self.coordinator.printer_online:
                    return

                temp = self.coordinator.extruder_temp
                if temp < self.cooldown_temp:
                    if below_since is None:
                        below_since = loop.time()
                    elif (loop.time() - below_since) >= hold_sec:
                        _LOGGER.info(
                            "Nozzle cooled to %.1f°C (< %.1f°C); powering off smart plug.",
                            temp,
                            self.cooldown_temp,
                        )
                        await self.async_safe_turn_off(force=False)
                        await self.coordinator.async_notify_event(
                            CONF_NOTIFY_AUTO_POWER_OFF,
                            title=f"🔌 {self.coordinator.printer_name} Powered Off Safely",
                            message=(
                                f"Nozzle cooled to {temp:.1f}°C (< {self.cooldown_temp:.0f}°C). "
                                "Printer smart plug has been turned off."
                            ),
                            tag=f"flashforge_power_off_{self.coordinator.entry.entry_id}",
                        )
                        return
                else:
                    below_since = None
                    hold_sec = 60.0
                await asyncio.sleep(5)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Cooldown power-off task error: %s", err)
        finally:
            self.waiting_for_cooldown = False
            self.coordinator.async_update_listeners()

    def async_unload(self) -> None:
        if self._unsub_state:
            self._unsub_state()
            self._unsub_state = None
        self._cancel_boot_polls()
        self._cancel_camera_reload()
        self._cancel_cooldown_task()
