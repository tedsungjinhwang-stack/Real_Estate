"""국토교통부 아파트 매매(상세)·전월세 실거래가 API.

응답 항목 이름은 2024년 개편된 영문 필드를 따른다(aptNm, dealAmount, excluUseAr ...).
금액 단위는 만원이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from realestate.config import Settings
from realestate.http import HttpClient
from realestate.sources.datagokr import XmlPage, parse_xml_page

PAGE_SIZE = 1000


def _num(value: str | None) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(str(value).replace(",", "").strip())
    except ValueError:
        return None


def _float(value: str | None) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _date(item: dict[str, str]) -> date | None:
    y, m, d = _num(item.get("dealYear")), _num(item.get("dealMonth")), _num(item.get("dealDay"))
    if not (y and m and d):
        return None
    try:
        return date(y, m, d)
    except ValueError:
        return None


@dataclass(frozen=True)
class Trade:
    """아파트 매매 실거래 한 건."""

    sgg_cd: str
    umd_nm: str
    apt_nm: str
    apt_seq: str | None
    jibun: str | None
    apt_dong: str | None
    excl_area: float
    floor: int | None
    build_year: int | None
    deal_date: date
    price: int  # 만원
    dealing_type: str | None  # 중개거래 / 직거래
    cancelled: bool  # 해제된 거래
    registered: str | None  # 등기일자

    @property
    def price_eok(self) -> float:
        return self.price / 10000


@dataclass(frozen=True)
class Rent:
    """아파트 전월세 실거래 한 건. 월세가 0이면 전세."""

    sgg_cd: str
    umd_nm: str
    apt_nm: str
    jibun: str | None
    excl_area: float
    floor: int | None
    build_year: int | None
    deal_date: date
    deposit: int  # 만원
    monthly_rent: int  # 만원
    contract_type: str | None  # 신규 / 갱신

    @property
    def is_jeonse(self) -> bool:
        return self.monthly_rent == 0


def trade_from_item(item: dict[str, str]) -> Trade | None:
    deal_date = _date(item)
    price = _num(item.get("dealAmount"))
    area = _float(item.get("excluUseAr"))
    if deal_date is None or price is None or area is None or not item.get("aptNm"):
        return None
    return Trade(
        sgg_cd=item.get("sggCd", ""),
        umd_nm=item.get("umdNm", ""),
        apt_nm=item["aptNm"].strip(),
        apt_seq=item.get("aptSeq") or None,
        jibun=item.get("jibun") or None,
        apt_dong=item.get("aptDong") or None,
        excl_area=area,
        floor=_num(item.get("floor")),
        build_year=_num(item.get("buildYear")),
        deal_date=deal_date,
        price=price,
        dealing_type=item.get("dealingGbn") or None,
        cancelled=(item.get("cdealType") or "").strip().upper() == "O",
        registered=item.get("rgstDate") or None,
    )


def rent_from_item(item: dict[str, str]) -> Rent | None:
    deal_date = _date(item)
    deposit = _num(item.get("deposit"))
    area = _float(item.get("excluUseAr"))
    if deal_date is None or deposit is None or area is None or not item.get("aptNm"):
        return None
    return Rent(
        sgg_cd=item.get("sggCd", ""),
        umd_nm=item.get("umdNm", ""),
        apt_nm=item["aptNm"].strip(),
        jibun=item.get("jibun") or None,
        excl_area=area,
        floor=_num(item.get("floor")),
        build_year=_num(item.get("buildYear")),
        deal_date=deal_date,
        deposit=deposit,
        monthly_rent=_num(item.get("monthlyRent")) or 0,
        contract_type=item.get("contractType") or None,
    )


def months_back(today: date, n: int) -> list[str]:
    """이번 달을 포함해 최근 n개월의 YYYYMM 목록(최근 달부터)."""
    out, y, m = [], today.year, today.month
    for _ in range(n):
        out.append(f"{y:04d}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out


class MolitClient:
    def __init__(self, settings: Settings, http: HttpClient):
        if not settings.data_go_kr_key:
            raise ValueError("DATA_GO_KR_KEY 가 없어요. .env 나 GitHub Secrets 에 넣어 주세요.")
        self.settings = settings
        self.http = http

    def _pages(self, api_key: str, lawd_cd: str, deal_ymd: str) -> list[dict[str, str]]:
        url = self.settings.api(api_key).url
        key = self.settings.data_go_kr_key
        items: list[dict[str, str]] = []
        page = 1
        while True:
            params = {
                "serviceKey": key,
                "LAWD_CD": lawd_cd,
                "DEAL_YMD": deal_ymd,
                "pageNo": page,
                "numOfRows": PAGE_SIZE,
            }
            resp = self.http.get(url, params, secrets=[key])
            parsed: XmlPage = parse_xml_page(resp.text)
            items.extend(parsed.items)
            total = parsed.total_count or 0
            if not parsed.items or len(items) >= total or page >= 50:
                return items
            page += 1

    def trades(self, lawd_cd: str, deal_ymd: str) -> list[Trade]:
        raw = self._pages("molit_apt_trade", lawd_cd, deal_ymd)
        return [t for t in (trade_from_item(i) for i in raw) if t is not None]

    def rents(self, lawd_cd: str, deal_ymd: str) -> list[Rent]:
        raw = self._pages("molit_apt_rent", lawd_cd, deal_ymd)
        return [r for r in (rent_from_item(i) for i in raw) if r is not None]
