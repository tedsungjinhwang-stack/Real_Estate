"""명령줄 진입점: python -m realestate <명령>

  probe     세 API 에 한 번씩 요청해서 연결과 인증키를 확인한다. 데이터 내용은 찍지 않는다.
  match     지정 단지를 실거래 데이터의 단지명과 맞춰 본다.
  summary   지정 단지의 면적별 최근 실거래·전세 요약을 만든다.

match, summary 는 단지 이름과 가격이 나오므로 --out 으로 파일에 쓰고,
공개 저장소의 Actions 로그에는 건수만 찍는다(--quiet).
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from realestate.analysis.trades import eok, summarize
from realestate.config import Settings, load_dotenv, load_settings, load_watchlist
from realestate.http import HttpClient, HttpError
from realestate.matching import MatchResult, match_one, trades_for
from realestate.regions import lawd_cd
from realestate.sources.datagokr import ApiError, parse_xml_page
from realestate.sources.kapt import KaptClient
from realestate.sources.molit import MolitClient, Rent, Trade, months_back


def _http(settings: Settings, *, use_proxy: bool = True) -> HttpClient:
    return HttpClient(
        kr_proxy=settings.kr_proxy if use_proxy else None,
        kr_only_hosts=settings.kr_only_hosts,
    )


# ── probe ──────────────────────────────────────────────────────────────


def _probe_one(settings: Settings, http: HttpClient, api_key: str, kapt_code: str) -> str:
    spec = settings.api(api_key)
    key = settings.data_go_kr_key
    last_month = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y%m")
    if api_key == "kapt_basic":
        params = {"serviceKey": key, "kaptCode": kapt_code, "_type": "json"}
    else:
        params = {"serviceKey": key, "LAWD_CD": "11230", "DEAL_YMD": last_month, "pageNo": 1, "numOfRows": 1}
    try:
        resp = http.get(spec.url, params, secrets=[key])
    except HttpError as exc:
        return f"연결 실패 ({exc.kind}) {exc}"
    try:
        if api_key == "kapt_basic":
            if resp.text.lstrip().startswith("<"):
                parse_xml_page(resp.text)
                return f"HTTP {resp.status_code}, XML 응답(예상은 JSON)"
            from realestate.sources.kapt import parse_basic

            basic = parse_basic(resp.json(), kapt_code)
            return f"HTTP {resp.status_code}, 정상 (세대수 항목 {'있음' if basic.households else '없음'})"
        page = parse_xml_page(resp.text)
        return f"HTTP {resp.status_code}, 정상 (동대문구 {last_month} 총 {page.total_count}건)"
    except ApiError as exc:
        if exc.code == "NODATA" and kapt_code == "A00000000":
            return f"HTTP {resp.status_code}, 정상 (가짜 단지코드라 데이터는 없음)"
        return f"HTTP {resp.status_code}, API 오류 [{exc.code}] {exc}"
    except ValueError:
        return f"HTTP {resp.status_code}, 응답을 읽지 못함"


def cmd_probe(args: argparse.Namespace) -> int:
    settings = load_settings()
    if not settings.data_go_kr_key:
        print("DATA_GO_KR_KEY 가 없어요. GitHub Secrets 나 .env 에 넣어 주세요.")
        return 2
    watch = load_watchlist()
    kapt_code = next((w.ids.get("kapt_code") for w in watch if w.ids.get("kapt_code")), None) or "A00000000"
    modes = [("직접", False)]
    if settings.kr_proxy:
        modes.append(("KR_PROXY", True))
    ok = True
    for label, use_proxy in modes:
        print(f"[{label}]")
        with _http(settings, use_proxy=use_proxy) as http:
            for api_key in ("molit_apt_trade", "molit_apt_rent", "kapt_basic"):
                result = _probe_one(settings, http, api_key, kapt_code)
                ok &= "정상" in result
                print(f"  {settings.api(api_key).name}: {result}")
    if kapt_code == "A00000000":
        print("  (공동주택 기본정보는 단지코드가 아직 없어 가짜 코드로 연결만 확인했어요)")
    return 0 if ok else 1


# ── match / summary 공통 ───────────────────────────────────────────────


def _collect(settings: Settings, gus: set[str], months: int, *, rents: bool) -> tuple[dict, dict]:
    """구·월별로 실거래를 모은다. 한 번 실패해도 나머지는 계속 모으고, 실패한 곳은 마지막에 알린다."""
    trades: dict[str, list[Trade]] = defaultdict(list)
    rent_rows: dict[str, list[Rent]] = defaultdict(list)
    failed: list[str] = []
    with _http(settings) as http:
        client = MolitClient(settings, http)
        for gu in sorted(gus):
            for ym in months_back(date.today(), months):
                try:
                    trades[gu].extend(client.trades(lawd_cd(gu), ym))
                except HttpError:
                    failed.append(f"{gu} {ym} 매매")
                if rents:
                    try:
                        rent_rows[gu].extend(client.rents(lawd_cd(gu), ym))
                    except HttpError:
                        failed.append(f"{gu} {ym} 전월세")
    if failed:
        print(f"일부 수집 실패 {len(failed)}건: " + ", ".join(failed))
    return trades, rent_rows


def _match_all(trades: dict[str, list[Trade]]) -> list[MatchResult]:
    return [match_one(w, trades.get(w.gu, [])) for w in load_watchlist()]


def _write(out: str | None, lines: list[str], quiet: bool) -> None:
    text = "\n".join(lines) + "\n"
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text, encoding="utf-8")
        print(f"→ {out}")
    if not quiet:
        sys.stdout.write(text)


def cmd_match(args: argparse.Namespace) -> int:
    settings = load_settings()
    watch = load_watchlist()
    trades, _ = _collect(settings, {w.gu for w in watch}, args.months, rents=False)
    results = _match_all(trades)
    lines = ["| 지정 단지 | 구 | 결과 | 실거래 단지명 | 동 | 지번 | 점수 | 거래 수 |", "|---|---|---|---|---|---|---|---|"]
    for r in results:
        b = r.best
        lines.append(
            f"| {r.watch.name} | {r.watch.gu} | {r.status} | {b.apt_nm if b else '-'} | "
            f"{b.umd_nm if b else '-'} | {b.jibun if b else '-'} | {b.score if b else '-'} | {b.trades if b else 0} |"
        )
        if r.status == "ambiguous":
            for c in r.candidates[1:4]:
                lines.append(f"|  ↳ 다른 후보 |  |  | {c.apt_nm} | {c.umd_nm} | {c.jibun} | {c.score} | {c.trades} |")
    counts = defaultdict(int)
    for r in results:
        counts[r.status] += 1
    print(f"매칭 {counts['matched']} · 확인 필요 {counts['ambiguous']} · 못 찾음 {counts['not_found']} (총 {len(results)})")
    _write(args.out, lines, args.quiet)
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    settings = load_settings()
    watch = load_watchlist()
    trades, rents = _collect(settings, {w.gu for w in watch}, args.months, rents=True)
    results = _match_all(trades)
    today = date.today()
    lines = [f"# 지정 단지 실거래 요약 ({today.isoformat()}, 최근 {args.days}일)", ""]
    for r in results:
        lines.append(f"## {r.watch.name} ({r.watch.gu})")
        if r.status != "matched":
            lines.append(f"- 단지 매칭 {r.status}: 후보 " + ", ".join(f"{c.apt_nm}({c.score})" for c in r.candidates[:3]))
            lines.append("")
            continue
        mine = trades_for(r, trades[r.watch.gu])
        b = r.best
        my_rents = [x for x in rents[r.watch.gu] if (x.apt_nm, x.umd_nm, x.jibun) == (b.apt_nm, b.umd_nm, b.jibun)]
        summary = summarize(mine, my_rents, today=today, days=args.days)
        if not summary:
            lines.append("- 최근 거래 없음")
        for s in summary.values():
            latest = s.latest
            latest_txt = (
                f"{eok(latest.price)} ({latest.deal_date:%m/%d}, {latest.floor}층)" if latest else "-"
            )
            jr = f", 전세가율 {s.jeonse_ratio:.0%}" if s.jeonse_ratio else ""
            lines.append(
                f"- {s.area}㎡형: 최근 {latest_txt} · 중위 {eok(s.median_price)} "
                f"({eok(s.min_price)}~{eok(s.max_price)}, {s.count}건) · 전세 중위 {eok(s.jeonse_median)} "
                f"({s.jeonse_count}건){jr}"
            )
        lines.append("")
    _write(args.out, lines, args.quiet)
    return 0


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(prog="python -m realestate")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("probe", help="API 연결과 인증키 확인").set_defaults(func=cmd_probe)

    p = sub.add_parser("match", help="지정 단지를 실거래 단지명과 맞춰 보기")
    p.add_argument("--months", type=int, default=6)
    p.add_argument("--out")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_match)

    p = sub.add_parser("summary", help="지정 단지 면적별 실거래 요약")
    p.add_argument("--months", type=int, default=4)
    p.add_argument("--days", type=int, default=90)
    p.add_argument("--out")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_summary)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (HttpError, ApiError) as exc:
        print(f"실패: {exc}")
        return 1
