"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError } from "../../lib/api";
import {
  AdminTrafficAnalytics as Analytics,
  fetchAdminTrafficAnalytics,
  setAdminInternalExclude,
} from "../../lib/adminApi";

/**
 * 트래픽 분석 (2026-12-30) — 운영 트래픽 탭 안의 기간별 분석 구역.
 *
 * ## 화면이 지켜야 할 정직성
 * - **분류는 추정이다.** "사람"은 브라우저로 보이고 페이지를 실제로 연(JS 실행) 세션일 뿐이다.
 *   일반 브라우저로 위장한 자동화 도구는 여기 섞인다. 스스로 봇이라 밝히지 않은 나머지는
 *   봇으로 몰지 않고 "미분류"로 둔다.
 * - **없는 데이터를 0 으로 그리지 않는다.** 세션 수집 시작일(`collected_since`) 이전 날짜는
 *   "방문 없음"이 아니라 "수집 전"이다. 평균·이탈률도 세션이 없으면 "-" 로 둔다.
 * - 국가는 접속 시점에 서버가 판별한 국가 코드뿐이다. IP 는 여기에도 서버에도 없다.
 */

const CATEGORY_LABEL: Record<string, string> = {
  human: "사람 (추정)",
  bot: "봇·크롤러",
  monitor: "모니터링",
  unknown: "미분류",
  internal: "내부 테스트",
};
const REF_LABEL: Record<string, string> = {
  direct: "직접 접속",
  search: "검색엔진",
  external: "외부 링크",
  internal: "사이트 내 이동(세션 재개)",
  "": "미확인",
};
const DEVICE_LABEL: Record<string, string> = { pc: "PC", mobile: "모바일", tablet: "태블릿", "": "미확인" };

/** 한국 시간 기준 날짜(YYYY-MM-DD). 서버 집계가 KST 날짜 단위다. */
function kstDay(offsetDays = 0): string {
  return new Date(Date.now() + 9 * 3600_000 + offsetDays * 86_400_000).toISOString().slice(0, 10);
}

function countryName(code: string): string {
  if (!code) return "미확인";
  try {
    return new Intl.DisplayNames(["ko"], { type: "region" }).of(code) ?? code;
  } catch {
    return code;
  }
}

function duration(sec: number | null): string {
  if (sec === null) return "-";
  const s = Math.round(sec);
  return s < 60 ? `${s}초` : `${Math.floor(s / 60)}분 ${s % 60}초`;
}

function Bars({ rows, empty }: { rows: { label: string; value: number }[]; empty: string }) {
  if (rows.length === 0) return <p className="admin-traffic__none">{empty}</p>;
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ul className="admin-bars admin-bars--wide">
      {rows.map((r) => (
        <li key={r.label} className="admin-bar">
          <span className="admin-bar__label">{r.label}</span>
          <span className="admin-bar__track">
            <span className="admin-bar__fill" style={{ width: `${(r.value / max) * 100}%` }} />
          </span>
          <span className="admin-bar__value">{r.value}</span>
        </li>
      ))}
    </ul>
  );
}

