"""Continuous full-print video recording manager with low-CPU ffmpeg stream copy & auto-retention."""

from __future__ import annotations

import asyncio
from datetime import datetime
import logging
from pathlib import Path
import re
import shutil
import time
from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant

from .const import (
    CONF_ENABLE_CAMERA,
    CONF_ENABLE_RECORDING,
    CONF_EXTERNAL_CAMERA_ENTITY,
    CONF_EXTERNAL_STREAM_URL,
    CONF_RECORDING_CAMERA_SOURCE,
    CONF_RECORDING_OUTPUT_DIR,
    CONF_RECORDING_RETENTION_DAYS,
    DEFAULT_RECORDING_OUTPUT_DIR,
    DEFAULT_RECORDING_RETENTION_DAYS,
)

if TYPE_CHECKING:
    from .coordinator import FlashForgeCoordinator

_LOGGER = logging.getLogger(__name__)
_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")


class PrintRecorderManager:
    """Records entire print jobs to MP4 using low-CPU stream copy and prunes old recordings."""

    def __init__(self, hass: HomeAssistant, coordinator: FlashForgeCoordinator) -> None:
        self.hass = hass
        self.coordinator = coordinator
        self._proc: asyncio.subprocess.Process | None = None
        self._monitor_task: asyncio.Task[None] | None = None
        self.is_recording: bool = False
        self.current_recording_path: str | None = None
        self.last_recording_path: str | None = None
        self.recording_count: int = 0

    @property
    def enabled(self) -> bool:
        return bool(
            self.coordinator.get_conf(CONF_ENABLE_CAMERA, False)
            and self.coordinator.get_conf(CONF_ENABLE_RECORDING, False)
        )

    @property
    def armed(self) -> bool:
        """Runtime toggle allowing users to enable/disable recording from the dashboard."""
        return bool(self.coordinator.persistent_state.get("record_prints", True))

    @property
    def output_dir(self) -> Path:
        raw = str(
            self.coordinator.get_conf(
                CONF_RECORDING_OUTPUT_DIR, DEFAULT_RECORDING_OUTPUT_DIR
            )
            or DEFAULT_RECORDING_OUTPUT_DIR
        ).strip()
        return Path(raw)

    @property
    def retention_days(self) -> int:
        stored = self.coordinator.persistent_state.get("recording_retention_days")
        if stored is not None:
            return max(1, int(stored))
        return max(
            1,
            int(
                self.coordinator.get_conf(
                    CONF_RECORDING_RETENTION_DAYS, DEFAULT_RECORDING_RETENTION_DAYS
                )
            ),
        )

    @property
    def camera_source(self) -> str:
        return str(self.coordinator.get_conf(CONF_RECORDING_CAMERA_SOURCE, "external") or "external")

    async def async_setup(self) -> None:
        if not self.enabled:
            return
        await asyncio.to_thread(self.output_dir.mkdir, parents=True, exist_ok=True)
        await self.async_prune_old_recordings()

    async def _async_resolve_stream_url(self) -> str | None:
        src = self.camera_source
        if src == "native":
            return self.coordinator.native_camera_stream_url

        # External camera stream URL or HA camera entity's RTSP stream source
        raw_url = str(self.coordinator.get_conf(CONF_EXTERNAL_STREAM_URL, "") or "").strip()
        if raw_url:
            return raw_url

        cam_ent = str(self.coordinator.get_conf(CONF_EXTERNAL_CAMERA_ENTITY, "") or "").strip()
        if cam_ent:
            try:
                from homeassistant.components.camera import async_get_stream_source  # type: ignore[attr-defined]

                stream_url = await async_get_stream_source(self.hass, cam_ent)
                if stream_url:
                    return str(stream_url)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Could not resolve stream source from %s: %s", cam_ent, err)

        # Fallback to native camera if external unavailable
        return self.coordinator.native_camera_stream_url

    async def async_start_recording(self, job_name: str = "") -> bool:
        """Start continuous MP4 recording of the active print job."""
        if not self.enabled or not self.armed:
            return False
        if self.is_recording and self._proc and self._proc.returncode is None:
            return True
        if not shutil.which("ffmpeg"):
            _LOGGER.warning("ffmpeg not found in PATH; cannot record full print video.")
            return False

        stream_url = await self._async_resolve_stream_url()
        if not stream_url:
            _LOGGER.debug("No camera stream URL available for full-print recording.")
            return False

        await asyncio.to_thread(self.output_dir.mkdir, parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_job = _SAFE_NAME_RE.sub("_", Path(job_name or "print").stem)[:40].strip("_") or "print"
        out_path = self.output_dir / f"{stamp}_{safe_job}.mp4"

        is_rtsp = stream_url.lower().startswith(("rtsp://", "rtsps://"))
        cmd = ["ffmpeg", "-y", "-loglevel", "warning"]
        if is_rtsp:
            cmd.extend(["-rtsp_transport", "tcp"])
        cmd.extend(["-i", stream_url])

        # Use zero-CPU stream copy for RTSP/H264 streams; fallback to ultrafast H264 for MJPEG
        if is_rtsp or ".m3u8" in stream_url.lower():
            cmd.extend(["-c:v", "copy", "-an"])
        else:
            cmd.extend(["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an"])

        cmd.extend(["-movflags", "+frag_keyframe+empty_moov", str(out_path)])

        try:
            self._proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            self.is_recording = True
            self.current_recording_path = str(out_path)
            self._monitor_task = self.hass.async_create_task(self._async_watch_proc(out_path))
            self.coordinator.async_update_listeners()
            _LOGGER.info("Started full-print video recording to %s", out_path)
            return True
        except OSError as err:
            _LOGGER.warning("Failed starting full-print ffmpeg recording: %s", err)
            self.is_recording = False
            self.current_recording_path = None
            return False

    async def _async_watch_proc(self, out_path: Path) -> None:
        proc = self._proc
        if not proc:
            return
        try:
            _, stderr = await proc.communicate()
            if proc.returncode not in (0, 255, -2, -15) and stderr:
                _LOGGER.debug(
                    "Print recording ffmpeg exited (%s): %s",
                    proc.returncode,
                    stderr.decode("utf-8", errors="replace")[-250:],
                )
        except asyncio.CancelledError:
            raise
        finally:
            if self._proc is proc:
                self._proc = None
            self.is_recording = False
            if out_path.is_file() and out_path.stat().st_size > 1024:
                self.last_recording_path = str(out_path)
            self.current_recording_path = None
            await self.async_prune_old_recordings()
            self.coordinator.async_update_listeners()

    async def async_stop_recording(self) -> None:
        """Gracefully finalize the active MP4 recording."""
        proc = self._proc
        if proc and proc.returncode is None:
            try:
                if proc.stdin:
                    proc.stdin.write(b"q\n")
                    await proc.stdin.drain()
                await asyncio.wait_for(proc.wait(), timeout=8.0)
            except (asyncio.TimeoutError, OSError, BrokenPipeError):
                try:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), timeout=4.0)
                except (asyncio.TimeoutError, ProcessLookupError):
                    proc.kill()
        self.is_recording = False
        self.current_recording_path = None
        await self.async_prune_old_recordings()
        self.coordinator.async_update_listeners()

    async def async_prune_old_recordings(self) -> int:
        """Delete recordings older than `retention_days` and update file count."""
        folder = self.output_dir
        cutoff = time.time() - (self.retention_days * 86400.0)

        def _prune() -> tuple[int, int]:
            if not folder.is_dir():
                return 0, 0
            deleted = 0
            remaining = 0
            for mp4 in folder.glob("*.mp4"):
                if not mp4.is_file():
                    continue
                if self.current_recording_path and str(mp4) == self.current_recording_path:
                    remaining += 1
                    continue
                try:
                    if mp4.stat().st_mtime < cutoff:
                        mp4.unlink(missing_ok=True)
                        deleted += 1
                    else:
                        remaining += 1
                except OSError:
                    remaining += 1
            return deleted, remaining

        deleted, remaining = await asyncio.to_thread(_prune)
        self.recording_count = remaining
        if deleted > 0:
            _LOGGER.info(
                "Pruned %s expired FlashForge print recording(s) older than %s day(s).",
                deleted,
                self.retention_days,
            )
        return deleted

    async def async_unload(self) -> None:
        if self._proc and self._proc.returncode is None:
            await self.async_stop_recording()
        if self._monitor_task and not self._monitor_task.done():
            self._monitor_task.cancel()
        self._monitor_task = None
