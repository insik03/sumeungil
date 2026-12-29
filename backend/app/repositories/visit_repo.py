"""운영 트래픽 집계 저장·조회 (부록 X, 2026-08-10).

## 왜 만들었나
대표 지시로 관리자 화면에 트래픽·오늘 방문자·인기 경로를 보여주게 됐다. 그전까지 앱은
방문을 **전혀 기록하지 않았고**, nginx 로그는 컨테이너를 재생성할 때마다 통째로 사라져
배포할 때마다 리셋됐다. 그래서 앱이 직접 집계를 쌓는다.

## 원본 IP 를 저장하지 않는다
`ip_hash`(키 붙은 HMAC 앞 16자)만 남긴다 — 대표 결정(2026-08-10). 원본 IP보다 노출
위험은 낮지만, 반복 방문을 구분할 수 있는 가명 식별자이므로 개인정보 보호 대상에서
제외된다고 단정하지 않는다. 실제 수집 항목·목적·90일 보관·파기는 개인정보처리방침과
일치시킨다. IP 차단은 불가능하지만, 같은 해시의 hits로 어뷰징을 감지한다.
2026-12-30: 국가는 **접속 시점에** 서버 안의 로컬 DB로 판별해 국가 코드만 세션 표에 남긴다
(해시에서 역산하는 것이 아니다 — util/visit_meta.country_code).

## 요청마다 행을 남기지 않는다
(날짜, ip_hash) 단위 UPSERT 누적이라 행 수가 **방문자 수**에 비례하고 요청 수와는 무관하다.

2026-08-17: PostgreSQL 전환(db/postgres.py)으로 `?` → `%s`로 바뀌었다(`ON CONFLICT ...
DO UPDATE SET ... = excluded.col`은 SQLite·Postgres 공통 문법이라 그대로 재사용).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import psycopg

# 보관 기간. 넘은 날짜는 기동 시 지운다 — 무기한 보관은 그 자체가 리스크다.
RETENTION_DAYS = 90
REVIEW_PATH = "/review"

# --- 트래픽 분석 (2026-12-30) -------------------------------------------------
# 같은 방문자의 요청이 이 시간 넘게 끊기면 새 세션으로 본다(웹 분석의 통상 기준).
SESSION_GAP_MIN = 30
# 급증 판정: 종료일 요청 수가 직전 7일 평균의 이 배수 이상이고 최소 건수를 넘을 때.
# 비교할 과거 일수가 이보다 적으면 판정하지 않는다(없는 기준을 지어내지 않는다).
SURGE_RATIO = 2.0
SURGE_MIN_HITS = 100
SURGE_MIN_BASELINE_DAYS = 3
# 반복 요청 판정: 한 세션이 이 건수 이상이거나, 분당 이 속도 이상으로 일정 건수 넘게 두드릴 때.
REPEAT_SESSION_HITS = 200
REPEAT_PER_MIN = 60
REPEAT_MIN_HITS = 30

# 세션 분류. **추정**이다 — "사람"은 브라우저 UA 이면서 페이지 비콘(JS 실행)까지 보낸 세션뿐이고,
# 스스로 봇·모니터링이라 밝히지 않은 나머지는 전부 미분류(unknown)다(util/visit_meta.py).
_CATEGORY = """CASE WHEN ua_kind IN ('bot', 'monitor', 'internal') THEN ua_kind
                    WHEN ua_kind = 'monitor_ua' THEN 'monitor'
                    WHEN ua_kind = 'browser' AND page_views > 0 THEN 'human'
                    ELSE 'unknown' END"""
_HUMAN = "ua_kind = 'browser' AND page_views > 0"
_EXTERNAL = "ua_kind NOT IN ('monitor', 'internal')"
_SECONDS = "EXTRACT(EPOCH FROM (last_seen::timestamptz - started_at::timestamptz))"


def record(
    conn: psycopg.Connection,
    *,
    day: str,
    hour: int,
    ip_hash: str,
    path: str,
    now_iso: str,
    is_page: bool = False,
    ua_kind: str = "other",
    browser: str = "",
    device: str = "",
    country: str = "",
    ref_type: str = "",
    ref_host: str = "",
) -> None:
    """요청 1건을 집계에 반영한다. 실패해도 요청 처리를 막지 않는 것은 호출부 책임.

    모니터링(`/metrics` 수집 등)과 내부 테스트 접속은 **세션 표에만** 남기고 기존 세 집계
    (방문자·경로·시간대)에는 넣지 않는다 — 2026-12-30 이전에는 Prometheus 가 30초마다 긁는
    `/metrics` 가 "전체 요청"에 섞여 있었다.
    """
    # 같은 ip_hash 의 동시 요청(페이지 첫 로드 때 비콘+API 여러 건)이 세션을 여러 개 만들지
    # 않게 트랜잭션 동안 직렬화한다. 다른 방문자끼리는 서로 막지 않는다.
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (ip_hash,))
    gap_iso = (datetime.fromisoformat(now_iso) - timedelta(minutes=SESSION_GAP_MIN)).isoformat(timespec="seconds")
    cur = conn.execute(
        """
        UPDATE visit_session SET
            hits = hits + 1, page_views = page_views + %s, last_seen = %s,
            country = CASE WHEN country = '' THEN %s ELSE country END,
            ref_host = CASE WHEN ref_type = '' THEN %s ELSE ref_host END,
            ref_type = CASE WHEN ref_type = '' THEN %s ELSE ref_type END
        WHERE id = (
            SELECT id FROM visit_session
            WHERE day = %s AND ip_hash = %s AND ua_kind = %s AND browser = %s AND device = %s
              AND last_seen >= %s
            ORDER BY last_seen DESC LIMIT 1
        )
        """,
        (int(is_page), now_iso, country, ref_host, ref_type, day, ip_hash, ua_kind, browser, device, gap_iso),
    )
    if not cur.rowcount:
        conn.execute(
            """
            INSERT INTO visit_session (day, ip_hash, ua_kind, browser, device, country, ref_type, ref_host,
                                       started_at, last_seen, page_views, hits)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)
            """,
            (day, ip_hash, ua_kind, browser, device, country, ref_type, ref_host, now_iso, now_iso, int(is_page)),
        )
    if ua_kind in ("monitor", "internal"):
        return
    conn.execute(
        """
        INSERT INTO visit_daily (day, ip_hash, hits, first_seen, last_seen, page_hits, api_hits, review_hits)
        VALUES (%s, %s, 1, %s, %s, %s, %s, %s)
        ON CONFLICT (day, ip_hash) DO UPDATE SET
            hits = visit_daily.hits + 1,
            last_seen = excluded.last_seen,
            page_hits = visit_daily.page_hits + excluded.page_hits,
            api_hits = visit_daily.api_hits + excluded.api_hits,
            review_hits = visit_daily.review_hits + excluded.review_hits
        """,
        (day, ip_hash, now_iso, now_iso, int(is_page), int(not is_page and path.startswith("/api/")),
         int(is_page and path == REVIEW_PATH)),
    )
    conn.execute(
        """
        INSERT INTO visit_path_daily (day, path, hits) VALUES (%s, %s, 1)
        ON CONFLICT (day, path) DO UPDATE SET hits = visit_path_daily.hits + 1
        """,
        (day, path),
    )
    conn.execute(
        """
        INSERT INTO visit_hour_daily (day, hour, hits) VALUES (%s, %s, 1)
        ON CONFLICT (day, hour) DO UPDATE SET hits = visit_hour_daily.hits + 1
        """,
        (day, hour),
    )


def prune(conn: psycopg.Connection, *, before_day: str) -> int:
    """보관 기간이 지난 집계를 지운다. 지운 행 수를 돌려준다."""
    total = 0
    for table in ("visit_daily", "visit_path_daily", "visit_hour_daily", "visit_session"):
        cur = conn.execute(f"DELETE FROM {table} WHERE day < %s", (before_day,))
        total += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    return total


def summary(conn: psycopg.Connection, *, today: str, days: int) -> dict:
    """관리자 화면용 집계.

    `visitors` 는 **고유 ip_hash 수**다. 같은 사람이 여러 번 와도 1로 센다.
    다만 이동통신 IP 는 바뀌고 사무실은 공유되므로 **정확한 사람 수가 아니라 추정치**다 —
    화면에서도 그렇게 표기해야 한다.
    """
    row = conn.execute(
        """
        SELECT COUNT(*) AS visitors, COALESCE(SUM(hits), 0) AS hits,
               COALESCE(MAX(hits), 0) AS top_hits,
               COUNT(*) FILTER (WHERE page_hits > 0) AS page_visitors,
               COALESCE(SUM(page_hits), 0) AS page_views,
               COALESCE(SUM(api_hits), 0) AS api_hits
        FROM visit_daily WHERE day = %s
        """,
        (today,),
    ).fetchone()
    today_visitors = int(row["visitors"] or 0)
    today_hits = int(row["hits"] or 0)
    today_top_hits = int(row["top_hits"] or 0)

    daily = [
        {"day": r["day"], "visitors": int(r["visitors"]), "hits": int(r["hits"]),
         "page_visitors": int(r["page_visitors"]), "page_views": int(r["page_views"]),
         "api_hits": int(r["api_hits"])}
        for r in conn.execute(
            """
            SELECT day, COUNT(*) AS visitors, SUM(hits) AS hits,
                   COUNT(*) FILTER (WHERE page_hits > 0) AS page_visitors,
                   SUM(page_hits) AS page_views, SUM(api_hits) AS api_hits
            FROM visit_daily
            GROUP BY day ORDER BY day DESC LIMIT %s
            """,
            (days,),
        ).fetchall()
    ]

    review_since = (date.fromisoformat(today) - timedelta(days=days - 1)).isoformat()
    review = conn.execute(
        """
        SELECT COUNT(DISTINCT ip_hash) AS visitors, COALESCE(SUM(review_hits), 0) AS views
        FROM visit_daily WHERE day BETWEEN %s AND %s AND review_hits > 0
        """,
        (review_since, today),
    ).fetchone()

    recent = conn.execute(
        """
        SELECT COUNT(DISTINCT ip_hash) AS active FROM visit_daily
        WHERE day BETWEEN %s AND %s AND page_hits > 0
        AND last_seen::timestamptz >= CURRENT_TIMESTAMP - INTERVAL '5 minutes'
        """,
        ((date.fromisoformat(today) - timedelta(days=1)).isoformat(), today),
    ).fetchone()

    top_paths = [
        {"path": r["path"], "hits": int(r["hits"])}
        for r in conn.execute(
            "SELECT path, hits FROM visit_path_daily WHERE day = %s ORDER BY hits DESC LIMIT 10",
            (today,),
        ).fetchall()
    ]

    hours = {int(r["hour"]): int(r["hits"]) for r in conn.execute(
        "SELECT hour, hits FROM visit_hour_daily WHERE day = %s", (today,)
    ).fetchall()}

    # 어뷰징 감지용 — 오늘 가장 많이 두드린 상위 5개 해시. 신원은 알 수 없고,
    # "한 명이 몇 번 두드렸나"만 보인다. 그것이 이 목록의 유일한 목적이다.
    heavy = [
        {"ip_hash": r["ip_hash"], "hits": int(r["hits"]),
         "first_seen": r["first_seen"], "last_seen": r["last_seen"]}
        for r in conn.execute(
            """
            SELECT ip_hash, hits, first_seen, last_seen FROM visit_daily
            WHERE day = %s ORDER BY hits DESC LIMIT 5
            """,
            (today,),
        ).fetchall()
    ]

    return {
        "today_visitors": today_visitors,
        "today_hits": today_hits,
        "today_top_hits": today_top_hits,
        "today_page_visitors": int(row["page_visitors"]),
        "recent_active": int(recent["active"]),
        "today_page_views": int(row["page_views"]),
        "today_api_hits": int(row["api_hits"]),
        "review_since": review_since,
        "review_visitors": int(review["visitors"]),
        "review_page_views": int(review["views"]),
        "daily": daily,
        "top_paths": top_paths,
        "hourly": [{"hour": h, "hits": hours.get(h, 0)} for h in range(24)],
        "heavy_clients": heavy,
        "retention_days": RETENTION_DAYS,
    }


def analytics(conn: psycopg.Connection, *, start: str, end: str) -> dict:
    """기간(`start`~`end`, 양끝 포함) 트래픽 분석. 전부 `visit_session` 에서 읽는다.

    세션 수집을 시작하기 전 날짜에는 행이 없다 — 0 으로 채워 "방문이 없었다"처럼 보이게 하지
    않도록 `collected_since`(가장 이른 수집일)를 함께 돌려준다. 화면이 그 이전을 "수집 전"으로 적는다.
    """
    span = (start, end)

    def rows(sql: str, params: tuple = span) -> list[dict]:
        return conn.execute(sql, params).fetchall()

    since = conn.execute("SELECT MIN(day) AS d FROM visit_session").fetchone()["d"]

    daily = rows(f"""
        SELECT day, {_CATEGORY} AS category, COUNT(*) AS sessions, COUNT(DISTINCT ip_hash) AS visitors,
               SUM(page_views) AS page_views, SUM(hits) AS hits
        FROM visit_session WHERE day BETWEEN %s AND %s GROUP BY 1, 2 ORDER BY 1 DESC, 2
    """)
    categories = rows(f"""
        SELECT {_CATEGORY} AS category, COUNT(*) AS sessions, COUNT(DISTINCT ip_hash) AS visitors,
               SUM(page_views) AS page_views, SUM(hits) AS hits
        FROM visit_session WHERE day BETWEEN %s AND %s GROUP BY 1 ORDER BY 1
    """)
    countries = rows(f"""
        SELECT country, {_CATEGORY} AS category, COUNT(DISTINCT ip_hash) AS visitors, COUNT(*) AS sessions
        FROM visit_session WHERE day BETWEEN %s AND %s AND {_EXTERNAL} GROUP BY 1, 2 ORDER BY 3 DESC
    """)
    referrers = rows(f"""
        SELECT ref_type, ref_host, COUNT(*) AS sessions
        FROM visit_session WHERE day BETWEEN %s AND %s AND {_HUMAN} GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 20
    """)
    browsers = rows(f"""
        SELECT browser AS name, COUNT(*) AS sessions
        FROM visit_session WHERE day BETWEEN %s AND %s AND {_HUMAN} GROUP BY 1 ORDER BY 2 DESC
    """)
    devices = rows(f"""
        SELECT device AS name, COUNT(*) AS sessions
        FROM visit_session WHERE day BETWEEN %s AND %s AND {_HUMAN} GROUP BY 1 ORDER BY 2 DESC
    """)
    eng = conn.execute(f"""
        SELECT COUNT(*) AS sessions, COALESCE(SUM(page_views), 0) AS page_views,
               AVG({_SECONDS}) AS avg_sec, COUNT(*) FILTER (WHERE page_views = 1) AS bounces
        FROM visit_session WHERE day BETWEEN %s AND %s AND {_HUMAN}
    """, span).fetchone()
    sessions = int(eng["sessions"])
    engagement = {
        "sessions": sessions,
        "page_views": int(eng["page_views"]),
        "avg_duration_sec": round(float(eng["avg_sec"]), 1) if sessions else None,
        "bounce_rate": round(int(eng["bounces"]) / sessions, 3) if sessions else None,
    }

    repeaters = [
        {**r, "per_min": round(float(r["per_min"]), 1)}
        for r in rows(f"""
            SELECT day, ip_hash, {_CATEGORY} AS category, country, hits, page_views, started_at, last_seen,
                   hits / GREATEST({_SECONDS} / 60.0, 1) AS per_min
            FROM visit_session
            WHERE day BETWEEN %s AND %s AND {_EXTERNAL}
              AND (hits >= %s OR (hits >= %s AND hits / GREATEST({_SECONDS} / 60.0, 1) >= %s))
            ORDER BY hits DESC LIMIT 10
        """, (*span, REPEAT_SESSION_HITS, REPEAT_MIN_HITS, REPEAT_PER_MIN))
    ]

    # 급증 — 종료일 vs 직전 7일 평균. 수집 시작 전 날짜는 기준에서 뺀다(0 으로 치면 거짓 급증).
    surge = None
    if since is not None and since <= end:
        end_d = date.fromisoformat(end)
        base_from = max((end_d - timedelta(days=7)).isoformat(), since)
        base_days = (end_d - date.fromisoformat(base_from)).days
        by_day = {r["day"]: int(r["hits"]) for r in rows(
            f"SELECT day, SUM(hits) AS hits FROM visit_session WHERE day BETWEEN %s AND %s AND {_EXTERNAL} GROUP BY 1",
            (base_from, end),
        )}
        hits = by_day.get(end, 0)
        surge = {"day": end, "hits": hits, "baseline_days": base_days, "baseline_avg": None, "ratio": None,
                 "is_surge": False}
        if base_days >= SURGE_MIN_BASELINE_DAYS:
            avg = sum(v for d, v in by_day.items() if d != end) / base_days
            surge["baseline_avg"] = round(avg, 1)
            surge["ratio"] = round(hits / avg, 2) if avg else None
            surge["is_surge"] = hits >= SURGE_MIN_HITS and hits >= SURGE_RATIO * avg

    hours = {int(r["hour"]): int(r["hits"]) for r in rows(
        "SELECT hour, SUM(hits) AS hits FROM visit_hour_daily WHERE day BETWEEN %s AND %s GROUP BY 1"
    )}
    return {
        "start": start,
        "end": end,
        "collected_since": since,
        "daily": daily,
        "categories": categories,
        "countries": countries,
        "referrers": referrers,
        "browsers": browsers,
        "devices": devices,
        "engagement": engagement,
        "surge": surge,
        "repeaters": repeaters,
        "top_paths": rows(
            "SELECT path, SUM(hits) AS hits FROM visit_path_daily WHERE day BETWEEN %s AND %s "
            "GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
        ),
        "hourly": [{"hour": h, "hits": hours.get(h, 0)} for h in range(24)],
        "retention_days": RETENTION_DAYS,
    }


__all__ = ("RETENTION_DAYS", "analytics", "prune", "record", "summary")
