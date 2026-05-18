-- Provisioned by the Postgres image's docker-entrypoint-initdb.d hook
-- on the FIRST start of the dev compose stack only. Idempotency: this
-- file is only executed when the data dir is empty, so the `IF NOT
-- EXISTS`-style guard is implicit (nothing else creates this DB).
--
-- The conftest.py per-test fixture TRUNCATEs all tables; tables
-- themselves are created by SQLAlchemy `Base.metadata.create_all` on
-- first connect.
CREATE DATABASE papergraph_test OWNER papergraph;
