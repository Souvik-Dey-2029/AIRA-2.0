# AIRA Automation & Memory User Guide

## Overview
AIRA now includes a unified Windows automation, memory, and agent orchestration backend while preserving AIRA's existing frontend, personality, and two voices (`Aoede` and `Kore`).

## Capabilities
- **Windows Application Lifecycle** (`automation/lifecycle/`): Launch/reuse apps, focus, graceful close with process verification, and explicit confirmation before force-closing hung apps.
- **Memory Engine** (`automation/memory/`): SQLite-backed short-term, long-term, episodic, and relevance-scored semantic memory (`~/.aira/memory.db`), with automatic secret/token filtering and JSON export.
- **Agent Orchestration & Local LLM Interface** (`automation/agent/`, `automation/providers/`): Registered tool execution with schema validation, `MockLLMProvider` for testing, and `OllamaProvider` / `OpenAICompatibleProvider` ready for future local model configuration.
- **Safety & Undo** (`automation/security/`): Low/Medium/High risk tiers, confirmation gates, global pause/stop, and reversible action undo stack.
- **Optional Integrations** (`automation/integrations/`): Toggleable integrations for Windows Desktop, Browser Automation, WhatsApp Desktop, and WhatsApp Business.
