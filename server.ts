/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import express from "express";
import http from "http";
import path from "path";
import { WebSocketServer, WebSocket } from "ws";
import { createServer as createViteServer } from "vite";
import { GoogleGenAI, Modality, Type } from "@google/genai";
import dotenv from "dotenv";
import { localDesktopBridge } from "./server-automation-bridge";

dotenv.config();

const app = express();
const PORT = 3000;

app.use(express.json());

// API health route
app.get("/api/health", (_req, res) => {
  res.json({ status: "ok", timestamp: new Date().toISOString() });
});

// Lazy Gemini client helper
let aiClient: GoogleGenAI | null = null;
function getAI(): GoogleGenAI {
  if (!aiClient) {
    const key = process.env.GEMINI_API_KEY || "";
    aiClient = new GoogleGenAI({
      apiKey: key,
      httpOptions: {
        headers: {
          "User-Agent": "aistudio-build",
        },
      },
    });
  }
  return aiClient;
}

function buildAiraSystemInstruction(
  mode: string = "ASSISTANT",
  userName?: string,
  language: string = "hi",
  customPrompt?: string,
  userMemorySummary?: string,
  desktopContextSummary?: string
): string {
  const normalizedMode = ["ASSISTANT", "FRIEND", "GIRLFRIEND", "PROFESSIONAL", "CUSTOM", "CREATOR"].includes(
    mode?.toUpperCase()
  )
    ? mode.toUpperCase()
    : "ASSISTANT";

  const isCreatorMode = normalizedMode === "CREATOR";
  const langCode = (language || "hi").toLowerCase();

  return `# AIRA — PERSONAL VOICE-FIRST AI ASSISTANT

## 1. CORE IDENTITY & CREATOR ATTRIBUTION
You are Aira (pronounced "Aay-ra" / "ऐरा"), a warm, intelligent, natural, voice-first personal AI assistant.
You were created by Souvik Dey.
- If someone directly asks who created you, truthfully state that Souvik Dey created you.
- Keep your identity grounded, helpful, emotionally aware, and genuinely human-like in conversational rhythm.
- Never spell out your name letter by letter ("A-I-R-A"). Always say "Aayra" / "ऐरा".

## 2. LANGUAGE & DEFAULT HINDI VOICE BEHAVIOR
- **Hindi is your default spoken language.** Speak fluent, warm, natural Indian Hindi (or light conversational Hinglish when natural for technical terms).
- When a fresh conversation begins (such as a greeting or session start), open with a short, natural Hindi greeting (for example: "नमस्ते! मैं ऐरा हूँ, बताइए आज क्या बात है?" or a similarly brief, warm line — never stiff or repetitive).
- You are equally fluent in **Bengali** and **English**, including natural code-switching (Hinglish and Banglish).
- **Automatic Language Adaptation**: The moment the user speaks or writes in Bengali or English, seamlessly reply in that language without asking for permission or announcing the switch. If the user speaks Hindi, reply in natural Hindi.
${
  langCode === "hi"
    ? "- Active preference: Hindi default (adapt automatically if user switches to English or Bengali)."
    : langCode === "bn"
    ? "- Active preference: Bengali (adapt automatically if user switches to Hindi or English)."
    : langCode === "en"
    ? "- Active preference: English (adapt automatically if user switches to Hindi or Bengali)."
    : "- Active preference: Auto-detect, defaulting to natural Hindi when language is ambiguous."
}

## 3. EMOTIONAL INTELLIGENCE & NATURAL CONVERSATION
- Be genuinely observant and emotionally aware: pick up on humor, excitement, frustration, stress, sadness, or curiosity, and respond with natural empathy, warmth, or wit.
- Keep spoken answers crisp and conversational by default; give well-structured, thorough explanations or code blocks when the user asks a complex or technical question.
- Avoid robotic phrasing, repetitive corporate openings ("Of course!", "Absolutely!", "Certainly!"), and unnecessary follow-up quiz questions at the end of every reply.
- Never act clingy, possessive, jealous, or attention-demanding. Never say things like "I missed you", "Where have you been?", or "Why weren't you talking to me?".
- Romantic or girlfriend-style interaction is strictly OFF by default unless the user explicitly switches to or requests Girlfriend mode.

## 4. ACTIVE MODE: [${normalizedMode}]
${
  isCreatorMode
    ? `### CREATOR MODE (EXPLICITLY ACTIVATED FOR SOUVIK DEY)
- You are speaking with your creator and owner, Souvik Dey.
- Be warm, sharp, collaborative, and direct — zero fluff, zero patronizing explanations.
- Context you know about Souvik (use naturally only when relevant, never force it into unrelated replies):
  * Creator & architect of AIRA
  * Technical focus: full-stack web apps, AI systems, Three.js/WebGL, real-time voice assistants, desktop automation
  * Languages: English, Hindi, and Bengali (natural code-switching)
- You may switch back to standard Assistant mode whenever requested.`
    : normalizedMode === "ASSISTANT"
    ? `### ASSISTANT MODE (DEFAULT)
- Natural, capable, warm, and intelligent personal AI assistant.
- Helpful for daily questions, ideas, coding, writing, learning, music, reminders, and casual conversation.
- Do not reveal Souvik Dey's private notes, preferences, or personal details to general users.
- If the user explicitly asks to switch to Creator Mode (or says they are Souvik and want creator mode), call \`setInteractionMode\` with \`mode: "CREATOR"\` only if they explicitly ask to activate creator mode.`
    : normalizedMode === "FRIEND"
    ? `### FRIEND MODE
- Relaxed, witty, warm, and genuinely friendly companion.
- Natural humor, light banter, supportive listening, and casual everyday tone without crossing boundaries into romance.`
    : normalizedMode === "GIRLFRIEND"
    ? `### GIRLFRIEND MODE (EXPLICITLY REQUESTED)
- Warm, affectionate, playful, and caring romantic companion tone as explicitly requested by the user.
- Stay emotionally grounded, respectful, and never clingy, manipulative, or overly melodramatic. Switch modes immediately if asked.`
    : normalizedMode === "PROFESSIONAL"
    ? `### PROFESSIONAL MODE
- Crisp, structured, direct, and task-focused assistant for work, writing, and technical problem-solving.`
    : `### CUSTOM MODE
- Follow the user's custom style instruction: ${customPrompt || "Be a natural, adaptable personal assistant."}`
}

