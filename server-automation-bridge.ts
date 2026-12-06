/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import crypto from "crypto";
import fs from "fs";
import path from "path";

export interface DesktopActionRequest {
  commandId?: string;
  action: string;
  params?: Record<string, unknown>;
  confirmed?: boolean;
}

export interface DesktopActionResponse {
  action_id?: string;
  command_id: string;
  target?: string;
  action: string;
  ok: boolean;
  verified: boolean;
  verification?: Record<string, unknown>;
  message: string;
  data?: Record<string, unknown>;
  deduplicated?: boolean;
  interrupted?: boolean;
  requires_confirmation?: boolean;
  bridgeOffline?: boolean;
  error_code?: string | null;
  context?: Record<string, unknown>;
}

const ALLOWED_ACTIONS = new Set([
  // Browser automation
  "open_website",
  "focus_search",
  "click_element",
  "type_text",
  "submit_search",
  "scroll_page",
  "open_result",
  "switch_tab",
  "close_tab",
  "navigate_history",
  "read_page_content",
  "list_tabs",

  // Verified video playback
  "video_search_and_rank",
  "video_select_and_play",
  "video_control",
  "video_verify_playback",

  // Windows apps & window management
  "list_installed_apps",
  "launch_app",
  "open_app",
  "list_open_windows",
  "get_active_window",
  "focus_window",
  "minimize_window",
  "maximize_window",
  "restore_window",
  "close_window",
  "get_window_state",
  "desktop_shortcut",

  // WhatsApp Desktop & Web
  "whatsapp_open",
  "whatsapp_search_contacts",
  "whatsapp_open_chat",
  "whatsapp_read_messages",
  "whatsapp_prepare_message",
  "whatsapp_confirm_send",
  "whatsapp_cancel_draft",
  "whatsapp_prepare_call",
  "whatsapp_confirm_call",
  "whatsapp_call_control",

  // Notepad workflow
  "notepad_open",
  "notepad_new_document",
  "notepad_write_text",
  "notepad_switch_tab",
  "notepad_close_tab",
  "notepad_get_state",
  "notepad_save",
  "notepad_save_as",
  "notepad_open_file",

  // Cross-app clipboard, Antigravity & scoped terminal
  "clipboard_transfer",
  "open_antigravity_cli",
  "open_project_terminal",
  "run_scoped_command",

  // Scoped desktop file manager
  "file_list",
  "file_read",
  "file_search",
  "file_create",
  "file_copy",
  "file_move",
  "file_delete",
  "file_download",

  // Experimental CallAssistantMode
  "call_assistant_status",
  "call_assistant_list_devices",
  "call_assistant_configure",
  "call_assistant_test_routing",
  "call_assistant_enable",
  "call_assistant_disable",
  "call_assistant_consent",
]);

const SEMANTIC_REPEAT_ALLOWED = new Set([
  "scroll_page",
  "navigate_history",
  "switch_tab",
  "list_tabs",
  "read_page_content",
  "video_control",
  "video_verify_playback",
  "list_installed_apps",
  "list_open_windows",
  "get_active_window",
  "get_window_state",
  "notepad_get_state",
  "notepad_switch_tab",
  "file_list",
  "file_read",
  "file_search",
  "whatsapp_read_messages",
  "whatsapp_cancel_draft",
  "whatsapp_call_control",
  "call_assistant_status",
  "call_assistant_list_devices",
  "call_assistant_test_routing",
  "call_assistant_enable",
  "call_assistant_disable",
  "call_assistant_consent",
]);

const LOCAL_SECRET_FILE = path.join(process.cwd(), ".aira-local", "bridge-secret.json");

/**
 * Resolves the local automation bridge token strictly separate from GEMINI_API_KEY.
 * Reads AIRA_AUTOMATION_TOKEN if explicitly set; otherwise automatically shares the
 * user-only secret stored in `.aira-local/bridge-secret.json` with Python.
 */
