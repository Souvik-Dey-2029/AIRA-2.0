import React, { useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronUp, Pause, Play, RotateCcw, Square, Terminal } from "lucide-react";

export interface TaskLogEntry {
  ts: number;
  level: string;
  message: string;
}

export interface BackgroundTask {
  task_id: string;
  name: string;
  user_request: string;
  created_at: number;
  started_at: number | null;
  updated_at: number;
  status: "queued" | "running" | "waiting_for_confirmation" | "paused" | "completed" | "failed" | "cancelled";
  progress: number | null;
  current_step: string;
  logs: TaskLogEntry[];
  error: string | null;
  result: unknown;
  supports_pause: boolean;
  supports_cancel: boolean;
}

const STATUS_COLORS: Record<string, string> = {
  running: "bg-cyan-500/20 text-cyan-300 border-cyan-500/40",
  queued: "bg-slate-500/20 text-slate-300 border-slate-500/40",
  waiting_for_confirmation: "bg-amber-500/20 text-amber-300 border-amber-500/40",
  paused: "bg-yellow-500/20 text-yellow-300 border-yellow-500/40",
  completed: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40",
  failed: "bg-rose-500/20 text-rose-300 border-rose-500/40",
  cancelled: "bg-zinc-500/20 text-zinc-400 border-zinc-500/40",
};

export const TaskBoxPanel: React.FC = () => {
  const [tasks, setTasks] = useState<BackgroundTask[]>([]);
  const [collapsed, setCollapsed] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const fetchTasks = useCallback(async () => {
    try {
      const res = await fetch("/api/tasks");
      if (!res.ok) return;
      const data = await res.json();
      if (data.ok && Array.isArray(data.tasks)) {
        setTasks(data.tasks);
        setError(null);
      }
    } catch {
      setError("Task service offline");
    }
  }, []);

  useEffect(() => {
    fetchTasks();
    const timer = setInterval(fetchTasks, 2000);
    return () => clearInterval(timer);
  }, [fetchTasks]);

  const sendAction = async (taskId: string, action: "pause" | "resume" | "cancel" | "retry") => {
    try {
      await fetch(`/api/tasks/${taskId}/${action}`, { method: "POST" });
      await fetchTasks();
    } catch {
      // ignore
    }
  };

  const selectedTask = tasks.find((t) => t.task_id === selectedId) || null;
  const activeCount = tasks.filter((t) => t.status === "running" || t.status === "queued" || t.status === "waiting_for_confirmation").length;

  return (
    <aside
      aria-label="Background Tasks"
      className="pointer-events-auto w-full max-h-[calc(100dvh-5rem)] lg:max-h-[72vh] flex flex-col rounded-2xl border border-white/10 bg-black/65 backdrop-blur-xl shadow-2xl overflow-hidden text-xs text-white/90"
    >
      <div className="flex items-center justify-between px-3 py-2.5 border-b border-white/10 bg-white/5">
        <div className="flex items-center gap-2 font-medium tracking-wide">
          <Terminal className="w-3.5 h-3.5 text-cyan-400" />
          <span>Tasks</span>
          {activeCount > 0 && (
            <span className="px-1.5 py-0.5 rounded-full text-[10px] bg-cyan-500/20 text-cyan-300 border border-cyan-500/30">
              {activeCount} active
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={() => setCollapsed((c) => !c)}
          className="p-1 rounded hover:bg-white/10 text-white/70"
          title={collapsed ? "Expand tasks" : "Collapse tasks"}
        >
          {collapsed ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronUp className="w-3.5 h-3.5" />}
        </button>
      </div>

      {!collapsed && (
        <div className="flex-1 overflow-y-auto p-2 space-y-2">
          {error && <div className="text-[11px] text-amber-300/80 px-2 py-1">{error}</div>}
          {tasks.length === 0 ? (
            <div className="text-white/45 text-center py-6 px-2">No background tasks yet.</div>
          ) : (
            tasks.map((t) => (
              <div
                key={t.task_id}
                onClick={() => setSelectedId((prev) => (prev === t.task_id ? null : t.task_id))}
                className={`rounded-xl border p-2.5 cursor-pointer transition ${
                  selectedId === t.task_id
                    ? "border-cyan-400/50 bg-cyan-500/10"
                    : "border-white/10 bg-white/[0.03] hover:bg-white/[0.06]"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium truncate">{t.name}</span>
                  <span className={`px-1.5 py-0.5 rounded text-[10px] border ${STATUS_COLORS[t.status] || STATUS_COLORS.queued}`}>
                    {t.status.replace(/_/g, " ")}
                  </span>
                </div>

                <div className="mt-1 flex items-center justify-between text-[11px] text-white/55">
                  <span className="truncate">{t.current_step || t.status}</span>
                  <span>{new Date(t.updated_at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                </div>

                {typeof t.progress === "number" && (
                  <div className="mt-1.5 h-1 w-full rounded-full bg-white/10 overflow-hidden">
                    <div
                      className="h-full bg-cyan-400 transition-all"
                      style={{ width: `${Math.round(t.progress * 100)}%` }}
                    />
                  </div>
                )}

                <div className="mt-2 flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
                  {t.supports_pause && t.status === "running" && (
                    <button
                      type="button"
                      onClick={() => sendAction(t.task_id, "pause")}
                      className="px-2 py-0.5 rounded bg-white/10 hover:bg-white/20 flex items-center gap-1 text-[10px]"
                    >
                      <Pause className="w-2.5 h-2.5" /> Pause
                    </button>
                  )}
                  {t.supports_pause && t.status === "paused" && (
                    <button
                      type="button"
                      onClick={() => sendAction(t.task_id, "resume")}
                      className="px-2 py-0.5 rounded bg-cyan-500/20 hover:bg-cyan-500/30 flex items-center gap-1 text-[10px]"
                    >
                      <Play className="w-2.5 h-2.5" /> Resume
                    </button>
                  )}
                  {t.supports_cancel && (t.status === "running" || t.status === "queued" || t.status === "paused") && (
                    <button
                      type="button"
                      onClick={() => sendAction(t.task_id, "cancel")}
                      className="px-2 py-0.5 rounded bg-rose-500/20 hover:bg-rose-500/30 text-rose-200 flex items-center gap-1 text-[10px]"
                    >
                      <Square className="w-2.5 h-2.5" /> Cancel
                    </button>
                  )}
                  {t.status === "failed" && (
                    <button
                      type="button"
                      onClick={() => sendAction(t.task_id, "retry")}
                      className="px-2 py-0.5 rounded bg-amber-500/20 hover:bg-amber-500/30 text-amber-200 flex items-center gap-1 text-[10px]"
                    >
                      <RotateCcw className="w-2.5 h-2.5" /> Retry
                    </button>
                  )}
                </div>
              </div>
            ))
          )}

          {selectedTask && (
            <div className="mt-2 rounded-xl border border-white/10 bg-black/50 p-2.5 space-y-1.5">
              <div className="font-medium text-cyan-300">Logs ({selectedTask.task_id})</div>
              {selectedTask.error && <div className="text-rose-300 text-[11px]">{selectedTask.error}</div>}
              <div className="max-h-32 overflow-y-auto space-y-1 font-mono text-[10px] text-white/70">
                {selectedTask.logs.map((l, idx) => (
                  <div key={idx}>
                    <span className="text-white/40">[{l.level}]</span> {l.message}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </aside>
  );
};
