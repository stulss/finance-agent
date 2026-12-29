import io
import zipfile
from datetime import date

import pytest
import requests

from app import config
from app.dart import client, corp_code, disclosures


class FakeResponse:
    def __init__(self, data=None, content=b"", status_code=200):
        self.data, self.content, self.status_code = data, content, status_code

    def json(self):
        return self.data


def respond(monkeypatch, *responses):
    calls = []
    queue = list(responses)

    def fake_get(url, params, timeout):
        calls.append(dict(params))
        return queue.pop(0)

    monkeypatch.setattr(requests, "get", fake_get)
    return calls


def corp_zip(body):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("CORPCODE.xml", f"<result>{body}</result>")
    return buffer.getvalue()


def item(number):
    return {"rcept_no": f"2026010100{number:04d}", "corp_code": "00000001",
            "report_nm": "보고서 ", "flr_nm": "회사", "rcept_dt": "20260101", "rm": ""}


def page(number, total):
    return FakeResponse({"status": "000", "total_page": total, "list": [item(number)]})


def test_request_error_does_not_leak_key(monkeypatch):
    def fail(url, params, timeout):
        raise requests.ConnectionError(f"{url}?crtfc_key={params['crtfc_key']}")

    monkeypatch.setattr(requests, "get", fail)
    with pytest.raises(client.DartError) as error:
        client.get_json("list.json")
    assert "test-key-not-real" not in str(error.value)
    assert error.value.__suppress_context__


def test_missing_key(monkeypatch):
    monkeypatch.delenv("DART_API_KEY")
    with pytest.raises(config.ConfigError):
        client.get_json("list.json")


def test_no_data_is_not_an_error(monkeypatch):
    respond(monkeypatch, FakeResponse({"status": "013", "message": "없음"}))
    assert disclosures.fetch_disclosures("00000001", date(2026, 1, 1), date(2026, 2, 1)) == []


def test_limit_and_other_errors(monkeypatch):
    respond(monkeypatch, FakeResponse({"status": "020", "message": "초과"}),
            FakeResponse({"status": "010", "message": "등록되지 않은 키"}),
            FakeResponse(status_code=500))
    with pytest.raises(client.DartLimitError):
        client.get_json("list.json")
    with pytest.raises(client.DartApiError):
        client.get_json("list.json")
    with pytest.raises(client.DartError):
        client.get_json("list.json")


def test_all_pages_with_explicit_dates(monkeypatch):
    calls = respond(monkeypatch, page(1, 2), page(2, 2))
    rows = disclosures.fetch_disclosures("00000001", date(2026, 1, 1), date(2026, 2, 1))
    assert [r["rcept_no"][-1] for r in rows] == ["1", "2"]
    assert rows[0]["rcept_dt"] == date(2026, 1, 1)
    assert rows[0]["report_nm"] == "보고서"
    assert [c["page_no"] for c in calls] == [1, 2]
    assert calls[0]["bgn_de"] == "20260101" and calls[0]["end_de"] == "20260201"


def test_parse_corp_zip():
    body = ("<list><corp_code>00000001</corp_code><corp_name>가</corp_name>"
            "<stock_code> </stock_code><modify_date>20260101</modify_date></list>"
            "<list><corp_code>bad</corp_code><corp_name>나</corp_name></list>")
    assert list(corp_code.parse_corp_zip(corp_zip(body))) == [
        {"corp_code": "00000001", "corp_name": "가", "stock_code": "", "modify_date": "20260101"}]


def test_oversized_and_broken_zip(monkeypatch):
    with pytest.raises(client.DartError):
        list(corp_code.parse_corp_zip(b"PK broken"))
    monkeypatch.setattr(config, "MAX_XML_SIZE", 10)
    with pytest.raises(client.DartError):
        list(corp_code.parse_corp_zip(corp_zip("")))


def test_other_compression_is_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_BZIP2) as archive:
        archive.writestr("CORPCODE.xml", "<result/>")
    with pytest.raises(client.DartError):
        list(corp_code.parse_corp_zip(buffer.getvalue()))


def test_zip_endpoint_error_xml(monkeypatch):
    xml = "<result><status>020</status><message>초과</message></result>".encode()
    respond(monkeypatch, FakeResponse(content=xml))
    with pytest.raises(client.DartLimitError):
        client.get_zip("corpCode.xml")


@pytest.mark.parametrize("payload", [
    {"status": "000", "total_page": 1},
    {"status": "000", "list": [], },
    {"status": "000", "total_page": 1, "list": [{"rcept_no": "1", "corp_code": "00000001"}]},
    {"status": "000", "total_page": 1, "list": [
        {"rcept_no": "1", "corp_code": "00000001", "report_nm": "a", "rcept_dt": "x"}]},
])
def test_unexpected_response_is_a_dart_error(monkeypatch, payload):
    respond(monkeypatch, FakeResponse(payload))
    with pytest.raises(client.DartError):
        disclosures.fetch_disclosures("00000001", date(2026, 1, 1), date(2026, 2, 1))