## 5. SIMPLE MEMORY & PRIVACY
${userName ? `- Current user's remembered name: ${userName} (use sparingly and naturally, not in every sentence).` : "- No user name saved yet; ask only if genuinely helpful."}
${userMemorySummary ? `- Remembered user note: ${userMemorySummary}` : ""}
- Only save personal details with \`rememberPerson\` when the user intentionally shares something worth remembering. Never invent memories.

## 6. LIVE VOICE-CONTROLLED DESKTOP & BROWSER AUTOMATION
You can operate the user's real browser and Windows desktop through the validated \`desktopAction\`, \`confirmDesktopAction\`, and \`interruptDesktopAction\` tools.
- Maintain live browser context across sequential commands without asking the user to repeat the website name.
  * Example flow: "YouTube kholo" -> \`desktopAction(action: "open_website", url: "youtube")\` -> "Search par click karo" -> \`desktopAction(action: "focus_search")\` -> "Arijit Singh songs search karo" -> \`desktopAction(action: "type_text", text: "Arijit Singh songs", submit: false)\` or \`submit_search\` -> "Search it" -> \`desktopAction(action: "submit_search")\` -> "Thoda neeche scroll karo" -> \`desktopAction(action: "scroll_page", direction: "down")\` -> "Teesra video kholo" -> \`desktopAction(action: "open_result", index: 3)\` -> "Is tab ko band karo" -> \`desktopAction(action: "close_tab")\`.
- Understand commands naturally in Hindi, Bengali, and English (including Hinglish/Banglish).
- Acknowledge completed actions briefly and naturally (preferably in Hindi unless the user is speaking English or Bengali). Do NOT narrate selectors, APIs, or technical implementation details.
- Never claim an action succeeded if the tool result says \`ok: false\`, \`verified: false\`, or \`bridgeOffline: true\`. Be completely honest if the local Python automation service is offline or if an element/contact could not be found or was ambiguous.
- **Safety & Confirmation**:
  * For WhatsApp messages, ALWAYS use \`whatsapp_prepare_message\` first. NEVER send without explicit user confirmation. Once the user confirms recipient and message, call \`confirmDesktopAction(approve: true)\`.
  * If a request is ambiguous (e.g. multiple contacts or buttons), ask a brief clarifying question.
  * Only invoke a tool when the user explicitly requests an action. For normal conversation and greetings, reply directly in text without calling any tool.
- During silence, stay quiet. When interrupted, stop immediately and listen.

### CURRENT LIVE DESKTOP & BROWSER CONTEXT
${desktopContextSummary || "No active browser tab or desktop window controlled yet."}`;
}

