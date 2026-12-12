# Как проверять проект

Короткая инструкция для себя и для того, кто будет смотреть проект.

## Где что находится

```text
Ноутбук          GitHub              Сервер
код, git    →    публичная копия     Ubuntu, PostgreSQL, cron
```

- на ноутбуке – рабочая копия и git;
- на GitHub – код, README, SQL, тесты, скриншоты;
- на сервере – работающий проект, база и расписание.

## Проверка на сервере

### Войти

```powershell
ssh -o PubkeyAuthentication=no root@<IP-сервера>
# пароль root
```

```bash
su - etl
# пароль etl
cd ~/sales-data-etl
```

### Проверить cron

```bash
systemctl is-active cron
crontab -l
date
```

Ожидаемо:

- `active`;
- две строки: генерация `0 8 * * 1-6`, загрузка `30 8 * * *`;
- дата и время сервера.

### Проверить файлы

```bash
ls -la data/incoming
ls -la data/pending
ls -la data/archive
ls -la "data/archive/$(date +%F)"
```

Ожидаемо:

- `incoming` пуст, кроме `.gitkeep`;
- `pending` пуст, если не было временных сбоев;
- если в `pending` есть файлы – они ждут повторной загрузки;
- в `archive` есть папки по датам;
- в папке за сегодня – csv, созданные утром.

`--sale-date` проверяет только `incoming`. Файлы из `pending`
обрабатываются по дате внутри `doc_id`, поэтому вчерашняя выгрузка
может загрузиться сегодня.

### Проверить логи

```bash
ls -la logs
tail -n 50 logs/cron.log
tail -n 50 "logs/load_$(date +%F).log"
```

`cron.log` – что запускал cron. `load_...log` – что делал загрузчик.

### Проверить базу

```bash
psql -U sales_etl -h localhost -d sales_dw -c "SELECT (SELECT count(*) FROM sales.shops) AS shops, (SELECT count(*) FROM sales.cash_registers) AS cash_registers, (SELECT count(*) FROM sales.receipts) AS receipts, (SELECT count(*) FROM sales.receipt_items) AS items, (SELECT count(*) FROM etl.file_loads) AS files;"
```

Ожидаемо после дня работы cron: числа больше, чем 2 / 4 / 18 / 53 / 4.
Например, после проверки 09.12.2026 было 5 / 15 / 1212 / 3626 / 19.

Еще полезные запросы:

```sql
-- сколько чеков по дням
SELECT sale_date, count(*) AS receipts
FROM sales.receipts
GROUP BY sale_date
ORDER BY sale_date;

-- последние загрузки
SELECT file_name, sale_date, rows_total, rows_loaded, loaded_at
FROM etl.file_loads
ORDER BY loaded_at DESC;

-- пример готовых итогов по чекам
SELECT *
FROM sales.receipt_totals
LIMIT 10;
```

## DBeaver с ноутбука

Порт PostgreSQL **закрыт снаружи**, поэтому напрямую по IP не подключиться.
Нужен SSH-туннель.

### Вариант 1: туннель в терминале (проще)

В локальном PowerShell:

```powershell
ssh -N -L 5433:localhost:5432 etl@<IP-сервера>
# пароль etl
```

Что это значит:

- `-N` – не открывать удаленную консоль, только туннель;
- `-L 5433:localhost:5432` – локальный порт 5433 ведет на `localhost:5432` сервера.

Окно с туннелем не закрывай.

В DBeaver:

1. New Database Connection → PostgreSQL.
2. Host: `localhost`.
3. Port: `5433`.
4. Database: `sales_dw`.
5. Username: `sales_etl`.
6. Password: пароль `sales_etl`.
7. Test Connection → Finish.

Если 5433 занят, замени его на 5434 и в команде, и в DBeaver.

Остановить туннель: `Ctrl+C` в окне PowerShell.

### Вариант 2: SSH-туннель внутри DBeaver

В настройках подключения:

- Main: Host `localhost`, Port `5432`, Database `sales_dw`, User `sales_etl`;
- SSH: включить `Use SSH tunnel`, Host `<IP-сервера>`, Port `22`, User `etl`, пароль `etl`.

DBeaver сам поднимет локальный порт. Если не получается, вернись к варианту 1.

## Проверка на ноутбуке

```powershell
cd C:\AI_Learning\projects\2026-12-sales-data-etl
git status
uv run pytest -q
uv run ruff check .
```

Ожидаемо:

- `git status` чистый, кроме посторонних папок;
- тесты проходят;
- ruff без ошибок.

## Если что-то не так

- `crontab -l` пуст – расписание не установлено;
- в `archive` нет папки за сегодня – cron не сработал или упал;
- `cron.log` пуст – проверь путь и `systemctl status cron`;
- `psql: password authentication failed` – пароль в `.env` не совпадает с паролем роли;
- DBeaver не подключается – проверь, что туннель открыт и порт совпадает.
