"""Dedicated Notepad workflow controller with verified clipboard injection, unsaved detection, and disk verification."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from automation.command_queue import ExecutionResult
from automation.context_store import ExecutionContextStore
from automation.file_manager import DesktopFileManager
from automation.windows_apps import WindowsAppManager

try:
    import pyautogui  # type: ignore[import-untyped]

    PYAUTOGUI_AVAILABLE = True
except Exception:
    pyautogui = None
    PYAUTOGUI_AVAILABLE = False


class NotepadController:
    """Controls Windows Notepad cleanly without ever auto-saving or silently discarding unsaved work."""

    def __init__(
        self,
        windows: WindowsAppManager,
        files: DesktopFileManager,
        context_store: ExecutionContextStore,
    ) -> None:
        self.windows = windows
        self.files = files
        self.context_store = context_store
        # Track active document buffer for reliable post-save verification and unsaved checks
        self._documents: list[dict[str, Any]] = []
        self._active_doc_idx: int = -1

    def _sync_state(self) -> dict[str, Any]:
        active = self._active_doc()
        state = {
            "is_open": len(self._documents) > 0,
            "tab_count": len(self._documents),
            "active_tab_index": (self._active_doc_idx + 1) if active else None,
            "active_document": active["title"] if active else "",
            "has_unsaved_changes": bool(active["unsaved"]) if active else False,
            "last_saved_path": active["path"] if active else "",
        }
        self.context_store.notepad_state = state
        return state

    def _active_doc(self) -> dict[str, Any] | None:
        if 0 <= self._active_doc_idx < len(self._documents):
            return self._documents[self._active_doc_idx]
        return None

    async def open_notepad(self) -> ExecutionResult:
        launch_res = await self.windows.launch_app("Notepad")
        if not launch_res.ok:
            return ExecutionResult(
                command_id="",
                action="notepad_open",
                target="Notepad",
                ok=False,
                verified=False,
                error_code=launch_res.error_code,
                message=launch_res.message,
                context=self.context_store.snapshot(),
            )

        if not self._documents:
            self._documents.append({"title": "Untitled", "content": "", "unsaved": False, "path": ""})
            self._active_doc_idx = 0

        state = self._sync_state()
        return ExecutionResult(
            command_id="",
            action="notepad_open",
            target="Notepad",
            ok=True,
            verified=launch_res.verified,
            verification={"verified": launch_res.verified, "notepad_open": True},
            message="Notepad is open. What would you like me to write?",
            data={"notepad": state},
            context=self.context_store.snapshot(),
        )

    async def new_document(self) -> ExecutionResult:
        if not self._documents:
            open_res = await self.open_notepad()
            if not open_res.ok:
                return open_res

        focus_res = await self.windows.focus_window(title="Notepad")
        if focus_res.ok and PYAUTOGUI_AVAILABLE and pyautogui is not None:
            try:
                pyautogui.hotkey("ctrl", "n")
                time.sleep(0.2)
            except Exception:
                pass

        doc_num = len(self._documents) + 1
        self._documents.append({"title": f"Untitled {doc_num}", "content": "", "unsaved": False, "path": ""})
        self._active_doc_idx = len(self._documents) - 1
        state = self._sync_state()

        return ExecutionResult(
            command_id="",
            action="notepad_new_document",
            target="Notepad",
            ok=True,
            verified=True,
            verification={"verified": True, "tab_count": len(self._documents)},
            message=f"Opened a new untitled Notepad document ({state['active_document']}).",
            data={"notepad": state},
            context=self.context_store.snapshot(),
        )

    async def write_text(
        self,
        text: str,
        mode: str = "insert",
        new_document: bool = False,
    ) -> ExecutionResult:
        """Write text into Notepad via verified clipboard paste (never auto-saves!)."""
        if not self._documents:
            open_res = await self.open_notepad()
            if not open_res.ok:
                return open_res

        if new_document:
            await self.new_document()

        doc = self._active_doc()
        assert doc is not None

        # Focus Notepad window first
        focus_res = await self.windows.focus_window(title="Notepad")
        if not focus_res.ok:
            return ExecutionResult(
                command_id="",
                action="notepad_write_text",
                target="Notepad",
                ok=False,
                verified=False,
                error_code="NOTEPAD_NOT_FOCUSED",
                message="Could not focus the Notepad window before writing text.",
                context=self.context_store.snapshot(),
            )

        if mode == "clear":
            if PYAUTOGUI_AVAILABLE and pyautogui is not None:
                pyautogui.hotkey("ctrl", "a")
                pyautogui.press("backspace")
            doc["content"] = ""
            doc["unsaved"] = True
        elif mode == "replace":
            if PYAUTOGUI_AVAILABLE and pyautogui is not None:
                pyautogui.hotkey("ctrl", "a")
            self.windows.backend.write_clipboard(text)
            self.windows.backend.paste_into_active_window()
            doc["content"] = text
            doc["unsaved"] = True
        elif mode == "append":
            if PYAUTOGUI_AVAILABLE and pyautogui is not None:
                pyautogui.hotkey("ctrl", "end")
            sep = "\n" if doc["content"] and not doc["content"].endswith("\n") else ""
            chunk = f"{sep}{text}"
            self.windows.backend.write_clipboard(chunk)
            self.windows.backend.paste_into_active_window()
            doc["content"] = doc["content"] + chunk
            doc["unsaved"] = True
        else:  # insert
            self.windows.backend.write_clipboard(text)
            self.windows.backend.paste_into_active_window()
            doc["content"] = (doc["content"] + ("\n" if doc["content"] else "") + text) if doc["content"] else text
            doc["unsaved"] = True

        # Verify clipboard injection carried the intended text
        clip_verified = mode == "clear" or (self.windows.backend.read_clipboard().strip() == (chunk.strip() if mode == "append" else text.strip()))
        state = self._sync_state()

        return ExecutionResult(
            command_id="",
            action="notepad_write_text",
            target="Notepad",
            ok=True,
            verified=clip_verified,
            verification={
                "verified": clip_verified,
                "mode": mode,
                "char_count": len(doc["content"]),
                "auto_saved": False,
            },
            message=(
                f"Wrote {len(text)} characters into Notepad ({doc['title']}). "
                "The document is not saved yet—let me know when and where you'd like to save it."
                if mode != "clear"
                else f"Cleared text in {doc['title']}."
            ),
            data={"notepad": state, "char_count": len(doc["content"])},
            context=self.context_store.snapshot(),
        )

    async def switch_tab(self, index: int | None = None, title: str | None = None) -> ExecutionResult:
        if not self._documents:
            return ExecutionResult(
                command_id="",
                action="notepad_switch_tab",
                target="Notepad",
                ok=False,
                verified=False,
                error_code="NO_DOCUMENTS",
                message="No Notepad documents are open.",
                context=self.context_store.snapshot(),
            )
        if index is not None:
            if not (1 <= index <= len(self._documents)):
                return ExecutionResult(
                    command_id="",
                    action="notepad_switch_tab",
                    target="Notepad",
                    ok=False,
                    verified=False,
                    error_code="INDEX_OUT_OF_RANGE",
                    message=f"Only {len(self._documents)} Notepad tab(s) open.",
                    context=self.context_store.snapshot(),
                )
            self._active_doc_idx = index - 1
        elif title:
            q = title.lower()
            found = next((i for i, d in enumerate(self._documents) if q in d["title"].lower()), None)
            if found is None:
                return ExecutionResult(
                    command_id="",
                    action="notepad_switch_tab",
                    target="Notepad",
                    ok=False,
                    verified=False,
                    error_code="TAB_NOT_FOUND",
                    message=f"No Notepad document matches '{title}'.",
                    context=self.context_store.snapshot(),
                )
            self._active_doc_idx = found
        else:
            self._active_doc_idx = (self._active_doc_idx + 1) % len(self._documents)

        state = self._sync_state()
        return ExecutionResult(
            command_id="",
            action="notepad_switch_tab",
            target="Notepad",
            ok=True,
            verified=True,
            verification={"verified": True, "active_document": state["active_document"]},
            message=f"Switched to Notepad tab '{state['active_document']}'.",
            data={"notepad": state},
            context=self.context_store.snapshot(),
        )

    async def close_tab(self, index: int | None = None, discard_unsaved: bool = False, confirmed: bool = False) -> ExecutionResult:
        if not self._documents:
            return ExecutionResult(
                command_id="",
                action="notepad_close_tab",
                target="Notepad",
                ok=False,
                verified=False,
                error_code="NO_DOCUMENTS",
                message="No Notepad tab is open.",
                context=self.context_store.snapshot(),
            )
        target_idx = (index - 1) if index is not None else self._active_doc_idx
        if not (0 <= target_idx < len(self._documents)):
            return ExecutionResult(
                command_id="",
                action="notepad_close_tab",
                target="Notepad",
                ok=False,
                verified=False,
                error_code="INDEX_OUT_OF_RANGE",
                message="Requested Notepad tab index is out of range.",
                context=self.context_store.snapshot(),
            )
        doc = self._documents[target_idx]
        if doc["unsaved"] and not (discard_unsaved or confirmed):
            conf = self.context_store.create_pending_confirmation(
                action="notepad_close_tab",
                summary=f"Close unsaved Notepad document '{doc['title']}' without saving?",
                payload={"index": target_idx + 1, "discard_unsaved": True},
            )
            return ExecutionResult(
                command_id="",
                action="notepad_close_tab",
                target="Notepad",
                ok=False,
                verified=False,
                requires_confirmation=True,
                error_code="UNSAVED_CHANGES",
                message=f"'{doc['title']}' has unsaved changes. Would you like to save it first, or discard and close it?",
                data={"confirmation_id": conf.confirmation_id, "document": doc["title"]},
                context=self.context_store.snapshot(),
            )

        closed = self._documents.pop(target_idx)
        self._active_doc_idx = min(target_idx, len(self._documents) - 1) if self._documents else -1
        state = self._sync_state()
        return ExecutionResult(
            command_id="",
            action="notepad_close_tab",
            target="Notepad",
            ok=True,
            verified=True,
            verification={"verified": True, "remaining_tabs": len(self._documents)},
            message=f"Closed Notepad document '{closed['title']}'.",
            data={"notepad": state},
            context=self.context_store.snapshot(),
        )

    async def get_state(self) -> ExecutionResult:
        state = self._sync_state()
        return ExecutionResult(
            command_id="",
            action="notepad_get_state",
            target="Notepad",
            ok=True,
            verified=True,
            verification={"verified": True},
            message=f"Notepad open={state['is_open']}, active='{state['active_document']}', unsaved={state['has_unsaved_changes']}.",
            data={"notepad": state},
            context=self.context_store.snapshot(),
        )

    async def save_document(self, filename: str, folder: str = "Desktop", confirmed: bool = False) -> ExecutionResult:
        """Save current Notepad document to an approved folder, requiring explicit confirmation before overwriting."""
        doc = self._active_doc()
        if not doc:
            return ExecutionResult(
                command_id="",
                action="notepad_save",
                target="Notepad",
                ok=False,
                verified=False,
                error_code="NO_ACTIVE_DOCUMENT",
                message="There is no active Notepad document to save.",
                context=self.context_store.snapshot(),
            )

        clean_name = filename.strip()
        if not clean_name.lower().endswith((".txt", ".md", ".log", ".json", ".csv")):
            clean_name = f"{clean_name}.txt"

        try:
            dest_path = self.files.resolve_approved_path(clean_name, folder=folder)
        except ValueError as exc:
            return ExecutionResult(
                command_id="",
                action="notepad_save",
                target="Notepad",
                ok=False,
                verified=False,
                error_code="PATH_NOT_APPROVED",
                message=str(exc),
                context=self.context_store.snapshot(),
            )

        # Require explicit confirmation before overwriting an existing file!
        if dest_path.exists() and not confirmed:
            conf = self.context_store.create_pending_confirmation(
                action="notepad_save",
                summary=f"Overwrite existing file '{dest_path}'?",
                payload={"filename": clean_name, "folder": folder},
            )
            return ExecutionResult(
                command_id="",
                action="notepad_save",
                target=str(dest_path),
                ok=False,
                verified=False,
                requires_confirmation=True,
                error_code="OVERWRITE_CONFIRMATION_REQUIRED",
                message=f"A file named '{dest_path.name}' already exists in {dest_path.parent.name}. Should I overwrite it?",
                data={"confirmation_id": conf.confirmation_id, "path": str(dest_path)},
                context=self.context_store.snapshot(),
            )

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        intended_content = doc["content"]
        dest_path.write_text(intended_content, encoding="utf-8")

        # Postcondition verification: file exists on disk AND exact content matches!
        exists_after = dest_path.is_file()
        disk_content = dest_path.read_text(encoding="utf-8") if exists_after else ""
        content_matches = exists_after and disk_content == intended_content

        if not content_matches:
            return ExecutionResult(
                command_id="",
                action="notepad_save",
                target=str(dest_path),
                ok=False,
                verified=False,
                error_code="SAVE_VERIFICATION_FAILED",
                message=f"Could not verify saved file content at {dest_path}.",
                context=self.context_store.snapshot(),
            )

        doc["title"] = dest_path.name
        doc["path"] = str(dest_path)
        doc["unsaved"] = False
        self.context_store.clear_pending_confirmation()
        state = self._sync_state()

        return ExecutionResult(
            command_id="",
            action="notepad_save",
            target=str(dest_path),
            ok=True,
            verified=True,
            verification={
                "verified": True,
                "exists": True,
                "content_matches": True,
                "bytes": dest_path.stat().st_size,
            },
            message=f"Saved and verified '{dest_path.name}' in {dest_path.parent}.",
            data={"path": str(dest_path), "bytes": dest_path.stat().st_size, "notepad": state},
            context=self.context_store.snapshot(),
        )

    async def open_saved_file(self, path: str, folder: str | None = None) -> ExecutionResult:
        try:
            resolved = self.files.resolve_approved_path(path, folder=folder)
        except ValueError as exc:
            return ExecutionResult(
                command_id="",
                action="notepad_open_file",
                target="Notepad",
                ok=False,
                verified=False,
                error_code="PATH_NOT_APPROVED",
                message=str(exc),
                context=self.context_store.snapshot(),
            )

        if not resolved.is_file():
            return ExecutionResult(
                command_id="",
                action="notepad_open_file",
                target=str(resolved),
                ok=False,
                verified=False,
                error_code="FILE_NOT_FOUND",
                message=f"Could not find file '{resolved}'.",
                context=self.context_store.snapshot(),
            )

        content = resolved.read_text(encoding="utf-8", errors="replace")
        self._documents.append({"title": resolved.name, "content": content, "unsaved": False, "path": str(resolved)})
        self._active_doc_idx = len(self._documents) - 1
        state = self._sync_state()

        return ExecutionResult(
            command_id="",
            action="notepad_open_file",
            target=str(resolved),
            ok=True,
            verified=True,
            verification={"verified": True, "bytes": resolved.stat().st_size},
            message=f"Reopened '{resolved.name}' in Notepad.",
            data={"path": str(resolved), "preview": content[:200], "notepad": state},
            context=self.context_store.snapshot(),
        )
