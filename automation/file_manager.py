"""Scoped Desktop File Manager with strict root confinement, sensitive-file blocking, and Recycle Bin deletion."""

from __future__ import annotations

import os
import shutil
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from automation.command_queue import ExecutionResult
from automation.config import AutomationConfig
from automation.context_store import ExecutionContextStore

try:
    from send2trash import send2trash  # type: ignore[import-untyped]

    SEND2TRASH_AVAILABLE = True
except Exception:
    send2trash = None
    SEND2TRASH_AVAILABLE = False

# Hard security deny-list: NEVER silently read browser profiles, cookies, keys, or credential stores
SENSITIVE_NAME_TOKENS = {
    "cookies",
    "login data",
    "web data",
    "local state",
    "key4.db",
    "logins.json",
    "id_rsa",
    "id_ed25519",
    ".env",
    "credentials",
    "secrets",
    "bridge-secret.json",
    "ntuser.dat",
}

SENSITIVE_EXTENSIONS = {
    ".pem",
    ".key",
    ".pfx",
    ".p12",
    ".kdbx",
    ".jks",
}

SENSITIVE_DIR_NAMES = {
    ".ssh",
    ".gnupg",
    ".aws",
    ".kube",
    "appdata",
    "programdata",
    "windows",
    "system32",
    ".aira-local",
}


