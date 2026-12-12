"""Генератор ежедневных кассовых выгрузок.

Это первая половина проекта по автоматизации.
Скрипт эмулирует кассовую программу: каждый день создает по одному csv
на каждую кассу каждого магазина.

Куда пишет:
    data/incoming/{shop}_{cash}.csv

Перед новой генерацией старые csv из incoming переносятся
в data/pending/ГГГГ-ММ-ДД/: они не должны занимать те же имена
и блокировать новый день.

Что внутри строки:
    doc_id,item,category,amount,price,discount

Главная идея:
- один чек может занимать несколько строк;
- у всех строк одного чека одинаковый doc_id;
- файл сначала пишется во временное имя .tmp и только потом переименовывается,
  чтобы загрузчик никогда не увидел недописанный csv.
"""

from __future__ import annotations

# argparse разбирает аргументы командной строки.
import argparse

# csv пишет csv без pandas: формат простой, лишняя зависимость не нужна.
import csv

# logging пишет сообщения в консоль и в файл.
import logging

# os читает переменные окружения из .env.
import os

# random создает повторяемые случайные данные.
import random

# shutil переносит старые файлы в pending.
import shutil

# date и datetime нужны для даты выгрузки и времени файла.
from datetime import date, datetime

# Path удобно работает с путями на Windows и Linux.
from pathlib import Path

# load_dotenv читает .env.
from dotenv import load_dotenv

# Логгер этого модуля.
logger = logging.getLogger(__name__)

# Корень проекта – папка, где лежит generate_sales.py.
# От него считаются относительные пути.
PROJECT_ROOT = Path(__file__).resolve().parent

# Порядок колонок в csv. Загрузчик проверяет шапку по этому же списку.
FIELDS = ["doc_id", "item", "category", "amount", "price", "discount"]

# doc_id двузначный, поэтому магазины и кассы поддерживаем от 1 до 99.
# Это же ограничение проверяет run.py, чтобы не было файлов,
# которые загрузчик заведомо отклонит.
MAX_SHOPS = 99
MAX_CASH = 99

# 27 товаров, 6 категорий, у каждого товара одна базовая цена.
# Цена в рублях, без скидки; скидка считается отдельно.
CATALOG = [
    {"item": "Средство для мытья посуды", "category": "бытовая химия", "price": 349.00},
    {"item": "Стиральный порошок", "category": "бытовая химия", "price": 899.00},
    {"item": "Чистящий крем", "category": "бытовая химия", "price": 259.00},
    {"item": "Средство для стекол", "category": "бытовая химия", "price": 319.00},
    {"item": "Кондиционер для белья", "category": "бытовая химия", "price": 429.00},
    {"item": "Полотенце вафельное", "category": "текстиль", "price": 499.00},
    {"item": "Простыня", "category": "текстиль", "price": 1299.00},
    {"item": "Наволочка", "category": "текстиль", "price": 399.00},
    {"item": "Плед", "category": "текстиль", "price": 1899.00},
    {"item": "Скатерть", "category": "текстиль", "price": 899.00},
    {"item": "Тарелка", "category": "посуда", "price": 299.00},
    {"item": "Чашка", "category": "посуда", "price": 349.00},
    {"item": "Кастрюля", "category": "посуда", "price": 2499.00},
    {"item": "Сковорода", "category": "посуда", "price": 1899.00},
    {"item": "Стакан", "category": "посуда", "price": 199.00},
    {"item": "Разделочная доска", "category": "кухня", "price": 599.00},
    {"item": "Набор ножей", "category": "кухня", "price": 2199.00},
    {"item": "Терка", "category": "кухня", "price": 449.00},
    {"item": "Лопатка", "category": "кухня", "price": 299.00},
    {"item": "Контейнер для продуктов", "category": "кухня", "price": 349.00},
    {"item": "Мыло", "category": "гигиена", "price": 129.00},
    {"item": "Зубная паста", "category": "гигиена", "price": 249.00},
    {"item": "Шампунь", "category": "гигиена", "price": 549.00},
    {"item": "Гель для душа", "category": "гигиена", "price": 399.00},
    {"item": "Корзина для хранения", "category": "хранение", "price": 699.00},
    {"item": "Вешалка", "category": "хранение", "price": 199.00},
    {"item": "Органайзер", "category": "хранение", "price": 549.00},
]


def env_int(name: str, default: int) -> int:
    """Читает целое число из окружения или возвращает значение по умолчанию."""
    value = os.getenv(name)

    # Если переменной нет, берем значение из кода.
    if value is None:
        return default

    try:
        return int(value)
    except ValueError as exc:
        raise SystemExit(f"{name} должен быть числом, получено: {value!r}") from exc


