"""Тесты проверки csv.

Проверяем не базу, а validation.py: какие файлы проходят,
а какие должны быть отклонены.
"""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

import pytest

from validation import FileAccessError, ValidationError, read_and_validate

HEADER = ["doc_id", "item", "category", "amount", "price", "discount"]


def row_for(cash: int = 1) -> list[str]:
    """Строка нормального чека для кассы cash."""
    return [
        f"CHK-01{cash:02d}-20261130-000001",
        "Товар",
        "категория",
        "2",
        "100.00",
        "0.00",
    ]


def write_csv(path: Path, rows: list[list[str]], header: list[str] | None = None) -> None:
    """Пишет csv в tmp_path, чтобы тесты не трогали data/."""
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(header or HEADER)
        writer.writerows(rows)


def test_valid_file(tmp_path: Path) -> None:
    path = tmp_path / "1_1.csv"
    first = row_for()
    second = first.copy()
    second[1] = "Второй товар"
    write_csv(path, [first, second])

    parsed = read_and_validate(path)

    assert parsed.shop_id == 1
    assert parsed.cash_id == 1
    assert parsed.sale_date == date(2026, 11, 30)
    assert len(parsed.rows) == 2
    assert [row.line_no for row in parsed.rows] == [1, 2]


def test_bad_header(tmp_path: Path) -> None:
    path = tmp_path / "1_1.csv"
    write_csv(path, [row_for()], header=HEADER[:-1])

    with pytest.raises(ValidationError, match="шапка"):
        read_and_validate(path)


def test_price_with_three_decimals(tmp_path: Path) -> None:
    path = tmp_path / "1_1.csv"
    row = row_for()
    row[4] = "10.999"
    write_csv(path, [row])

    with pytest.raises(ValidationError, match="2 знаков"):
        read_and_validate(path)


def test_zero_receipt_number(tmp_path: Path) -> None:
    path = tmp_path / "1_1.csv"
    row = row_for()
    row[0] = "CHK-0101-20261130-000000"
    write_csv(path, [row])

    with pytest.raises(ValidationError, match="больше 0"):
        read_and_validate(path)


def test_mixed_receipts(tmp_path: Path) -> None:
    path = tmp_path / "1_1.csv"
    first = row_for()
    second = first.copy()
    second[0] = "CHK-0101-20261130-000002"
    write_csv(path, [first, second, first])

    with pytest.raises(ValidationError, match="перемешаны"):
        read_and_validate(path)


def test_discount_above_total(tmp_path: Path) -> None:
    path = tmp_path / "1_1.csv"
    row = row_for()
    row[5] = "999.00"
    write_csv(path, [row])

    with pytest.raises(ValidationError, match="больше суммы"):
        read_and_validate(path)


def test_expected_date_mismatch(tmp_path: Path) -> None:
    path = tmp_path / "1_1.csv"
    write_csv(path, [row_for()])

    with pytest.raises(ValidationError, match="не равна ожидаемой"):
        read_and_validate(path, expected_sale_date=date(2026, 12, 1))


def test_extra_columns(tmp_path: Path) -> None:
    path = tmp_path / "1_1.csv"
    row = row_for() + ["лишнее"]
    write_csv(path, [row])

    with pytest.raises(ValidationError, match="лишние колонки"):
        read_and_validate(path)


def test_doc_id_does_not_match_filename(tmp_path: Path) -> None:
    path = tmp_path / "1_2.csv"
    write_csv(path, [row_for(cash=1)])

    with pytest.raises(ValidationError, match="не совпадает с именем"):
        read_and_validate(path)


def test_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "1_1.csv"
    write_csv(path, [])

    with pytest.raises(ValidationError, match="нет строк"):
        read_and_validate(path)


def test_file_access_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "1_1.csv"
    write_csv(path, [row_for()])

    def deny_open(self, *args, **kwargs):
        raise PermissionError("доступ запрещен")

    # Имитируем занятый или недоступный файл: это временная ошибка,
    # а не ошибка данных, поэтому должен быть FileAccessError.
    monkeypatch.setattr(Path, "open", deny_open)

    with pytest.raises(FileAccessError, match="не читается"):
        read_and_validate(path)
