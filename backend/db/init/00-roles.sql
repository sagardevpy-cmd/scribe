-- Development/test role bootstrap. Production creates equivalent roles with secrets from the environment.
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'scribe_owner') THEN
    CREATE ROLE scribe_owner LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE PASSWORD 'scribe_owner_dev';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'scribe_app') THEN
    CREATE ROLE scribe_app LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEROLE NOINHERIT PASSWORD 'scribe_app_dev';
  END IF;
END
$$;
SELECT format('CREATE DATABASE scribe OWNER scribe_owner')
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'scribe')\gexec
\connect scribe
REVOKE ALL ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO scribe_owner;
GRANT USAGE ON SCHEMA public TO scribe_app;