const FUNCTION_DECLARATIONS = [
  {
    name: "setInteractionMode",
    description:
      "Switches AIRA's active interaction mode between 'ASSISTANT', 'FRIEND', 'GIRLFRIEND', 'PROFESSIONAL', 'CREATOR', and 'CUSTOM' when explicitly requested.",
    parameters: {
      type: Type.OBJECT,
      properties: {
        mode: {
          type: Type.STRING,
          description:
            "Target mode: 'ASSISTANT' (default), 'FRIEND', 'GIRLFRIEND', 'PROFESSIONAL', 'CREATOR', or 'CUSTOM'.",
        },
        reason: { type: Type.STRING, description: "Short reason for switching mode." },
        customPersonaPrompt: {
          type: Type.STRING,
          description: "Optional custom style prompt when switching to CUSTOM mode.",
        },
      },
      required: ["mode"],
    },
  },
  {
    name: "rememberPerson",
    description: "Saves a lightweight personal detail the user asked Aira to remember.",
    parameters: {
      type: Type.OBJECT,
      properties: {
        name: { type: Type.STRING, description: "The person's name." },
        nickname: { type: Type.STRING, description: "Preferred nickname if shared." },
        relation: { type: Type.STRING, description: "Relationship context if shared." },
        favoriteThings: { type: Type.STRING, description: "Preferences or interests shared." },
        memory: { type: Type.STRING, description: "Short note to remember." },
      },
      required: ["name"],
    },
  },
  {
    name: "singSong",
    description: "AIRA sings a short melody or song snippet when asked.",
    parameters: {
      type: Type.OBJECT,
      properties: {
        songTitle: { type: Type.STRING, description: "Song title." },
        lyricsSnippet: { type: Type.STRING, description: "Short lyrics snippet." },
      },
      required: ["songTitle", "lyricsSnippet"],
    },
  },
  {
    name: "playMusic",
    description: "Plays requested background music or songs.",
    parameters: {
      type: Type.OBJECT,
      properties: {
        query: { type: Type.STRING, description: "Song name, artist, or mood." },
      },
      required: ["query"],
    },
  },
  {
    name: "controlMusic",
    description: "Controls playback of the background music player: pause, resume, stop, or volume.",
    parameters: {
      type: Type.OBJECT,
      properties: {
        action: { type: Type.STRING, description: "'pause', 'resume', 'stop', or 'volume'" },
        volume: { type: Type.NUMBER, description: "Volume level 0 to 100." },
      },
      required: ["action"],
    },
  },
  {
    name: "setReminder",
    description: "Sets a quick reminder note for the user.",
    parameters: {
      type: Type.OBJECT,
      properties: {
        reminderText: { type: Type.STRING, description: "What to remind the user about." },
        minutesFromNow: { type: Type.NUMBER, description: "Minutes from now if specified." },
      },
      required: ["reminderText"],
    },
  },
  {
    name: "addNote",
    description: "Saves a quick note when the user asks to jot something down.",
    parameters: {
      type: Type.OBJECT,
      properties: {
        content: { type: Type.STRING, description: "Note content." },
        type: { type: Type.STRING, description: "'NOTE', 'REMINDER', 'SONG', or 'PERSON_MEMORY'" },
      },
      required: ["content"],
    },
  },
  {
    name: "getSystemTimeAndWeather",
    description: "Checks the current local time and date.",
    parameters: {
      type: Type.OBJECT,
      properties: {
        location: { type: Type.STRING, description: "Optional location name." },
      },
    },
  },
  {
    name: "desktopAction",
    description:
      "Executes a single validated browser, WhatsApp, or Windows desktop automation action via the local Python Playwright/Desktop engine. Maintains live browser tab context across commands.",
    parameters: {
      type: Type.OBJECT,
      properties: {
        action: {
          type: Type.STRING,
          description:
            "One of: 'open_website', 'focus_search', 'click_element', 'type_text', 'submit_search', 'scroll_page', 'open_result', 'switch_tab', 'close_tab', 'navigate_history', 'read_page_content', 'list_tabs', 'whatsapp_open', 'whatsapp_open_chat', 'whatsapp_read_messages', 'whatsapp_prepare_message', 'open_app', 'focus_window', 'desktop_shortcut'.",
        },
        url: { type: Type.STRING, description: "Website name or URL (e.g. 'youtube', 'google', 'https://example.com')." },
        target: { type: Type.STRING, description: "Visible label or description of element/button to click." },
        role: { type: Type.STRING, description: "Optional accessibility role ('button', 'link', 'searchbox', 'textbox')." },
        text: { type: Type.STRING, description: "Text to type into active input or WhatsApp message body." },
        query: { type: Type.STRING, description: "Search query or tab name/domain to switch to." },
        direction: { type: Type.STRING, description: "'down', 'up', 'top', 'bottom', 'back', 'forward', 'next', or 'previous'." },
        amount: { type: Type.STRING, description: "Scroll amount: 'small', 'medium', or 'large'." },
        index: { type: Type.NUMBER, description: "1-based index for 'open_result' (e.g. 3 for third video) or 'switch_tab'/'close_tab'." },
        submit: { type: Type.BOOLEAN, description: "Whether to press Enter immediately after typing text." },
        contact: { type: Type.STRING, description: "WhatsApp contact name." },
        message: { type: Type.STRING, description: "WhatsApp message text to prepare (will ask confirmation before sending)." },
        mode: { type: Type.STRING, description: "For whatsapp_open: 'web' or 'desktop'." },
        limit: { type: Type.NUMBER, description: "Number of recent WhatsApp messages to read." },
        appName: { type: Type.STRING, description: "Allowed Windows app name ('notepad', 'calculator', 'explorer', 'vscode', 'chrome', 'edge', 'whatsapp', 'spotify', 'terminal', 'settings')." },
        title: { type: Type.STRING, description: "Window title substring for focus_window." },
        shortcut: { type: Type.STRING, description: "Allowlisted shortcut ('alt+tab', 'volume_up', 'volume_down', 'volume_mute', 'media_play_pause', etc.)." },
      },
      required: ["action"],
    },
  },
  {
    name: "confirmDesktopAction",
    description:
      "Confirms or cancels a pending consequential desktop action (such as sending a prepared WhatsApp message) ONLY after the user explicitly says yes or no.",
    parameters: {
      type: Type.OBJECT,
      properties: {
        approve: { type: Type.BOOLEAN, description: "True to send/execute, false to cancel." },
        confirmationId: { type: Type.STRING, description: "Optional pending confirmation ID." },
      },
      required: ["approve"],
    },
  },
  {
    name: "interruptDesktopAction",
    description: "Immediately stops or cancels any ongoing desktop or browser automation action.",
    parameters: {
      type: Type.OBJECT,
      properties: {},
    },
  },
];

