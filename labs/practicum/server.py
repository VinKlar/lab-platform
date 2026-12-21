"""Учебный сервер практикума по SQL.

Веб-часть: страницы практик, SQL-лаборатория и раздача статики.
Запускается платформой (hub.py) на порту 8010; работы не принимает.
"""

import argparse
import json
import sqlite3
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore

import lab

ROOT = Path(__file__).resolve().parent
MODULES = (
    ("Основы хранилищ и моделирование", ("Почему отчёты расходятся", "От бизнес-вопроса к архитектуре данных", "Зерно и измерения", "Модель своей системы")),
    ("Интеграция, качество данных и BI", ("Путь события", "Дубли и опоздания", "Метрики и витрина", "Разбор показателя")),
    ("Интеллектуальный анализ", ("Данные для рекомендаций", "Интеллектуальный компонент", "Оценка рекомендаций", "Анализ ошибок")),
    ("Архитектура и защита", ("Конвейер и отказ", "Надёжность и доступ", "Архитектурное ревью", "Защита")),
)


def page(title, body):
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · Практикум</title><link rel="stylesheet" href="/style.css">
<header><nav><a href="/">Практикум ДПВ</a></nav></header>
<main>{body}</main></html>"""


def table(headers, rows):
    head = "".join(f"<th scope='col'>{escape(v)}</th>" for v in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in row) + "</tr>" for row in rows)
    return f'<div class="table"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def editor_block():
    return """<section><h2>SQL-лаборатория</h2>
<p>Учебная база SQLite содержит 24 000 заказов за весь 2026 год и связанные платежи и возвраты.
Фильтруйте каждую операцию по её дате. Некоторые платежи и возвраты по декабрьским заказам переходят на январь.
Запросы на чтение выполняются на сервере. Результаты отображаются в блоке с прокруткой.</p>
<details><summary>Словарь данных</summary>
<ul>
<li><code>orders</code> — order_id (ключ), ordered_on (дата), channel (канал), amount_rub (сумма).</li>
<li><code>payment_export</code> — row_id (строка выгрузки), payment_id (операция), order_id (ссылка на заказ),
paid_on (дата оплаты), status (success или failed), amount_rub.</li>
<li><code>refunds</code> — refund_id (ключ), payment_id (ссылка на платёж), refunded_on (дата операции),
loaded_on (дата загрузки), amount_rub.</li>
</ul><p>Даты в формате ГГГГ-ММ-ДД. Суммы в целых рублях. Один payment_id может появиться в выгрузке несколько раз.</p></details>
<p class="toolbar"><button type="button" data-preview="orders">Заказы</button>
<button type="button" data-preview="payment_export">Платежи</button>
<button type="button" data-preview="refunds">Возвраты</button></p>
<label>Ваш SQL<textarea id="sql" rows="8" spellcheck="false" placeholder="Напишите запрос для проверки своей гипотезы"></textarea></label>
<p class="toolbar"><button type="button" id="run">Выполнить SQL</button>
<button type="button" id="export" disabled>Скачать CSV</button></p>
<p id="query-status" role="status"></p><div id="results" class="table query-results" tabindex="0" role="region" aria-label="Результаты SQL-запроса"></div></section>"""


def practice():
    return """<a href="/module/1">Модуль 1</a><p class="tag">Практика 01 · 90 минут</p>
<h1>Почему отчёты расходятся</h1>
<p class="lead">Интернет-магазин сверяет отчёты за 16–22 ноября 2026 года.
Проверьте, как на итог влияют неоплаченные заказы, дубли и опоздавшие возвраты.</p>
""" + editor_block() + """
<section><h2>Задание для команды</h2><ol>
<li>Посчитайте сумму заказов за отчётную неделю по дате оформления. Сравните каналы продаж.</li>
<li>Найдите повторы идентификаторов успешных платежей. Сравните суммы по исходной выгрузке и по уникальным операциям за неделю.</li>
<li>Посчитайте чистые поступления. Из суммы уникальных успешных платежей за неделю вычтите возвраты по дате операции. Покажите обе суммы и итог.</li>
<li>Найдите заказы недели без успешной оплаты до её конца. Опишите, чем неоплаченный заказ отличается от заказа, оплаченного позднее.</li>
<li>Сравните итог отчёта на конец 22 ноября с итогом после загрузки всех возвратов за неделю.
Для первого расчёта считайте данные платежей доступными и используйте только возвраты с loaded_on до 23 ноября.</li>
</ol><p>Зафиксируйте свои SQL-запросы, результаты и схему пути данных. На схеме отметьте источник, очистку, хранилище и отчёт.</p></section>"""


def practice_two():
    return """<a href="/module/1">Модуль 1</a><p class="tag">Практика 02</p>
