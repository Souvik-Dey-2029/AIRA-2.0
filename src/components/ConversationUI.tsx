/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState } from "react";
import {
  Mic,
  MicOff,
  Send,
  Settings,
  Square,
  MessageSquareText,
  Music,
  Pause,
  Play,
  X,
  Keyboard,
} from "lucide-react";
import { ConversationMessage, InteractionMode, SessionState } from "../types";
import { ResponsePanel, CollapsedResponseToggle } from "./ResponsePanel";

interface ConversationUIProps {
  state: SessionState;
  mode: InteractionMode;
  isMicActive: boolean;
  userVolume: number;
  messages: ConversationMessage[];
  isResponseVisible: boolean;
  onToggleResponseVisible: () => void;
  nowPlaying: string | null;
  isMusicPaused: boolean;
  onToggleMic: () => void;
  onInterrupt: () => void;
  onSendMessage: (text: string) => void;
  onOpenSettings: () => void;
  onToggleMusicPlayback: () => void;
  onStopMusic: () => void;
}

function getAvailabilityDisplay(state: SessionState, isMicActive: boolean): {
  label: string;
  dotClass: string;
} {
  if (state === "SPEAKING") {
    return { label: "Speaking", dotClass: "bg-indigo-400 animate-pulse" };
  }
  if (state === "THINKING") {
    return { label: "Thinking", dotClass: "bg-amber-400 animate-pulse" };
  }
  if (state === "CONNECTING" || state === "RECONNECTING") {
    return { label: "Connecting", dotClass: "bg-sky-400 animate-pulse" };
  }
  if (state === "DISCONNECTED" || state === "ERROR") {
    return { label: "Offline", dotClass: "bg-slate-500" };
  }
  if (isMicActive || state === "LISTENING") {
    return { label: "Listening", dotClass: "bg-emerald-400 animate-pulse" };
  }
  return { label: "Ready", dotClass: "bg-emerald-400" };
}

