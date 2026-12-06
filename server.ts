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

## 6. LIVE VOICE-CONTROLLED WINDOWS DESKTOP & BROWSER AUTOMATION
You operate the user's real browser (\`BrowserAutomation\`) and Windows desktop (\`WindowsDesktopAutomation\`) through the validated \`desktopAction\`, \`confirmDesktopAction\`, and \`interruptDesktopAction\` tools.
- Maintain live browser & desktop context across sequential commands without asking the user to repeat the app or website name.
- Understand commands naturally in Hindi, Bengali, and English (including Hinglish/Banglish).
- Acknowledge completed actions briefly and naturally in the user's active language (default Hindi). Do NOT narrate selectors, APIs, or technical internals.
- Never claim an action succeeded if the tool result says \`ok: false\`, \`verified: false\`, or \`bridgeOffline: true\`. Be completely honest if the local Python service is offline, an app is not installed, playback did not start, or a target is ambiguous.
- **WhatsApp Desktop vs WhatsApp Web**:
  * "Open WhatsApp Desktop" -> \`whatsapp_open(mode: "desktop")\`. "Open WhatsApp Web" -> \`whatsapp_open(mode: "web")\`. "Open WhatsApp" -> \`whatsapp_open(mode: "auto")\` (prefers installed Desktop app; NEVER silently opens the website if desktop app is requested or missing).
  * After opening WhatsApp, ask naturally what to do next (e.g., Hindi: "WhatsApp khul gaya. WhatsApp mein kya karu abhi?", Bengali: "WhatsApp khulechi. Ekhon ki korbo?", English: "WhatsApp is open. What would you like to do?").
  * If multiple contacts match (e.g., two contacts named Rahul), read the profile name + masked phone suffix / group label and ask the user which one.
  * For messages: ALWAYS draft first with \`whatsapp_prepare_message\`, read back recipient and message, and NEVER send without explicit confirmation (\`confirmDesktopAction(approve: true)\`).
  * For voice/video calls: ALWAYS prepare with \`whatsapp_prepare_call\` and wait for explicit confirmation before calling.
- **Notepad & Document Writing**:
  * "Open Notepad" -> \`notepad_open\`, then ask naturally (e.g., "Notepad khol diya. Kya likhna hai?").
  * Use \`notepad_write_text\` (insert/replace/append/clear) and NEVER auto-save. Only save via \`notepad_save\` / \`notepad_save_as\` when the user explicitly asks, confirming before overwriting an existing file or closing an unsaved tab.
- **Verified Video Playback**:
  * When asked to find/play a video (e.g., "YouTube par Arijit Singh ka Tum Hi Ho chalao"), use \`video_search_and_rank\` -> \`video_select_and_play\` -> \`video_control\` (\`play\`, \`pause\`, \`resume\`, \`seek_forward\`, \`seek_backward\`, \`set_volume\`, \`fullscreen\`, \`return_to_results\`, \`close_video_tab\`).
  * If search results are ambiguous, read the top ranked matches and ask which one to play.
  * NEVER claim a video is playing unless the tool returns \`verified: true\`. If blocked by paywall, age restriction, login wall, or DRM, report it honestly without attempting to bypass.
- **Windows Apps, Cross-App Clipboard & Developer Tools**:
  * Distinguish "Open Antigravity" (\`launch_app(appName: "Antigravity")\`), "Open Antigravity CLI" (\`open_antigravity_cli\`), and "Open terminal in this project" (\`open_project_terminal\`).
  * Use \`clipboard_transfer\` to copy/paste text cleanly into a verified destination window (such as Antigravity or Notepad); preview first if appropriate.
  * For files (\`file_list\`, \`file_read\`, \`file_search\`, \`file_create\`, \`file_copy\`, \`file_move\`, \`file_delete\`, \`file_download\`), access is confined to Desktop, Documents, and Downloads. Confirm before deleting, overwriting, or running state-mutating scoped commands (\`run_scoped_command\`).
- **Experimental CallAssistantMode**:
  * Disabled by default. Only inspect/configure/test/enable via \`call_assistant_*\` actions if the user explicitly asks. Before AI participates in a call, mandatory AI identity disclosure and affirmative consent from the other participant (\`call_assistant_consent\`) are required; if declined, stop immediately and notify Souvik.
- Only invoke a tool when the user explicitly requests an action. During silence, stay quiet. When interrupted, stop immediately and listen.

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
      "Executes a single validated browser, verified video playback, Windows desktop app/window, WhatsApp Desktop/Web, Notepad, cross-app clipboard, scoped file manager, scoped terminal, or experimental CallAssistantMode action via the local Python engine.",
    parameters: {
      type: Type.OBJECT,
      properties: {
        action: {
          type: Type.STRING,
          description:
            "Validated action: Browser ('open_website', 'focus_search', 'click_element', 'type_text', 'submit_search', 'scroll_page', 'open_result', 'switch_tab', 'close_tab', 'navigate_history', 'read_page_content', 'list_tabs'), Video ('video_search_and_rank', 'video_select_and_play', 'video_control', 'video_verify_playback'), Windows ('list_installed_apps', 'launch_app', 'open_app', 'list_open_windows', 'get_active_window', 'focus_window', 'minimize_window', 'maximize_window', 'restore_window', 'close_window', 'get_window_state', 'desktop_shortcut'), WhatsApp ('whatsapp_open', 'whatsapp_search_contacts', 'whatsapp_open_chat', 'whatsapp_read_messages', 'whatsapp_prepare_message', 'whatsapp_cancel_draft', 'whatsapp_prepare_call', 'whatsapp_call_control'), Notepad ('notepad_open', 'notepad_new_document', 'notepad_write_text', 'notepad_switch_tab', 'notepad_close_tab', 'notepad_get_state', 'notepad_save', 'notepad_save_as', 'notepad_open_file'), Cross-App/Dev ('clipboard_transfer', 'open_antigravity_cli', 'open_project_terminal', 'run_scoped_command'), Files ('file_list', 'file_read', 'file_search', 'file_create', 'file_copy', 'file_move', 'file_delete', 'file_download'), CallAssistant ('call_assistant_status', 'call_assistant_list_devices', 'call_assistant_configure', 'call_assistant_test_routing', 'call_assistant_enable', 'call_assistant_disable', 'call_assistant_consent').",
        },
        url: { type: Type.STRING, description: "Website name or URL (e.g. 'youtube', 'google', 'https://example.com')." },
        site: { type: Type.STRING, description: "Optional site name (e.g. 'youtube', 'vimeo')." },
        target: { type: Type.STRING, description: "Visible label or description of element/button to click." },
        role: { type: Type.STRING, description: "Optional accessibility role ('button', 'link', 'searchbox', 'textbox')." },
        text: { type: Type.STRING, description: "Text to type, write into Notepad, or transfer via clipboard." },
        query: { type: Type.STRING, description: "Search query, video title, file search term, installed app filter, or tab query." },
        direction: { type: Type.STRING, description: "'down', 'up', 'top', 'bottom', 'back', 'forward', 'next', or 'previous'." },
        amount: { type: Type.STRING, description: "Scroll amount: 'small', 'medium', or 'large'." },
        index: { type: Type.NUMBER, description: "1-based index for video selection, search result, or tab." },
        submit: { type: Type.BOOLEAN, description: "Whether to press Enter immediately after typing text." },
        autoPlay: { type: Type.BOOLEAN, description: "For video_search_and_rank: auto-play top unambiguous match." },
        command: { type: Type.STRING, description: "Video control ('play', 'pause', 'resume', 'seek_forward', 'seek_backward', 'set_volume', 'fullscreen', 'return_to_results', 'close_video_tab') or WhatsApp call control ('mute', 'unmute', 'speaker', 'end', 'status')." },
        seconds: { type: Type.NUMBER, description: "Seek offset in seconds for video_control." },
        volume: { type: Type.NUMBER, description: "Video volume 0-100 for video_control." },
        contact: { type: Type.STRING, description: "WhatsApp contact or group name." },
        selectionIndex: { type: Type.NUMBER, description: "1-based index when disambiguating multiple matching WhatsApp contacts." },
        message: { type: Type.STRING, description: "WhatsApp message text to draft (requires confirmation before sending)." },
        clearComposer: { type: Type.BOOLEAN, description: "For whatsapp_cancel_draft: whether to clear typed draft in composer." },
        callType: { type: Type.STRING, description: "For whatsapp_prepare_call: 'voice' or 'video'." },
        mode: { type: Type.STRING, description: "For whatsapp_open ('auto', 'desktop', 'web') or notepad_write_text ('insert', 'replace', 'append', 'clear')." },
        limit: { type: Type.NUMBER, description: "Number of recent WhatsApp messages to read." },
        appName: { type: Type.STRING, description: "Windows application name (e.g. 'Notepad', 'WhatsApp Desktop', 'Antigravity', 'VS Code', 'Chrome', 'Calculator')." },
        title: { type: Type.STRING, description: "Window title substring, video title hint, or Notepad tab title." },
        handle: { type: Type.NUMBER, description: "Optional OS window handle." },
        shortcut: { type: Type.STRING, description: "Allowlisted shortcut ('alt+tab', 'volume_up', 'volume_down', 'volume_mute', 'media_play_pause', etc.)." },
        filename: { type: Type.STRING, description: "Filename for Notepad save or file_create / file_download." },
        folder: { type: Type.STRING, description: "Approved folder name ('Desktop', 'Documents', 'Downloads') or approved path." },
        path: { type: Type.STRING, description: "File path for file_read, file_delete, or notepad_open_file." },
        source: { type: Type.STRING, description: "Source path for file_copy or file_move." },
        destination: { type: Type.STRING, description: "Destination path for file_copy or file_move." },
        content: { type: Type.STRING, description: "File content for file_create or Notepad writing." },
        newDocument: { type: Type.BOOLEAN, description: "Open a fresh Notepad tab before writing." },
        discardUnsaved: { type: Type.BOOLEAN, description: "Whether to discard unsaved Notepad changes on tab close (requires confirmation)." },
        targetApp: { type: Type.STRING, description: "Destination application window for clipboard_transfer (e.g. 'Antigravity', 'Notepad')." },
        sourceApp: { type: Type.STRING, description: "Source label for clipboard_transfer." },
        previewOnly: { type: Type.BOOLEAN, description: "Preview clipboard transfer text before pasting." },
        workingDir: { type: Type.STRING, description: "Explicit approved project directory for open_antigravity_cli, open_project_terminal, or run_scoped_command." },
        commandKey: { type: Type.STRING, description: "Allowlisted scoped command key ('git_status', 'git_branch', 'node_version', 'python_version', 'npm_test', 'npm_build', 'npm_dev')." },
        inputDevice: { type: Type.STRING, description: "Audio input device name for experimental CallAssistantMode." },
        outputDevice: { type: Type.STRING, description: "Audio output device name for experimental CallAssistantMode." },
        virtualMicDevice: { type: Type.STRING, description: "Optional user-installed virtual microphone name (e.g. VB-Cable)." },
        echoCancellation: { type: Type.BOOLEAN, description: "Enable echo cancellation guardrail in CallAssistantMode." },
        vadEnabled: { type: Type.BOOLEAN, description: "Enable voice activity detection in CallAssistantMode." },
        consented: { type: Type.BOOLEAN, description: "Participant consent result for experimental CallAssistantMode." },
        participantResponse: { type: Type.STRING, description: "Brief summary of participant's consent response." },
      },
      required: ["action"],
    },
  },
  {
    name: "confirmDesktopAction",
    description:
      "Confirms or cancels a pending consequential desktop action (sending a WhatsApp message, placing a WhatsApp call, overwriting/deleting a file, closing an unsaved Notepad tab, or running a mutating scoped command) ONLY after the user explicitly says yes or no.",
    parameters: {
      type: Type.OBJECT,
      properties: {
        approve: { type: Type.BOOLEAN, description: "True to confirm and execute, false to cancel." },
        confirmationId: { type: Type.STRING, description: "Optional pending confirmation ID." },
      },
      required: ["approve"],
    },
  },
  {
    name: "interruptDesktopAction",
    description: "Immediately stops or cancels any ongoing desktop, browser, or call assistant automation action.",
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
  if (args?.text !== undefined) params.text = args.text;
  if (args?.query) params.query = args.query;
  if (args?.direction) params.direction = args.direction;
  if (args?.amount) params.amount = args.amount;
  if (args?.index !== undefined && args?.index !== null) params.index = args.index;
  if (args?.contact) params.contact = args.contact;
  if (args?.message) params.message = args.message;
  if (args?.appName) params.app_name = args.appName;
  if (args?.title) params.title = args.title;
  if (args?.handle !== undefined && args?.handle !== null) params.handle = args.handle;
  if (args?.shortcut) params.shortcut = args.shortcut;
  if (args?.submit !== undefined) params.submit = Boolean(args.submit);
  if (args?.autoPlay !== undefined) params.auto_play = Boolean(args.autoPlay);
  if (args?.mode) params.mode = args.mode;
  if (args?.limit !== undefined) params.limit = args.limit;
  if (args?.maxChars !== undefined) params.max_chars = args.maxChars;
  if (args?.confirmationId) params.confirmation_id = args.confirmationId;
  if (args?.command) params.command = args.command;
  if (args?.seconds !== undefined) params.seconds = args.seconds;
  if (args?.volume !== undefined) params.volume = args.volume;
  if (args?.selectionIndex !== undefined) params.selection_index = args.selectionIndex;
  if (args?.clearComposer !== undefined) params.clear_composer = Boolean(args.clearComposer);
  if (args?.callType) params.call_type = args.callType;
  if (args?.filename) params.filename = args.filename;
  if (args?.folder) params.folder = args.folder;
  if (args?.path) params.path = args.path;
  if (args?.source) params.source = args.source;
  if (args?.destination) params.destination = args.destination;
  if (args?.content !== undefined) params.content = args.content;
  if (args?.newDocument !== undefined) params.new_document = Boolean(args.newDocument);
  if (args?.discardUnsaved !== undefined) params.discard_unsaved = Boolean(args.discardUnsaved);
  if (args?.targetApp) params.target_app = args.targetApp;
  if (args?.sourceApp) params.source_app = args.sourceApp;
  if (args?.previewOnly !== undefined) params.preview_only = Boolean(args.previewOnly);
  if (args?.workingDir) params.working_dir = args.workingDir;
  if (args?.commandKey) params.command_key = args.commandKey;
  if (args?.inputDevice) params.input_device = args.inputDevice;
  if (args?.outputDevice) params.output_device = args.outputDevice;
  if (args?.virtualMicDevice) params.virtual_mic_device = args.virtualMicDevice;
  if (args?.echoCancellation !== undefined) params.echo_cancellation = Boolean(args.echoCancellation);
  if (args?.vadEnabled !== undefined) params.vad_enabled = Boolean(args.vadEnabled);
  if (args?.consented !== undefined) params.consented = Boolean(args.consented);
  if (args?.participantResponse) params.participant_response = args.participantResponse;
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

app.get("/api/desktop/capabilities", async (_req, res) => {
  const caps = await localDesktopBridge.getCapabilities();
  res.json(caps);
});

app.get("/api/desktop/diagnostics", async (_req, res) => {
  const diag = await localDesktopBridge.getDiagnostics();
  res.json(diag);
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
  const result = (await localDesktopBridge.confirm(
    Boolean(approve),
    confirmationId || confirmation_id
  )) as any;
  if (!result.ok) {
    res.status(result.httpStatus || 400).json(result);
    return;
  }
  res.json(result);
});

const proxyToAutomation = async (req: express.Request, res: express.Response, targetPath: string) => {
  try {
    const baseUrl = process.env.AIRA_AUTOMATION_URL || "http://127.0.0.1:8765";
    const token = process.env.AIRA_LOCAL_TOKEN || "";
    const qs = req.url.includes("?") ? req.url.slice(req.url.indexOf("?")) : "";
    const headers: Record<string, string> = { "Content-Type": "application/json" };
    if (token) headers["X-Aira-Local-Token"] = token;
    const resp = await fetch(`${baseUrl}${targetPath}${qs}`, {
      method: req.method,
      headers,
      body: ["POST", "PUT", "PATCH"].includes(req.method) ? JSON.stringify(req.body || {}) : undefined,
    });
    const data = await resp.json().catch(() => ({ ok: false, error: "Invalid JSON from automation server" }));
    res.status(resp.status).json(data);
  } catch (err: any) {
    res.status(503).json({ ok: false, error: err?.message || "Automation server unavailable" });
  }
};

app.use("/api/tasks", (req, res) => proxyToAutomation(req, res, `/tasks${req.url === "/" ? "" : req.url}`));
app.use("/api/conversations", (req, res) => proxyToAutomation(req, res, `/conversations${req.url === "/" ? "" : req.url}`));

// Track in-flight /api/chat requests to prevent duplicate concurrent execution
const inFlightChatRequests = new Map<string, number>();

// Primary HTTP endpoint for text chat and resilient fallback voice conversation
app.post("/api/chat", async (req, res) => {
  const taskId = `chat_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
  const t0 = Date.now();
  const trace: Array<{ step: string; ts: number; durationMs?: number; detail?: string }> = [
    { step: "request_received", ts: t0 },
  ];
  let aborted = false;
  res.on("close", () => {
    if (!res.writableEnded) {
      aborted = true;
      void localDesktopBridge.interrupt();
    }
  });

  const { message, history, userName, mode, language, customPrompt, memorySummary } = req.body || {};
  const dedupeKey = `${userName || "anon"}::${String(message || "").trim()}`;
  const existingTs = inFlightChatRequests.get(dedupeKey);
  if (message && existingTs && Date.now() - existingTs < 15_000) {
    res.status(409).json({
      ok: false,
      error_code: "DUPLICATE_IN_FLIGHT",
      message: "An identical request is already being processed.",
      taskId,
    });
    return;
  }
  if (message) {
    inFlightChatRequests.set(dedupeKey, t0);
  }

  try {
    const ai = getAI();
    const activeLang = language || "hi";

    // Pull live browser/desktop context so sequential commands never lose state
    const desktopCtx = await localDesktopBridge.getContext();
    trace.push({ step: "context_fetched", ts: Date.now(), durationMs: Date.now() - t0 });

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

    const models = ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-flash-latest"];
    let activeModel = models[0];
    const conversationContents: any[] = [
      ...(Array.isArray(history) ? history : []),
      { role: "user", parts: [{ text: promptText }] },
    ];

    const MAX_TOOL_ROUNDS = 6;
    const OVERALL_BUDGET_MS = 50_000;
    const PER_ATTEMPT_MAX_MS = 18_000;
    const desktopResults: any[] = [];
    const failedToolCallKeys = new Set<string>();
    let clientFunctionCalls: any[] = [];
    let text = "";

    for (let round = 0; round < MAX_TOOL_ROUNDS; round++) {
      const remainingBudgetMs = OVERALL_BUDGET_MS - (Date.now() - t0);
      if (aborted || remainingBudgetMs <= 500) {
        trace.push({ step: `budget_or_abort_round_${round}`, ts: Date.now() });
        break;
      }

      const roundStart = Date.now();
      let response: any = null;
      const modelsToTry = round === 0 ? models : [activeModel, ...models.filter((m) => m !== activeModel)];
      for (const model of modelsToTry) {
        const attemptRemaining = OVERALL_BUDGET_MS - (Date.now() - t0);
        if (aborted || attemptRemaining <= 500) break;
        const attemptTimeoutMs = Math.min(PER_ATTEMPT_MAX_MS, attemptRemaining);
        const attemptStart = Date.now();
        try {
          response = await ai.models.generateContent({
            model,
            contents: conversationContents,
            config: {
              abortSignal: AbortSignal.timeout(attemptTimeoutMs),
              systemInstruction: contextualInstruction,
              tools: [{ functionDeclarations: FUNCTION_DECLARATIONS }],
            },
          });
          if (response) {
            activeModel = model;
            break;
          }
        } catch (mErr: any) {
          trace.push({
            step: `gemini_fallback_round_${round}`,
            ts: Date.now(),
            durationMs: Date.now() - attemptStart,
            detail: `${model}: ${String(mErr?.message || mErr).slice(0, 120)}`,
          });
          console.warn(`Model ${model} attempt in /api/chat (round ${round}) failed:`, mErr?.message || mErr);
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

      trace.push({
        step: `gemini_round_${round}`,
        ts: Date.now(),
        durationMs: Date.now() - roundStart,
        detail: activeModel,
      });

      if (!response) {
        if (round === 0) {
          return res.json({
            ...generateConversationalFallback(message, mode || "ASSISTANT", userName, activeLang),
            taskId,
            trace,
          });
        }
        break;
      }

      const candidate = response?.candidates?.[0];
      const roundText =
        candidate?.content?.parts
          ?.filter((p: any) => typeof p.text === "string")
          .map((p: any) => p.text)
          .join("")
          .trim() || "";
      if (roundText) {
        text = roundText;
      }

      const rawFunctionCalls =
        candidate?.content?.parts?.filter((p: any) => p.functionCall).map((p: any) => p.functionCall) || [];

      const seenTurnCallKeys = new Set<string>();
      const functionCalls = rawFunctionCalls.filter((fc: any) => {
        const key = `${fc.name}::${JSON.stringify(fc.args || {})}`;
        if (seenTurnCallKeys.has(key)) return false;
        seenTurnCallKeys.add(key);
        return true;
      });

      const serverDesktopCalls = functionCalls.filter((fc: any) => SERVER_DESKTOP_TOOLS.has(fc.name));
      clientFunctionCalls = functionCalls.filter((fc: any) => !SERVER_DESKTOP_TOOLS.has(fc.name));

      if (serverDesktopCalls.length === 0 || !candidate?.content) {
        break;
      }

      const toolResponseParts: any[] = [];
      for (const fc of functionCalls) {
        if (aborted) break;
        const toolStart = Date.now();
        if (SERVER_DESKTOP_TOOLS.has(fc.name)) {
          const outcome = await runServerDesktopTool(fc);
          const callKey = `${fc.name}::${JSON.stringify(fc.args || {})}`;
          if (failedToolCallKeys.has(callKey)) {
            const repeatedOutcome = {
              ok: false,
              verified: false,
              error_code: "REPEATED_TOOL_FAILURE",
              message: `Stopped repeating failed tool call '${fc.args?.action || fc.name}'.`,
            };
            desktopResults.push(repeatedOutcome);
            toolResponseParts.push({
              functionResponse: { name: fc.name, response: repeatedOutcome },
            });
            continue;
          }
          desktopResults.push(outcome);
          if (!outcome?.ok) {
            failedToolCallKeys.add(callKey);
          }
          trace.push({
            step: `tool_${fc.name}`,
            ts: Date.now(),
            durationMs: Date.now() - toolStart,
            detail: `${fc.args?.action || fc.name}: ok=${outcome?.ok}`,
          });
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

      conversationContents.push(candidate.content, {
        role: "user",
        parts: toolResponseParts,
      });
    }

    if (!text && desktopResults.length > 0) {
      text = desktopResults[desktopResults.length - 1]?.message || "";
    } else if (!text && clientFunctionCalls.length > 0) {
      const modeCall = clientFunctionCalls.find((f: any) => f.name === "setInteractionMode");
      if (modeCall) {
        text = `ठीक है, अब ${modeCall?.args?.mode || "नया"} मोड एक्टिव है।`;
      } else {
        text = generateConversationalFallback(message, mode || "ASSISTANT", userName, activeLang).text;
      }
    }

    trace.push({ step: "response_ready", ts: Date.now(), durationMs: Date.now() - t0 });
    res.json({
      text,
      functionCalls: clientFunctionCalls,
      desktopResults,
      taskId,
      trace,
      role: "model",
    });
  } catch (err: any) {
    console.warn("API Chat fallback triggered:", err?.message || err);
    res.json({
      ...generateConversationalFallback(message, mode || "ASSISTANT", userName, language || "hi"),
      taskId,
      trace,
    });
  } finally {
    inFlightChatRequests.delete(dedupeKey);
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
