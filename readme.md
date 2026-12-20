# J.A.R.V.I.S. (Mark-LVII Custom Edition)

[![CI](https://github.com/HSF237/J.A.R.V.I.S/actions/workflows/ci.yml/badge.svg)](https://github.com/HSF237/J.A.R.V.I.S/actions/workflows/ci.yml)

A real-time voice, vision, and desktop-automation personal AI assistant — built on top of the Mark-LVII architecture (originally by FatihMakes) and expanded with multi-key failover, Skydive control, Crimson Protocol, Focus Mode, event-triggered routines, a HUD Command Palette, Phone Dashboard 2.0 (PWA), self-diagnostics, bundled plugins, and specialized agents.

---

## Architecture

```mermaid
flowchart LR
    Mic["Mic / Wake Word / Push-to-Talk"] --> Session["Voice Session (main.py · asyncio)"]
    Phone["Phone Dashboard 2.0 (PWA · HTTPS/AES-GCM)"] --> Session
    Session --> Tools["Actions & Plugins (worker threads)"]
    Tools --> Core["Core Services (keypool · confirm · focus · diagnostics · routines)"]
    Core --> UI["Holographic HUD (PyQt6 · Reactor · Command Palette)"]
    Core --> Tasks["Background Task Engine (agents/*.md)"]
```

- `main.py` owns the voice session on an asyncio background thread.
- `gui/` and `ui.py` own the PyQt6 HUD on the Qt main thread (all cross-thread UI updates go through Qt signals).
- `actions/` and `plugins/` are auto-discovered and execute on worker threads.

---

## Key Capabilities

### Core Upgrades
- **API Key Pool with Instant Failover** (`core/keypool.py`, `gui/keys_panel.py`) — Manage multiple Gemini and OpenAI keys with live status (`ACTIVE`, `READY`, `RESTING`, `INVALID`, `OFF`) and automatic retry on 429/quota errors.
- **Non-Blocking Tool Loop & Deadlines** — Tools run concurrently without stalling the voice loop, respect cancellations, and handle session `GoAway` rotations gracefully.
- **Skydive Mode** (`actions/skydive.py`, `gui/annotator.py`) — Multi-step accessibility-tree computer control with a live click-through ring overlay, captions, optional screen streaming, and `Esc × 2` / mouse-move takeover.
- **Crimson Protocol** (`actions/crimson_protocol.py`, `F9`) — One-command tactical mode that re-themes the HUD crimson, speeds up the reactor, enables live screen watch, and keeps safety confirmations intact.
- **Human-Verified Confirmations** (`core/confirm.py`) — Irreversible actions (email, WhatsApp, admin commands, shutdown) require HUD button click, spoken confirmation from your mic transcript, or authenticated tap on your phone.
- **Self-Diagnostics** (`core/diagnostics.py`, `actions/diagnostics.py`) — Verifies Python environment, packages, key pool counts (never exposing secrets), audio devices, WhatsApp/Skydive readiness, plugins, agents, contacts count, and RAM/disk headroom.

### Productivity, Automation & Remote Control
- **HUD Command Palette (`Ctrl+K`)** (`gui/command_palette.py`) — Fuzzy search across modes, drawers, plugins, and diagnostics with a live non-secret API key pool telemetry bar.
- **Focus / Deep Work Protocol** (`core/focus.py`, `actions/focus_mode.py`) — Pomodoro focus/break timer with pause/resume, HUD activity timer, and daily stats stored locally in `memory/focus_stats.json`.
- **Event-Triggered Routines** (`core/routines/events.py`) — Extends time/startup/idle routines with transition-based triggers: `battery_low`, `charging`, `app_started`, `folder_changed`, and `network_changed`.
- **Phone Dashboard 2.0 & PWA** (`dashboard/server.py`, `dashboard/static/app.html`) — Installable mobile web app with remote **Approve / Cancel** banner for pending confirmations, **Crimson Protocol** toggle, **Skydive** emergency stop, Focus toggle, Routine toggle/run controls, and non-secret Tasks/Key Pool summary.
- **Communications & Admin** — Gmail IMAP/SMTP (`actions/email_tool.py`), verified WhatsApp messaging (`plugins/_whatsapp_core.py`), local address book (`core/contacts.py`), and UAC-gated PowerShell (`actions/admin_tool.py`).

### Bundled Plugins (`plugins/`)
| Plugin | Purpose |
|---|---|
| `study_coach.py` | Generates interactive quizzes on the HUD via `player.show_quiz(...)` (with offline fallback) |
| `clipboard_vault.py` | Searchable local clipboard snippet vault (`save`, `recent`, `search`, `pin`, `copy`, `clear`) |
| `clipboard_pipe.py` | Detects JSON/CSV/TSV/URL/SQL/traceback and runs instant text transforms |
| `calendar_ics.py` | Zero-OAuth local `.ics` calendar (`today`, `upcoming`, `add`, `conflicts`) |
| `live_canvas.py` | Renders HUD-styled diagrams & Focus charts via Pillow into `player.show_image(...)` |
| `second_brain.py` | Zero-dep local BM25 RAG index over PDFs/Markdown/code with exact file/line citations |
| `daily_journal.py` | Auto-journal daily debrief merging Focus, Study, Calendar, and notes |
| `memory_search.py` | Append-only episodic conversation log & keyword search |
| `phone_handoff.py` | Two-way PC ↔ Phone link/snippet handoff queue |
| `git_pulse.py` | Read-only git health check displayed via `player.show_review(...)` |
| `commit_helper.py` | Scans staged diff for secrets and gates `git commit` behind `core.confirm` |
| `morning_brief.py` | Unified briefing card merging Calendar, Focus, Study, Git, and Diagnostics |
| `downloads_organizer.py` | Dry-run preview or undoable categorization of `~/Downloads` |
| `web_clipper.py` | SSRF-safe web article clipper auto-indexed into Second Brain RAG |
| `expense_tracker.py` | Local expense/subscription tracker with CSV export & HUD chart |

### Additional Actions & Core Modules
- **Smart Multi-Model Router** (`core/router.py`) — classifies complexity (`FAST` / `SMART` / `local`) and tracks estimated cost savings
- **Latency-Aware Key Routing** — `core/gemini.py` feeds timing into `core/keypool.py` (shown directly in `SETUP → API KEYS` and Command Palette)
- **Floating Mini-Orb & System Tray** (`gui/mini_orb.py`) — accessible from Command Palette (`Ctrl+K`)
- **Macro Recorder** (`core/macro_recorder.py`, `actions/macro_recorder.py`) — records sanitized steps into Playbook Library
- **Resource Guard** (`core/resource_guard.py`, `actions/resource_guard.py`) — RAM/CPU/disk pressure monitor with confirm-gated close
- **Optional Telegram Bridge** (`core/telegram_bridge.py`) — opt-in allowlisted remote bot for off-LAN access

### Additional Actions & Core Modules
- **Adaptive HUD Modes** (`core/modes.py`, `actions/hud_mode.py`) — `normal`, `crimson`, `stealth`, `deep_work`, `architect`
- **Screen-Aware Co-Pilot** (`core/copilot.py`, `actions/copilot.py`, `Ctrl+Shift+Space`) — classifies active window/error context and suggests 3 instant actions
- **Synthesized UI Sound Cues** (`core/sound_cues.py`) — optional `numpy` chimes with zero external audio assets
- **Skydive Playbook Library** (`core/playbooks.py`, `actions/playbooks.py`) — saves/replays multi-step Skydive sequences with automatic secret redaction
- **Meeting Mode** (`core/meeting.py`, `actions/meeting_mode.py`) — timestamped notes, extracted decisions/action items, and Markdown summaries
- **Latency Telemetry** (`core/latency.py`) — non-secret ring-buffer timing & reliability stats surfaced in Command Palette
- **Step-Up Security Gate** (`core/security_gate.py`) — optional PBKDF2-HMAC-SHA256 passphrase verification
- **Offline Survival Mode** (`core/offline.py`, `actions/offline_mode.py`) — connectivity probe & local Whisper/Ollama/Piper fallback advice
- **Encrypted Backup / Restore** (`core/backup.py`, `actions/backup_tool.py`) — PBKDF2 + Fernet archive of personal state (excludes `api_keys.json`, path-traversal safe)
- **Phone Dashboard 3.0** — adds auth-gated `/api/screen-peek`, `/api/pc/action` (`lock`/`undo`), `/api/handoff`, and `/api/flashcards`

### Specialized Agents (`agents/`)
`general.md` · `researcher.md` · `coder.md` · `planner.md` · `tutor.md`

---

## Keyboard Shortcuts

| Key | Action |
|---|---|
| `Ctrl+K` | Open Command Palette |
| `Ctrl+Shift+Space` | Run Screen-Aware Co-Pilot |
| `F4` | Toggle Microphone Mute |
| `F9` | Toggle Crimson Protocol |
| `F11` | Toggle Fullscreen |
| `Esc` | Interrupt speech |
| `Esc × 2` | Emergency stop Skydive |

---

## Quick Start

```bash
pip install -r requirements.txt
python setup_email.py   # optional: configure Gmail App Password
python main.py
```

### Run Diagnostics & Tests

```bash
python -m core.diagnostics
python -m core.diagnostics --live   # also tests enabled keys (consumes no quota)
python -m unittest discover -s tests -v
```

GitHub Actions (`.github/workflows/ci.yml`) runs `py_compile` across the repo and executes the unit test suite on Python 3.11 and 3.12 on every push to `main`.

---

## Privacy & Security

Secrets and personal runtime data are git-ignored by `.gitignore`:
- `config/api_keys.json`, `config/certs/`, `config/whatsapp_web/`, OAuth tokens
- `memory/long_term.json`, `memory/contacts.json`, `memory/routines.json`, `memory/tasks/`
- `memory/focus_stats.json`, `memory/study_stats.json`, `memory/clipboard_history.json`, `memory/calendar.ics`

Never commit credentials or personal JSON files. See [UPGRADE_NOTES.md](UPGRADE_NOTES.md) for detailed notes on earlier upgrades and [AGENTS.md](AGENTS.md) for contributor conventions.

---

## Credits

Built upon **Mark-LVII** by [FatihMakes](https://github.com/FatihMakes/Mark-LVII). Fonts bundled under the SIL Open Font License in `gui/fonts/`.
