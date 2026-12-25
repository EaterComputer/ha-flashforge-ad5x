"""Constants, model capability profiles, and helpers for the FlashForge integration."""

from __future__ import annotations

from dataclasses import dataclass
from homeassistant.const import Platform

DOMAIN = "flashforge"
STORAGE_VERSION = 1
STORAGE_KEY_PREFIX = f"{DOMAIN}_state"

STATIC_URL_BASE = f"/{DOMAIN}_static"
CARD_JS_FILENAME = "flashforge-cards.js"
CARD_JS_URL = f"{STATIC_URL_BASE}/{CARD_JS_FILENAME}"
CARD_JS_VERSION = "2.0.0"

API_BASE = f"/api/{DOMAIN}"

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.SWITCH,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.CAMERA,
    Platform.IMAGE,
]

# --- Printer Models & Capabilities ---
MODEL_AUTO = "auto"
MODEL_AD5X = "ad5x"
MODEL_AD5M = "adventurer_5m"
MODEL_AD5M_PRO = "adventurer_5m_pro"
MODEL_CREATOR_5 = "creator_5"
MODEL_CREATOR_5_PRO = "creator_5_pro"


@dataclass(frozen=True)
class PrinterModelCapabilities:
    """Hardware & protocol capabilities for a FlashForge printer model."""

    key: str
    display_name: str
    slot_count: int
    has_ifs: bool
    supports_tcp_gcode: bool
    supports_filtration: bool
    supports_native_camera: bool
    ota_pid: str
    ota_printer_name: str


MODEL_CAPABILITIES: dict[str, PrinterModelCapabilities] = {
    MODEL_AD5X: PrinterModelCapabilities(
        key=MODEL_AD5X,
        display_name="Adventurer 5X (AD5X)",
        slot_count=4,
        has_ifs=True,
        supports_tcp_gcode=True,
        supports_filtration=False,
        supports_native_camera=True,
        ota_pid="0026",
        ota_printer_name="AD5X",
    ),
    MODEL_AD5M: PrinterModelCapabilities(
        key=MODEL_AD5M,
        display_name="Adventurer 5M",
        slot_count=1,
        has_ifs=False,
        supports_tcp_gcode=True,
        supports_filtration=False,
        supports_native_camera=True,
        ota_pid="0023",
        ota_printer_name="Adventurer 5M",
    ),
    MODEL_AD5M_PRO: PrinterModelCapabilities(
        key=MODEL_AD5M_PRO,
        display_name="Adventurer 5M Pro",
        slot_count=1,
        has_ifs=False,
        supports_tcp_gcode=True,
        supports_filtration=True,
        supports_native_camera=True,
        ota_pid="0024",
        ota_printer_name="Adventurer 5M Pro",
    ),
    MODEL_CREATOR_5: PrinterModelCapabilities(
        key=MODEL_CREATOR_5,
        display_name="Creator 5",
        slot_count=4,
        has_ifs=False,
        supports_tcp_gcode=False,
        supports_filtration=False,
        supports_native_camera=True,
        ota_pid="0028",
        ota_printer_name="Creator 5",
    ),
    MODEL_CREATOR_5_PRO: PrinterModelCapabilities(
        key=MODEL_CREATOR_5_PRO,
        display_name="Creator 5 Pro",
        slot_count=4,
        has_ifs=False,
        supports_tcp_gcode=False,
        supports_filtration=True,
        supports_native_camera=True,
        ota_pid="0029",
        ota_printer_name="Creator 5 Pro",
    ),
}

PID_TO_MODEL: dict[int, str] = {
    0x0026: MODEL_AD5X,
    0x0023: MODEL_AD5M,
    0x0024: MODEL_AD5M_PRO,
    0x0028: MODEL_CREATOR_5,
    0x0029: MODEL_CREATOR_5_PRO,
}


