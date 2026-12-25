-- One-time setup, run as `postgres` before the tables exist.
-- The app gets its own role and a schema that Supabase's public web API does not expose.
CREATE ROLE ndr_app LOGIN PASSWORD :'app_password';
GRANT ndr_app TO postgres;
CREATE SCHEMA ndr AUTHORIZATION ndr_app;
ALTER ROLE ndr_app SET search_path = ndr;
