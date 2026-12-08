"""Работа с PostgreSQL.

Здесь только SQL и транзакции. Этот модуль не читает csv и не решает,
куда переносить файлы: этим занимается run.py.

Почему отдельный файл:
- SQL не перемешивается с проверками csv;
- load_file() можно читать отдельно от CLI;
- проще тестировать базу.
"""

from __future__ import annotations

# dataclass описывает результат загрузки одного файла.
from dataclasses import dataclass

# groupby собирает подряд идущие строки одного чека.
from itertools import groupby

# Protocol нужен только для аннотации: базе нужны поля настроек,
# но импортировать Settings из run.py нельзя – получится цикл.
from typing import Protocol

# psycopg2 – драйвер PostgreSQL.
import psycopg2

# execute_values вставляет много строк одним запросом.
from psycopg2 import extras

# PGConnection – аннотация типа соединения.
from psycopg2.extensions import connection as PGConnection

# ParsedFile – проверенный файл из validation.py.
from validation import ParsedFile

# Ключ advisory lock. Пока один загрузчик держит ключ,
# второй не начнет работу.
LOCK_KEY = 730_202_612


class DatabaseSettings(Protocol):
    """Минимальный набор полей, который нужен для подключения.

    Так database.py не зависит от run.py и не возникает циклический импорт.
    """

    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str


@dataclass(frozen=True)
class LoadResult:
    """Что получилось при загрузке одного файла."""

    file_name: str
    rows_total: int
    rows_loaded: int
    receipts_loaded: int
    receipts_skipped: int
    duplicate_file: bool = False


def connect(settings: DatabaseSettings) -> PGConnection:
    """Открывает соединение с PostgreSQL."""
    return psycopg2.connect(
        host=settings.db_host,
        port=settings.db_port,
        dbname=settings.db_name,
        user=settings.db_user,
        password=settings.db_password,
    )


def acquire_lock(conn: PGConnection) -> bool:
    """Пытается взять advisory lock.

    False означает, что другой загрузчик уже работает.
    """
    # with conn, conn.cursor() управляет и транзакцией, и курсором.
    with conn, conn.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,))
        row = cur.fetchone()

    return bool(row and row[0])


def release_lock(conn: PGConnection) -> None:
    """Освобождает advisory lock."""
    with conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))


def ensure_cash_register(cur, shop_id: int, cash_id: int) -> None:
    """Заводит магазин и кассу, если их еще нет.

    Чеки ссылаются на кассу внешним ключом, поэтому справочники
    должны существовать до вставки чеков.
    """
    cur.execute(
        "INSERT INTO sales.shops (shop_id) VALUES (%s) ON CONFLICT DO NOTHING",
        (shop_id,),
    )
    cur.execute(
        "INSERT INTO sales.cash_registers (shop_id, cash_id) VALUES (%s, %s) "
        "ON CONFLICT DO NOTHING",
        (shop_id, cash_id),
    )


def insert_file_load(cur, parsed: ParsedFile, file_hash: str) -> int | None:
    """Регистрирует файл в журнале.

    None означает: файл с таким именем и хешем уже загружали.
    """
    cur.execute(
        """
        INSERT INTO etl.file_loads
            (file_name, file_hash, shop_id, cash_id, sale_date,
             rows_total, rows_loaded)
        VALUES (%s, %s, %s, %s, %s, %s, 0)
        ON CONFLICT (file_name, file_hash) DO NOTHING
        RETURNING id
        """,
        (
            parsed.path.name,
            file_hash,
            parsed.shop_id,
            parsed.cash_id,
            parsed.sale_date,
            len(parsed.rows),
        ),
    )

    row = cur.fetchone()
    return int(row[0]) if row else None


def load_file(conn: PGConnection, parsed: ParsedFile, file_hash: str) -> LoadResult:
    """Загружает один проверенный файл в одной транзакции.

    Если что-то упадет, откатится весь файл: чеков, позиций и записи
    журнала не будет.
    """
    # with conn – транзакция: commit при успехе, rollback при ошибке.
    with conn, conn.cursor() as cur:
        # Сначала справочники: без магазина и кассы чек вставить нельзя.
        ensure_cash_register(cur, parsed.shop_id, parsed.cash_id)

        # Потом журнал. Если файл уже был, дальше не идем.
        file_load_id = insert_file_load(cur, parsed, file_hash)

        if file_load_id is None:
            return LoadResult(
                file_name=parsed.path.name,
                rows_total=len(parsed.rows),
                rows_loaded=0,
                receipts_loaded=0,
                receipts_skipped=0,
                duplicate_file=True,
            )

        rows_loaded = 0
        receipts_loaded = 0
        receipts_skipped = 0

        # Строки одного чека уже идут подряд – это проверил validation.py.
        for doc_id, group in groupby(parsed.rows, key=lambda row: row.doc_id):
            receipt_rows = list(group)

            cur.execute(
                """
                INSERT INTO sales.receipts
                    (doc_id, shop_id, cash_id, sale_date, file_load_id)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (doc_id) DO NOTHING
                RETURNING doc_id
                """,
                (
                    doc_id,
                    parsed.shop_id,
                    parsed.cash_id,
                    parsed.sale_date,
                    file_load_id,
                ),
            )

            if cur.fetchone() is None:
                # Чек уже есть: позиции не дублируем.
                receipts_skipped += 1
                continue

            extras.execute_values(
                cur,
                """
                INSERT INTO sales.receipt_items
                    (doc_id, line_no, item, category,
                     amount, price, discount)
                VALUES %s
                """,
                [
                    (
                        row.doc_id,
                        row.line_no,
                        row.item,
                        row.category,
                        row.amount,
                        row.price,
                        row.discount,
                    )
                    for row in receipt_rows
                ],
            )

            rows_loaded += len(receipt_rows)
            receipts_loaded += 1

        cur.execute(
            "UPDATE etl.file_loads SET rows_loaded = %s WHERE id = %s",
            (rows_loaded, file_load_id),
        )

        return LoadResult(
            file_name=parsed.path.name,
            rows_total=len(parsed.rows),
            rows_loaded=rows_loaded,
            receipts_loaded=receipts_loaded,
            receipts_skipped=receipts_skipped,
        )
