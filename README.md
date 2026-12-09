# Автоматизация загрузки кассовых выгрузок в PostgreSQL

Проект: эмулятор ежедневных кассовых выгрузок торговой сети, загрузка
csv в PostgreSQL и запуск по расписанию.

Проект отвечает на три вопроса:

1. как кассовая программа выгружает продажи;
2. как автоматически и без дублей загрузить их в базу;
3. как поставить это на ежедневное расписание.

## Ход работы

Проект собирался по шагам, чтобы каждый этап можно было проверить отдельно.

1. **30.11.2026 – каркас и генератор.** Создана структура проекта, `uv`-окружение,
   `generate_sales.py`: 27 товаров, чеки из 1–5 позиций, файлы `{shop}_{cash}.csv`,
   `doc_id` с магазином, кассой, датой и номером чека.
2. **30.11.2026 – база и загрузчик.** Локальный PostgreSQL, схемы `sales` и `etl`,
   пять таблиц и view. `run.py` проверяет файлы, пишет в базу одной транзакцией,
   ведет журнал и переносит обработанное в архив.
3. **30.11.2026 – проверки.** Тестовый прогон 2×2: 4 файла, 18 чеков, 53 позиции.
   Проверены дубли, лишние файлы и битые данные.
4. **07.12.2026 – структура и тесты.** Код разделен на `generate_sales.py`,
   `validation.py`, `database.py`, `run.py`. Добавлены `data/rejected`,
   атомарная запись через `.tmp`, тесты `validation.py`.
5. **08.12.2026 – сервер.** Ubuntu 24.04, PostgreSQL 16, роль `sales_etl`,
   база `sales_dw`, `.env`, cron на 08:00 и 08:30, скриншоты.
6. **09.12.2026 – проверка следующего дня.** Cron создал 15 файлов
   (5 магазинов × 3 кассы), загрузчик перенес их в архив; в базе 1 212 чеков,
   3 626 позиций, 19 записей журнала.

Что проверялось:

- шапка, типы, дата и скидки в csv;
- битые файлы уходят в `rejected`, а не блокируют очередь;
- повторный файл не создает дубли;
- перегенерированный файл с теми же `doc_id` не обновляет данные
  и пишет предупреждение;
- cron действительно сработал на следующий день;
- количество чеков, позиций и записей журнала сходится.

Что было сложным:

- PostgreSQL не пускает под root: создание роли и базы идет через
  `sudo -u postgres psql`, а схема – уже от `sales_etl`;
- cron запускается не из папки проекта, поэтому в расписании есть `cd`;
- файл могли прочитать недописанным: генератор пишет `.tmp` и переименовывает
  файл только после полной записи;
- повторная загрузка могла создать дубли: защита на хеше файла и `doc_id`;
- битый файл не должен блокировать очередь: он уходит в `data/rejected`.

## Что внутри

- `generate_sales.py` – генератор csv: N магазинов, M касс, чеки из нескольких позиций.
- `validation.py` – чтение и проверка csv: шапка, числа, дата, скидки.
- `database.py` – PostgreSQL: транзакция, журнал загрузок, чеки и позиции.
- `run.py` – точка входа: настройки, обход файлов, архив или rejected.
- `sql/` – DDL: роль, база, схемы `sales` и `etl`, таблицы, индексы, view.
- `data/samples/` – пример сгенерированной выгрузки.
- `docs/data-dictionary.md` – описание таблиц, полей и формул.
- `docs/run-py-guide.md` – разбор кода по функциям: что читать и в каком порядке.
- `docs/server-deploy.md` – пошаговый чек-лист деплоя на VPS.
- `docs/how-to-check.md` – как проверять cron, файлы, базу и подключиться через DBeaver.
- `tests/test_validation.py` – тесты проверки csv.
- `scripts/crontab.example` – пример расписания для Linux.
- `img/` – скриншоты cron, таблиц и счетчиков после запуска на сервере.

## Структура

```text
.
├── generate_sales.py
├── validation.py
├── database.py
├── run.py
├── requirements.txt
├── pyproject.toml
├── uv.lock
├── .env.example
├── .python-version
├── data/
│   ├── incoming/          # сюда падают новые csv, в git не попадают
│   ├── archive/           # обработанные файлы, в git не попадают
│   ├── rejected/          # файлы с ошибками, в git не попадают
│   └── samples/           # пример для git
├── docs/
│   ├── data-dictionary.md
│   ├── how-to-check.md
│   ├── run-py-guide.md
│   └── server-deploy.md
├── scripts/
│   └── crontab.example
├── sql/
│   ├── 01_create_database.sql
│   └── 02_create_schema.sql
├── img/
│   └── README.md
└── tests/
    └── test_validation.py
```

