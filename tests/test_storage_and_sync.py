from datetime import date, datetime, timedelta

import psycopg
import pytest

from app import config
from app.dart import client, disclosures
from app.services import sync
from app.storage import db, repository

NOW = datetime(2026, 6, 1, 12, 0, tzinfo=config.KST)


def corp(code, name, stock="", modified="20260101"):
    return {"corp_code": code, "corp_name": name, "stock_code": stock, "modify_date": modified}


def row(number, rm=""):
    return {"rcept_no": f"2026050100{number:04d}", "corp_code": "00000001", "report_nm": "보고서",
            "flr_nm": "가", "rcept_dt": date(2026, 5, 1), "rm": rm}


@pytest.fixture
def company(conn):
    repository.upsert_companies(conn, [corp("00000001", "가나전자", "000001")])
    return "00000001"


def fake_fetch(monkeypatch, rows):
    calls = []

    def fetch(code, begin, end):
        calls.append((begin, end))
        if isinstance(rows, Exception):
            raise rows
        return rows

    monkeypatch.setattr(disclosures, "fetch_disclosures", fetch)
    return calls


def test_company_upsert_writes_only_changes(conn):
    first = [corp("00000001", "가"), corp("00000002", "나")]
    assert repository.upsert_companies(conn, first) == (2, 2)
    assert repository.upsert_companies(conn, first) == (2, 0)
    assert repository.upsert_companies(conn, [corp("00000001", "다")]) == (1, 1)
    # 새 목록에서 빠진 회사는 남는다
    assert repository.find_companies(conn, "나")[0]["corp_code"] == "00000002"


def test_empty_or_failing_company_list_keeps_old_data(conn):
    repository.upsert_companies(conn, [corp("00000001", "가")])
    with pytest.raises(ValueError):
        repository.upsert_companies(conn, [])

    def broken():
        yield corp("00000002", "나")
        raise client.DartError("중간 실패")

    with pytest.raises(client.DartError):
        repository.upsert_companies(conn, broken())
    assert conn.execute("SELECT count(*) FROM companies").fetchone()[0] == 1


def test_find_companies(conn):
    repository.upsert_companies(conn, [
        corp("00000001", "가나전자", "000001"), corp("00000002", "가나전자"),
        corp("00000003", "가나전자서비스")])
    matches = repository.find_companies(conn, "  가나전자 ")
    assert [c["corp_code"] for c in matches] == ["00000001", "00000002"]
    assert sync.pick_company(matches, "가나전자")["corp_code"] == "00000001"
    assert repository.find_companies(conn, "전자서비")[0]["corp_code"] == "00000003"
    for hostile in ("%", "_", "' OR '1'='1", "; DROP TABLE companies; --", "   "):
        assert repository.find_companies(conn, hostile) == []


def test_second_run_adds_nothing_and_skips_api(conn, company, monkeypatch):
    calls = fake_fetch(monkeypatch, [row(1), row(2)])
    first = sync.ensure_disclosures(conn, company, 30, now=NOW)
    assert (first.fetched, first.new) == (True, 2)
    second = sync.ensure_disclosures(conn, company, 30, now=NOW + timedelta(minutes=5))
    assert second.fetched is False and len(calls) == 1
    forced = sync.ensure_disclosures(conn, company, 30, now=NOW, force=True)
    assert (forced.fetched, forced.new) == (True, 0)


def test_refetch_when_expired_or_longer_period(conn, company, monkeypatch):
    calls = fake_fetch(monkeypatch, [row(1)])
    sync.ensure_disclosures(conn, company, 30, now=NOW)
    sync.ensure_disclosures(conn, company, 365, now=NOW)  # 더 긴 기간
    sync.ensure_disclosures(conn, company, 30, now=NOW + timedelta(hours=2))  # 만료
    sync.ensure_disclosures(conn, company, 30, now=NOW + timedelta(days=1))  # 날짜가 바뀜
    assert len(calls) == 4


def test_correction_mark_is_updated(conn, company, monkeypatch):
    fake_fetch(monkeypatch, [row(1)])
    sync.ensure_disclosures(conn, company, 60, now=NOW)
    fake_fetch(monkeypatch, [row(1, rm="정")])
    sync.ensure_disclosures(conn, company, 60, now=NOW, force=True)
    saved = repository.list_disclosures(conn, company, date(2026, 4, 1), date(2026, 6, 1))
    assert [r["rm"] for r in saved] == ["정"]


def test_api_failure_falls_back_to_saved_data(conn, company, monkeypatch):
    fake_fetch(monkeypatch, client.DartError("실패"))
    with pytest.raises(client.DartError):
        sync.ensure_disclosures(conn, company, 30, now=NOW)  # 저장분 없음
    fake_fetch(monkeypatch, [row(1)])
    sync.ensure_disclosures(conn, company, 30, now=NOW)
    fake_fetch(monkeypatch, client.DartError("실패"))
    stale = sync.ensure_disclosures(conn, company, 30, now=NOW + timedelta(hours=2))
    assert stale.fetched is False and stale.error == "실패" and stale.synced_at == NOW
    longer = sync.ensure_disclosures(conn, company, 365, now=NOW)
    assert longer.error and longer.covered_from == date(2026, 5, 2)  # 30일치만 있다고 알린다


