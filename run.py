"""Точка входа загрузчика.

run.py не занимается проверками csv и не пишет SQL. Он собирает сценарий:
найти файлы → вызвать проверку → вызвать запись в базу → убрать файл
в архив, rejected или pending.

pending – это очередь повторной загрузки. Если база временно недоступна
или файл занят, он не теряется и не блокирует новый день: лежит
в data/pending/ГГГГ-ММ-ДД/ до следующего запуска.

КТО ЧТО ДЕЛАЕТ
- validation.py – читает csv и проверяет данные;
- database.py   – подключается к PostgreSQL и пишет данные;
- run.py        – настройки, CLI, обход файлов, архив/rejected/pending.

Порядок чтения:
1. main()
2. run_load()
3. validation.read_and_validate()
4. database.load_file()
"""

from __future__ import annotations

# argparse разбирает --dry-run и --sale-date.
import argparse

# hashlib считает SHA-256 файла.
import hashlib

# logging пишет в консоль и в logs/load_ГГГГ-ММ-ДД.log.
import logging

# os читает .env.
import os

# shutil переносит файлы в архив или rejected.
import shutil

# dataclass описывает настройки.
from dataclasses import dataclass

# date и datetime нужны для путей архива и rejected.
from datetime import date, datetime

# Path работает с путями на Windows и Linux.
from pathlib import Path

# psycopg2 нужен, чтобы поймать ошибки базы.
import psycopg2

# load_dotenv читает .env.
from dotenv import load_dotenv

# PGConnection – аннотация типа соединения.
from psycopg2.extensions import connection as PGConnection

# Функции базы.
from database import acquire_lock, connect, load_file, release_lock

# Проверка csv и регулярка имени файла.
from validation import (
    FILE_NAME_RE,
    FileAccessError,
    ValidationError,
    read_and_validate,
)

# Корень проекта – папка, где лежит run.py.
PROJECT_ROOT = Path(__file__).resolve().parent

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Settings:
    """Настройки из .env."""

    db_host: str
    db_port: int
    db_name: str
    db_user: str
    db_password: str
    incoming_dir: Path
    pending_dir: Path
    archive_dir: Path
    rejected_dir: Path
    log_dir: Path


def _require(name: str) -> str:
    """Читает обязательную переменную окружения."""
    value = os.getenv(name)
    if not value:
        raise SystemExit(f"Не задана переменная окружения {name}. Проверь .env")
    return value


def _env_int(name: str, default: int) -> int:
    """Читает целое число из окружения."""
    raw = os.getenv(name, str(default))
    try:
        return int(raw)
    except ValueError as exc:
        raise SystemExit(f"{name} должен быть числом, получено: {raw!r}") from exc


def _env_path(name: str, default: str) -> Path:
    """Читает путь; относительный считает от корня проекта.

    Это важно для cron: он запускает скрипт не из папки проекта.
    """
    raw = Path(os.getenv(name, default))
    return raw if raw.is_absolute() else PROJECT_ROOT / raw


def load_settings() -> Settings:
    """Загружает .env и собирает настройки."""
    load_dotenv(PROJECT_ROOT / ".env")

    return Settings(
        db_host=os.getenv("DB_HOST", "localhost"),
        db_port=_env_int("DB_PORT", 5432),
        db_name=os.getenv("DB_NAME", "sales_dw"),
        db_user=os.getenv("DB_USER", "sales_etl"),
        db_password=_require("DB_PASSWORD"),
        incoming_dir=_env_path("DATA_INCOMING_DIR", "data/incoming"),
        pending_dir=_env_path("DATA_PENDING_DIR", "data/pending"),
        archive_dir=_env_path("DATA_ARCHIVE_DIR", "data/archive"),
        rejected_dir=_env_path("DATA_REJECTED_DIR", "data/rejected"),
        log_dir=_env_path("LOG_DIR", "logs"),
    )


def parse_args() -> argparse.Namespace:
    """Разбирает аргументы командной строки."""
    parser = argparse.ArgumentParser(
        description="Загружает кассовые csv из data/incoming в PostgreSQL."
    )
    parser.add_argument(
        "--sale-date",
        type=date.fromisoformat,
        default=None,
        help="Ожидаемая дата продаж, YYYY-MM-DD. Если не указана, берется из doc_id.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Только проверить формат, без записи в базу и без перемещения файлов.",
    )
    return parser.parse_args()