## Требования

- Python 3.12 (зафиксирован в `.python-version`);
- PostgreSQL 14+ (проверено на 17);
- `uv` для локального запуска;
- Git;
- для сервера: Ubuntu 24.04, 2 ГБ RAM, 20 ГБ диска.

## Быстрый старт локально

### 1. Зависимости

```powershell
uv sync
```

`uv` создаст `.venv` и поставит библиотеки из `uv.lock`. Если `uv` нет, можно
использовать `python -m venv .venv` и `pip install -r requirements.txt`.

### 2. База данных

На Windows `psql` не всегда добавлен в PATH. Используем полный путь:

```powershell
& 'C:\Program Files\PostgreSQL\17\bin\psql.exe' -U postgres -f sql\01_create_database.sql
& 'C:\Program Files\PostgreSQL\17\bin\psql.exe' -U sales_etl -d sales_dw -f sql\02_create_schema.sql
```

Первая команда создаст роль `sales_etl` и базу `sales_dw`. `psql` спросит
пароль `postgres`, затем два раза новый пароль для `sales_etl`.

Вторая команда создаст схемы и таблицы. Она запускается уже от `sales_etl`.

### 3. Настройки

```powershell
Copy-Item .env.example .env
```

Открываем `.env` и поставим свой пароль в `DB_PASSWORD`. Остальное можно оставить
по умолчанию:

| Переменная | Значение по умолчанию | Смысл |
|---|---|---|
| `DB_HOST` | `localhost` | хост PostgreSQL |
| `DB_PORT` | `5432` | порт |
| `DB_NAME` | `sales_dw` | имя базы |
| `DB_USER` | `sales_etl` | пользователь приложения |
| `DB_PASSWORD` | – | пароль, только в `.env` |
| `N_SHOPS` | `5` | магазинов по умолчанию |
| `CASH_REGISTERS_PER_SHOP` | `3` | касс в магазине |
| `RANDOM_SEED` | `42` | зерно генератора |
| `DATA_INCOMING_DIR` | `data/incoming` | откуда читать csv |
| `DATA_ARCHIVE_DIR` | `data/archive` | куда переносить обработанное |
| `DATA_REJECTED_DIR` | `data/rejected` | куда переносить файлы с ошибками |
| `LOG_DIR` | `logs` | папка логов |

`.env` в `.gitignore` и в репозиторий не попадает.

### 4. Генерация тестовой выгрузки

```powershell
uv run python generate_sales.py --date 2026-11-30 --shops 2 --cash-per-shop 2 --receipts-min 3 --receipts-max 5 --force
```

Появятся четыре файла: `1_1.csv`, `1_2.csv`, `2_1.csv`, `2_2.csv`.
По умолчанию генератор берет 5 магазинов по 3 кассы и не работает в воскресенье.

### 5. Проверка без записи в базу

```powershell
uv run python run.py --dry-run
```

Ожидаемо: 4 файла, 53 строки, 18 чеков, 0 ошибок. Файлы остаются в `data/incoming`.
`--dry-run` проверяет только формат: дубли файлов и чеков в базе он не ищет.

### 6. Загрузка

```powershell
uv run python run.py --sale-date 2026-11-30
```

После успеха файлы переедут в `data/archive/2026-11-30/`.
Файлы, не прошедшие проверку, переедут в `data/rejected/ГГГГ-ММ-ДД/`.

### 7. Проверка базы

```powershell
& 'C:\Program Files\PostgreSQL\17\bin\psql.exe' -U sales_etl -d sales_dw -c "SELECT (SELECT count(*) FROM sales.receipts) AS receipts, (SELECT count(*) FROM sales.receipt_items) AS items, (SELECT count(*) FROM etl.file_loads) AS files;"
```

Ожидаемо: `18 | 53 | 4`.

## Формат выгрузки

Файл называется `{shop}_{cash}.csv`, например `11_2.csv` – магазин 11, касса 2.
В одном магазине может быть несколько касс, у каждой свой файл.

