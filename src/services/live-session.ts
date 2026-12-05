/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import { AudioCapture, AudioStreamer } from "../lib/audio-manager";
import { desktopBridgeClient } from "../extensions/desktop-tools";
import { SessionState, InteractionMode, SupportedLanguage } from "../types";

export class LiveSession {
  private ws: WebSocket | null = null;
  private audioCapture: AudioCapture | null = null;
  private audioStreamer: AudioStreamer | null = null;
  private stateChangeCallback: (state: SessionState) => void;
  private transcriptCallback?: (role: "user" | "model", text: string, isChunk?: boolean) => void;
  private toolCallCallback?: (name: string, args: any) => void;
  private errorCallback?: (errorMessage: string) => void;
  private micStatusCallback?: (active: boolean, message?: string) => void;
  private onUserVolumeCallback?: (volume: number) => void;
  private onModeChangeCallback?: (mode: InteractionMode) => void;

  public isMicActive: boolean = false;
  public currentState: SessionState = "DISCONNECTED";
  private isConnecting: boolean = false;
  private isFallbackMode: boolean = false;
  private history: { role: "user" | "model"; parts: { text: string }[] }[] = [];
  private userName: string = "";
  private memorySummary: string = "";
  public currentMode: InteractionMode = "ASSISTANT";
  public currentLanguage: SupportedLanguage = "hi";
  public customPersonaPrompt: string = "";
  private speechInterval: ReturnType<typeof setInterval> | null = null;
  private seenToolCallIds = new Set<string>();
  private recentToolSignatures = new Map<string, number>();

  private shouldExecuteClientTool(name: string, args: any, id?: string): boolean {
    // Desktop automation tools execute once on the server bridge — never double-run on client
    if (name === "desktopAction" || name === "confirmDesktopAction" || name === "interruptDesktopAction") {
      return false;
    }
    const cleanId = (id || "").trim();
    if (cleanId && this.seenToolCallIds.has(cleanId)) {
      return false;
    }
    const sig = `${name}::${JSON.stringify(args || {})}`;
    const now = Date.now();
    const prev = this.recentToolSignatures.get(sig);
    if (prev && now - prev < 3000) {
      return false;
    }
    if (cleanId) this.seenToolCallIds.add(cleanId);
    this.recentToolSignatures.set(sig, now);
    return true;
  }

  constructor(
    _apiKey: string,
    onStateChange: (state: SessionState) => void,
    onUserVolume?: (volume: number) => void,
    onAiraVolume?: (volume: number) => void,
    onTranscript?: (role: "user" | "model", text: string, isChunk?: boolean) => void,
    onToolCall?: (name: string, args: any) => void,
    onError?: (errorMessage: string) => void,
    onMicStatus?: (active: boolean, message?: string) => void,
    onModeChange?: (mode: InteractionMode) => void
  ) {
    this.stateChangeCallback = (st: SessionState) => {
      this.currentState = st;
      onStateChange(st);
    };
    this.transcriptCallback = onTranscript;
    this.toolCallCallback = onToolCall;
    this.errorCallback = onError;
    this.micStatusCallback = onMicStatus;
    this.onUserVolumeCallback = onUserVolume;
    this.onModeChangeCallback = onModeChange;

    this.audioStreamer = new AudioStreamer();
    if (onAiraVolume) this.audioStreamer.onVolume = onAiraVolume;

    // Always launch fresh in Assistant Mode; restore only user language/name preferences
    this.currentMode = "ASSISTANT";
    try {
      this.userName = localStorage.getItem("aira_user_name") || "";
      const savedLang = localStorage.getItem("aira_language") as SupportedLanguage | null;
      this.currentLanguage = savedLang && ["hi", "en", "bn", "auto"].includes(savedLang) ? savedLang : "hi";
      this.customPersonaPrompt = localStorage.getItem("aira_custom_persona") || "";
    } catch {
      this.userName = "";
      this.currentLanguage = "hi";
    }

    this.setupAudioCapture();
  }

