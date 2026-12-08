-- Создание роли и базы для проекта.
-- Запускать от суперпользователя postgres:
--   "C:\Program Files\PostgreSQL\17\bin\psql.exe" -U postgres -f sql\01_create_database.sql
--
-- Пароль роли sales_etl вводится в psql и в файле не хранится.

CREATE ROLE sales_etl LOGIN;
\password sales_etl
CREATE DATABASE sales_dw
    OWNER sales_etl
    ENCODING 'UTF8'
    TEMPLATE template0;