/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState, useEffect } from "react";
import { X, Trash2, RotateCcw } from "lucide-react";
import { InteractionMode, RememberedPerson, SupportedLanguage } from "../types";

interface SettingsModalProps {
  isOpen: boolean;
  onClose: () => void;
  language: SupportedLanguage;
  onSelectLanguage: (lang: SupportedLanguage) => void;
  voice: string;
  onSelectVoice: (voice: string) => void;
  mode: InteractionMode;
  onSelectMode: (mode: InteractionMode, customPrompt?: string) => void;
  customPersonaPrompt: string;
  wakePhrase: string;
  onUpdateWakePhrase: (phrase: string) => void;
  isWakeWordEnabled: boolean;
  onToggleWakeWord: (enabled: boolean) => void;
  userName: string;
  rememberedPerson: RememberedPerson | null;
  onClearMemory: () => void;
  onClearHistory: () => void;
}

const LANGUAGES: { id: SupportedLanguage; label: string; hint: string }[] = [
  { id: "hi", label: "Hindi", hint: "Default" },
  { id: "en", label: "English", hint: "Fluent" },
  { id: "bn", label: "Bengali", hint: "বাংলা" },
  { id: "auto", label: "Auto", hint: "Adaptive" },
];

const VOICES: { id: string; label: string; hint: string }[] = [
  { id: "Aoede", label: "Aoede", hint: "Warm & Natural" },
  { id: "Kore", label: "Kore", hint: "Calm & Clear" },
];

const MODES: { id: InteractionMode; label: string }[] = [
  { id: "ASSISTANT", label: "Assistant" },
  { id: "FRIEND", label: "Friend" },
  { id: "PROFESSIONAL", label: "Professional" },
  { id: "CREATOR", label: "Creator (Souvik)" },
  { id: "GIRLFRIEND", label: "Girlfriend" },
  { id: "CUSTOM", label: "Custom" },
];

