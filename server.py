#!/usr/bin/env python3
"""Local PC speaker-audio loopback server (parec + local Vosk STT + streaming LLM + Wi-Fi tablet viewer).

Captures desktop speaker output directly at the OS level so there is never a
Chrome tab-sharing picker or browser sharing banner, and streams live replies
to any tablet or phone on the same Wi-Fi network.
"""
from array import array
import argparse
import asyncio
from collections import deque
from contextlib import suppress
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

from aiohttp import ClientSession, ClientTimeout, TCPConnector, WSMsgType, web
from aiohttp.abc import AbstractResolver
from vosk import KaldiRecognizer, Model, SetLogLevel

BASE = Path(__file__).resolve().parent
LOCAL_ANAM_DIR = Path.home() / 'Documents' / 'Codex' / '2026-11-27' / 'https-anam-ai-docs-introduction-overview'
FRAME_BYTES = 640  # 20 ms of 16 kHz mono s16le PCM
NVIDIA_CHAT_URL = 'https://integrate.api.nvidia.com/v1/chat/completions'
DEFAULT_NVIDIA_MODEL = 'nvidia/nemotron-3.5-super-vl-120b-a12b'


def find_vosk_model():
    candidates = [
        Path(os.environ['VOSK_MODEL_DIR']) if os.environ.get('VOSK_MODEL_DIR') else None,
        BASE / 'vosk-model-small-en-us-0.15',
        LOCAL_ANAM_DIR / 'work' / 'local-talk' / 'vosk-model-small-en-us-0.15',
    ]
    for path in candidates:
        if path and path.is_dir():
            return path
    return None


def find_default_api_key():
    for env_name in ('TELEPROMPTER_API_KEY', 'OPENAI_API_KEY', 'GROQ_API_KEY', 'GEMINI_API_KEY', 'ANTHROPIC_API_KEY', 'NVIDIA_API_KEY'):
        val = os.environ.get(env_name, '').strip()
        if val:
            return val
    key_file_env = os.environ.get('NVIDIA_API_KEY_FILE', '').strip()
    candidates = [
        Path(key_file_env) if key_file_env else None,
        LOCAL_ANAM_DIR / 'work' / 'nvidia-api-key',
    ]
    for path in candidates:
        if path and path.is_file():
            val = path.read_text(encoding='utf-8').strip()
            if val:
                return val
    return ''


def detect_provider(key):
    if not key:
        return None
    if key.startswith('nvapi-'):
        return 'nvidia'
    if key.startswith('gsk_'):
        return 'groq'
    if key.startswith('sk-ant-'):
        return 'anthropic'
    if key.startswith('AIza'):
        return 'gemini'
    if key.startswith('sk-or-'):
        return 'openrouter'
    return 'openai'


