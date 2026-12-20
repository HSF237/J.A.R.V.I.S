# Mark LVII — reliability, reach & Skydive upgrade (15 Dec 2026)

Originals of every changed file are in `_backup_pre_upgrade/` (git-ignored).
To undo everything: copy them back, or `git checkout -- .` and delete the new files.

## 1. No more freezing / random "connected online"
- **Tools no longer block the voice loop.** `_receive_audio` used to `await` each
  tool inline, so while a tool ran Jarvis couldn't hear the server at all: no
  interrupts, no keepalives, and a hung tool hung Jarvis until the 30 s stall
  watchdog tore the session down. Tools now run as background tasks.
- **Every tool has a deadline** (`_DEFAULT_TOOL_TIMEOUT` 45 s, longer for
  dev_agent, browser_control etc.). The model is always answered.
  Override per tool in `api_keys.json`: `"tool_timeouts": {"dev_agent": 600}`.
- **Parallel tool calls.** Several tools in one turn now run at the same time.
- **GoAway handling.** When Google is about to rotate the session, Jarvis
  reconnects at the next quiet moment with the resumption handle: silently,
  no "reconnecting" spam in the log.
- Stall watchdog no longer fires while a long tool is legitimately running.
- Withdrawn tool calls (`tool_call_cancellation`) are respected.

