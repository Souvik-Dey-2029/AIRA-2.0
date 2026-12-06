/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useEffect, useRef, useState } from "react";
import { Check, Copy, ChevronDown, ChevronUp, History, MessageSquareText } from "lucide-react";
import { ConversationMessage } from "../types";

interface ResponsePanelProps {
  messages: ConversationMessage[];
  isVisible: boolean;
  onToggleVisible: () => void;
  isThinking: boolean;
}

function renderInlineFormatting(text: string): React.ReactNode[] {
  // Split inline code first, then bold and URLs
  const tokens = text.split(/(`[^`]+`|\*\*[^*]+\*\*|https?:\/\/[^\s)]+)/g);
  return tokens.map((token, idx) => {
    if (token.startsWith("`") && token.endsWith("`") && token.length > 2) {
      return (
        <code
          key={idx}
          className="px-1.5 py-0.5 rounded bg-white/10 text-indigo-200 font-mono text-[12px]"
        >
          {token.slice(1, -1)}
        </code>
      );
    }
    if (token.startsWith("**") && token.endsWith("**") && token.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-white">
          {token.slice(2, -2)}
        </strong>
      );
    }
    if (/^https?:\/\//.test(token)) {
      return (
        <a
          key={idx}
          href={token}
          target="_blank"
          rel="noopener noreferrer"
          className="text-sky-300 underline underline-offset-2 hover:text-sky-200 break-all"
        >
          {token}
        </a>
      );
    }
    return <React.Fragment key={idx}>{token}</React.Fragment>;
  });
}

const CodeBlock: React.FC<{ language: string; code: string }> = ({ language, code }) => {
  const [copied, setCopied] = useState(false);

  const handleCopyCode = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // ignore clipboard restriction
    }
  };

  return (
    <div className="my-2 rounded-lg overflow-hidden border border-white/10 bg-black/50">
      <div className="flex items-center justify-between px-3 py-1.5 bg-white/[0.04] border-b border-white/10">
        <span className="text-[10px] font-mono uppercase tracking-wider text-slate-400">
          {language || "code"}
        </span>
        <button
          type="button"
          onClick={handleCopyCode}
          className="flex items-center gap-1 text-[11px] text-slate-300 hover:text-white transition-colors"
          aria-label="Copy code"
        >
          {copied ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
          <span>{copied ? "Copied" : "Copy"}</span>
        </button>
      </div>
      <pre className="p-3 overflow-x-auto text-[12px] leading-relaxed font-mono text-slate-200 select-text">
        <code>{code}</code>
      </pre>
    </div>
  );
};

const FormattedMessageBody: React.FC<{ text: string }> = ({ text }) => {
  const segments = text.split(/(```[\s\S]*?```)/g);

  return (
    <div className="space-y-1.5 text-[13px] sm:text-[14px] leading-relaxed text-slate-100 select-text break-words">
      {segments.map((segment, segIdx) => {
        if (segment.startsWith("```") && segment.endsWith("```")) {
          const inner = segment.slice(3, -3);
          const newlineIndex = inner.indexOf("\n");
          const language = newlineIndex !== -1 ? inner.slice(0, newlineIndex).trim() : "";
          const code = newlineIndex !== -1 ? inner.slice(newlineIndex + 1).trimEnd() : inner.trim();
          return <CodeBlock key={segIdx} language={language} code={code} />;
        }

        const lines = segment.split("\n").filter((line, idx, arr) => {
          if (line.trim() !== "") return true;
          return idx > 0 && idx < arr.length - 1;
        });

        return (
          <div key={segIdx} className="space-y-1">
            {lines.map((line, lineIdx) => {
              const trimmed = line.trim();
              if (!trimmed) return <div key={lineIdx} className="h-1" />;

              const bulletMatch = trimmed.match(/^[-*•]\s+(.*)$/);
              if (bulletMatch) {
                return (
                  <div key={lineIdx} className="flex items-start gap-2 pl-1">
                    <span className="text-indigo-300/80 mt-0.5">•</span>
                    <span>{renderInlineFormatting(bulletMatch[1])}</span>
                  </div>
                );
              }

              const orderedMatch = trimmed.match(/^(\d+\.)\s+(.*)$/);
              if (orderedMatch) {
                return (
                  <div key={lineIdx} className="flex items-start gap-2 pl-1">
                    <span className="text-indigo-300/80 font-mono text-[12px] mt-0.5">
                      {orderedMatch[1]}
                    </span>
                    <span>{renderInlineFormatting(orderedMatch[2])}</span>
                  </div>
                );
              }

              return <p key={lineIdx}>{renderInlineFormatting(trimmed)}</p>;
            })}
          </div>
        );
      })}
    </div>
  );
};

export const ResponsePanel: React.FC<ResponsePanelProps> = ({
  messages,
  isVisible,
  onToggleVisible,
  isThinking,
}) => {
  const [viewMode, setViewMode] = useState<"latest" | "history">("latest");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  const modelMessages = messages.filter((m) => m.role === "model");
  const latestAiraMessage = modelMessages[modelMessages.length - 1] || null;

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [messages, viewMode, isVisible, isThinking]);

  const handleCopy = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      setTimeout(() => setCopiedId(null), 1800);
    } catch {
      // ignore clipboard restriction
    }
  };

  if (!isVisible) return null;

  const hasContent = messages.length > 0 || isThinking;
  if (!hasContent) return null;

  return (
    <section
      aria-label="Aira Response Panel"
      className="pointer-events-auto w-full max-w-xl mx-auto rounded-2xl border border-white/10 bg-slate-950/70 backdrop-blur-md shadow-[0_12px_36px_rgba(0,0,0,0.45)] overflow-hidden transition-all"
    >
      {/* Compact Header */}
      <div className="flex items-center justify-between px-3.5 py-2 border-b border-white/[0.07] bg-white/[0.02]">
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setViewMode("latest")}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium transition-colors ${
              viewMode === "latest"
                ? "bg-white/12 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <MessageSquareText className="w-3.5 h-3.5" />
            <span>Aira</span>
          </button>
          <button
            type="button"
            onClick={() => setViewMode("history")}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-medium transition-colors ${
              viewMode === "history"
                ? "bg-white/12 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <History className="w-3.5 h-3.5" />
            <span>History ({messages.length})</span>
          </button>
        </div>

        <div className="flex items-center gap-1">
          {viewMode === "latest" && latestAiraMessage && (
            <button
              type="button"
              onClick={() => handleCopy(latestAiraMessage.id, latestAiraMessage.text)}
              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] text-slate-300 hover:text-white hover:bg-white/10 transition-colors"
              title="Copy response"
            >
              {copiedId === latestAiraMessage.id ? (
                <>
                  <Check className="w-3 h-3 text-emerald-400" />
                  <span className="text-emerald-300">Copied</span>
                </>
              ) : (
                <>
                  <Copy className="w-3 h-3" />
                  <span className="hidden sm:inline">Copy</span>
                </>
              )}
            </button>
          )}

          <button
            type="button"
            onClick={onToggleVisible}
            className="p-1 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 transition-colors"
            title="Collapse response panel"
            aria-label="Collapse response panel"
          >
            <ChevronDown className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Read-Only Scrollable Body */}
      <div
        ref={scrollRef}
        className="px-4 py-3 max-h-[24vh] sm:max-h-[28vh] overflow-y-auto select-text"
      >
        {viewMode === "latest" ? (
          <div>
            {latestAiraMessage ? (
              <FormattedMessageBody text={latestAiraMessage.text} />
            ) : null}
            {isThinking && (
              <div className="flex items-center gap-2 text-xs text-slate-400 mt-1">
                <span className="inline-block w-1.5 h-1.5 rounded-full bg-indigo-400 animate-pulse" />
                <span>Thinking…</span>
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-3">
            {messages.map((msg) => (
              <div
                key={msg.id}
                className={`rounded-xl px-3 py-2 border ${
                  msg.role === "model"
                    ? "bg-white/[0.04] border-white/[0.08]"
                    : "bg-indigo-500/[0.08] border-indigo-400/15"
                }`}
              >
                <div className="flex items-center justify-between mb-1">
                  <span className="text-[10px] font-medium uppercase tracking-wider text-slate-400">
                    {msg.role === "model" ? "Aira" : "You"}
                  </span>
                  <div className="flex items-center gap-2">
                    <span className="text-[10px] text-slate-500">
                      {new Date(msg.timestamp).toLocaleTimeString([], {
                        hour: "2-digit",
                        minute: "2-digit",
                      })}
                    </span>
                    {msg.role === "model" && (
                      <button
                        type="button"
                        onClick={() => handleCopy(msg.id, msg.text)}
                        className="text-slate-400 hover:text-white transition-colors"
                        title="Copy message"
                        aria-label="Copy message"
                      >
                        {copiedId === msg.id ? (
                          <Check className="w-3 h-3 text-emerald-400" />
                        ) : (
                          <Copy className="w-3 h-3" />
                        )}
                      </button>
                    )}
                  </div>
                </div>
                <FormattedMessageBody text={msg.text} />
              </div>
            ))}
            {isThinking && (
              <div className="flex items-center gap-2 text-xs text-slate-400 px-1">
                <span className="inline-block w-1.5 h-1.5 rounded-full bg-indigo-400 animate-pulse" />
                <span>Thinking…</span>
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
};

export const CollapsedResponseToggle: React.FC<{
  hasMessages: boolean;
  onExpand: () => void;
}> = ({ hasMessages, onExpand }) => {
  if (!hasMessages) return null;
  return (
    <button
      type="button"
      onClick={onExpand}
      className="pointer-events-auto inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs text-slate-300 hover:text-white bg-slate-950/70 hover:bg-slate-900/80 border border-white/10 backdrop-blur-md transition-colors"
    >
      <ChevronUp className="w-3.5 h-3.5" />
      <span>Show response</span>
    </button>
  );
};
