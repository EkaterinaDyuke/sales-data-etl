# Деплой на VPS

Чек-лист для Ubuntu 24.04. Пример — сервер Reg.ru, но шаги подойдут любому VPS.
Команды выполняются по SSH. Если что-то идет не так, останавливаемся и читаем ошибку,
а не повторяем наугад.

## 0. Что должно быть готово

- последний коммит в проекте;
- IP сервера и пароль root (пароль в чат не пишем);
- выбран тариф: 2 ГБ RAM, 40 ГБ SSD/NVMe, Ubuntu 24.04;
- локально установлен `scp` (в Windows он есть).

## 1. Создать сервер

В панели провайдера:

- регион — Москва или Санкт-Петербург;
- ОС — **Ubuntu 24.04 LTS**;
- 2 ГБ RAM;
- 40 ГБ SSD/NVMe;
- 1–2 vCPU;
- публичный IPv4;
- оплата на день/месяц, без годовой предоплаты.

Записать IP. Пароль root хранить только в менеджере паролей.

## 2. Первый вход и пакеты

```bash
ssh root@IP
```

Дальше на сервере:

```bash
apt update && apt upgrade -y
apt install -y python3 python3-venv python3-pip postgresql git ufw
timedatectl set-timezone Europe/Moscow
date
```

`date` должен показать московское время. Cron будет использовать именно его.

## 3. Пользователь etl

Работать под root можно, но лучше отдельный пользователь.

```bash
adduser etl
usermod -aG sudo etl
su - etl
```

Если решишь остаться root, замени `/home/etl` на `/root` во всех путях ниже.

## 4. Код на сервер

На **локальном компьютере** из папки проекта:

```powershell
# собирает tar.gz только из закоммиченных файлов
git archive --format=tar.gz -o sales-data-etl.tar.gz HEAD:projects/2026-12-sales-data-etl

# копирует архив на сервер
scp sales-data-etl.tar.gz root@IP:/home/etl/
```

На сервере под root:

```bash
chown etl:etl /home/etl/sales-data-etl.tar.gz
su - etl
tar -xzf sales-data-etl.tar.gz
cd sales-data-etl
ls
```

В папке должны быть `run.py`, `validation.py`, `database.py`, `sql/`, `requirements.txt`.

Альтернатива: если репозиторий уже опубликован на GitHub, вместо архива:

```bash
git clone <адрес-репозитория> /home/etl/sales-data-etl
```

## 5. Python-окружение

```bash
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
.venv/bin/python --version
```

Ожидаемо Python 3.12.x. Если на сервере 3.14 и пакеты не ставятся, скажи —
поставим 3.12 через `uv` или скорректируем окружение.

## 6. База данных

```bash
sudo -u postgres psql -f sql/01_create_database.sql
```

- создаст роль `sales_etl`;
- `\password` попросит новый пароль два раза;
- создаст базу `sales_dw` в UTF8.

Если `postgres` не может прочитать файл из `/home/etl`, скопируй его в `/tmp`:

```bash
cp sql/01_create_database.sql /tmp/
sudo -u postgres psql -f /tmp/01_create_database.sql
```

Дальше схема:

```bash
psql -U sales_etl -h localhost -d sales_dw -f sql/02_create_schema.sql
```

Проверка:

```bash
psql -U sales_etl -h localhost -d sales_dw -c "\dt sales.*"
psql -U sales_etl -h localhost -d sales_dw -c "\dt etl.*"
```

Ожидаемо 4 таблицы в `sales`, 1 в `etl` и view `sales.receipt_totals`.

## 7. Настройки

```bash
cp .env.example .env
chmod 600 .env
nano .env
```

Поставь пароль `sales_etl` в `DB_PASSWORD`. Остальные пути уже относительные.
В `.env` не должно быть пароля root и других секретов.

## 8. Проверка до cron

```bash
.venv/bin/python generate_sales.py --date "$(date +%F)" --shops 2 --cash-per-shop 2 --receipts-min 3 --receipts-max 5 --force
.venv/bin/python run.py --dry-run
.venv/bin/python run.py --sale-date "$(date +%F)"
```

Ожидаемо:

- 4 файла;
- dry-run без ошибок;
- загрузка без ошибок, файлы ушли в `data/archive/ГГГГ-ММ-ДД/`.

Проверка базы:

```bash
psql -U sales_etl -h localhost -d sales_dw -c "SELECT (SELECT count(*) FROM sales.receipts) AS receipts, (SELECT count(*) FROM sales.receipt_items) AS items, (SELECT count(*) FROM etl.file_loads) AS files;"
```

Числа должны совпасть с логом.

## 9. Cron

```bash
crontab -e
```

Вставь строки из `scripts/crontab.example`:

```cron
0 8 * * 1-6 cd /home/etl/sales-data-etl && .venv/bin/python generate_sales.py >> logs/cron.log 2>&1
30 8 * * * cd /home/etl/sales-data-etl && .venv/bin/python run.py --sale-date "$(date +\%F)" >> logs/cron.log 2>&1
```

Проверка:

```bash
crontab -l
tail -f logs/cron.log
```

Если хочешь проверить cron сразу, временно поставь запуск на следующую минуту,
дождись срабатывания и верни расписание обратно.

## 10. Скриншоты

Смотри `img/README.md`. Нужны:

- `crontab -l`;
- список таблиц `sales` и `etl`;
- счетчики чеков и позиций.

Скриншоты сохраняй в `img/` локального проекта. Не показывай пароли и `.env`.

## 11. После проверки

- сервер можно закрыть после ревью;
- если оставляешь, помни про оплату;
- публичный GitHub-репозиторий собираем отдельно из `C:\My projects`.

## Если что-то упало

- `psql: password authentication failed` – проверь пароль `sales_etl` и `.env`;
- `postgresql.service` не запущен – `systemctl status postgresql`;
- `ModuleNotFoundError` – проверь, что команды запускаются через `.venv/bin/python`;
- cron ничего не делает – проверь `crontab -l`, путь в `cd` и `logs/cron.log`;
- файл не читается – проверь права: `ls -l`, `chmod 600 .env`.

Не чини наугад: пришли текст ошибки и команду, которую выполнял.
