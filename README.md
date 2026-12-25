# FlashForge Printers — Home Assistant Integration (`v2.1.0`)

A local-first, zero-dependency, HACS-compatible **Home Assistant Custom Integration** for modern **FlashForge 3D Printers** (**AD5X**, **Adventurer 5M**, **Adventurer 5M Pro**, **Creator 5**, and **Creator 5 Pro**), complete with **Home Assistant Devices & Services Auto-Discovery**, **Spoolman & 3D Print Log** filament tracking, **6 bundled Custom Lovelace Cards** (including a **Threedy 2.0 Minimal Mushroom Tile Card**), **Automatic MP4 Timelapse Studio**, **Full-Print Video Recording**, **Always-On Obico Detection while Printer is On**, **Smart Power-Off & Idle Auto-Off**, and a **Flicker-Free Customizable OrcaSlicer Device Web Page**.

---

## ✨ What's Included in v2.1.0

- **Auto-Discovery on Home Assistant's Devices & Services Page**
  - Automatically discovers FlashForge printers on your network via **DHCP** (FlashForge MAC OUI & hostnames) and **LAN UDP Broadcast**, surfacing unconfigured printers directly under **Discovered** in **Settings → Devices & Services** — plus auto-healing IP address changes.
  - Adapts features per model: 4-slot IFS multi-color controls on **AD5X**, single active spool + optional Air Filtration on **Adventurer 5M / 5M Pro**, and HTTP-only mode on **Creator 5 / Creator 5 Pro**.
  - Detailed inline setup documentation explains every option directly inside the Setup Wizard and Options menu.
- **Smart Safe Power-Off Modal & Idle Auto Power-Off**
  - Clicking the normal **🔌 Power** button on any card (or OrcaSlicer Device Page) when a print is active or the nozzle is still hot pops up a clean confirmation dialog offering **❄️ Turn Off When Safe**, **Cancel**, or **⚠️ Force Off Now** — no extra power clutter buttons in the card UI!
  - **Idle Auto Power-Off:** Optional device setting to automatically turn off your printer's smart plug after `N` minutes of no active print running (waiting until the nozzle cools below your safe threshold).
  - **Auto-Reload Camera Integration on Power-On:** Reloads your printer-powered ONVIF/RTSP camera integration automatically after a configurable boot delay.
- **Spoolman & 3D Print Log Filament Management**
  - Works with self-hosted **Spoolman** OR **3D Print Log** (`https://printer-id:secret@api.3dprintlog.com/spoolman`, opening `https://www.3dprintlog.com/materials` from UI buttons while keeping credentials private).
  - **Automatic Insufficient Filament Check (Backup-Aware):** Configured in Device Settings → Filament (`Enable Insufficient Filament Check` & `Auto-Pause on Insufficient Filament`). Automatically verifies loaded spools + matching same-color/material backup spools at print start.
  - **Clean IFS Panel:** Displays `Idle` (instead of `Waiting`) when resting, and keeps advanced tuning (Purge Waste per Swap, 24-Color Palette Snap, Low-Filament Auto-Pause) cleanly inside Device Settings.
  - **HTTPS QR Code Scanner & Optional ESPHome NFC:** Uses your External HTTPS URL for mobile QR scanning (`WEB+SPOOLMAN:S-{id}`), plus optional ESPHome hardware NFC reader support.
- **Redone Automatic Timelapse Studio & Full-Print Recording**
  - **By Layer** capture is enabled by default whenever Timelapse Studio is turned on.
  - Automatically compiles an H.264 `.mp4` video and clears temporary frames as soon as a print **completes** OR is **canceled**, staying armed for the next print.
  - Clean Timelapse card UI with frame count, Mode selector, and a direct **🎬 Watch Timelapses ↗** link to Home Assistant's **Media Browser**.
  - **Full-Print Continuous Video Recording:** Low-CPU `ffmpeg -c copy` `.mp4` recording of entire prints with configurable auto-delete retention (default `3` days).
- **Always-Active Obico ML Guard (While Printer Is On)**
  - Automatically enables Obico detection as soon as the printer comes online (instead of only during active prints) and enables **Obico Notify** by default.
- **Flicker-Free Customizable OrcaSlicer Device Web Page (`/api/flashforge/device`)**
  - Uses double-buffered offscreen frame preloading and a persistent camera container so live video **never flashes black** on telemetry refreshes.
  - Token-authenticated standalone control center for **OrcaSlicer's Device tab** with zero Home Assistant login prompt.
- **Per-Event Notification Settings & Menu-Driven Reconfigure**
  - Jump straight to the exact settings page you want to edit (`Connection`, `Power & Camera Reload`, `Filament`, `Cameras & Recording`, `Obico ML`, `Notifications`, `OrcaSlicer Device Page`, or `Modules`).
  - Toggle individual mobile push notifications (with optional camera snapshots) to replace the stock FlashForge app.
- **6 Bundled Custom Lovelace Cards (Auto-Registered, Full Light & Dark Mode)**
  - `custom:flashforge-mushroom-card` — **Minimal Mushroom / Threedy 2.0 Tile Card** with circular progress ring, percent, time remaining, nozzle/bed chips, quick Pause/Cancel (or Smart Power), and tap navigation.
  - `custom:flashforge-card` — Complete All-in-One Card
  - `custom:flashforge-camera-card` — Camera (HD/SD Auto-Switch), Full-Print Recording, Obico & Timelapse Card
  - `custom:flashforge-ifs-card` — IFS / Spoolman / 3D Print Log Station Card
  - `custom:flashforge-controls-card` — Smart Safe Power, Filtration, Temps, Tuning & Jog Card
  - `custom:flashforge-files-card` — Stored Files, Multi-Color Tool Mapping & Direct Browser Upload Card

---

## 📦 Installation & Upgrading

1. Open **HACS** → **⋮** → **Custom repositories** → add `https://github.com/EaterComputer/ha-flashforge` as **Integration**.
2. Download **FlashForge Printers** and **Restart Home Assistant**.
3. Wait a few seconds for your printer to appear under **Discovered** in **Settings → Devices & Services** (or click **+ Add Integration → FlashForge Printers**).
4. Hard-refresh your browser (`Cmd + Shift + R` / `Ctrl + F5`) so the updated `v2.1.0` Lovelace cards load cleanly!