def test_invalid_period(conn, company):
    for days in (0, -1, config.MAX_DAYS + 1):
        with pytest.raises(ValueError):
            sync.ensure_disclosures(conn, company, days, now=NOW)


def test_midnight_refetches_even_within_ttl(conn, company, monkeypatch):
    calls = fake_fetch(monkeypatch, [row(1)])
    sync.ensure_disclosures(conn, company, 30, now=NOW.replace(hour=23, minute=50))
    sync.ensure_disclosures(conn, company, 30, now=NOW.replace(day=2, hour=0, minute=10))
    assert len(calls) == 2  # 20분밖에 안 지났지만 날짜가 바뀌었다


def test_partial_name_is_not_picked_automatically(conn):
    repository.upsert_companies(conn, [corp("00000001", "가나뱅크", "000001")])
    matches = repository.find_companies(conn, "가나")
    assert len(matches) == 1 and sync.pick_company(matches, "가나") is None


@pytest.mark.parametrize("statement", [
    "DELETE FROM companies", "DROP TABLE disclosures", "CREATE TABLE hack (id int)",
    "CREATE TEMP TABLE hack (id int)", "SELECT lo_from_bytea(0, 'x')",
])
def test_reader_account_cannot_write(conn, statement):
    with db.connect_reader() as reader:
        reader.execute("SELECT count(*) FROM companies")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            reader.execute(statement)


def test_writer_account_cannot_delete_or_run_programs(conn):
    for statement in ("DELETE FROM companies", "DROP TABLE disclosures",
                      "COPY companies FROM PROGRAM 'id'"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(statement)


def test_list_filters_company_period_order_and_limit(conn, company):
    repository.upsert_companies(conn, [corp("00000002", "다라전자", "000002")])
    mine = [dict(row(n), rcept_dt=date(2026, 5, n)) for n in range(1, 13)]
    old = dict(row(90), rcept_dt=date(2025, 1, 1))
    other = dict(row(91), corp_code="00000002", rcept_dt=date(2026, 5, 20))
    repository.save_disclosures(conn, company, mine + [old], date(2025, 1, 1), date(2026, 6, 1), NOW)
    repository.save_disclosures(conn, "00000002", [other], date(2026, 1, 1), date(2026, 6, 1), NOW)
    saved = repository.list_disclosures(conn, company, date(2026, 1, 1), date(2026, 6, 1))
    assert [r["rcept_dt"].day for r in saved] == list(range(12, 2, -1))


def test_unchanged_disclosure_is_not_rewritten(conn, company):
    def version():
        return conn.execute("SELECT xmin::text FROM disclosures").fetchone()[0]

    args = (conn, company, [row(1)], date(2026, 1, 1), date(2026, 6, 1), NOW)
    repository.save_disclosures(*args)
    before = version()
    repository.save_disclosures(*args)
    assert version() == before


def test_duplicate_company_keeps_latest(conn):
    repository.upsert_companies(conn, [
        corp("00000001", "옛이름", modified="20200101"),
        corp("00000001", "새이름", modified="20260101")])
    assert repository.find_companies(conn, "새이름")


def test_listed_company_wins_regardless_of_code_order(conn):
    repository.upsert_companies(conn, [
        corp("00000001", "가나전자"), corp("00000002", "가나전자", "000001")])
    matches = repository.find_companies(conn, "가나전자")
    assert matches[0]["corp_code"] == "00000002"
    assert sync.pick_company(matches, "가나전자")["corp_code"] == "00000002"
    twins = [dict(matches[0]), dict(matches[0], corp_code="00000003")]
    assert sync.pick_company(twins, "가나전자") is None


@pytest.mark.parametrize("statement", [
    "INSERT INTO companies (corp_code, corp_name) VALUES ('99999999', 'x')",
    "UPDATE companies SET corp_name = 'x'",
])
def test_reader_cannot_insert_or_update(conn, statement):
    with db.connect_reader() as reader:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            reader.execute(statement)


def test_cli_output_and_error_are_cleaned(conn, company, monkeypatch, capsys):
    repository.record_company_attempt(conn, NOW)
    repository.record_company_success(conn, NOW, 1)
    monkeypatch.setattr(sync, "now_kst", lambda: NOW)
    fake_fetch(monkeypatch, [dict(row(1), report_nm="보고\x1b[2J서")])
    sync.main(["disclosures", "가나전자", "--days", "60"])
    out = capsys.readouterr().out
    assert "보고[2J서" in out and "\x1b" not in out
    fake_fetch(monkeypatch, client.DartError("나쁨\x1b[2J"))
    repository.upsert_companies(conn, [corp("00000002", "다라전자", "000002")])
    with pytest.raises(SystemExit) as stopped:
        sync.main(["disclosures", "다라전자"])
    assert "나쁨" in str(stopped.value) and "\x1b" not in str(stopped.value)
