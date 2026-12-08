# NexusBI Enterprise — Standalone Windows Installer (`winsetup`)

This directory provides a complete, reproducible pipeline to package the **NexusBI Enterprise BI Platform** into a single standalone offline Windows x64 installer (`winsetup/dist/setup.exe`).

End users and non-technical server operators install and run the full BI platform by double-clicking **`setup.exe`**—with **no manual setup or prerequisites** (no Python, Node.js, npm, Docker, PostgreSQL, Redis, or Git required, and no internet connection required after `setup.exe` is built).

---

## 1. Deployment Modes (Windows Server 2022 & Windows Desktop)

### A. Windows Server Service Mode (Default for Windows Server 2022 / Admin Install)
Designed for zero-knowledge turnkey deployment on servers such as **Windows Server 2022 (8 CPU cores, 16 GB RAM, 200 GB storage, e.g. `http://10.128.3.35:3000`)**:

| Feature | Automatic Behavior |
| :--- | :--- |
| **Windows Service (`NexusBIServer`)** | Registered as `Automatic` startup on boot (`LocalSystem`) with automatic failure restart; runs even when no user is logged in over RDP. |
| **Network Binding & Firewall** | Web gateway binds `0.0.0.0` on primary port **`3000`** (plus optional port **`80`** if free so `http://<Server-IP>` works without `:3000`), and automatically creates the inbound **Windows Defender Firewall** TCP rule across Domain/Private/Public profiles. |
| **Hardware Auto-Tuning** | Automatically detects physical RAM and CPU cores (e.g., 16 GB RAM / 8 cores → `DUCKDB_MEMORY_LIMIT=8GB`, `DUCKDB_THREADS=8`, `QUERY_MAX_CONCURRENCY=16`). |
| **LAN HTTP Security** | Automatically populates `BI_CORS_ORIGINS` with all server IPv4 addresses + hostname + localhost, enables trusted local gateway forwarding (`TRUST_PROXY_HEADERS=1` for `127.0.0.1,::1`), and uses `BI_COOKIE_SECURE=auto` for LAN HTTP + HttpOnly + CSRF cookies. |
| **Shared Data & Secrets** | Stored under `C:\ProgramData\NexusBI\` (`data\` + `config\`), with CSPRNG secrets encrypted via **Windows DPAPI (`LocalMachine`)** and strict NTFS ACLs restricted exclusively to `SYSTEM` and `BUILTIN\Administrators`. |
| **Server Control Panel** | **"NexusBI Server Manager"** (`NexusBI.exe --manager`) provides one-click Start/Restart/Stop, Portal URLs, and Data/Logs folder access with zero CLI needed. |

### B. Desktop Tray Mode (Optional / Per-User Localhost)
- Runs under `%LocalAppData%\NexusBI` with `DataProtectionScope.CurrentUser` DPAPI secrets, binding strictly to `127.0.0.1` on dynamic loopback ports with a System Tray icon.

---

## 2. Target Compatibility & Embedded Stack

- **Supported Operating Systems:** **Windows Server 2022**, **Windows Server 2019**, **Windows 10 (1809+)**, and **Windows 11** (**64-bit x64 ONLY**).
- **Runtime Prerequisites for End User:** **None.** Only `setup.exe` is required (self-contained Python `3.11.9` + wheels, Node.js `22.14.0`, DuckDB, SQLite WAL, self-hosted fonts, and VC++ Runtime).

---

## 3. Building `setup.exe` (Windows Build Host or GitHub Actions CI)

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\winsetup\build.ps1
```

Outputs **`winsetup\dist\setup.exe`**. GitHub Actions `.github/workflows/windows-installer.yml` automatically builds and runs full end-to-end verification (`winsetup\tests\verify_windows_bundle.ps1`) on `windows-latest`, including live `NexusBIServer` Windows Service startup, Firewall rule verification, DuckDB analytics, CSV upload, and clean uninstall data preservation.

---

## 4. Backup, Upgrade & Uninstall

- **Upgrading:** Simply run the newer `setup.exe`. It cleanly stops `NexusBIServer`, upgrades binaries in `C:\Program Files\NexusBI`, runs Alembic schema migrations automatically, and preserves `C:\ProgramData\NexusBI`.
- **Backing Up Data:** Stop NexusBI cleanly from **NexusBI Server Manager** (or `NexusBI.exe --stop-service`) and copy `C:\ProgramData\NexusBI\data\` (and `config\` if restoring on the same server).
- **Uninstalling:** Stops and removes `NexusBIServer` service, removes the Windows Firewall rule, deletes application binaries, and **preserves `C:\ProgramData\NexusBI` untouched**.
