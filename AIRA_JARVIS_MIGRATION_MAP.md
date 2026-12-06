# AIRA ← JARVIS Complete Migration Matrix

## Decision Legend
1. **MIGRATE AS-IS**: Direct migration with minimal/no changes.
2. **MIGRATE WITH ADAPTATION**: Core logic migrated and adapted to AIRA's FastAPI/async architecture.
3. **REIMPLEMENT USING AIRA ARCHITECTURE**: Capability reimplemented cleanly on AIRA's existing modules.
4. **MERGE WITH EXISTING AIRA MODULE**: Combined into an existing AIRA module.
5. **OPTIONAL PLUGIN**: Migrated as an optional, toggleable integration.
6. **EXCLUDE — DUPLICATE**: AIRA already has a superior/equivalent implementation.
7. **EXCLUDE — OBSOLETE**: Unused, broken, or superseded.
8. **EXCLUDE — JARVIS UI OR IDENTITY**: PyQt6 GUI, avatar, male identity, onboarding, or dashboard.
9. **EXCLUDE — LICENSE OR PLATFORM INCOMPATIBILITY**: Incompatible or out-of-scope platform/hardware dependency.

---

## Core (`core/`)
| JARVIS source path | Purpose | Dependencies | Existing AIRA equivalent | Decision | Destination path | Verification |
|---|---|---|---|---|---|---|
| `core/confirm.py` | Confirmation gates & risk tiers | threading | `automation/validator.py` | MIGRATE WITH ADAPTATION | `automation/security/confirm.py` | Unit tests |
| `core/undo.py` | Reversible action stack | pathlib | None | MIGRATE WITH ADAPTATION | `automation/security/undo.py` | Unit tests |
| `core/outcome.py` | Structured action outcome helpers | None | `automation/command_queue.py` (`ExecutionResult`) | MERGE WITH EXISTING AIRA MODULE | `automation/command_queue.py` | Unit tests |
| `core/integrations.py` | Optional service integration registry | `memory/config_manager.py` | None | MIGRATE WITH ADAPTATION | `automation/integrations/registry.py` | Unit tests |
| `core/platform_adapter.py` | OS-specific app/URL/notification ops | `pywinauto`, `win10toast` | `automation/windows_apps.py` | MERGE WITH EXISTING AIRA MODULE | `automation/lifecycle/` | Unit tests |
| `core/tasks/engine.py`, `brain.py`, `tools.py`, `store.py` | Task orchestration & planning | `core.gemini` | `automation/engine.py` | MIGRATE WITH ADAPTATION | `automation/agent/orchestrator.py` | Unit tests (mock LLM) |
| `core/screenact.py`, `core/screenview.py` | Screen capture & UI element inspection | `mss`, `pillow`, `pywinauto` | `automation/windows_apps.py` | MIGRATE WITH ADAPTATION | `automation/desktop/screen.py` | Unit tests |
| `core/gemini.py`, `core/llm_client.py` | Gemini Live & LLM client | `google-genai` | `server.ts` | EXCLUDE — DUPLICATE | — | AIRA `server.ts` preserved |
| `core/tts.py`, `core/stt.py`, `core/wake_word.py`, `core/echo.py` | Voice, STT, wake word | `sounddevice`, `piper` | `src/services/live-session.ts`, `wake-word.ts` | EXCLUDE — DUPLICATE | — | AIRA voice/TTS preserved |
| `core/avatar.py`, `avatar_mesh.py`, `viseme.py`, `face_model.obj`, `design_tokens.py` | 3D PyQt6 avatar & tokens | `PyQt6`, `numpy` | `src/components/ParticleOrbScene.tsx` | EXCLUDE — JARVIS UI OR IDENTITY | — | AIRA Three.js orb preserved |
| `core/updater.py`, `installer.py`, `cloud.py`, `drive_sync.py`, `tls.py` | JARVIS self-updater & cloud sync | `cryptography` | None | EXCLUDE — OBSOLETE | — | Out of scope for AIRA |