class TurnDetector:
    """Silence-based voice activity and end-of-turn detector for 16 kHz s16le PCM."""

    def __init__(self, threshold=380, pause_frames=38, min_speech_frames=10, max_frames=1500):
        self.threshold = threshold
        self.pause_frames = pause_frames
        self.min_speech_frames = min_speech_frames
        self.max_frames = max_frames
        self.speech_frames = 0
        self.quiet_frames = 0
        self.total_frames = 0

    def feed(self, pcm):
        samples = array('h')
        samples.frombytes(pcm[:len(pcm) // 2 * 2])
        if sys.byteorder != 'little':
            samples.byteswap()
        if not samples:
            return False
        loud = sum(sample * sample for sample in samples) / len(samples) >= self.threshold ** 2
        if loud or self.speech_frames:
            self.total_frames += 1
        if loud:
            self.speech_frames += 1
            self.quiet_frames = 0
        elif self.speech_frames:
            self.quiet_frames += 1
        return (self.speech_frames >= self.min_speech_frames and self.quiet_frames >= self.pause_frames) or self.total_frames >= self.max_frames


class SpeechTurn:
    def __init__(self, model):
        self.model = model
        self.reset()

    def reset(self):
        self.detector = TurnDetector()
        self.pre_roll = deque(maxlen=12)
        self.recognizer = None
        self.parts = []
        self.partial = ''

    def push(self, frame):
        finished = self.detector.feed(frame)
        if not self.detector.speech_frames:
            self.pre_roll.append(frame)
            return None, None
        if self.recognizer is None:
            self.recognizer = KaldiRecognizer(self.model, 16000)
            frame = b''.join(self.pre_roll) + frame
            self.pre_roll.clear()
        if self.recognizer.AcceptWaveform(frame):
            result = json.loads(self.recognizer.Result()).get('text', '')
            if result:
                self.parts.append(result)
        if self.detector.quiet_frames >= self.detector.pause_frames and not finished:
            self.reset()
            return '', None
        if finished:
            final = json.loads(self.recognizer.FinalResult()).get('text', '')
            text = ' '.join(part for part in [*self.parts, final] if part)
            self.reset()
            return '', text
        partial = None
        if self.detector.total_frames % 10 == 0:
            raw = json.loads(self.recognizer.PartialResult()).get('partial', '')
            text = ' '.join(part for part in [*self.parts, raw] if part)
            if text != self.partial:
                self.partial = text
                partial = text
        return partial, None


class CachedIPv4Resolver(AbstractResolver):
    """Cache IPv4 lookups to avoid 5s systemd-resolved IPv6/primary fallback stalls."""

    def __init__(self, ttl=600):
        self.ttl = ttl
        self._cache = {}

    async def resolve(self, host, port=0, family=socket.AF_INET):
        key = (host, port)
        now = time.monotonic()
        cached = self._cache.get(key)
        if cached is not None and cached[0] > now:
            return cached[1]
        loop = asyncio.get_running_loop()
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM, family=socket.AF_INET)
        results = [
            {
                'hostname': host,
                'host': address[0],
                'port': address[1],
                'family': socket.AF_INET,
                'proto': proto,
                'flags': socket.AI_NUMERICHOST | socket.AI_NUMERICSERV,
            }
            for _, _, proto, _, address in infos
        ]
        if results:
            self._cache[key] = (now + self.ttl, results)
        return results

    async def close(self):
        pass


def default_speaker_monitor():
    if sys.platform != 'linux':
        return 'wasapi-loopback'
    try:
        sink = subprocess.check_output(
            ['pactl', 'get-default-sink'], stderr=subprocess.DEVNULL, text=True, timeout=3,
        ).strip()
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        sink = ''
    if sink and not sink.startswith('anam_'):
        return f'{sink}.monitor'
    try:
        lines = subprocess.check_output(
            ['pactl', 'list', 'short', 'sources'], stderr=subprocess.DEVNULL, text=True, timeout=3,
        ).splitlines()
        for line in lines:
            parts = line.split('\t')
            if len(parts) >= 2 and parts[1].endswith('.monitor') and not parts[1].startswith('anam_'):
                return parts[1]
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        pass
    return '@DEFAULT_SINK@.monitor'


def wifi_address():
    if sys.platform != 'linux':
        return None
    try:
        interfaces = json.loads(subprocess.check_output(
            ['ip', '-j', '-4', 'address', 'show', 'up'], stderr=subprocess.DEVNULL, text=True, timeout=2,
        ))
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired, ValueError):
        return None
    fallback = None
    for interface in interfaces:
        sysfs = Path('/sys/class/net') / interface['ifname']
        is_wifi = (sysfs / 'wireless').exists() or (sysfs / 'phy80211').exists()
        for entry in interface.get('addr_info', []):
            address = IPv4Address(entry['local'])
            if entry['scope'] == 'global' and address.is_private:
                if is_wifi:
                    return str(address)
                if fallback is None:
                    fallback = str(address)
    return fallback


def build_system_prompt(persona_prompt, knowledge_base):
    parts = [
        'You are generating a live spoken teleprompter response for the user to read aloud right now.',
        'Write natural first-person spoken English in 1 to 3 concise sentences (under 45 words), with no markdown, no bullets, and no stage directions.',
    ]
    if persona_prompt:
        parts.append(f'Persona Style:\n{persona_prompt}')
    if knowledge_base:
        parts.append(f'Knowledge Base:\n{knowledge_base}')
    return '\n\n'.join(parts)


