"""OpenDART 호출. 인증키가 요청 주소에 들어가므로 주소와 원본 예외를 밖으로 내보내지 않는다."""
import logging

import requests
from defusedxml import ElementTree

from app import config

OK = "000"
NO_DATA = "013"
LIMIT_EXCEEDED = "020"

# urllib3 경고에는 키가 든 요청 주소가 찍힐 수 있다
logging.getLogger("urllib3").setLevel(logging.ERROR)


class DartError(Exception):
    """OpenDART를 호출하지 못했거나 오류 응답을 받음."""


class DartApiError(DartError):
    def __init__(self, status, message):
        super().__init__(f"DART 오류 {status}: {message}")
        self.status = status


class DartLimitError(DartApiError):
    """호출 한도 초과."""


def api_error(status, message):
    kind = DartLimitError if status == LIMIT_EXCEEDED else DartApiError
    return kind(status, message)


def request(path, **params):
    params["crtfc_key"] = config.require("DART_API_KEY")
    try:
        response = requests.get(
            f"{config.DART_BASE_URL}/{path}", params=params, timeout=config.DART_TIMEOUT
        )
    except requests.RequestException as error:
        # from None: 원본 예외에는 키가 든 주소가 있을 수 있다
        raise DartError(f"요청 실패: {type(error).__name__}") from None
    if response.status_code != 200:
        raise DartError(f"HTTP 오류: {response.status_code}")
    return response


def get_json(path, **params):
    """JSON 응답. '결과 없음(013)'은 오류가 아니므로 그대로 돌려준다."""
    try:
        data = request(path, **params).json()
    except ValueError:
        raise DartError("응답 형식이 JSON이 아닙니다.") from None
    status = data.get("status")
    if status not in (OK, NO_DATA):
        raise api_error(status, data.get("message"))
    return data


def get_zip(path, **params):
    """ZIP 응답. 오류일 때는 ZIP 대신 XML이 온다."""
    content = request(path, **params).content
    if content.startswith(b"PK"):
        return content
    try:
        root = ElementTree.fromstring(content)
    except Exception:
        raise DartError("응답이 ZIP도 오류 XML도 아닙니다.") from None
    raise api_error(root.findtext("status"), root.findtext("message"))
