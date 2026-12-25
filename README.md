# FlashForge Printers — Home Assistant Integration (`v2.0.0`)

A local-first, zero-dependency, HACS-compatible **Home Assistant Custom Integration** for modern **FlashForge 3D Printers** (**AD5X**, **Adventurer 5M**, **Adventurer 5M Pro**, **Creator 5**, and **Creator 5 Pro**), complete with **Spoolman & 3D Print Log** filament tracking, **6 bundled Custom Lovelace Cards** (including a **Threedy 2.0 Minimal Mushroom Tile Card**), **Full-Print Video Recording**, **Remote Mobile Camera Sub-Stream Auto-Switching**, **Per-Event Notification Settings**, and a **Customizable OrcaSlicer Device Web Page**.

---

## ✨ What's Included in v2.0.0

- **Multi-Printer Support & UDP Auto-Discovery**
  - Auto-discovers powered-on FlashForge printers on your LAN (IP, Serial Number, and Model via USB PID) and auto-heals IP changes if your router reassigns DHCP.
  - Adapts features per model: 4-slot IFS multi-color controls on **AD5X**, single active spool + optional Air Filtration on **Adventurer 5M / 5M Pro**, and HTTP-only mode on **Creator 5 / Creator 5 Pro**.
- **Spoolman & 3D Print Log Filament Management**
  - Works with self-hosted **Spoolman** OR **3D Print Log** (`https://printer-id:secret@api.3dprintlog.com/spoolman`, keeping embedded credentials safely out of UI URLs).
  - **Insufficient Filament Warning (Backup-Aware):** When a print starts, automatically checks if the loaded spool has enough remaining grams to finish — **pooling any second loaded IFS spool of the same material & snapped color** that the AD5X will automatically switch over to! Supports actionable **Pause / Ignore** alerts plus an optional **Auto-Pause** toggle.
  - **HTTPS QR Code Scanner:** Automatically uses Home Assistant's External HTTPS URL (or a custom HTTPS override) for mobile QR code scanning (`WEB+SPOOLMAN:S-{id}`) so camera access works smoothly even when browsing HA over local HTTP.
  - **Advanced ESPHome Hardware NFC Reader:** Optional advanced toggle for dedicated ESPHome PN532 NFC readers (hiding NFC clutter for users without hardware readers).
- **Menu-Driven Reconfigure (`OptionsFlow`)**
  - Jump straight to the exact page you want to edit (`Connection`, `Power & Camera Reload`, `Filament`, `Cameras & Recording`, `Obico ML`, `Notifications`, `OrcaSlicer Device Page`, or `Modules`) without stepping through the whole wizard.
- **Per-Event Notification Settings (FlashForge App Replacement)**
  - Toggle individual push notifications for: Print Started, Print Completed *(with camera snapshot)*, Paused/Resumed, Canceled/Error *(with snapshot)*, Filament Loaded, Insufficient Filament, Obico ML Alerts, Timelapse Ready, Firmware Updates, and Auto Power-Off.
- **Smart Plug Power Safety, Cooldown Scheduling & ONVIF Camera Reload**
  - Zero network polling while the smart plug is `off`.
  - One-tap **Turn Off When Cooled** button (`schedule_cooldown_power_off`) that cuts power safely once the nozzle drops below your cooldown threshold (or after the current print finishes + cools).
  - **Auto-Reload Camera Integration on Power-On:** Reloads your printer-powered ONVIF/RTSP camera integration automatically after a configurable boot delay so the feed comes up immediately instead of waiting minutes for ONVIF to retry.
- **Dual HD/SD Mobile Cameras, Full-Print Recording & Timelapses**
  - Configure both a **Main HD Camera (Profile 0)** and an **Optimized Remote/Mobile Camera (Profile 1)** — cards automatically use Profile 1 when viewing remotely on mobile data, with 1-tap HD/SD override pills.
  - **Full-Print Continuous Video Recording:** Low-CPU `ffmpeg -c copy` `.mp4` recording of entire prints with configurable auto-delete retention (default `3` days).
  - **Timelapse Studio:** By Layer or 15s / 30s / 60s capture + async H.264 `.mp4` compilation.
- **Customizable OrcaSlicer Device Web Page (`/api/flashforge/device`)**
  - Token-authenticated standalone control center that embeds directly inside **OrcaSlicer's Device tab** with zero Home Assistant login prompt — customizable both in Integration Options and via an on-page **⚙️ Customize Layout** button!
- **6 Bundled Custom Lovelace Cards (Auto-Registered, Full Light & Dark Mode)**
  - `custom:flashforge-mushroom-card` — **Minimal Mushroom / Threedy 2.0 Tile Card** with circular progress ring, percent, time remaining, nozzle/bed chips, quick Pause/Cancel (or Power), and native-style **Tap Navigation** to your dedicated printer view!
  - `custom:flashforge-card` — Complete All-in-One Card
  - `custom:flashforge-camera-card` — Camera (HD/SD), Full-Print Recording, Obico & Timelapse Card
  - `custom:flashforge-ifs-card` — IFS / Spoolman / 3D Print Log Station Card
  - `custom:flashforge-controls-card` — Power, Cooldown Schedule, Filtration, Temps, Tuning & Jog Card
  - `custom:flashforge-files-card` — Files, Multi-Color Tool Mapping, Browser Upload & OTA Updates Card

---

## 📦 Installation & Upgrading from v1.x

> **Upgrading from v1.x (`flashforge_ad5x`):** Version `2.0.0` renames the integration domain cleanly to `flashforge` to support all modern FlashForge models. After updating via HACS and restarting Home Assistant, remove the old `FlashForge AD5X` entry in **Settings → Devices & Services**, click **+ Add Integration → FlashForge Printers**, and update your dashboard card types from `custom:flashforge-ad5x-*` to `custom:flashforge-*` (or add the new `custom:flashforge-mushroom-card`).

1. Open **HACS** → **⋮** → **Custom repositories** → add `https://github.com/EaterComputer/ha-flashforge` as **Integration**.
2. Download **FlashForge Printers** and **Restart Home Assistant**.
3. Go to **Settings → Devices & Services → + Add Integration → FlashForge Printers**.
4. Hard-refresh your browser (`Cmd + Shift + R` / `Ctrl + F5`) and add any of the 6 **FlashForge** cards to your dashboard!