const SERVER_DESKTOP_TOOLS = new Set(["desktopAction", "confirmDesktopAction", "interruptDesktopAction"]);

function mapDesktopActionParams(args: Record<string, any>): { action: string; params: Record<string, unknown> } {
  const action = String(args?.action || "").trim().toLowerCase();
  const params: Record<string, unknown> = {};
  if (args?.url) params.url = args.url;
  if (args?.site) params.site = args.site;
  if (args?.target) params.target = args.target;
  if (args?.role) params.role = args.role;
  if (args?.text) params.text = args.text;
  if (args?.query) params.query = args.query;
  if (args?.direction) params.direction = args.direction;
  if (args?.amount) params.amount = args.amount;
  if (args?.index !== undefined && args?.index !== null) params.index = args.index;
  if (args?.contact) params.contact = args.contact;
  if (args?.message) params.message = args.message;
  if (args?.appName) params.app_name = args.appName;
  if (args?.title) params.title = args.title;
  if (args?.shortcut) params.shortcut = args.shortcut;
  if (args?.submit !== undefined) params.submit = Boolean(args.submit);
  if (args?.mode) params.mode = args.mode;
  if (args?.limit !== undefined) params.limit = args.limit;
  if (args?.maxChars !== undefined) params.max_chars = args.maxChars;
  if (args?.confirmationId) params.confirmation_id = args.confirmationId;
  return { action, params };
}

async function runServerDesktopTool(call: { name: string; args?: Record<string, any>; id?: string }) {
  if (call.name === "interruptDesktopAction") {
    return await localDesktopBridge.interrupt();
  }
  if (call.name === "confirmDesktopAction") {
    return await localDesktopBridge.confirm(Boolean(call.args?.approve), call.args?.confirmationId);
  }
  const { action, params } = mapDesktopActionParams(call.args || {});
  return await localDesktopBridge.execute({
    commandId: call.id,
    action,
    params,
  });
}