  public setInteractionMode(mode: InteractionMode, customPrompt?: string) {
    this.currentMode = mode;
    if (customPrompt !== undefined) {
      this.customPersonaPrompt = customPrompt;
      try {
        localStorage.setItem("aira_custom_persona", customPrompt);
      } catch {}
    }
    if (this.onModeChangeCallback) {
      this.onModeChangeCallback(mode);
    }
  }

  public setPreferredLanguage(lang: SupportedLanguage) {
    this.currentLanguage = lang;
    try {
      localStorage.setItem("aira_language", lang);
    } catch {}
  }

  public setMemorySummary(summary: string) {
    this.memorySummary = summary.trim();
  }

  public clearHistory() {
    this.history = [];
  }

  private setupAudioCapture() {
    this.audioCapture = new AudioCapture(
      (base64) => {
        if (this.isMicActive) {
          if (this.ws && this.ws.readyState === WebSocket.OPEN && !this.isFallbackMode) {
            this.ws.send(JSON.stringify({ type: "audio", data: base64 }));
          }
        }
      },
      (vol) => {
        if (this.isMicActive && this.onUserVolumeCallback) {
          this.onUserVolumeCallback(vol);
        }
        // Natural interruption: stop playback immediately when user speaks over Aira
        if (this.isMicActive && vol > 0.28 && this.currentState === "SPEAKING") {
          this.interrupt();
        }
      }
    );
  }

  private async resumeContexts() {
    if (this.audioStreamer) {
      await this.audioStreamer.resume();
    }
  }

  public getInstantAiraVolume(): number {
    return this.audioStreamer?.getInstantVolume() || 0;
  }

  async connect(autoStartMic: boolean = false): Promise<void> {
    if (this.isConnecting || (this.ws && this.ws.readyState === WebSocket.OPEN)) {
      return;
    }

    this.isConnecting = true;
    this.isFallbackMode = false;
    this.stateChangeCallback("CONNECTING");
    await this.resumeContexts();

    if (autoStartMic) {
      await this.enableMic();
    }

    return new Promise((resolve) => {
      try {
        const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
        const savedVoice = localStorage.getItem("aira_voice") || "Aoede";
        const savedName = this.userName || localStorage.getItem("aira_user_name") || "";
        const params = new URLSearchParams({
          voice: savedVoice,
          mode: this.currentMode,
          language: this.currentLanguage,
        });
        if (savedName) params.set("userName", savedName);
        if (this.customPersonaPrompt && this.currentMode === "CUSTOM") {
          params.set("customPrompt", this.customPersonaPrompt);
        }
        if (this.memorySummary) {
          params.set("memorySummary", this.memorySummary);
        }

        const wsUrl = `${protocol}//${window.location.host}/ws/live?${params.toString()}`;
        const socket = new WebSocket(wsUrl);
        this.ws = socket;

        const connectionTimeout = setTimeout(() => {
          if (this.isConnecting) {
            this.activateFallbackMode();
            resolve();
          }
        }, 4000);

        socket.onopen = () => {
          clearTimeout(connectionTimeout);
          this.isConnecting = false;
          this.stateChangeCallback(this.isMicActive ? "LISTENING" : "IDLE");
          resolve();
        };

        socket.onmessage = (event) => {
          try {
            const msg = JSON.parse(event.data);

            if (msg.type === "ready") {
              this.stateChangeCallback(this.isMicActive ? "LISTENING" : "IDLE");
            } else if (msg.type === "fallback_mode") {
              this.activateFallbackMode();
            } else if (msg.type === "audio" && msg.data) {
              this.stateChangeCallback("SPEAKING");
              this.audioStreamer?.playChunk(msg.data);
            } else if (msg.type === "toolCall") {
              if (this.shouldExecuteClientTool(msg.name, msg.args, msg.id)) {
                if (msg.name === "setInteractionMode" && msg.args?.mode) {
                  this.setInteractionMode(msg.args.mode as InteractionMode, msg.args.customPersonaPrompt);
                }
                if (this.toolCallCallback) {
                  this.toolCallCallback(msg.name, msg.args);
                }
              }
              this.sendToolResponse(msg.name, { success: true }, msg.id);
            } else if (msg.type === "transcript") {
              if (this.transcriptCallback && msg.text) {
                this.detectAndRememberName(msg.text, msg.role);
                this.transcriptCallback(msg.role, msg.text, Boolean(msg.isChunk));
              }
            } else if (msg.type === "interrupted") {
              this.interrupt();
            } else if (msg.type === "turnComplete") {
              this.stateChangeCallback(this.isMicActive ? "LISTENING" : "IDLE");
            } else if (msg.type === "closed") {
              this.activateFallbackMode();
            }
          } catch (parseErr) {
            console.warn("Notice parsing live message:", parseErr);
          }
        };

        socket.onclose = () => {
          clearTimeout(connectionTimeout);
          this.isConnecting = false;
          this.activateFallbackMode();
          resolve();
        };

        socket.onerror = () => {
          clearTimeout(connectionTimeout);
          this.isConnecting = false;
          this.activateFallbackMode();
          resolve();
        };
      } catch {
        this.isConnecting = false;
        this.activateFallbackMode();
        resolve();
      }
    });
  }