class DesktopFileManager:
    """Manages local files strictly inside explicitly approved user folders (Desktop, Documents, Downloads)."""

    def __init__(self, config: AutomationConfig, context_store: ExecutionContextStore) -> None:
        self.config = config
        self.context_store = context_store
        self.approved_roots: list[Path] = [p.resolve() for p in config.default_file_roots]

    def add_approved_root(self, folder: Path) -> None:
        resolved = folder.expanduser().resolve()
        if resolved not in self.approved_roots:
            self.approved_roots.append(resolved)

    def _map_folder_alias(self, folder: str) -> Path:
        cleaned = (folder or "").strip()
        lower = cleaned.lower()
        alias_map = {
            "desktop": "Desktop",
            "डेस्कटॉप": "Desktop",
            "documents": "Documents",
            "docs": "Documents",
            "downloads": "Downloads",
        }
        if lower in alias_map:
            target_name = alias_map[lower]
            for root in self.approved_roots:
                if root.name.lower() == target_name.lower():
                    return root
            return (Path.home() / target_name).resolve()
        return Path(cleaned).expanduser().resolve()

    def _is_sensitive_path(self, resolved: Path) -> bool:
        parts_lower = {p.lower() for p in resolved.parts}
        if parts_lower & SENSITIVE_DIR_NAMES:
            return True
        name_lower = resolved.name.lower()
        if name_lower in SENSITIVE_NAME_TOKENS or name_lower.startswith(".env"):
            return True
        if resolved.suffix.lower() in SENSITIVE_EXTENSIONS:
            return True
        return False

    def resolve_approved_path(self, target: str, folder: str | None = None) -> Path:
        """Resolve path strictly inside an approved root using trailing os.sep boundary check."""
        raw = (target or "").strip()
        if folder:
            base = self._map_folder_alias(folder)
            candidate = (base / raw).resolve() if not Path(raw).is_absolute() else Path(raw).resolve()
        else:
            candidate = self._map_folder_alias(raw)

        if self._is_sensitive_path(candidate):
            raise ValueError("Access to sensitive credentials, keys, browser stores, or system files is blocked.")

        candidate_str = str(candidate)
        allowed = False
        for root in self.approved_roots:
            root_str = str(root.resolve())
            if candidate_str == root_str or candidate_str.startswith(root_str + os.sep):
                allowed = True
                break

        if not allowed:
            roots_display = ", ".join(str(r) for r in self.approved_roots)
            raise ValueError(
                f"Path '{candidate}' is outside approved folders ({roots_display}). "
                "Additional folders require explicit user approval."
            )
        return candidate

    async def list_files(self, folder: str = "Desktop") -> ExecutionResult:
        try:
            target_dir = self.resolve_approved_path(folder)
        except ValueError as exc:
            return ExecutionResult(command_id="", action="file_list", target=folder, ok=False, verified=False, message=str(exc), error_code="PATH_DENIED")

        if not target_dir.is_dir():
            return ExecutionResult(
                command_id="", action="file_list", target=str(target_dir), ok=False, verified=False, message=f"Folder '{target_dir}' does not exist.", error_code="FOLDER_NOT_FOUND"
            )

        entries: list[dict[str, Any]] = []
        for item in sorted(target_dir.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
            if item.name.startswith(".") or self._is_sensitive_path(item):
                continue
            try:
                stat = item.stat()
                entries.append(
                    {
                        "name": item.name,
                        "path": str(item),
                        "is_dir": item.is_dir(),
                        "size_bytes": 0 if item.is_dir() else stat.st_size,
                    }
                )
            except OSError:
                continue

        return ExecutionResult(
            command_id="",
            action="file_list",
            target=str(target_dir),
            ok=True,
            verified=True,
            verification={"verified": True, "count": len(entries)},
            message=f"Found {len(entries)} item(s) in {target_dir.name}.",
            data={"folder": str(target_dir), "entries": entries[:100]},
            context=self.context_store.snapshot(),
        )

    async def read_file(self, path: str, folder: str | None = None, max_chars: int = 4000) -> ExecutionResult:
        try:
            target = self.resolve_approved_path(path, folder=folder)
        except ValueError as exc:
            return ExecutionResult(command_id="", action="file_read", target=path, ok=False, verified=False, message=str(exc), error_code="PATH_DENIED")

        if not target.is_file():
            return ExecutionResult(
                command_id="", action="file_read", target=str(target), ok=False, verified=False, message=f"File '{target}' does not exist.", error_code="FILE_NOT_FOUND"
            )

        size = target.stat().st_size
        text = target.read_text(encoding="utf-8", errors="replace")
        excerpt = text[:max_chars]
        return ExecutionResult(
            command_id="",
            action="file_read",
            target=str(target),
            ok=True,
            verified=True,
            verification={"verified": True, "size_bytes": size},
            message=f"Read '{target.name}' ({size} bytes).",
            data={"path": str(target), "size_bytes": size, "content": excerpt, "truncated": len(text) > max_chars},
            context=self.context_store.snapshot(),
        )

    async def search_files(self, query: str, folder: str = "Documents") -> ExecutionResult:
        try:
            root = self.resolve_approved_path(folder)
        except ValueError as exc:
            return ExecutionResult(command_id="", action="file_search", target=folder, ok=False, verified=False, message=str(exc), error_code="PATH_DENIED")

        if not root.is_dir():
            return ExecutionResult(
                command_id="", action="file_search", target=str(root), ok=False, verified=False, message=f"Folder '{root}' does not exist.", error_code="FOLDER_NOT_FOUND"
            )

        q = query.lower().strip()
        matches: list[dict[str, Any]] = []
        for item in root.rglob("*"):
            if len(matches) >= 40:
                break
            if item.name.startswith(".") or self._is_sensitive_path(item):
                continue
            if q in item.name.lower():
                try:
                    matches.append(
                        {
                            "name": item.name,
                            "path": str(item),
                            "is_dir": item.is_dir(),
                            "size_bytes": 0 if item.is_dir() else item.stat().st_size,
                        }
                    )
                except OSError:
                    continue

        return ExecutionResult(
            command_id="",
            action="file_search",
            target=str(root),
            ok=True,
            verified=True,
            verification={"verified": True, "match_count": len(matches)},
            message=f"Found {len(matches)} match(es) for '{query}' in {root.name}.",
            data={"folder": str(root), "matches": matches},
            context=self.context_store.snapshot(),
        )

    async def create_file(
        self,
        filename: str,
        content: str = "",
        folder: str = "Documents",
        confirmed: bool = False,
    ) -> ExecutionResult:
        try:
            dest = self.resolve_approved_path(filename, folder=folder)
        except ValueError as exc:
            return ExecutionResult(command_id="", action="file_create", target=filename, ok=False, verified=False, message=str(exc), error_code="PATH_DENIED")

        if dest.exists() and not confirmed:
            conf = self.context_store.create_pending_confirmation(
                action="file_create",
                summary=f"Overwrite existing file '{dest}'?",
                payload={"filename": filename, "folder": folder, "content": content},
            )
            return ExecutionResult(
                command_id="",
                action="file_create",
                target=str(dest),
                ok=False,
                verified=False,
                requires_confirmation=True,
                error_code="OVERWRITE_CONFIRMATION_REQUIRED",
                message=f"'{dest.name}' already exists in {dest.parent.name}. Confirm before overwriting it.",
                data={"confirmation_id": conf.confirmation_id, "path": str(dest)},
                context=self.context_store.snapshot(),
            )

        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
        verified = dest.is_file() and dest.read_text(encoding="utf-8") == content
        self.context_store.clear_pending_confirmation()

        return ExecutionResult(
            command_id="",
            action="file_create",
            target=str(dest),
            ok=verified,
            verified=verified,
            verification={"verified": verified, "size_bytes": dest.stat().st_size if dest.exists() else 0},
            message=f"Created '{dest.name}' in {dest.parent}.",
            data={"path": str(dest), "size_bytes": dest.stat().st_size if dest.exists() else 0},
            context=self.context_store.snapshot(),
        )

    async def copy_or_move(self, source: str, destination: str, move: bool = False, confirmed: bool = False) -> ExecutionResult:
        action = "file_move" if move else "file_copy"
        try:
            src = self.resolve_approved_path(source)
            dst = self.resolve_approved_path(destination)
        except ValueError as exc:
            return ExecutionResult(command_id="", action=action, target=source, ok=False, verified=False, message=str(exc), error_code="PATH_DENIED")

        if not src.exists():
            return ExecutionResult(command_id="", action=action, target=str(src), ok=False, verified=False, message=f"Source '{src}' does not exist.", error_code="FILE_NOT_FOUND")

        final_dst = (dst / src.name) if dst.is_dir() else dst
        if final_dst.exists() and not confirmed:
            conf = self.context_store.create_pending_confirmation(
                action=action,
                summary=f"Overwrite '{final_dst}' with '{src.name}'?",
                payload={"source": str(src), "destination": str(final_dst)},
            )
            return ExecutionResult(
                command_id="",
                action=action,
                target=str(final_dst),
                ok=False,
                verified=False,
                requires_confirmation=True,
                error_code="OVERWRITE_CONFIRMATION_REQUIRED",
                message=f"Destination '{final_dst.name}' already exists. Confirm before overwriting.",
                data={"confirmation_id": conf.confirmation_id, "destination": str(final_dst)},
                context=self.context_store.snapshot(),
            )

        final_dst.parent.mkdir(parents=True, exist_ok=True)
        if move:
            shutil.move(str(src), str(final_dst))
            verified = final_dst.exists() and not src.exists()
        else:
            if src.is_dir():
                shutil.copytree(src, final_dst, dirs_exist_ok=True)
            else:
                shutil.copy2(src, final_dst)
            verified = final_dst.exists()

        self.context_store.clear_pending_confirmation()
        return ExecutionResult(
            command_id="",
            action=action,
            target=str(final_dst),
            ok=verified,
            verified=verified,
            verification={"verified": verified},
            message=f"{'Moved' if move else 'Copied'} '{src.name}' to {final_dst}.",
            data={"source": str(src), "destination": str(final_dst)},
            context=self.context_store.snapshot(),
        )

    async def delete_file(self, path: str, folder: str | None = None, confirmed: bool = False) -> ExecutionResult:
        try:
            target = self.resolve_approved_path(path, folder=folder)
        except ValueError as exc:
            return ExecutionResult(command_id="", action="file_delete", target=path, ok=False, verified=False, message=str(exc), error_code="PATH_DENIED")

        if not target.exists():
            return ExecutionResult(command_id="", action="file_delete", target=str(target), ok=False, verified=False, message=f"'{target}' does not exist.", error_code="FILE_NOT_FOUND")

        if not confirmed:
            conf = self.context_store.create_pending_confirmation(
                action="file_delete",
                summary=f"Move '{target.name}' ({target}) to the Recycle Bin?",
                payload={"path": str(target)},
            )
            return ExecutionResult(
                command_id="",
                action="file_delete",
                target=str(target),
                ok=False,
                verified=False,
                requires_confirmation=True,
                error_code="DELETE_CONFIRMATION_REQUIRED",
                message=f"Please confirm before I delete '{target.name}'.",
                data={"confirmation_id": conf.confirmation_id, "path": str(target)},
                context=self.context_store.snapshot(),
            )

        used_recycle_bin = False
        if SEND2TRASH_AVAILABLE and send2trash is not None:
            send2trash(str(target))
            used_recycle_bin = True
        else:
            # Recoverable local trash fallback inside user home when send2trash isn't installed
            trash_dir = (self.approved_roots[0].parent / ".aira-recycle-bin").resolve()
            trash_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(target), str(trash_dir / f"{target.name}.{os.getpid()}"))
            used_recycle_bin = True

        verified = not target.exists()
        self.context_store.clear_pending_confirmation()
        return ExecutionResult(
            command_id="",
            action="file_delete",
            target=str(target),
            ok=verified,
            verified=verified,
            verification={"verified": verified, "recycle_bin": used_recycle_bin},
            message=f"Moved '{target.name}' to the Recycle Bin.",
            data={"path": str(target), "recycle_bin": used_recycle_bin},
            context=self.context_store.snapshot(),
        )

    async def download_file(
        self,
        url: str,
        filename: str | None = None,
        folder: str | None = None,
        confirmed: bool = False,
    ) -> ExecutionResult:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"} or host in {"127.0.0.1", "localhost", "169.254.169.254"}:
            return ExecutionResult(
                command_id="", action="file_download", target=url, ok=False, verified=False, message="Download URL is not permitted.", error_code="URL_BLOCKED"
            )

        if not folder and not confirmed:
            conf = self.context_store.create_pending_confirmation(
                action="file_download",
                summary=f"Download '{filename or Path(parsed.path).name or 'file'}' to Downloads?",
                payload={"url": url, "filename": filename, "folder": "Downloads"},
            )
            return ExecutionResult(
                command_id="",
                action="file_download",
                target=url,
                ok=False,
                verified=False,
                requires_confirmation=True,
                error_code="DESTINATION_CONFIRMATION_REQUIRED",
                message="Where should I save this download? Confirm if Downloads is okay.",
                data={"confirmation_id": conf.confirmation_id, "default_folder": "Downloads"},
                context=self.context_store.snapshot(),
            )

        target_name = (filename or Path(parsed.path).name or "download.bin").strip()
        try:
            dest = self.resolve_approved_path(target_name, folder=folder or "Downloads")
        except ValueError as exc:
            return ExecutionResult(command_id="", action="file_download", target=target_name, ok=False, verified=False, message=str(exc), error_code="PATH_DENIED")

        if dest.exists() and not confirmed:
            conf = self.context_store.create_pending_confirmation(
                action="file_download",
                summary=f"Overwrite existing file '{dest}' with download?",
                payload={"url": url, "filename": target_name, "folder": folder or "Downloads"},
            )
            return ExecutionResult(
                command_id="",
                action="file_download",
                target=str(dest),
                ok=False,
                verified=False,
                requires_confirmation=True,
                error_code="OVERWRITE_CONFIRMATION_REQUIRED",
                message=f"'{dest.name}' already exists. Confirm before overwriting it.",
                data={"confirmation_id": conf.confirmation_id, "path": str(dest)},
                context=self.context_store.snapshot(),
            )

        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            with urllib.request.urlopen(url, timeout=15) as resp:
                data = resp.read(25 * 1024 * 1024)  # 25 MB safety cap
            dest.write_bytes(data)
            verified = dest.is_file() and dest.stat().st_size == len(data)
            self.context_store.clear_pending_confirmation()
            return ExecutionResult(
                command_id="",
                action="file_download",
                target=str(dest),
                ok=verified,
                verified=verified,
                verification={"verified": verified, "size_bytes": len(data)},
                message=f"Downloaded '{dest.name}' ({len(data)} bytes) to {dest.parent}.",
                data={"path": str(dest), "size_bytes": len(data)},
                context=self.context_store.snapshot(),
            )
        except Exception as exc:
            return ExecutionResult(
                command_id="", action="file_download", target=str(dest), ok=False, verified=False, message=f"Download failed: {exc}", error_code="DOWNLOAD_FAILED"
            )
