#!/usr/bin/env python3
"""Deterministic HTTP server for the Wireshark networking lab."""

from __future__ import annotations

import argparse
import json
import platform
import socket
from socketserver import BaseRequestHandler, UDPServer
import subprocess
import threading
import time
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse


class LabState:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counter = 0

    def next_id(self) -> str:
        with self._lock:
            self._counter += 1
            return f"LAB-{self._counter:04d}"


STATE = LabState()
UDP_PORT = 8081
UDP_STREAM_PORT = 8082
UDP_STREAM_SLOTS = threading.BoundedSemaphore(32)


def send_demo_stream(client_ip: str, stream_id: str, skip_frame: bool) -> int:
    sent = 0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        for frame in range(1, 6):
            if frame != 4 or not skip_frame:
                payload = f"RICKROLL stream={stream_id} frame={frame}/5".encode("ascii")
                sender.sendto(payload, (client_ip, UDP_STREAM_PORT))
                sent += 1
            if frame < 5:
                time.sleep(0.25)
    return sent


class UdpEchoHandler(BaseRequestHandler):
    def handle(self) -> None:
        payload, sock = self.request
        if payload == b"LAB-UDP-01":
            sock.sendto(b"ECHO LAB-UDP-01", self.client_address)
            print(f"UDP | {self.client_address[0]} | LAB-UDP-01 | ECHO", flush=True)
        elif payload == b"NO_REPLY":
            print(f"UDP | {self.client_address[0]} | NO_REPLY | без ответа", flush=True)


def resolve_client_name(ip_address: str) -> str:
    try:
        name, _, _ = socket.gethostbyaddr(ip_address)
        return name
    except (socket.herror, socket.gaierror, OSError):
        return "не определено локальной службой имён"


def find_client_mac(ip_address: str) -> str:
    commands = []
    if platform.system() == "Windows":
        commands.append(["arp", "-a", ip_address])
    else:
        commands.extend((["ip", "neigh", "show", ip_address], ["arp", "-n", ip_address]))

    for command in commands:
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        for token in result.stdout.replace("-", ":").split():
            normalized = token.strip("()[]").lower()
            if len(normalized) == 17 and normalized.count(":") == 5:
                parts = normalized.split(":")
                if all(len(part) == 2 and all(char in "0123456789abcdef" for char in part) for part in parts):
                    return normalized
    return "не определён: клиент может быть не в одном канальном сегменте"


def infer_client_os(user_agent: str) -> str:
    value = user_agent.lower()
    if "windows nt 10" in value:
        return "Windows 10 или 11 (предположение по User-Agent)"
    if "windows" in value:
        return "Windows (предположение по User-Agent)"
    if "android" in value:
        return "Android (предположение по User-Agent)"
    if "iphone" in value or "ipad" in value:
        return "iOS или iPadOS (предположение по User-Agent)"
    if "mac os x" in value or "macintosh" in value:
        return "macOS (предположение по User-Agent)"
    if "linux" in value:
        return "Linux (предположение по User-Agent)"
    if value.startswith("curl/"):
        return "не определена: curl не сообщает операционную систему"
    return "не определена по User-Agent"


class LabHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "NetworkLab/1.0"
    sys_version = ""

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0"))
        return self.rfile.read(length) if length else b""

    def _send(self, status: int, payload: bytes, content_type: str, scenario: str, *, filename: str | None = None) -> None:
        request_id = STATE.next_id()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.send_header("X-Lab-Request-ID", request_id)
        self.send_header("X-Lab-Scenario", scenario)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)
        self.close_connection = True
        print(
            f"{request_id} | {self.client_address[0]} | {self.command:4s} "
            f"| {self.path} | HTTP {status} | {len(payload)} bytes",
            flush=True,
        )

    def _json(self, status: int, data: dict, scenario: str) -> None:
        payload = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        self._send(status, payload, "application/json; charset=utf-8", scenario)

    def _device_info(self) -> dict:
        client_ip = self.client_address[0]
        user_agent = self.headers.get("User-Agent", "не передан")
        return {
            "status": "connected",
            "device_name": resolve_client_name(client_ip),
            "ip_address": client_ip,
            "mac_address": find_client_mac(client_ip),
            "operating_system": infer_client_os(user_agent),
            "user_agent": user_agent,
            "note": "IP определяется точно; имя, MAC и ОС зависят от сети и являются best effort.",
        }

    def _device_html(self, info: dict) -> bytes:
        rows = "".join(
            f"<tr><th>{escape(key)}</th><td>{escape(str(value))}</td></tr>"
            for key, value in info.items()
        )
        return self._page(
            "Подключённое устройство",
            f"<p><a class='back' href='/practice/2'>← К сценариям HTTP</a></p>"
            f"<h1>Данные подключённого устройства</h1><table>{rows}</table>",
        )

    def _page(self, title: str, content: str) -> bytes:
        theme_script = Path(__file__).with_name("theme.js").read_text(encoding="utf-8")
        return f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)}</title>
  <style>
    :root {{ color-scheme: light; font-family: system-ui, sans-serif; }}
    :root[data-theme="dark"] {{ color-scheme: dark; }}
    .theme-bar {{ display: flex; justify-content: flex-end; }}
    .print-only {{ display: none; }}
    @page {{ size: A4; margin: 15mm; }}
    @media print {{
      :root, :root[data-theme="dark"] {{ color-scheme: light; }}
      body {{ max-width: none; margin: 0; padding: 0; color: black; background: white; font-size: 10.5pt; }}
      .theme-bar, .guide-actions, #switch-demo, .diagram:has(svg) details {{ display: none; }}
      .print-only {{ display: block; }}
      h1, h2, h3 {{ break-after: avoid; }}
      tr, .diagram {{ break-inside: avoid; }}
      .guide, .table-wrap {{ max-width: none; overflow: visible; }}
      .guide td, .guide th {{ overflow-wrap: anywhere; padding: .35rem; }}
      pre {{ font-size: 9pt; break-inside: avoid; }}
      a, [data-theme="dark"] a {{ color: #17365d; }}
    }}
    body {{ max-width: 1050px; margin: 0 auto; padding: 28px 20px 60px; line-height: 1.5; }}
    h1 {{ margin-bottom: 6px; }} h2 {{ margin-top: 30px; }}
    .lead {{ color: #515d70; margin-top: 0; }}
    a {{ color: #1556a1; }}
    .grid {{ display: grid; grid-template-columns: repeat(auto-fit,minmax(min(100%, 270px),1fr)); gap: 14px; }}
    .card {{ border: 1px solid #8793a1; border-radius: 10px; padding: 16px; display: flex; flex-direction: column; align-items: flex-start; }}
    .card > .button {{ margin-top: auto; }}
    .card h3 {{ margin: 0 0 8px; }}
    .course-catalog {{ --catalog-line: #c9d6e5; --catalog-panel: #f3f7fc; --catalog-hover: #e4f0ff; }}
    [data-theme="dark"] .course-catalog {{ --catalog-line: #465970; --catalog-panel: #182332; --catalog-hover: #243b55; }}
    .catalog-grid {{ grid-template-columns: repeat(auto-fit, minmax(min(100%, 340px), 1fr)); gap: 1.15rem; align-items: start; }}
    .catalog-module {{ min-width: 0; padding: 1.15rem; border: 1px solid var(--catalog-line); border-radius: 1rem; background: var(--catalog-panel); }}
    .catalog-module h2 {{ margin: 0 0 1rem; font-size: clamp(1.15rem, 3vw, 1.4rem); }}
    .catalog-module ul {{ padding: 0; margin: 0; list-style: none; display: grid; gap: .55rem; }}
    .catalog-module a {{ display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: .75rem; align-items: center; padding: .7rem .85rem; border: 1px solid var(--catalog-line); border-radius: .6rem; background: Canvas; text-decoration: none; font-weight: 600; }}
    .catalog-module a:hover, .catalog-module a:focus-visible {{ background: var(--catalog-hover); text-decoration: underline; }}
    .catalog-module small {{ display: block; color: CanvasText; font-weight: 400; }}
    code {{ background: rgba(127,127,127,.15); padding: 2px 5px; border-radius: 4px; }}
    pre {{ background: rgba(127,127,127,.12); padding: 12px; overflow-wrap: anywhere; white-space: pre-wrap; }}
    a.button, button {{ display: inline-block; padding: 8px 12px; border-radius: 7px; border: 1px solid #2673c9; background: #eaf3ff; color: #123e70; text-decoration: none; font: inherit; }}
    a.button:hover, button:hover {{ border-color: currentColor; text-decoration: underline; }}
    :focus-visible {{ outline: 2px solid currentColor; outline-offset: 3px; }}
    .guide {{ max-width: 780px; overflow-wrap: anywhere; }}
    .table-wrap {{ overflow-x: auto; }}
    .guide table {{ overflow-wrap: normal; }}
    .guide th {{ width: auto; }}
    .guide th, .guide td {{ padding: .65rem .75rem; vertical-align: top; }}
    .guide th {{ background: rgba(127, 127, 127, .12); }}
    .diagram {{ overflow-x: auto; margin: 1rem 0; padding: 1rem; border: 1px solid GrayText; border-radius: 8px; }}
    .diagram svg {{ display: block; margin: auto; min-width: min(460px, 100%); }}
    [data-theme="dark"] .lead {{ color: #bbc7d9; }}
    [data-theme="dark"] a {{ color: #9dcaff; }}
    [data-theme="dark"] a.button, [data-theme="dark"] button {{ background: #1b3555; color: #e1efff; border-color: #709bcb; }}
    input {{ padding: 8px; margin: 3px 0 10px; width: min(100%, 360px); box-sizing: border-box; }}
    table {{ width: 100%; border-collapse: collapse; }} th,td {{ text-align: left; border-bottom: 1px solid #8793a1; padding: 9px; vertical-align: top; }}
    th {{ width: 230px; }} .warning {{ border-left: 5px solid #d08a00; padding: 10px 14px; background: rgba(208,138,0,.1); }}
  </style>
  <script>{theme_script}</script>
</head><body><div class="theme-bar"><button type="button" id="theme-toggle" aria-pressed="false">Тёмная тема</button></div>{content}</body></html>""".encode("utf-8")

    def _panel(self) -> bytes:
        host = escape(self.headers.get("Host", "IP_СЕРВЕРА:8080"))
        cards = """
<div class="grid">
  <section class="card"><h3>1. Проверка сервера</h3><p>Короткий JSON, <code>200 OK</code>.</p><p><code>GET /api/ping</code></p><a class="button" target="_blank" href="/api/ping">Открыть /api/ping</a></section>
  <section class="card"><h3>2. Моё устройство</h3><p>IP, имя, MAC и предполагаемая ОС клиента.</p><p><code>GET /api/device</code></p><a class="button" target="_blank" href="/api/device">Открыть /api/device</a></section>
  <section class="card"><h3>3. Ошибка 404</h3><p>Сеть работает, но ресурса нет.</p><p><code>GET /missing</code></p><a class="button" target="_blank" href="/missing">Получить 404</a></section>
  <section class="card"><h3>4. Ошибка 500</h3><p>Сервер доступен, ошибка приложения.</p><p><code>GET /api/error</code></p><a class="button" target="_blank" href="/api/error">Получить 500</a></section>
  <section class="card"><h3>5. Большой ответ</h3><p>32 КиБ для наблюдения TCP-сегментов.</p><p><code>GET /api/report?kb=32</code></p><a class="button" target="_blank" href="/api/report?kb=32">Получить 32 КиБ</a></section>
  <section class="card"><h3>6. Медленный ответ</h3><p>Ответ задерживается на две секунды.</p><p><code>GET /api/slow</code></p><a class="button" target="_blank" href="/api/slow">Открыть /api/slow</a></section>
</div>"""
        content = f"""
<p><a href="/">← К практикам</a></p>
<h1>Практика 2. Анализ HTTP в Wireshark</h1>
<p class="lead">Учебная панель анализа HTTP и TCP в Wireshark</p>
<p class="warning"><strong>Важно:</strong> соединение не зашифровано специально. Не вводите настоящие пароли.</p>
<h2>Готовые сценарии</h2>{cards}
<h2>POST-запрос без командной строки</h2>
<form method="post" action="/api/login" target="_blank">
  <label>Учебный логин<br><input name="login" value="student"></label><br>
  <label>Учебный пароль<br><input name="password" value="demo123"></label><br>
  <button type="submit">Отправить POST /api/login</button>
</form>
<h2>Учебный UDP-поток</h2>
<p>Запустите захват в Wireshark и примените фильтр показа <code>udp.dstport == {UDP_STREAM_PORT}</code>. Нажмите одну из кнопок. Сервер отправит короткую серию датаграмм на компьютер, с которого открыта эта панель.</p>
<div id="udp-stream-controls">
  <button type="button" data-mode="normal">Обычный поток</button>
  <button type="button" data-mode="gap">Поток с пропуском</button>
</div>
<p id="udp-stream-status" role="status"></p>
<p id="udp-rickroll" hidden><span aria-hidden="true">🎤</span> <strong>Never Gonna Give UDP</strong></p>
<style>
  #udp-rickroll span {{ display: inline-block; font-size: 1.6rem; animation: udp-dance .55s ease-in-out 4 alternate; }}
  @keyframes udp-dance {{ from {{ transform: rotate(-18deg); }} to {{ transform: rotate(18deg) translateY(-.25rem); }} }}
  @media (prefers-reduced-motion: reduce) {{ #udp-rickroll span {{ animation: none; }} }}
</style>
<script>
(() => {{
    const buttons = [...document.querySelectorAll("#udp-stream-controls button")];
    const status = document.querySelector("#udp-stream-status");
    const rickroll = document.querySelector("#udp-rickroll");
    for (const button of buttons) {{
        button.addEventListener("click", async () => {{
            for (const control of buttons) control.disabled = true;
            status.textContent = "Сервер отправляет датаграммы…";
            rickroll.hidden = true;
            try {{
                const response = await fetch("/api/udp-stream/" + button.dataset.mode, {{
                    method: "POST",
                    headers: {{ "X-Network-Lab": "udp-demo" }}
                }});
                const result = await response.json();
                if (!response.ok) throw new Error(result.message || "Ошибка сервера");
                status.textContent = "Поток " + result.stream_id + ". Сервер отправил " +
                    result.sent + " датаграмм. Ищите метку RICKROLL в Wireshark.";
                rickroll.hidden = false;
            }} catch (error) {{
                status.textContent = "Не удалось запустить поток. " + error.message;
            }} finally {{
                for (const control of buttons) control.disabled = false;
            }}
        }});
    }}
}})();
</script>
<h2>Команды для сравнения</h2>
<pre>curl --http1.1 -v http://{host}/api/ping
curl --http1.1 -v http://{host}/api/device
curl --http1.1 -o /dev/null http://{host}/api/report?kb=32</pre>
<h2>Фильтр Wireshark</h2><pre>tcp.port == 8080</pre>
"""
        return self._page("Network Lab", content)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)

        if parsed.path == "/":
            catalog = """
<main class="course-catalog">
  <h1>Практики по компьютерным сетям</h1>
  <div class="grid catalog-grid">
    <section class="catalog-module">
      <h2>Модуль 1. Как работает сеть</h2>
      <ul>
        <li><a href="/practice/1"><span><small>Практика 1</small>Исследование локальной сети в ALT Linux</span><span aria-hidden="true">→</span></a></li>
        <li><a href="/practice/2"><span><small>Практика 2</small>Анализ HTTP и UDP в Wireshark</span><span aria-hidden="true">→</span></a></li>
      </ul>
    </section>
    <section class="catalog-module">
      <h2>Модуль 2. Локальные сети</h2>
      <ul>
        <li><a href="/switch"><span><small>Практика 3</small>Как коммутатор находит устройства</span><span aria-hidden="true">→</span></a></li>
      </ul>
    </section>
  </div>
</main>"""
            self._send(200, self._page("Network Lab — практики", catalog), "text/html; charset=utf-8", "course-panel")
            return

        if parsed.path == "/practice/1":
            page = Path(__file__).with_name("practice1.html").read_text(encoding="utf-8")
            self._send(200, self._page("Практика 1 — ALT Linux", page), "text/html; charset=utf-8", "linux-lab")
            return

        if parsed.path == "/practice/1/guide":
            self.send_response(302)
            self.send_header("Location", "/practice/1")
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return

        if parsed.path in {"/practice/2/guide", "/practice/2/guide.pdf", "/practice/2/report"}:
            self.send_response(302)
            self.send_header("Location", "/practice/2")
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return

        if parsed.path == "/practice/2":
            self._send(200, self._panel(), "text/html; charset=utf-8", "web-panel")
            return

        if parsed.path in {"/switch/guide", "/switch/guide.pdf"}:
            guide = Path(__file__).with_name("switch-guide.html").read_text(encoding="utf-8")
            self._send(200, self._page("Практика 3 — методичка", guide), "text/html; charset=utf-8", "practice-guide")
            return

        if parsed.path == "/switch":
            page = Path(__file__).with_name("switch.html").read_text(encoding="utf-8")
            theme_script = Path(__file__).with_name("theme.js").read_text(encoding="utf-8")
            page = page.replace('<script src="/theme.js"></script>', f"<script>{theme_script}</script>")
            self._send(200, page.encode("utf-8"), "text/html; charset=utf-8", "switch-lab")
            return

        if parsed.path == "/theme.js":
            script = Path(__file__).with_name("theme.js").read_bytes()
            self._send(200, script, "text/javascript; charset=utf-8", "theme-script")
            return

        if parsed.path == "/favicon.ico":
            self._send(204, b"", "image/x-icon", "favicon-empty")
            return

        if parsed.path == "/api/ping":
            self._json(
                200,
                {"status": "ok", "service": "network-lab", "message": "Сервер доступен"},
                "short-json",
            )
            return

        if parsed.path == "/api/device":
            info = self._device_info()
            if "text/html" in self.headers.get("Accept", ""):
                self._send(200, self._device_html(info), "text/html; charset=utf-8", "client-device-html")
            else:
                self._json(200, info, "client-device-json")
            return

        if parsed.path == "/api/device/37":
            self.send_response(308)
            self.send_header("Location", "/api/device")
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            return

        if parsed.path == "/api/report":
            query = parse_qs(parsed.query)
            try:
                kb = max(1, min(int(query.get("kb", ["32"])[0]), 128))
            except ValueError:
                kb = 32
            line = "DEVICE=EkoMono-37 STATUS=ONLINE TEMP=42 LOAD=17 REQUEST=NETWORK-LAB\n"
            text = (line * ((kb * 1024 // len(line)) + 1))[: kb * 1024]
            self._send(200, text.encode("ascii"), "text/plain; charset=utf-8", f"large-{kb}kb")
            return

        if parsed.path == "/api/slow":
            time.sleep(2)
            self._json(200, {"status": "ok", "delay_seconds": 2}, "delayed-response")
            return

        if parsed.path == "/api/error":
            self._json(500, {"status": "error", "message": "Учебная ошибка сервера"}, "server-error")
            return

        self._json(
            404,
            {"status": "not_found", "path": parsed.path, "message": "Такого ресурса нет"},
            "not-found",
        )

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path in {"/api/udp-stream/normal", "/api/udp-stream/gap"}:
            if self.headers.get("X-Network-Lab") != "udp-demo":
                self._json(403, {"message": "Откройте сценарий в учебной панели"}, "udp-stream")
                return
            if not UDP_STREAM_SLOTS.acquire(blocking=False):
                self._json(503, {"message": "Слишком много запусков. Повторите через секунду."}, "udp-stream")
                return
            try:
                stream_id = STATE.next_id()
                sent = send_demo_stream(self.client_address[0], stream_id, parsed.path.endswith("/gap"))
            except OSError:
                self._json(503, {"message": "Серверу не удалось отправить UDP-датаграммы"}, "udp-stream")
                return
            finally:
                UDP_STREAM_SLOTS.release()
            self._json(200, {"stream_id": stream_id, "sent": sent}, "udp-stream")
            return
        raw = self._body()

        if parsed.path == "/api/login":
            content_type = self.headers.get("Content-Type", "")
            try:
                if "application/json" in content_type:
                    submitted = json.loads(raw.decode("utf-8"))
                else:
                    form = parse_qs(raw.decode("utf-8"))
                    submitted = {key: values[0] if values else "" for key, values in form.items()}
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._json(400, {"status": "bad_request", "message": "Не удалось разобрать тело запроса"}, "bad-body")
                return
            self._json(
                200,
                {
                    "status": "accepted",
                    "login": submitted.get("login", ""),
                    "warning": "Это учебный HTTP: данные передаются открытым текстом",
                },
                "cleartext-login",
            )
            return

        self._json(404, {"status": "not_found", "path": parsed.path}, "not-found")

    def log_message(self, format: str, *args) -> None:
        # The compact deterministic log is printed in _send().
        return


def main() -> None:
    parser = argparse.ArgumentParser(description="Network Lab HTTP server for Wireshark practice")
    parser.add_argument("--host", default="0.0.0.0", help="listen address, default: 0.0.0.0")
    parser.add_argument("--port", type=int, default=8080, help="TCP port, default: 8080")
    args = parser.parse_args()

    with ThreadingHTTPServer((args.host, args.port), LabHandler) as server:
        with UDPServer((args.host, UDP_PORT), UdpEchoHandler) as udp_server:
            run_lab(server, udp_server)


def run_lab(server: ThreadingHTTPServer, udp_server: UDPServer) -> None:
    udp_thread = threading.Thread(target=udp_server.serve_forever)
    udp_thread.start()
    print("Network Lab 1.0", flush=True)
    print(f"Listening on http://{server.server_name}:{server.server_port}", flush=True)
    print(f"UDP echo on {udp_server.server_address[0]}:{UDP_PORT}", flush=True)
    print("Stop with Ctrl+C", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server...", flush=True)
    finally:
        udp_server.shutdown()
        udp_thread.join()


if __name__ == "__main__":
    main()
