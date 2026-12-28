# Chrome Audio Teleprompter

A simple, calm, zero-learning-curve live audio-to-text teleprompter. Choose a persona, paste your API key, click **Listen to this tab**, and read live replies in large high-contrast text.

## What's Inside

- **One-Click Listening (`Listen to this tab`)**: Captures Chrome tab audio directly (or system speaker loopback inside the Windows desktop app) and streams live replies onto the stage. Includes a built-in live sample preview with no API key required.
- **Simple Editable Personas (`Manage Personas`)**: Create, edit, save, select, and delete personas with strictly three fields: **Name**, **System Prompt**, and **Knowledge Base**.
- **Auto-Detected Single API Key Field**: Paste an OpenAI (`sk-…`), Groq (`gsk_…`), Gemini (`AIza…`), Anthropic (`sk-ant-…`), or OpenRouter (`sk-or-…`) key once. Stored strictly in browser `localStorage` on your device.
- **Locked-In Optical Typography & Focus Mode (`F` / `Esc`)**: Uses **Geist** (with Inter fallback) at `38 px` on the main stage and `58 px` in Focus Mode, displaying strictly 3 single-row lines with soft teal (`#2dd4bf`) active-line highlighting and a subtle floating control bar (`Listen`, `←`, line counter, `→`, `Exit Esc`).

## Run Locally

### Static Web Preview
Serve the root folder with any static HTTP server (or deploy directly to Vercel):

```bash
python3 -m http.server 8080
```

### Windows Desktop App

```bash
npm install
npm start
```

Build the Windows x64 NSIS Setup installer and single-file Portable `.exe` on Windows:

```bash
npm run dist:win
```

Or package an unpacked `win32-x64` folder from Linux/macOS/Windows:

```bash
npm run pack:win-local
```
