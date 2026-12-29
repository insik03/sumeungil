/** 원천 소수점을 유지한다. 39.9를 40으로 올리면 서버 판정과 달라 보인다. */
export function congestionValue(index: number): string {
  return String(Number(index.toFixed(2)));
}