def setup_logging(log_dir: Path) -> None:
    """Настраивает лог в файл и в консоль."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"load_{date.today():%Y-%m-%d}.log"

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(),
        ],
        force=True,
    )


def file_sha256(path: Path) -> str:
    """Считает SHA-256 файла кусками по 1 МБ.

    Хеш – отпечаток содержимого: по нему видно,
    загружали этот файл раньше или нет.
    """
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def move_to_day_dir(path: Path, root: Path, day: date) -> Path:
    """Переносит файл в подпапку по дате.

    archive/2026-11-30/1_1.csv
    rejected/2026-12-07/1_9.csv
    """
    target_dir = root / day.isoformat()
    target_dir.mkdir(parents=True, exist_ok=True)

    target = target_dir / path.name

    # Если файл с таким именем уже есть, добавляем время.
    if target.exists():
        stamp = datetime.now().strftime("%H%M%S_%f")
        target = target_dir / f"{path.stem}_{stamp}{path.suffix}"

    shutil.move(str(path), str(target))
    return target


def archive_file(path: Path, archive_dir: Path, sale_date: date) -> Path:
    """Переносит успешно загруженный файл в архив."""
    return move_to_day_dir(path, archive_dir, sale_date)


def reject_file(path: Path, rejected_dir: Path) -> Path:
    """Переносит файл с ошибкой данных в rejected.

    Дата папки – день отклонения: у битого файла дата из doc_id
    может быть неизвестна.
    """
    return move_to_day_dir(path, rejected_dir, date.today())


def defer_file(path: Path, pending_dir: Path, day: date) -> Path:
    """Откладывает файл в pending/дата для повторной попытки.

    Так файл не блокирует генерацию следующего дня: генератор смотрит
    только в incoming. Загрузчик умеет читать и incoming, и pending.
    """
    return move_to_day_dir(path, pending_dir, day)


def run_dry_run(
    files: list[Path],
    pending_dir: Path,
    expected_date: date | None,
) -> int:
    """Проверяет формат файлов без базы и без перемещения.

    Для pending-файлов дату не сверяем: они могли быть созданы вчера
    и ждут повторной попытки. Для incoming проверяем дату, если она задана.
    """
    logger.info("[dry-run] Проверка формата; дубли в базе не проверяются.")

    files_ok = 0
    files_rejected = 0

    for path in files:
        # pending-файлы обрабатываются по дате внутри doc_id,
        # а не по дате сегодняшнего запуска.
        is_pending = path.is_relative_to(pending_dir)
        expected = None if is_pending else expected_date

        try:
            parsed = read_and_validate(path, expected)
        except (ValidationError, FileAccessError) as exc:
            logger.error("Файл %s не прошел проверку: %s", path.name, exc)
            files_rejected += 1
            continue

        receipts = len({row.doc_id for row in parsed.rows})
        files_ok += 1
        logger.info(
            "[dry-run] %s: строк %d, чеков %d, дата %s",
            path.name,
            len(parsed.rows),
            receipts,
            parsed.sale_date,
        )

    logger.info(
        "[dry-run] Готово: кандидатов %d, OK %d, отклонено %d",
        len(files),
        files_ok,
        files_rejected,
    )
    return 1 if files_rejected else 0


def run_load(
    conn: PGConnection,
    files: list[Path],
    pending_dir: Path,
    archive_dir: Path,
    rejected_dir: Path,
    expected_date: date | None,
) -> int:
    """Загружает файлы, хорошие переносит в архив, плохие – в rejected."""
    files_ok = 0
    files_rejected = 0
    files_failed = 0
    files_deferred = 0
    rows_loaded = 0
    receipts_loaded = 0
    receipts_skipped = 0

    for path in files:
        # pending-файлы уже ждут повтора: дату сверяем только для новых.
        is_pending = path.is_relative_to(pending_dir)
        expected = None if is_pending else expected_date

        try:
            # 1. Проверка csv. Ошибка данных – ValidationError,
            #    временная ошибка доступа – FileAccessError.
            parsed = read_and_validate(path, expected)

            # 2. Хеш: по нему отличаем новый файл от повторного.
            file_hash = file_sha256(path)

            # 3. Запись в базу одной транзакцией.
            result = load_file(conn, parsed, file_hash)

        except ValidationError as exc:
            # Ошибка данных: файл не грузим, убираем в rejected.
            logger.error("Файл %s не прошел проверку: %s", path.name, exc)
            files_rejected += 1

            try:
                target = reject_file(path, rejected_dir)
                logger.info("Файл перемещен в rejected: %s", target)
            except OSError as move_exc:
                logger.error(
                    "Не удалось переместить %s в rejected: %s",
                    path.name,
                    move_exc,
                )
                files_failed += 1
            continue

        except FileAccessError as exc:
            # Файл временно недоступен: не rejected, а повтор позже.
            logger.error("Файл %s не читается: %s", path.name, exc)

            if is_pending:
                # Уже лежит в pending, оставляем до следующего запуска.
                files_deferred += 1
                continue

            try:
                target = defer_file(path, pending_dir, date.today())
                logger.warning("Файл отложен в pending: %s", target)
                files_deferred += 1
            except OSError as move_exc:
                logger.error(
                    "Не удалось отложить %s в pending: %s",
                    path.name,
                    move_exc,
                )
                files_failed += 1
            continue

        except OSError as exc:
            # Файл стал недоступен уже после проверки, например при чтении хеша.
            # Это тоже временная ошибка, а не ошибка данных.
            logger.error("Файл %s стал недоступен: %s", path.name, exc)

            if is_pending:
                files_deferred += 1
                continue

            try:
                target = defer_file(path, pending_dir, date.today())
                logger.warning("Файл отложен в pending: %s", target)
                files_deferred += 1
            except OSError as move_exc:
                logger.error(
                    "Не удалось отложить %s в pending: %s",
                    path.name,
                    move_exc,
                )
                files_failed += 1
            continue

        except psycopg2.Error as exc:
            # База недоступна или SQL упал: транзакция откатилась.
            logger.error("Ошибка БД при загрузке %s: %s", path.name, exc)

            if is_pending:
                # Уже в pending: повторим в следующий запуск.
                files_deferred += 1
                continue

            try:
                target = defer_file(path, pending_dir, parsed.sale_date)
                logger.warning("Файл отложен в pending: %s", target)
                files_deferred += 1
            except OSError as move_exc:
                logger.error(
                    "Не удалось отложить %s в pending: %s",
                    path.name,
                    move_exc,
                )
                files_failed += 1
            continue

        files_ok += 1
        rows_loaded += result.rows_loaded
        receipts_loaded += result.receipts_loaded
        receipts_skipped += result.receipts_skipped

        if result.duplicate_file:
            logger.warning("Файл уже был загружен раньше (тот же хеш): %s", path.name)
        else:
            logger.info(
                "Загружен %s: строк %d, чеков %d, пропущено чеков %d",
                path.name,
                result.rows_loaded,
                result.receipts_loaded,
                result.receipts_skipped,
            )

        # Если чек уже был, данные не обновляются.
        # Это важно для перегенерированного файла.
        if result.receipts_skipped:
            logger.warning(
                "В файле %s пропущено чеков: %d – такие doc_id уже есть, "
                "данные не обновлены",
                path.name,
                result.receipts_skipped,
            )

        # Хороший файл убираем из incoming в архив.
        try:
            target = archive_file(path, archive_dir, parsed.sale_date)
            logger.info("Перемещен в архив: %s", target)
        except OSError as exc:
            logger.error("Не удалось переместить %s в архив: %s", path.name, exc)
            files_failed += 1

    errors = files_rejected + files_failed + files_deferred
    logger.info(
        "Готово: кандидатов %d, обработано %d, отклонено %d, отложено %d, "
        "ошибок %d, строк загружено %d, чеков загружено %d, чеков пропущено %d",
        len(files),
        files_ok,
        files_rejected,
        files_deferred,
        files_failed,
        rows_loaded,
        receipts_loaded,
        receipts_skipped,
    )
    return 1 if errors else 0


def main() -> int:
    """Точка входа: настройки, поиск файлов, загрузка."""
    args = parse_args()
    settings = load_settings()
    setup_logging(settings.log_dir)

    incoming_dir = settings.incoming_dir
    pending_dir = settings.pending_dir

    if not incoming_dir.is_dir():
        logger.error("Папка не найдена: %s", incoming_dir)
        return 1

    # Кандидаты – только файлы shop_cash.csv.
    # Лишние файлы по ТЗ игнорируем.
    candidates: list[Path] = []
    for path in sorted(incoming_dir.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        if FILE_NAME_RE.match(path.name):
            candidates.append(path)
        else:
            logger.warning("Пропускаю лишний файл: %s", path.name)

    # pending – файлы, которые не загрузились из-за временной ошибки.
    # Они лежат по датам и ждут повторной попытки.
    if pending_dir.is_dir():
        for path in sorted(pending_dir.rglob("*.csv")):
            if FILE_NAME_RE.match(path.name):
                candidates.append(path)
            else:
                logger.warning("Пропускаю лишний файл в pending: %s", path.name)

    if not candidates:
        logger.info("Нет файлов для загрузки в %s и %s", incoming_dir, pending_dir)
        return 0

    # dry-run не подключается к базе.
    if args.dry_run:
        return run_dry_run(candidates, pending_dir, args.sale_date)

    try:
        conn = connect(settings)
    except psycopg2.Error as exc:
        logger.error("Не удалось подключиться к базе: %s", exc)
        return 1

    try:
        if not acquire_lock(conn):
            logger.warning("Другой загрузчик уже работает, выхожу")
            return 0

        try:
            return run_load(
                conn,
                candidates,
                settings.pending_dir,
                settings.archive_dir,
                settings.rejected_dir,
                args.sale_date,
            )
        finally:
            release_lock(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
