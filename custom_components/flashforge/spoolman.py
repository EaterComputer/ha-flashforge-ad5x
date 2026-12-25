"""Async Spoolman v1 & 3D Print Log filament management client (with Basic Auth & native tags)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any
from urllib.parse import unquote, urlsplit, urlunsplit

import aiohttp

from .const import PROVIDER_3DPRINTLOG, PROVIDER_SPOOLMAN, normalize_hex_color

_LOGGER = logging.getLogger(__name__)

_QR_SPOOLMAN_RE = re.compile(r"spoolman:s-(\d+)", re.IGNORECASE)
_URL_SPOOLMAN_RE = re.compile(r"/spool/(?:show/)?(\d+)", re.IGNORECASE)
_HEX_UID_RE = re.compile(r"^[0-9a-fA-F:\-\s]+$")


def parse_spoolman_qr(raw_value: str) -> int | None:
    """Extract a Spool ID from `WEB+SPOOLMAN:S-{id}`, URLs, JSON, or plain digits."""
    if not raw_value:
        return None
    val = raw_value.strip()
    if val.isdigit():
        return int(val)
    match = _QR_SPOOLMAN_RE.search(val)
    if match:
        return int(match.group(1))
    match = _URL_SPOOLMAN_RE.search(val)
    if match:
        return int(match.group(1))
    if val.startswith("{"):
        try:
            parsed = json.loads(val)
            for key in ("id", "spool_id", "spoolId"):
                if key in parsed and str(parsed[key]).isdigit():
                    return int(parsed[key])
        except ValueError:
            pass
    return None


def normalize_tag_uid(uid: str) -> str:
    """Normalize hex/UUID NFC tags to uppercase hex while preserving alphanumeric IDs."""
    if not uid:
        return ""
    stripped = uid.strip()
    if _HEX_UID_RE.match(stripped):
        cleaned = re.sub(r"[^0-9a-fA-F]", "", stripped)
        if cleaned:
            return cleaned.upper()
    return stripped


def format_spool_summary(spool: dict[str, Any]) -> dict[str, Any]:
    """Convert a raw Spoolman / 3D Print Log `/api/v1/spool` object into a clean summary dict."""
    filament = spool.get("filament") or {}
    vendor_obj = filament.get("vendor") or {}
    vendor = vendor_obj.get("name") or filament.get("vendor_name") or "Generic"
    material = filament.get("material") or "PLA"
    name = filament.get("name") or f"{vendor} {material}"
    raw_color = (
        filament.get("color_hex")
        or (filament.get("multi_color_hexes") or "").split(",")[0]
        or "#FFFFFF"
    )
    color_hex = normalize_hex_color(raw_color)
    rem_weight = spool.get("remaining_weight")
    rem_length = spool.get("remaining_length")
    init_weight = spool.get("initial_weight") or filament.get("weight") or 1000.0
    density = filament.get("density") or 1.24
    diameter = filament.get("diameter") or 1.75

    tags: list[str] = []
    if isinstance(spool.get("tags"), list):
        for item in spool["tags"]:
            if isinstance(item, str):
                tags.append(item)
            elif isinstance(item, dict) and item.get("uid"):
                tags.append(str(item["uid"]))

    return {
        "id": int(spool["id"]),
        "name": str(name),
        "label": f"#{spool['id']} — {vendor} {material} ({name}) [{round(float(rem_weight or 0), 1)}g]",
        "vendor": str(vendor),
        "material": str(material),
        "color_hex": color_hex,
        "remaining_weight": round(float(rem_weight), 1) if rem_weight is not None else None,
        "remaining_length_mm": round(float(rem_length), 1) if rem_length is not None else None,
        "remaining_length_m": round(float(rem_length) / 1000.0, 2) if rem_length is not None else None,
        "initial_weight": float(init_weight),
        "used_weight": round(float(spool.get("used_weight") or 0.0), 1),
        "density": float(density),
        "diameter": float(diameter),
        "location": spool.get("location") or "",
        "archived": bool(spool.get("archived", False)),
        "tags": tags,
        "extra": spool.get("extra") or {},
    }


def _extract_auth_and_clean_url(raw_url: str) -> tuple[str, aiohttp.BasicAuth | None]:
    """Strip embedded `user:pass@` Basic Auth (e.g. 3D Print Log) into `aiohttp.BasicAuth` safely."""
    cleaned = raw_url.strip().rstrip("/")
    if cleaned.endswith("/api/v1"):
        cleaned = cleaned[: -len("/api/v1")]

    parsed = urlsplit(cleaned)
    auth: aiohttp.BasicAuth | None = None
    netloc = parsed.netloc
    if parsed.username is not None:
        auth = aiohttp.BasicAuth(
            login=unquote(parsed.username),
            password=unquote(parsed.password or ""),
        )
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        netloc = f"{host}:{parsed.port}" if parsed.port else host

    safe_url = urlunsplit((parsed.scheme, netloc, parsed.path.rstrip("/"), "", ""))
    return safe_url, auth


class SpoolmanError(Exception):
    """Raised on Spoolman / 3D Print Log communication or validation errors."""


class SpoolmanClient:
    """Async REST client for Spoolman v1 and 3D Print Log Spoolman-compatible endpoints."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        provider: str = PROVIDER_SPOOLMAN,
    ) -> None:
        self._session = session
        self.provider = provider
        safe_url, self._auth = _extract_auth_and_clean_url(base_url)

        if "3dprintlog.com" in safe_url.lower():
            self.provider = PROVIDER_3DPRINTLOG

        self.api_base_url = f"{safe_url}/api/v1"
        if self.provider == PROVIDER_3DPRINTLOG:
            self.ui_base_url = "https://www.3dprintlog.com/materials"
        else:
            self.ui_base_url = safe_url

    @property
    def provider_label(self) -> str:
        return "3D Print Log" if self.provider == PROVIDER_3DPRINTLOG else "Spoolman"

    @property
    def create_spool_url(self) -> str:
        """Return safe browser URL for opening Spoolman or 3D Print Log (never includes credentials)."""
        return self.ui_base_url

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 8.0,
    ) -> tuple[int, Any]:
        url = f"{self.api_base_url}{path}"
        try:
            async with self._session.request(
                method,
                url,
                params=params,
                json=json_body,
                auth=self._auth,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as resp:
                text = await resp.text()
                data = None
                if text.strip():
                    try:
                        data = json.loads(text)
                    except json.JSONDecodeError:
                        data = text
                return resp.status, data
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            raise SpoolmanError(f"{self.provider_label} unreachable at {url}: {err}") from err

    async def async_get_info(self) -> dict[str, Any]:
        """Verify connection via `GET /api/v1/info` (falling back to `/spool` if `/info` is unsupported)."""
        status, data = await self._request("GET", "/info", timeout=6.0)
        if status < 400 and isinstance(data, dict):
            return data
        # Some 3D Print Log / proxy endpoints may omit /info; validate via /spool
        status2, data2 = await self._request("GET", "/spool", timeout=6.0)
        if status2 < 400 and isinstance(data2, list):
            return {"provider": self.provider, "spool_count": len(data2)}
        raise SpoolmanError(f"Unexpected response from {self.provider_label} (HTTP {status}/{status2})")

    async def async_get_spools(self, allow_archived: bool = False) -> list[dict[str, Any]]:
        params = {"allow_archived": "true" if allow_archived else "false"}
        status, data = await self._request("GET", "/spool", params=params)
        if status >= 400 or not isinstance(data, list):
            raise SpoolmanError(f"Failed to list spools from {self.provider_label} (HTTP {status})")
        return [format_spool_summary(item) for item in data if isinstance(item, dict) and "id" in item]

    async def async_get_spool(self, spool_id: int) -> dict[str, Any] | None:
        status, data = await self._request("GET", f"/spool/{int(spool_id)}")
        if status == 404 or not isinstance(data, dict) or "id" not in data:
            return None
        if status >= 400:
            raise SpoolmanError(f"Error fetching spool {spool_id} (HTTP {status})")
        return format_spool_summary(data)

    async def async_find_spool_by_tag(self, uid: str) -> dict[str, Any] | None:
        """Lookup a spool by NFC UID using Spoolman v0.27.0+ `GET /api/v1/spool?tag=<uid>`."""
        norm_uid = normalize_tag_uid(uid)
        if not norm_uid:
            return None

        status, data = await self._request("GET", "/spool", params={"tag": norm_uid})
        if status == 200 and isinstance(data, list) and data:
            if len(data) == 1:
                return format_spool_summary(data[0])
            for raw_spool in data:
                summary = format_spool_summary(raw_spool)
                norm_tags = [normalize_tag_uid(t) for t in summary.get("tags", [])]
                if norm_uid in norm_tags:
                    return summary
                extra = summary.get("extra") or {}
                for k in ("tag", "nfc_id", "uid"):
                    if normalize_tag_uid(str(extra.get(k, "")).strip('"')) == norm_uid:
                        return summary
        return None

    async def async_bind_tag_to_spool(self, spool_id: int, uid: str) -> bool:
        """Attach an NFC UID to a spool via Spoolman v0.27.0+ tag endpoints."""
        norm_uid = normalize_tag_uid(uid)
        if not norm_uid:
            return False

        status, _ = await self._request(
            "POST", f"/spool/{int(spool_id)}/tag", json_body={"uid": norm_uid}
        )
        if status in (200, 201, 204):
            return True

        existing = await self.async_get_spool(spool_id)
        current_tags = list(existing.get("tags", [])) if existing else []
        if norm_uid not in [normalize_tag_uid(t) for t in current_tags]:
            current_tags.append(norm_uid)

        status2, _ = await self._request(
            "PATCH", f"/spool/{int(spool_id)}", json_body={"tags": current_tags}
        )
        return status2 in (200, 201, 204)

    async def async_update_spool_location(
        self, spool_id: int, location: str
    ) -> dict[str, Any] | None:
        """Update spool `location` (gracefully ignored if provider like 3D Print Log doesn't support PATCH location)."""
        status, data = await self._request(
            "PATCH",
            f"/spool/{int(spool_id)}",
            json_body={"location": location},
        )
        if status >= 400:
            _LOGGER.debug(
                "Skipping location update on %s for spool %s (HTTP %s)",
                self.provider_label,
                spool_id,
                status,
            )
            return None
        return format_spool_summary(data) if isinstance(data, dict) and "id" in data else None

    async def async_use_filament(
        self,
        spool_id: int,
        use_length_mm: float | None = None,
        use_weight_g: float | None = None,
    ) -> dict[str, Any] | None:
        """Report consumed filament using strictly ONE of `use_length` (mm) or `use_weight` (g)."""
        body: dict[str, float] = {}
        if use_length_mm is not None and use_length_mm > 0:
            body["use_length"] = round(float(use_length_mm), 2)
        elif use_weight_g is not None and use_weight_g > 0:
            body["use_weight"] = round(float(use_weight_g), 3)
        else:
            return None

        status, data = await self._request(
            "PUT", f"/spool/{int(spool_id)}/use", json_body=body
        )
        if status >= 400:
            raise SpoolmanError(
                f"Failed to deduct filament from spool {spool_id} on {self.provider_label} (HTTP {status}): {data}"
            )
        return format_spool_summary(data) if isinstance(data, dict) and "id" in data else None
