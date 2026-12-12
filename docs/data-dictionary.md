# Словарь данных

Описание таблиц, полей и правил, по которым csv превращается в данные в PostgreSQL.

## Схемы

- `sales` – данные о продажах: магазины, кассы, чеки, позиции.
- `etl` – служебная информация о загрузке: какие файлы уже обработаны.

## Связи

```text
sales.shops 1 ─── N sales.cash_registers 1 ─── N sales.receipts 1 ─── N sales.receipt_items
                                                        │
                                                        └── N etl.file_loads (по file_load_id)
```

- один магазин – много касс;
- одна касса – много чеков;
- один чек – много позиций;
- один файл – много чеков, каждый чек ссылается на запись журнала `etl.file_loads`.

## sales.shops

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `shop_id` | integer | PK, `> 0` | номер магазина |

## sales.cash_registers

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `shop_id` | integer | PK (вместе с `cash_id`), FK → `sales.shops` | магазин |
| `cash_id` | integer | PK (вместе с `shop_id`), `> 0` | номер кассы |

## sales.receipts

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `doc_id` | text | PK, не пустой | идентификатор чека из csv |
| `shop_id` | integer | FK → `sales.cash_registers` | магазин |
| `cash_id` | integer | FK → `sales.cash_registers` | касса |
| `sale_date` | date | NOT NULL | дата продажи, извлекается из `doc_id` |
| `file_load_id` | bigint | FK → `etl.file_loads` | откуда загружен чек |
| `loaded_at` | timestamptz | NOT NULL, default `now()` | когда загружен |

Один чек – одна строка. Позиции лежат в `sales.receipt_items`.

## sales.receipt_items

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `id` | bigint | PK, identity | технический номер |
| `doc_id` | text | FK → `sales.receipts`, `ON DELETE CASCADE` | чек |
| `line_no` | integer | `> 0`, уникален вместе с `doc_id` | номер строки внутри чека |
| `item` | text | не пустой | товар |
| `category` | text | не пустой | категория |
| `amount` | integer | `> 0` | количество |
| `price` | numeric(12,2) | `>= 0` | цена за единицу без скидки |
| `discount` | numeric(12,2) | `>= 0`, `<= price * amount` | сумма скидки на позицию |

## etl.file_loads

| Поле | Тип | Ограничения | Смысл |
|---|---|---|---|
| `id` | bigint | PK, identity | номер загрузки |
| `file_name` | text | не пустой, уникален вместе с `file_hash` | имя файла |
| `file_hash` | text | длина 64, уникален вместе с `file_name` | SHA-256 содержимого |
| `shop_id` | integer | FK → `sales.cash_registers` | магазин |
| `cash_id` | integer | FK → `sales.cash_registers` | касса |
| `sale_date` | date | NOT NULL | дата продаж |
| `rows_total` | integer | `>= 0` | сколько строк было в файле |
| `rows_loaded` | integer | `>= 0` | сколько строк реально вставлено |
| `loaded_at` | timestamptz | NOT NULL, default `now()` | когда загружен |

Пара `(file_name, file_hash)` – защита от повторной загрузки. Если файл
изменился, хеш другой, и он может быть загружен снова; дубли чеков при этом
отсекаются по `doc_id`.

## sales.receipt_totals (view)

| Поле | Смысл |
|---|---|
| `doc_id` | чек |
| `sale_date` | дата |
| `shop_id`, `cash_id` | магазин и касса |
| `file_name` | файл-источник |
| `lines_count` | число позиций |
| `units_count` | сумма `amount` |
| `total_amount` | сумма `price * amount - discount` |

## Формат doc_id

```text
CHK-{shop:02}{cash:02}-{YYYYMMDD}-{seq:06}
CHK-0102-20261130-000001
```

- `shop` – две цифры, 01–99;
- `cash` – две цифры, 01–99;
- `YYYYMMDD` – дата продажи;
- `seq` – номер чека в файле, больше 0.

Это контракт между генератором и загрузчиком. Если формат изменить, нужно
одновременно поправить `generate_sales.py`, `run.py` и этот файл.

`seq` может идти с пропусками: касса могла удалить чек. Загрузчик проверяет,
что `seq > 0`, что строки одного чека идут подряд и что дата в `doc_id`
совпадает с датой файла.

## Правила проверки csv

- шапка ровно `doc_id,item,category,amount,price,discount`;
- кодировка UTF-8, разделитель – запятая;
- `doc_id` совпадает с именем файла `{shop}_{cash}.csv`;
- в одном файле одна дата;
- `amount` – целое от 1 до 1 000 000;
- `price` и `discount` – неотрицательные, не больше 2 знаков после запятой,
  меньше 10 000 000 000;
- `discount <= price * amount`;
- строки одного чека не перемешаны с другим чеком;
- файл проверяется целиком: первая ошибка отклоняет весь файл.

## Путь файла

```text
data/incoming/1_1.csv
        │
        ├── проверка OK ─────────► data/archive/2026-11-30/1_1.csv
        │
        ├── проверка FAIL ───────► data/rejected/2026-12-07/1_1.csv
        │
        └── база/доступ FAIL ────► data/pending/2026-12-07/1_1.csv
                                      │
                                      └── следующий запуск ─► archive
```

- в `incoming` лежат только новые файлы;
- в `pending` – файлы, которые не загрузились из-за временной ошибки
  (база недоступна, файл занят), по дате продаж или дате попытки;
- в `archive` – успешно загруженные, по дате продаж;
- в `rejected` – файлы с ошибкой данных, по дате отклонения;
- лишние файлы (не `shop_cash.csv`) не попадают никуда, только в лог.

### Перегенерированный файл

Если файл с тем же именем пришел с другим содержимым, хеш новый, запись
в `etl.file_loads` создастся. Но если `doc_id` уже есть в базе, позиции
не дублируются: `rows_loaded` будет 0, а в лог попадет предупреждение
«данные не обновлены». Исправления автоматически не применяются.

Чтобы применить исправления, нужно удалить старые чеки и связанную запись
`etl.file_loads` или сгенерировать новые `doc_id`.

### Недописанный файл

Генератор пишет csv во временное имя `.tmp` и переименовывает его только
после полной записи. Поэтому загрузчик не должен увидеть половину файла.
Файлы `.tmp` загрузчик игнорирует.

### Режим --dry-run

`--dry-run` проверяет только формат: шапку, числа, дату, скидки.
В базу он не ходит, поэтому дубли файлов и чеков в этом режиме не видны.
Дубли отсекаются при боевой загрузке по хешу и `doc_id`.

## Формулы

- стоимость позиции: `price * amount - discount`;
- сумма чека: `SUM(price * amount - discount)` по позициям чека;
- количество единиц в чеке: `SUM(amount)`;
- число позиций: `COUNT(*)` по `receipt_items`.

## Примеры запросов

```sql
-- сколько чеков и позиций загружено
SELECT
    (SELECT count(*) FROM sales.receipts) AS receipts,
    (SELECT count(*) FROM sales.receipt_items) AS items;

-- выручка по дням
SELECT sale_date, round(sum(total_amount), 2) AS revenue
FROM sales.receipt_totals
GROUP BY sale_date
ORDER BY sale_date;

-- топ категорий по выручке
SELECT category, round(sum(price * amount - discount), 2) AS revenue
FROM sales.receipt_items
GROUP BY category
ORDER BY revenue DESC;

-- что загружалось и когда
SELECT file_name, sale_date, rows_total, rows_loaded, loaded_at
FROM etl.file_loads
ORDER BY loaded_at DESC;
```
