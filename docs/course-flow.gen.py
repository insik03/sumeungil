# -*- coding: utf-8 -*-
"""AI 코스짜기 요청 흐름 다이어그램 생성기 (architecture.gen.py와 같은 시각 언어)."""
import re, pathlib

HERE = pathlib.Path(__file__).parent
ICONS = HERE / "icons" / "node_modules" / "simple-icons" / "icons"
def icon_path(name):
    return re.search(r'd="([^"]+)"', (ICONS / f"{name}.svg").read_text(encoding="utf-8")).group(1)
BRAND = {"nginx": "#009639", "fastapi": "#009688", "postgresql": "#4169E1", "naver": "#03C75A"}

W, H = 1800, 1330
out = []
def add(s): out.append(s)
TYPE_SCALE = 1.18
def text(x, y, s, size=15, weight=600, fill="#1F2328", anchor="middle", family="sans"):
    size = round(size * TYPE_SCALE, 1)
    fam = "'IBM Plex Sans KR','Malgun Gothic',sans-serif" if family == "sans" else "'IBM Plex Mono',Consolas,monospace"
    add(f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{s}</text>')
def icon(name, cx, cy, size=40, color=None):
    s = size / 24
    add(f'<g transform="translate({cx - size/2:.1f},{cy - size/2:.1f}) scale({s:.4f})"><path d="{icon_path(name)}" fill="{color or BRAND[name]}"/></g>')
def rect(x, y, w, h, r=12, fill="#FFFFFF", stroke="#1F2328", sw=2.5, dash=None, op=1):
    da = f' stroke-dasharray="{dash}"' if dash else ""
    add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{da} opacity="{op}"/>')

COLORS = {"req": "#1E8E5A", "int": "#1D63ED", "ext": "#6E7781", "warn": "#C98217", "resp": "#7950B3"}
add(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">')
add("<defs><style>@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+KR:wght@400;600;700&amp;family=IBM+Plex+Mono:wght@500&amp;display=swap');</style>"
    + "".join(f'<marker id="ah-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for k, c in COLORS.items())
    + "</defs>")
add(f'<rect width="{W}" height="{H}" fill="#12151B"/>')
add(f'<rect x="30" y="72" width="{W-60}" height="{H-102}" rx="16" fill="#FFFFFF"/>')
add('<rect x="34" y="22" width="26" height="30" rx="5" fill="#176B55"/><path d="M40 44 L47 30 L52 39 L56 33 L60 44 Z" fill="#FFFFFF"/>')
text(72, 44, "AI 코스짜기 한 번에 일어나는 일", 22, 700, "#FFFFFF", "start")
text(W - 40, 44, "POST /api/v1/courses/recommend · backend/app/services/course_service.py", 13, 400, "#9AA4AF", "end", "mono")

# ---------- 레인 ----------
LANES = [
    ("user", 175, "여행자 브라우저", "Next.js 화면"),
    ("nginx", 430, "nginx", "코스 경로 타임아웃"),
    ("fastapi", 700, "backend", "FastAPI"),
    ("tmap", 980, "SK Tmap", "경로 API"),
    ("gemini", 1260, "Gemini API", "코스 선택 · 설명"),
    ("postgresql", 1560, "postgres", "저장한 코스"),
]
TOP, BOTTOM = 118, 1212
X = {k: x for k, x, *_ in LANES}
for key, x, title, sub in LANES:
    rect(x - 110, TOP, 220, 74, 14, "#F6F8F7", "#1F2328", 2)
    ix = x - 74
    if key == "user":
        add(f'<rect x="{ix-20}" y="{TOP+22}" width="40" height="30" rx="6" fill="#FFFFFF" stroke="#1F2328" stroke-width="2"/><rect x="{ix-20}" y="{TOP+22}" width="40" height="9" rx="4" fill="#1F2328"/>')
        icon("naver", ix, TOP + 42, 12)
    elif key == "tmap":
        add(f'<g transform="translate({ix},{TOP+40})"><path d="M0,-16 C-9,-16 -15,-10 -15,-2 C-15,7 0,19 0,19 C0,19 15,7 15,-2 C15,-10 9,-16 0,-16 Z" fill="#E8371E"/><circle cx="0" cy="-3" r="5" fill="#FFFFFF"/></g>')
    elif key == "gemini":
        add(f'<g transform="translate({ix},{TOP+37})"><path d="M0,-18 C2,-8 8,-2 18,0 C8,2 2,8 0,18 C-2,8 -8,2 -18,0 C-8,-2 -2,-8 0,-18 Z" fill="#4285F4"/></g>')
    else:
        icon(key, ix, TOP + 37, 34)
    text(x - 44, TOP + 33, title, 15, 700, "#1F2328", "start")
    text(x - 44, TOP + 55, sub, 11.5, 400, "#57606A", "start")
    add(f'<line x1="{x}" y1="{TOP+74}" x2="{x}" y2="{BOTTOM}" stroke="#C9D1D9" stroke-width="2" stroke-dasharray="6 6"/>')

# ---------- 밴드 (par / alt / opt) ----------
def band(y1, y2, x1, x2, color, fill, tag, title):
    rect(x1, y1, x2 - x1, y2 - y1, 14, fill, color, 2, "7 5", 1)
    tw = len(tag) * 9 + 22
    ttl_w = len(title) * 13 * TYPE_SCALE * 0.62 + 16
    add(f'<rect x="{x1+10}" y="{y1-15}" width="{tw + ttl_w + 12}" height="30" rx="15" fill="#FFFFFF"/>')
    add(f'<rect x="{x1+14}" y="{y1-13}" width="{tw}" height="26" rx="13" fill="{color}"/>')
    text(x1 + 14 + tw / 2, y1 + 5, tag, 12, 700, "#FFFFFF", "middle", "mono")
    text(x1 + 14 + tw + 10, y1 + 5, title, 13, 600, color, "start")

# ---------- 스텝 ----------
STEP_R = 13
def step_no(x, y, n, color):
    add(f'<circle cx="{x}" cy="{y}" r="{STEP_R}" fill="{color}"/>')
    text(x, y + 5, str(n), 12, 700, "#FFFFFF", "middle", "mono")
def msg(n, frm, to, y, label, kind="req", sub=None, lfam="sans"):
    x1, x2 = X[frm], X[to]
    c = COLORS[kind]
    d = 1 if x2 > x1 else -1
    add(f'<line x1="{x1 + d*STEP_R}" y1="{y}" x2="{x2 - d*4}" y2="{y}" stroke="{c}" stroke-width="2.6" marker-end="url(#ah-{kind})"/>')
    step_no(x1, y, n, c)
    mx = (x1 + x2) / 2
    text(mx, y - 9, label, 13, 600, c, "middle", lfam)
    if sub: text(mx, y + 20, sub, 11.5, 400, "#57606A", "middle")
def selfmsg(n, lane, y, label, kind="int", sub=None):
    x = X[lane]; c = COLORS[kind]
    add(f'<path d="M{x+STEP_R},{y} h44 a10,10 0 0 1 10,10 v14 a10,10 0 0 1 -10,10 h-40" fill="none" stroke="{c}" stroke-width="2.6" marker-end="url(#ah-{kind})"/>')
    step_no(x, y, n, c)
    text(x + 72, y + 10, label, 13, 600, c, "start")
    if sub: text(x + 72, y + 30, sub, 11.5, 400, "#57606A", "start")

y = 236
msg(1, "user", "nginx", y, "코스 추천 요청", "req", "지역 · 취향 프로필 · 요청 한 줄(선택)")
y += 56
msg(2, "nginx", "fastapi", y, "프록시", "req", "로그인 필수 · IP당 분당 10회")
y += 44
selfmsg(3, "fastapi", y, "지역 스팟을 점수화해 후보 정렬", "int", "취향 · 혼잡도 · 숨은 명소 — LLM 안 씀")

def alt_split(y):
    add(f'<line x1="{X["fastapi"]-30}" y1="{y}" x2="{X["gemini"]+140}" y2="{y}" stroke="#C98217" stroke-width="1.5" stroke-dasharray="4 4"/>')

# alt 밴드 1: 장소 고르기 (course_picker)
by1 = y + 72
band(by1, by1 + 190, X["fastapi"] - 40, X["gemini"] + 150, "#C98217", "#FFF8EA", "alt", "장소 고르기 — 요청 한 줄이 있을 때")
msg(4, "fastapi", "gemini", by1 + 48, "요청 문장 + 상위 후보 최대 30곳", "warn", "같은 요청 · 같은 후보면 24h 캐시 재사용")
msg(5, "gemini", "fastapi", by1 + 104, "방문 순서 · 고른 이유", "warn", "후보에 없는 장소는 버린다")
alt_split(by1 + 134)
selfmsg(6, "fastapi", by1 + 150, "요청 없음 · 실패 · 일일 상한 → 규칙으로 고르기", "warn", "시간대별 카테고리 + 가까운 곳 순")
y = by1 + 190

# par 밴드: Tmap 동시 호출
py1 = y + 38
band(py1, py1 + 158, X["fastapi"] - 40, X["tmap"] + 150, "#1E8E5A", "#F1FAF5", "par", "구간마다 동시에")
msg(7, "fastapi", "tmap", py1 + 46, "도보 경로", "ext")
msg(8, "fastapi", "tmap", py1 + 84, "자동차 경로", "ext")
msg(9, "tmap", "fastapi", py1 + 122, "이동시간 · 거리", "ext", "실패한 구간은 값을 지어내지 않는다")
y = py1 + 158

# alt 밴드 2: 제목·요약 (course_summary_service)
ay1 = y + 38
band(ay1, ay1 + 176, X["fastapi"] - 40, X["gemini"] + 150, "#C98217", "#FFF8EA", "alt", "코스 제목 · 설명 쓰기")
msg(10, "fastapi", "gemini", ay1 + 46, "확정된 순서 · 이동시간", "warn", "스팟 순서 조합이 같으면 24h 캐시 재사용")
msg(11, "gemini", "fastapi", ay1 + 98, "제목 · 2~3문장 설명", "warn")
alt_split(ay1 + 118)
selfmsg(12, "fastapi", ay1 + 134, "실패 · 일일 상한 → 제목 · 설명 없이 진행", "warn", "코스는 그대로 나온다")
y = ay1 + 176

# 응답
y += 42
msg(13, "fastapi", "user", y, "스팟 순서 · 구간 이동 · 지도 좌표 · 설명", "resp", "타임라인 + NAVER 지도로 렌더")

# opt 밴드: 저장은 별도 요청 (POST /courses/mine)
oy1 = y + 46
band(oy1, oy1 + 104, X["user"] - 60, X["postgresql"] + 150, "#1D63ED", "#EEF4FF", "opt", "저장 버튼을 누르면")
msg(14, "user", "fastapi", oy1 + 44, "코스 저장 요청", "int")
msg(15, "fastapi", "postgresql", oy1 + 80, "내 코스 저장", "int")

# ---------- 각주 · 범례 ----------
text(60, BOTTOM + 28, "Gemini는 코스에만 쓴다(장소 고르기 · 제목과 설명). 온보딩 취향 분석 · 여행 팁 · 관광지/축제 요약은 로컬 Ollama가 맡는다.", 12.5, 400, "#57606A", "start")
text(60, BOTTOM + 50, "일일 상한은 계정당 · 전체 두 가지이고, 넘으면 Gemini 없이 규칙 기반으로 코스를 만든다. 어느 쪽이 실패해도 코스는 나온다.", 12.5, 400, "#57606A", "start")
lx0, ly0 = 60, H - 14
for i, (k, label) in enumerate([("req", "요청"), ("int", "내부"), ("ext", "외부 API"), ("warn", "LLM · 폴백"), ("resp", "응답")]):
    x = lx0 + i * 150
    add(f'<line x1="{x}" y1="{ly0-4}" x2="{x+28}" y2="{ly0-4}" stroke="{COLORS[k]}" stroke-width="3"/>')
    text(x + 36, ly0, label, 12, 500, "#9AA4AF", "start")

add("</svg>")
svg = "\n".join(out)
(HERE / "course-flow.svg").write_text(svg, encoding="utf-8")
(HERE / "course-flow.html").write_text(f'<!doctype html><meta charset="utf-8"><style>html,body{{margin:0;background:#12151B}}</style>{svg}', encoding="utf-8")
print("ok", len(svg))
