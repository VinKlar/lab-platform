#!/usr/bin/env python3
"""Локальная платформа практик.

Пульт запуска учебных серверов и методичка. Запускается на ноутбуке
преподавателя, сам поднимает практикумы и показывает адрес для группы.
Только стандартная библиотека Python.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import md

ROOT = Path(__file__).resolve().parent
UI_DIR = ROOT / "ui"
DOCS_DIR = ROOT / "docs"
DATA_DIR = ROOT / "data"
SETTINGS_FILE = DATA_DIR / "settings.json"

HUB_PORT = 8090
PORTAL_PORT = 8091
VERSION = "1.0"
PORTAL_OK = True

VIRTUAL_HINTS = (
    "vethernet", "wsl", "hyper-v", "virtualbox", "vmware", "radmin", "vpn",
    "tap", "tun", "bluetooth", "loopback", "default switch", "hamachi",
    "zerotier", "tailscale", "docker", "openvpn", "wireguard",
)

LOG_LOCK = threading.Lock()
LOG_SEQ = 0
LOG = deque(maxlen=4000)
_IP_CACHE = {"at": 0.0, "value": []}
_QR_CACHE = {}


def log_line(lab, text):
    global LOG_SEQ
    with LOG_LOCK:
        LOG_SEQ += 1
        LOG.append({
            "seq": LOG_SEQ,
            "time": datetime.now().strftime("%H:%M:%S"),
            "lab": lab,
            "text": text.rstrip(),
        })


def port_busy(port, host="127.0.0.1"):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.4)
        return probe.connect_ex((host, port)) == 0


class Lab:
    """Учебный сервер, которым управляет платформа."""

    def __init__(self, key, title, note, detail, port, cwd, argv, health, udp=()):
        self.key = key
        self.title = title
        self.note = note
        self.detail = detail
        self.port = port
        self.cwd = cwd
        self.argv = argv
        self.health = health
        self.udp = udp
        self.lock = threading.Lock()
        self.proc = None
        self.started_at = None
        self.error = ""
        self.stopping = False

    def state(self):
        if self.proc is None:
            return "stopped"
        if self.proc.poll() is None:
            return "running"
        return "failed"

    def uptime(self):
        if self.state() != "running" or not self.started_at:
            return 0
        return int(time.time() - self.started_at)

    def start(self):
        with self.lock:
            if self.state() == "running":
                return True
            self.error = ""
            if self.proc is not None and self.proc.poll() is not None:
                self.proc = None
            if port_busy(self.port):
                self.error = f"Порт {self.port} занят другой программой. Освободите его и повторите."
                log_line(self.key, self.error)
                return False
            environment = os.environ.copy()
            environment["PYTHONUNBUFFERED"] = "1"
            environment["PYTHONIOENCODING"] = "utf-8"
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            try:
                self.proc = subprocess.Popen(
                    [sys.executable, "-u", *self.argv],
                    cwd=self.cwd, env=environment,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    creationflags=flags,
                )
            except OSError as error:
                self.error = f"Не удалось запустить сервер: {error}"
                log_line(self.key, self.error)
                return False
            self.started_at = time.time()
            self.stopping = False
            log_line(self.key, f"Запуск: порт {self.port}")
            threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()

        if not self._wait_ready(12):
            with self.lock:
                if self.state() == "failed":
                    self.error = "Сервер завершился при запуске. Смотрите журнал ниже."
                elif self.state() == "running":
                    self.error = f"Сервер не ответил за 12 секунд на порту {self.port}."
                if self.state() == "running":
                    self.stop()
            return False
        self.error = ""
        log_line(self.key, "Сервер готов")
        return True

    def _pump(self, proc):
        stream = proc.stdout
        if stream is None:
            return
        for raw in iter(stream.readline, b""):
            text = raw.decode("utf-8", "replace")
            if text.strip():
                log_line(self.key, text)
        try:
            code = proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            code = proc.poll()
        if not self.stopping:
            log_line(self.key, f"Сервер завершился сам (код {code})")
            if not self.error:
                self.error = f"Сервер завершился (код {code}). Смотрите журнал."

    def _wait_ready(self, timeout):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc is None or self.proc.poll() is not None:
                return False
            try:
                with urlopen(f"http://127.0.0.1:{self.port}{self.health}", timeout=1.5) as response:
                    if response.status < 500:
                        return True
            except (URLError, OSError, ValueError):
                pass
            time.sleep(0.3)
        return False

    def stop(self):
        with self.lock:
            proc = self.proc
            self.proc = None
            self.started_at = None
            self.stopping = True
        if proc is None:
            return
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=6)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                except OSError:
                    pass
        log_line(self.key, "Остановлен")


LABS = (
    Lab(
        key="sql",
        title="Практикум по SQL",
        note="Учебная база магазина и SQL-лаборатория. Студентам нужен только браузер.",
        detail="4 модуля · 24 000 заказов · SQLite",
        port=8010,
        cwd=ROOT / "labs" / "practicum",
        argv=("server.py", "--host", "0.0.0.0", "--port", "8010"),
        health="/",
    ),
    Lab(
        key="net",
        title="Сетевой практикум",
        note="HTTP-сценарии для Wireshark, UDP-поток и симулятор коммутатора.",
        detail="Wireshark + Npcap · UDP 8081–8082",
        port=8080,
        cwd=ROOT / "labs" / "network",
        argv=("lab_server.py", "--host", "0.0.0.0", "--port", "8080"),
        health="/api/ping",
        udp=(8081, 8082),
    ),
)
LABS_BY_KEY = {lab.key: lab for lab in LABS}


# --- сеть и адрес для группы -------------------------------------------------


def _adapter_map():
    """Сопоставляет IPv4 и имя сетевого подключения средствами ОС."""
    mapping = {}
    try:
        if os.name == "nt":
            result = subprocess.run(["ipconfig"], capture_output=True, text=True,
                                    errors="replace", timeout=6, check=False)
            adapter = ""
            for line in result.stdout.splitlines():
                if not line.strip():
                    continue
                if not line.startswith((" ", "\t")):
                    adapter = line.strip().rstrip(":") or adapter
                    continue
                if "IPv4" in line:
                    found = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", line)
                    if found:
                        mapping[found.group(1)] = adapter
        else:
            result = subprocess.run(["ip", "-o", "-4", "addr"], capture_output=True,
                                    text=True, errors="replace", timeout=6, check=False)
            for line in result.stdout.splitlines():
                fields = line.split()
                if len(fields) < 4 or "inet" not in fields:
                    continue
                adapter = fields[1].rstrip(":")
                address = fields[fields.index("inet") + 1].split("/")[0]
                mapping[address] = adapter
    except (OSError, subprocess.SubprocessError):
        pass
    return mapping


def _score(address, adapter):
    if address.startswith(("127.", "0.", "169.254.")):
        return -1
    try:
        if not ipaddress.ip_address(address).is_private:
            return -1
    except ValueError:
        return -1
    score = 10 if any(hint in adapter.lower() for hint in VIRTUAL_HINTS) else 100
    if address.startswith("192.168."):
        score += 30
    elif address.startswith("10."):
        score += 20
    elif re.match(r"172\.(1[6-9]|2\d|3[01])\.", address):
        score += 10
    return score


def ip_candidates(ttl=8.0):
    now = time.time()
    if _IP_CACHE["value"] and now - _IP_CACHE["at"] < ttl:
        return [dict(item) for item in _IP_CACHE["value"]]
    found = {}
    for target in ("192.168.255.255", "10.255.255.255", "8.8.8.8"):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect((target, 9))
                found.setdefault(probe.getsockname()[0], "")
        except OSError:
            pass
    try:
        for address in socket.gethostbyname_ex(socket.gethostname())[2]:
            found.setdefault(address, "")
    except OSError:
        pass
    adapters = _adapter_map()
    candidates = []
    for address, adapter_name in found.items():
        adapter = adapters.get(address) or adapter_name or "неизвестное подключение"
        score = _score(address, adapter)
        if score >= 0:
            candidates.append({"ip": address, "adapter": adapter, "score": score})
    candidates.sort(key=lambda item: (-item["score"], item["ip"]))
    _IP_CACHE["at"] = now
    _IP_CACHE["value"] = [dict(item) for item in candidates]
    return candidates


def load_settings():
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(settings):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")


def current_ip():
    candidates = ip_candidates()
    preferred = load_settings().get("ip")
    for candidate in candidates:
        if candidate["ip"] == preferred:
            return candidate, candidates
    return (candidates[0] if candidates else None), candidates


def qr_svg(text):
    if not text:
        return ""
    if text in _QR_CACHE:
        return _QR_CACHE[text]
    try:
        import cv2  # необязательная зависимость: QR-код для группы
    except ImportError:
        return ""
    try:
        matrix = cv2.QRCodeEncoder_create().encode(text)
    except Exception:
        return ""
    quiet = 4
    size = len(matrix) + quiet * 2
    dark = []
    for y, row in enumerate(matrix):
        for x, value in enumerate(row):
            if value < 128:
                dark.append(f"M{x + quiet} {y + quiet}h1v1h-1z")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" '
        f'role="img" aria-label="QR-код с адресом для группы" shape-rendering="crispEdges">'
        f'<rect width="{size}" height="{size}" fill="#fff"/>'
        f'<path d="{"".join(dark)}" fill="#12233a"/></svg>'
    )
    _QR_CACHE[text] = svg
    return svg


# --- методичка ---------------------------------------------------------------

DOCS = (
    ("quickstart", "Краткая инструкция", "Одна страница: запуск, адрес, порты, частые сбои"),
    ("start", "Запуск платформы", "Первый запуск, порты, адрес для группы, брандмауэр"),
    ("audience", "Подготовка аудитории", "Что установить и как проверить сеть до занятия"),
    ("lesson", "Ход занятия", "Тайминг на 90 минут и порядок работы"),
    ("network", "Сетевой практикум", "Wireshark, UDP-поток, коммутатор, ALT Linux"),
    ("sql-practice-01", "Практика 1. Отчёты и SQL", "Методические указания к SQL-практике"),
    ("troubleshooting", "Если что-то не работает", "Симптомы, причины и решения"),
)
DOCS_BY_SLUG = {slug: (title, note) for slug, title, note in DOCS}


def docs_index():
    cards = []
    for slug, title, note in DOCS:
        cards.append(
            f'<a class="card doc-card" href="/docs/{slug}"><h2>{escape(title)}</h2>'
            f'<p>{escape(note)}</p><span class="more">Открыть →</span></a>'
        )
    return "".join(cards)


def doc_page(slug):
    title, _ = DOCS_BY_SLUG[slug]
    source = DOCS_DIR / f"{slug}.md"
    if not source.is_file():
        return None
    text = source.read_text(encoding="utf-8")
    text = re.sub(r"\A\s*#\s+.+\n", "", text, count=1)
    body = md.render(text)
    pdf = DOCS_DIR / f"{slug}.pdf"
    pdf_link = f'<a class="btn ghost" href="/docs/{slug}.pdf">Скачать PDF</a>' if pdf.is_file() else ""
    return f"""<p class="crumbs"><a href="/docs">← Методичка</a></p>
