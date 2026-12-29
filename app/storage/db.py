"""PostgreSQL 연결과 테이블. 관리자, 수집용, 읽기 전용 계정을 나눈다."""
import psycopg
from psycopg import sql

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    corp_code   CHAR(8) PRIMARY KEY,
    corp_name   TEXT NOT NULL,
    stock_code  TEXT NOT NULL DEFAULT '',
    modify_date TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS companies_name_idx ON companies (corp_name);

CREATE TABLE IF NOT EXISTS disclosures (
    rcept_no  CHAR(14) PRIMARY KEY,
    corp_code CHAR(8) NOT NULL REFERENCES companies (corp_code),
    report_nm TEXT NOT NULL,
    flr_nm    TEXT NOT NULL,
    rcept_dt  DATE NOT NULL,
    rm        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS disclosures_corp_date_idx
    ON disclosures (corp_code, rcept_dt DESC);

CREATE TABLE IF NOT EXISTS sync_log (
    corp_code    CHAR(8) PRIMARY KEY REFERENCES companies (corp_code),
    covered_from DATE NOT NULL,
    covered_to   DATE NOT NULL,
    synced_at    TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS company_sync (
    id           INT PRIMARY KEY CHECK (id = 1),
    attempted_at TIMESTAMPTZ,
    synced_at    TIMESTAMPTZ,
    row_count    INT
);
"""


def _connect(user, password, **kwargs):
    return psycopg.connect(
        host=config.DB_HOST,
        port=config.DB_PORT,
        dbname=config.DB_NAME,
        user=user,
        password=password,
        connect_timeout=5,
        autocommit=True,  # 묶어야 하는 작업은 conn.transaction()으로 명시한다
        **kwargs,
    )


def connect_admin():
    """관리자(슈퍼유저). init에서만 쓴다."""
    return _connect(config.DB_ADMIN, config.require("POSTGRES_PASSWORD"))


def connect():
    """수집용. 읽기와 추가·수정만 할 수 있다."""
    return _connect(config.DB_WRITER, config.require("POSTGRES_WRITER_PASSWORD"))


def connect_reader():
    """조회용. SELECT만 할 수 있다."""
    return _connect(config.DB_READER, config.require("POSTGRES_READER_PASSWORD"))


def create_tables(conn):
    conn.execute(SCHEMA)


def _ensure_role(conn, name, password):
    role = sql.Identifier(name)
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone()
    # 서버 로그에 평문이 남지 않게 해시로 바꿔서 보낸다
    hashed = conn.pgconn.encrypt_password(password.encode(), name.encode(), b"scram-sha-256")
    conn.execute(
        sql.SQL("{} ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
            sql.SQL("ALTER" if exists else "CREATE"), role, sql.Literal(hashed.decode())
        )
    )
    return role


def init_db(conn):
    """테이블과 계정을 만든다. 관리자 연결이 필요하고, 여러 번 실행해도 된다."""
    writer_password = config.require("POSTGRES_WRITER_PASSWORD")
    reader_password = config.require("POSTGRES_READER_PASSWORD")
    tables = sql.SQL("companies, disclosures, sync_log, company_sync")
    database = sql.Identifier(config.DB_NAME)
    with conn.transaction():
        create_tables(conn)
        writer = _ensure_role(conn, config.DB_WRITER, writer_password)
        reader = _ensure_role(conn, config.DB_READER, reader_password)
        conn.execute(sql.SQL("REVOKE TEMPORARY ON DATABASE {} FROM PUBLIC").format(database))
        conn.execute(sql.SQL("GRANT TEMPORARY ON DATABASE {} TO {}").format(database, writer))
        conn.execute(
            "REVOKE EXECUTE ON FUNCTION lo_create(oid), lo_creat(integer), "
            "lo_from_bytea(oid, bytea) FROM PUBLIC"
        )
        for role in (writer, reader):
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
        conn.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE ON {} TO {}").format(tables, writer))
        conn.execute(sql.SQL("GRANT SELECT ON {} TO {}").format(tables, reader))
        conn.execute(sql.SQL("ALTER ROLE {} SET statement_timeout = '5s'").format(reader))
