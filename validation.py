"""Чтение и проверка кассовых csv.

Этот модуль ничего не знает про PostgreSQL и файловую систему проекта.
Его задача одна: получить путь к csv и вернуть проверенные данные
или понятную ошибку ValidationError.

Почему отдельный файл:
- проверки можно тестировать без базы;
- run.py не разрастается до тысячи строк;
- база и правила csv не перемешиваются.
"""

from __future__ import annotations

# csv читает файл построчно, без pandas.
import csv

# re нужен для проверки имени файла и doc_id.
import re

# dataclass помогает описать строку чека и проверенный файл.
from dataclasses import dataclass

# date и datetime нужны для разбора даты из doc_id.
from datetime import date, datetime

# Decimal хранит деньги точно, без ошибок float.
from decimal import Decimal, InvalidOperation

# Path удобно работает с путями.
from pathlib import Path

# Имя файла: 1_2.csv – магазин 1, касса 2.
FILE_NAME_RE = re.compile(r"^(?P<shop>\d+)_(?P<cash>\d+)\.csv$", re.IGNORECASE)

# doc_id: CHK-0102-20261130-000001.
DOC_ID_RE = re.compile(
    r"^CHK-(?P<shop>\d{2})(?P<cash>\d{2})-(?P<day>\d{8})-(?P<seq>\d{6})$"
)

# Порядок колонок в csv. Шапка должна совпадать точно.
EXPECTED_FIELDS = ["doc_id", "item", "category", "amount", "price", "discount"]

# numeric(12,2): максимум 10 цифр до запятой и 2 после.
MAX_MONEY = Decimal(10000000000)
MAX_AMOUNT = 1_000_000


class ValidationError(ValueError):
    """Ошибка данных в файле.

    Наследуемся от ValueError, чтобы отличать проверку данных
    от ошибок базы или ошибок чтения.
    """


class FileAccessError(OSError):
    """Временная ошибка доступа к файлу.

    Это не ошибка содержимого: файл может быть занят другой программой,
    лежать на недоступном диске или не открываться из-за прав.
    Такой файл не отправляем в rejected, а откладываем и пробуем позже.
    """


@dataclass(frozen=True)
class SaleRow:
    """Одна проверенная позиция чека."""

    doc_id: str
    line_no: int
    item: str
    category: str
    amount: int
    price: Decimal
    discount: Decimal


@dataclass(frozen=True)
class ParsedFile:
    """Проверенный файл одной кассы."""

    path: Path
    shop_id: int
    cash_id: int
    sale_date: date
    rows: list[SaleRow]


def parse_file_name(path: Path) -> tuple[int, int]:
    """Достает номер магазина и кассы из имени файла.

    1_2.csv -> (1, 2).
    """
    match = FILE_NAME_RE.match(path.name)
    if not match:
        raise ValidationError(f"{path.name}: имя должно быть shop_cash.csv")

    shop_id = int(match.group("shop"))
    cash_id = int(match.group("cash"))

    # doc_id двузначный, поэтому поддерживаем 1..99.
    if not (1 <= shop_id <= 99 and 1 <= cash_id <= 99):
        raise ValidationError(
            f"{path.name}: shop и cash должны быть от 1 до 99 – "
            "формат doc_id двузначный"
        )

    return shop_id, cash_id


def parse_doc_id(doc_id: str) -> tuple[int, int, date]:
    """Достает магазин, кассу и дату из doc_id.

    CHK-0102-20261130-000001 -> (1, 2, 2026-11-30).
    """
    match = DOC_ID_RE.match(doc_id)
    if not match:
        raise ValidationError(
            f"doc_id {doc_id!r} не по шаблону CHK-ШШКК-ГГГГММДД-НННННН"
        )

    shop_id = int(match.group("shop"))
    cash_id = int(match.group("cash"))
    seq = int(match.group("seq"))

    if seq < 1:
        raise ValidationError(f"doc_id {doc_id!r}: номер чека должен быть больше 0")

    try:
        sale_date = datetime.strptime(match.group("day"), "%Y%m%d").date()
    except ValueError as exc:
        raise ValidationError(f"doc_id {doc_id!r}: некорректная дата") from exc

    return shop_id, cash_id, sale_date


def _parse_amount(raw: str | None, line_no: int) -> int:
    """Проверяет количество товара: целое от 1 до MAX_AMOUNT."""
    try:
        amount = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise ValidationError(
            f"строка {line_no}: amount={raw!r} не целое число"
        ) from exc

    if amount < 1:
        raise ValidationError(
            f"строка {line_no}: amount={amount}, должно быть больше 0"
        )
    if amount > MAX_AMOUNT:
        raise ValidationError(f"строка {line_no}: amount={amount} слишком большое")

    return amount


