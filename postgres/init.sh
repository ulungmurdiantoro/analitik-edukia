#!/bin/sh
# Dijalankan sekali saat volume gudang-db pertama kali dibuat (docker-entrypoint-initdb.d).
# - superset      : pemilik database metadata Superset
# - gudang_tulis  : pemilik database gudang, dipakai pengolah (olah) untuk menulis mart
# - gudang_baca   : baca-saja, dipakai koneksi database di Superset (SQL Lab tidak bisa mengubah gudang)
# Kata sandi dari .env (hanya huruf, angka, - dan _).
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" <<EOSQL
CREATE ROLE superset LOGIN PASSWORD '${SUPERSET_DB_PASSWORD}';
CREATE DATABASE superset OWNER superset;
CREATE ROLE gudang_tulis LOGIN PASSWORD '${GUDANG_TULIS_PASSWORD}';
CREATE ROLE gudang_baca LOGIN PASSWORD '${GUDANG_BACA_PASSWORD}';
CREATE DATABASE gudang OWNER gudang_tulis;
REVOKE ALL ON DATABASE gudang FROM PUBLIC;
GRANT CONNECT ON DATABASE gudang TO gudang_baca;
ALTER ROLE gudang_baca SET default_transaction_read_only = on;
EOSQL

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname gudang <<EOSQL
ALTER SCHEMA public OWNER TO gudang_tulis;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO gudang_baca;
-- Tabel mart dibuat ulang setiap pemuatan: hak baca diberikan otomatis untuk tabel baru milik gudang_tulis.
ALTER DEFAULT PRIVILEGES FOR ROLE gudang_tulis IN SCHEMA public GRANT SELECT ON TABLES TO gudang_baca;
EOSQL