<article class="doc">
<h1>{escape(title)}</h1>
<p class="doc-actions"><button type="button" class="btn ghost" onclick="window.print()">Печать</button>{pdf_link}</p>
{body}
</article>"""


# --- страницы ----------------------------------------------------------------


def layout(title, body):
    return f"""<!doctype html>
<html lang="ru" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} · Платформа практик</title>
<link rel="stylesheet" href="/style.css">
<script src="/app.js" defer></script>
</head>
<body>
<header class="top">
  <a class="brand" href="/"><span class="brand-mark" aria-hidden="true"></span>Платформа практик</a>
  <nav>
    <a href="/" class="nav-link">Пульт</a>
    <a href="/docs" class="nav-link">Методичка</a>
    <button type="button" class="theme-toggle" data-theme-toggle aria-pressed="false">Тёмная тема</button>
  </nav>
</header>
<main>
{body}
</main>
<footer class="foot">
  <span>Локальная платформа практик · версия {VERSION}</span>
  <span>Python {sys.version_info.major}.{sys.version_info.minor} · без внешних зависимостей</span>
</footer>
</body></html>"""


def lab_card(lab):
    states = {"running": ("Работает", "ok"), "stopped": ("Остановлен", "idle"), "failed": ("Ошибка", "bad")}
    label, tone = states.get(lab.state(), ("Неизвестно", "idle"))
    udp = f'<span>UDP {", ".join(str(port) for port in lab.udp)}</span>' if lab.udp else ""
    return f"""<article class="lab" data-lab="{lab.key}">
  <header class="lab-head">
    <div>
      <h2>{escape(lab.title)}</h2>
      <p class="lab-note">{escape(lab.note)}</p>
    </div>
    <span class="pill {tone}" data-role="state">{label}</span>
  </header>
  <p class="meta"><span>TCP <code>{lab.port}</code></span>{udp}<span data-role="uptime"></span></p>
  <p class="lab-detail">{escape(lab.detail)}</p>
  <div class="actions">
    <button type="button" class="btn primary" data-act="start">Запустить</button>
    <a class="btn primary" data-role="open" href="#" target="_blank" rel="noopener" hidden>Открыть</a>
    <button type="button" class="btn" data-act="restart" hidden>Перезапустить</button>
    <button type="button" class="btn" data-act="stop" hidden>Остановить</button>
  </div>
  <p class="lab-error" data-role="error" role="status"></p>