export default function AdminTrafficAnalytics({ onSessionLost }: { onSessionLost: () => void }) {
  const [start, setStart] = useState(() => kstDay(-6));
  const [end, setEnd] = useState(() => kstDay());
  const [data, setData] = useState<Analytics | null>(null);
  const [failed, setFailed] = useState(false);

  const load = useCallback(async () => {
    setFailed(false);
    try {
      setData(await fetchAdminTrafficAnalytics(start, end));
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onSessionLost();
      else setFailed(true);
    }
  }, [start, end, onSessionLost]);

  useEffect(() => {
    void load();
  }, [load]);

  const setRange = (days: number) => {
    setStart(kstDay(-(days - 1)));
    setEnd(kstDay());
  };

  const toggleInternal = async () => {
    if (!data) return;
    try {
      await setAdminInternalExclude(!data.internal_excluded);
      await load();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onSessionLost();
      else setFailed(true);
    }
  };

  const filter = (
    <div className="admin-traffic__filter">
      {[1, 7, 30, 90].map((n) => (
        <button key={n} type="button" className="admin-btn admin-btn--ghost admin-btn--sm" onClick={() => setRange(n)}>
          {n === 1 ? "오늘" : `최근 ${n}일`}
        </button>
      ))}
      <input
        type="date" className="admin-select" aria-label="시작일"
        value={start} min={kstDay(-89)} max={end}
        onChange={(e) => e.target.value && setStart(e.target.value)}
      />
      <span>~</span>
      <input
        type="date" className="admin-select" aria-label="종료일"
        value={end} min={start} max={kstDay()}
        onChange={(e) => e.target.value && setEnd(e.target.value)}
      />
    </div>
  );

  if (failed || !data) {
    return (
      <section className="admin-traffic__block">
        <h3 className="admin-traffic__title">트래픽 분석</h3>
        {filter}
        {failed ? (
          <div className="admin-empty">
            <p>트래픽 분석을 불러오지 못했어요.</p>
            <button type="button" className="admin-btn admin-btn--primary" onClick={() => void load()}>
              다시 시도
            </button>
          </div>
        ) : (
          <div className="admin-row admin-row--skeleton" />
        )}
      </section>
    );
  }

  const cat = (name: string) => data.categories.find((c) => c.category === name);
  const days = [...new Set(data.daily.map((d) => d.day))];
  const cell = (day: string, name: string) => data.daily.find((d) => d.day === day && d.category === name);

  const humanByCountry = data.countries.filter((c) => c.category === "human");
  const domestic = humanByCountry.filter((c) => c.country === "KR").reduce((n, c) => n + c.visitors, 0);
  const unknownCountry = humanByCountry.filter((c) => c.country === "").reduce((n, c) => n + c.visitors, 0);
  const overseas = humanByCountry.reduce((n, c) => n + c.visitors, 0) - domestic - unknownCountry;
  const countryCodes = [...new Set(data.countries.map((c) => c.country))].slice(0, 15);
  const countryCell = (code: string, name: string) =>
    data.countries.find((c) => c.country === code && c.category === name)?.visitors ?? 0;

  const refTotals = new Map<string, number>();
  for (const r of data.referrers) refTotals.set(r.ref_type, (refTotals.get(r.ref_type) ?? 0) + r.sessions);
  const refHosts = data.referrers.filter((r) => r.ref_host);

  const eng = data.engagement;
  const peak = Math.max(1, ...data.hourly.map((h) => h.hits));
  const single = data.start === data.end;
  const periodLabel = single ? data.start : `${data.start} ~ ${data.end}`;

  return (
    <>
      <section className="admin-traffic__block">
        <h3 className="admin-traffic__title">트래픽 분석 · {periodLabel}</h3>
        {filter}
        {data.collected_since === null ? (
          <p className="admin-traffic__caveat">
            아직 분석 데이터가 없어요. 분류·국가·유입 경로는 이 기능이 배포된 뒤의 접속부터 쌓입니다.
            그 이전 접속은 이런 정보를 남기지 않았기 때문에 되살릴 수 없어요.
          </p>
        ) : data.collected_since > data.start ? (
          <p className="admin-traffic__caveat">
            분류·국가·유입 경로는 <b>{data.collected_since}</b>부터 수집했어요. 그 이전 날짜는
            방문이 없었던 것이 아니라 <b>수집 전</b>이라 아래에 나오지 않습니다.
          </p>
        ) : null}
      </section>

      {data.surge?.is_surge ? (
        <p className="admin-traffic__caveat admin-traffic__caveat--alert">
          <b>트래픽 급증</b> — {data.surge.day} 요청 {data.surge.hits}건, 직전 {data.surge.baseline_days}일
          평균 {data.surge.baseline_avg}건의 {data.surge.ratio}배입니다. 아래 &ldquo;반복 요청&rdquo;과
          봇·미분류 비중을 확인하세요.
        </p>
      ) : data.surge ? (
        <p className="admin-traffic__caption">
          {data.surge.baseline_avg === null
            ? `급증 판정 보류 — 비교할 과거 데이터가 ${data.surge.baseline_days}일뿐이에요(3일 이상 필요).`
            : `${data.surge.day} 요청 ${data.surge.hits}건 · 직전 ${data.surge.baseline_days}일 평균 ${data.surge.baseline_avg}건 — 급증 아님.`}
        </p>
      ) : null}

      <div className="admin-traffic__kpis">
        <div className="admin-kpi">
          <span className="admin-kpi__num">{cat("human")?.visitors ?? 0}</span>
          <span className="admin-kpi__label">사람 방문자 (추정)</span>
        </div>
        <div className="admin-kpi">
          <span className="admin-kpi__num">{cat("bot")?.sessions ?? 0}</span>
          <span className="admin-kpi__label">봇·크롤러 세션</span>
        </div>
        <div className="admin-kpi">
          <span className="admin-kpi__num">{cat("unknown")?.sessions ?? 0}</span>
          <span className="admin-kpi__label">미분류 세션</span>
        </div>
        <div className="admin-kpi">
          <span className="admin-kpi__num">{cat("monitor")?.hits ?? 0}</span>
          <span className="admin-kpi__label">모니터링 요청</span>
        </div>
      </div>

      <p className="admin-traffic__caveat">
        분류는 <b>추정</b>입니다. &ldquo;사람&rdquo;은 브라우저로 보이면서 페이지를 실제로 연 세션이고,
        스스로 봇·모니터링 도구라고 밝힌 요청만 봇·모니터링으로 셉니다. 어느 쪽인지 확실하지 않은
        요청은 &ldquo;미분류&rdquo;예요. 일반 브라우저로 위장한 자동화 도구는 &ldquo;사람&rdquo;에 섞일 수 있습니다.
      </p>

      <section className="admin-traffic__block">
        <h3 className="admin-traffic__title">방문 세션 · 사람(추정) 기준</h3>
        <div className="admin-traffic__kpis">
          <div className="admin-kpi">
            <span className="admin-kpi__num">{eng.sessions}</span>
            <span className="admin-kpi__label">방문 세션</span>
          </div>
          <div className="admin-kpi">
            <span className="admin-kpi__num">{eng.page_views}</span>
            <span className="admin-kpi__label">페이지 조회</span>
          </div>
          <div className="admin-kpi">
            <span className="admin-kpi__num">{duration(eng.avg_duration_sec)}</span>
            <span className="admin-kpi__label">평균 체류시간</span>
          </div>
          <div className="admin-kpi">
            <span className="admin-kpi__num">
              {eng.bounce_rate === null ? "-" : `${Math.round(eng.bounce_rate * 100)}%`}
            </span>
            <span className="admin-kpi__label">이탈률 (1페이지만 본 세션)</span>
          </div>
        </div>
        <p className="admin-traffic__caption">
          세션은 같은 방문자의 요청이 30분 넘게 끊기기 전까지의 한 묶음이에요. 체류시간은 첫 요청부터
          마지막 요청까지라, 마지막 화면을 읽은 시간은 들어가지 않아 실제보다 짧게 나옵니다.
        </p>
      </section>

      <section className="admin-traffic__block">
        <h3 className="admin-traffic__title">날짜별</h3>
        {days.length === 0 ? (
          <p className="admin-traffic__none">이 기간에 수집된 분석 데이터가 없어요.</p>
        ) : (
          <div className="admin-table__wrap">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>날짜</th>
                  <th>사람 방문자 (추정)</th>
                  <th>세션 · 조회</th>
                  <th>봇 세션</th>
                  <th>미분류 세션</th>
                  <th>모니터링 요청</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {days.map((day) => (
                  <tr key={day}>
                    <td className="admin-table__date">{day}</td>
                    <td className="admin-table__num">{cell(day, "human")?.visitors ?? 0}</td>
                    <td className="admin-table__num">
                      {cell(day, "human")?.sessions ?? 0} · {cell(day, "human")?.page_views ?? 0}
                    </td>
                    <td className="admin-table__num">{cell(day, "bot")?.sessions ?? 0}</td>
                    <td className="admin-table__num">{cell(day, "unknown")?.sessions ?? 0}</td>
                    <td className="admin-table__num">{cell(day, "monitor")?.hits ?? 0}</td>
                    <td className="admin-table__actions">
                      {!single && (
                        <button
                          type="button" className="admin-btn admin-btn--ghost admin-btn--sm"
                          onClick={() => { setStart(day); setEnd(day); }}
                        >
                          상세
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="admin-traffic__block">
        <h3 className="admin-traffic__title">국가별 방문자</h3>
        {!data.geo_enabled && (
          <p className="admin-traffic__caveat">
            서버에 국가 판별용 DB 파일이 설정되지 않아 지금은 국가를 기록하지 않고 있어요
            (GEOIP_DB_PATH). 설정한 뒤의 접속부터 국가가 채워집니다.
          </p>
        )}
        <p className="admin-traffic__caption">
          사람(추정) 방문자 — 국내 {domestic} · 해외 {overseas} · 미확인 {unknownCountry}. 국가는 접속
          시점에 서버 안에서 판별한 국가 코드만 저장하며, IP 주소는 저장하지 않습니다.
        </p>
        {countryCodes.length === 0 ? (
          <p className="admin-traffic__none">아직 기록이 없어요.</p>
        ) : (
          <ul className="admin-paths">
            {countryCodes.map((code) => (
              <li key={code || "-"} className="admin-path">
                <span>{countryName(code)}</span>
                <span className="admin-path__meta">
                  사람 {countryCell(code, "human")} · 봇 {countryCell(code, "bot")} · 미분류 {countryCell(code, "unknown")}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="admin-traffic__block">
        <h3 className="admin-traffic__title">유입 경로 · 사람(추정) 세션</h3>
        <Bars
          rows={[...refTotals].map(([type, value]) => ({ label: REF_LABEL[type] ?? type, value }))}
          empty="아직 기록이 없어요."
        />
        {refHosts.length > 0 && (
          <ul className="admin-paths admin-paths--gap">
            {refHosts.map((r) => (
              <li key={`${r.ref_type}:${r.ref_host}`} className="admin-path">
                <code>{r.ref_host}</code>
                <span className="admin-path__meta">{REF_LABEL[r.ref_type] ?? r.ref_type}</span>
                <b>{r.sessions}</b>
              </li>
            ))}
          </ul>
        )}
        <p className="admin-traffic__caption admin-traffic__caption--after">
          들어온 사이트의 도메인만 저장합니다. 주소의 경로와 검색어 같은 파라미터는 브라우저에서
          떼고 보내므로 서버에 남지 않아요.
        </p>
      </section>

      <section className="admin-traffic__block">
        <h3 className="admin-traffic__title">기기 · 브라우저 · 사람(추정) 세션</h3>
        <Bars
          rows={data.devices.map((d) => ({ label: DEVICE_LABEL[d.name] ?? d.name, value: d.sessions }))}
          empty="아직 기록이 없어요."
        />
        <div className="admin-traffic__gap" />
        <Bars rows={data.browsers.map((b) => ({ label: b.name || "미확인", value: b.sessions }))} empty="" />
      </section>

      <section className="admin-traffic__block">
        <h3 className="admin-traffic__title">비정상 반복 요청</h3>
        <p className="admin-traffic__caption">
          한 세션에서 200건 이상, 또는 분당 60건 이상으로 30건 넘게 요청한 경우예요. 아래 값은 IP 가
          아니라 되돌릴 수 없는 가명값이라 누구인지는 알 수 없습니다.
        </p>
        {data.repeaters.length === 0 ? (
          <p className="admin-traffic__none">이 기간에는 없어요.</p>
        ) : (
          <ul className="admin-paths">
            {data.repeaters.map((r) => (
              <li key={`${r.ip_hash}:${r.started_at}`} className="admin-path">
                <code>{r.ip_hash}</code>
                <span className="admin-path__meta">
                  {r.day.slice(5)} {r.started_at.slice(11, 16)}~{r.last_seen.slice(11, 16)} ·{" "}
                  {CATEGORY_LABEL[r.category] ?? r.category} · {countryName(r.country)} · 분당 {r.per_min}건
                </span>
                <b>{r.hits}</b>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="admin-traffic__block">
        <h3 className="admin-traffic__title">시간대별 요청 · {periodLabel}</h3>
        <ul className="admin-hours">
          {data.hourly.map((h) => (
            <li key={h.hour} className="admin-hour" title={`${h.hour}시 · ${h.hits}건`}>
              <span className="admin-hour__fill" style={{ height: `${(h.hits / peak) * 100}%` }} />
              <span className="admin-hour__label">{h.hour % 6 === 0 ? h.hour : ""}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="admin-traffic__block">
        <h3 className="admin-traffic__title">많이 열린 경로 · {periodLabel}</h3>
        {data.top_paths.length === 0 ? (
          <p className="admin-traffic__none">아직 기록이 없어요.</p>
        ) : (
          <ul className="admin-paths">
            {data.top_paths.map((p) => (
              <li key={p.path} className="admin-path">
                <code>{p.path}</code>
                <b>{p.hits}</b>
              </li>
            ))}
          </ul>
        )}
        <p className="admin-traffic__caption admin-traffic__caption--after">
          시간대·경로는 분류 전 합계예요(모니터링과 내부 테스트 접속만 빠져 있습니다).
        </p>
      </section>

      <section className="admin-traffic__block">
        <h3 className="admin-traffic__title">내부 테스트 접속 제외</h3>
        <p className="admin-traffic__caption">
          이 콘솔에 로그인해 있는 동안의 접속은 자동으로 통계에서 빠집니다. 로그아웃한 뒤에도 이
          브라우저의 테스트 접속을 빼려면 아래를 켜 두세요(이 브라우저에만 90일 적용, 기기마다 따로).
          이 기간에 제외된 내부 세션: {cat("internal")?.sessions ?? 0}
        </p>
        <div>
          <button type="button" className="admin-btn admin-btn--ghost" onClick={() => void toggleInternal()}>
            {data.internal_excluded ? "이 브라우저 제외 중 — 해제하기" : "이 브라우저를 통계에서 제외"}
          </button>
        </div>
      </section>
    </>
  );
}
