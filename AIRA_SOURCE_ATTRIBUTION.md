# AIRA Source Attribution & License Compliance

## Upstream Source Repository
- **Project**: MARK 56 — JARVIS (`JARVIS-Mark-LVII-main`)
- **Copyright**: Copyright (c) 2026 FatihMakes
- **License**: Creative Commons Attribution-NonCommercial 4.0 International (CC BY-NC 4.0)
- **Canonical License Text**: https://creativecommons.org/licenses/by-nc/4.0/legalcode

## Usage Terms
- **Non-Commercial**: Migrated and adapted modules from JARVIS are used strictly for personal, non-commercial use within AIRA.
- **Attribution**: Original authorship by FatihMakes is preserved in this document and in module-level provenance headers where JARVIS logic is adapted.
- **Exclusions**: JARVIS's PyQt6 UI (`gui/`, `ui.py`, `ui_kit/`), branding, male assistant identity, onboarding, and personal developer details are **excluded**.

## Provenance & Adapted Modules
| Destination in AIRA | JARVIS Source | Adaptation Summary |
|---|---|---|
| `automation/memory/` | `memory/memory_manager.py`, `memory/config_manager.py` | Adapted into SQLite + JSON-compatible unified memory engine (short-term, long-term, episodic, semantic) |
| `automation/security/` | `core/confirm.py`, `core/undo.py` | Adapted into tiered risk classification, confirmation gates, and reversible action undo stack |
| `automation/lifecycle/` | `actions/open_app.py`, `actions/desktop.py`, `core/platform_adapter.py` | Reimplemented/adapted into `WindowsAppLifecycleManager` with graceful close, hung detection, and process verification |
| `automation/providers/` | `providers/base.py`, `providers/llm_ollama.py`, `providers/llm_openai.py`, `providers/registry.py`, `providers/schema.py` | Adapted into local LLM provider abstraction (Ollama, OpenAI-compatible, Mock provider) |
| `automation/agent/` | `core/tasks/engine.py`, `core/tasks/brain.py`, `core/tasks/tools.py`, `core/outcome.py` | Adapted into AIRA's tool registry, planner, and verified execution orchestrator |
| `automation/integrations/` | `core/integrations.py`, `plugins/whatsapp.py`, `plugins/gmail.py`, `plugins/calendar.py`, `plugins/google_drive.py` | Adapted into optional, toggleable integrations with encrypted/local credential separation |
| `automation/system/` | `actions/computer_settings.py`, `actions/system_monitor.py` | Adapted into safe system control & telemetry (volume, brightness, battery, system info) |