</article>"""


def dashboard():
    candidate, candidates = current_ip()
    address = f"http://{candidate['ip']}:{PORTAL_PORT}/" if candidate and PORTAL_OK else ""
    options = "".join(
        f'<option value="{escape(item["ip"])}"{" selected" if candidate and item["ip"] == candidate["ip"] else ""}>'
        f'{escape(item["ip"])} — {escape(item["adapter"])}</option>'
        for item in candidates
    )
    if not candidates:
        options = '<option value="">Сеть не найдена</option>'
    warning = ""
    if not PORTAL_OK:
        warning = ('<p class="warning">Порт 8091 занят другой программой: страница для студентов не запущена. '
                   'Освободите порт и перезапустите платформу.</p>')
    elif not candidate:
        warning = ('<p class="warning">Не удалось определить сетевой адрес. Подключите ноутбук к сети '
                   'или проверьте настройки адаптера.</p>')
    return f"""<section class="hero">
  <div class="hero-main">
    <p class="eyebrow">Адрес для группы</p>
    <p class="address" id="address">{escape(address) or "—"}</p>
    <p class="hint">Откройте этот адрес на телефоне или компьютере в той же сети. QR-код можно показать на проекторе.</p>
    <div class="hero-controls">
      <label class="select-label">Сетевое подключение
        <select id="ip-select">{options}</select>
      </label>
      <button type="button" class="btn" data-copy>Скопировать адрес</button>
      <button type="button" class="btn ghost" data-selftest>Проверить адрес</button>
    </div>
    <p class="selftest" id="selftest" role="status"></p>
    {warning}
  </div>
  <div class="qr" id="qr">{qr_svg(address) if address else ''}</div>
