import React, { useCallback, useEffect, useRef, useState } from "react";
import { Download, Edit3, MessageSquare, Plus, Search, Send, Trash2 } from "lucide-react";

interface ConversationSession {
  session_id: string;
  title: string;
  created_at: number;
  updated_at: number;
}

interface ConversationMessage {
  message_id: string;
  session_id: string;
  role: "user" | "assistant" | string;
  content: string;
  created_at: number;
  task_id?: string | null;
  error?: string | null;
}

export const DesktopConversationPanel: React.FC = () => {
  const [sessions, setSessions] = useState<ConversationSession[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ConversationMessage[]>([]);
  const [input, setInput] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [sending, setSending] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  const loadSessions = useCallback(async () => {
    try {
      const res = await fetch("/api/conversations");
      if (!res.ok) return;
      const data = await res.json();
      if (data.ok && Array.isArray(data.sessions)) {
        setSessions(data.sessions);
        if (!activeSessionId && data.sessions.length > 0) {
          setActiveSessionId(data.sessions[0].session_id);
        }
      }
    } catch {
      // ignore
    }
  }, [activeSessionId]);

  const loadMessages = useCallback(async (sessionId: string) => {
    try {
      const res = await fetch(`/api/conversations/${sessionId}`);
      if (!res.ok) return;
      const data = await res.json();
      if (data.ok && data.session?.messages) {
        setMessages(data.session.messages);
      }
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    loadSessions();
  }, [loadSessions]);

  useEffect(() => {
    if (activeSessionId) {
      loadMessages(activeSessionId);
    }
  }, [activeSessionId, loadMessages]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length]);

  const handleNewSession = async () => {
    const res = await fetch("/api/conversations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: `Session ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` }),
    });
    const data = await res.json();
    if (data.ok && data.session) {
      setSessions((prev) => [data.session, ...prev]);
      setActiveSessionId(data.session.session_id);
      setMessages([]);
    }
  };

  const handleDeleteSession = async (sessionId: string) => {
    await fetch(`/api/conversations/${sessionId}`, { method: "DELETE" });
    setSessions((prev) => prev.filter((s) => s.session_id !== sessionId));
    if (activeSessionId === sessionId) {
      setActiveSessionId(null);
      setMessages([]);
    }
  };

  const handleRenameSession = async (sessionId: string) => {
    const current = sessions.find((s) => s.session_id === sessionId);
    const nextTitle = window.prompt("Rename conversation:", current?.title || "Conversation");
    if (!nextTitle || !nextTitle.trim()) return;
    const res = await fetch(`/api/conversations/${sessionId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: nextTitle.trim() }),
    });
    const data = await res.json();
    if (data.ok && data.session) {
      setSessions((prev) => prev.map((s) => (s.session_id === sessionId ? { ...s, title: data.session.title } : s)));
    }
  };

  const handleExportSession = async (sessionId: string) => {
    const res = await fetch(`/api/conversations/${sessionId}/export`);
    const data = await res.json();
    if (!data.ok || !data.export) return;
    const blob = new Blob([JSON.stringify(data.export, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${sessionId}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = input.trim();
    if (!text || sending) return;

    setSending(true);
    setInput("");
    try {
      let sid = activeSessionId;
      if (!sid) {
        const res = await fetch("/api/conversations", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title: text.slice(0, 32) }),
        });
        const created = await res.json();
        sid = created.session?.session_id;
        if (sid) {
          setActiveSessionId(sid);
          setSessions((prev) => [created.session, ...prev]);
        }
      }

      if (sid) {
        await fetch(`/api/conversations/${sid}/messages`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ role: "user", content: text }),
        });
      }

      const chatRes = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, sessionId: sid }),
      });
      const chatData = await chatRes.json().catch(() => ({ reply: "Request sent." }));
      const replyText = chatData.reply || chatData.message || chatData.error || "Done.";

      if (sid) {
        await fetch(`/api/conversations/${sid}/messages`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            role: "assistant",
            content: replyText,
            task_id: chatData.task_id || null,
            error: chatData.error || null,
          }),
        });
        await loadMessages(sid);
      }
    } finally {
      setSending(false);
    }
  };

  const filteredMessages = searchQuery.trim()
    ? messages.filter((m) => m.content.toLowerCase().includes(searchQuery.toLowerCase()))
    : messages;

  return (
    <section
      aria-label="Conversation History"
      className="pointer-events-auto w-full h-full flex flex-col rounded-2xl border border-white/10 bg-black/60 backdrop-blur-xl shadow-2xl overflow-hidden text-xs text-white/90"
    >
      <div className="flex items-center justify-between gap-2 px-3 py-2 border-b border-white/10 bg-white/5">
        <div className="flex items-center gap-2">
          <MessageSquare className="w-3.5 h-3.5 text-cyan-400" />
          <span className="font-medium">Conversation</span>
          <select
            aria-label="Select conversation session"
            value={activeSessionId || ""}
            onChange={(e) => setActiveSessionId(e.target.value || null)}
            className="bg-black/60 border border-white/15 rounded px-2 py-0.5 text-[11px] text-white/90 max-w-[180px]"
          >
            {sessions.map((s) => (
              <option key={s.session_id} value={s.session_id}>
                {s.title}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={handleNewSession}
            className="p-1 rounded bg-white/10 hover:bg-white/20"
            title="New session"
          >
            <Plus className="w-3 h-3" />
          </button>
          {activeSessionId && (
            <>
              <button
                type="button"
                onClick={() => handleRenameSession(activeSessionId)}
                className="p-1 rounded hover:bg-white/15 text-white/60 hover:text-white"
                title="Rename session"
              >
                <Edit3 className="w-3 h-3" />
              </button>
              <button
                type="button"
                onClick={() => handleExportSession(activeSessionId)}
                className="p-1 rounded hover:bg-white/15 text-white/60 hover:text-white"
                title="Export session JSON"
              >
                <Download className="w-3 h-3" />
              </button>
              <button
                type="button"
                onClick={() => handleDeleteSession(activeSessionId)}
                className="p-1 rounded hover:bg-rose-500/20 text-white/60 hover:text-rose-300"
                title="Delete session"
              >
                <Trash2 className="w-3 h-3" />
              </button>
            </>
          )}
        </div>

        <div className="flex items-center gap-2">
          <div className="relative">
            <Search className="w-3 h-3 text-white/40 absolute left-2 top-1.5" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search..."
              className="bg-black/50 border border-white/15 rounded pl-6 pr-2 py-0.5 text-[11px] w-32 focus:outline-none focus:border-cyan-400/50"
            />
          </div>
          <button
            type="button"
            onClick={() => setCollapsed((c) => !c)}
            className="px-2 py-0.5 rounded bg-white/10 hover:bg-white/20 text-[10px]"
          >
            {collapsed ? "Show" : "Hide"}
          </button>
        </div>
      </div>

      {!collapsed && (
        <>
          <div className="flex-1 overflow-y-auto p-3 space-y-2">
            {filteredMessages.length === 0 ? (
              <div className="text-white/45 text-center py-8">Start a conversation or select a saved session.</div>
            ) : (
              filteredMessages.map((m) => (
                <div
                  key={m.message_id}
                  className={`rounded-xl px-3 py-2 max-w-[85%] ${
                    m.role === "user"
                      ? "ml-auto bg-cyan-500/20 border border-cyan-500/30 text-white"
                      : "mr-auto bg-white/[0.06] border border-white/10 text-white/90"
                  }`}
                >
                  <div className="whitespace-pre-wrap leading-relaxed">{m.content}</div>
                  <div className="mt-1 flex items-center gap-2 text-[10px] text-white/45">
                    <span>{new Date(m.created_at * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                    {m.task_id && <span className="text-cyan-300">Task: {m.task_id}</span>}
                    {m.error && <span className="text-rose-300">Error: {m.error}</span>}
                  </div>
                </div>
              ))
            )}
            <div ref={bottomRef} />
          </div>

          <form onSubmit={handleSend} className="flex items-center gap-2 p-2.5 border-t border-white/10 bg-black/40">
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Message AIRA..."
              className="flex-1 bg-white/5 border border-white/15 rounded-xl px-3 py-1.5 text-xs text-white placeholder-white/40 focus:outline-none focus:border-cyan-400/60"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              className="px-3 py-1.5 rounded-xl bg-cyan-500/25 hover:bg-cyan-500/40 disabled:opacity-40 border border-cyan-400/40 text-cyan-200 flex items-center gap-1"
            >
              <Send className="w-3.5 h-3.5" />
              <span>Send</span>
            </button>
          </form>
        </>
      )}
    </section>
  );
};