def parse_args() -> argparse.Namespace:
    """Разбирает аргументы командной строки.

    Приоритет значений:
    1. аргумент командной строки;
    2. переменная окружения (N_SHOPS, CASH_REGISTERS_PER_SHOP, RANDOM_SEED);
    3. число из кода.
    """
    parser = argparse.ArgumentParser(
        description="Генерирует кассовые выгрузки в data/incoming."
    )
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=date.today(),
        help="Дата выгрузки в формате YYYY-MM-DD (по умолчанию сегодня)",
    )
    parser.add_argument(
        "--shops",
        type=int,
        default=env_int("N_SHOPS", 5),
        help="Количество магазинов",
    )
    parser.add_argument(
        "--cash-per-shop",
        type=int,
        default=env_int("CASH_REGISTERS_PER_SHOP", 3),
        help="Количество касс в одном магазине",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=env_int("RANDOM_SEED", 42),
        help="Зерно генератора случайных чисел",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Куда писать файлы (по умолчанию data/incoming)",
    )
    parser.add_argument(
        "--receipts-min",
        type=int,
        default=40,
        help="Минимум чеков на кассу",
    )
    parser.add_argument(
        "--receipts-max",
        type=int,
        default=120,
        help="Максимум чеков на кассу",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Работать в воскресенье и перезаписывать существующие файлы",
    )

    args = parser.parse_args()

    # Магазины и кассы должны помещаться в двузначный doc_id.
    if not (1 <= args.shops <= MAX_SHOPS):
        parser.error(f"--shops должен быть от 1 до {MAX_SHOPS}")
    if not (1 <= args.cash_per_shop <= MAX_CASH):
        parser.error(f"--cash-per-shop должен быть от 1 до {MAX_CASH}")

    # Количество чеков должно быть положительным, а диапазон – корректным.
    if args.receipts_min < 1 or args.receipts_max < args.receipts_min:
        parser.error(
            "--receipts-min должен быть >= 1, --receipts-max >= --receipts-min"
        )

    return args


def setup_logging(log_dir: Path, sale_date: date) -> None:
    """Пишет лог в файл и в консоль.

    Файл называется generate_ГГГГ-ММ-ДД.log: по дате легко найти нужный день.
    """
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"generate_{sale_date:%Y-%m-%d}.log"

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(),
        ],
        force=True,
    )


def resolve_output_dir(raw: Path | None) -> Path:
    """Превращает относительный путь в путь от корня проекта.

    cron запускает скрипт не из папки проекта, поэтому относительный путь
    от текущей папки был бы неверным.
    """
    if raw is None:
        raw = Path(os.getenv("DATA_INCOMING_DIR", "data/incoming"))

    return raw if raw.is_absolute() else PROJECT_ROOT / raw


def resolve_pending_dir() -> Path:
    """Возвращает папку pending для файлов, которые ждут повтора.

    pending – это очередь: старые файлы не должны блокировать генерацию
    новой даты, поэтому перед генерацией они уезжают сюда.
    """
    raw = Path(os.getenv("DATA_PENDING_DIR", "data/pending"))
    return raw if raw.is_absolute() else PROJECT_ROOT / raw


def move_stale_files(output_dir: Path, pending_dir: Path, current_date: date) -> int:
    """Переносит csv прошлых дней из incoming в pending.

    Зачем: если вчерашняя загрузка упала, файл остался в incoming.
    Без переноса генератор увидит те же имена и пропустит новую дату.
    По дате изменения файла понимаем, что он не за сегодня.
    """
    moved = 0

    for path in sorted(output_dir.glob("*.csv")):
        try:
            file_date = datetime.fromtimestamp(path.stat().st_mtime).date()
        except OSError as exc:
            logger.warning("Не удалось прочитать дату файла %s: %s", path.name, exc)
            continue

        # Файлы за сегодня не трогаем: это повторный запуск,
        # генератор и так их пропустит без --force.
        if file_date >= current_date:
            continue

        target_dir = pending_dir / file_date.isoformat()
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / path.name

        # Одинаковое имя уже есть – добавляем время, чтобы не перезаписать.
        if target.exists():
            stamp = datetime.now().strftime("%H%M%S_%f")
            target = target_dir / f"{path.stem}_{stamp}{path.suffix}"

        shutil.move(str(path), str(target))
        moved += 1
        logger.warning("Старый файл %s перенесен в pending: %s", path.name, target)

    return moved


