# AIRA Automation Test Report

## 1. Migration & Phase 2 E2E Suite
- **Command**: `.\automation\.venv\Scripts\python.exe -m unittest automation.tests.test_phase2_e2e automation.tests.test_jarvis_migration -v`
- **Result**: **11/11 passed** (`OK`, `1.056s`).

## 2. TypeScript / Frontend Check
- **Command**: `npm run lint` (`tsc --noEmit`)
- **Result**: **Passed** (0 errors).

## 3. Pre-Existing AIRA Baseline Tests
- **Command**: `.\automation\.venv\Scripts\python.exe -m unittest discover -s .\automation\tests -v`
- **Baseline Result**: **12/15 passed, 3 pre-existing failures** in `test_windows_upgrade.py`:
  - `test_08_notepad_workflow_and_disk_verification` (`PATH_NOT_APPROVED` on temp dir)
  - `test_09_file_manager_security_and_operations` (`PATH_DENIED` on temp dir)
  - `test_13_local_auth_redaction_and_permission_boundaries` (`PATH_DENIED` on temp dir)
- **Root Cause**: `DesktopFileManager` restricts operations to `Desktop`, `Documents`, `Downloads`, or `AIRA_EXTRA_FILE_ROOTS`, whereas `test_windows_upgrade.py` uses `tempfile.TemporaryDirectory()` under `AppData\Local\Temp`. These are pre-existing baseline failures, not migration regressions.
