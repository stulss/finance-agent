"""저장과 조회 SQL. 값은 항상 %s 자리표시자로 넘긴다."""

LIST_LIMIT = 10  # 한 번에 보여주는 공시 건수


def upsert_companies(conn, corps):
    """회사 목록을 임시 표에 넣고, 새로 생겼거나 바뀐 행만 반영한다.

    (전체 건수, 바뀐 건수)를 돌려준다. 목록에서 빠진 회사는 지우지 않는다.
    """
    with conn.transaction():
        conn.execute(
            "CREATE TEMP TABLE incoming (LIKE companies INCLUDING DEFAULTS) ON COMMIT DROP"
        )
        total = 0
        with conn.cursor().copy(
            "COPY incoming (corp_code, corp_name, stock_code, modify_date) FROM STDIN"
        ) as copy:
            for corp in corps:
                copy.write_row(
                    (corp["corp_code"], corp["corp_name"], corp["stock_code"], corp["modify_date"])
                )
                total += 1
        if total == 0:
            raise ValueError("회사 목록이 비어 있어 저장하지 않습니다.")
        changed = conn.execute(
            """
            INSERT INTO companies AS c
            SELECT DISTINCT ON (corp_code) * FROM incoming
            ORDER BY corp_code, modify_date DESC  -- 같은 회사가 두 번 오면 최신 것
            ON CONFLICT (corp_code) DO UPDATE
            SET corp_name = EXCLUDED.corp_name,
                stock_code = EXCLUDED.stock_code,
                modify_date = EXCLUDED.modify_date
            WHERE (c.corp_name, c.stock_code, c.modify_date)
                  IS DISTINCT FROM
                  (EXCLUDED.corp_name, EXCLUDED.stock_code, EXCLUDED.modify_date)
            """
        ).rowcount
    return total, changed


def record_company_attempt(conn, now):
    conn.execute(
        """
        INSERT INTO company_sync (id, attempted_at) VALUES (1, %s)
        ON CONFLICT (id) DO UPDATE SET attempted_at = EXCLUDED.attempted_at
        """,
        (now,),
    )


def record_company_success(conn, now, row_count):
    conn.execute(
        "UPDATE company_sync SET synced_at = %s, row_count = %s WHERE id = 1",
        (now, row_count),
    )


def companies_synced_at(conn):
    row = conn.execute("SELECT synced_at FROM company_sync WHERE id = 1").fetchone()
    return row[0] if row else None


def find_companies(conn, name, limit=5):
    """이름이 똑같은 회사를 먼저 찾고, 없으면 일부가 같은 후보를 찾는다. 상장사가 앞."""
    name = " ".join(name.split())
    if not name:
        return []
    query = """
        SELECT corp_code, corp_name, stock_code FROM companies
        WHERE {condition}
        ORDER BY (stock_code = '') ASC, length(corp_name), corp_name, corp_code
        LIMIT %s
    """
    rows = conn.execute(query.format(condition="corp_name = %s"), (name, limit)).fetchall()
    if not rows:
        escaped = name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = conn.execute(
            query.format(condition="corp_name ILIKE %s"), (f"%{escaped}%", limit)
        ).fetchall()
    return [dict(zip(("corp_code", "corp_name", "stock_code"), row)) for row in rows]


def get_sync_log(conn, corp_code):
    row = conn.execute(
        "SELECT covered_from, covered_to, synced_at FROM sync_log WHERE corp_code = %s",
        (corp_code,),
    ).fetchone()
    return dict(zip(("covered_from", "covered_to", "synced_at"), row)) if row else None


def save_disclosures(conn, corp_code, rows, begin, end, now):
    """공시와 수집 기록을 한 번에 저장하고, 새로 저장한 건수를 돌려준다."""
    with conn.transaction():
        numbers = list({row["rcept_no"] for row in rows})
        existing = conn.execute(
            "SELECT count(*) FROM disclosures WHERE rcept_no = ANY(%s)", (numbers,)
        ).fetchone()[0]
        if rows:
            conn.cursor().executemany(
                """
                INSERT INTO disclosures (rcept_no, corp_code, report_nm, flr_nm, rcept_dt, rm)
                VALUES (%(rcept_no)s, %(corp_code)s, %(report_nm)s, %(flr_nm)s,
                        %(rcept_dt)s, %(rm)s)
                ON CONFLICT (rcept_no) DO UPDATE
                SET report_nm = EXCLUDED.report_nm, rm = EXCLUDED.rm
                WHERE (disclosures.report_nm, disclosures.rm)  -- 바뀐 행만 다시 쓴다
                      IS DISTINCT FROM (EXCLUDED.report_nm, EXCLUDED.rm)
                """,
                rows,
            )
        conn.execute(
            """
            INSERT INTO sync_log (corp_code, covered_from, covered_to, synced_at)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (corp_code) DO UPDATE
            SET covered_from = EXCLUDED.covered_from,
                covered_to = EXCLUDED.covered_to,
                synced_at = EXCLUDED.synced_at
            """,
            (corp_code, begin, end, now),
        )
    return len(numbers) - existing


def list_disclosures(conn, corp_code, begin, end, limit=LIST_LIMIT):
    rows = conn.execute(
        """
        SELECT rcept_no, report_nm, flr_nm, rcept_dt, rm FROM disclosures
        WHERE corp_code = %s AND rcept_dt BETWEEN %s AND %s
        ORDER BY rcept_dt DESC, rcept_no DESC
        LIMIT %s
        """,
        (corp_code, begin, end, limit),
    ).fetchall()
    keys = ("rcept_no", "report_nm", "flr_nm", "rcept_dt", "rm")
    return [dict(zip(keys, row)) for row in rows]