def detect_model_from_info(
    configured_model: str | None = None,
    detail: dict | None = None,
    pid: int | None = None,
    name: str | None = None,
) -> str:
    """Resolve concrete printer model key from user override, USB PID, `/detail`, or name."""
    if configured_model and configured_model in MODEL_CAPABILITIES:
        return configured_model

    if pid is not None and pid in PID_TO_MODEL:
        return PID_TO_MODEL[pid]

    if isinstance(detail, dict):
        raw_pid = detail.get("pid") or detail.get("PID")
        if raw_pid is not None:
            try:
                pid_int = int(str(raw_pid), 16) if isinstance(raw_pid, str) and not str(raw_pid).isdigit() else int(raw_pid)
                if pid_int in PID_TO_MODEL:
                    return PID_TO_MODEL[pid_int]
            except ValueError:
                pass
        if isinstance(detail.get("matlStationInfo"), dict) and detail["matlStationInfo"].get("slotInfos"):
            return MODEL_AD5X
        d_name = str(detail.get("name") or "").upper()
        if "AD5X" in d_name:
            return MODEL_AD5X
        if "CREATOR 5 PRO" in d_name or "CREATOR5PRO" in d_name:
            return MODEL_CREATOR_5_PRO
        if "CREATOR 5" in d_name or "CREATOR5" in d_name:
            return MODEL_CREATOR_5
        if "5M PRO" in d_name or "5MPRO" in d_name:
            return MODEL_AD5M_PRO
        if "5M" in d_name:
            return MODEL_AD5M
        # Check air filter fields present on 5M Pro
        if "internalFanStatus" in detail or "externalFanStatus" in detail:
            return MODEL_AD5M_PRO

    upper = str(name or "").upper()
    if "AD5X" in upper:
        return MODEL_AD5X
    if "CREATOR 5 PRO" in upper or "CREATOR5PRO" in upper:
        return MODEL_CREATOR_5_PRO
    if "CREATOR 5" in upper or "CREATOR5" in upper:
        return MODEL_CREATOR_5
    if "5M PRO" in upper or "5MPRO" in upper:
        return MODEL_AD5M_PRO
    if "5M" in upper:
        return MODEL_AD5M
    return MODEL_AD5X


# --- Core Printer Config Keys ---
CONF_DISCOVERED_PRINTER = "discovered_printer"
CONF_PRINTER_MODEL = "printer_model"
CONF_HOST = "host"
CONF_SERIAL_NUMBER = "serial_number"
CONF_CHECK_CODE = "check_code"
CONF_NAME = "name"
CONF_VALIDATE_NOW = "validate_now"
CONF_EXTERNAL_URL_OVERRIDE = "external_url_override"

# --- Power / Smart Plug & Camera Auto-Reload Config Keys ---
CONF_SMART_PLUG_ENTITY = "smart_plug_entity"
CONF_COOLDOWN_TEMP = "cooldown_temp"
CONF_RELOAD_CAMERA_ON_POWER = "reload_camera_on_power"
CONF_RELOAD_CAMERA_DELAY_SEC = "reload_camera_delay_sec"

# --- Optional Module Toggles ---
CONF_ENABLE_SPOOLMAN = "enable_spoolman"
CONF_ENABLE_CAMERA = "enable_camera"
CONF_ENABLE_TIMELAPSE = "enable_timelapse"
CONF_ENABLE_RECORDING = "enable_recording"
CONF_ENABLE_OBICO = "enable_obico"
CONF_ENABLE_FILES = "enable_files"
CONF_ENABLE_GCODE_CONSOLE = "enable_gcode_console"
CONF_ENABLE_FIRMWARE_CHECK = "enable_firmware_check"

# --- Filament Management (Spoolman & 3D Print Log) ---
CONF_FILAMENT_PROVIDER = "filament_provider"
PROVIDER_SPOOLMAN = "spoolman"
PROVIDER_3DPRINTLOG = "3dprintlog"

CONF_SPOOLMAN_URL = "spoolman_url"
CONF_PURGE_MM_PER_SWAP = "purge_mm_per_swap"
CONF_SNAP_PRINTER_COLORS = "snap_printer_colors"
CONF_SPOOLMAN_LOCATION_PREFIX = "spoolman_location_prefix"
CONF_FILAMENT_SAFETY_MARGIN_G = "filament_safety_margin_g"
CONF_ENABLE_ESPHOME_NFC = "enable_esphome_nfc"
CONF_ESPHOME_NFC_DEVICE_ID = "esphome_nfc_device_id"

# --- Camera, Sub-Stream, Timelapse & Full-Print Recording ---
CONF_CAMERA_MODE = "camera_mode"
CAMERA_MODE_EXTERNAL = "external"
CAMERA_MODE_NATIVE = "native"
CAMERA_MODE_BOTH = "both"

CONF_EXTERNAL_CAMERA_ENTITY = "external_camera_entity"
CONF_EXTERNAL_CAMERA_REMOTE_ENTITY = "external_camera_remote_entity"
CONF_EXTERNAL_STREAM_URL = "external_stream_url"
CONF_EXTERNAL_CAMERA_SWITCH = "external_camera_switch"
CONF_NATIVE_STREAM_OVERRIDE = "native_stream_override"

CONF_TIMELAPSE_FPS = "timelapse_fps"
CONF_TIMELAPSE_OUTPUT_DIR = "timelapse_output_dir"
CONF_TIMELAPSE_CROP = "timelapse_crop"

CONF_RECORDING_OUTPUT_DIR = "recording_output_dir"
CONF_RECORDING_RETENTION_DAYS = "recording_retention_days"
CONF_RECORDING_CAMERA_SOURCE = "recording_camera_source"

