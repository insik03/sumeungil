"""방문 요청의 메타 판별 — 분류·브라우저·기기·유입 경로·국가 (2026-12-30).

전부 **요청 시점에 판별해 짧은 라벨만 돌려준다.** 원본 User-Agent·원본 IP·전체 리퍼러 URL은
어디에도 저장하지 않는다(저장소에는 이 모듈이 돌려준 라벨만 들어간다).

## 분류는 추정이다
User-Agent 는 요청자가 마음대로 쓰는 문자열이다. 그래서:
  - 스스로 봇·도구라고 밝힌 것만 `bot`, 모니터링 도구라고 밝힌 것만 `monitor` 로 둔다.
  - 브라우저처럼 보여도 그것만으로 사람이라 하지 않는다 — "사람(추정)"은 저장소 조회 단계에서
    **브라우저 UA + 페이지 비콘(JS 실행)** 이 둘 다 있을 때만 붙인다(visit_repo._CATEGORY).
  - 나머지는 전부 `other` → 화면에서 "미분류". 모르는 것을 봇/사람 어느 쪽으로도 밀지 않는다.
일반 브라우저 UA 로 위장한 헤드리스 봇은 "사람(추정)"에 섞인다. 화면에 한계를 적어 둔다.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger("sumeungil.util.visit_meta")

_MONITOR_UA = re.compile(
    r"prometheus|uptimerobot|pingdom|statuscake|kube-probe|googlehc|blackbox|datadog|site24x7"
    r"|newrelic|uptime-kuma|better ?uptime|updown\.io|zabbix|nagios",
    re.I,
)
# `bot(?![a-z])` — "Googlebot/2.1"·"GPTBot" 은 잡고 "bottle" 같은 단어는 피한다.
_BOT_UA = re.compile(
    r"bot(?![a-z])|crawl|spider|slurp|scrap|preview|scan|headless|phantomjs|selenium|puppeteer"
    r"|playwright|python|curl/|wget|httpx|aiohttp|go-http-client|java/|okhttp|libwww|axios"
    r"|postman|insomnia|facebookexternalhit|yeti/|lighthouse|pagespeed|zgrab|masscan|nmap"
    r"|nuclei|censys|expanse|httpclient|feedfetcher|mediapartners|ia_archiver",
    re.I,
)
# 순서가 중요하다 — Edge·Whale·삼성 인터넷 UA 에는 전부 "Chrome" 과 "Safari" 가 들어 있다.
_BROWSERS: tuple[tuple[str, str], ...] = (
    ("KAKAOTALK", "KakaoTalk"),
    ("NAVER(", "Naver"),
    ("Whale/", "Whale"),
    ("SamsungBrowser/", "Samsung Internet"),
    ("Edg", "Edge"),
    ("OPR/", "Opera"),
    ("Firefox/", "Firefox"),
    ("FxiOS/", "Firefox"),
    ("CriOS/", "Chrome"),
    ("Chrome/", "Chrome"),
    ("Safari/", "Safari"),
)
_TABLET = re.compile(r"iPad|Tablet|Android(?!.*Mobile)")
_MOBILE = re.compile(r"Mobi|iPhone|Android")


def classify(ua: str | None, *, has_accept_language: bool, path: str = "") -> tuple[str, str, str]:
    """→ (ua_kind, browser, device). ua_kind ∈ monitor|monitor_ua|bot|browser|other.

    `Accept-Language` 가 없는 "브라우저"는 `other` 다 — 실제 브라우저는 항상 이 헤더를 보내고,
    브라우저 UA 만 흉내 낸 스캐너는 흔히 빠뜨린다. 확실치 않으니 봇이 아니라 미분류로 둔다.
    """
    ua = (ua or "")[:400]
    # `/metrics` 는 nginx 가 외부에 404 로 막아 둔 경로라 여기 닿는 것은 우리 Prometheus 뿐이다 →
    # 위조할 수 없는 `monitor`. UA 로 "나는 모니터링 도구"라고 밝힌 것은 누구나 흉내 낼 수 있어
    # `monitor_ua` 로 따로 둔다 — 화면 분류는 같은 "모니터링"이지만 기존 집계와 반복 요청 감지에서
    # 빠지지 않는다(빠지게 두면 UA 한 줄로 감지를 피할 수 있다).
    if path == "/metrics":
        return "monitor", "", ""
    if _MONITOR_UA.search(ua):
        return "monitor_ua", "", ""
    if _BOT_UA.search(ua):
        return "bot", "", ""
    if ua.startswith("Mozilla/") and has_accept_language:
        browser = next((name for token, name in _BROWSERS if token in ua), "기타")
        device = "tablet" if _TABLET.search(ua) else "mobile" if _MOBILE.search(ua) else "pc"
        return "browser", browser, device
    return "other", "", ""


_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,98}[a-z0-9])?$")
_SEARCH_HOST = re.compile(r"(?:^|\.)(?:google|naver|daum|bing|yahoo|duckduckgo|yandex|baidu|ecosia|zum)\.")


def _bare_host(host: str | None) -> str:
    return (host or "").strip().lower().split(":")[0].removeprefix("www.")


def ref_source(ref_host: str | None, own_host: str | None) -> tuple[str, str]:
    """리퍼러 **호스트명** → (ref_type, ref_host). ref_type ∈ direct|search|external|internal|"".

    브라우저가 호스트명만 보낸다(VisitBeacon.tsx) — 경로·쿼리 파라미터는 서버에 오지도 않는다.
    형식이 이상하면 추측하지 않고 ("", "") 를 돌려준다(= 유입 경로 미확인).
    """
    if ref_host is None or not ref_host.strip():
        return "direct", ""
    host = _bare_host(ref_host)
    if not _HOST_RE.match(host):
        return "", ""
    if host == _bare_host(own_host):
        return "internal", ""
    return ("search" if _SEARCH_HOST.search(host) else "external"), host


# --- 국가 ---------------------------------------------------------------------
# 서버 안의 로컬 mmdb 파일만 본다. 방문자 IP 를 외부 조회 서비스로 보내지 않는다.
# 파일이 없거나 열 수 없으면 국가는 빈 문자열(= 화면에서 "미확인")로 남는다.

_reader = None
_reader_unavailable = False


def _geo_reader():
    global _reader, _reader_unavailable
    if _reader is not None or _reader_unavailable:
        return _reader
    from ..config import settings

    path = settings.geoip_db_path
    if not path:
        _reader_unavailable = True
        return None
    try:
        import maxminddb

        _reader = maxminddb.open_database(path)
    except Exception as exc:  # noqa: BLE001 — 패키지 없음·파일 없음·손상 전부 "국가 미확인"으로 수렴
        _reader_unavailable = True
        logger.warning("국가 판별 비활성화 — GEOIP_DB_PATH 를 열 수 없습니다: %s", type(exc).__name__)
    return _reader


def geo_enabled() -> bool:
    return _geo_reader() is not None


def country_code(ip: str | None) -> str:
    """IP → ISO 3166-1 alpha-2 국가 코드. 모르면 빈 문자열. IP 자체는 돌려주지도 남기지도 않는다."""
    reader = _geo_reader()
    if reader is None or not ip:
        return ""
    try:
        record = reader.get(ip)
    except Exception:  # noqa: BLE001 — "unknown" 같은 비IP 문자열
        return ""
    code = ((record or {}).get("country") or {}).get("iso_code") or ""
    return code if re.fullmatch(r"[A-Z]{2}", code) else ""


__all__ = ("classify", "country_code", "geo_enabled", "ref_source")
