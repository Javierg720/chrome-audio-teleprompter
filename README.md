# Chrome Audio Teleprompter

Minimalistic, optical live audio-to-text teleprompter and briefing studio designed for high-contrast stage readability, local-first privacy, and zero visual distraction.

## Highlights

- **Optical Teleprompter Stage & Focus Mode (`48–72 px`)**: Canvas-measured single-row phrasing ensures Focus Mode (`F` / `Esc`) displays strictly 2–3 lines at a time with `10.81:1` WCAG AAA electric teal (`#2dd4bf`) active-line highlighting on a `#07070a` dark canvas.
- **Personas System**: Create, edit, duplicate, extract, archive, delete, and hot-swap personas (`[` / `]`), each bundling font family, stage & Focus pixel sizes, line height, tone, domain knowledge base, style prompt, and optional linked API key.
- **Fonts & Knowledge Studio**: Live dual-line typography preview with curated high-legibility fonts (`Geist`, `Inter`, `Atkinson Hyperlegible`, `Plus Jakarta Sans`, `IBM Plex Sans`, `Lora`, `JetBrains Mono`), clipboard/file knowledge importer, and a local-only Global API Key Manager (`OpenAI`, `Groq`, `Anthropic`, `OpenAI-Compatible`).
- **Windows Desktop Native Support**:
  - **Always-on-Top Pinning** (`Pin on Top`) to float right beneath your webcam over Zoom, Meet, or Teams.
  - **Silent Windows WASAPI System Loopback** capture via Electron desktop media routing (transcribed via Groq/OpenAI Whisper when an API key is configured, plus built-in simulated turn streaming and Web Speech microphone input).
  - **Built-in Wi-Fi Second-Screen Viewer Server**: Streams live read-only teleprompter snapshots over your local network (`http://<windows-ip>:8788/?mode=viewer`).

## Run Locally

### Static Web Preview
Serve the root folder with any static HTTP server (or deploy directly to Vercel):

```bash
python3 -m http.server 8080
```

### Windows Desktop App (Development & Packaging)

```bash
npm install
npm start
```

Build the Windows x64 NSIS Setup installer and single-file Portable `.exe` on Windows:

```bash
npm run dist:win
```

Package a portable `win32-x64` bundle from Linux/macOS/Windows:

```bash
npm run pack:win-local
```