<h1>От бизнес-вопроса к архитектуре данных</h1>
<p class="lead">Определите показатель, проверьте его на данных магазина и примените тот же подход к системе, которую будете разбирать на защите.</p>
<section><h2>1. Сравните каналы магазина</h2>
<p>По какому каналу выше доля заказов, успешно оплаченных в течение двух дней после оформления?</p>
<ol>
<li>Отберите заказы ноября 2026 года по дате оформления. Каждый заказ входит в знаменатель своего канала один раз.</li>
<li>Найдите первую успешную оплату каждого заказа. Используйте MIN по дате платежа и сохраните заказы без оплаты через LEFT JOIN. Дубли в выгрузке не должны увеличивать число заказов.</li>
<li>Считайте заказ вовремя оплаченным, если дата первой успешной оплаты отстоит от даты оформления на 0, 1 или 2 календарных дня. Даты оплаты могут выходить за границу ноября. В SQLite разницу дат можно вычислить через julianday.</li>
<li>Выведите для каждого канала число заказов, число вовремя оплаченных и процент. Проверьте, что числитель не превышает знаменатель. Сформулируйте вывод по результату.</li>
<li>Опишите путь показателя от заказов и платёжной выгрузки до отчёта. Укажите ключ связи и объясните, как получить одну строку на заказ.</li>
</ol></section>
""" + editor_block() + """
<section><h2>2. Выберите систему для защиты</h2>
<p>Выберите один сценарий реального сервиса. Например, у службы доставки можно изучать долю доставок в обещанный срок и оценку риска опоздания.</p>
<ol>
<li>Назовите систему, сценарий, пользователя показателя и решение, которое он принимает.</li>
<li>Определите показатель. Укажите числитель, знаменатель, период и дату, по которой отбираются события.</li>
<li>Нарисуйте или опишите путь данных от событий до отчёта. Для каждого источника укажите нужные поля и ключ связи.</li>
<li>Приложите ссылку на публичный технический источник. Укажите один факт, который он подтверждает, и отдельно обозначьте свои предположения.</li>
<li>Предложите интеллектуальную задачу на этих данных. Укажите входные данные, ожидаемый результат и кто им воспользуется.</li>
</ol><p>Подготовьте SQL и таблицу результатов по магазину, описание выбранной системы и схему. Схему можно дать текстом или файлом.</p></section>"""


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, content_type="text/html; charset=utf-8", headers=None):
        body = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/style.css", "/lab.js"):
            mime = "text/css" if path.endswith("css") else "text/javascript"
            self.send(200, (ROOT / path[1:]).read_bytes(), mime + "; charset=utf-8")
        elif path == "/":
            modules = "".join(f'<a class="card" href="/module/{i}"><span class="tag">Модуль {i}</span><h2>{name}</h2><p>4 практики</p></a>'
                              for i, (name, _) in enumerate(MODULES, 1))
            self.send(200, page("Главная", '<p class="tag">Учебный курс</p><h1>Хранилища данных<br>и интеллектуальные ИС</h1>'
                                '<p class="lead">Задания для работы в аудитории</p><div class="grid">' + modules + "</div>"))
        elif path in {f"/module/{i}" for i in range(1, 5)}:
            index = int(path[-1]) - 1
            name, practices = MODULES[index]
            links = "".join(f'<a class="card" href="/practice/{number}"><span class="tag">Практика {number:02}</span>'
                            f'<h2>{title}</h2><p>{"Задание открыто" if number <= 2 else "Готовится"}</p></a>'
                            for number, title in enumerate(practices, index * 4 + 1))
            self.send(200, page(name, f'<a href="/">Все модули</a><p class="tag">Модуль {index + 1}</p>'
                                f'<h1>{name}</h1><div class="grid">{links}</div>'))
        elif path in {f"/practice/{i}" for i in range(1, 17)}:
            number = int(path.rsplit("/", 1)[1])
            module, offset = divmod(number - 1, 4)
            title = MODULES[module][1][offset]
            body = practice() if number == 1 else practice_two() if number == 2 else (
                f'<a href="/module/{module + 1}">Модуль {module + 1}</a><p class="tag">Практика {number:02}</p>'
                f'<h1>{title}</h1><p>Задание готовится.</p>')
            self.send(200, page(title, body))
        else:
            self.send(404, page("Страница не найдена", '<h1>Страница не найдена</h1><a href="/">На главную</a>'))

    def do_POST(self):
        if self.path != "/query":
            self.send(404, "Маршрут не найден", "text/plain; charset=utf-8")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 12_000:
                raise ValueError()
            sql = json.loads(self.rfile.read(length))["sql"]
            if not isinstance(sql, str) or not 0 < len(sql.strip()) <= 6000:
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            self.send(400, "Введите один SQL-запрос до 6 000 символов.", "text/plain; charset=utf-8")
            return
        if not self.server.query_slots.acquire(blocking=False):
            self.send(429, "Лаборатория занята. Повторите запрос через несколько секунд.", "text/plain; charset=utf-8")
            return
        try:
            result = lab.query(self.server.lab_snapshot, sql)
            self.send(200, json.dumps(result, ensure_ascii=False, default=str), "application/json; charset=utf-8")
        except sqlite3.Error as error:
            self.send(400, f"SQLite: {error}", "text/plain; charset=utf-8")
        finally:
            self.server.query_slots.release()


def main():
    parser = argparse.ArgumentParser(description="Практикум по SQL")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host, args.port), Handler) as server:
        server.lab_snapshot = lab.dataset()
        server.query_slots = BoundedSemaphore(8)
        print(f"SQL-практикум: http://{args.host}:{args.port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