## Actions (`actions/`)
| JARVIS source path | Purpose | Dependencies | Existing AIRA equivalent | Decision | Destination path | Verification |
|---|---|---|---|---|---|---|
| `actions/open_app.py`, `actions/desktop.py` | App launch & window control | `pywinauto`, `pygetwindow` | `automation/windows_apps.py` | REIMPLEMENT USING AIRA ARCHITECTURE | `automation/lifecycle/manager.py` | Notepad lifecycle tests |
| `actions/computer_control.py` | Mouse, keyboard, clipboard | `pyautogui`, `pyperclip` | `automation/desktop_controller.py` | MERGE WITH EXISTING AIRA MODULE | `automation/desktop_controller.py` | Unit tests |
| `actions/computer_settings.py`, `actions/system_monitor.py` | Volume, battery, CPU/RAM/disk | `psutil`, `pycaw` | None | MIGRATE WITH ADAPTATION | `automation/system/controller.py` | Unit tests |
| `actions/file_controller.py`, `actions/file_processor.py` | File ops & doc reading | `send2trash`, `pdfplumber` | `automation/file_manager.py` | MERGE WITH EXISTING AIRA MODULE | `automation/file_manager.py` | File op tests |
| `actions/browser_control.py`, `actions/web_search.py`, `actions/youtube_video.py` | Browser, search, YouTube | `playwright`, `ddgs` | `automation/browser_controller.py` | MERGE WITH EXISTING AIRA MODULE | `automation/browser_controller.py` | Browser tests |
| `actions/memory_tools.py` | Memory read/write tools | `memory_manager` | None | MIGRATE WITH ADAPTATION | `automation/memory/tools.py` | Memory tests |
| `actions/send_message.py` | Messaging action | `plugins/whatsapp.py` | `automation/whatsapp_desktop.py` | MERGE WITH EXISTING AIRA MODULE | `automation/whatsapp_desktop.py` | WhatsApp safety tests |
| `actions/dev_agent.py`, `actions/code_helper.py`, `actions/game_updater.py`, `actions/flight_finder.py`, `actions/weather_report.py`, `actions/reminder.py`, `actions/routines.py`, `actions/proactive.py`, `actions/rag.py` | Specialized/JARVIS-specific actions | Various | None | EXCLUDE — OBSOLETE | — | Can be added later as plugins |

## Plugins (`plugins/`)
| JARVIS source path | Purpose | Dependencies | Existing AIRA equivalent | Decision | Destination path | Verification |
|---|---|---|---|---|---|---|
| `plugins/whatsapp.py` | Meta Cloud API + `wa.me` | `requests` | `automation/whatsapp_desktop.py` | MIGRATE WITH ADAPTATION | `automation/integrations/whatsapp_business.py` | Unit tests |
| `plugins/gmail.py` | Gmail OAuth integration | `google-api-python-client` | None | OPTIONAL PLUGIN | `automation/integrations/gmail.py` | Unit tests (mocked) |
| `plugins/calendar.py` | Google Calendar OAuth | `google-api-python-client` | None | OPTIONAL PLUGIN | `automation/integrations/calendar.py` | Unit tests (mocked) |
| `plugins/google_drive.py` | Google Drive OAuth | `google-api-python-client` | None | OPTIONAL PLUGIN | `automation/integrations/google_drive.py` | Unit tests (mocked) |
| `plugins/voice_switch.py`, `plugins/identity.py`, `plugins/updater.py`, `plugins/gesture_studio.py` | JARVIS voice/identity/UI | `PyQt6` | AIRA `SettingsModal.tsx` | EXCLUDE — JARVIS UI OR IDENTITY | — | Preserves AIRA voices/identity |

## Memory (`memory/`)
| JARVIS source path | Purpose | Dependencies | Existing AIRA equivalent | Decision | Destination path | Verification |
|---|---|---|---|---|---|---|
| `memory/memory_manager.py` | Categorized long-term memory + search | `json` | `localStorage` (frontend) | MIGRATE WITH ADAPTATION | `automation/memory/engine.py` | Memory persistence tests |
| `memory/config_manager.py` | Settings & API key management | `json` | `automation/config.py` | MERGE WITH EXISTING AIRA MODULE | `automation/config.py` | Config tests |

## Providers (`providers/`)
| JARVIS source path | Purpose | Dependencies | Existing AIRA equivalent | Decision | Destination path | Verification |
|---|---|---|---|---|---|---|
| `providers/base.py`, `registry.py`, `schema.py` | LLM provider interface & schema | `pydantic` | None | MIGRATE WITH ADAPTATION | `automation/providers/base.py` | Mock provider tests |
| `providers/llm_ollama.py`, `providers/llm_openai.py` | Ollama & OpenAI-compatible local LLM | `httpx` | None | MIGRATE WITH ADAPTATION | `automation/providers/` | Unit tests (mocked HTTP) |
| `providers/tts_*.py`, `providers/stt_whisper.py`, `providers/audio.py` | JARVIS local TTS/STT | `piper`, `elevenlabs` | AIRA Gemini Live + `speechSynthesis` | EXCLUDE — DUPLICATE | — | AIRA TTS/STT preserved |

## UI & Dashboard (`gui/`, `ui.py`, `ui_kit/`, `dashboard/`, `main.py`)
| JARVIS source path | Purpose | Dependencies | Existing AIRA equivalent | Decision | Destination path | Verification |
|---|---|---|---|---|---|---|
| `gui/*`, `ui.py`, `ui_kit/*`, `dashboard/*`, `main.py` | PyQt6 desktop HUD & web dashboard | `PyQt6`, `fastapi` | `src/*` (React + Three.js) | EXCLUDE — JARVIS UI OR IDENTITY | — | AIRA UI preserved |
