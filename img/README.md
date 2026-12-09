# Скриншоты для сдачи

Положи сюда шесть скриншотов. Имена лучше не менять.

## 01-crontab.png

Что снять: вывод команды

```bash
crontab -l
```

Должны быть видны две строки:

- генерация `0 8 * * 1-6`;
- загрузка `30 8 * * *`.

## 02-tables.png

Что снять: список таблиц в PostgreSQL.

```bash
psql -U sales_etl -d sales_dw -c "\dt sales.*"
psql -U sales_etl -d sales_dw -c "\dt etl.*"
```

На скриншоте должны быть:

- `sales.shops`
- `sales.cash_registers`
- `sales.receipts`
- `sales.receipt_items`
- `etl.file_loads`

## 03-counts.png

Что снять: счетчики после загрузки.

```bash
psql -U sales_etl -d sales_dw -c "SELECT (SELECT count(*) FROM sales.receipts) AS receipts, (SELECT count(*) FROM sales.receipt_items) AS items, (SELECT count(*) FROM etl.file_loads) AS files;"
```

Числа должны совпадать с логом загрузки. Это ручной тест 2×2: 2 магазина,
4 кассы, 18 чеков, 53 позиции, 4 файла.

## 04-cron-result.png

Что снять: проверку на следующий день после настройки cron.

```bash
ls -1 data/archive/2026-12-09
psql -U sales_etl -h localhost -d sales_dw -c "SELECT (SELECT count(*) FROM sales.shops) AS shops, (SELECT count(*) FROM sales.cash_registers) AS cash_registers, (SELECT count(*) FROM sales.receipts) AS receipts, (SELECT count(*) FROM sales.receipt_items) AS items, (SELECT count(*) FROM etl.file_loads) AS files;"
```

Ожидаемо:

- 15 файлов за 09.12.2026;
- 5 / 15 / 1212 / 3626 / 19.

Это доказательство, что cron сработал сам, без ручного запуска.

## 05-dbeaver-check.png

Что снять: DBeaver после успешного `Тест соединения`.

На скриншоте видно:

- Host `localhost`, Port `5433`;
- Database `sales_dw`;
- Username `sales_etl`;
- сообщение «Соединено».

Пароль в поле должен быть замаскирован точками. Это подключение
через SSH-туннель: PostgreSQL снаружи закрыт, DBeaver идет через `etl@сервер`.

## 06-tables-check.png

Что снять: DBeaver с раскрытыми схемами и результатом SQL-запросов.

На скриншоте видно:

- схемы `etl` и `sales`, таблицы и view;
- SQL-запросы: количество чеков, позиций, файлов, разбивка по дням;
- строки `receipt_totals` с `doc_id`, датой, магазином, кассой и файлом.

Это дополнительное доказательство, что данные не только лежат в базе,
но и читаются через обычный клиент.

## Как сохранить

- Windows: `Win + Shift + S`, выделить область, сохранить в `img/`.
- Linux: сделать скриншот терминала и сохранить сюда же.
- Не показывать пароли, `.env`, ключи и лишние IP, если не хочешь.

Скриншоты попадут в git, поэтому перед коммитом проверь, что на них нет секретов.