  private activateFallbackMode() {
    this.isFallbackMode = true;
    this.isConnecting = false;
    this.stateChangeCallback(this.isMicActive ? "LISTENING" : "IDLE");
  }

  public getUserName(): string {
    return this.userName || localStorage.getItem("aira_user_name") || "";
  }

  public setUserName(name: string) {
    this.userName = name.trim();
    try {
      localStorage.setItem("aira_user_name", this.userName);
    } catch {}
  }

  public clearUserName() {
    this.userName = "";
    this.memorySummary = "";
    try {
      localStorage.removeItem("aira_user_name");
      localStorage.removeItem("aira_remembered_person");
    } catch {}
  }

  private detectAndRememberName(text: string, role: "user" | "model") {
    if (role !== "user") return;
    const lower = text.toLowerCase().trim();
    const match =
      text.match(/(?:mera naam|my name is|call me|naam hai|this is|naam mera)\s+([A-Za-z\u0900-\u097F\u0980-\u09FF]+)/i) ||
      (lower.startsWith("i'm ") ? text.match(/i'm\s+([A-Za-z\u0900-\u097F\u0980-\u09FF]+)/i) : null);

    if (match && match[1]) {
      const rawName = match[1].trim();
      const ignored = ["fine", "good", "theek", "here", "ready", "listening", "good", "okay", "ok", "happy", "sad", "tired"];
      if (!ignored.includes(rawName.toLowerCase()) && rawName.length >= 2) {
        this.userName = rawName.charAt(0).toUpperCase() + rawName.slice(1);
        try {
          localStorage.setItem("aira_user_name", this.userName);
        } catch {}
      }
    }
  }

  sendToolResponse(name: string, response: any, id?: string) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN && !this.isFallbackMode) {
      this.ws.send(
        JSON.stringify({
          type: "toolResponse",
          name,
          response,
          id,
        })
      );
    }
  }

  /**
   * Sends a short, natural Hindi greeting when starting a fresh conversation.
   */
  async sendInitialGreeting(speak: boolean = true): Promise<string> {
    const greeting = this.userName
      ? `नमस्ते ${this.userName}! मैं ऐरा हूँ, बताइए आज क्या करना है?`
      : "नमस्ते! मैं ऐरा हूँ, बताइए आज मैं आपकी क्या मदद कर सकती हूँ?";

    this.history.push({ role: "model", parts: [{ text: greeting }] });
    if (this.transcriptCallback) {
      this.transcriptCallback("model", greeting, false);
    }
    if (speak) {
      this.speakFallbackAudio(greeting);
    }
    return greeting;
  }