</section>

<section class="section">
  <div class="section-head">
    <h2>Учебные серверы</h2>
    <div class="actions">
      <button type="button" class="btn primary" data-bulk="start">Запустить всё</button>
      <button type="button" class="btn" data-bulk="stop">Остановить всё</button>
    </div>
  </div>
  <div class="labs">
    {"".join(lab_card(lab) for lab in LABS)}
  </div>
</section>

<section class="section">
  <div class="section-head">
    <h2>Журнал</h2>
    <div class="log-tools">
      <label class="inline">Показывать
        <select id="log-filter">
          <option value="all">все серверы</option>
          <option value="sql">SQL</option>
          <option value="net">сеть</option>
        </select>
      </label>
      <button type="button" class="btn ghost" data-clear-log>Очистить вид</button>
    </div>
  </div>
  <pre class="log" id="log" aria-live="polite" tabindex="0"></pre>
  <p class="hint">Журнал показывает, что происходит на серверах: запросы студентов, ошибки запуска и остановки.</p>
</section>"""


def portal_page(host):
    base = host.split(":")[0] or "127.0.0.1"
    cards = []
    for lab in LABS:
        state = lab.state()
        note = "работает" if state == "running" else "сервер выключен — обратитесь к преподавателю"
        cards.append(f"""<a class="card" href="http://{escape(base)}:{lab.port}/">
  <h2>{escape(lab.title)}</h2>
  <p>{escape(lab.note)}</p>
  <span class="state {'ok' if state == 'running' else 'idle'}">{escape(note)}</span>
