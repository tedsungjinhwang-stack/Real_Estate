"""지정 단지 이름을 실거래 데이터의 단지명(aptNm)과 맞춘다.

실거래 데이터의 단지명은 표기가 제각각이다(예: "SK북한산시티" ↔ "에스케이북한산시티",
"e편한세상화랑대" ↔ "이편한세상 화랑대"). 이름을 정규화한 뒤 비슷한 정도로 후보를 고르고,
애매하면 사람이 확인하도록 남긴다.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from realestate.config import WatchComplex
from realestate.sources.molit import Trade

# 영문 브랜드 → 한글 표기. 긴 것부터 바꾼다.
_BRANDS = [
    ("e편한세상", "이편한세상"),
    ("e-편한세상", "이편한세상"),
    ("sk", "에스케이"),
    ("lg", "엘지"),
    ("gs", "지에스"),
    ("kcc", "케이씨씨"),
    ("dmc", "디엠씨"),
    ("lh", "엘에이치"),
    ("sh", "에스에이치"),
    ("ls", "엘에스"),
]
_NOISE = re.compile(r"[\s()\[\]{}·.,\-_/~]")
_APT = re.compile(r"(아파트|apt)")
_BLOCK = re.compile(r"(\d+)단지")
_PAREN = re.compile(r"\(([^)]*)\)")

MATCH_SCORE = 0.86
MATCH_MARGIN = 0.05


def normalize(name: str) -> str:
    s = name.strip().lower()
    for src, dst in _BRANDS:
        s = s.replace(src, dst)
    s = _APT.sub("", s)
    s = _BLOCK.sub(r"\1", s)  # "주공10단지" → "주공10"
    s = _NOISE.sub("", s)
    return s


def name_variants(name: str) -> list[str]:
    """괄호 표기를 나눠 본다. '홍제원현대(459-0)' → [원래, '홍제원현대', '459-0'],
    'LIG대학마을(건영아파트3차)' → [원래, 'LIG대학마을', '건영아파트3차']."""
    out = [name]
    bare = _PAREN.sub("", name).strip()
    if bare and bare != name:
        out.append(bare)
    out.extend(m.strip() for m in _PAREN.findall(name) if len(m.strip()) >= 2)
    return out


def similarity(a: str, b: str) -> float:
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    score = SequenceMatcher(None, na, nb).ratio()
    if na in nb or nb in na:
        # 한쪽이 다른 쪽에 통째로 들어 있으면(예: "석관두산" ⊂ "석관두산아파트") 높게 본다.
        score = max(score, 0.9 * min(len(na), len(nb)) / max(len(na), len(nb)) + 0.1)
    return score


@dataclass
class Candidate:
    apt_nm: str
    apt_seq: str | None
    umd_nm: str
    jibun: str | None
    score: float
    trades: int
    exact: bool = False  # 동 이름을 떼지 않고도 이름이 같다


@dataclass
class MatchResult:
    watch: WatchComplex
    status: str  # matched | ambiguous | not_found
    best: Candidate | None
    candidates: list[Candidate] = field(default_factory=list)


def _key(t: Trade) -> tuple[str, str | None, str, str | None]:
    return (t.apt_nm, t.apt_seq, t.umd_nm, t.jibun)


_DONG_TAIL = re.compile(r"(\d+가)?$")


def dong_stem(dong: str | None) -> str | None:
    """'석관동' → '석관', '삼선동2가' → '삼선', '상월곡동' → '상월곡'."""
    if not dong:
        return None
    s = _DONG_TAIL.sub("", dong.strip())
    s = s[:-1] if s.endswith("동") and len(s) > 2 else s
    return s or None


def strip_dong(name: str, dong: str | None) -> str:
    """단지명에서 동 이름을 뗀다. '석관두산' → '두산', '개봉동현대' → '현대'."""
    stem = dong_stem(dong)
    if not stem:
        return name
    for token in (f"{stem}동", stem):
        if token in name and len(name.replace(token, "")) >= 2:
            return name.replace(token, "")
    return name


def match_one(watch: WatchComplex, trades: list[Trade], top: int = 5) -> MatchResult:
    """같은 구의 실거래 목록에서 지정 단지를 찾는다.

    국토부 데이터는 동 이름을 빼고 적는 일이 많다(석관동 '두산' = 석관두산). 그래서 같은 동의
    후보는 양쪽에서 동 이름을 떼고 한 번 더 비교한다.
    """
    counts = Counter(_key(t) for t in trades)
    watch_stem = dong_stem(watch.dong)
    scored: list[Candidate] = []
    for (apt_nm, apt_seq, umd_nm, jibun), n in counts.items():
        variants = name_variants(apt_nm)
        score = max(similarity(name, v) for name in watch.all_names for v in variants)
        exact = score >= 0.999
        same_dong = watch_stem is not None and dong_stem(umd_nm) == watch_stem
        if same_dong:
            score = max(
                score,
                *(
                    similarity(strip_dong(name, watch.dong), strip_dong(v, umd_nm))
                    for name in watch.all_names
                    for v in variants
                ),
            )
        elif watch_stem and umd_nm:
            score -= 0.05  # 동이 다르면 조금 깎는다(행정동·법정동 차이가 있어 제외하지는 않는다)
        scored.append(Candidate(apt_nm, apt_seq, umd_nm, jibun, round(score, 3), n, exact))
    scored.sort(key=lambda c: (c.score, c.exact, c.trades), reverse=True)
    candidates = scored[:top]
    if not candidates or candidates[0].score < 0.6:
        return MatchResult(watch, "not_found", None, candidates)
    best = candidates[0]
    second = candidates[1] if len(candidates) > 1 else None
    runner = second.score if second else 0.0
    exact_wins = best.exact and not (second and second.exact)
    if best.score >= MATCH_SCORE and (best.score - runner >= MATCH_MARGIN or exact_wins):
        return MatchResult(watch, "matched", best, candidates)
    return MatchResult(watch, "ambiguous", best, candidates)


def trades_for(result: MatchResult, trades: list[Trade]) -> list[Trade]:
    """매칭된 단지의 거래만 골라낸다. 단지 일련번호(aptSeq)가 있으면 그걸로 고른다."""
    if result.best is None:
        return []
    b = result.best
    if b.apt_seq:
        return [t for t in trades if t.apt_seq == b.apt_seq]
    return [t for t in trades if (t.apt_nm, t.umd_nm, t.jibun) == (b.apt_nm, b.umd_nm, b.jibun)]