class ViewerHub:
    """Broadcasts live read-only teleprompter snapshots over SSE to LAN tablets/phones."""

    def __init__(self):
        self.subscribers = set()
        self.snapshot = {
            'type': 'snapshot',
            'listening': False,
            'partial': '',
            'question': '',
            'reply': '',
            'state': 'idle',
        }

    def publish(self, **updates):
        self.snapshot.update(updates)
        payload = f'data: {json.dumps(self.snapshot)}\n\n'.encode('utf-8')
        dead = []
        for queue in list(self.subscribers):
            if queue.full():
                with suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                dead.append(queue)
        for q in dead:
            self.subscribers.discard(q)

    async def sse_handler(self, request):
        resp = web.StreamResponse(
            status=200,
            headers={
                'Content-Type': 'text/event-stream; charset=utf-8',
                'Cache-Control': 'no-cache, no-transform',
                'Connection': 'keep-alive',
                'X-Accel-Buffering': 'no',
            },
        )
        await resp.prepare(request)
        queue = asyncio.Queue(maxsize=32)
        self.subscribers.add(queue)
        try:
            initial = f'data: {json.dumps(self.snapshot)}\n\n'.encode('utf-8')
            await resp.write(initial)
            while True:
                try:
                    chunk = await asyncio.wait_for(queue.get(), timeout=20)
                    await resp.write(chunk)
                except asyncio.TimeoutError:
                    await resp.write(b': keepalive\n\n')
        except (ConnectionResetError, ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self.subscribers.discard(queue)
        return resp


class LoopbackTeleprompter:
    def __init__(self, speech_model, default_key, client):
        self.speech_model = speech_model
        self.default_key = default_key
        self.client = client
        self.active_ws = None
        self.active_done = None
        self.lan_url = None
        self.viewer = ViewerHub()

    async def status(self, _request):
        monitor = default_speaker_monitor()
        key = self.default_key
        return web.json_response({
            'loopbackAvailable': True,
            'platform': sys.platform,
            'monitor': monitor,
            'voskLoaded': self.speech_model is not None,
            'defaultKeyConfigured': bool(key),
            'defaultProvider': detect_provider(key),
            'lanUrl': self.lan_url,
            'viewerUrl': f'{self.lan_url}?mode=viewer' if self.lan_url else None,
        }, headers={'Cache-Control': 'no-store'})

    async def push_snapshot(self, request):
        """Allow the main local tab (e.g. live sample preview) to mirror to LAN tablets too."""
        try:
            data = await request.json()
        except ValueError:
            raise web.HTTPBadRequest()
        if isinstance(data, dict):
            allowed = {k: data[k] for k in ('listening', 'partial', 'question', 'reply', 'state') if k in data}
            self.viewer.publish(**allowed)
        return web.json_response({'ok': True})

    async def static(self, request):
        rel = 'index.html' if request.path == '/' else request.path.lstrip('/')
        if rel != 'index.html' and not rel.startswith('fonts/'):
            raise web.HTTPNotFound()
        file_path = (BASE / rel).resolve()
        if not str(file_path).startswith(str(BASE)) or not file_path.is_file():
            raise web.HTTPNotFound()
        headers = {'Cache-Control': 'no-store'}
        if file_path.suffix == '.woff2':
            headers['Content-Type'] = 'font/woff2'
        return web.FileResponse(file_path, headers=headers)

    async def stream_llm_reply(self, ws, messages, config, on_delta):
        key = (config.get('apiKey') or '').strip() or self.default_key
        provider = detect_provider(key)
        sys_prompt = build_system_prompt(
            (config.get('systemPrompt') or '').strip(),
            (config.get('knowledgeBase') or '').strip(),
        )

        if not provider:
            kb = (config.get('knowledgeBase') or '').strip()
            fallback = kb.split('.')[0].strip() + '.' if kb else (
                'Paste an API key above to generate tailored live answers from your PC audio.'
            )
            for word in fallback.split():
                chunk = word + ' '
                await ws.send_json({'type': 'delta', 'text': chunk})
                on_delta(chunk)
                await asyncio.sleep(0.025)
            return fallback

        if provider == 'anthropic':
            headers = {
                'x-api-key': key,
                'anthropic-version': '2023-06-01',
                'content-type': 'application/json',
            }
            payload = {
                'model': 'claude-3-5-haiku-latest',
                'max_tokens': 160,
                'system': sys_prompt,
                'messages': messages,
                'stream': True,
            }
            parts = []
            async with self.client.post('https://api.anthropic.com/v1/messages', json=payload, headers=headers) as resp:
                resp.raise_for_status()
                async for raw_line in resp.content:
                    line = raw_line.strip()
                    if not line.startswith(b'data:'):
                        continue
                    data = line[5:].strip()
                    if not data or data == b'[DONE]':
                        continue
                    ev = json.loads(data)
                    if ev.get('type') == 'content_block_delta':
                        text = (ev.get('delta') or {}).get('text') or ''
                        if text:
                            parts.append(text)
                            await ws.send_json({'type': 'delta', 'text': text})
                            on_delta(text)
            return ''.join(parts)

        if provider == 'gemini':
            url = f'https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:streamGenerateContent?alt=sse&key={key}'
            contents = [
                {'role': 'model' if m['role'] == 'assistant' else 'user', 'parts': [{'text': m['content']}]}
                for m in messages
            ]
            payload = {
                'systemInstruction': {'parts': [{'text': sys_prompt}]},
                'contents': contents,
                'generationConfig': {'maxOutputTokens': 160, 'temperature': 0.45},
            }
            parts = []
            async with self.client.post(url, json=payload) as resp:
                resp.raise_for_status()
                async for raw_line in resp.content:
                    line = raw_line.strip()
                    if not line.startswith(b'data:'):
                        continue
                    data = line[5:].strip()
                    if not data:
                        continue
                    ev = json.loads(data)
                    cands = ev.get('candidates') or []
                    if not cands:
                        continue
                    for part in (cands[0].get('content') or {}).get('parts') or []:
                        text = part.get('text') or ''
                        if text:
                            parts.append(text)
                            await ws.send_json({'type': 'delta', 'text': text})
                            on_delta(text)
            return ''.join(parts)

        if provider == 'nvidia':
            url = NVIDIA_CHAT_URL
            model = os.environ.get('NVIDIA_MODEL', DEFAULT_NVIDIA_MODEL)
            extra = {'chat_template_kwargs': {'enable_thinking': False}}
        elif provider == 'groq':
            url = 'https://api.groq.com/openai/v1/chat/completions'
            model = 'llama-3.3-70b-versatile'
            extra = {}
        elif provider == 'openrouter':
            url = 'https://openrouter.ai/api/v1/chat/completions'
            model = 'openai/gpt-4o-mini'
            extra = {}
        else:
            url = 'https://api.openai.com/v1/chat/completions'
            model = 'gpt-4o-mini'
            extra = {}

        payload = {
            'model': model,
            'messages': [{'role': 'system', 'content': sys_prompt}, *messages],
            'max_tokens': 160,
            'temperature': 0.5,
            'stream': True,
            **extra,
        }
        headers = {
            'Authorization': f'Bearer {key}',
            'Accept': 'text/event-stream',
        }
        parts = []
        async with self.client.post(url, json=payload, headers=headers) as resp:
            resp.raise_for_status()
            async for raw_line in resp.content:
                line = raw_line.strip()
                if not line.startswith(b'data:'):
                    continue
                data = line[5:].strip()
                if data == b'[DONE]' or not data:
                    break
                choices = json.loads(data).get('choices') or []
                if not choices:
                    continue
                text = (choices[0].get('delta') or {}).get('content') or ''
                if text:
                    parts.append(text)
                    await ws.send_json({'type': 'delta', 'text': text})
                    on_delta(text)
        return ''.join(parts)

    async def listen(self, request):
        if self.active_ws is not None:
            prev = self.active_ws
            prev_done = self.active_done
            if prev.prepared and not prev.closed:
                with suppress(ConnectionError, RuntimeError):
                    await prev.close(code=1001, message=b'Replaced by newer listener.')
            if prev_done is not None:
                with suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(prev_done.wait(), timeout=2)

        ws = web.WebSocketResponse(heartbeat=20)
        done = asyncio.Event()
        self.active_ws = ws
        self.active_done = done

        config = {'systemPrompt': '', 'knowledgeBase': '', 'apiKey': ''}
        pending = asyncio.Queue(maxsize=3)
        history = deque(maxlen=6)
        proc = None

        async def answer_worker():
            while True:
                question = await pending.get()
                await ws.send_json({'type': 'question', 'text': question})
                built = []
                self.viewer.publish(listening=True, partial='', question=question, reply='', state='drafting')

                def on_delta(chunk):
                    built.append(chunk)
                    self.viewer.publish(reply=''.join(built), state='drafting')

                messages = [*history, {'role': 'user', 'content': question}]
                try:
                    answer = await self.stream_llm_reply(ws, messages, config, on_delta)
                except Exception as err:
                    print(f'LLM reply error: {type(err).__name__}: {err}', file=sys.stderr, flush=True)
                    await ws.send_json({'type': 'error', 'text': f'Reply error: {err}'})
                    continue
                final = answer.strip()
                if final:
                    history.extend((messages[-1], {'role': 'assistant', 'content': final}))
                self.viewer.publish(listening=True, partial='', question=question, reply=final, state='ready')
                await ws.send_json({'type': 'answer', 'text': final})

        worker = asyncio.create_task(answer_worker())
        try:
            await ws.prepare(request)
            if self.speech_model is None:
                await ws.send_json({'type': 'error', 'text': 'Local Vosk speech model not found.'})
                return ws

            monitor = default_speaker_monitor()
            try:
                proc = await asyncio.create_subprocess_exec(
                    'parec', '-d', monitor, '--rate=16000', '--channels=1',
                    '--format=s16le', '--raw', '--latency-msec=40',
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )
            except OSError as err:
                await ws.send_json({'type': 'error', 'text': f'PC speaker loopback requires parec: {err}'})
                return ws

            speech = SpeechTurn(self.speech_model)
            self.viewer.publish(listening=True, partial='')
            await ws.send_json({'type': 'ready', 'monitor': monitor})

            async def pump_loopback():
                assert proc.stdout is not None
                while not ws.closed:
                    try:
                        frame = await proc.stdout.readexactly(FRAME_BYTES)
                    except asyncio.IncompleteReadError:
                        if not ws.closed:
                            await ws.send_json({'type': 'error', 'text': 'PC audio loopback stream ended.'})
                        break
                    partial, question = speech.push(frame)
                    if partial is not None:
                        self.viewer.publish(listening=True, partial=partial)
                        await ws.send_json({'type': 'partial', 'text': partial})
                    if question:
                        if pending.full():
                            with suppress(asyncio.QueueEmpty):
                                pending.get_nowait()
                        pending.put_nowait(question)

            async def watch_client():
                async for msg in ws:
                    if msg.type != WSMsgType.TEXT:
                        continue
                    try:
                        data = json.loads(msg.data)
                    except ValueError:
                        continue
                    kind = data.get('type')
                    if kind == 'config':
                        for k in ('systemPrompt', 'knowledgeBase', 'apiKey'):
                            if k in data:
                                config[k] = str(data[k] or '')
                    elif kind == 'test_question':
                        q = str(data.get('text') or '').strip()
                        if q:
                            pending.put_nowait(q)

            pump_task = asyncio.create_task(pump_loopback())
            watch_task = asyncio.create_task(watch_client())
            try:
                finished, rest = await asyncio.wait((pump_task, watch_task), return_when=asyncio.FIRST_COMPLETED)
                for task in rest:
                    task.cancel()
                await asyncio.gather(*rest, return_exceptions=True)
                for task in finished:
                    if not task.cancelled():
                        exc = task.exception()
                        if exc is not None and not isinstance(exc, ConnectionError):
                            raise exc
            finally:
                for task in (pump_task, watch_task):
                    if not task.done():
                        task.cancel()
        finally:
            if proc is not None and proc.returncode is None:
                with suppress(ProcessLookupError):
                    proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2)
                except asyncio.TimeoutError:
                    with suppress(ProcessLookupError):
                        proc.kill()
                    await proc.wait()
            worker.cancel()
            with suppress(asyncio.CancelledError, ConnectionError):
                await worker
            if self.active_ws is ws:
                self.active_ws = None
                self.active_done = None
                self.viewer.publish(listening=False, partial='')
            done.set()
        return ws