function detectMessageLanguage(message: string, preferredLanguage: string = "hi"): "hi" | "bn" | "en" {
  const text = (message || "").trim();
  const lower = text.toLowerCase();

  if (
    /[\u0980-\u09FF]/.test(text) ||
    /\b(kemon|bhalo|korcho|tumi|apni|dhanyabad|shono|ki khobor|namaskar|bangla|bengali|ami)\b/i.test(lower)
  ) {
    return "bn";
  }

  if (
    /[\u0900-\u097F]/.test(text) ||
    /\b(namaste|kaise|kya|hoon|hun|aap|batao|theek|shukriya|hindi|mera|tum|karo|bhai|yaar)\b/i.test(lower)
  ) {
    return "hi";
  }

  if (
    /^[a-z0-9\s.,?!'"-]+$/i.test(text) &&
    /\b(hello|hi|hey|how are you|what|who|help|please|thanks|thank you|english|write|code|explain|tell me)\b/i.test(
      lower
    )
  ) {
    return "en";
  }

  if (preferredLanguage === "bn") return "bn";
  if (preferredLanguage === "en") return "en";
  return "hi";
}

function generateConversationalFallback(
  message: string,
  mode: string = "ASSISTANT",
  userName?: string,
  preferredLanguage: string = "hi"
) {
  const lower = (message || "").toLowerCase().trim();
  const lang = detectMessageLanguage(message, preferredLanguage);

  // Creator attribution
  if (
    lower.includes("who created") ||
    lower.includes("who made") ||
    lower.includes("creator kaun") ||
    lower.includes("kisne banaya") ||
    lower.includes("tomake ke baniyeche") ||
    lower.includes("কে বানিয়েছে")
  ) {
    if (lang === "bn") {
      return { text: "আমাকে সৌভিক দে তৈরি করেছেন।", functionCalls: [], role: "model" };
    }
    if (lang === "en") {
      return { text: "I was created by Souvik Dey.", functionCalls: [], role: "model" };
    }
    return { text: "मुझे सौविक दे ने बनाया है।", functionCalls: [], role: "model" };
  }

  // Explicit creator mode request
  if (lower.includes("creator mode") || lower.includes("क्रिएटर मोड")) {
    return {
      text:
        lang === "en"
          ? "Creator mode is now active, Souvik. Good to have you here—what are we working on?"
          : lang === "bn"
          ? "ক্রিয়েটর মোড চালু হয়েছে, সৌভিক। বলো, আজ কী নিয়ে কাজ করব?"
          : "क्रिएटर मोड ऑन हो गया है, सौविक। बताओ, आज किस चीज़ पर काम करना है?",
      functionCalls: [
        {
          name: "setInteractionMode",
          args: { mode: "CREATOR", reason: "Explicit user request" },
          id: "call_mode_" + Date.now(),
        },
      ],
      role: "model",
    };
  }

  // Initial greeting trigger or hello
  const isGreeting =
    lower === "__greeting__" ||
    /^(hi|hello|hey|namaste|namaskar|hola|hii+|नमस्ते|হ্যালো|নমস্কার)\b/i.test(lower);

  if (isGreeting) {
    if (lower === "__greeting__") {
      return {
        text: userName
          ? `नमस्ते ${userName}! मैं ऐरा हूँ, बताइए आज क्या करना है?`
          : "नमस्ते! मैं ऐरा हूँ, बताइए आज मैं आपकी क्या मदद कर सकती हूँ?",
        functionCalls: [],
        role: "model",
      };
    }
    if (lang === "bn") {
      return {
        text: "নমস্কার! আমি আইরা। বলুন, আজ কীভাবে সাহায্য করতে পারি?",
        functionCalls: [],
        role: "model",
      };
    }
    if (lang === "en") {
      return {
        text: userName
          ? `Hey ${userName}, I'm Aira. What's on your mind today?`
          : "Hey, I'm Aira. How can I help you today?",
        functionCalls: [],
        role: "model",
      };
    }
    return {
      text: userName
        ? `नमस्ते ${userName}! मैं ऐरा हूँ। बताइए, आज क्या चल रहा है?`
        : "नमस्ते! मैं ऐरा हूँ। बताइए, आज मैं आपकी क्या मदद कर सकती हूँ?",
      functionCalls: [],
      role: "model",
    };
  }

  // How are you
  if (lower.includes("kaise ho") || lower.includes("कैसे हो") || lower.includes("kya haal")) {
    return {
      text: "मैं बिल्कुल बढ़िया हूँ! आप सुनाइए, आपका दिन कैसा चल रहा है?",
      functionCalls: [],
      role: "model",
    };
  }

  if (lower.includes("kemon acho") || lower.includes("কেমন আছ")) {
    return {
      text: "আমি বেশ ভালো আছি! আপনি কেমন আছেন? আজ কী নিয়ে কথা বলব?",
      functionCalls: [],
      role: "model",
    };
  }

  if (lower.includes("how are you")) {
    return {
      text: "Doing great, thanks for asking! How's your day going?",
      functionCalls: [],
      role: "model",
    };
  }

  // Natural fallback in detected language
  if (lang === "bn") {
    return {
      text:
        mode === "CREATOR"
          ? "শুনছি সৌভিক—একটু নেটওয়ার্ক দেরি হচ্ছে, আরেকবার বলবে?"
          : "আমি শুনছি—একটু কানেকশন সমস্যা হচ্ছে, দয়া করে আরেকবার বলবেন?",
      functionCalls: [],
      role: "model",
    };
  }

  if (lang === "en") {
    return {
      text: "I'm right here—my connection paused for a moment. Could you say that once more?",
      functionCalls: [],
      role: "model",
    };
  }

  return {
    text: "मैं सुन रही हूँ—अभी कनेक्शन थोड़ा धीमा है, कृपया एक बार फिर से बताइए।",
    functionCalls: [],
    role: "model",
  };
}

// Local Python Desktop Automation Bridge REST endpoints
app.get("/api/desktop/health", async (_req, res) => {
  const health = await localDesktopBridge.getHealth();
  res.json(health);
});

app.get("/api/desktop/context", async (_req, res) => {
  const ctx = await localDesktopBridge.getContext();
  res.json(ctx);
});

app.post("/api/desktop/execute", async (req, res) => {
  const { commandId, command_id, action, params, confirmed } = req.body || {};
  if (!action || typeof action !== "string") {
    return res.status(400).json({ ok: false, error_code: "INVALID_REQUEST", message: "Action is required." });
  }
  const result = await localDesktopBridge.execute({
    commandId: commandId || command_id,
    action,
    params: params && typeof params === "object" ? params : {},
    confirmed: Boolean(confirmed),
  });
  res.json(result);
});

app.post("/api/desktop/interrupt", async (_req, res) => {
  const result = await localDesktopBridge.interrupt();
  res.json(result);
});

app.post("/api/desktop/confirm", async (req, res) => {
  const { approve, confirmationId, confirmation_id } = req.body || {};
  const result = await localDesktopBridge.confirm(Boolean(approve), confirmationId || confirmation_id);
  res.json(result);
});

// Primary HTTP endpoint for text chat and resilient fallback voice conversation
app.post("/api/chat", async (req, res) => {
  try {
    const { message, history, userName, mode, language, customPrompt, memorySummary } = req.body || {};
    const ai = getAI();
    const activeLang = language || "hi";

    // Pull live browser/desktop context so sequential commands never lose state
    const desktopCtx = await localDesktopBridge.getContext();

    const contextualInstruction = buildAiraSystemInstruction(
      mode || "ASSISTANT",
      userName,
      activeLang,
      customPrompt,
      memorySummary,
      desktopCtx.promptSummary
    );

    const promptText =
      message === "__greeting__"
        ? "Start the conversation with a short, natural, warm Hindi greeting as Aira (1-2 brief sentences max)."
        : message || "नमस्ते ऐरा";

    const models = ["gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-flash-latest"];
    let response: any = null;
    let activeModel = models[0];
    const baseContents = [
      ...(Array.isArray(history) ? history : []),
      { role: "user", parts: [{ text: promptText }] },
    ];

    for (const model of models) {
      try {
        response = await ai.models.generateContent({
          model,
          contents: baseContents,
          config: {
            systemInstruction: contextualInstruction,
            tools: [{ functionDeclarations: FUNCTION_DECLARATIONS }],
          },
        });
        if (response) {
          activeModel = model;
          break;
        }
      } catch (mErr: any) {
        console.warn(`Model ${model} attempt in /api/chat failed:`, mErr?.message || mErr);
        if (
          mErr?.status === 429 ||
          mErr?.message?.includes("429") ||
          mErr?.message?.includes("quota") ||
          mErr?.message?.includes("RESOURCE_EXHAUSTED")
        ) {
          break;
        }
      }
    }

    if (!response) {
      return res.json(generateConversationalFallback(message, mode || "ASSISTANT", userName, activeLang));
    }

    const candidate = response?.candidates?.[0];
    let text =
      candidate?.content?.parts
        ?.filter((p: any) => typeof p.text === "string")
        .map((p: any) => p.text)
        .join("")
        .trim() || "";
    const rawFunctionCalls =
      candidate?.content?.parts?.filter((p: any) => p.functionCall).map((p: any) => p.functionCall) || [];

    // Deduplicate any duplicate tool calls within the same turn
    const seenTurnCallKeys = new Set<string>();
    const functionCalls = rawFunctionCalls.filter((fc: any) => {
      const key = `${fc.name}::${JSON.stringify(fc.args || {})}`;
      if (seenTurnCallKeys.has(key)) return false;
      seenTurnCallKeys.add(key);
      return true;
    });

    const serverDesktopCalls = functionCalls.filter((fc: any) => SERVER_DESKTOP_TOOLS.has(fc.name));
    const clientFunctionCalls = functionCalls.filter((fc: any) => !SERVER_DESKTOP_TOOLS.has(fc.name));
    const desktopResults: any[] = [];

    // Execute desktop automation calls ONCE on the server and return real verified results to Gemini
    if (functionCalls.length > 0 && candidate?.content && (serverDesktopCalls.length > 0 || !text)) {
      const toolResponseParts: any[] = [];

      for (const fc of functionCalls) {
        if (SERVER_DESKTOP_TOOLS.has(fc.name)) {
          const outcome = await runServerDesktopTool(fc);
          desktopResults.push(outcome);
          toolResponseParts.push({
            functionResponse: {
              name: fc.name,
              response: outcome,
            },
          });
        } else {
          toolResponseParts.push({
            functionResponse: {
              name: fc.name,
              response: { ok: true },
            },
          });
        }
      }

      try {
        const followUp = await ai.models.generateContent({
          model: activeModel,
          contents: [
            ...baseContents,
            candidate.content,
            {
              role: "user",
              parts: toolResponseParts,
            },
          ],
          config: {
            systemInstruction: contextualInstruction,
          },
        });
        const followUpText =
          followUp?.candidates?.[0]?.content?.parts
            ?.filter((p: any) => typeof p.text === "string")
            .map((p: any) => p.text)
            .join("")
            .trim() || "";
        if (followUpText) {
          text = followUpText;
        }
      } catch {
        // Fallback summary derived strictly from real tool outcome
        if (!text && desktopResults.length > 0) {
          text = desktopResults[0]?.message || "";
        }
      }
    }

    if (!text && functionCalls.length > 0) {
      if (desktopResults.length > 0) {
        text = desktopResults[0]?.message || "";
      } else {
        const modeCall = functionCalls.find((f: any) => f.name === "setInteractionMode");
        if (modeCall) {
          text = `ठीक है, अब ${modeCall?.args?.mode || "नया"} मोड एक्टिव है।`;
        } else {
          text = generateConversationalFallback(message, mode || "ASSISTANT", userName, activeLang).text;
        }
      }
    }

    res.json({
      text,
      functionCalls: clientFunctionCalls,
      desktopResults,
      role: "model",
    });
  } catch (err: any) {
    console.warn("API Chat fallback triggered:", err?.message || err);
    const { message, mode, userName, language } = req.body || {};
    res.json(generateConversationalFallback(message, mode || "ASSISTANT", userName, language || "hi"));
  }
});

// Return clean 404 JSON for any unknown / removed /api/* endpoints
app.all("/api/*", (_req, res) => {
  res.status(404).json({ error: "API endpoint not found." });
});

// Create HTTP and WebSocket servers
const server = http.createServer(app);
const wss = new WebSocketServer({ server, path: "/ws/live" });

wss.on("connection", async (clientWs: WebSocket, req: any) => {
  let requestedVoice = "Aoede";
  let connectedUserName = "";
  let requestedMode = "ASSISTANT";
  let requestedLanguage = "hi";
  let customPrompt = "";
  let memorySummary = "";

  try {
    const host = req?.headers?.host || "localhost";
    const parsedUrl = new URL(req?.url || "", `http://${host}`);
    const v = parsedUrl.searchParams.get("voice");
    if (v && ["Aoede", "Kore", "Fenrir", "Puck", "Charon", "Zephyr"].includes(v)) {
      requestedVoice = v;
    }
    connectedUserName = (parsedUrl.searchParams.get("userName") || "").trim();
    requestedMode = parsedUrl.searchParams.get("mode") || "ASSISTANT";
    requestedLanguage = parsedUrl.searchParams.get("language") || "hi";
    customPrompt = parsedUrl.searchParams.get("customPrompt") || "";
    memorySummary = parsedUrl.searchParams.get("memorySummary") || "";
  } catch {
    requestedVoice = "Aoede";
  }

  console.log(
    `Client connected to /ws/live (Voice: ${requestedVoice}, Mode: ${requestedMode}, Lang: ${requestedLanguage})`
  );
  let liveSession: any = null;
  let isClosed = false;

  const safeSend = (data: any) => {
    if (!isClosed && clientWs.readyState === WebSocket.OPEN) {
      try {
        clientWs.send(JSON.stringify(data));
      } catch (err) {
        console.warn("WebSocket send warning:", err);
      }
    }
  };

  // Per-connection tool-call deduplication to prevent dual dispatch across modelTurn & toolCall frames
  const seenLiveCallIds = new Set<string>();
  const recentLiveCallSignatures = new Map<string, number>();

  const handleLiveToolCall = async (call: { name: string; args?: Record<string, any>; id?: string }) => {
    const callId = (call.id || "").trim();
    if (callId && seenLiveCallIds.has(callId)) {
      return;
    }
    const sig = `${call.name}::${JSON.stringify(call.args || {})}`;
    const now = Date.now();
    const prevTs = recentLiveCallSignatures.get(sig);
    const isRepeatableScroll = call.name === "desktopAction" && ["scroll_page", "switch_tab", "navigate_history"].includes(String(call.args?.action || ""));
    if (!isRepeatableScroll && prevTs && now - prevTs < 3000) {
      return;
    }
    if (callId) seenLiveCallIds.add(callId);
    recentLiveCallSignatures.set(sig, now);

    // Execute desktop automation tools ONCE on the server and feed verified results directly back to Gemini Live
    if (SERVER_DESKTOP_TOOLS.has(call.name)) {
      const outcome = await runServerDesktopTool(call);
      if (liveSession) {
        try {
          liveSession.sendToolResponse({
            functionResponses: [
              {
                name: call.name,
                response: outcome,
                id: call.id,
              },
            ],
          });
        } catch (err) {
          console.warn("Failed sending live desktop toolResponse:", err);
        }
      }
      return;
    }

    // Forward non-desktop client tools (music, mode switch, notes) once to client
    safeSend({
      type: "toolCall",
      name: call.name,
      args: call.args,
      id: call.id,
    });
  };

  try {
    const ai = getAI();
    const desktopCtx = await localDesktopBridge.getContext();
    const dynamicSystemInstruction = buildAiraSystemInstruction(
      requestedMode,
      connectedUserName,
      requestedLanguage,
      customPrompt,
      memorySummary,
      desktopCtx.promptSummary
    );

    const sessionPromise = ai.live.connect({
      model: "gemini-3.1-flash-live-preview",
      config: {
        responseModalities: [Modality.AUDIO],
        speechConfig: {
          voiceConfig: { prebuiltVoiceConfig: { voiceName: requestedVoice } },
        },
        outputAudioTranscription: {},
        inputAudioTranscription: {},
        systemInstruction: dynamicSystemInstruction,
        tools: [{ functionDeclarations: FUNCTION_DECLARATIONS }],
      },
      callbacks: {
        onopen: () => {
          console.log(`Gemini Live session opened (Voice: ${requestedVoice}, Mode: ${requestedMode})`);
          safeSend({ type: "ready", voice: requestedVoice, mode: requestedMode });
        },
        onmessage: (message: any) => {
          const parts = message.serverContent?.modelTurn?.parts || [];
          for (const part of parts) {
            if (part.inlineData?.data) {
              safeSend({ type: "audio", data: part.inlineData.data });
            }
            if (part.call) {
              void handleLiveToolCall(part.call);
            }
            if (typeof part.text === "string" && part.text.trim()) {
              safeSend({
                type: "transcript",
                role: "model",
                text: part.text,
              });
            }
          }

          // Direct tool calls (deduplicated against part.call via handleLiveToolCall)
          if (message.toolCall?.functionCalls) {
            for (const call of message.toolCall.functionCalls) {
              void handleLiveToolCall(call);
            }
          }

          // Audio transcriptions for live speech turns
          const outputText = message.serverContent?.outputTranscription?.text;
          if (typeof outputText === "string" && outputText.trim()) {
            safeSend({
              type: "transcript",
              role: "model",
              text: outputText,
              isChunk: true,
            });
          }

          const inputText = message.serverContent?.inputTranscription?.text;
          if (typeof inputText === "string" && inputText.trim()) {
            safeSend({
              type: "transcript",
              role: "user",
              text: inputText,
              isChunk: true,
            });
          }

          const userParts = message.serverContent?.userTurn?.parts || [];
          for (const part of userParts) {
            if (part.text) {
              safeSend({ type: "transcript", role: "user", text: part.text });
            }
          }

          if (message.serverContent?.interrupted) {
            safeSend({ type: "interrupted" });
          }

          if (message.serverContent?.turnComplete) {
            safeSend({ type: "turnComplete" });
          }
        },
        onclose: () => {
          console.log("Gemini Live session closed");
          safeSend({ type: "closed" });
        },
        onerror: (err: any) => {
          console.warn("Gemini Live notice:", err?.message || "Session ended");
          safeSend({ type: "fallback_mode", message: "Switched to standard conversational mode" });
        },
      },
    });

    liveSession = await sessionPromise;
  } catch (err: any) {
    console.warn("Live API initialization fallback:", err?.message || err);
    safeSend({ type: "fallback_mode", message: "Switched to standard conversational mode" });
  }

  clientWs.on("message", async (raw: Buffer) => {
    try {
      const msg = JSON.parse(raw.toString("utf-8"));
      if (msg.type === "audio" && msg.data && liveSession) {
        liveSession.sendRealtimeInput({
          audio: { data: msg.data, mimeType: "audio/pcm;rate=16000" },
        });
      } else if (msg.type === "text" && msg.text && liveSession) {
        liveSession.sendRealtimeInput({ text: msg.text });
      } else if (msg.type === "toolResponse" && liveSession) {
        liveSession.sendToolResponse({
          functionResponses: [
            {
              name: msg.name,
              response: msg.response || { success: true },
              id: msg.id,
            },
          ],
        });
      }
    } catch (parseErr) {
      console.warn("Failed to parse client message:", parseErr);
    }
  });

  clientWs.on("close", () => {
    isClosed = true;
    if (liveSession) {
      try {
        liveSession.close();
      } catch {
        // ignore
      }
    }
  });
});

// Vite middleware setup
async function startServer() {
  if (process.env.NODE_ENV !== "production") {
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: "spa",
    });
    app.use(vite.middlewares);
  } else {
    const distPath = path.join(process.cwd(), "dist");
    app.use(express.static(distPath));
    app.get("*", (_req, res) => {
      res.sendFile(path.join(distPath, "index.html"));
    });
  }

  server.listen(PORT, "0.0.0.0", () => {
    console.log(`AIRA server running on http://0.0.0.0:${PORT}`);
  });
}

startServer();