def write_cash_file(
    path: Path,
    shop: int,
    cash: int,
    sale_date: date,
    rng: random.Random,
    receipts_min: int,
    receipts_max: int,
) -> tuple[int, int]:
    """Пишет один csv-файл кассы. Возвращает число чеков и строк.

    Файл пишется во временное имя .tmp и только потом переименовывается.
    Это важно: загрузчик может работать одновременно с генератором
    и не должен увидеть половину файла.
    """
    receipts = rng.randint(receipts_min, receipts_max)
    rows = 0

    # Временный файл лежит рядом с итоговым, в той же папке.
    # Загрузчик ищет только *.csv и не увидит *.csv.tmp.
    tmp_path = path.with_name(path.name + ".tmp")

    try:
        # newline="" – правильная запись csv без лишних пустых строк в Windows.
        with tmp_path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()

            # Нумеруем чеки с 1. doc_id уникален в пределах кассы и даты.
            for receipt_no in range(1, receipts + 1):
                doc_id = f"CHK-{shop:02d}{cash:02d}-{sale_date:%Y%m%d}-{receipt_no:06d}"

                # В одном чеке от 1 до 5 разных позиций.
                for _ in range(rng.randint(1, 5)):
                    product = rng.choice(CATALOG)
                    amount = rng.randint(1, 5)
                    price = float(product["price"])

                    # Скидки нет примерно в 3 из 7 случаев.
                    discount_percent = rng.choice([0, 0, 0, 5, 10, 15, 20])

                    # Скидка считается на всю строку, а не на одну штуку.
                    discount = round(
                        price * amount * discount_percent / 100,
                        2,
                    )

                    writer.writerow(
                        {
                            "doc_id": doc_id,
                            "item": product["item"],
                            "category": product["category"],
                            "amount": amount,
                            "price": f"{price:.2f}",
                            "discount": f"{discount:.2f}",
                        }
                    )
                    rows += 1

        # Атомарная замена: итоговый файл появляется только целиком.
        # На Windows replace перезаписывает существующий файл.
        tmp_path.replace(path)

    except Exception:
        # Если запись упала, временный файл не нужен.
        # Итоговый файл при этом не тронут.
        tmp_path.unlink(missing_ok=True)
        raise

    return receipts, rows


def main() -> int:
    """Точка входа."""
    # .env лежит в корне проекта, а не в текущей папке запуска.
    load_dotenv(PROJECT_ROOT / ".env")
    args = parse_args()

    output_dir = resolve_output_dir(args.output_dir)
    log_dir = PROJECT_ROOT / os.getenv("LOG_DIR", "logs")
    setup_logging(log_dir, args.date)

    # В воскресенье кассовая программа не работает.
    # Выходим с кодом 0, чтобы cron не считал это ошибкой.
    if args.date.weekday() == 6 and not args.force:
        logger.info("Воскресенье, выгрузок нет. Выход без ошибки.")
        return 0

    output_dir.mkdir(parents=True, exist_ok=True)

    # Перед новой генерацией убираем вчерашние файлы из incoming.
    # Иначе они займут те же имена, и новый день не сгенерируется.
    pending_dir = resolve_pending_dir()
    pending_dir.mkdir(parents=True, exist_ok=True)
    moved = move_stale_files(output_dir, pending_dir, args.date)
    if moved:
        logger.warning("В pending перенесено старых файлов: %d", moved)

    # Один seed – одни и те же данные при повторном запуске.
    # Это нужно для тестов и для повторяемых примеров.
    rng = random.Random(args.seed)

    total_files = 0
    total_receipts = 0
    total_rows = 0
    skipped = 0

    # Магазины 1..N, в каждом кассы 1..M.
    for shop in range(1, args.shops + 1):
        for cash in range(1, args.cash_per_shop + 1):
            path = output_dir / f"{shop}_{cash}.csv"

            # Если файл уже есть, по умолчанию не перезаписываем:
            # так повторный запуск не портит уже готовую выгрузку.
            if path.exists() and not args.force:
                logger.warning("Файл уже есть, пропускаю: %s", path.name)
                skipped += 1
                continue

            receipts, rows = write_cash_file(
                path=path,
                shop=shop,
                cash=cash,
                sale_date=args.date,
                rng=rng,
                receipts_min=args.receipts_min,
                receipts_max=args.receipts_max,
            )

            total_files += 1
            total_receipts += receipts
            total_rows += rows
            logger.info("Записан %s: чеков %d, строк %d", path.name, receipts, rows)

    logger.info(
        "Готово: файлов %d, чеков %d, строк %d, пропущено %d",
        total_files,
        total_receipts,
        total_rows,
        skipped,
    )
    return 0


# Если файл запускают напрямую, вызываем main().
# Если импортируют в тестах, main() не запускается.
if __name__ == "__main__":
    raise SystemExit(main())
