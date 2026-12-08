-- Схема и таблицы. Запускать от sales_etl:
--   "C:\Program Files\PostgreSQL\17\bin\psql.exe" -U sales_etl -d sales_dw -f sql\02_create_schema.sql
-- Повторный запуск не обновляет таблицы.
-- Если вы меняете определение таблицы, IF NOT EXISTS его проигнорирует.
-- Для чистой пересборки нужно сначала удалить схемы или написать миграцию.

SET client_encoding TO 'UTF8';

-- Две схемы: sales для бизнес-данных и etl для служебных
-- Повторный запуск безопасен (IF NOT EXISTS)
CREATE SCHEMA IF NOT EXISTS sales;
CREATE SCHEMA IF NOT EXISTS etl;

CREATE TABLE IF NOT EXISTS sales.shops (
    shop_id integer PRIMARY KEY,
    CONSTRAINT shops_id_positive CHECK (shop_id > 0)
);

CREATE TABLE IF NOT EXISTS sales.cash_registers (
    shop_id integer NOT NULL,
    cash_id integer NOT NULL,
    PRIMARY KEY (shop_id, cash_id),  -- составной ключ
    CONSTRAINT cash_registers_shop_fk FOREIGN KEY (shop_id) -- внешний ключ на магазин
        REFERENCES sales.shops (shop_id) ON DELETE RESTRICT,  -- магазин с кассами удалить нельзя
    CONSTRAINT cash_registers_id_positive CHECK (cash_id > 0)
);

-- Создаем до чеков, потому что чеки на него ссылаются
CREATE TABLE IF NOT EXISTS etl.file_loads (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_name text NOT NULL,
    file_hash text NOT NULL,
    shop_id integer NOT NULL,
    cash_id integer NOT NULL,
    sale_date date NOT NULL,
    rows_total integer NOT NULL,
    rows_loaded integer NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT file_loads_name_hash_unique UNIQUE (file_name, file_hash),  -- тот же файл с тем же содержимым дважды не загрузится
    CONSTRAINT file_loads_file_name_not_empty CHECK (length(trim(file_name)) > 0),
    CONSTRAINT file_loads_file_hash_length CHECK (length(file_hash) = 64),
    CONSTRAINT file_loads_rows_total_non_negative CHECK (rows_total >= 0),
    CONSTRAINT file_loads_rows_loaded_non_negative CHECK (rows_loaded >= 0),
    CONSTRAINT file_loads_cash_fk FOREIGN KEY (shop_id, cash_id)
        REFERENCES sales.cash_registers (shop_id, cash_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS sales.receipts (
    doc_id text PRIMARY KEY,
    shop_id integer NOT NULL,
    cash_id integer NOT NULL,
    sale_date date NOT NULL,
    file_load_id bigint NOT NULL,
    loaded_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT receipts_cash_fk FOREIGN KEY (shop_id, cash_id)  -- на кассу 
        REFERENCES sales.cash_registers (shop_id, cash_id) ON DELETE RESTRICT,
    CONSTRAINT receipts_file_load_fk FOREIGN KEY (file_load_id)  -- на запись журнала
        REFERENCES etl.file_loads (id) ON DELETE RESTRICT,
    CONSTRAINT receipts_doc_id_not_empty CHECK (length(trim(doc_id)) > 0)
);

CREATE INDEX IF NOT EXISTS receipts_sale_date_idx
    ON sales.receipts (sale_date);
CREATE INDEX IF NOT EXISTS receipts_shop_date_idx
    ON sales.receipts (shop_id, sale_date);
CREATE INDEX IF NOT EXISTS receipts_file_load_idx
    ON sales.receipts (file_load_id);

CREATE TABLE IF NOT EXISTS sales.receipt_items (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    doc_id text NOT NULL,
    line_no integer NOT NULL,
    item text NOT NULL,
    category text NOT NULL,
    amount integer NOT NULL,
    price numeric(12, 2) NOT NULL,
    discount numeric(12, 2) NOT NULL DEFAULT 0,
    CONSTRAINT receipt_items_receipt_fk FOREIGN KEY (doc_id)
        REFERENCES sales.receipts (doc_id) ON DELETE CASCADE,  -- при удалении чека позиции удаляются вместе с ним
    CONSTRAINT receipt_items_line_unique UNIQUE (doc_id, line_no),  -- от дублей
    -- Проверки: количество больше 0, цена и скидка неотрицательны,
    -- скидка не больше price * amount, названия не пустые (в validation.py тоже есть они)
    CONSTRAINT receipt_items_line_positive CHECK (line_no > 0),
    CONSTRAINT receipt_items_item_not_empty CHECK (length(trim(item)) > 0),
    CONSTRAINT receipt_items_category_not_empty CHECK (length(trim(category)) > 0),
    CONSTRAINT receipt_items_amount_positive CHECK (amount > 0),
    CONSTRAINT receipt_items_price_non_negative CHECK (price >= 0),
    CONSTRAINT receipt_items_discount_non_negative CHECK (discount >= 0),
    CONSTRAINT receipt_items_discount_not_above_total CHECK (discount <= price * amount)
);

CREATE INDEX IF NOT EXISTS receipt_items_category_idx
    ON sales.receipt_items (category);

-- Собирает по чеку дату, магазин, кассу, имя файла, число строк,
-- число единиц товара и сумму с учетом скидок.
-- Чек без позиций в него не попадет.
CREATE OR REPLACE VIEW sales.receipt_totals AS
SELECT
    r.doc_id,
    r.sale_date,
    r.shop_id,
    r.cash_id,
    f.file_name,
    COUNT(i.id) AS lines_count,
    SUM(i.amount) AS units_count,
    SUM(i.price * i.amount - i.discount) AS total_amount
FROM sales.receipts AS r
JOIN sales.receipt_items AS i ON i.doc_id = r.doc_id
JOIN etl.file_loads AS f ON f.id = r.file_load_id
GROUP BY r.doc_id, r.sale_date, r.shop_id, r.cash_id, f.file_name;

-- Документируем схемы, таблицы и ключевые поля.
COMMENT ON SCHEMA sales IS 'Данные о продажах';
COMMENT ON SCHEMA etl IS 'Служебные таблицы загрузки';
COMMENT ON TABLE sales.shops IS 'Магазины';
COMMENT ON TABLE sales.cash_registers IS 'Кассы магазинов';
COMMENT ON TABLE sales.receipts IS 'Чеки: одна строка на чек';
COMMENT ON TABLE sales.receipt_items IS 'Позиции чеков';
COMMENT ON TABLE etl.file_loads IS 'Журнал загруженных файлов';
COMMENT ON COLUMN sales.receipts.doc_id IS 'Идентификатор чека из csv';
COMMENT ON COLUMN sales.receipts.sale_date IS 'Дата продажи; проверяется по doc_id при загрузке';
COMMENT ON COLUMN sales.receipts.file_load_id IS 'Ссылка на запись журнала etl.file_loads';
COMMENT ON COLUMN sales.receipt_items.line_no IS 'Порядковый номер строки внутри чека';
COMMENT ON COLUMN sales.receipt_items.discount IS 'Сумма скидки на позицию, не больше price * amount';
COMMENT ON COLUMN etl.file_loads.file_hash IS 'SHA-256 содержимого файла';