export const ConversationUI: React.FC<ConversationUIProps> = ({
  state,
  mode,
  isMicActive,
  userVolume,
  messages,
  isResponseVisible,
  onToggleResponseVisible,
  nowPlaying,
  isMusicPaused,
  onToggleMic,
  onInterrupt,
  onSendMessage,
  onOpenSettings,
  onToggleMusicPlayback,
  onStopMusic,
}) => {
  const [inputText, setInputText] = useState("");
  const [isTextBarOpen, setIsTextBarOpen] = useState(false);

  const availability = getAvailabilityDisplay(state, isMicActive);
  const isSpeaking = state === "SPEAKING";
  const isThinking = state === "THINKING";

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = inputText.trim();
    if (!trimmed) return;
    onSendMessage(trimmed);
    setInputText("");
  };

  return (
    <div className="pointer-events-none absolute inset-0 z-10 flex flex-col justify-between p-4 sm:p-6">
      {/* TOP BAR: Only AIRA branding + availability indicator on left, Response & Settings on right */}
      <header className="flex items-center justify-between w-full max-w-5xl mx-auto">
        <div className="pointer-events-auto flex items-center gap-3">
          <span className="text-base sm:text-lg font-semibold tracking-[0.22em] text-white">
            AIRA
          </span>
          <div className="flex items-center gap-1.5 text-xs text-slate-300">
            <span className={`w-2 h-2 rounded-full ${availability.dotClass}`} />
            <span>{availability.label}</span>
            {mode !== "ASSISTANT" && (
              <span className="text-slate-500 text-[11px] ml-1">· {mode.toLowerCase()}</span>
            )}
          </div>
        </div>

        <div className="pointer-events-auto flex items-center gap-2">
          {nowPlaying && (
            <div className="hidden sm:flex items-center gap-2 px-3 py-1.5 rounded-full bg-white/[0.06] border border-white/10 text-xs text-slate-200 max-w-[200px]">
              <Music className="w-3.5 h-3.5 text-indigo-300 shrink-0" />
              <span className="truncate">{nowPlaying}</span>
              <button
                type="button"
                onClick={onToggleMusicPlayback}
                className="text-slate-300 hover:text-white"
                aria-label={isMusicPaused ? "Resume music" : "Pause music"}
              >
                {isMusicPaused ? <Play className="w-3 h-3" /> : <Pause className="w-3 h-3" />}
              </button>
              <button
                type="button"
                onClick={onStopMusic}
                className="text-slate-400 hover:text-white"
                aria-label="Stop music"
              >
                <X className="w-3 h-3" />
              </button>
            </div>
          )}

          <button
            type="button"
            onClick={onToggleResponseVisible}
            className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border text-xs font-medium transition-colors ${
              isResponseVisible
                ? "bg-white/12 border-white/20 text-white"
                : "bg-slate-950/60 border-white/10 text-slate-300 hover:text-white hover:bg-white/10"
            }`}
            title="Toggle response panel and conversation history"
            aria-label="Toggle response panel and conversation history"
          >
            <MessageSquareText className="w-4 h-4" />
            <span className="hidden sm:inline">Responses</span>
          </button>

          <button
            type="button"
            onClick={onOpenSettings}
            className="p-2 rounded-xl border border-white/10 bg-slate-950/60 text-slate-300 hover:text-white hover:bg-white/10 transition-colors"
            title="Preferences"
            aria-label="Open preferences"
          >
            <Settings className="w-4 h-4" />
          </button>
        </div>
      </header>

      {/* BOTTOM AREA: Compact Read-Only Response Panel + Voice-First Mic Control */}
      <footer className="w-full max-w-3xl mx-auto flex flex-col items-center gap-3">
        {isResponseVisible ? (
          <ResponsePanel
            messages={messages}
            isVisible={isResponseVisible}
            onToggleVisible={onToggleResponseVisible}
            isThinking={isThinking}
          />
        ) : (
          <CollapsedResponseToggle
            hasMessages={messages.length > 0}
            onExpand={onToggleResponseVisible}
          />
        )}

        {/* Voice-First Control Dock */}
        <div className="pointer-events-auto flex flex-col items-center gap-2.5 w-full">
          {isTextBarOpen && (
            <form
              onSubmit={handleSubmit}
              className="w-full max-w-md flex items-center gap-2 px-3 py-1.5 rounded-full bg-slate-950/80 border border-white/15 backdrop-blur-md shadow-lg"
            >
              <input
                type="text"
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                placeholder="Ask Aira in Hindi, Bengali, or English..."
                className="flex-1 bg-transparent text-sm text-white placeholder-slate-400 focus:outline-none px-2 py-1"
              />
              <button
                type="submit"
                disabled={!inputText.trim()}
                className="p-2 rounded-full bg-indigo-500/85 hover:bg-indigo-500 disabled:opacity-40 text-white transition-colors"
                aria-label="Send message"
              >
                <Send className="w-3.5 h-3.5" />
              </button>
            </form>
          )}

          <div className="flex items-center gap-3">
            {/* Subtle optional keyboard input toggle */}
            <button
              type="button"
              onClick={() => setIsTextBarOpen((prev) => !prev)}
              className={`p-3 rounded-full border transition-colors ${
                isTextBarOpen
                  ? "bg-white/15 border-white/25 text-white"
                  : "bg-slate-950/70 border-white/10 text-slate-400 hover:text-white hover:bg-white/10"
              }`}
              title={isTextBarOpen ? "Hide text input" : "Type a message"}
              aria-label={isTextBarOpen ? "Hide text input" : "Type a message"}
            >
              <Keyboard className="w-4 h-4" />
            </button>

            {/* Primary Microphone / Interrupt Control */}
            <div className="relative flex items-center justify-center">
              {isMicActive && !isSpeaking && (
                <span
                  className="absolute inset-0 rounded-full bg-emerald-400/25 pointer-events-none transition-transform duration-100"
                  style={{
                    transform: `scale(${1.12 + Math.min(userVolume, 1) * 0.45})`,
                  }}
                />
              )}

              {isSpeaking ? (
                <button
                  type="button"
                  onClick={onInterrupt}
                  className="relative flex items-center justify-center w-14 h-14 rounded-full bg-indigo-500/90 hover:bg-indigo-500 text-white shadow-[0_0_24px_rgba(99,102,241,0.45)] border border-indigo-300/40 transition-all"
                  title="Tap to stop speaking"
                  aria-label="Interrupt Aira"
                >
                  <Square className="w-5 h-5 fill-current" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={onToggleMic}
                  className={`relative flex items-center justify-center w-14 h-14 rounded-full border transition-all ${
                    isMicActive
                      ? "bg-emerald-500/90 hover:bg-emerald-500 border-emerald-300/50 text-white shadow-[0_0_24px_rgba(16,185,129,0.4)]"
                      : "bg-slate-900/90 hover:bg-slate-800 border-white/15 text-slate-100 shadow-lg"
                  }`}
                  title={isMicActive ? "Mute microphone" : "Speak to Aira"}
                  aria-label={isMicActive ? "Mute microphone" : "Enable microphone"}
                >
                  {isMicActive ? <Mic className="w-6 h-6" /> : <MicOff className="w-5 h-5" />}
                </button>
              )}
            </div>

            {/* Spacer to keep the mic perfectly centered */}
            <div className="w-10 h-10" aria-hidden="true" />
          </div>
        </div>
      </footer>
    </div>
  );
};