## 2. Email: new `email` tool
Send (after review), draft to Gmail Drafts, read unread, inbox, search.
**Setup once:** `python setup_email.py`, using a Gmail *App Password*
(https://myaccount.google.com/apppasswords), not your normal password.

## 3. WhatsApp actually works: `plugins/_whatsapp_core.py`
`send_message.py` always tried to load this driver, but it didn't exist, so every
send was blind typing. Now:
- Saved number → `whatsapp://send` deep link opens *exactly* that chat, and
  it verifies the box emptied after Enter.
- Name only → searches, and only types if the chat header matches the name.
  Otherwise it refuses and asks you to save the number.

## 4. Contacts book: new `contacts` tool
"Save Sinan's number 98765 43210 and email sinan@…" → `memory/contacts.json`
(git-ignored). Email and WhatsApp resolve names here and never guess.

## 5. Confirm by voice
Sends, shutdowns and admin commands still show the HUD banner, but now you can
just say **"yes" / "send it"** or **"no" / "cancel"**. This is decided from *your*
microphone transcript, never from the model, so it can't confirm itself.
After you confirm, Jarvis tells you what actually happened.
Turn the review off: `plugin_config.messaging.confirm_before_send = false`,
`plugin_config.email.confirm_before_send = false`.

## 6. Admin rights: new `run_as_admin` tool
Shows the exact PowerShell command, waits for your OK, then runs only that
command through the normal Windows UAC prompt and reads the output back.
Disk-wiping and security-disabling commands are refused.

## 7. Skydive mode: new `skydive` tool + screen overlay
- **One call, whole plan:** the model sends every step at once (focus → click →
  type → wait_for…). Steps run locally on real controls from the accessibility
  tree, and the model only hears back at the end or on failure (with what *is*
  on screen so it can re-plan). Much fewer round trips than computer_control.
- **Watchable:** a ring and label show where it's about to click, with a step
  caption at the bottom and a "SKYDIVE · ESC ESC TO STOP" pill on top
  (`gui/annotator.py`, click-through and hidden from screenshots).
- **You're in charge:** press **Esc twice**, or just move the mouse, and it stops.
- **Live view:** "watch my screen" streams the screen into Gemini Live
  (~1 fps, only when it changes, auto-off after 10 min).
- `mode='look'` reads the screen's controls as text: fast, no image.
- Click speed: `plugin_config.skydive.show_ms` (default 280).

## 8. Visuals
- Header status chip now breathes, shows the running tool with a timer
  ("THINKING · EMAIL 4s") and a sweeping progress bar, so slow tasks show
  progress instead of looking frozen.
- Your messages and Jarvis's replies sit on subtle cards in the log, so they
  stand apart from SYS lines.

## Not tested on your machine yet (this needs Windows + WhatsApp + your mic)
WhatsApp control names vary between WhatsApp versions. If a send says it
"could not find the message box", tell Claude what the log printed.

## 9. Clean holographic redesign (15 Dec 2026, evening)
New look based on your reference image:
- Header: thin **J.A.R.V.I.S.** wordmark with a stepped light line, a rounded
  status pill in plain English ("Processing · Drafting Email"), 12-hour clock.
- Panels: rounded glass, thin wide-spaced titles (SYSTEM STATUS, NETWORK,
  TASKS, CONVERSATION). Status panel and the shortcut footer are hidden
  (still built, so nothing else breaks).
- Left: large CPU / Memory rings, smooth network graph with live ↓/↑ speeds
  and a CONNECTED light.
- Centre: new reactor (`gui/jarvis_core.py`): rings, tick scales, segmented
  bands and a bright core, with a voice waveform running through it, plus
  "L I S T E N I N G" beneath. Rings speed up while processing; the inner
  bands turn amber while processing and ice-white while speaking; muted = red.
- Right: "You" / "J.A.R.V.I.S." messages with a blue accent bar on Jarvis's
  replies; pill input "Speak or type, sir…" with + to attach (or drop a
  file on it), a small stop button and a big glowing mic orb.
- Palette in `gui/theme.py` (class C). Your colour picker still re-tints it.
- The old looks are one tap away: CONTROLS → "HUD: JARVIS REACTOR" cycles
  reactor → animated face → 3-D core. Saved under the new `hud_look` key.
Originals of hud.py, theme.py, style.py and config_manager.py were added to
`_backup_pre_upgrade/`.

## 10. Crimson Protocol (all-hands mode)
Say **"Activate Crimson Protocol"** (or "go crimson", "red alert", "battle mode"),
press **F9**, or use CONTROLS → CRIMSON PROTOCOL. **"Stand down"** turns it off.
- Whole interface turns red with an engage sequence: flash, shockwaves, a
  scan line, "CRIMSON PROTOCOL · ENGAGED", and typed boot lines. Your desktop
  edges pulse red for a moment (`gui/annotator.py`).
- Reactor spins ~2x faster; centre reads "ENGAGED"; the pill says
  "Crimson Protocol · Engaged".
- Behaviour (`actions/crimson_protocol.py`, `main.py set_crimson`): tactical
  one-line replies, acts without clarifying questions, chains work with
  Skydive, live screen feed ON (up to 30 min) and Jarvis calls out errors or
  alerts it sees, Skydive clicks at full speed, tool time limits doubled.
- Kept on purpose: confirmations for sending, deleting, admin and shutdown
  (answer them with one word by voice).

## 11. Pro HUD panels + Jarvis fonts
- Wordmark in **Michroma** (the wide JARVIS lettering) with glow + subtitle;
  figures in **Orbitron**, labels in **Rajdhani** — bundled in `gui/fonts`
  (SIL Open Font Licence, files included).
- Panels: numbered headers, corner brackets, grid texture, travelling edge
  light, live dots. Gauges: tick dials, glowing arc + head, turning inner ring.
  Network: scanning graph + peak. Tasks: radar STANDBY. Mic: orbiting arcs.
- SETUP / CONTROLS drawers: HUD buttons with matching icons (TechButton),
  opened under their own button.

## 12. API key pool with instant failover
SETUP → **API KEYS (GEMINI · OPENAI)**: add many keys per provider, name
them, test (uses no quota), reorder, switch off. Top = used first.
- When the key in use returns a limit (429) or is refused, Jarvis rests it and
  retries the SAME request on the next key immediately (`core/keypool.py`).
  Text calls, background work and Live voice all do this; Live reconnects on
  the next key with no wait (the conversation restarts fresh on a new key).
- Rest times: ~1 min first time, 1 h if it hits the limit again within 10 min,
  12 h for OpenAI "insufficient_quota". The panel shows ACTIVE / READY /
  RESTING (countdown) / INVALID / OFF.
- OpenAI keys are used whenever an OpenAI endpoint is set up in
  ENGINE & PROVIDERS (api.openai.com). Keys are stored in
  config/api_keys.json (git-ignored).