# --- Obico ML Config Keys ---
CONF_OBICO_ADDON_SLUG = "obico_addon_slug"
CONF_OBICO_CAMERA_ENTITY = "obico_camera_entity"
CONF_OBICO_SWITCH_ENTITY = "obico_switch_entity"
CONF_OBICO_ERROR_BINARY_SENSOR = "obico_error_binary_sensor"
CONF_OBICO_CONFIDENCE_SENSOR = "obico_confidence_sensor"
CONF_OBICO_STOP_DELAY_SEC = "obico_stop_delay_sec"

# --- Notification Settings Keys ---
CONF_NOTIFY_TARGETS = "notify_targets"
CONF_NOTIFY_ATTACH_SNAPSHOT = "notify_attach_snapshot"
CONF_NOTIFY_PRINT_STARTED = "notify_print_started"
CONF_NOTIFY_PRINT_COMPLETED = "notify_print_completed"
CONF_NOTIFY_PRINT_PAUSED = "notify_print_paused"
CONF_NOTIFY_PRINT_CANCELED = "notify_print_canceled"
CONF_NOTIFY_FILAMENT_LOADED = "notify_filament_loaded"
CONF_NOTIFY_INSUFFICIENT_FILAMENT = "notify_insufficient_filament"
CONF_NOTIFY_OBICO_ALERT = "notify_obico_alert"
CONF_NOTIFY_TIMELAPSE_READY = "notify_timelapse_ready"
CONF_NOTIFY_FIRMWARE_UPDATE = "notify_firmware_update"
CONF_NOTIFY_AUTO_POWER_OFF = "notify_auto_power_off"

# --- OrcaSlicer Device Page Customization ---
CONF_ORCA_WIDGETS = "orca_widgets"
DEFAULT_ORCA_WIDGETS: list[str] = [
    "camera",
    "progress",
    "power",
    "temps",
    "tuning",
    "ifs",
    "files",
    "jog",
    "console",
]

# --- Defaults ---
DEFAULT_NAME = "FlashForge Printer"
DEFAULT_HTTP_PORT = 8898
DEFAULT_TCP_PORT = 8899
DEFAULT_COOLDOWN_TEMP = 50
DEFAULT_RELOAD_CAMERA_DELAY_SEC = 20
DEFAULT_PURGE_MM_PER_SWAP = 200.0
DEFAULT_FILAMENT_SAFETY_MARGIN_G = 10.0
DEFAULT_SPOOLMAN_LOCATION_PREFIX = "Printer Slot"
DEFAULT_TIMELAPSE_FPS = 24
DEFAULT_TIMELAPSE_OUTPUT_DIR = "/media/flashforge/timelapses"
DEFAULT_RECORDING_OUTPUT_DIR = "/media/flashforge/recordings"
DEFAULT_RECORDING_RETENTION_DAYS = 3
DEFAULT_OBICO_CONFIDENCE_THRESHOLD = 65.0
DEFAULT_OBICO_COOLDOWN_MIN = 5.0
DEFAULT_OBICO_STOP_DELAY_SEC = 120

DEFAULT_UPDATE_SERVER_MODULAR = "https://cloud.sz3dp.com/api/v2.0/ota/versionCheck"
DEFAULT_UPDATE_SERVER_GLOBAL_BASE = (
    "https://api.flashforge.com/officialWebsite/firmwareControl/versionList"
)
DEFAULT_UPDATE_SERVER_DOWNLOAD_BASE = (
    "https://api.flashforge.com/officialWebsite/firmwareControl/downloadList"
)

# --- Adaptive Polling Intervals (seconds) ---
POLL_INTERVAL_PRINTING = 3
POLL_INTERVAL_IDLE = 10
POLL_INTERVAL_OFFLINE = 45

# --- Timelapse Modes ---
TIMELAPSE_DISABLED = "Disabled"
TIMELAPSE_BY_LAYER = "By Layer"
TIMELAPSE_15S = "Every 15s"
TIMELAPSE_30S = "Every 30s"
TIMELAPSE_60S = "Every 60s"

TIMELAPSE_MODES: list[str] = [
    TIMELAPSE_DISABLED,
    TIMELAPSE_BY_LAYER,
    TIMELAPSE_15S,
    TIMELAPSE_30S,
    TIMELAPSE_60S,
]

# --- IFS Station Action & Step Maps ---
IFS_STATE_ACTIONS: dict[int, str] = {
    0: "Waiting",
    1: "Loading",
    2: "Unloading",
    3: "Canceling Load/Unload",
    4: "Printing",
    5: "Busy",
    6: "Paused",
}

IFS_STATE_STEPS: dict[int, str] = {
    0: "Idle",
    1: "Heating",
    2: "Pushing Filament",
    3: "Purging Old Filament",
    4: "Cutting Filament",
    5: "Retracting Filament",
    6: "Load/Unload Completed",
}

