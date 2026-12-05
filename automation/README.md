# AIRA Local Python Desktop Automation Engine

Modular local Python service that gives AIRA real-time, voice-controlled browser and Windows desktop control via Playwright, FastAPI, PyAutoGUI, and PyWinAuto.

## Security & Architecture
- Binds strictly to `127.0.0.1:8765` (loopback only).
- Protected with optional shared local token via `AIRA_AUTOMATION_TOKEN` (`X-Aira-Local-Token` header).
- Executes **only** fixed, schema-validated actions (`automation/validator.py`) — never arbitrary LLM-generated code.
- Enforces single-flight sequential execution with command-ID idempotency, semantic deduplication, and instant interruption (`automation/command_queue.py`).
- Persists browser profile in `~/.aira/browser-profile` and reuses existing tabs by domain so repeated commands never spawn duplicate tabs.
- WhatsApp messaging always uses a two-step **prepare → explicit user confirm → send** workflow and refuses ambiguous contacts.

## Quick Start on Windows
```powershell
# Optional: set a shared local token in both this terminal and your .env file
$env:AIRA_AUTOMATION_TOKEN = "choose-a-local-secret"

# Install dependencies, Chromium, and start the service on 127.0.0.1:8765
.\automation\start_windows.ps1
```

## Manual Setup
```bash
python -m venv automation/.venv
# Windows: automation\.venv\Scripts\activate
pip install -r automation/requirements.txt
playwright install chromium
python -m automation.server
```

## Running Tests
```bash
python3 -m unittest discover -s automation/tests -v
```
