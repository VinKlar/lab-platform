-- PostgreSQL. Выполните в учебной базе. Для повторного запуска откройте новое соединение.
-- Временные таблицы доступны до отключения от текущей SQL-сессии.
BEGIN;
CREATE TEMP TABLE lab_orders (
    order_id text PRIMARY KEY, ordered_on date NOT NULL, amount_rub numeric(12,2) NOT NULL
);
CREATE TEMP TABLE lab_payment_export (
    export_row_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    payment_id text NOT NULL, order_id text NOT NULL, paid_on date NOT NULL,
    amount_rub numeric(12,2) NOT NULL
);
CREATE TEMP TABLE lab_refunds (
    refund_id text PRIMARY KEY, payment_id text NOT NULL, refunded_on date NOT NULL,
    amount_rub numeric(12,2) NOT NULL
);
INSERT INTO lab_orders VALUES
    ('O101','2026-11-16',1500), ('O102','2026-11-17',1000),
    ('O103','2026-11-19',500), ('O104','2026-11-22',500);
INSERT INTO lab_payment_export (payment_id, order_id, paid_on, amount_rub) VALUES
    ('P201','O101','2026-11-16',1500), ('P202','O102','2026-11-17',1000),
    ('P202','O102','2026-11-17',1000), ('P203','O103','2026-11-19',500),
    ('P204','O104','2026-11-23',500);
INSERT INTO lab_refunds VALUES
    ('R301','P203','2026-11-21',500), ('R302','P201','2026-11-24',300);
COMMIT;
