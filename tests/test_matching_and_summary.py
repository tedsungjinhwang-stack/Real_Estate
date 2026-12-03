from datetime import date

from realestate.analysis.trades import area_type, eok, summarize
from realestate.config import WatchComplex, load_watchlist
from realestate.matching import match_one, normalize, similarity, trades_for
from realestate.regions import SEOUL_LAWD_CD
from realestate.sources.molit import Rent, Trade


def trade(name, price, d, area=59.9, *, seq=None, dong="석관동", jibun="1", cancelled=False, direct=False):
    return Trade(
        sgg_cd="11290", umd_nm=dong, apt_nm=name, apt_seq=seq, jibun=jibun, apt_dong=None,
        excl_area=area, floor=5, build_year=2000, deal_date=d, price=price,
        dealing_type="직거래" if direct else "중개거래", cancelled=cancelled, registered=None,
    )


def test_normalize_brands():
    assert normalize("SK북한산시티") == normalize("에스케이 북한산시티")
    assert normalize("e편한세상화랑대") == normalize("이편한세상 화랑대")
    assert normalize("석관두산아파트") == "석관두산"
    assert similarity("휘경주공2단지", "휘경리오포레(2단지)") < similarity("휘경리오포레2단지", "휘경리오포레(2단지)")


def test_match_picks_clear_winner_and_flags_ambiguous():
    ts = [
        trade("석관두산", 100000, date(2026, 10, 1), seq="A"),
        trade("석관두산", 105000, date(2026, 10, 5), seq="A"),
        trade("래미안석관", 100000, date(2026, 10, 3), seq="B"),
        trade("석관동아", 90000, date(2026, 10, 3), seq="C"),
    ]
    w = WatchComplex(name="석관두산", gu="성북구", dong="석관동")
    r = match_one(w, ts)
    assert r.status == "matched" and r.best.apt_seq == "A"
    assert len(trades_for(r, ts)) == 2

    ambiguous = match_one(WatchComplex(name="석관", gu="성북구"), ts)
    assert ambiguous.status in {"ambiguous", "not_found"}


def test_alias_helps_matching():
    ts = [trade("휘경리오포레(2단지)", 98000, date(2026, 11, 7), seq="H", dong="휘경동")]
    w = WatchComplex(name="휘경주공2단지", gu="동대문구", dong="휘경동", aliases=["휘경리오포레2단지"])
    assert match_one(w, ts).status == "matched"


def test_summary_excludes_cancelled_and_direct_and_adds_jeonse():
    today = date(2026, 12, 3)
    ts = [
        trade("A", 100000, date(2026, 10, 1)),
        trade("A", 110000, date(2026, 11, 20)),
        trade("A", 70000, date(2026, 11, 21), direct=True),  # 직거래 제외
        trade("A", 50000, date(2026, 11, 22), cancelled=True),  # 해제 제외
        trade("A", 90000, date(2026, 5, 1)),  # 기간 밖
        trade("A", 130000, date(2026, 11, 1), area=84.99),
    ]
    rents = [
        Rent("11290", "석관동", "A", "1", 59.9, 3, 2000, date(2026, 11, 5), 50000, 0, "신규"),
        Rent("11290", "석관동", "A", "1", 59.9, 3, 2000, date(2026, 11, 6), 10000, 100, "신규"),
    ]
    s = summarize(ts, rents, today=today, days=90)
    assert set(s) == {59, 84}
    s59 = s[59]
    assert s59.count == 2 and s59.median_price == 105000 and s59.latest.price == 110000
    assert s59.jeonse_median == 50000 and s59.jeonse_count == 1
    assert round(s59.jeonse_ratio, 2) == 0.48
    assert eok(105000) == "10.5억" and eok(100000) == "10억"


def test_area_type():
    assert area_type(58.14) == 59 and area_type(59.97) == 59 and area_type(84.99) == 84 and area_type(114.5) == 114


def test_watchlist_file_is_valid():
    watch = load_watchlist()
    assert len(watch) >= 1
    names = [w.name for w in watch]
    assert len(names) == len(set(names)), "단지 이름이 겹쳐요"
    for w in watch:
        assert w.gu in SEOUL_LAWD_CD, f"{w.name}: 구 이름 확인 필요 ({w.gu})"


def test_dong_prefix_is_stripped_within_same_dong():
    from realestate.matching import dong_stem, strip_dong

    assert dong_stem("석관동") == "석관" and dong_stem("삼선동2가") == "삼선" and dong_stem("상월곡동") == "상월곡"
    assert strip_dong("석관두산", "석관동") == "두산" and strip_dong("개봉동현대", "개봉동") == "현대"
    ts = [
        trade("두산", 105000, date(2026, 10, 5), seq="S", dong="석관동"),
        trade("석관래미안", 100000, date(2026, 10, 3), seq="R", dong="석관동"),
        trade("월곡두산위브", 90000, date(2026, 10, 3), seq="W", dong="하월곡동"),
    ]
    r = match_one(WatchComplex(name="석관두산", gu="성북구", dong="석관동"), ts)
    assert r.status == "matched" and r.best.apt_seq == "S"
    r = match_one(WatchComplex(name="래미안석관", gu="성북구", dong="석관동"), ts)
    assert r.status == "matched" and r.best.apt_seq == "R"


def test_parentheses_and_block_numbers():
    ts = [
        trade("홍제현대", 100000, date(2026, 10, 1), seq="A", dong="홍제동"),
        trade("홍제원현대(459-0)", 110000, date(2026, 10, 2), seq="B", dong="홍제동"),
        trade("LIG대학마을(건영아파트3차)", 77000, date(2026, 10, 3), seq="C", dong="신림동"),
        trade("주공10", 114000, date(2026, 10, 3), seq="D", dong="등촌동"),
        trade("신림현대", 78000, date(2026, 10, 3), seq="E", dong="신림동"),
        trade("현대", 70000, date(2026, 10, 3), seq="F", dong="신림동"),
        trade("휘경리오포레아파트(2단지)", 98000, date(2026, 10, 3), seq="G", dong="휘경동"),
        trade("휘경리오포레아파트(1단지)", 98000, date(2026, 10, 3), seq="H", dong="휘경동"),
    ]
    def best(name, dong, aliases=()):
        r = match_one(WatchComplex(name=name, gu="x", dong=dong, aliases=list(aliases)), ts)
        return r.status, r.best.apt_seq if r.best else None

    assert best("홍제원현대", "홍제동") == ("matched", "B")
    assert best("건영3차", None) == ("matched", "C")
    assert best("등촌주공10단지", "등촌동") == ("matched", "D")
    assert best("신림현대", "신림동") == ("matched", "E")
    assert best("휘경주공2단지", "휘경동", ["휘경리오포레2단지"]) == ("matched", "G")