def _parse_money(raw: str | None, field: str, line_no: int) -> Decimal:
    """Проверяет цену или скидку.

    Decimal, а не float: 0.1 + 0.2 во float не равно 0.3,
    а для денег такая ошибка недопустима.
    """
    try:
        value = Decimal(raw)  # type: ignore[arg-type]
    except (InvalidOperation, TypeError) as exc:
        raise ValidationError(f"строка {line_no}: {field}={raw!r} не число") from exc

    if not value.is_finite():
        raise ValidationError(f"строка {line_no}: {field}={raw!r} не конечное число")

    # Больше двух знаков после запятой нельзя: база округлит молча.
    if value.as_tuple().exponent < -2:
        raise ValidationError(
            f"строка {line_no}: {field}={raw!r} – больше 2 знаков после запятой"
        )

    if value < 0:
        raise ValidationError(f"строка {line_no}: {field}={value} отрицательное")

    # NUMERIC(12,2) не вместит число >= 10^10.
    if value >= MAX_MONEY:
        raise ValidationError(
            f"строка {line_no}: {field}={value} не помещается в numeric(12,2)"
        )

    return value


def read_and_validate(path: Path, expected_sale_date: date | None = None) -> ParsedFile:
    """Читает файл и проверяет его целиком.

    Первая ошибка отклоняет весь файл: половина дня в базе
    хуже, чем ничего.
    """
    shop_id, cash_id = parse_file_name(path)

    try:
        # utf-8-sig читает UTF-8 и не спотыкается о BOM из Excel.
        # newline="" нужен, чтобы csv сам разбирался с переводами строк.
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)

            if reader.fieldnames != EXPECTED_FIELDS:
                raise ValidationError(
                    f"{path.name}: шапка {reader.fieldnames}, "
                    f"ожидалось {EXPECTED_FIELDS}"
                )

            # Читаем все строки в память. Для сотен строк это нормально.
            raw_rows = list(reader)

    except UnicodeDecodeError as exc:
        raise ValidationError(f"{path.name}: файл не в UTF-8 ({exc})") from exc
    except csv.Error as exc:
        raise ValidationError(f"{path.name}: ошибка csv ({exc})") from exc
    except OSError as exc:
        # Не путаем «файл битый» и «файл сейчас недоступен».
        # Второе лечится повтором, а не rejected.
        raise FileAccessError(f"{path.name}: не читается ({exc})") from exc

    rows: list[SaleRow] = []
    line_by_doc: dict[str, int] = {}
    seen_doc_ids: set[str] = set()
    current_doc_id: str | None = None
    file_date: date | None = None

    # start=2, потому что строка 1 – шапка.
    for index, raw in enumerate(raw_rows, start=2):
        # DictReader кладет лишние колонки под ключ None.
        if None in raw:
            raise ValidationError(f"{path.name}:{index}: лишние колонки")

        doc_id = (raw.get("doc_id") or "").strip()
        item = (raw.get("item") or "").strip()
        category = (raw.get("category") or "").strip()

        if not doc_id or not item or not category:
            raise ValidationError(f"{path.name}:{index}: пустой doc_id/item/category")

        doc_shop, doc_cash, doc_date = parse_doc_id(doc_id)

        if (doc_shop, doc_cash) != (shop_id, cash_id):
            raise ValidationError(
                f"{path.name}:{index}: doc_id {doc_id} не совпадает с именем файла"
            )

        if expected_sale_date is not None and doc_date != expected_sale_date:
            raise ValidationError(
                f"{path.name}:{index}: дата {doc_date} не равна ожидаемой "
                f"{expected_sale_date}"
            )

        if file_date is None:
            file_date = doc_date
        elif doc_date != file_date:
            raise ValidationError(
                f"{path.name}:{index}: в файле смешаны даты {file_date} и {doc_date}"
            )

        # Строки одного чека должны идти подряд.
        if doc_id != current_doc_id:
            if doc_id in seen_doc_ids:
                raise ValidationError(
                    f"{path.name}:{index}: чеки перемешаны – {doc_id} "
                    "встретился повторно после другого чека"
                )
            seen_doc_ids.add(doc_id)
            current_doc_id = doc_id

        amount = _parse_amount(raw.get("amount"), index)
        price = _parse_money(raw.get("price"), "price", index)
        discount = _parse_money(raw.get("discount"), "discount", index)

        if discount > price * amount:
            raise ValidationError(
                f"{path.name}:{index}: discount={discount} больше суммы "
                f"{price * amount}"
            )

        line_no = line_by_doc.get(doc_id, 0) + 1
        line_by_doc[doc_id] = line_no

        rows.append(
            SaleRow(
                doc_id=doc_id,
                line_no=line_no,
                item=item,
                category=category,
                amount=amount,
                price=price,
                discount=discount,
            )
        )

    if file_date is None:
        raise ValidationError(f"{path.name}: нет строк с данными")

    return ParsedFile(
        path=path,
        shop_id=shop_id,
        cash_id=cash_id,
        sale_date=file_date,
        rows=rows,
    )