async def run_server(port):
    vosk_dir = find_vosk_model()
    if vosk_dir is None:
        raise RuntimeError('Local Vosk model not found.')
    SetLogLevel(-1)
    speech_model = Model(str(vosk_dir))
    default_key = find_default_api_key()
    resolver = CachedIPv4Resolver()

    connector = TCPConnector(family=socket.AF_INET, resolver=resolver)
    async with ClientSession(connector=connector, timeout=ClientTimeout(total=60, sock_read=35)) as client:
        service = LoopbackTeleprompter(speech_model, default_key, client)
        app = web.Application()
        app.router.add_get('/', service.static)
        app.router.add_get('/index.html', service.static)
        app.router.add_get('/fonts/{name}', service.static)
        app.router.add_get('/api/status', service.status)
        app.router.add_post('/api/snapshot', service.push_snapshot)
        app.router.add_get('/viewer-events', service.viewer.sse_handler)
        app.router.add_get('/listen', service.listen)

        runner = web.AppRunner(app, access_log=None, shutdown_timeout=2)
        await runner.setup()

        site = web.TCPSite(runner, '127.0.0.1', port)
        await site.start()
        actual_port = runner.addresses[0][1]

        lan_ip = wifi_address()
        if lan_ip:
            with suppress(OSError):
                await web.TCPSite(runner, lan_ip, actual_port).start()
                service.lan_url = f'http://{lan_ip}:{actual_port}/'

        print(json.dumps({
            'port': actual_port,
            'url': f'http://127.0.0.1:{actual_port}/',
            'lanUrl': service.lan_url,
            'viewerUrl': f'{service.lan_url}?mode=viewer' if service.lan_url else None,
            'monitor': default_speaker_monitor(),
            'defaultKeyConfigured': bool(default_key),
            'defaultProvider': detect_provider(default_key),
        }), flush=True)

        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        try:
            await stop.wait()
        finally:
            await runner.cleanup()


def main():
    parser = argparse.ArgumentParser(description='Local PC audio loopback teleprompter server')
    parser.add_argument('--port', type=int, default=8080)
    args = parser.parse_args()
    asyncio.run(run_server(args.port))


if __name__ == '__main__':
    main()
