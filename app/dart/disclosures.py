"""회사 한 곳의 공시 목록을 모든 페이지에 걸쳐 가져온다."""
from datetime import datetime

from app import config
from app.dart import client


def to_row(item):
    return {
        "rcept_no": item["rcept_no"],
        "corp_code": item["corp_code"],
        "report_nm": item["report_nm"].strip(),
        "flr_nm": (item.get("flr_nm") or "").strip(),
        "rcept_dt": datetime.strptime(item["rcept_dt"], "%Y%m%d").date(),
        "rm": (item.get("rm") or "").strip(),  # 정정, 철회 등의 표시
    }


def fetch_disclosures(corp_code, begin, end):
    rows = []
    for page in range(1, config.MAX_PAGES + 1):
        data = client.get_json(
            "list.json",
            corp_code=corp_code,
            bgn_de=f"{begin:%Y%m%d}",  # 생략하면 당일만 조회될 수 있다
            end_de=f"{end:%Y%m%d}",
            page_no=page,
            page_count=100,
        )
        if data["status"] == client.NO_DATA:
            return rows
        try:
            rows.extend(to_row(item) for item in data["list"])
            last_page = int(data["total_page"])
        except (KeyError, TypeError, ValueError, AttributeError):
            # DartError로 바꿔야 저장분이 있을 때 대신 보여줄 수 있다
            raise client.DartError("OpenDART 응답 형식이 예상과 다릅니다.") from None
        if page >= last_page:
            return rows
    raise client.DartError("공시가 너무 많습니다. 기간을 줄여 주세요.")