export const SettingsModal: React.FC<SettingsModalProps> = ({
  isOpen,
  onClose,
  language,
  onSelectLanguage,
  voice,
  onSelectVoice,
  mode,
  onSelectMode,
  customPersonaPrompt,
  wakePhrase,
  onUpdateWakePhrase,
  isWakeWordEnabled,
  onToggleWakeWord,
  userName,
  rememberedPerson,
  onClearMemory,
  onClearHistory,
}) => {
  const [draftWakePhrase, setDraftWakePhrase] = useState(wakePhrase);
  const [draftCustomPrompt, setDraftCustomPrompt] = useState(customPersonaPrompt);

  useEffect(() => {
    setDraftWakePhrase(wakePhrase);
  }, [wakePhrase]);

  useEffect(() => {
    setDraftCustomPrompt(customPersonaPrompt);
  }, [customPersonaPrompt]);

  if (!isOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/65 backdrop-blur-sm"
      role="dialog"
      aria-modal="true"
      aria-label="AIRA Preferences"
      onClick={onClose}
    >
      <div
        className="w-full max-w-md rounded-2xl border border-white/12 bg-[#0b0e17] text-slate-100 shadow-2xl overflow-hidden max-h-[88dvh] flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-white/10">
          <div>
            <h2 className="text-sm font-semibold tracking-wide text-white">Preferences</h2>
            <p className="text-xs text-slate-400 mt-0.5">Voice, language, and personal assistant settings</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-white/10 transition-colors"
            aria-label="Close settings"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Body */}
        <div className="p-5 space-y-5 overflow-y-auto">
          {/* Spoken Language */}
          <div>
            <div className="flex items-center justify-between mb-2">
              <label className="text-xs font-medium text-slate-300">Default Language</label>
              <span className="text-[11px] text-slate-500">Auto-adapts as you speak</span>
            </div>
            <div className="grid grid-cols-2 gap-2">
              {LANGUAGES.map((item) => {
                const active = language === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onSelectLanguage(item.id)}
                    className={`flex items-center justify-between px-3 py-2 rounded-xl border text-left text-xs transition-colors ${
                      active
                        ? "border-indigo-400/60 bg-indigo-500/15 text-white"
                        : "border-white/10 bg-white/[0.03] text-slate-300 hover:bg-white/[0.06]"
                    }`}
                  >
                    <span className="font-medium">{item.label}</span>
                    <span className="text-[10px] text-slate-400">{item.hint}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Voice */}
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-2">Voice</label>
            <div className="grid grid-cols-2 gap-2">
              {VOICES.map((item) => {
                const active = voice === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onSelectVoice(item.id)}
                    className={`flex flex-col px-3 py-2 rounded-xl border text-left transition-colors ${
                      active
                        ? "border-indigo-400/60 bg-indigo-500/15 text-white"
                        : "border-white/10 bg-white/[0.03] text-slate-300 hover:bg-white/[0.06]"
                    }`}
                  >
                    <span className="text-xs font-medium">{item.label}</span>
                    <span className="text-[10px] text-slate-400">{item.hint}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Personality Mode */}
          <div>
            <div className="flex items-center justify-between mb-2">
              <label className="text-xs font-medium text-slate-300">Conversation Mode</label>
              <span className="text-[11px] text-slate-500">Starts in Assistant Mode</span>
            </div>
            <div className="grid grid-cols-2 gap-2">
              {MODES.map((item) => {
                const active = mode === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => onSelectMode(item.id, item.id === "CUSTOM" ? draftCustomPrompt : undefined)}
                    className={`px-3 py-2 rounded-xl border text-left text-xs font-medium transition-colors ${
                      active
                        ? "border-indigo-400/60 bg-indigo-500/15 text-white"
                        : "border-white/10 bg-white/[0.03] text-slate-300 hover:bg-white/[0.06]"
                    }`}
                  >
                    {item.label}
                  </button>
                );
              })}
            </div>

            {mode === "CUSTOM" && (
              <div className="mt-2.5 flex gap-2">
                <input
                  type="text"
                  value={draftCustomPrompt}
                  onChange={(e) => setDraftCustomPrompt(e.target.value)}
                  placeholder="Describe how Aira should speak..."
                  className="flex-1 px-3 py-2 rounded-xl bg-white/[0.04] border border-white/10 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-400/60"
                />
                <button
                  type="button"
                  onClick={() => onSelectMode("CUSTOM", draftCustomPrompt)}
                  className="px-3 py-2 rounded-xl bg-indigo-500/25 hover:bg-indigo-500/35 border border-indigo-400/40 text-xs font-medium text-white transition-colors"
                >
                  Apply
                </button>
              </div>
            )}
          </div>

          {/* Wake Word */}
          <div className="pt-1 border-t border-white/10">
            <div className="flex items-center justify-between mb-2.5">
              <div>
                <div className="text-xs font-medium text-slate-300">Wake Word</div>
                <div className="text-[11px] text-slate-500">Hands-free activation phrase</div>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={isWakeWordEnabled}
                onClick={() => onToggleWakeWord(!isWakeWordEnabled)}
                className={`relative inline-flex h-5 w-9 items-center rounded-full transition-colors ${
                  isWakeWordEnabled ? "bg-indigo-500" : "bg-white/15"
                }`}
              >
                <span
                  className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white transition-transform ${
                    isWakeWordEnabled ? "translate-x-4" : "translate-x-1"
                  }`}
                />
              </button>
            </div>
            {isWakeWordEnabled && (
              <div className="flex gap-2">
                <input
                  type="text"
                  value={draftWakePhrase}
                  onChange={(e) => setDraftWakePhrase(e.target.value)}
                  className="flex-1 px-3 py-2 rounded-xl bg-white/[0.04] border border-white/10 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-indigo-400/60"
                  placeholder="Hey Aira"
                />
                <button
                  type="button"
                  onClick={() => onUpdateWakePhrase(draftWakePhrase.trim() || "Hey Aira")}
                  className="px-3 py-2 rounded-xl bg-white/10 hover:bg-white/15 text-xs font-medium text-white transition-colors"
                >
                  Save
                </button>
              </div>
            )}
          </div>

          {/* Simple Memory & Conversation Controls */}
          <div className="pt-3 border-t border-white/10 space-y-2.5">
            <div className="text-xs font-medium text-slate-300">Memory & Conversation</div>
            {(userName || rememberedPerson?.memory) && (
              <div className="px-3 py-2 rounded-xl bg-white/[0.03] border border-white/10 text-xs text-slate-300 space-y-0.5">
                {userName && (
                  <div>
                    <span className="text-slate-500">Remembered name: </span>
                    <span className="text-white">{userName}</span>
                  </div>
                )}
                {rememberedPerson?.memory && (
                  <div className="text-slate-400">{rememberedPerson.memory}</div>
                )}
              </div>
            )}
            <div className="grid grid-cols-2 gap-2">
              <button
                type="button"
                onClick={onClearHistory}
                className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl border border-white/10 bg-white/[0.03] hover:bg-white/[0.08] text-xs text-slate-200 transition-colors"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>New Chat</span>
              </button>
              <button
                type="button"
                onClick={onClearMemory}
                className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl border border-rose-500/25 bg-rose-500/10 hover:bg-rose-500/20 text-xs text-rose-200 transition-colors"
              >
                <Trash2 className="w-3.5 h-3.5" />
                <span>Reset Memory</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
