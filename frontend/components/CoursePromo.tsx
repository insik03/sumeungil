"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import type { FeaturedResponse } from "../lib/api";
import { withRegionCode } from "../lib/regionQuery";

interface CoursePromoProps {
  /** 선택된 지역(sigungu_cd). FeaturedSpots/ThemeCollections와 동일 원칙. */
  regionCode?: string | null;
  featured: FeaturedResponse | null;
}

/** 6~7초 사이 임의 값 — 매 전환마다 미세하게 다른 간격이라 기계적으로 째깍거리는 느낌을 줄인다. */
function nextIntervalMs(): number {
  return 6000 + Math.random() * 1000;
}

function prefersReducedMotion(): boolean {
  if (typeof window === "undefined") return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function shuffle<T>(arr: T[]): T[] {
  const a = arr.slice();
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

/**
 * §22/§24(03-design-spec.md) — Acenda 레퍼런스의 "EXPLORE MALDIVES" 다크 풀블리드 사진 섹션을
 * 흡수한 홈 신규 섹션. 큰 헤드라인 + /course(AI 추천 코스) CTA로 재해석했다.
 *
 * 추천 목록의 사진을 재사용하고 배너가 보일 때만 전환한다.
 *
 * 크로스페이드는 이미지 2겹(레이어 A/B)을 opacity로만 스왑한다 — Hero.tsx 캐러셀에서
 * scrollIntoView/track.scrollTo류가 페이지 세로 스크롤까지 끌고 간 버그(대표 리포트 2건)의
 * 교훈을 그대로 승계해 이 컴포넌트는 스크롤 관련 API를 전혀 쓰지 않는다(opacity 전환뿐이라
 * 레이아웃/스크롤에 영향이 있을 수 없는 구조).
 *
 * prefers-reduced-motion이면 자동 전환을 시작하지 않는다(첫 사진에서 정적으로 멈춘다,
 * Hero.tsx 자동 순환과 동일 원칙). 사진이 0장이면 기존 폴백(잉크→딥그린 그라디언트)을 그대로
 * 쓴다 — 이 섹션 자체를 숨기지 않는다(카피·CTA는 정적이라 사진 실패와 무관하게 항상 노출 가능).
 */
export default function CoursePromo({ regionCode, featured }: CoursePromoProps) {
  const [pool, setPool] = useState<string[]>([]);
  const [visible, setVisible] = useState(false);
  const [frontLayer, setFrontLayer] = useState<0 | 1>(0);
  const [layerSrc, setLayerSrc] = useState<[string | null, string | null]>([null, null]);

  const poolRef = useRef<string[]>([]);
  const posRef = useRef(0);
  const frontLayerRef = useRef<0 | 1>(0);
  const sectionRef = useRef<HTMLElement>(null);

  useEffect(() => {
    const section = sectionRef.current;
    if (!section) return;
    const observer = new IntersectionObserver(([entry]) => setVisible(entry.isIntersecting));
    observer.observe(section);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const photoUrls = [...(featured?.trending ?? []), ...(featured?.hidden_picks ?? [])]
      .map((spot) => spot.image_url)
      .filter((url): url is string => Boolean(url));
    const nextPool = shuffle([...new Set(photoUrls)]);
    poolRef.current = nextPool;
    setPool(nextPool);
    posRef.current = 0;
    frontLayerRef.current = 0;
    setFrontLayer(0);
    setLayerSrc([nextPool[0] ?? null, null]);
  }, [featured]);

  // 6~7초 크로스페이드 — 사진 2장 이상 + prefers-reduced-motion이 아닐 때만 순환한다.
  useEffect(() => {
    if (!visible || pool.length < 2 || prefersReducedMotion()) return;

    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;

    const tick = () => {
      timer = setTimeout(() => {
        if (cancelled) return;
        const p = poolRef.current;
        if (p.length < 2) return;
        const nextPos = (posRef.current + 1) % p.length;
        posRef.current = nextPos;
        const backLayer: 0 | 1 = frontLayerRef.current === 0 ? 1 : 0;

        setLayerSrc((prev) => {
          const updated: [string | null, string | null] = [prev[0], prev[1]];
          updated[backLayer] = p[nextPos];
          return updated;
        });
        frontLayerRef.current = backLayer;
        setFrontLayer(backLayer);
        tick();
      }, nextIntervalMs());
    };

    tick();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [pool, visible]);

  const hasPhotos = visible && pool.length > 0;
  const className = `course-promo${hasPhotos ? " course-promo--photo" : ""}`;

  return (
    <section className={className} ref={sectionRef} aria-labelledby="coursePromoHeading">
      {hasPhotos && (
        <div className="course-promo__photos" aria-hidden="true">
          {([0, 1] as const).map((layer) => {
            const src = layerSrc[layer];
            if (!src) return null;
            const visible = frontLayer === layer;
            return (
              <div
                key={layer}
                className={`course-promo__photo-layer${visible ? " course-promo__photo-layer--visible" : ""}`}
                style={{ "--course-promo-photo": `url("${src}")` } as React.CSSProperties}
              />
            );
          })}
          <div className="course-promo__overlay" />
        </div>
      )}
      <div className="course-promo__inner">
        <span className="hero__eyebrow">AI 추천 코스</span>
        <h2 className="course-promo__title" id="coursePromoHeading">
          아무도 모르는
          <br />
          오늘의 코스, AI가 짜드려요
        </h2>
        {/* §35(2026-07-31, 백로그 D21) — 이 배너가 이미 받고 있던 regionCode(사진 조회용)를
            CTA 링크에도 그대로 붙여, 홈에서 고른 지역이 /course로 이어지게 한다. 미선택이면
            withRegionCode가 href를 그대로 돌려줘 기존 동작과 동일하다. */}
        <Link
          className="btn btn--coral btn--lg course-promo__cta"
          href={withRegionCode("/course", regionCode)}
        >
          AI 추천 코스 보러가기
        </Link>
      </div>
    </section>
  );
}
