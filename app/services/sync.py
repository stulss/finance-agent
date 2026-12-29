"""수집해서 저장한다.

실행:
  python -m app.services.sync init        (처음 한 번: 테이블과 DB 계정 만들기)
  python -m app.services.sync companies
  python -m app.services.sync disclosures 삼성전자 [--days 365] [--force]
"""
import argparse
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import psycopg

from app import config
from app.dart import client, corp_code, disclosures
from app.storage import db, repository

VIEW_URL = "https://dart.fss.or.kr/dsaf001/main.do?rcpNo={}"


@dataclass
class SyncResult:
    fetched: bool  # 이번에 OpenDART에서 받았는가
    total: int = 0
    new: int = 0
    synced_at: datetime | None = None
    error: str | None = None  # 받기에 실패해 저장분을 쓰는 이유
    covered_from: date | None = None  # 저장분이 실제로 덮는 기간
    covered_to: date | None = None


def now_kst():
    return datetime.now(config.KST)


def sync_companies(conn):
    repository.record_company_attempt(conn, now_kst())
    total, changed = repository.upsert_companies(conn, corp_code.fetch_corps())
    repository.record_company_success(conn, now_kst(), total)
    return total, changed


def is_fresh(log, begin, end, now):
    """저장분이 요청한 기간을 덮고, 받은 지 얼마 안 됐는가."""
    return (
        log is not None
        and log["covered_from"] <= begin
        and log["covered_to"] >= end
        and now - log["synced_at"] < timedelta(seconds=config.DISCLOSURE_TTL_SECONDS)
    )


def period(days, now):
    if not 1 <= days <= config.MAX_DAYS:
        raise ValueError(f"기간은 1~{config.MAX_DAYS}일이어야 합니다.")
    end = now.date()
    return end - timedelta(days=days), end


def ensure_disclosures(conn, code, days=config.DEFAULT_DAYS, now=None, force=False):
    """저장분이 없거나 오래됐거나 기간이 모자랄 때만 다시 받는다."""
    now = now or now_kst()
    begin, end = period(days, now)
    log = repository.get_sync_log(conn, code)
    if not force and is_fresh(log, begin, end, now):
        return SyncResult(fetched=False, synced_at=log["synced_at"])
    try:
        rows = disclosures.fetch_disclosures(code, begin, end)
    except client.DartError as error:
        if log is None:
            raise  # 저장분이 없으면 실패를 그대로 알린다
        return SyncResult(
            fetched=False, synced_at=log["synced_at"], error=str(error),
            covered_from=log["covered_from"], covered_to=log["covered_to"],
        )
    new = repository.save_disclosures(conn, code, rows, begin, end, now)
    return SyncResult(fetched=True, total=len(rows), new=new, synced_at=now)


def pick_company(matches, name):
    """하나로 정할 수 있으면 돌려주고, 아니면 None."""
    exact = [c for c in matches if c["corp_name"] == " ".join(name.split())]
    listed = [c for c in exact if c["stock_code"]]
    for group in (listed, exact):  # 일부만 같은 이름은 자동으로 고르지 않는다
        if len(group) == 1:
            return group[0]
    return None


def clean(text):
    """외부에서 받은 글자 중 터미널을 조작할 수 있는 제어 문자를 뺀다."""
    return "".join(ch for ch in str(text) if ch.isprintable())


def stamp(value):
    return value.astimezone(config.KST).strftime("%Y-%m-%d %H:%M")


def run_companies(conn):
    started = time.perf_counter()
    total, changed = sync_companies(conn)
    print(f"회사 {total:,}곳 확인, 새로 저장하거나 바뀐 회사 {changed:,}곳 "
          f"({time.perf_counter() - started:.1f}초)")


def run_disclosures(conn, name, days, force):
    listed_at = repository.companies_synced_at(conn)
    if listed_at is None:
        raise SystemExit("회사 목록이 없습니다. 먼저 companies 명령을 실행하세요.")
    matches = repository.find_companies(conn, name)
    company = pick_company(matches, name)
    if company is None:
        print(f"회사 목록 기준: {stamp(listed_at)}")
        if not matches:
            raise SystemExit(f"회사를 찾지 못했습니다: {name}")
        for c in matches:
            print(f"  후보: {clean(c['corp_name'])} (종목코드 {clean(c['stock_code']) or '없음'})")
        raise SystemExit("회사 이름을 더 정확히 입력하세요.")

    now = now_kst()
    result = ensure_disclosures(conn, company["corp_code"], days, now=now, force=force)
    if result.error:
        print(f"주의: {clean(result.error)}. {stamp(result.synced_at)}에 받은 저장분을 보여줍니다.")
        print(f"      저장분은 {result.covered_from} ~ {result.covered_to} 기간만 있습니다.")
    elif result.fetched:
        print(f"OpenDART에서 {result.total}건 받음, 새로 저장 {result.new}건")
    else:
        print(f"저장분 사용 ({stamp(result.synced_at)}에 받음)")

    begin, end = period(days, now)
    with db.connect_reader() as reader:
        rows = repository.list_disclosures(reader, company["corp_code"], begin, end)
    print(f"\n{clean(company['corp_name'])} 최근 공시 ({begin} ~ {end}, 최대 {repository.LIST_LIMIT}건)")
    if not rows:
        print("  저장된 공시가 없습니다.")
    for row in rows:
        mark = f" [{clean(row['rm'])}]" if row["rm"] else ""
        print(f"  {row['rcept_dt']} {clean(row['report_nm'])}{mark}")
        print(f"    {VIEW_URL.format(clean(row['rcept_no']))}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="공시 수집")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="테이블과 DB 계정 만들기 (처음 한 번)")
    commands.add_parser("companies", help="회사 목록 받기")
    one = commands.add_parser("disclosures", help="회사 한 곳의 공시 받기")
    one.add_argument("name")
    one.add_argument("--days", type=int, default=config.DEFAULT_DAYS)
    one.add_argument("--force", action="store_true", help="저장분이 있어도 다시 받기")
    args = parser.parse_args(argv)

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        if args.command == "init":
            with db.connect_admin() as admin:
                db.init_db(admin)
            print("테이블과 DB 계정을 준비했습니다.")
            return
        with db.connect() as conn:
            if args.command == "companies":
                run_companies(conn)
            else:
                run_disclosures(conn, args.name, args.days, args.force)
    except (config.ConfigError, client.DartError, ValueError) as error:
        raise SystemExit(clean(error))  # DART가 보낸 문구가 들어 있을 수 있다
    except (psycopg.errors.UndefinedTable, psycopg.errors.InsufficientPrivilege):
        raise SystemExit("DB 준비가 안 됐습니다. 먼저 init 명령을 실행하세요.")
    except psycopg.OperationalError as error:
        # 원문에는 접속 정보가 있을 수 있어 예외 종류만 보여준다
        raise SystemExit(
            f"DB 작업에 실패했습니다({type(error).__name__}). Docker Desktop, "
            "'docker compose up -d', .env의 비밀번호를 확인하세요. 처음이면 init 명령도 실행하세요."
        )


if __name__ == "__main__":
    main()
