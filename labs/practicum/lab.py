import random
import sqlite3
import time
from contextlib import closing
from datetime import date, timedelta

TABLES = {
    "orders": "order_id, ordered_on, channel, amount_rub",
    "payment_export": "row_id, payment_id, order_id, paid_on, status, amount_rub",
    "refunds": "refund_id, payment_id, refunded_on, loaded_on, amount_rub",
}


def dataset():
    rng = random.Random(42)
    start = date(2026, 10, 1)
    orders, payments, refunds = [], [], []
    for number in range(1, 24001):
        if number <= 3600:
            ordered = start + timedelta(days=rng.randrange(56))
        else:
            # Keep the original October–November sample and its reference totals.
            day = rng.randrange(309)
            if day >= 273:
                day += 56
            ordered = date(2026, 1, 1) + timedelta(days=day)
        amount = rng.randrange(5, 181) * 50
        orders.append((number, ordered.isoformat(), rng.choice(("web", "app", "store")), amount))
        if rng.random() < .12:
            continue
        paid = ordered + timedelta(days=rng.randrange(4))
        status = "failed" if rng.random() < .08 else "success"
        row = (number, number, paid.isoformat(), status, amount)
        payments.append(row)
        if rng.random() < .07:
            payments.append(row)
        if status == "success" and rng.random() < .10:
            refunded = paid + timedelta(days=rng.randrange(1, 8))
            loaded = refunded + timedelta(days=rng.choice((0, 0, 0, 1, 4)))
            refunds.append((number, number, refunded.isoformat(), loaded.isoformat(), amount // 2))
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE orders (order_id INTEGER PRIMARY KEY, ordered_on TEXT, channel TEXT, amount_rub INTEGER);
            CREATE TABLE payment_export (row_id INTEGER PRIMARY KEY, payment_id INTEGER,
                order_id INTEGER, paid_on TEXT, status TEXT, amount_rub INTEGER);
            CREATE TABLE refunds (refund_id INTEGER PRIMARY KEY, payment_id INTEGER,
                refunded_on TEXT, loaded_on TEXT, amount_rub INTEGER);
        """)
        db.executemany("INSERT INTO orders VALUES (?, ?, ?, ?)", orders)
        db.executemany("INSERT INTO payment_export VALUES (NULL, ?, ?, ?, ?, ?)", payments)
        db.executemany("INSERT INTO refunds VALUES (?, ?, ?, ?, ?)", refunds)
        db.commit()
        return "\n".join(db.iterdump())


FUNCTIONS = set("abs avg coalesce count date datetime dense_rank first_value group_concat ifnull iif "
                "instr julianday lag last_value lead length lower ltrim max min nullif printf rank "
                "replace round row_number rtrim strftime substr sum total trim typeof upper".split())


def authorize(action, arg, detail, database, source):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and arg in TABLES:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and detail.lower() in FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def query(snapshot, sql):
    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript(snapshot)
        db.execute("PRAGMA query_only = ON")
        if hasattr(db, "setlimit"):
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16_384)
        db.set_authorizer(authorize)
        deadline = time.monotonic() + 0.6
        db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
        cursor = db.execute(sql)
        rows = cursor.fetchmany(50_001)
        if len(rows) > 50_000:
            raise sqlite3.OperationalError("Запрос вернул больше 50 000 строк. Уточните условия выборки.")
        return dict(columns=[column[0] for column in cursor.description], rows=rows)