</a>""")
    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Практики · адрес для группы</title>
<style>
  * {{ box-sizing: border-box }}
  body {{ margin: 0; min-height: 100vh; background: #eef3f8; color: #122338;
         font: 1rem/1.55 system-ui, sans-serif; display: flex; flex-direction: column }}
  main {{ width: min(900px, 92%); margin: 3rem auto; flex: 1 }}
  h1 {{ font-size: clamp(1.8rem, 5vw, 2.8rem); line-height: 1.15; letter-spacing: -.03em; margin: .3rem 0 1rem }}
  .eyebrow {{ color: #07537d; font-weight: 700; margin: 0 }}
  .lead {{ max-width: 60ch; color: #45586c }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr)); gap: 1rem; margin-top: 2rem }}
  .card {{ display: flex; flex-direction: column; gap: .4rem; background: #fff; border: 1px solid #dae4ec;
           border-radius: 14px; padding: 1.4rem; text-decoration: none; color: inherit }}
  .card:hover, .card:focus-visible {{ border-color: #07537d; background: #f8fcff }}
  .card h2 {{ margin: 0; font-size: 1.3rem }}
  .card p {{ margin: 0; color: #45586c }}
  .card::after {{ content: "Открыть →"; margin-top: .8rem; font-weight: 700; color: #7fb8e6; text-decoration: none; }}
  .state {{ font-size: .9rem; font-weight: 600 }}
  .state.ok {{ color: #1a7f4b }}
  .state.idle {{ color: #b26a00 }}
  footer {{ padding: 1.2rem; text-align: center; color: #5b6b7c; font-size: .9rem }}
  @media (prefers-color-scheme: dark) {{
    body {{ background: #0e1826; color: #e8eef6 }}
    .card {{ background: #16202e; border-color: #2a3a4d }}
    .card:hover {{ background: #1b2838; border-color: #5f9ac8 }}
    .lead, .card p, footer {{ color: #9fb0c3 }}
    .card::after {{ color: #8dc4ea }}
  }}
</style>
</head>
<body>
<main>
  <p class="eyebrow">Практики</p>
  <h1>Выберите практикум</h1>
  <p class="lead">Страницы открываются в браузере. Для сетевого практикума понадобятся Wireshark и Npcap,
  для SQL-практикума — только браузер.</p>
  <div class="grid">{"".join(cards)}</div>
</main>
<footer>Локальная платформа практик · серверы запускает преподаватель</footer>
</body></html>"""


# --- HTTP-обработчики --------------------------------------------------------


