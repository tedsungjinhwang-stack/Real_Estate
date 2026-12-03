"""설정과 지정 단지 목록을 읽는다.

비밀값(인증키, 프록시)은 환경변수에서만 읽는다. 로컬에서는 저장소 루트의 .env 를 읽고,
GitHub Actions 에서는 Secrets 가 환경변수로 들어온다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"


def load_dotenv(path: Path | None = None) -> None:
    """.env 파일의 값을 환경변수로 넣는다. 이미 있는 환경변수는 덮어쓰지 않는다."""
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and value and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class ApiSpec:
    key: str
    name: str
    url: str
    format: str


@dataclass(frozen=True)
class Settings:
    data_go_kr_key: str | None
    kr_proxy: str | None
    apis: dict[str, ApiSpec]
    kr_only_hosts: tuple[str, ...]

    def api(self, key: str) -> ApiSpec:
        return self.apis[key]


def load_settings(config_dir: Path = CONFIG_DIR) -> Settings:
    raw = yaml.safe_load((config_dir / "apis.yaml").read_text(encoding="utf-8"))
    hosts = tuple(raw.pop("kr_only_hosts", []) or [])
    apis = {
        key: ApiSpec(key=key, name=spec["name"], url=spec["url"], format=spec.get("format", "xml"))
        for key, spec in raw.items()
    }
    return Settings(
        data_go_kr_key=os.environ.get("DATA_GO_KR_KEY") or None,
        kr_proxy=os.environ.get("KR_PROXY") or None,
        apis=apis,
        kr_only_hosts=hosts,
    )


@dataclass
class WatchComplex:
    """지정 단지 하나. config/watchlist.yaml 의 항목과 같다."""

    name: str
    gu: str
    dong: str | None = None
    aliases: list[str] = field(default_factory=list)
    households: int | None = None
    trade: str = "매매"
    areas: list[float] = field(default_factory=list)
    ids: dict[str, Any] = field(default_factory=dict)

    @property
    def all_names(self) -> list[str]:
        return [self.name, *self.aliases]


def load_watchlist(path: Path | None = None) -> list[WatchComplex]:
    path = path or CONFIG_DIR / "watchlist.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    defaults = raw.get("defaults") or {}
    out: list[WatchComplex] = []
    for item in raw.get("complexes") or []:
        out.append(
            WatchComplex(
                name=str(item["name"]),
                gu=str(item["gu"]),
                dong=item.get("dong"),
                aliases=[str(a) for a in item.get("aliases") or []],
                households=item.get("households"),
                trade=item.get("trade") or defaults.get("trade", "매매"),
                areas=list(item.get("areas") or defaults.get("areas") or []),
                ids=dict(item.get("ids") or {}),
            )
        )
    return out
