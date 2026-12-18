-- Executed by the official postgres image only for an empty data directory.
\set ON_ERROR_STOP on
\getenv pwd APP_DB_PASSWORD
CREATE ROLE nordsec LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'pwd';
CREATE DATABASE nordsec OWNER nordsec;
