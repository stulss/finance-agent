"""테스트는 실제 인증키와 OpenDART를 쓰지 않는다. DB 테스트는 별도 DB(finance_test)에서 돈다."""
import psycopg
import pytest
import requests

from app import config
from app.storage import db

TEST_DB = "finance_test"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """모든 테스트에서 진짜 키를 가짜로 바꾸고 인터넷 호출을 막는다."""
    monkeypatch.setenv("DART_API_KEY", "test-key-not-real")

    def blocked(*args, **kwargs):
        raise AssertionError("테스트에서 실제 네트워크를 호출했습니다.")

    monkeypatch.setattr(requests, "get", blocked)
    # 나중에 Session을 써도 인터넷으로 나가지 않게 막는다
    monkeypatch.setattr(requests.Session, "request", blocked)


@pytest.fixture
def conn(monkeypatch):
    """실제 데이터가 있는 DB는 건드리지 않고, 빈 테스트 DB의 수집 계정 연결을 준다."""
    try:
        with db.connect_admin() as admin:
            if not admin.execute("SELECT 1 FROM pg_database WHERE datname = %s", (TEST_DB,)).fetchone():
                admin.execute(f"CREATE DATABASE {TEST_DB}")
    except (psycopg.OperationalError, config.ConfigError) as error:
        # 건너뛰면 설정 오류가 통과처럼 보인다
        pytest.fail(f"DB 연결 실패({type(error).__name__}). docker compose up -d 와 .env를 확인", pytrace=False)

    monkeypatch.setattr(config, "DB_NAME", TEST_DB)
    with db.connect_admin() as admin:
        admin.execute("DROP TABLE IF EXISTS sync_log, disclosures, companies, company_sync")
        db.init_db(admin)
    with db.connect() as writer:
        yield writer