  async sendTextMessage(text: string): Promise<string> {
    const trimmed = text.trim();
    if (!trimmed) return "";

    await this.resumeContexts();
    this.detectAndRememberName(trimmed, "user");

    if (this.transcriptCallback) {
      this.transcriptCallback("user", trimmed, false);
    }

    if (this.ws && this.ws.readyState === WebSocket.OPEN && !this.isFallbackMode) {
      this.ws.send(JSON.stringify({ type: "text", text: trimmed }));
      this.stateChangeCallback("THINKING");
      return "";
    }

    this.stateChangeCallback("THINKING");
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: trimmed,
          history: this.history,
          userName: this.userName,
          mode: this.currentMode,
          language: this.currentLanguage,
          customPrompt: this.customPersonaPrompt,
          memorySummary: this.memorySummary,
        }),
      });

      const data = await res.json();
      const reply = data.text || "मैं सुन रही हूँ, बताइए।";

      if (data.functionCalls && Array.isArray(data.functionCalls)) {
        for (const call of data.functionCalls) {
          if (!this.shouldExecuteClientTool(call.name, call.args, call.id)) {
            continue;
          }
          if (call.name === "setInteractionMode" && call.args?.mode) {
            this.setInteractionMode(call.args.mode as InteractionMode, call.args.customPersonaPrompt);
          }
          if (this.toolCallCallback) {
            this.toolCallCallback(call.name, call.args);
          }
        }
      }

      this.history.push({ role: "user", parts: [{ text: trimmed }] });
      this.history.push({ role: "model", parts: [{ text: reply }] });
      if (this.history.length > 24) {
        this.history = this.history.slice(-24);
      }

      if (this.transcriptCallback) {
        this.transcriptCallback("model", reply, false);
      }

      this.speakFallbackAudio(reply);
      return reply;
    } catch (err: any) {
      if (this.errorCallback) {
        this.errorCallback(err?.message || "Connection delay");
      }
      this.stateChangeCallback(this.isMicActive ? "LISTENING" : "IDLE");
      const fallbackReply = "अभी नेटवर्क थोड़ा धीमा है, कृपया एक बार फिर से बोलिए।";
      if (this.transcriptCallback) {
        this.transcriptCallback("model", fallbackReply, false);
      }
      return fallbackReply;
    }
  }

  private speakFallbackAudio(text: string) {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      this.stateChangeCallback(this.isMicActive ? "LISTENING" : "IDLE");
      return;
    }

    window.speechSynthesis.cancel();
    // Strip markdown symbols for natural speech and ensure correct pronunciation of "Aira"
    const cleanSpeech = text
      .replace(/```[\s\S]*?```/g, " कोड स्क्रीन पर दिया गया है। ")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\*\*([^*]+)\*\*/g, "$1")
      .replace(/\*([^*]+)\*/g, "$1")
      .replace(/\bA\.I\.R\.A\.?\b/gi, "Aayra")
      .replace(/\bAIRA\b/g, "Aayra")
      .replace(/\bAira\b/g, "Aayra")
      .trim();

    if (!cleanSpeech) {
      this.stateChangeCallback(this.isMicActive ? "LISTENING" : "IDLE");
      return;
    }

    const utterance = new SpeechSynthesisUtterance(cleanSpeech);
    const voices = window.speechSynthesis.getVoices();

    const isBengali =
      /[\u0980-\u09FF]/.test(text) ||
      /\b(kemon|bhalo|korcho|dhanyabad|tumi|apni|kichu|shunun|namaskar)\b/i.test(text);
    const isHindi =
      /[\u0900-\u097F]/.test(text) ||
      /\b(namaste|kaise|kya|hoon|hun|aap|batao|theek|shukriya|mera|karna)\b/i.test(text);

    let preferredVoice: SpeechSynthesisVoice | undefined;

    if (isBengali) {
      preferredVoice = voices.find(
        (v) =>
          v.lang.toLowerCase().startsWith("bn") ||
          v.name.toLowerCase().includes("bengali") ||
          v.name.toLowerCase().includes("bangla")
      );
      utterance.lang = "bn-IN";
    } else if (isHindi || (!/[a-zA-Z]{4,}/.test(text) && this.currentLanguage === "hi")) {
      preferredVoice =
        voices.find(
          (v) =>
            v.lang.toLowerCase().startsWith("hi") &&
            (v.name.includes("Female") ||
              v.name.includes("Natural") ||
              v.name.includes("Google") ||
              v.name.includes("Swara") ||
              v.name.includes("Aditi"))
        ) ||
        voices.find((v) => v.lang.toLowerCase().startsWith("hi")) ||
        voices.find((v) => v.lang.toLowerCase().startsWith("en-in"));
      utterance.lang = "hi-IN";
    } else {
      preferredVoice =
        voices.find(
          (v) =>
            v.lang.toLowerCase().startsWith("en-in") &&
            (v.name.includes("Female") || v.name.includes("Natural") || v.name.includes("Google"))
        ) ||
        voices.find(
          (v) =>
            v.lang.toLowerCase().startsWith("en") &&
            (v.name.includes("Samantha") ||
              v.name.includes("Victoria") ||
              v.name.includes("Google UK English Female") ||
              v.name.includes("Natural") ||
              v.name.includes("Female"))
        ) ||
        voices.find((v) => v.lang.toLowerCase().startsWith("en")) ||
        voices[0];
      utterance.lang = preferredVoice?.lang || "en-IN";
    }

    if (preferredVoice) {
      utterance.voice = preferredVoice;
    }

    utterance.pitch = 1.0;
    utterance.rate = 1.0;

    utterance.onstart = () => {
      this.stateChangeCallback("SPEAKING");
      if (this.speechInterval) clearInterval(this.speechInterval);
      let step = 0;
      this.speechInterval = setInterval(() => {
        step++;
        const volume = 0.2 + Math.abs(Math.sin(step * 0.45)) * 0.55;
        if (this.audioStreamer?.onVolume) {
          this.audioStreamer.onVolume(volume);
        }
      }, 50);
    };

    const finishSpeech = () => {
      if (this.speechInterval) {
        clearInterval(this.speechInterval);
        this.speechInterval = null;
      }
      if (this.audioStreamer?.onVolume) {
        this.audioStreamer.onVolume(0);
      }
      this.stateChangeCallback(this.isMicActive ? "LISTENING" : "IDLE");
    };

    utterance.onend = finishSpeech;
    utterance.onerror = finishSpeech;

    window.speechSynthesis.speak(utterance);
  }

  public interrupt() {
    if (this.speechInterval) {
      clearInterval(this.speechInterval);
      this.speechInterval = null;
    }
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    this.audioStreamer?.interrupt();
    // Immediately interrupt any ongoing local desktop/browser automation as well
    void desktopBridgeClient.interrupt();
    this.stateChangeCallback(this.isMicActive ? "LISTENING" : "IDLE");
  }

  async enableMic(): Promise<boolean> {
    try {
      await this.resumeContexts();
      if (!this.audioCapture) {
        this.setupAudioCapture();
      }
      await this.audioCapture?.start();
      this.isMicActive = true;
      if (this.micStatusCallback) this.micStatusCallback(true);
      if (this.currentState === "IDLE") {
        this.stateChangeCallback("LISTENING");
      }
      return true;
    } catch (err: any) {
      this.isMicActive = false;
      const msg = err?.message || "Microphone permission unavailable.";
      if (this.micStatusCallback) this.micStatusCallback(false, msg);
      return false;
    }
  }

  disableMic() {
    this.audioCapture?.stop();
    this.isMicActive = false;
    if (this.onUserVolumeCallback) this.onUserVolumeCallback(0);
    if (this.micStatusCallback) this.micStatusCallback(false);
    if (this.currentState === "LISTENING") {
      this.stateChangeCallback("IDLE");
    }
  }

  async toggleMic(): Promise<boolean> {
    if (this.isMicActive) {
      this.disableMic();
      return false;
    }
    return await this.enableMic();
  }

  disconnect() {
    this.isMicActive = false;
    if (this.speechInterval) {
      clearInterval(this.speechInterval);
      this.speechInterval = null;
    }
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    if (this.ws) {
      try {
        this.ws.close();
      } catch {}
      this.ws = null;
    }
    try {
      this.audioCapture?.stop();
      this.audioStreamer?.stop();
    } catch {}
    this.stateChangeCallback("DISCONNECTED");
  }
}
