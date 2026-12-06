/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

/**
 * AIRA Desktop Automation Extension Point & Deduplicated Local Bridge Client
 *
 * Provides a single-flight, command-ID-protected interface for invoking the
 * local Python FastAPI + Playwright automation engine through `/api/desktop/*`
 * without altering AIRA's voice-first UI.
 */

export type DesktopToolCategory =
  | "app_control"
  | "messaging"
  | "file_system"
  | "web_research"
  | "voice_automation";

export interface DesktopToolContext {
  userName?: string;
  language: "hi" | "en" | "bn" | "auto";
  isCreatorMode: boolean;
}

export interface DesktopToolResult<T = unknown> {
  ok: boolean;
  verified?: boolean;
  deduplicated?: boolean;
  interrupted?: boolean;
  requiresConfirmation?: boolean;
  bridgeOffline?: boolean;
  commandId?: string;
  message: string;
  data?: T;
}

export interface DesktopTool<TArgs = Record<string, unknown>, TResult = unknown> {
  id: string;
  name: string;
  description: string;
  category: DesktopToolCategory;
  requiresDesktopBridge: boolean;
  execute: (args: TArgs, context: DesktopToolContext) => Promise<DesktopToolResult<TResult>>;
}

class DesktopToolRegistry {
  private tools = new Map<string, DesktopTool<any, any>>();

  register<TArgs, TResult>(tool: DesktopTool<TArgs, TResult>): void {
    this.tools.set(tool.id, tool);
  }

  unregister(toolId: string): boolean {
    return this.tools.delete(toolId);
  }

  get(toolId: string): DesktopTool | undefined {
    return this.tools.get(toolId);
  }

  list(category?: DesktopToolCategory): DesktopTool[] {
    const all = Array.from(this.tools.values());
    return category ? all.filter((tool) => tool.category === category) : all;
  }

  async invoke<TResult = unknown>(
    toolId: string,
    args: Record<string, unknown>,
    context: DesktopToolContext
  ): Promise<DesktopToolResult<TResult>> {
    const tool = this.tools.get(toolId);
    if (!tool) {
      return {
        ok: false,
        message: `Desktop extension "${toolId}" is not registered.`,
      };
    }
    return tool.execute(args, context) as Promise<DesktopToolResult<TResult>>;
  }
}

class DesktopBridgeClient {
  private readonly executedCommandIds = new Set<string>();
  private readonly recentFingerprints = new Map<string, number>();
  private queueTail: Promise<void> = Promise.resolve();
  private readonly dedupWindowMs = 3500;

  private createCommandId(): string {
    if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
      return `cmd_${crypto.randomUUID().replace(/-/g, "").slice(0, 12)}`;
    }
    return `cmd_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
  }

  private fingerprint(action: string, params: Record<string, unknown>): string {
    const keys = Object.keys(params).sort();
    const sorted: Record<string, unknown> = {};
    for (const k of keys) sorted[k] = params[k];
    return `${action.toLowerCase()}::${JSON.stringify(sorted)}`;
  }

  async execute(
    action: string,
    params: Record<string, unknown> = {},
    options?: { commandId?: string; confirmed?: boolean }
  ): Promise<DesktopToolResult> {
    const commandId = options?.commandId || this.createCommandId();
    if (this.executedCommandIds.has(commandId)) {
      return {
        ok: true,
        deduplicated: true,
        commandId,
        message: "Duplicate command ID suppressed.",
      };
    }

    const fp = this.fingerprint(action, params);
    const now = Date.now();
    const repeatable = ["scroll_page", "navigate_history", "switch_tab", "list_tabs", "read_page_content"].includes(
      action
    );
    if (!repeatable) {
      const lastTs = this.recentFingerprints.get(fp);
      if (lastTs && now - lastTs < this.dedupWindowMs) {
        return {
          ok: true,
          deduplicated: true,
          commandId,
          message: "Duplicate rapid command suppressed.",
        };
      }
    }

    const run = async (): Promise<DesktopToolResult> => {
      this.executedCommandIds.add(commandId);
      if (!repeatable) {
        this.recentFingerprints.set(fp, Date.now());
      }
      try {
        const res = await fetch("/api/desktop/execute", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            commandId,
            action,
            params,
            confirmed: Boolean(options?.confirmed),
          }),
        });
        const data = await res.json();
        return {
          ok: Boolean(data.ok),
          verified: Boolean(data.verified),
          deduplicated: Boolean(data.deduplicated),
          interrupted: Boolean(data.interrupted),
          requiresConfirmation: Boolean(data.requires_confirmation),
          bridgeOffline: Boolean(data.bridgeOffline),
          commandId: data.command_id || commandId,
          message: data.message || "Completed.",
          data: data.data,
        };
      } catch (err: any) {
        return {
          ok: false,
          verified: false,
          bridgeOffline: true,
          commandId,
          message: err?.message || "Failed to reach desktop automation bridge.",
        };
      }
    };

    const resultPromise = this.queueTail.then(run, run);
    this.queueTail = resultPromise.then(
      () => undefined,
      () => undefined
    );
    return resultPromise;
  }

  async interrupt(): Promise<void> {
    try {
      await fetch("/api/desktop/interrupt", { method: "POST" });
    } catch {
      // ignore if offline
    }
  }

  async getHealth(): Promise<Record<string, unknown>> {
    try {
      const res = await fetch("/api/desktop/health");
      return await res.json();
    } catch {
      return { status: "offline", bridgeOnline: false };
    }
  }

  async getContext(): Promise<Record<string, unknown> | null> {
    try {
      const res = await fetch("/api/desktop/context");
      return await res.json();
    } catch {
      return null;
    }
  }
}

export const desktopTools = new DesktopToolRegistry();
export const desktopBridgeClient = new DesktopBridgeClient();
