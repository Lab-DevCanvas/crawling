/**
 * SDK 전역 설정 — baseURL만 갖는다(API가 무인증 공개 API이므로 토큰/쿠키 설정은 없음).
 */

export interface CrawlingSdkConfig {
  /** 예: "http://34.59.75.165:8000". 끝의 슬래시는 있어도 없어도 된다. */
  baseUrl: string;
  /** 재시도 없이 즉시 실패로 처리하고 싶으면 0으로 설정(기본값 2). */
  maxRetries?: number;
  /** fetch에 넘길 추가 옵션(신호 취소 등). */
  fetchOptions?: RequestInit;
}

let currentConfig: CrawlingSdkConfig | null = null;

/** 이 프로세스(브라우저 탭/Node 프로세스)에서 SDK가 쓸 baseUrl 등을 한 번 설정한다. */
export function configure(config: CrawlingSdkConfig): void {
  currentConfig = { maxRetries: 2, ...config };
}

export function getConfig(): CrawlingSdkConfig {
  if (!currentConfig) {
    throw new Error(
      "crawling-sdk가 아직 configure()되지 않았다 — 사용 전에 configure({ baseUrl: '...' })를 호출하라.",
    );
  }
  return currentConfig;
}
