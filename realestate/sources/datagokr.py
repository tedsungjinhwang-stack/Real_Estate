"""공공데이터포털 응답 공통 처리: 오류 판별과 XML 항목 꺼내기."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass

SUCCESS_CODES = {"000", "00", "0"}


class ApiError(Exception):
    """공공데이터포털이 오류를 돌려줬다(인증키 미등록, 서비스 없음, 호출 한도 초과 등)."""

    def __init__(self, message: str, *, code: str | None = None):
        super().__init__(message)
        self.code = code


@dataclass
class XmlPage:
    items: list[dict[str, str]]
    total_count: int | None
    page_no: int | None
    num_of_rows: int | None


def _text(el: ET.Element | None) -> str | None:
    if el is None or el.text is None:
        return None
    return el.text.strip()


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except ValueError:
        return None


def parse_xml_page(text: str) -> XmlPage:
    """data.go.kr 의 XML 응답을 항목 목록으로 바꾼다. 오류 응답이면 ApiError."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ApiError(f"XML 이 아니에요: {text[:120]!r}") from exc

    if root.tag == "OpenAPI_ServiceResponse":
        header = root.find("cmmMsgHeader")
        code = _text(header.find("returnReasonCode")) if header is not None else None
        msg = _text(header.find("errMsg")) if header is not None else None
        auth = _text(header.find("returnAuthMsg")) if header is not None else None
        raise ApiError(f"{msg or '오류'} ({auth or ''})".strip(), code=code)

    code = _text(root.find("header/resultCode"))
    if code is not None and code not in SUCCESS_CODES:
        raise ApiError(_text(root.find("header/resultMsg")) or "오류", code=code)

    items = [
        {child.tag: (child.text or "").strip() for child in item}
        for item in root.findall("body/items/item")
    ]
    return XmlPage(
        items=items,
        total_count=_int(_text(root.find("body/totalCount"))),
        page_no=_int(_text(root.find("body/pageNo"))),
        num_of_rows=_int(_text(root.find("body/numOfRows"))),
    )


def check_json_header(data: dict) -> None:
    """JSON 응답의 header.resultCode 를 확인한다."""
    if "OpenAPI_ServiceResponse" in data:
        header = data["OpenAPI_ServiceResponse"].get("cmmMsgHeader", {})
        raise ApiError(
            f"{header.get('errMsg', '오류')} ({header.get('returnAuthMsg', '')})",
            code=header.get("returnReasonCode"),
        )
    header = (data.get("response") or {}).get("header") or data.get("header") or {}
    code = str(header.get("resultCode", "")) or None
    if code is not None and code not in SUCCESS_CODES:
        raise ApiError(header.get("resultMsg") or "오류", code=code)
