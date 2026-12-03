"""공용 HTTP 클라이언트.

- 해외 IP 를 막는 호스트(config/apis.yaml 의 kr_only_hosts)로 가는 요청에만 KR_PROXY 를 붙인다.
- 연결 끊김, 5xx, 429 는 몇 번 다시 시도한다.
- 오류 메시지에서 인증키와 프록시 아이디·비밀번호를 지운다. 공개 저장소의 Actions 로그에
  비밀값이 찍히지 않게 하기 위해서다.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit

import httpx

USER_AGENT = "realestate-watch/0.1 (personal use)"

_KEY_PARAM = re.compile(r"((?:service_?key|serviceKey)=)[^&\s\"']+", re.IGNORECASE)
_URL_CREDS = re.compile(r"(\w+://)[^/@\s:]+:[^/@\s]+@")


def scrub(text: str, secrets: Iterable[str | None] = ()) -> str:
    """문자열에서 인증키, URL 속 아이디·비밀번호, 넘겨받은 비밀값을 지운다."""
    out = _KEY_PARAM.sub(r"\1***", text)
    out = _URL_CREDS.sub(r"\1***@", out)
    for secret in secrets:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "***")
    return out


class HttpError(Exception):
    """요청이 끝내 실패했다. 메시지에는 비밀값이 없다."""

    def __init__(self, message: str, *, kind: str, status: int | None = None):
        super().__init__(message)
        self.kind = kind  # "network" | "http"
        self.status = status


class HttpClient:
    def __init__(
        self,
        *,
        kr_proxy: str | None = None,
        kr_only_hosts: Iterable[str] = (),
        timeout: float = 25.0,
        retries: int = 5,
        backoff: float = 2.0,
        sleep: Callable[[float], None] = time.sleep,
        transport: httpx.BaseTransport | None = None,
        proxy_transport: httpx.BaseTransport | None = None,
    ):
        self.kr_proxy = kr_proxy
        self.kr_only_hosts = {h.lower() for h in kr_only_hosts}
        self.retries = retries
        self.backoff = backoff
        self.sleep = sleep
        headers = {"User-Agent": USER_AGENT, "Accept-Language": "ko-KR"}
        self._direct = httpx.Client(timeout=timeout, headers=headers, transport=transport)
        self._proxied: httpx.Client | None = None
        if kr_proxy:
            if proxy_transport is not None:
                self._proxied = httpx.Client(timeout=timeout, headers=headers, transport=proxy_transport)
            else:
                self._proxied = httpx.Client(timeout=timeout, headers=headers, proxy=kr_proxy)

    def close(self) -> None:
        self._direct.close()
        if self._proxied:
            self._proxied.close()

    def __enter__(self) -> "HttpClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def uses_proxy(self, url: str) -> bool:
        host = (urlsplit(url).hostname or "").lower()
        return self._proxied is not None and host in self.kr_only_hosts

    def get(self, url: str, params: dict | None = None, *, secrets: Iterable[str | None] = ()) -> httpx.Response:
        client = self._proxied if self.uses_proxy(url) else self._direct
        hide = [*secrets, self.kr_proxy]
        last: HttpError | None = None
        for attempt in range(self.retries):
            try:
                resp = client.get(url, params=params)
            except httpx.TransportError as exc:
                last = HttpError(scrub(f"{type(exc).__name__}: {exc}", hide), kind="network")
            else:
                if resp.status_code == 429 or resp.status_code >= 500:
                    last = HttpError(f"HTTP {resp.status_code}", kind="http", status=resp.status_code)
                else:
                    return resp
            if attempt + 1 < self.retries:
                self.sleep(self.backoff * (attempt + 1))
        assert last is not None
        raise last
