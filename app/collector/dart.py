import io
import os
import zipfile

import requests
from defusedxml import ElementTree
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("DART_API_KEY")
BASE_URL = "https://opendart.fss.or.kr/api"
MAX_XML_SIZE = 200 * 1024 * 1024
# 압축을 풀었을 때 허용할 최대 크기

def request_dart(path,**params):
    if not API_KEY:
        raise SystemExit(".env에 DART_API_KEY가 없습니다.")
    params["crtfc_key"] = API_KEY
    try:
        response = requests.get(f"{BASE_URL}/{path}", params=params, timeout=30)
    except requests.RequestException as error:
        # 오류 내용에는 키가 든 주소가 있을 수 있어 종류만 출력한다.
        raise SystemExit(f"요청 실패:{type(error).__name__}")
    if response.status_code != 200:
        raise SystemExit(f"HTTP 오류: {response.status_code}")
    return response


def load_corp_codes():
    response = request_dart("corpCode.xml")
    # 정상이면 zip파일("PK"로 시작), 오류면 XML이온다.
    if not response.content.startswith(b"PK"):
        root =ElementTree.fromstring(response.content)
        raise SystemExit(f"DART 오류:{root.findtext('status')}{root.findtext('message')}")

    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        info = archive.getinfo("CORPCODE.xml")
        if info.file_size > MAX_XML_SIZE:
            raise SystemExit("파일이 너무 큽니다.")
        root = ElementTree.fromstring(archive.read(info))

    return [
        {
            "corp_code": item.findtext("corp_code"),
            "corp_name": item.findtext("corp_name"),
            "stock_code": (item.findtext("stock_code") or "").strip(),
        }
        for item in root.iter("list")
    ]

def find_corp(corps, name):
    return [corp for corp in corps if corp["corp_name"] == name]

if __name__ == "__main__":
    print(find_corp(load_corp_codes(), "삼성전자"))