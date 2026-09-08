/**
 * SDK 전역 설정 — baseURL만 갖는다(API가 무인증 공개 API이므로 토큰/쿠키 설정은 없음).
 *
 * `configure()`를 아예 호출하지 않아도 현재 배포된 서버(`DEFAULT_BASE_URL`)로 바로 동작한다 —
 * FE 개발자가 로컬에서 빠르게 시도해볼 때 baseUrl부터 찾아야 하는 진입 장벽을 없애기 위함이다.
 * 이 기본값은 배포 서버의 IP가 바뀌면(docs/deployment-gcp.md 참고 — 현재는 고정되지 않은
 * ephemeral IP) SDK를 다시 배포해야 갱신된다는 뜻이므로, 프로덕션에서는 명시적으로
 * `configure({ baseUrl: ... })`를 호출해 override하는 쪽을 권장한다.
 */

/** 이 SDK 버전이 게시된 시점 기준 현재 배포 서버 주소(docs/deployment-gcp.md "팀원 접속 정보"). */
const DEFAULT_BASE_URL = "http://34.59.75.165:8000";

export interface CrawlingSdkConfig {
  /** 예: "http://34.59.75.165:8000". 끝의 슬래시는 있어도 없어도 된다. 생략 시 DEFAULT_BASE_URL. */
  baseUrl?: string;
  /** 재시도 없이 즉시 실패로 처리하고 싶으면 0으로 설정(기본값 2). */
  maxRetries?: number;
  /** fetch에 넘길 추가 옵션(신호 취소 등). */
  fetchOptions?: RequestInit;
}

/** 미설정 상태의 기본값 — `configure()`를 안 불러도 이 값 그대로 쓸 수 있게 null이 아니라 객체로 시작한다. */
let currentConfig: Required<Pick<CrawlingSdkConfig, "baseUrl" | "maxRetries">> & CrawlingSdkConfig = {
  baseUrl: DEFAULT_BASE_URL,
  maxRetries: 2,
};

/**
 * 이 프로세스(브라우저 탭/Node 프로세스)에서 SDK가 쓸 baseUrl 등을 설정한다. 선택 호출이다 —
 * 안 부르면 DEFAULT_BASE_URL(현재 배포 서버)을 그대로 쓴다. 여러 번 부르면 마지막 호출로
 * 덮어써진다(부분 설정만 넘기면 나머지는 기존 값 유지).
 */
export function configure(config: CrawlingSdkConfig): void {
  currentConfig = { ...currentConfig, ...config };
}

/** 현재 유효한 설정을 반환한다 — `configure()`를 한 번도 안 불렀어도 기본값을 반환한다(예외를 던지지 않음). */
export function getConfig(): CrawlingSdkConfig & { baseUrl: string; maxRetries: number } {
  return currentConfig;
}