class HubHandler(BaseHTTPRequestHandler):
    server_version = "LabPlatform/" + VERSION

    def send(self, status, body, content_type="text/html; charset=utf-8", headers=None):
        payload = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            self.close_connection = True

    def local_only(self):
        address = ipaddress.ip_address(self.client_address[0])
        if address.is_loopback:
            return True
        self.send(403, "<h1>403</h1><p>Пульт платформы открывается только на ноутбуке преподавателя. "
                       "Студентам передайте адрес страницы практик.</p>")
        return False

    def do_GET(self):
        if not self.local_only():
            return
        path = self.path.split("?", 1)[0]
        if path == "/":
            self.send(200, layout("Пульт", dashboard()))
        elif path == "/docs":
            self.send(200, layout("Методичка", '<p class="eyebrow">Материалы</p><h1>Методичка</h1>'
                                  '<p class="lead">Запуск, подготовка аудитории, ход занятия и разбор проблем.</p>'
                                  f'<div class="docs-grid">{docs_index()}</div>'))
        elif path.startswith("/docs/"):
            self.doc_route(path)
        elif path in ("/style.css", "/app.js"):
            file = UI_DIR / path[1:]
            mime = "text/css" if path.endswith("css") else "text/javascript"
            self.send(200, file.read_bytes(), f"{mime}; charset=utf-8")
        elif path == "/api/state":
            self.send(200, json.dumps(self.state_payload(), ensure_ascii=False), "application/json; charset=utf-8")
        elif path == "/api/logs":
            self.logs_route()
        elif path == "/favicon.ico":
            self.send(204, b"", "image/x-icon")
        else:
            self.send(404, layout("Не найдено", '<h1>Страница не найдена</h1><p><a href="/">На пульт</a></p>'))

    def doc_route(self, path):
        name = path[len("/docs/"):]
        if name.endswith(".pdf"):
            slug = name[:-4]
            file = DOCS_DIR / f"{slug}.pdf"
            if slug in DOCS_BY_SLUG and file.is_file():
                self.send(200, file.read_bytes(), "application/pdf",
                          {"Content-Disposition": f'inline; filename="{slug}.pdf"'})
                return
            self.send(404, "PDF не найден", "text/plain; charset=utf-8")
            return
        if name in DOCS_BY_SLUG:
            body = doc_page(name)
            if body:
                self.send(200, layout(DOCS_BY_SLUG[name][0], body))
                return
        self.send(404, layout("Не найдено", '<h1>Материал не найден</h1><p><a href="/docs">К методичке</a></p>'))

    def state_payload(self):
        candidate, candidates = current_ip()
        host = candidate["ip"] if candidate else "127.0.0.1"
        portal = f"http://{host}:{PORTAL_PORT}/" if PORTAL_OK else None
        labs = []
        for lab in LABS:
            labs.append({
                "key": lab.key,
                "title": lab.title,
                "port": lab.port,
                "state": lab.state(),
                "pid": lab.proc.pid if lab.state() == "running" and lab.proc else None,
                "uptime": lab.uptime(),
                "url": f"http://{host}:{lab.port}/",
                "local_url": f"http://localhost:{lab.port}/",
                "error": lab.error,
                "udp": list(lab.udp),
            })
        return {
            "version": VERSION,
            "ip": candidate["ip"] if candidate else None,
            "portal": portal,
            "qr": qr_svg(portal) if candidate and portal else "",
            "candidates": [{"ip": item["ip"], "adapter": item["adapter"]} for item in candidates],
            "labs": labs,
        }

    def logs_route(self):
        query = self.path.split("?", 1)[1] if "?" in self.path else ""
        after = 0
        for chunk in query.split("&"):
            if chunk.startswith("after="):
                try:
                    after = int(chunk[6:])
                except ValueError:
                    after = 0
        with LOG_LOCK:
            lines = [line for line in LOG if line["seq"] > after]
            latest = LOG_SEQ
        self.send(200, json.dumps({"seq": latest, "lines": lines}, ensure_ascii=False),
                  "application/json; charset=utf-8")

    def do_POST(self):
        if not self.local_only():
            return
        path = self.path.split("?", 1)[0]
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > 4096:
            self.send(413, "Слишком большой запрос", "text/plain; charset=utf-8")
            return
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self.send(400, "Ожидается JSON", "text/plain; charset=utf-8")
            return
        if self.headers.get("X-Platform") != "1":
            self.send(403, "Нет заголовка платформы", "text/plain; charset=utf-8")
            return

        if path == "/api/ip":
            address = str(payload.get("ip", ""))
            candidates = {item["ip"] for item in ip_candidates()}
            if address not in candidates:
                self.send(400, "Такого адреса нет среди найденных", "text/plain; charset=utf-8")
                return
            settings = load_settings()
            settings["ip"] = address
            save_settings(settings)
            self.send(200, json.dumps(self.state_payload(), ensure_ascii=False), "application/json; charset=utf-8")
            return

        if path == "/api/selftest":
            candidate, _ = current_ip()
            host = candidate["ip"] if candidate else "127.0.0.1"
            results = {}
            for name, port in (("portal", PORTAL_PORT), *((lab.key, lab.port) for lab in LABS)):
                results[name] = port_busy(port, host)
            self.send(200, json.dumps({"host": host, "ports": results}, ensure_ascii=False),
                      "application/json; charset=utf-8")
            return

        match = re.match(r"^/api/lab/([a-z]+)/(start|stop|restart)$", path)
        if match:
            lab = LABS_BY_KEY.get(match.group(1))
            if lab is None:
                self.send(404, "Нет такого сервера", "text/plain; charset=utf-8")
                return
            action = match.group(2)
            ok = True
            if action == "stop":
                lab.stop()
            elif action == "start":
                ok = lab.start()
            else:
                lab.stop()
                time.sleep(0.4)
                ok = lab.start()
            self.send(200 if ok else 400, json.dumps({"ok": ok, "state": self.state_payload()},
                                                     ensure_ascii=False), "application/json; charset=utf-8")
            return

        self.send(404, "Маршрут не найден", "text/plain; charset=utf-8")

    def log_message(self, fmt, *args):
        return


