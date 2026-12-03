import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from realestate.config import ApiSpec, Settings
from realestate.http import HttpClient, HttpError, scrub
from realestate.sources.datagokr import ApiError, parse_xml_page
from realestate.sources.kapt import KaptClient, parse_basic
from realestate.sources.molit import MolitClient, months_back

FIX = Path(__file__).parent / "fixtures"
KEY = "secret-key-1234567890"


def settings(proxy: str | None = None) -> Settings:
    apis = {
        "molit_apt_trade": ApiSpec("molit_apt_trade", "매매", "https://apis.data.go.kr/1613000/T/getT", "xml"),
        "molit_apt_rent": ApiSpec("molit_apt_rent", "전월세", "https://apis.data.go.kr/1613000/R/getR", "xml"),
        "kapt_basic": ApiSpec("kapt_basic", "기본정보", "https://apis.data.go.kr/1613000/K/getK", "json"),
    }
    return Settings(data_go_kr_key=KEY, kr_proxy=proxy, apis=apis, kr_only_hosts=("apis.data.go.kr",))


def test_parse_trades_and_flags():
    page = parse_xml_page((FIX / "trade_ok.xml").read_text(encoding="utf-8"))
    assert page.total_count == 3 and len(page.items) == 3
    s = settings()

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.params["LAWD_CD"] == "11290"
        assert req.url.params["DEAL_YMD"] == "202610"
        return httpx.Response(200, text=(FIX / "trade_ok.xml").read_text(encoding="utf-8"))

    with HttpClient(transport=httpx.MockTransport(handler)) as http:
        trades = MolitClient(s, http).trades("11290", "202610")
    assert [t.apt_nm for t in trades] == ["석관두산", "석관두산", "래미안석관"]
    first, cancelled, direct = trades
    assert first.price == 108000 and first.price_eok == 10.8
    assert first.deal_date == date(2026, 10, 2) and first.floor == 12 and first.apt_seq == "11290-1234"
    assert not first.cancelled and cancelled.cancelled
    assert direct.dealing_type == "직거래"


def test_parse_rents():
    s = settings()
    transport = httpx.MockTransport(lambda r: httpx.Response(200, text=(FIX / "rent_ok.xml").read_text(encoding="utf-8")))
    with HttpClient(transport=transport) as http:
        rents = MolitClient(s, http).rents("11290", "202611")
    assert len(rents) == 2
    assert rents[0].is_jeonse and rents[0].deposit == 52000
    assert not rents[1].is_jeonse and rents[1].monthly_rent == 120


def test_paging_reads_until_total():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        page = int(req.url.params["pageNo"])
        calls.append(page)
        item = (
            "<item><aptNm>A</aptNm><dealAmount>1</dealAmount><dealYear>2026</dealYear>"
            "<dealMonth>1</dealMonth><dealDay>1</dealDay><excluUseAr>59</excluUseAr></item>"
        )
        body = f"<response><header><resultCode>000</resultCode></header><body><items>{item * 1000 if page == 1 else item * 5}</items><totalCount>1005</totalCount></body></response>"
        return httpx.Response(200, text=body)

    with HttpClient(transport=httpx.MockTransport(handler)) as http:
        trades = MolitClient(settings(), http).trades("11230", "202601")
    assert calls == [1, 2] and len(trades) == 1005


def test_key_error_is_reported():
    with pytest.raises(ApiError) as exc:
        parse_xml_page((FIX / "key_error.xml").read_text(encoding="utf-8"))
    assert exc.value.code == "30"
    assert "SERVICE_KEY_IS_NOT_REGISTERED_ERROR" in str(exc.value)


def test_kapt_basic():
    data = json.loads((FIX / "kapt_basic.json").read_text(encoding="utf-8"))
    b = parse_basic(data, "A13579006")
    assert b.households == 1998 and b.name == "석관두산" and b.sale_type == "분양"
    assert (b.units_60, b.units_85, b.units_135, b.units_136) == (576, 648, 361, 0)

    transport = httpx.MockTransport(lambda r: httpx.Response(200, json=data))
    with HttpClient(transport=transport) as http:
        assert KaptClient(settings(), http).basic("A13579006").households == 1998


def test_scrub_hides_key_and_proxy_credentials():
    text = "GET https://apis.data.go.kr/x?serviceKey=abcdef123&LAWD_CD=1 via http://user:pw@1.2.3.4:8080 secret-key-1234567890"
    out = scrub(text, [KEY])
    assert "abcdef123" not in out and "user:pw" not in out and KEY not in out


def test_proxy_only_for_kr_hosts_and_retry_then_fail():
    seen = {"direct": 0, "proxy": 0}

    def direct(req):
        seen["direct"] += 1
        return httpx.Response(200, text="ok")

    def proxied(req):
        seen["proxy"] += 1
        raise httpx.ConnectError("Connection reset by peer serviceKey=" + KEY)

    with HttpClient(
        kr_proxy="http://u:p@1.2.3.4:3128",
        kr_only_hosts=["apis.data.go.kr"],
        transport=httpx.MockTransport(direct),
        proxy_transport=httpx.MockTransport(proxied),
        sleep=lambda s: None,
    ) as http:
        assert http.get("https://example.com/").text == "ok"
        with pytest.raises(HttpError) as exc:
            http.get("https://apis.data.go.kr/x", {"serviceKey": KEY}, secrets=[KEY])
    assert seen == {"direct": 1, "proxy": 5}
    assert KEY not in str(exc.value) and exc.value.kind == "network"


def test_months_back():
    assert months_back(date(2026, 2, 10), 3) == ["202602", "202601", "202512"]


def test_kapt_unknown_code_is_nodata():
    data = {"response": {"body": {"item": {"kaptCode": None, "kaptName": None, "kaptdaCnt": None}},
                         "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."}}}
    with pytest.raises(ApiError) as exc:
        parse_basic(data, "A00000000")
    assert exc.value.code == "NODATA"
