# Chrome Audio Teleprompter

A calm, zero-learning-curve live PC speaker-audio loopback teleprompter with editable Personas, Focus Mode, and a live Wi-Fi second-screen viewer for tablets and phones—with **no Chrome tab sharing and no browser sharing banner**.

## Key Features

- **Direct PC Speaker Audio Loopback (Zero Browser Banner)**:
  - **On Linux (`server.py`)**: Captures your default speaker monitor directly via `parec` + local **Vosk** speech-to-text + streaming LLM replies (`NVIDIA NIM`, `OpenAI`, `Groq`, `Gemini`, `Anthropic`, `OpenRouter`).
  - **On Windows (`Chrome-Audio-Teleprompter-Setup-1.2.0.exe` / `Portable-1.2.0.exe`)**: Captures system speaker audio directly via silent **Windows WASAPI loopback** inside Electron—no browser tab picker and no Chrome sharing bar.
- **Live Wi-Fi Tablet Viewer**: Both the Linux server (`http://<lan-ip>:8080`) and Windows desktop app (`http://<lan-ip>:8788`) automatically expose a read-only live teleprompter on your local network. Click **Tablet Link** in the top bar and open it on an iPad, Android tablet, or phone to read live replies at the same time.
- **Simple Editable Personas (`Manage Personas`)**: Strictly three fields—**Name**, **System Prompt**, and **Knowledge Base**—saved locally and hot-reloaded without disconnecting audio.
- **Locked-In Optical Typography & Focus Mode (`F` / `Esc`)**: Uses **Geist** at `38 px` on the main stage and `58 px` in Focus Mode, displaying strictly 3 single-row lines with soft teal (`#2dd4bf`) active-line highlighting and a nearly invisible floating control bar.

## Running Locally

### Linux (PC Speaker Loopback + Local Vosk STT)

```bash
python3 server.py --port 8080
```

Open `http://127.0.0.1:8080/` on the PC and open the **Tablet Link** (`http://<your-wifi-ip>:8080/?mode=viewer`) on any tablet or phone on the same Wi-Fi network.

### Windows 10/11 Desktop App

Download `Chrome-Audio-Teleprompter-Portable-1.2.0.exe` or `Chrome-Audio-Teleprompter-Setup-1.2.0.exe` from **GitHub Releases**, or build locally:

```bash
npm install
npm start
npm run dist:win
```

When prompted once by Windows Defender Firewall on first launch, allow Private network access so tablets on your Wi-Fi can open the **Tablet Link** (`http://<windows-wifi-ip>:8788/?mode=viewer`).
