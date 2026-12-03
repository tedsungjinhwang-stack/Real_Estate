"""단지·면적별 실거래 요약."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from statistics import median

from realestate.sources.molit import Rent, Trade


def area_type(excl_area: float) -> int:
    """전용면적을 흔히 부르는 평형 타입으로 묶는다. 58.14㎡·59.97㎡ → 59, 84.99㎡ → 84."""
    if 55 <= excl_area < 63:
        return 59
    if 80 <= excl_area < 90:
        return 84
    return int(round(excl_area))


@dataclass
class AreaSummary:
    area: int
    count: int  # 기간 안 유효 거래 수
    latest: Trade | None
    median_price: int | None  # 만원
    min_price: int | None
    max_price: int | None
    jeonse_median: int | None = None  # 만원
    jeonse_count: int = 0

    @property
    def jeonse_ratio(self) -> float | None:
        if self.median_price and self.jeonse_median:
            return self.jeonse_median / self.median_price
        return None


def valid_trades(trades: list[Trade], *, include_direct: bool = False) -> list[Trade]:
    """해제된 거래는 빼고, 직거래는 기본으로 뺀다(특수관계 거래가 섞여 시세를 왜곡한다)."""
    return [
        t
        for t in trades
        if not t.cancelled and (include_direct or (t.dealing_type or "") != "직거래")
    ]


def summarize(
    trades: list[Trade],
    rents: list[Rent] | None = None,
    *,
    today: date,
    days: int = 90,
    include_direct: bool = False,
) -> dict[int, AreaSummary]:
    since = today - timedelta(days=days)
    recent = [t for t in valid_trades(trades, include_direct=include_direct) if t.deal_date >= since]
    jeonse = [r for r in (rents or []) if r.is_jeonse and r.deal_date >= since]

    areas = {area_type(t.excl_area) for t in recent} | {area_type(r.excl_area) for r in jeonse}
    out: dict[int, AreaSummary] = {}
    for area in sorted(areas):
        ts = sorted((t for t in recent if area_type(t.excl_area) == area), key=lambda t: t.deal_date)
        js = [r.deposit for r in jeonse if area_type(r.excl_area) == area]
        prices = [t.price for t in ts]
        out[area] = AreaSummary(
            area=area,
            count=len(ts),
            latest=ts[-1] if ts else None,
            median_price=int(median(prices)) if prices else None,
            min_price=min(prices) if prices else None,
            max_price=max(prices) if prices else None,
            jeonse_median=int(median(js)) if js else None,
            jeonse_count=len(js),
        )
    return out


def eok(manwon: int | None) -> str:
    """만원 → '10.3억' 같은 표기."""
    if manwon is None:
        return "-"
    return f"{manwon / 10000:.2f}".rstrip("0").rstrip(".") + "억"