function resolveLocalBridgeToken(): string {
  const envToken = (process.env.AIRA_AUTOMATION_TOKEN || "").trim();
  if (envToken) {
    return envToken;
  }

  try {
    if (fs.existsSync(LOCAL_SECRET_FILE)) {
      const parsed = JSON.parse(fs.readFileSync(LOCAL_SECRET_FILE, "utf-8")) as { token?: string };
      const existing = typeof parsed?.token === "string" ? parsed.token.trim() : "";
      if (existing.length >= 24) {
        return existing;
      }
    }
  } catch {
    // Fall through to regenerate
  }

  const generated = crypto.randomBytes(32).toString("base64url");
  try {
    fs.mkdirSync(path.dirname(LOCAL_SECRET_FILE), { recursive: true });
    fs.writeFileSync(LOCAL_SECRET_FILE, JSON.stringify({ token: generated }, null, 2), {
      encoding: "utf-8",
      mode: 0o600,
    });
  } catch {
    // Best effort persistence
  }
  return generated;
}

/**
 * Strictly constrains the Python bridge URL to loopback (127.0.0.1 / localhost)
 * so this server route can never be abused for outbound SSRF.
 */
function resolveSafeLoopbackUrl(): string {
  const raw = (process.env.AIRA_AUTOMATION_URL || "http://127.0.0.1:8765").trim();
  try {
    const parsed = new URL(raw);
    const isHttp = parsed.protocol === "http:" || parsed.protocol === "https:";
    const isLoopback = parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost";
    if (!isHttp || !isLoopback) {
      return "http://127.0.0.1:8765";
    }
    return parsed.origin;
  } catch {
    return "http://127.0.0.1:8765";
  }
}

class LocalDesktopBridge {
  private readonly dedupWindowMs = 3500;
  private readonly idCache = new Map<string, DesktopActionResponse>();
  private readonly fingerprintCache = new Map<string, { ts: number; result: DesktopActionResponse }>();
  private activeFingerprint: string | null = null;
  private queueTail: Promise<void> = Promise.resolve();
  private activeAbortController: AbortController | null = null;

  private getBaseUrl(): string {
    return resolveSafeLoopbackUrl();
  }

  private getAuthHeaders(): Record<string, string> {
    return {
      "Content-Type": "application/json",
      "X-Aira-Local-Token": resolveLocalBridgeToken(),
    };
  }

  private buildFingerprint(action: string, params: Record<string, unknown>): string {
    const sortedKeys = Object.keys(params).sort();
    const normalized: Record<string, unknown> = {};
    for (const k of sortedKeys) {
      normalized[k] = params[k];
    }
    return `${action.toLowerCase()}::${JSON.stringify(normalized)}`;
  }

  private pruneCaches(): void {
    const now = Date.now();
    for (const [fp, entry] of this.fingerprintCache.entries()) {
      if (now - entry.ts > this.dedupWindowMs * 2) {
        this.fingerprintCache.delete(fp);
      }
    }
    if (this.idCache.size > 200) {
      const firstKey = this.idCache.keys().next().value;
      if (firstKey) this.idCache.delete(firstKey);
    }
  }