class PortalHandler(BaseHTTPRequestHandler):
    server_version = "LabPortal/" + VERSION

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            body = portal_page(self.headers.get("Host", f"127.0.0.1:{PORTAL_PORT}"))
            self.send_page(body)
        elif path == "/health":
            self.send_page("ok", "text/plain; charset=utf-8")
        else:
            self.send_page("Не найдено", "text/plain; charset=utf-8", status=404)

    def send_page(self, body, content_type="text/html; charset=utf-8", status=200):
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            self.close_connection = True

    def log_message(self, fmt, *args):
        return


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Локальная платформа практик")
    parser.add_argument("--no-autostart", action="store_true", help="не запускать практикумы при старте")
    parser.add_argument("--no-browser", action="store_true", help="не открывать браузер")
    args = parser.parse_args()

    global PORTAL_OK
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    candidate, _ = current_ip()
    print(f"Платформа практик {VERSION}", flush=True)
    print(f"Пульт:      http://localhost:{HUB_PORT}", flush=True)
    if candidate:
        print(f"Студентам:  http://{candidate['ip']}:{PORTAL_PORT}/", flush=True)
    else:
        print("Студентам:  сетевой адрес не найден, проверьте подключение", flush=True)

    if not args.no_autostart:
        for lab in LABS:
            print(f"Запуск «{lab.title}» на порту {lab.port}…", flush=True)
            if not lab.start():
                print(f"  {lab.error}", flush=True)

    portal = None
    try:
        portal = ThreadingHTTPServer(("0.0.0.0", PORTAL_PORT), PortalHandler)
    except OSError as error:
        PORTAL_OK = False
        print(f"Порт {PORTAL_PORT} занят: {error}. Страница для студентов не запущена.", flush=True)
    else:
        threading.Thread(target=portal.serve_forever, daemon=True).start()

    if not args.no_browser:
        threading.Thread(target=lambda: (time.sleep(0.8), webbrowser.open(f"http://localhost:{HUB_PORT}/")),
                         daemon=True).start()

    try:
        hub = ThreadingHTTPServer(("127.0.0.1", HUB_PORT), HubHandler)
    except OSError as error:
        print(f"Порт {HUB_PORT} занят: {error}. Закройте программу, которая его использует.", flush=True)
        if portal is not None:
            portal.shutdown()
            portal.server_close()
        for lab in LABS:
            lab.stop()
        sys.exit(1)

    print("Остановка: Ctrl+C или закройте это окно.", flush=True)
    try:
        hub.serve_forever()
    except KeyboardInterrupt:
        print("\nОстанавливаем серверы…", flush=True)
    finally:
        hub.server_close()
        if portal is not None:
            portal.shutdown()
            portal.server_close()
        for lab in LABS:
            lab.stop()


if __name__ == "__main__":
    main()
