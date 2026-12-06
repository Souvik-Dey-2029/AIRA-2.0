# AIRA Windows Desktop & Browser Automation Engine

Local loopback (`127.0.0.1:8765`) Python automation service for AIRA, separating:
- **`BrowserAutomation`** (`browser_controller.py`, `whatsapp_controller.py`): Persistent Chromium via Playwright, tab reuse, DOM/accessibility locators, and verified HTML5 video search/ranking/playback/controls.
- **`WindowsDesktopAutomation`** (`windows_apps.py`, `whatsapp_desktop.py`, `notepad_controller.py`, `file_manager.py`, `desktop_controller.py`, `call_assistant.py`): Windows UI Automation (UIA) first via `pywinauto` with Win32 fallback, dynamic installed app discovery, WhatsApp Desktop adapter, dedicated Notepad workflow, scoped file manager, cross-app clipboard transfer, scoped terminal/CLI commands, and opt-in experimental `CallAssistantMode`.

## Quick Start on Windows

1. Start the AIRA Node.js backend:
   ```powershell
   npm install
   npm run dev
   ```
2. In a second PowerShell terminal, launch the local Python automation service:
   ```powershell
   .\automation\start_windows.ps1
   ```
   The startup script automatically:
   - Creates `automation\.venv` and installs `automation\requirements.txt` (`fastapi`, `uvicorn`, `pydantic`, `playwright`, `pyautogui`, `pyperclip`, `send2trash`, `pywinauto`, `httpx`)
   - Installs Chromium for Playwright
   - Generates a user-only local bridge secret in `.aira-local\bridge-secret.json` (git-ignored) read automatically by both Python and Node.js — **no manual token pasting required**, and completely separate from `GEMINI_API_KEY`

### Optional Dependency (Experimental `CallAssistantMode` Only)
```powershell
.\automation\.venv\Scripts\pip.exe install sounddevice
```
`CallAssistantMode` is **disabled by default** and never installs or bundles virtual audio drivers. If you wish to experiment with call audio routing, install a user-chosen virtual cable (such as VB-Cable) separately and run `call_assistant_list_devices` and `call_assistant_test_routing`.

## Security & Permission Boundaries
- Binds strictly to `127.0.0.1` with constant-time `X-Aira-Local-Token` verification.
- Never exposes the local automation token to browser JavaScript or mixes it with `GEMINI_API_KEY`.
- Never executes arbitrary LLM-generated shell, PowerShell, Python, or JS commands.
- Scoped file operations are confined to `Desktop`, `Documents`, and `Downloads` (extra folders require `AIRA_EXTRA_FILE_ROOTS` or explicit approval), with browser cookies, credentials, private keys, and system folders hard-blocked.
- Redacted structured audit logs (`logging_utils.py`) scrub tokens, secrets, passwords, and message bodies.

## Running Automated Tests
```bash
python3 -m unittest discover -s automation/tests -v
```

## Manual Windows Acceptance Checklist
Run the following end-to-end checks on a physical Windows 11/10 PC after starting both Node.js (`npm run dev`) and Python (`.\automation\start_windows.ps1`):
1. **Local Bridge Auth**: Confirm `GET http://localhost:3000/api/desktop/health` reports `bridgeOnline: true` without manually setting `AIRA_AUTOMATION_TOKEN`, and confirm direct unauthenticated `POST http://127.0.0.1:8765/execute` returns `401`.
2. **WhatsApp Desktop vs Web**:
   - Say `"Open WhatsApp"` / `"WhatsApp Desktop kholo"` -> launches installed WhatsApp Desktop (never silently opens browser Web) and asks `"WhatsApp mein kya karu abhi?"`.
   - Say `"Open WhatsApp Web"` -> opens `web.whatsapp.com` in Playwright browser.
   - Search a duplicate contact name -> AIRA lists matches with masked phone suffix / group label before opening.
   - Draft a message -> appears in composer without sending; confirm `"Yes, send it"` -> sends once and verifies delivery.
   - Request a voice/video call -> asks confirmation first; verify mute/end call controls.
3. **Notepad Workflow**:
   - Say `"Notepad kholo"` -> launches Notepad and asks `"Notepad khol diya. Kya likhna hai?"`.
   - Dictate text -> pastes reliably via clipboard without auto-saving.
   - Try closing unsaved tab -> asks confirmation.
   - Say `"Save it on Desktop as notes.txt"` -> saves and verifies disk contents; retry saving same name -> asks overwrite confirmation.
4. **Verified Video Playback**:
   - Say `"YouTube par Arijit Singh ka Tum Hi Ho chalao"` -> searches, ranks results, opens video, clicks Play if needed, verifies `<video>` `readyState >= 2`, `paused === false`, and `currentTime` advancing before confirming playback.
   - Test `"Pause"`, `"Resume"`, `"10 second aage karo"`, `"Volume 40%"`, `"Fullscreen"`, `"Close video tab"`.
5. **Windows Apps & Cross-App Clipboard**:
   - Say `"Open Antigravity"` (IDE) vs `"Open Antigravity CLI"` vs `"Open terminal in my project"`.
   - Copy/paste text from chat or Notepad into Antigravity via `clipboard_transfer` and verify target window focus + paste.
6. **Scoped File Manager**:
   - List/search/create/move a file inside `Desktop` or `Documents`, confirm deletion sends to Recycle Bin, and verify `C:\Windows\System32` or `.env` access is denied.
7. **Experimental `CallAssistantMode`**:
   - Confirm disabled by default; list devices, run pre-call routing test, verify mandatory AI disclosure prompt and immediate stop + notify Souvik if participant declines.