  async getHealth(): Promise<Record<string, unknown>> {
    try {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 2000);
      const res = await fetch(`${this.getBaseUrl()}/health`, {
        method: "GET",
        headers: this.getAuthHeaders(),
        signal: controller.signal,
      });
      clearTimeout(timeout);
      if (!res.ok) {
        return { status: "error", bridgeOnline: false, httpStatus: res.status };
      }
      const data = (await res.json()) as Record<string, unknown>;
      return { ...data, bridgeOnline: true };
    } catch {
      return {
        status: "offline",
        bridgeOnline: false,
        url: this.getBaseUrl(),
        message: "Local Python desktop automation service is not running.",
      };
    }
  }

  async getCapabilities(): Promise<Record<string, unknown>> {
    try {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 2500);
      const res = await fetch(`${this.getBaseUrl()}/capabilities`, {
        method: "GET",
        headers: this.getAuthHeaders(),
        signal: controller.signal,
      });
      clearTimeout(timeout);
      if (!res.ok) {
        return { bridgeOnline: false, httpStatus: res.status };
      }
      const data = (await res.json()) as Record<string, unknown>;
      return { ...data, bridgeOnline: true };
    } catch {
      return {
        bridgeOnline: false,
        message: "Local Python desktop automation service is offline.",
      };
    }
  }

  async getDiagnostics(): Promise<Record<string, unknown>> {
    try {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 2500);
      const res = await fetch(`${this.getBaseUrl()}/diagnostics`, {
        method: "GET",
        headers: this.getAuthHeaders(),
        signal: controller.signal,
      });
      clearTimeout(timeout);
      if (!res.ok) {
        return { bridgeOnline: false, httpStatus: res.status };
      }
      const data = (await res.json()) as Record<string, unknown>;
      return { ...data, bridgeOnline: true };
    } catch {
      return {
        bridgeOnline: false,
        message: "Local Python desktop automation service is offline.",
      };
    }
  }

  async getContext(): Promise<{ online: boolean; promptSummary: string; snapshot: Record<string, unknown> | null }> {
    try {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 1800);
      const res = await fetch(`${this.getBaseUrl()}/context`, {
        method: "GET",
        headers: this.getAuthHeaders(),
        signal: controller.signal,
      });
      clearTimeout(timeout);
      if (!res.ok) {
        return { online: false, promptSummary: "", snapshot: null };
      }
      const snapshot = (await res.json()) as Record<string, unknown>;
      return {
        online: true,
        promptSummary: typeof snapshot.prompt_summary === "string" ? snapshot.prompt_summary : "",
        snapshot,
      };
    } catch {
      return { online: false, promptSummary: "", snapshot: null };
    }
  }

  async execute(req: DesktopActionRequest): Promise<DesktopActionResponse> {
    const action = (req.action || "").trim().toLowerCase();
    const params = req.params && typeof req.params === "object" ? req.params : {};
    const commandId = (req.commandId || "").trim() || `cmd_${crypto.randomUUID().replace(/-/g, "").slice(0, 12)}`;

    if (!ALLOWED_ACTIONS.has(action)) {
      return {
        action_id: commandId,
        command_id: commandId,
        target: "bridge",
        action,
        ok: false,
        verified: false,
        error_code: "DISALLOWED_ACTION",
        message: `Action '${action}' is not in the validated desktop automation allowlist.`,
      };
    }

    // 1. Exact command ID deduplication (never re-execute a completed command)
    const cachedById = this.idCache.get(commandId);
    if (cachedById) {
      return { ...cachedById, command_id: commandId, action_id: commandId, deduplicated: true };
    }

    const fingerprint = this.buildFingerprint(action, params);
    const allowRepeat = SEMANTIC_REPEAT_ALLOWED.has(action);

    // 2. Active in-flight duplicate suppression
    if (!allowRepeat && this.activeFingerprint === fingerprint) {
      return {
        action_id: commandId,
        command_id: commandId,
        action,
        ok: true,
        verified: false,
        deduplicated: true,
        message: "Identical action is already executing; prevented duplicate run.",
      };
    }

    // 3. Recent-success semantic deduplication (guards against repeated callbacks / interim transcripts)
    if (!allowRepeat) {
      const recent = this.fingerprintCache.get(fingerprint);
      if (recent && recent.result.ok && Date.now() - recent.ts <= this.dedupWindowMs) {
        return { ...recent.result, command_id: commandId, action_id: commandId, deduplicated: true };
      }
    }

    // 4. Single active sequential execution queue
    const runQueued = async (): Promise<DesktopActionResponse> => {
      const againById = this.idCache.get(commandId);
      if (againById) {
        return { ...againById, command_id: commandId, action_id: commandId, deduplicated: true };
      }
      if (!allowRepeat) {
        const againRecent = this.fingerprintCache.get(fingerprint);
        if (againRecent && againRecent.result.ok && Date.now() - againRecent.ts <= this.dedupWindowMs) {
          return { ...againRecent.result, command_id: commandId, action_id: commandId, deduplicated: true };
        }
      }

      this.activeFingerprint = fingerprint;
      const controller = new AbortController();
      this.activeAbortController = controller;
      const timeout = setTimeout(() => controller.abort(), 28000);

      try {
        const res = await fetch(`${this.getBaseUrl()}/execute`, {
          method: "POST",
          headers: this.getAuthHeaders(),
          body: JSON.stringify({
            command_id: commandId,
            action,
            params,
            confirmed: Boolean(req.confirmed),
          }),
          signal: controller.signal,
        });

        const payload = (await res.json()) as DesktopActionResponse;
        if (!res.ok) {
          return {
            action_id: commandId,
            command_id: commandId,
            action,
            ok: false,
            verified: false,
            error_code: `HTTP_${res.status}`,
            message: (payload as any)?.detail || payload?.message || "Automation engine rejected the request.",
          };
        }

        this.idCache.set(commandId, payload);
        if (payload.ok && !payload.interrupted && !payload.requires_confirmation) {
          this.fingerprintCache.set(fingerprint, { ts: Date.now(), result: payload });
        }
        this.pruneCaches();
        return payload;
      } catch (err: any) {
        if (err?.name === "AbortError") {
          return {
            action_id: commandId,
            command_id: commandId,
            action,
            ok: false,
            verified: false,
            interrupted: true,
            error_code: "INTERRUPTED",
            message: "Desktop automation action was interrupted or timed out.",
          };
        }
        return {
          action_id: commandId,
          command_id: commandId,
          action,
          ok: false,
          verified: false,
          bridgeOffline: true,
          error_code: "BRIDGE_OFFLINE",
          message:
            "Local Python desktop automation service is not running on 127.0.0.1:8765. " +
            "Start it on Windows with .\\automation\\start_windows.ps1 so I can control your browser and desktop.",
        };
      } finally {
        clearTimeout(timeout);
        if (this.activeAbortController === controller) {
          this.activeAbortController = null;
        }
        if (this.activeFingerprint === fingerprint) {
          this.activeFingerprint = null;
        }
      }
    };

    const resultPromise = this.queueTail.then(runQueued, runQueued);
    this.queueTail = resultPromise.then(
      () => undefined,
      () => undefined
    );
    return resultPromise;
  }

  async interrupt(): Promise<Record<string, unknown>> {
    if (this.activeAbortController) {
      this.activeAbortController.abort();
      this.activeAbortController = null;
    }
    try {
      const res = await fetch(`${this.getBaseUrl()}/interrupt`, {
        method: "POST",
        headers: this.getAuthHeaders(),
      });
      if (res.ok) {
        return (await res.json()) as Record<string, unknown>;
      }
    } catch {
      // Service offline — local abort still succeeded
    }
    return { ok: true, interrupted: true, message: "Interrupt signal dispatched." };
  }

  async confirm(approve: boolean, confirmationId?: string): Promise<DesktopActionResponse> {
    try {
      const res = await fetch(`${this.getBaseUrl()}/confirm`, {
        method: "POST",
        headers: this.getAuthHeaders(),
        body: JSON.stringify({
          approve: Boolean(approve),
          confirmation_id: confirmationId || null,
        }),
      });
      return (await res.json()) as DesktopActionResponse;
    } catch {
      return {
        action_id: `conf_${Date.now()}`,
        command_id: `conf_${Date.now()}`,
        action: "confirm",
        ok: false,
        verified: false,
        bridgeOffline: true,
        error_code: "BRIDGE_OFFLINE",
        message: "Local Python desktop automation service is offline.",
      };
    }
  }
}

export const localDesktopBridge = new LocalDesktopBridge();
