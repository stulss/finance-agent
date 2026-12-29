"""설정값을 한곳에 모은다. 비밀값은 .env에서만 읽는다."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", encoding="utf-8-sig")

KST = ZoneInfo("Asia/Seoul")

DART_BASE_URL = "https://opendart.fss.or.kr/api"
DART_TIMEOUT = 30  # 초
MAX_XML_SIZE = 200 * 1024 * 1024  # ZIP을 풀었을 때 허용할 최대 크기

DEFAULT_DAYS = 365  # 공시 조회 기본 기간
MAX_DAYS = 3650
DISCLOSURE_TTL_SECONDS = 3600  # 이 시간이 안 지났으면 다시 받지 않는다
MAX_PAGES = 100  # 페이지 반복의 안전 상한 (100건 x 100쪽)

DB_HOST = "127.0.0.1"
DB_PORT = 5432
DB_NAME = "finance"
DB_ADMIN = "finance"  # 테이블과 계정을 만들 때(init)만 쓴다
DB_WRITER = "finance_writer"  # 수집용
DB_READER = "finance_reader"


class ConfigError(Exception):
    pass


def require(name):
    value = os.getenv(name)
    if not value:
        raise ConfigError(f".env에 {name} 값이 없습니다.")
    return value