PRINTER_STATUS_LABELS: dict[str, str] = {
    "ready": "Ready",
    "printing": "Printing",
    "paused": "Paused",
    "pausing": "Pausing",
    "cancel": "Canceled",
    "cancelled": "Canceled",
    "completed": "Completed",
    "busy": "Busy",
    "heating": "Heating",
    "calibrating": "Calibrating",
    "error": "Error",
    "offline": "Offline",
    "disconnected": "Offline",
}

# --- AD5X Official 24-Color Palette ---
AD5X_COLOR_PALETTE: list[str] = [
    "FFFFFF",  # 1. White
    "FEF043",  # 2. Yellow
    "DCF478",  # 3. Light Green
    "0ACC38",  # 4. Green
    "067749",  # 5. Dark Green
    "0C6283",  # 6. Teal
    "0DE2A0",  # 7. Turquoise
    "75D9F3",  # 8. Light Blue
    "45A8F9",  # 9. Blue
    "2750E0",  # 10. Dark Blue
    "46328E",  # 11. Dark Purple
    "A03CF7",  # 12. Purple
    "F330F9",  # 13. Fuchsia
    "D4B0DC",  # 14. Lavender
    "F95D73",  # 15. Red/Orange
    "F72224",  # 16. Red
    "7C4B00",  # 17. Brown
    "F98D33",  # 18. Orange
    "FDEBD5",  # 19. Light Beige
    "D3C4A3",  # 20. Beige
    "AF7836",  # 21. Light Brown
    "898989",  # 22. Silver Grey
    "BCBCBC",  # 23. Grey
    "161616",  # 24. Black
]

# --- Notification Action Constants ---
ACTION_OBICO_PAUSE = "FLASHFORGE_OBICO_PAUSE"
ACTION_OBICO_RESUME = "FLASHFORGE_OBICO_RESUME"
ACTION_OBICO_CANCEL = "FLASHFORGE_OBICO_CANCEL"
ACTION_OBICO_SNOOZE = "FLASHFORGE_OBICO_SNOOZE"
ACTION_FILAMENT_PAUSE = "FLASHFORGE_FILAMENT_PAUSE"
ACTION_FILAMENT_IGNORE = "FLASHFORGE_FILAMENT_IGNORE"

# --- Service Names ---
SERVICE_SEND_GCODE = "send_gcode"
SERVICE_JOG = "jog"
SERVICE_ASSIGN_SPOOL = "assign_spool"
SERVICE_UNASSIGN_SPOOL = "unassign_spool"
SERVICE_CONFIGURE_IFS_SLOT = "configure_ifs_slot"
SERVICE_IFS_LOAD_UNLOAD = "ifs_load_unload"
SERVICE_START_PRINT = "start_print"
SERVICE_UPLOAD_FILE = "upload_file"
SERVICE_RENAME_PRINTER = "rename_printer"
SERVICE_CHECK_FIRMWARE = "check_firmware"
SERVICE_DOWNLOAD_FIRMWARE = "download_firmware"
SERVICE_SCHEDULE_COOLDOWN_OFF = "schedule_cooldown_power_off"
SERVICE_CHECK_FILAMENT = "check_filament_sufficiency"


def normalize_hex_color(color: str | None, default: str = "#FFFFFF") -> str:
    """Normalize a hex color string (supports 3, 6, or 8 hex chars) to #RRGGBB."""
    if not color:
        return default
    cleaned = color.strip().lstrip("#").upper()
    if len(cleaned) == 8:
        cleaned = cleaned[:6]
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6:
        return default
    try:
        int(cleaned, 16)
    except ValueError:
        return default
    return f"#{cleaned}"


def snap_to_ad5x_palette(color: str | None) -> str:
    """Find the closest RGB match in the AD5X's 24-color firmware palette."""
    norm = normalize_hex_color(color, "#FFFFFF")[1:]
    r1 = int(norm[0:2], 16)
    g1 = int(norm[2:4], 16)
    b1 = int(norm[4:6], 16)

    best_hex = "FFFFFF"
    min_dist = 10**9
    for candidate in AD5X_COLOR_PALETTE:
        r2 = int(candidate[0:2], 16)
        g2 = int(candidate[2:4], 16)
        b2 = int(candidate[4:6], 16)
        dist = (r1 - r2) ** 2 + (g1 - g2) ** 2 + (b1 - b2) ** 2
        if dist < min_dist:
            min_dist = dist
            best_hex = candidate
    return f"#{best_hex}"


def format_duration_short(seconds: float | int | None) -> str:
    """Format seconds into compact human string like '1h 24m' or '32 min'."""
    sec = max(0, int(float(seconds or 0)))
    if sec == 0:
        return "0m"
    hours = sec // 3600
    mins = (sec % 3600) // 60
    if hours > 0:
        return f"{hours}h {mins:02d}m"
    if mins > 0:
        return f"{mins} min"
    return f"{sec}s"