| Колонка | Тип | Смысл |
|---|---|---|
| `doc_id` | строка | идентификатор чека, например `CHK-0102-20261130-000001` |
| `item` | строка | товар |
| `category` | строка | категория |
| `amount` | целое | количество |
| `price` | число | цена за единицу без скидки |
| `discount` | число | сумма скидки на позицию, может быть 0 |

Один чек – несколько строк с одинаковым `doc_id`. Отдельной колонки с датой
в csv нет: дата закодирована в `doc_id` и проверяется при загрузке.

Кодировка UTF-8, разделитель – запятая, десятичная точка. Пример лежит в
`data/samples/`.

## Как работает загрузчик

1. `run.py` берет из `data/incoming` только файлы `shop_cash.csv`,
   остальные игнорирует.
2. `validation.py` проверяет файл целиком: шапку, числа, дату, скидки,
   порядок чеков.
3. `run.py` считает SHA-256 и через `database.py` смотрит в `etl.file_loads`,
   не загружали ли файл раньше.
4. `database.py` в одной транзакции пишет магазин, кассу, чек, позиции
   и запись журнала.
5. `run.py` после коммита переносит файл в `data/archive/ГГГГ-ММ-ДД/`.
   Если проверка не прошла – в `data/rejected/ГГГГ-ММ-ДД/`.

Важные правила:

- **все или ничего**: первая ошибка отклоняет весь файл, частичной загрузки нет;
- **идемпотентность**: повторный файл с тем же именем и хешем не добавит строк;
- **дубли чеков**: если `doc_id` уже есть, позиции не дублируются;
- **перегенерированный файл**: если имя новое, а `doc_id` старые, в лог попадет
  предупреждение «данные не обновлены»; исправления автоматически не применяются;
- **лишние файлы** не ломают загрузку, а попадают в лог с предупреждением;
- **advisory lock** не дает двум запускам работать одновременно;
- **атомарная запись**: генератор пишет `.tmp` и переименовывает файл только целиком,
  поэтому загрузчик не увидит недописанный csv.

## Результат автоматического запуска

09.12.2026 cron сработал без ручного запуска:

- **08:00** – генератор создал 15 файлов: 5 магазинов × 3 кассы;
- **08:30** – загрузчик перенес их в `data/archive/2026-12-09/` и записал в PostgreSQL;
- в базе: 5 магазинов, 15 касс, 1 212 чеков, 3 626 позиций,
  19 записей в `etl.file_loads`.

19 записей – это 4 файла ручного теста 2×2 и 15 файлов автоматического запуска.
Скриншоты `18 / 53 / 4` – ручной тест, а не дневной объем: cron использует
настройки `.env` (5 магазинов × 3 кассы).

## Как проверять

Подробные команды – `docs/how-to-check.md`: SSH, cron, архив, логи, счетчики
и DBeaver через SSH-туннель.

Коротко:

- `crontab -l` – расписание;
- `ls data/archive/$(date +%F)` – файлы за сегодня;
- `tail logs/cron.log` – что сделал cron;
- `psql ...` – счетчики в базе;
- `uv run pytest -q` – тесты проверки csv.

## Расписание

Для Linux используется cron. Пример – `scripts/crontab.example`:

```cron
0 8 * * 1-6 cd /home/etl/sales-data-etl && .venv/bin/python generate_sales.py >> logs/cron.log 2>&1
30 8 * * *   cd /home/etl/sales-data-etl && .venv/bin/python run.py --sale-date "$(date +\%F)" >> logs/cron.log 2>&1
```

- генерация – каждый день кроме воскресенья (`1-6` – понедельник–суббота);
- загрузка – каждый день, включая воскресенье (если файлов нет, `run.py` завершится без ошибки);
- `%` в crontab экранируется как `\%`;
- cron использует часовой пояс сервера. Проверь `timedatectl` и при необходимости
  поставь `Europe/Moscow`.

Установка:

```bash
crontab -e
# вставить строки из scripts/crontab.example, поправив путь
crontab -l
```

Для Windows ту же роль играет Планировщик задач, но финальный запуск проекта
планируется на Ubuntu.

## Развертывание на VPS

Ниже – краткий путь для Ubuntu 24.04. Подробный чек-лист с проверками
и типовыми ошибками – `docs/server-deploy.md`.

