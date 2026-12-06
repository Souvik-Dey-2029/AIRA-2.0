"""Optional Service Integrations Registry for AIRA.

Adapted from JARVIS core/integrations.py (Copyright (c) 2026 FatihMakes, CC BY-NC 4.0).
Tracks enable/disable state, connection status, permission descriptions,
test_connection, and disconnect without requiring credentials for local desktop automation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional


@dataclass
class IntegrationInfo:
    id: str
    name: str
    mode: str  # "desktop", "browser", "api"
    enabled: bool
    connected: bool
    permission_description: str
    error: Optional[str] = None


class IntegrationRegistry:
    def __init__(self) -> None:
        self._items: Dict[str, IntegrationInfo] = {
            "windows_desktop": IntegrationInfo(
                id="windows_desktop",
                name="Windows Desktop Automation",
                mode="desktop",
                enabled=True,
                connected=True,
                permission_description="Launch, focus, and manage local Windows apps and windows.",
            ),
            "browser_automation": IntegrationInfo(
                id="browser_automation",
                name="Browser Automation (Playwright)",
                mode="browser",
                enabled=True,
                connected=True,
                permission_description="Open tabs, navigate URLs, read pages, and control media.",
            ),
            "whatsapp_desktop": IntegrationInfo(
                id="whatsapp_desktop",
                name="WhatsApp Desktop",
                mode="desktop",
                enabled=True,
                connected=False,
                permission_description="Draft and send messages via WhatsApp Desktop with confirmation.",
            ),
            "whatsapp_business": IntegrationInfo(
                id="whatsapp_business",
                name="WhatsApp Business (Meta Cloud API)",
                mode="api",
                enabled=False,
                connected=False,
                permission_description="Send messages via official Meta Cloud API (requires business credentials).",
            ),
        }
        self._testers: Dict[str, Callable[[], tuple[bool, str]]] = {}

    def list_all(self) -> List[IntegrationInfo]:
        return list(self._items.values())

    def set_enabled(self, integration_id: str, enabled: bool) -> bool:
        item = self._items.get(integration_id)
        if not item:
            return False
        item.enabled = enabled
        if not enabled:
            item.connected = False
        return True

    def register_tester(self, integration_id: str, fn: Callable[[], tuple[bool, str]]) -> None:
        self._testers[integration_id] = fn

    def test_connection(self, integration_id: str) -> tuple[bool, str]:
        item = self._items.get(integration_id)
        if not item:
            return False, f"Unknown integration '{integration_id}'."
        if not item.enabled:
            return False, f"{item.name} is disabled."
        tester = self._testers.get(integration_id)
        if tester:
            ok, msg = tester()
            item.connected = ok
            item.error = None if ok else msg
            return ok, msg
        return item.connected, "Ready" if item.connected else "Not configured"

    def disconnect(self, integration_id: str) -> bool:
        item = self._items.get(integration_id)
        if not item:
            return False
        item.connected = False
        item.error = None
        return True
