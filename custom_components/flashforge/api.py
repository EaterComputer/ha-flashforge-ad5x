"""Async local LAN HTTP (:8898), raw TCP G-code (:8899), and OTA firmware client for FlashForge printers."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
from pathlib import Path
from typing import Any
from urllib.parse import quote

import aiohttp

from .const import (
    DEFAULT_HTTP_PORT,
    DEFAULT_TCP_PORT,
    DEFAULT_UPDATE_SERVER_DOWNLOAD_BASE,
    DEFAULT_UPDATE_SERVER_GLOBAL_BASE,
    DEFAULT_UPDATE_SERVER_MODULAR,
    normalize_hex_color,
)

_LOGGER = logging.getLogger(__name__)


class FlashForgeError(Exception):
    """Base exception for FlashForge API errors."""


class FlashForgeConnectionError(FlashForgeError):
    """Raised when the printer is offline or unreachable."""


class FlashForgeAuthError(FlashForgeError):
    """Raised when the printer rejects serialNumber or checkCode."""


class FlashForgeApiClient:
    """Async client communicating with modern FlashForge LAN HTTP (:8898) & TCP (:8899) APIs."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        serial_number: str,
        check_code: str,
        http_port: int = DEFAULT_HTTP_PORT,
        tcp_port: int = DEFAULT_TCP_PORT,
    ) -> None:
        self._session = session
        self.host = host.strip()
        self.serial_number = serial_number.strip()
        self.check_code = check_code.strip()
        self.http_port = http_port
        self.tcp_port = tcp_port

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.http_port}"

    def _auth_body(self) -> dict[str, str]:
        return {
            "serialNumber": self.serial_number,
            "checkCode": self.check_code,
        }

    async def _post_json(
        self,
        path: str,
        payload: dict[str, Any],
        timeout: float = 4.0,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        try:
            async with self._session.post(
                url,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                text = await resp.text()
                if resp.status in (401, 403):
                    raise FlashForgeAuthError(f"HTTP {resp.status}: invalid credentials")
                if resp.status >= 400:
                    raise FlashForgeConnectionError(f"HTTP {resp.status} from {path}: {text[:200]}")
                try:
                    data = json.loads(text) if text.strip() else {}
                except json.JSONDecodeError as err:
                    raise FlashForgeError(f"Invalid JSON from {path}: {text[:120]}") from err
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            raise FlashForgeConnectionError(f"Unable to reach {url}: {err}") from err

        if isinstance(data, dict):
            code = data.get("code")
            msg = str(data.get("message") or "")
            if code not in (None, 0, "0"):
                lowered = msg.lower()
                if any(k in lowered for k in ("checkcode", "serial", "auth", "permission", "sign")):
                    raise FlashForgeAuthError(f"Printer rejected credentials (code={code}): {msg}")
                raise FlashForgeError(f"Printer returned error code={code}: {msg}")
        return data

    async def async_get_detail(self, timeout: float = 2.5) -> dict[str, Any]:
        """Poll `/detail` and return the inner `detail` telemetry dict."""
        data = await self._post_json("/detail", self._auth_body(), timeout=timeout)
        detail = data.get("detail")
        if not isinstance(detail, dict):
            raise FlashForgeError("Missing 'detail' object in /detail response")
        return detail

    async def async_get_gcode_list(self, timeout: float = 5.0) -> dict[str, Any]:
        """Fetch stored `.gcode` / `.3mf` files and multi-tool metadata from `/gcodeList`."""
        data = await self._post_json("/gcodeList", self._auth_body(), timeout=timeout)
        return {
            "files": data.get("gcodeList") or [],
            "details": data.get("gcodeListDetail") or [],
        }

    async def async_get_gcode_thumb(self, filename: str, timeout: float = 6.0) -> bytes | None:
        """Fetch base64-encoded PNG/BMP thumbnail for a stored file via `/gcodeThumb`."""
        if not filename:
            return None
        try:
            data = await self._post_json(
                "/gcodeThumb",
                {**self._auth_body(), "fileName": filename},
                timeout=timeout,
            )
            raw_b64 = data.get("imageData")
            if isinstance(raw_b64, str) and raw_b64.strip():
                return base64.b64decode(raw_b64.strip())
        except (FlashForgeError, ValueError):
            pass
        return None

    async def async_get_active_thumb(self, timeout: float = 5.0) -> bytes | None:
        """Fetch raw binary thumbnail for the currently active print via `/getThum`."""
        url = f"{self.base_url}/getThum"
        try:
            async with self._session.post(
                url,
                json=self._auth_body(),
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                if resp.status == 200:
                    body = await resp.read()
                    if len(body) > 64:
                        return body
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            pass
        return None

    async def async_send_control(
        self, cmd: str, args: dict[str, Any] | None = None, timeout: float = 6.0
    ) -> dict[str, Any]:
        cmd_payload: dict[str, Any] = {"cmd": cmd}
        if args is not None:
            cmd_payload["args"] = args
        payload = {**self._auth_body(), "payload": cmd_payload}
        return await self._post_json("/control", payload, timeout=timeout)

    async def async_set_light(self, enabled: bool) -> dict[str, Any]:
        return await self.async_send_control(
            "lightControl_cmd", {"status": "open" if enabled else "close"}
        )

    async def async_set_filtration(
        self, internal_open: bool, external_open: bool
    ) -> dict[str, Any]:
        """Control internal/external air filtration fans on 5M Pro / Creator 5 Pro."""
        return await self.async_send_control(
            "circulateCtl_cmd",
            {
                "internal": "open" if internal_open else "close",
                "external": "open" if external_open else "close",
            },
        )

    async def async_job_control(self, action: str) -> dict[str, Any]:
        return await self.async_send_control("jobCtl_cmd", {"jobID": "", "action": action})

    async def async_clear_platform(self) -> dict[str, Any]:
        return await self.async_send_control("stateCtrl_cmd", {"action": "setClearPlatform"})

    async def async_home(self) -> dict[str, Any]:
        return await self.async_send_control("homingCtrl_cmd", None)

    async def async_move(self, axis: str, delta: float) -> dict[str, Any]:
        return await self.async_send_control(
            "moveCtrl_cmd", {"axis": axis.lower(), "delta": float(delta)}
        )

    async def async_calibrate(
        self, leveling: bool = True, vibration: bool = False
    ) -> dict[str, Any]:
        return await self.async_send_control(
            "calibration_cmd",
            {
                "levelingDetection": bool(leveling),
                "vibrationCompensation": bool(vibration),
            },
        )

    async def async_set_bed_temp(self, temperature: int) -> dict[str, Any]:
        return await self.async_send_control(
            "temperatureCtl_cmd", {"platform": max(0, min(130, int(temperature)))}
        )

    async def async_set_extruder_temp(self, temperature: int) -> dict[str, Any]:
        return await self.async_send_control(
            "temperatureCtl_cmd", {"rightNozzle": max(0, min(330, int(temperature)))}
        )

    async def async_set_print_params(
        self,
        z_offset: float,
        speed_pct: int,
        cooling_fan_pct: int,
        chamber_fan_pct: int = 0,
    ) -> dict[str, Any]:
        return await self.async_send_control(
            "printerCtl_cmd",
            {
                "zAxisCompensation": round(float(z_offset), 3),
                "speed": int(speed_pct),
                "coolingFan": int(cooling_fan_pct),
                "chamberFan": int(chamber_fan_pct),
                "coolingLeftFan": 0,
            },
        )

    async def async_rename_printer(self, new_name: str) -> dict[str, Any]:
        return await self.async_send_control("reName_cmd", {"name": new_name.strip()})

    async def async_configure_ifs_slot(
        self, slot: int, material: str, hex_color: str
    ) -> dict[str, Any]:
        return await self.async_send_control(
            "msConfig_cmd",
            {
                "slot": int(slot),
                "mt": material.strip() or "PLA",
                "rgb": normalize_hex_color(hex_color),
            },
        )

    async def async_ifs_load_unload(
        self, slot: int, unload: bool = False
    ) -> dict[str, Any]:
        return await self.async_send_control(
            "ms_cmd",
            {"slot": int(slot), "action": 1 if unload else 0},
        )

    async def async_start_print(
        self,
        filename: str,
        material_mappings: list[dict[str, Any]] | None = None,
        leveling_before_print: bool = False,
        flow_calibration: bool = False,
        first_layer_inspection: bool = False,
        use_matl_station: bool = True,
        timelapse_video: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            **self._auth_body(),
            "fileName": filename,
            "levelingBeforePrint": bool(leveling_before_print),
            "flowCalibration": bool(flow_calibration),
            "firstLayerInspection": bool(first_layer_inspection),
            "timeLapseVideo": bool(timelapse_video),
        }
        if use_matl_station and material_mappings:
            payload["useMatlStation"] = True
            payload["gcodeToolCnt"] = max(1, len(material_mappings))
            payload["materialMappings"] = material_mappings
        else:
            payload["useMatlStation"] = False
        return await self._post_json("/printGcode", payload, timeout=12.0)

    async def async_upload_gcode(
        self,
        file_path: Path,
        material_mappings: list[dict[str, Any]] | None = None,
        print_now: bool = False,
        leveling_before_print: bool = False,
        flow_calibration: bool = False,
        first_layer_inspection: bool = False,
        use_matl_station: bool = True,
    ) -> dict[str, Any]:
        if not file_path.is_file():
            raise FlashForgeError(f"File not found: {file_path}")
        file_bytes = await asyncio.to_thread(file_path.read_bytes)
        return await self.async_upload_gcode_bytes(
            filename=file_path.name,
            file_bytes=file_bytes,
            material_mappings=material_mappings,
            print_now=print_now,
            leveling_before_print=leveling_before_print,
            flow_calibration=flow_calibration,
            first_layer_inspection=first_layer_inspection,
            use_matl_station=use_matl_station,
        )

    async def async_upload_gcode_bytes(
        self,
        filename: str,
        file_bytes: bytes,
        material_mappings: list[dict[str, Any]] | None = None,
        print_now: bool = False,
        leveling_before_print: bool = False,
        flow_calibration: bool = False,
        first_layer_inspection: bool = False,
        use_matl_station: bool = True,
    ) -> dict[str, Any]:
        headers: dict[str, str] = {
            "Expect": "",
            "serialNumber": self.serial_number,
            "checkCode": self.check_code,
            "fileSize": str(len(file_bytes)),
            "printNow": "true" if print_now else "false",
            "levelingBeforePrint": "true" if leveling_before_print else "false",
            "flowCalibration": "true" if flow_calibration else "false",
            "firstLayerInspection": "true" if first_layer_inspection else "false",
            "timeLapseVideo": "false",
            "useMatlStation": "true" if (use_matl_station and material_mappings) else "false",
        }
        if use_matl_station and material_mappings:
            mapping_b64 = base64.b64encode(
                json.dumps(material_mappings).encode("utf-8")
            ).decode("ascii")
            headers["gcodeToolCnt"] = str(max(1, len(material_mappings)))
            headers["materialMappings"] = mapping_b64

        form = aiohttp.FormData()
        form.add_field(
            "gcodeFile",
            file_bytes,
            filename=filename,
            content_type="application/octet-stream",
        )

        url = f"{self.base_url}/uploadGcode"
        try:
            async with self._session.post(
                url,
                data=form,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=120.0),
            ) as resp:
                text = await resp.text()
                if resp.status >= 400:
                    raise FlashForgeConnectionError(f"Upload failed (HTTP {resp.status}): {text[:200]}")
                try:
                    return json.loads(text) if text.strip() else {"code": 0}
                except json.JSONDecodeError:
                    return {"raw": text}
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            raise FlashForgeConnectionError(f"Upload failed: {err}") from err

    async def async_send_raw_gcode(self, command: str, timeout: float = 4.0) -> str:
        """Send a raw G-code/M-code command over TCP port 8899 and return response."""
        clean = command.strip()
        if not clean:
            return ""
        if not clean.startswith("~"):
            clean = f"~{clean}"

        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.tcp_port),
                timeout=timeout,
            )
        except (asyncio.TimeoutError, OSError) as err:
            raise FlashForgeConnectionError(f"TCP {self.host}:{self.tcp_port} unreachable: {err}") from err

        try:
            writer.write(f"{clean}\r\n".encode("utf-8"))
            await asyncio.wait_for(writer.drain(), timeout=timeout)
            chunks: list[bytes] = []
            while True:
                try:
                    chunk = await asyncio.wait_for(reader.read(4096), timeout=0.6)
                except asyncio.TimeoutError:
                    break
                if not chunk:
                    break
                chunks.append(chunk)
                if b"ok" in chunk.lower():
                    break
            return b"".join(chunks).decode("utf-8", errors="replace").strip()
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    async def async_check_firmware_updates(
        self,
        current_software: str,
        ota_pid: str = "0026",
        ota_printer_name: str = "AD5X",
        current_control: str = "1.1.1",
        current_kernel: str = "1.1.4",
        current_library: str = "2.0.1",
    ) -> dict[str, Any]:
        """Query FlashForge OTA servers for modular or global firmware updates."""
        result: dict[str, Any] = {
            "up_to_date": True,
            "packages": {},
            "release_notes": "",
        }
        payload = {
            "ControlVersion": {"Version": current_control.strip()},
            "KernelVersion": {"Version": current_kernel.strip()},
            "LibraryVersion": {"Version": current_library.strip()},
            "SoftwareVersion": {"Version": current_software.strip()},
            "PID": ota_pid,
            "VID": "2B71",
        }
        try:
            async with self._session.post(
                DEFAULT_UPDATE_SERVER_MODULAR,
                json=payload,
                headers={"Content-Type": "application/json", "Cookie": "SessionID=666"},
                ssl=False,
                timeout=aiohttp.ClientTimeout(total=10.0),
            ) as resp:
                if resp.status == 200:
                    repo = await resp.json(content_type=None)
                    if isinstance(repo, dict):
                        notes: list[str] = []
                        for key, label in (
                            ("SoftwarePackage", "Software"),
                            ("ControlPackage", "Control"),
                            ("KernelPackage", "Kernel"),
                            ("LibraryPackage", "Library"),
                        ):
                            pkg = repo.get(key)
                            if isinstance(pkg, dict) and pkg.get("Version"):
                                ver = str(pkg["Version"])
                                url = str(pkg.get("URL", ""))
                                desc = str(pkg.get("DescriptionEN") or pkg.get("Description") or "")
                                result["packages"][label.lower()] = {
                                    "name": label,
                                    "version": ver,
                                    "url": url,
                                    "filename": url.rsplit("/", 1)[-1] if url else "",
                                    "description": desc,
                                }
                                if desc:
                                    notes.append(f"{label} v{ver}: {desc}")
                        if result["packages"]:
                            result["up_to_date"] = False
                            result["release_notes"] = "\n\n".join(notes)
                            return result
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            _LOGGER.debug("Modular firmware check skipped/failed: %s", err)

        try:
            q_name = quote(ota_printer_name)
            global_url = f"{DEFAULT_UPDATE_SERVER_GLOBAL_BASE}?printerName={q_name}&version={quote(current_software.strip())}"
            async with self._session.get(
                global_url, ssl=False, timeout=aiohttp.ClientTimeout(total=10.0)
            ) as resp:
                if resp.status == 200:
                    global_res = await resp.json(content_type=None)
                    items = (
                        global_res.get("data", {}).get("list", [])
                        if isinstance(global_res, dict) and global_res.get("code") == 0
                        else []
                    )
                    if items:
                        first_item = items[0]
                        new_ver = str(first_item.get("version", "")).strip()
                        details = first_item.get("detail") or []
                        en_details = [
                            d for d in details if isinstance(d, dict) and d.get("language") == "en"
                        ]
                        changelog = (
                            en_details[0].get("changelist", "")
                            if en_details
                            else (details[0].get("changelist", "") if details else "")
                        )
                        dl_file_url = ""
                        if new_ver:
                            dl_url = f"{DEFAULT_UPDATE_SERVER_DOWNLOAD_BASE}?printerName={q_name}&version={quote(new_ver)}"
                            async with self._session.get(
                                dl_url, ssl=False, timeout=aiohttp.ClientTimeout(total=10.0)
                            ) as dl_resp:
                                if dl_resp.status == 200:
                                    dl_json = await dl_resp.json(content_type=None)
                                    dl_list = (
                                        dl_json.get("data", {}).get("list", [])
                                        if isinstance(dl_json, dict) and dl_json.get("code") == 0
                                        else []
                                    )
                                    if dl_list:
                                        dl_file_url = str(dl_list[0].get("url", ""))
                        if new_ver and new_ver != current_software.strip():
                            result["up_to_date"] = False
                            result["packages"]["software"] = {
                                "name": "Software",
                                "version": new_ver,
                                "url": dl_file_url,
                                "filename": dl_file_url.rsplit("/", 1)[-1]
                                if dl_file_url
                                else f"{ota_printer_name.replace(' ', '_')}_{new_ver}.tgz",
                                "description": changelog,
                            }
                            result["release_notes"] = changelog
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as err:
            _LOGGER.debug("Global firmware check failed: %s", err)

        return result

    async def async_download_firmware(self, url: str, dest_path: Path) -> Path:
        await asyncio.to_thread(dest_path.parent.mkdir, parents=True, exist_ok=True)
        async with self._session.get(
            url,
            headers={"Cookie": "SessionID=666"},
            ssl=False,
            timeout=aiohttp.ClientTimeout(total=300.0),
        ) as resp:
            if resp.status >= 400:
                raise FlashForgeConnectionError(f"Download HTTP {resp.status} for {url}")
            data = await resp.read()
            await asyncio.to_thread(dest_path.write_bytes, data)
        return dest_path
