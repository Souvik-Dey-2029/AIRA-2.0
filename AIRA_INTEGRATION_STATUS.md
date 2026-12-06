# AIRA Integration Status

| Integration | Mode | Default State | Auth / Notes |
|---|---|---|---|
| `windows_desktop` | `desktop` | Enabled | Local `pywinauto` / `psutil` |
| `browser_automation` | `browser` | Enabled | Local Playwright persistent profile |
| `whatsapp_desktop` | `desktop` | Enabled | UIA-based; requires confirmation before send |
| `whatsapp_business` | `api` | Disabled | Optional Meta Cloud API; requires business credentials |

All new FastAPI endpoints (`/memory/facts`, `/memory/search`, `/memory/episodes`, `/security/status`, `/security/pause`, `/security/resume`, `/integrations`, `/integrations/{id}/toggle`, `/system/info`) require `X-Aira-Local-Token`.
