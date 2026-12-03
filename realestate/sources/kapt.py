"""국토교통부 공동주택 기본 정보제공 서비스(V5, JSON).

단지코드(kaptCode)로만 조회된다. 단지 이름으로 찾는 기능은 없다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from realestate.config import Settings
from realestate.http import HttpClient
from realestate.sources.datagokr import ApiError, check_json_header


@dataclass(frozen=True)
class KaptBasic:
    kapt_code: str
    name: str | None
    households: int | None  # 세대수 (kaptdaCnt)
    dong_count: int | None
    use_date: str | None  # 사용승인일 YYYYMMDD
    address: str | None
    road_address: str | None
    sale_type: str | None  # 분양형태 (분양/임대/혼합 등)
    heating: str | None
    units_60: int | None  # 전용 60㎡ 이하 세대수 (kaptMparea60)
    units_85: int | None  # 60~85㎡ 세대수 (kaptMparea85)
    units_135: int | None  # 85~135㎡ 세대수 (kaptMparea135)
    units_136: int | None  # 135㎡ 초과 세대수 (kaptMparea136)
    raw: dict[str, Any]


def _int(value: Any) -> int | None:
    """'1,585', 1585, 1585.0, '1585.0' 을 모두 1585 로 읽는다."""
    if value in (None, ""):
        return None
    try:
        return int(float(str(value).replace(",", "").strip()))
    except ValueError:
        return None


def parse_basic(data: dict, kapt_code: str) -> KaptBasic:
    check_json_header(data)
    body = (data.get("response") or {}).get("body") or data.get("body") or {}
    item = body.get("item") or {}
    if isinstance(item, list):
        item = item[0] if item else {}
    # 없는 단지코드면 모든 항목이 null 인 item 이 온다.
    if not item or not (item.get("kaptCode") or item.get("kaptName")):
        raise ApiError(f"단지코드 {kapt_code} 의 정보가 없어요.", code="NODATA")
    return KaptBasic(
        kapt_code=item.get("kaptCode") or kapt_code,
        name=item.get("kaptName"),
        households=_int(item.get("kaptdaCnt")),
        dong_count=_int(item.get("kaptDongCnt")),
        use_date=item.get("kaptUsedate"),
        address=item.get("kaptAddr"),
        road_address=item.get("doroJuso"),
        sale_type=item.get("codeSaleNm"),
        heating=item.get("codeHeatNm"),
        units_60=_int(item.get("kaptMparea60")),
        units_85=_int(item.get("kaptMparea85")),
        units_135=_int(item.get("kaptMparea135")),
        units_136=_int(item.get("kaptMparea136")),
        raw=item,
    )


class KaptClient:
    def __init__(self, settings: Settings, http: HttpClient):
        if not settings.data_go_kr_key:
            raise ValueError("DATA_GO_KR_KEY 가 없어요.")
        self.settings = settings
        self.http = http

    def basic(self, kapt_code: str) -> KaptBasic:
        key = self.settings.data_go_kr_key
        resp = self.http.get(
            self.settings.api("kapt_basic").url,
            {"serviceKey": key, "kaptCode": kapt_code, "_type": "json"},
            secrets=[key],
        )
        text = resp.text.strip()
        if text.startswith("<"):
            # 오류는 JSON 서비스여도 XML 로 올 때가 있다.
            from realestate.sources.datagokr import parse_xml_page

            parse_xml_page(text)
            raise ApiError(f"JSON 이 아닌 응답이에요: {text[:120]!r}")
        return parse_basic(resp.json(), kapt_code)
