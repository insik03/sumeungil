"""트래픽 분석(2026-12-30) 검증 — 분류·세션·유입·내부 제외·기간 조회·급증/반복 감지·보관.

    cd backend && py scripts/verify_traffic_analytics.py

임시 Postgres 스키마에서 돈다(개발 DB 를 건드리지 않는다). 관리자 비밀번호는 실행마다 새로 만든
일회용 값이며 어디에도 남지 않는다.
"""

from __future__ import annotations

import os
import secrets
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass

from _pg_test_helpers import drop_schema, isolated_database_url  # noqa: E402

_ISOLATED_DSN, _BASE_DSN, _SCHEMA = isolated_database_url()
os.environ["DATABASE_URL"] = _ISOLATED_DSN

from app.security.admin_auth import make_password_hash  # noqa: E402

_PASSWORD = secrets.token_urlsafe(18)
os.environ["ADMIN_PASSWORD_HASH"] = make_password_hash(_PASSWORD)
os.environ["ADMIN_SESSION_SECRET"] = secrets.token_urlsafe(32)
os.environ["ADMIN_OPERATORS"] = ""
os.environ["GEOIP_DB_PATH"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from app.deps import get_database  # noqa: E402
from app.main import app  # noqa: E402
from app.middleware.visit_log import INTERNAL_COOKIE  # noqa: E402
from app.repositories import visit_repo  # noqa: E402
from app.util import visit_meta  # noqa: E402
from app.util.time import now_kst  # noqa: E402
from app.util.visit_meta import classify, country_code, ref_source  # noqa: E402

FAIL: list[str] = []
TOTAL = 0


def check(name: str, cond: bool, extra: str = "") -> None:
    global TOTAL
    TOTAL += 1
    if not cond:
        FAIL.append(name)
    print(f"  [{'OK ' if cond else 'FAIL'}] {name}{(' — ' + extra) if extra else ''}")


CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
GOOGLEBOT = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
BROWSER = {"User-Agent": CHROME, "Accept-Language": "ko-KR,ko;q=0.9"}


def sessions(where: str = "TRUE") -> list[dict]:
    return get_database().read(
        lambda conn: conn.execute(f"SELECT * FROM visit_session WHERE {where} ORDER BY id").fetchall()
    )


def main() -> int:
    print("\n=== 1. 분류 (순수 함수) ===")
    check("Chrome + Accept-Language → browser/Chrome/pc", classify(CHROME, has_accept_language=True) == ("browser", "Chrome", "pc"))
    check("iPhone Safari → browser/Safari/mobile", classify(IPHONE, has_accept_language=True) == ("browser", "Safari", "mobile"))
    check("Edge 는 Chrome 으로 잡히지 않는다", classify(CHROME + " Edg/131.0", has_accept_language=True)[1] == "Edge")
    check("Android 태블릿(Mobile 없음) → tablet",
          classify("Mozilla/5.0 (Linux; Android 14; SM-X710) AppleWebKit/537.36 Chrome/131.0 Safari/537.36", has_accept_language=True)[2] == "tablet")
    check("Googlebot → bot", classify(GOOGLEBOT, has_accept_language=False)[0] == "bot")
    check("HeadlessChrome → bot", classify(CHROME.replace("Chrome/", "HeadlessChrome/"), has_accept_language=True)[0] == "bot")
    check("python-requests → bot", classify("python-requests/2.32", has_accept_language=False)[0] == "bot")
    check("모니터링 UA 자칭 → monitor_ua(위조 가능하므로 /metrics 와 구분)",
          classify("UptimeRobot/2.0", has_accept_language=False)[0] == "monitor_ua")
    check("/metrics 경로 → monitor(UA 무관)", classify(CHROME, has_accept_language=True, path="/metrics")[0] == "monitor")
    check("브라우저 UA 인데 Accept-Language 없음 → 미분류(other), 봇으로 단정하지 않음",
          classify(CHROME, has_accept_language=False)[0] == "other")
    check("빈 UA → 미분류(other)", classify("", has_accept_language=False)[0] == "other")
    check("None UA → 미분류(other)", classify(None, has_accept_language=False)[0] == "other")

    print("\n=== 2. 유입 경로 (순수 함수) ===")
    check("리퍼러 없음 → direct", ref_source("", "sumeungil.co.kr") == ("direct", ""))
    check("www.google.com → search/google.com", ref_source("www.google.com", "sumeungil.co.kr") == ("search", "google.com"))
    check("m.search.naver.com → search", ref_source("m.search.naver.com", "sumeungil.co.kr")[0] == "search")
    check("blog.example.org → external", ref_source("blog.example.org", "sumeungil.co.kr") == ("external", "blog.example.org"))
    check("자기 사이트(www·포트 무시) → internal", ref_source("www.sumeungil.co.kr", "sumeungil.co.kr:443") == ("internal", ""))
    check("경로·쿼리가 붙은 값은 저장하지 않는다", ref_source("google.com/search?q=secret", "x") == ("", ""))
    check("이메일 같은 값은 저장하지 않는다", ref_source("user@example.com", "x") == ("", ""))

    print("\n=== 3. 국가 — DB 미설정이면 추정하지 않는다 ===")
    check("GEOIP_DB_PATH 없음 → geo 꺼짐", visit_meta.geo_enabled() is False)
    check("GEOIP_DB_PATH 없음 → 국가 빈 문자열", country_code("8.8.8.8") == "")

    class _FakeReader:  # 로컬 mmdb 리더 대역 — 실제 DB 파일 없이 조회 경로만 확인한다
        def get(self, ip):
            if ip == "bad":
                raise ValueError("not an ip")
            return {"1.1.1.1": {"country": {"iso_code": "KR"}}, "2.2.2.2": {"country": {"iso_code": "xx!"}}}.get(ip)

    visit_meta._reader = _FakeReader()
    check("DB 조회 → 국가 코드만", country_code("1.1.1.1") == "KR")
    check("DB 에 없는 IP → 빈 문자열", country_code("9.9.9.9") == "")
    check("형식이 이상한 코드는 버린다", country_code("2.2.2.2") == "")
    check("IP 가 아닌 값에도 죽지 않는다", country_code("bad") == "")
    visit_meta._reader = None

    print("\n=== 4. 수집 (HTTP) ===")
    visitor = TestClient(app, base_url="https://testserver", headers=BROWSER)
    r = visitor.post("/api/v1/visit", json={"path": "/", "ref": "www.google.com"})
    check("페이지 비콘 204", r.status_code == 204, str(r.status_code))
    visitor.post("/api/v1/visit", json={"path": "/regions", "ref": "testserver"})
    visitor.get("/")
    rows = sessions("ua_kind = 'browser'")
    check("같은 방문자의 연속 요청은 세션 1개", len(rows) == 1, f"{len(rows)}개")
    s = rows[0] if rows else {}
    check("페이지 조회 2", s.get("page_views") == 2, str(s.get("page_views")))
    check("유입 경로는 첫 화면 것만 남는다(search/google.com)", (s.get("ref_type"), s.get("ref_host")) == ("search", "google.com"))
    check("브라우저·기기 라벨만 저장", (s.get("browser"), s.get("device")) == ("Chrome", "pc"))
    check("세션 표에 원본 IP·UA 컬럼이 없다", not ({"ip", "user_agent", "ua", "referrer"} & set(s)))
    check("ip_hash 는 16자 가명값", len(s.get("ip_hash", "")) == 16 and "testclient" not in s.get("ip_hash", ""))

    TestClient(app, base_url="https://testserver", headers={"User-Agent": GOOGLEBOT}).post(
        "/api/v1/visit", json={"path": "/"})
    check("봇 UA 비콘 → bot 세션", len(sessions("ua_kind = 'bot'")) == 1)

    TestClient(app, base_url="https://testserver", headers={"User-Agent": CHROME}).get("/")
    check("Accept-Language 없는 API 요청 → other(미분류) 세션", len(sessions("ua_kind = 'other'")) == 1)

    visitor.post("/api/v1/visit", json={"path": "/a", "ref": "evil.com/path?email=a@b.c"})
    check("쿼리 붙은 리퍼러가 와도 어떤 행에도 남지 않는다",
          not any("?" in x["ref_host"] or "@" in x["ref_host"] or "/" in x["ref_host"] for x in sessions()))

    def hour_hits() -> int:
        return get_database().read(
            lambda conn: conn.execute("SELECT COALESCE(SUM(hits), 0) AS n FROM visit_hour_daily").fetchone()["n"])

    before = hour_hits()
    scraper = TestClient(app, base_url="https://testserver", headers={"User-Agent": "Prometheus/2.53.0"})
    scraper.get("/metrics")
    scraper.get("/metrics")
    mon = sessions("ua_kind = 'monitor'")
    check("/metrics 는 monitor 세션 1개에 누적", len(mon) == 1 and mon[0]["hits"] == 2)
    check("/metrics 는 기존 시간대 집계에 들어가지 않는다", hour_hits() == before, f"{before} → {hour_hits()}")
    TestClient(app, base_url="https://testserver", headers={"User-Agent": "UptimeRobot/2.0"}).get("/")
    check("모니터링 UA 를 자칭한 외부 요청은 기존 집계에 남는다(숨을 수 없다)", hour_hits() == before + 1)
    visitor.post("/api/v1/visit", json={"path": "/long", "ref": "a" * 200 + ".com"})
    pv = sessions("ua_kind = 'browser'")[0]["page_views"]
    check("지나치게 긴 리퍼러가 와도 페이지 조회는 센다(유입만 버림)", pv == 4, str(pv))

    print("\n=== 5. 내부 테스트 접속 제외 ===")
    admin = TestClient(app, base_url="https://testserver", headers=BROWSER)
    check("무인증 분석 조회 401", admin.get("/api/v1/admin/traffic/analytics").status_code == 401)
    check("무인증 제외 설정 401", admin.post("/api/v1/admin/traffic/internal", json={"enabled": True}).status_code == 401)
    r = admin.post("/api/v1/admin/login", json={"password": _PASSWORD})
    check("관리자 로그인 200", r.status_code == 200, str(r.status_code))

    human_before = sessions("ua_kind = 'browser'")[0]["hits"]
    admin.post("/api/v1/visit", json={"path": "/"})
    check("관리자 세션 쿠키가 있으면 internal 세션으로만 기록", len(sessions("ua_kind = 'internal'")) == 1)
    check("…사람 세션 수치는 그대로", sessions("ua_kind = 'browser'")[0]["hits"] == human_before)

    r = admin.post("/api/v1/admin/traffic/internal", json={"enabled": True})
    token = r.cookies.get(INTERNAL_COOKIE) or admin.cookies.get(INTERNAL_COOKIE)
    set_cookie = r.headers.get("set-cookie", "")
    check("제외 쿠키 발급", r.status_code == 200 and bool(token))
    check("제외 쿠키는 HttpOnly·Secure·SameSite=Lax", all(x in set_cookie.lower() for x in ("httponly", "secure", "samesite=lax")))
    a = admin.get("/api/v1/admin/traffic/analytics").json()
    check("분석 응답이 제외 상태를 알려준다", a.get("internal_excluded") is True)

    internal_hits = sum(x["hits"] for x in sessions("ua_kind = 'internal'"))
    dev = TestClient(app, base_url="https://testserver", headers=BROWSER, cookies={INTERNAL_COOKIE: token or ""})
    dev.post("/api/v1/visit", json={"path": "/"})
    check("로그아웃 상태여도 제외 쿠키만으로 internal",
          sum(x["hits"] for x in sessions("ua_kind = 'internal'")) == internal_hits + 1)
    forged = TestClient(app, base_url="https://testserver", headers=BROWSER, cookies={INTERNAL_COOKIE: "1"})
    forged.post("/api/v1/visit", json={"path": "/"})
    check("위조한 제외 쿠키는 통하지 않는다(일반 방문으로 집계)",
          sum(x["hits"] for x in sessions("ua_kind = 'internal'")) == internal_hits + 1)
    nonascii = TestClient(app, base_url="https://testserver", headers={**BROWSER, "Cookie": f"{INTERNAL_COOKIE}=%ED%95%9C"})
    check("이상한 쿠키 값에도 요청이 죽지 않는다", nonascii.post("/api/v1/visit", json={"path": "/"}).status_code == 204)

    print("\n=== 6. 기간 조회 API ===")
    today = now_kst().strftime("%Y-%m-%d")
    a = admin.get(f"/api/v1/admin/traffic/analytics?start={today}&end={today}").json()
    cats = {c["category"]: c for c in a["categories"]}
    check("human·bot·monitor·unknown·internal 로 나뉜다", set(cats) == {"human", "bot", "monitor", "unknown", "internal"}, str(sorted(cats)))
    check("사람(추정) 방문자 1", cats.get("human", {}).get("visitors") == 1)
    check("봇 세션 1", cats.get("bot", {}).get("sessions") == 1)
    check("수집 시작일 = 오늘", a["collected_since"] == today)
    check("국가 DB 미설정이 응답에 드러난다", a["geo_enabled"] is False)
    check("국가는 전부 빈 값(지어내지 않음)", all(c["country"] == "" for c in a["countries"]))
    check("유입 경로 search/google.com 집계", any(x["ref_type"] == "search" and x["ref_host"] == "google.com" for x in a["referrers"]))
    check("이탈률·체류시간 계산됨", a["engagement"]["bounce_rate"] is not None and a["engagement"]["avg_duration_sec"] is not None)
    check("급증 판정 보류(과거 데이터 없음 → baseline null)", a["surge"]["baseline_avg"] is None and a["surge"]["is_surge"] is False)
    check("응답에 원본 IP 가 없다", "testclient" not in admin.get("/api/v1/admin/traffic/analytics").text)
    check("형식 틀린 날짜 400", admin.get("/api/v1/admin/traffic/analytics?start=2026-13-99").status_code == 400)
    old = admin.get("/api/v1/admin/traffic/analytics?start=2020-01-01&end=2020-01-31").json()
    check("보관기간 밖 시작일은 90일 안으로 잘린다", old["start"] >= "2026" and old["start"] <= old["end"])
    check("기존 /admin/traffic 응답은 그대로 동작", admin.get("/api/v1/admin/traffic").status_code == 200)
    r = admin.post("/api/v1/admin/traffic/internal", json={"enabled": False})
    check("제외 해제 200", r.status_code == 200 and admin.get("/api/v1/admin/traffic/analytics").json()["internal_excluded"] is False)

    print("\n=== 7. 세션 경계·급증·반복·보관 (저장소 직접) ===")
    db = get_database()

    def rec(day: str, hhmm: str, ip_hash: str, n: int = 1, **kw) -> None:
        def _tx(conn):
            for i in range(n):
                visit_repo.record(conn, day=day, hour=int(hhmm[:2]), ip_hash=ip_hash, path="/x",
                                  now_iso=f"{day}T{hhmm}:{i % 60:02d}+09:00", **kw)
        db.write(_tx)

    human = {"ua_kind": "browser", "browser": "Chrome", "device": "pc", "is_page": True}
    rec("2026-11-01", "10:00", "gap0000000000001", **human)
    rec("2026-11-01", "10:20", "gap0000000000001", **human)
    rec("2026-11-01", "11:00", "gap0000000000001", **human)
    gap = sessions("ip_hash = 'gap0000000000001'")
    check("30분 넘게 끊기면 새 세션", len(gap) == 2 and gap[0]["page_views"] == 2 and gap[1]["page_views"] == 1,
          str([(g["page_views"]) for g in gap]))
    one = db.read(lambda c: visit_repo.analytics(c, start="2026-11-01", end="2026-11-01"))
    check("이탈률 = 1페이지 세션 / 전체 (1/2)", one["engagement"]["bounce_rate"] == 0.5, str(one["engagement"]))
    check("평균 체류시간 = (20분 + 0) / 2 = 600초", one["engagement"]["avg_duration_sec"] == 600.0, str(one["engagement"]))

    for d in ("2026-11-10", "2026-11-11", "2026-11-12"):
        rec(d, "09:00", "base000000000001", n=20, **human)
    rec("2026-11-13", "09:00", "burst00000000001", n=250, ua_kind="other")
    surge = db.read(lambda c: visit_repo.analytics(c, start="2026-11-13", end="2026-11-13"))
    check("급증 감지(250건 vs 직전 평균)", surge["surge"]["is_surge"] is True, str(surge["surge"]))
    check("기준 평균은 직전 7일(없는 날은 0)로 나눈다 = 60/7", surge["surge"]["baseline_avg"] == round(60 / 7, 1), str(surge["surge"]))
    check("반복 요청 감지(한 세션 250건)", [r["ip_hash"] for r in surge["repeaters"]] == ["burst00000000001"])
    check("반복 요청은 미분류로 표시(봇으로 단정하지 않음)", surge["repeaters"][0]["category"] == "unknown")
    calm = db.read(lambda c: visit_repo.analytics(c, start="2026-11-12", end="2026-11-12"))
    check("평소 수준이면 급증 아님·반복 없음", calm["surge"]["is_surge"] is False and calm["repeaters"] == [])
    pre = db.read(lambda c: visit_repo.analytics(c, start="2026-10-01", end="2026-10-05"))
    check("수집 전 기간은 빈 결과 + 급증 판정 없음", pre["daily"] == [] and pre["surge"] is None and pre["engagement"]["bounce_rate"] is None)

    removed = db.write(lambda c: visit_repo.prune(c, before_day="2026-11-12"))
    check("보관기간 정리가 세션 표도 지운다", removed > 0 and not sessions("day < '2026-11-12'") and bool(sessions("day >= '2026-11-12'")))

    print(f"\n{'-' * 66}\n트래픽 분석: {TOTAL - len(FAIL)}/{TOTAL} PASS")
    for f in FAIL:
        print(f"  - {f}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        get_database().close()
        drop_schema(_BASE_DSN, _SCHEMA)
    sys.exit(code)
