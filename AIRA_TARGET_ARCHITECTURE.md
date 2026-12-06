# AIRA Target Architecture (Unified Automation & Memory Engine)

## 1. Preservation Principles
AIRA's existing identity and user experience remain untouched:
- **Frontend**: React 19 + TypeScript + Three.js (`ParticleOrbScene`, `ConversationUI`, `ResponsePanel`, `SettingsModal`).
- **Personality & Voices**: Existing AIRA system prompts, modes (`ASSISTANT`, `FRIEND`, `GIRLFRIEND`, `PROFESSIONAL`, `CREATOR`, `CUSTOM`), and two voices (`Aoede`, `Kore`).
- **Voice & TTS**: Gemini Live (`gemini-3.1-flash-live-preview`) + browser `speechSynthesis` fallback + Web Speech API wake word (`WakeWordService`).
- **Backend Bridge**: `server.ts` (Express + WS) ↔ `server-automation-bridge.ts` (`LocalDesktopBridge` with `X-Aira-Local-Token`) ↔ `automation/server.py` (FastAPI on `127.0.0.1:8765`).

## 2. Unified Backend Architecture (`automation/`)
The Python FastAPI service (`automation/server.py`) is extended with modular subsystems:

- `automation/lifecycle/` — **Windows Application Lifecycle & Process Manager**:
  - Process/window discovery, instance reuse, graceful `WM_CLOSE`, bounded wait, hung-process detection, unsaved-work prompt handling, and authorized force-termination.
- `automation/security/` — **Safety, Permissions & Undo**:
  - Risk tiers (`LOW`, `MEDIUM`, `HIGH`), confirmation gates, global pause/stop switch, task cancellation, and reversible `UndoManager`.
- `automation/memory/` — **Unified Memory Engine**:
  - SQLite-backed (`~/.aira/memory.db`) + JSON export/import:
    - **Short-term**: current conversation, active app/browser context, task state.
    - **Long-term**: user preferences, approved facts, frequent apps, project context.
    - **Episodic**: completed tasks, action outcomes, errors & recovery history.
    - **Semantic**: keyword/relevance-scored knowledge retrieval (no blind full-dump injection).
- `automation/providers/` — **Local LLM Provider Abstraction**:
  - `BaseLLMProvider`, `OllamaProvider`, `OpenAICompatibleProvider`, `MockLLMProvider`, `ProviderRegistry`.
  - No local model installed in this phase; `MockLLMProvider` validates the orchestration loop.
- `automation/agent/` — **Agent Orchestration & Tool Execution**:
  - `ToolRegistry` (explicit schemas + argument validation, no arbitrary `exec`/`shell=True`), `AgentOrchestrator` (intent → memory retrieval → plan → confirmation check → execute → verify → episodic memory), cancellation, and retry/recovery.
- `automation/integrations/` — **Optional Integrations**:
  - `IntegrationRegistry` (enable/disable, status, test connection, disconnect) for WhatsApp Desktop (UIA), WhatsApp Business (Meta Cloud API), Browser Automation, Windows Desktop Automation, Gmail, Google Calendar, Google Drive.
- `automation/system/` — **Safe System Control & Telemetry**:
  - Volume, battery, network/Wi-Fi/Bluetooth status, system info (CPU/RAM/disk).

## 3. Request & Tool Execution Flow
1. **AIRA Conversation Input** (Voice via `/ws/live` or Text via `/api/chat`).
2. **Intent & Tool Routing** (`server.ts` → `LocalDesktopBridge` → `automation/server.py`).
3. **Agent Orchestrator** (`automation/agent/`):
   - Retrieves relevant context from `MemoryEngine`.
   - Selects/validates registered tool(s) via `ToolRegistry`.
   - Checks `SecurityGate` (Low/Medium/High risk) and pauses for user confirmation if required.
   - Executes via `CommandExecutionQueue` (single-flight lock, dedup, timeout, interruptible).
   - Verifies actual post-condition (e.g., process terminated, file written, message visible).
   - Logs outcome to `StructuredAuditLogger` (redacted) and `EpisodicMemory`.
4. **Response Returned to AIRA** → Spoken/displayed using AIRA's existing voice & UI.
