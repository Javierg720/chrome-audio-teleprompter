'use strict';

const { app, BrowserWindow, desktopCapturer, ipcMain, session, shell } = require('electron');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');

const ROOT_DIR = path.resolve(__dirname, '..');
const MIME_TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.woff2': 'font/woff2',
  '.png': 'image/png',
  '.ico': 'image/x-icon'
};

let mainWindow = null;
let lanServer = null;
let lanPort = 0;
let latestSnapshot = { type: 'snapshot', listening: false, partial: '', question: '', reply: '', state: 'idle' };
const sseClients = new Set();

function findLanIPv4() {
  const nets = os.networkInterfaces();
  let fallback = null;
  for (const [name, list] of Object.entries(nets)) {
    if (!Array.isArray(list)) continue;
    for (const net of list) {
      if (net.family !== 'IPv4' || net.internal) continue;
      if (/wi-?fi|wlan|en\d|eth\d/i.test(name)) return net.address;
      if (!fallback) fallback = net.address;
    }
  }
  return fallback;
}

function startLanViewerServer() {
  return new Promise(resolve => {
    const srv = http.createServer((req, res) => {
      const parsed = new URL(req.url || '/', 'http://127.0.0.1');

      if (parsed.pathname === '/viewer-events') {
        res.writeHead(200, {
          'Content-Type': 'text/event-stream; charset=utf-8',
          'Cache-Control': 'no-cache, no-transform',
          'Connection': 'keep-alive',
          'Access-Control-Allow-Origin': '*'
        });
        res.write(`data: ${JSON.stringify(latestSnapshot)}\n\n`);
        sseClients.add(res);
        req.on('close', () => sseClients.delete(res));
        return;
      }

      const relPath = parsed.pathname === '/' ? 'index.html' : parsed.pathname.replace(/^\/+/, '');
      const safePath = path.normalize(path.join(ROOT_DIR, relPath));
      if (!safePath.startsWith(ROOT_DIR)) {
        res.writeHead(403);
        res.end('Forbidden');
        return;
      }

      fs.readFile(safePath, (err, buf) => {
        if (err) {
          res.writeHead(404);
          res.end('Not found');
          return;
        }
        const ext = path.extname(safePath).toLowerCase();
        res.writeHead(200, {
          'Content-Type': MIME_TYPES[ext] || 'application/octet-stream',
          'Cache-Control': 'no-cache'
        });
        res.end(buf);
      });
    });

    const tryListen = port => {
      srv.once('error', () => {
        if (port !== 0) tryListen(0);
        else resolve(null);
      });
      srv.listen(port, '0.0.0.0', () => {
        const addr = srv.address();
        lanServer = srv;
        lanPort = typeof addr === 'object' && addr ? addr.port : 0;
        resolve(lanPort);
      });
    };

    tryListen(8788);
  });
}

function getViewerUrl() {
  if (!lanPort) return null;
  const ip = findLanIPv4() || '127.0.0.1';
  return `http://${ip}:${lanPort}/?mode=viewer`;
}

function configureWindowsLoopbackCapture() {
  session.defaultSession.setDisplayMediaRequestHandler(async (_request, callback) => {
    try {
      const sources = await desktopCapturer.getSources({ types: ['screen'] });
      if (!sources || sources.length === 0) {
        callback({});
        return;
      }
      // On Windows 10/11 Chromium/Electron captures silent WASAPI speaker loopback
      callback({ video: sources[0], audio: 'loopback' });
    } catch {
      callback({});
    }
  });
}

async function createMainWindow() {
  await startLanViewerServer();
  configureWindowsLoopbackCapture();

  mainWindow = new BrowserWindow({
    width: 1440,
    height: 920,
    minWidth: 520,
    minHeight: 340,
    backgroundColor: '#07070a',
    title: 'Chrome Audio Teleprompter',
    icon: path.join(ROOT_DIR, 'build', process.platform === 'win32' ? 'icon.ico' : 'icon.png'),
    autoHideMenuBar: true,
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      backgroundThrottling: false
    }
  });

  mainWindow.once('ready-to-show', () => {
    mainWindow.show();
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:/i.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });

  if (lanPort) {
    await mainWindow.loadURL(`http://127.0.0.1:${lanPort}/`);
  } else {
    await mainWindow.loadFile(path.join(ROOT_DIR, 'index.html'));
  }
}

ipcMain.handle('desktop:get-info', () => ({
  isDesktop: true,
  platform: process.platform,
  viewerUrl: getViewerUrl(),
  alwaysOnTop: Boolean(mainWindow && mainWindow.isAlwaysOnTop())
}));

ipcMain.handle('desktop:toggle-always-on-top', () => {
  if (!mainWindow) return false;
  const next = !mainWindow.isAlwaysOnTop();
  mainWindow.setAlwaysOnTop(next, 'floating');
  return next;
});

ipcMain.on('desktop:push-snapshot', (_event, snapshot) => {
  if (!snapshot || typeof snapshot !== 'object') return;
  latestSnapshot = snapshot;
  const payload = `data: ${JSON.stringify(latestSnapshot)}\n\n`;
  for (const client of sseClients) {
    try {
      client.write(payload);
    } catch {
      sseClients.delete(client);
    }
  }
});

app.whenReady().then(createMainWindow);

app.on('window-all-closed', () => {
  if (lanServer) {
    try { lanServer.close(); } catch {}
  }
  if (process.platform !== 'darwin') app.quit();
});

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) createMainWindow();
});
