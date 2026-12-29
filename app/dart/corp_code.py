"""회사 고유번호 목록(ZIP 안의 XML)을 나눠 읽는다."""
import io
import zipfile
import zlib

from defusedxml import ElementTree

from app import config
from app.dart import client


def parse_corp_zip(content):
    """회사를 하나씩 내보낸다. 전체를 한꺼번에 메모리에 올리지 않는다."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            info = archive.getinfo("CORPCODE.xml")
            if info.file_size > config.MAX_XML_SIZE:
                raise client.DartError("회사 목록 파일이 너무 큽니다.")
            # 다른 압축 방식은 적힌 크기를 속여 크게 부풀릴 수 있다
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise client.DartError("지원하지 않는 압축 방식입니다.")
            with archive.open(info) as xml:
                events = ElementTree.iterparse(xml, events=("start", "end"))
                _, root = next(events)
                for event, element in events:
                    if event != "end" or element.tag != "list":
                        continue
                    corp = {
                        name: (element.findtext(name) or "").strip()
                        for name in ("corp_code", "corp_name", "stock_code", "modify_date")
                    }
                    root.clear()  # 읽은 항목은 버린다
                    if len(corp["corp_code"]) == 8 and corp["corp_name"]:
                        yield corp
    except (zipfile.BadZipFile, zlib.error, KeyError, ElementTree.ParseError):
        raise client.DartError("회사 목록 파일을 읽을 수 없습니다.") from None


def fetch_corps():
    content = client.get_zip("corpCode.xml")  # 내려받기를 먼저 끝낸다
    return parse_corp_zip(content)
