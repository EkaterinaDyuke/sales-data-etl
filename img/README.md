# Скриншоты для сдачи

Положи сюда три обязательных скриншота. Имена лучше не менять.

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

Числа должны совпадать с логом загрузки.

## Как сохранить

- Windows: `Win + Shift + S`, выделить область, сохранить в `img/`.
- Linux: сделать скриншот терминала и сохранить сюда же.
- Не показывать пароли, `.env`, ключи и лишние IP, если не хочешь.

Скриншоты попадут в git, поэтому перед коммитом проверь, что на них нет секретов.