### 1. Пакеты

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip postgresql git
```

### 2. Код

```bash
git clone <адрес-репозитория> /home/etl/sales-data-etl
cd /home/etl/sales-data-etl
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### 3. Настройки

```bash
cp .env.example .env
nano .env
```

Задать пароль `sales_etl` в `DB_PASSWORD`. Остальные пути уже относительные.

### 4. База

```bash
sudo -u postgres psql -f sql/01_create_database.sql
psql -U sales_etl -h localhost -d sales_dw -f sql/02_create_schema.sql
```

Первая команда создаст роль и базу, вторая – схемы и таблицы. Пароль
`sales_etl` вводится в psql и в файлах не хранится.

### 5. Часовой пояс и расписание

```bash
sudo timedatectl set-timezone Europe/Moscow
date
crontab -e
```

Вставить строки из `scripts/crontab.example`, поправив путь к проекту.
Проверить:

```bash
crontab -l
tail -f logs/cron.log
```

### 6. Скриншоты для сдачи

Скриншоты лежат в `img/`. Нажми на картинку, чтобы открыть полный размер.

<table>
  <tr>
    <td align="center"><a href="img/01-crontab.png"><img src="img/01-crontab.png" width="280" alt="Расписание cron"></a><br><sub>Расписание cron</sub></td>
    <td align="center"><a href="img/02-tables.png"><img src="img/02-tables.png" width="280" alt="Таблицы базы"></a><br><sub>Таблицы в PostgreSQL</sub></td>
    <td align="center"><a href="img/03-counts.png"><img src="img/03-counts.png" width="280" alt="Ручной тест 2×2"></a><br><sub>Ручной тест 2×2</sub></td>
  </tr>
  <tr>
    <td align="center"><a href="img/04-cron-result.png"><img src="img/04-cron-result.png" width="280" alt="Проверка следующего дня"></a><br><sub>Проверка следующего дня</sub></td>
    <td align="center"><a href="img/05-dbeaver-check.png"><img src="img/05-dbeaver-check.png" width="280" alt="DBeaver: подключение"></a><br><sub>DBeaver: подключение</sub></td>
    <td align="center"><a href="img/06-tables-check.png"><img src="img/06-tables-check.png" width="280" alt="DBeaver: таблицы и запросы"></a><br><sub>DBeaver: таблицы и запросы</sub></td>
  </tr>
</table>

- [Расписание cron](img/01-crontab.png) – вывод `crontab -l` и статус службы;
- [Таблицы базы](img/02-tables.png) – `sales`, `etl` и view;
- [Ручной тест 2×2](img/03-counts.png) – 2 магазина, 4 кассы, 18 чеков, 53 позиции;
- [Проверка следующего дня](img/04-cron-result.png) – 15 файлов, 1 212 чеков,
  3 626 позиций, 19 записей журнала;
- [DBeaver через SSH-туннель](img/05-dbeaver-check.png) – успешное подключение
  к `sales_dw` и просмотр базы с ноутбука;
- [Схемы и результаты запросов в DBeaver](img/06-tables-check.png) – таблицы
  `sales`/`etl`, SQL-запросы и строки `receipt_totals`.

## Логи

- `logs/generate_ГГГГ-ММ-ДД.log` – генератор;
- `logs/load_ГГГГ-ММ-ДД.log` – загрузчик;
- `logs/cron.log` – stdout и stderr из cron.

Логи в git не попадают.

## Ограничения

- формат `doc_id` – контракт между генератором и загрузчиком;
- магазины и кассы – от 1 до 99 (двузначный формат);
- цена и скидка – не больше 2 знаков после запятой;
- файл загружается целиком или не загружается вовсе;
- перегенерированный файл с теми же `doc_id` не обновляет старые данные:
  чтобы применить исправления, нужно удалить старые чеки и запись `etl.file_loads`
  или сгенерировать новые `doc_id`;
- `--dry-run` проверяет формат, но не ищет дубли в базе;
- данные синтетические.

## Данные

Пример выгрузки – `data/samples/`, описание полей – `docs/data-dictionary.md`.
Данные сгенерированы скриптом проекта и не содержат персональных данных.

## Проверка кода

```powershell
uv run ruff check .
uv run pytest -q
```

## Ссылка на репозиторий

https://github.com/EkaterinaDyuke/sales-data-etl
