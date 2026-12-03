# Real_Estate

서울의 경·공매와 지정 아파트 단지를 감시해서 텔레그램으로 매일 브리핑해 주는 파이프라인.

- **숙박업 투자**: 모텔·호스텔·게스트하우스·한옥 → 권리·인허가(용도변경 포함)·입지·상권·수익성 분석
- **실거주 아파트**: 지정한 단지(`config/watchlist.yaml`)의 급매·최저가·호가 변동, 경매 물건 분석
- **2단계 분석**: 매일 브리핑에서 고른 물건만 권리분석, 온라인 임장, 임장 후기 리서치까지 심층 분석

설계 문서: [docs/PIPELINE_DESIGN.md](docs/PIPELINE_DESIGN.md)

## 지금 되는 것

공공데이터포털 API 세 개(`config/apis.yaml`)로 지정 단지의 실거래를 모은다.

| API | 용도 |
|---|---|
| 국토교통부 아파트 매매 실거래가 상세 자료 | 단지·면적별 최근 매매가 |
| 국토교통부 아파트 전월세 실거래가 자료 | 단지·면적별 전세가, 전세가율 |
| 국토교통부 공동주택 기본 정보제공 서비스 | 세대수·준공일 (단지코드가 있어야 조회) |

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env   # DATA_GO_KR_KEY 채우기
.venv/bin/python -m realestate probe                      # 연결·인증키 확인
.venv/bin/python -m realestate match --out reports/match.md      # 지정 단지 ↔ 실거래 단지명 매칭
.venv/bin/python -m realestate summary --out reports/summary.md  # 면적별 실거래·전세 요약
.venv/bin/python -m pytest -q
```

`reports/`는 커밋하지 않는다. 이 저장소는 공개라서 인증키는 `.env`(로컬)나 GitHub Secrets(Actions)에만 둔다.

## GitHub Actions

- **API 연결 확인** (`probe.yml`): Actions 탭에서 직접 실행. Secrets 의 `DATA_GO_KR_KEY`(필수), `KR_PROXY`(선택)를 쓴다.
- **테스트** (`tests.yml`): 코드가 바뀌면 자동 실행.
