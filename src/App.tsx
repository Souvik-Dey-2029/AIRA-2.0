/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useState, useEffect, useRef } from "react";
import { LiveSession } from "./services/live-session";
import { WakeWordService } from "./services/wake-word";
import { ParticleOrbScene } from "./components/ParticleOrbScene";
import { ConversationUI } from "./components/ConversationUI";
import { SettingsModal } from "./components/SettingsModal";
import { TaskBoxPanel } from "./components/TaskBoxPanel";
import { DesktopConversationPanel } from "./components/DesktopConversationPanel";
import { AudioReactiveController } from "./lib/audio-reactive";
import {
  SessionState,
  AiraEmotion,
  RememberedPerson,
  InteractionMode,
  SupportedLanguage,
  ConversationMessage,
} from "./types";

export default function App() {
  const [state, setState] = useState<SessionState>("DISCONNECTED");
  const [emotion, setEmotion] = useState<AiraEmotion>("NEUTRAL");
  const [userVolume, setUserVolume] = useState(0);
  const [airaVolume, setAiraVolume] = useState(0);
  const [isMicActive, setIsMicActive] = useState(false);

  // Real conversation messages for the compact read-only response panel & history
  const [messages, setMessages] = useState<ConversationMessage[]>([]);
  const [isResponseVisible, setIsResponseVisible] = useState(true);
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [isMobileTasksOpen, setIsMobileTasksOpen] = useState(false);

  // Essential preferences (always start fresh in Assistant Mode; default spoken language: Hindi)
  const [interactionMode, setInteractionMode] = useState<InteractionMode>("ASSISTANT");
  const [preferredLanguage, setPreferredLanguage] = useState<SupportedLanguage>(() => {
    try {
      const saved = localStorage.getItem("aira_language") as SupportedLanguage | null;
      return saved && ["hi", "en", "bn", "auto"].includes(saved) ? saved : "hi";
    } catch {
      return "hi";
    }
  });
  const [airaVoice, setAiraVoice] = useState<string>(() => {
    try {
      return localStorage.getItem("aira_voice") || "Aoede";
    } catch {
      return "Aoede";
    }
  });
  const [customPersonaPrompt, setCustomPersonaPrompt] = useState<string>(() => {
    try {
      return localStorage.getItem("aira_custom_persona") || "";
    } catch {
      return "";
    }
  });

  // Simple lightweight memory
  const [userName, setUserName] = useState<string>(() => {
    try {
      return localStorage.getItem("aira_user_name") || "";
    } catch {
      return "";
    }
  });
  const [rememberedPerson, setRememberedPerson] = useState<RememberedPerson | null>(() => {
    try {
      const raw = localStorage.getItem("aira_remembered_person");
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  });

  // Wake-word settings
  const [wakePhrase, setWakePhrase] = useState<string>(() => {
    try {
      return localStorage.getItem("aira_wake_phrase") || "Hey Aira";
    } catch {
      return "Hey Aira";
    }
  });
  const [isWakeWordEnabled, setIsWakeWordEnabled] = useState<boolean>(() => {
    try {
      return localStorage.getItem("aira_wake_enabled") !== "false";
    } catch {
      return true;
    }
  });

  // Background music playback (only used if user asks Aira to play music)
  const [nowPlaying, setNowPlaying] = useState<string | null>(null);
  const [isMusicPaused, setIsMusicPaused] = useState(false);

  const sessionRef = useRef<LiveSession | null>(null);
  const wakeWordRef = useRef<WakeWordService | null>(null);
  const audioReactiveRef = useRef<AudioReactiveController>(new AudioReactiveController());
  const musicFrameRef = useRef<HTMLIFrameElement>(null);
  const hasGreetedRef = useRef<boolean>(false);

  // Duck background music volume when Aira speaks
  useEffect(() => {
    if (musicFrameRef.current?.contentWindow) {
      const volume = state === "SPEAKING" ? 15 : 85;
      musicFrameRef.current.contentWindow.postMessage(
        JSON.stringify({ event: "command", func: "setVolume", args: [volume] }),
        "*"
      );
    }
  }, [state]);

  // Smooth audio-reactive energy update for the orb
  useEffect(() => {
    let animId: number;
    const tick = () => {
      const isSpeaking = state === "SPEAKING";
      const rawVolume = sessionRef.current ? sessionRef.current.getInstantAiraVolume() : airaVolume;
      audioReactiveRef.current.update(rawVolume || airaVolume, isSpeaking);
      animId = requestAnimationFrame(tick);
    };
    animId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(animId);
  }, [state, airaVolume]);

  const deriveEmotionFromTranscript = (text: string) => {
    const lower = text.toLowerCase();
    if (interactionMode === "PROFESSIONAL") {
      setEmotion(lower.includes("analyze") || lower.includes("why") ? "THOUGHTFUL" : "NEUTRAL");
      return;
    }
    if (lower.includes("haha") || lower.includes("hehe") || lower.includes("funny")) {
      setEmotion("AMUSED");
    } else if (lower.includes("नमस्ते") || lower.includes("great") || lower.includes("बढ़िया") || lower.includes("ভালো")) {
      setEmotion("HAPPY");
    } else if (lower.includes("sorry") || lower.includes("help") || lower.includes("चिंता") || lower.includes("मदद")) {
      setEmotion("SUPPORTIVE");
    } else {
      setEmotion("NEUTRAL");
    }
  };

  const appendTranscript = (role: "user" | "model", text: string, isChunk?: boolean) => {
    const clean = text.trim();
    if (!clean) return;

    setMessages((prev) => {
      const last = prev[prev.length - 1];
      if (isChunk && last && last.role === role && Date.now() - last.timestamp < 8000) {
        const merged = last.text.endsWith(clean) ? last.text : `${last.text} ${clean}`.replace(/\s+/g, " ");
        return [...prev.slice(0, -1), { ...last, text: merged, timestamp: Date.now() }];
      }
      return [
        ...prev.slice(-49),
        {
          id: `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
          role,
          text: clean,
          timestamp: Date.now(),
        },
      ];
    });
  };

  const handleStopMusic = () => {
    setNowPlaying(null);
    setIsMusicPaused(false);
    if (musicFrameRef.current) {
      musicFrameRef.current.src = "";
    }
  };

  const handleToggleMusicPlayback = () => {
    if (musicFrameRef.current?.contentWindow) {
      const func = isMusicPaused ? "playVideo" : "pauseVideo";
      musicFrameRef.current.contentWindow.postMessage(
        JSON.stringify({ event: "command", func, args: [] }),
        "*"
      );
      setIsMusicPaused(!isMusicPaused);
    }
  };

  const handleToolCall = (name: string, args: any) => {
    if (name === "setInteractionMode" && args?.mode) {
      const targetMode = args.mode as InteractionMode;
      setInteractionMode(targetMode);
      if (args.customPersonaPrompt) {
        setCustomPersonaPrompt(args.customPersonaPrompt);
        try {
          localStorage.setItem("aira_custom_persona", args.customPersonaPrompt);
        } catch {}
      }
    } else if (name === "rememberPerson" && args?.name) {
      const person: RememberedPerson = {
        name: args.name,
        nickname: args.nickname,
        relation: args.relation,
        favoriteThings: Array.isArray(args.favoriteThings)
          ? args.favoriteThings
          : args.favoriteThings
          ? [args.favoriteThings]
          : [],
        memory: args.memory,
        lastUpdated: new Date().toLocaleDateString(),
      };
      setRememberedPerson(person);
      setUserName(person.name);
      try {
        localStorage.setItem("aira_remembered_person", JSON.stringify(person));
        localStorage.setItem("aira_user_name", person.name);
      } catch {}
      sessionRef.current?.setUserName(person.name);
      if (person.memory) {
        sessionRef.current?.setMemorySummary(person.memory);
      }
    } else if (name === "expressEmotion" && args?.emotion) {
      setEmotion(args.emotion as AiraEmotion);
    } else if (name === "singSong") {
      setEmotion("SINGING");
    } else if (name === "playMusic" && args?.query) {
      setNowPlaying(args.query);
      setIsMusicPaused(false);
      if (musicFrameRef.current) {
        musicFrameRef.current.src = `https://www.youtube.com/embed?listType=search&list=${encodeURIComponent(
          args.query + " audio"
        )}&autoplay=1&enablejsapi=1`;
      }
    } else if (name === "controlMusic" && args?.action) {
      if (args.action === "pause") {
        setIsMusicPaused(true);
        musicFrameRef.current?.contentWindow?.postMessage(
          JSON.stringify({ event: "command", func: "pauseVideo", args: [] }),
          "*"
        );
      } else if (args.action === "resume") {
        setIsMusicPaused(false);
        musicFrameRef.current?.contentWindow?.postMessage(
          JSON.stringify({ event: "command", func: "playVideo", args: [] }),
          "*"
        );
      } else if (args.action === "stop") {
        handleStopMusic();
      } else if (args.action === "volume" && typeof args.volume === "number") {
        musicFrameRef.current?.contentWindow?.postMessage(
          JSON.stringify({ event: "command", func: "setVolume", args: [args.volume] }),
          "*"
        );
      }
    }
  };

  const initializeSession = () => {
    if (sessionRef.current) return sessionRef.current;

    const session = new LiveSession(
      "",
      (newState) => {
        setState(newState);
        if (newState === "IDLE") {
          audioReactiveRef.current.reset();
        }
      },
      (uVol) => setUserVolume(uVol),
      (aVol) => setAiraVolume(aVol),
      (role, text, isChunk) => {
        appendTranscript(role, text, isChunk);
        if (role === "model") {
          deriveEmotionFromTranscript(text);
        } else if (!isChunk) {
          wakeWordRef.current?.checkTranscript(text);
        }
      },
      (name, args) => handleToolCall(name, args),
      (error) => {
        console.warn("Session notice:", error);
      },
      (micActive) => {
        setIsMicActive(micActive);
      },
      (newMode) => {
        setInteractionMode(newMode);
      }
    );

    if (userName) session.setUserName(userName);
    if (rememberedPerson?.memory) session.setMemorySummary(rememberedPerson.memory);
    session.setInteractionMode(interactionMode, customPersonaPrompt);
    session.setPreferredLanguage(preferredLanguage);

    sessionRef.current = session;
    return session;
  };

  const reconnectWithCurrentSettings = (nextMode?: InteractionMode, nextLang?: SupportedLanguage, nextPrompt?: string) => {
    const wasMicActive = isMicActive;
    if (sessionRef.current) {
      sessionRef.current.disconnect();
      sessionRef.current = null;
    }
    setTimeout(() => {
      const fresh = initializeSession();
      if (nextMode) fresh.setInteractionMode(nextMode, nextPrompt);
      if (nextLang) fresh.setPreferredLanguage(nextLang);
      fresh.connect(wasMicActive).catch(() => {});
    }, 250);
  };

  const handleSelectMode = (newMode: InteractionMode, customPrompt?: string) => {
    setInteractionMode(newMode);
    if (customPrompt !== undefined) {
      setCustomPersonaPrompt(customPrompt);
      try {
        localStorage.setItem("aira_custom_persona", customPrompt);
      } catch {}
    }
    sessionRef.current?.setInteractionMode(newMode, customPrompt);
    if (state !== "DISCONNECTED") {
      reconnectWithCurrentSettings(newMode, preferredLanguage, customPrompt);
    }
  };

  const handleSelectLanguage = (lang: SupportedLanguage) => {
    setPreferredLanguage(lang);
    try {
      localStorage.setItem("aira_language", lang);
    } catch {}
    sessionRef.current?.setPreferredLanguage(lang);
    if (state !== "DISCONNECTED") {
      reconnectWithCurrentSettings(interactionMode, lang, customPersonaPrompt);
    }
  };

  const handleSelectVoice = (newVoice: string) => {
    setAiraVoice(newVoice);
    try {
      localStorage.setItem("aira_voice", newVoice);
    } catch {}
    if (state !== "DISCONNECTED") {
      reconnectWithCurrentSettings(interactionMode, preferredLanguage, customPersonaPrompt);
    }
  };

  const handleUpdateWakePhrase = (phrase: string) => {
    setWakePhrase(phrase);
    wakeWordRef.current?.setPhrase(phrase);
  };

  const handleToggleWakeWord = (enabled: boolean) => {
    setIsWakeWordEnabled(enabled);
    wakeWordRef.current?.setEnabled(enabled);
  };

  const handleClearMemory = () => {
    setUserName("");
    setRememberedPerson(null);
    sessionRef.current?.clearUserName();
    try {
      localStorage.removeItem("aira_user_name");
      localStorage.removeItem("aira_remembered_person");
    } catch {}
  };

  const handleClearHistory = () => {
    setMessages([]);
    hasGreetedRef.current = false;
    sessionRef.current?.clearHistory();
    setIsSettingsOpen(false);
    // Start the fresh conversation with a short natural Hindi greeting
    const session = initializeSession();
    hasGreetedRef.current = true;
    session.sendInitialGreeting(true);
  };

  const handleWakeDetected = () => {
    const session = initializeSession();
    if (state === "DISCONNECTED") {
      session.connect(true).then(() => {
        if (!hasGreetedRef.current) {
          hasGreetedRef.current = true;
          session.sendInitialGreeting(true);
        }
      });
      return;
    }
    if (!isMicActive) {
      session.enableMic();
    }
  };

  const handleToggleMic = async () => {
    const session = initializeSession();
    if (state === "DISCONNECTED") {
      await session.connect(true);
      if (!hasGreetedRef.current) {
        hasGreetedRef.current = true;
        await session.sendInitialGreeting(true);
      }
      return;
    }

    const enabled = await session.toggleMic();
    if (enabled && !hasGreetedRef.current && messages.length === 0) {
      hasGreetedRef.current = true;
      await session.sendInitialGreeting(true);
    }
  };

  const handleSendMessage = async (text: string) => {
    let session = sessionRef.current;
    if (!session || state === "DISCONNECTED") {
      session = initializeSession();
      await session.connect(false);
    }
    hasGreetedRef.current = true;
    await session.sendTextMessage(text);
  };

  const handleInterrupt = () => {
    sessionRef.current?.interrupt();
    audioReactiveRef.current.reset();
  };

  // Initialize wake word listener
  useEffect(() => {
    const wakeService = new WakeWordService(
      {
        phrase: wakePhrase,
        enabled: isWakeWordEnabled,
        matchMode: "contains",
      },
      () => handleWakeDetected(),
      () => {}
    );
    wakeWordRef.current = wakeService;
    return () => {
      wakeService.destroy();
    };
  }, []);

  // Connect cleanly on launch in Assistant Mode with a brief Hindi greeting ready
  useEffect(() => {
    const timer = setTimeout(() => {
      const session = initializeSession();
      session
        .connect(false)
        .then(() => {
          if (!hasGreetedRef.current) {
            hasGreetedRef.current = true;
            session.sendInitialGreeting(false);
          }
        })
        .catch(() => {});
    }, 350);

    return () => {
      clearTimeout(timer);
      sessionRef.current?.disconnect();
    };
  }, []);

  return (
    <main
      className="relative w-full h-[100dvh] overflow-hidden text-white select-none"
      style={{
        background: "radial-gradient(circle at 50% 50%, #0a0d18 0%, #04050a 60%, #020204 100%)",
      }}
    >
      {/* THREE-REGION DESKTOP LAYOUT (LEFT: 20% TASKS, CENTRE: ORB, RIGHT: 29% CONVERSATION) */}
      <div className="relative w-full h-full grid grid-cols-1 lg:grid-cols-[minmax(260px,20vw)_minmax(0,1fr)_minmax(360px,29vw)] gap-3 p-3">
        {/* LEFT — TASK BOX (Desktop: top-left content-driven; Mobile: collapsible drawer) */}
        <div className="hidden lg:flex flex-col items-start justify-start pt-12 z-20 pointer-events-none">
          <TaskBoxPanel />
        </div>

        {/* Mobile/Tablet Task Drawer Toggle + Drawer */}
        <div className="lg:hidden fixed top-20 left-3 z-30">
          <button
            type="button"
            onClick={() => setIsMobileTasksOpen((v) => !v)}
            className="px-3 py-1.5 rounded-xl border border-white/15 bg-black/70 backdrop-blur-xl text-xs text-white/90 shadow-lg hover:bg-white/10"
          >
            {isMobileTasksOpen ? "Close Tasks" : "Tasks"}
          </button>
          {isMobileTasksOpen && (
            <div className="mt-2 w-[min(88vw,360px)]">
              <TaskBoxPanel />
            </div>
          )}
        </div>

        {/* CENTRE — ORIGINAL AIRA ORB + VOICE CONTROLS */}
        <section
          aria-label="AIRA Orb Workspace"
          className="relative w-full h-full min-h-[320px] overflow-hidden"
        >
          <ParticleOrbScene
            state={state}
            emotion={emotion}
            userVolume={userVolume}
            airaVolume={airaVolume}
            isMicActive={isMicActive}
            mode={interactionMode}
          />

          <ConversationUI
            state={state}
            mode={interactionMode}
            isMicActive={isMicActive}
            userVolume={userVolume}
            messages={messages}
            isResponseVisible={isResponseVisible}
            onToggleResponseVisible={() => setIsResponseVisible((v) => !v)}
            nowPlaying={nowPlaying}
            isMusicPaused={isMusicPaused}
            onToggleMic={handleToggleMic}
            onInterrupt={handleInterrupt}
            onSendMessage={handleSendMessage}
            onOpenSettings={() => setIsSettingsOpen(true)}
            onToggleMusicPlayback={handleToggleMusicPlayback}
            onStopMusic={handleStopMusic}
          />
        </section>

        {/* RIGHT — VERTICAL CONVERSATION PANEL */}
        <div className="h-[44dvh] lg:h-[calc(100dvh-1.5rem)] z-20 flex flex-col">
          <DesktopConversationPanel />
        </div>
      </div>

      {/* SIMPLE PREFERENCES MODAL */}
      <SettingsModal
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
        language={preferredLanguage}
        onSelectLanguage={handleSelectLanguage}
        voice={airaVoice}
        onSelectVoice={handleSelectVoice}
        mode={interactionMode}
        onSelectMode={handleSelectMode}
        customPersonaPrompt={customPersonaPrompt}
        wakePhrase={wakePhrase}
        onUpdateWakePhrase={handleUpdateWakePhrase}
        isWakeWordEnabled={isWakeWordEnabled}
        onToggleWakeWord={handleToggleWakeWord}
        userName={userName}
        rememberedPerson={rememberedPerson}
        onClearMemory={handleClearMemory}
        onClearHistory={handleClearHistory}
      />

      {/* HIDDEN MUSIC PLAYER (ONLY ACTIVE WHEN USER ASKS TO PLAY MUSIC) */}
      <iframe
        id="music-player-frame"
        ref={musicFrameRef}
        title="Background Music"
        className="hidden pointer-events-none"
        allow="autoplay"
      />
    </main>
  );
}
