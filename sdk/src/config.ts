/**
 * SDK 전역 설정 — baseURL만 갖는다(API가 무인증 공개 API이므로 토큰/쿠키 설정은 없음).
 *
 * `configure()`를 아예 호출하지 않아도 현재 배포된 서버(`DEFAULT_BASE_URL`)로 바로 동작한다 —
 * FE 개발자가 로컬에서 빠르게 시도해볼 때 baseUrl부터 찾아야 하는 진입 장벽을 없애기 위함이다.
 * 그 기본값은 **이 SDK가 게시된 시점의 주소**라서, 주소가 바뀌면 SDK를 다시 배포해야 갱신된다 —
 * 다른 주소를 쓰는 환경(로컬·시험)에서는 `configure({ baseUrl: ... })`로 덮는다.
 */

/** 이 SDK 버전이 게시된 시점 기준 현재 배포 서버 주소(docs/deployment-gcp.md "배포 상태와 접속 정보"). */
const DEFAULT_BASE_URL = "https://integrated-info.kro.kr";

export interface CrawlingSdkConfig {
  /** 예: "https://integrated-info.kro.kr". 끝의 슬래시는 있어도 없어도 된다. 생략 시 DEFAULT_BASE_URL. */
  baseUrl?: string;
  /**
   * 읽기 요청의 재시도 횟수(기본값 2). 0이면 재시도하지 않는다.
   *
   * 쓰기 요청(POST/PUT/PATCH/DELETE)은 이 값과 무관하게 재시도하지 않는다 — 이유는
   * `client.ts`의 설명 참고.
   */
  maxRetries?: number;
  /**
   * 응답을 기다리는 한계(밀리초, 기본 15000). 0이면 끈다 — 끄면 응답이 없을 때 영구히 기다린다.
   */
  timeoutMs?: number;
  /**
   * fetch에 넘길 추가 옵션.
   *
   * SDK가 정하는 `method`·`body`는 덮어쓰지 못하고, `headers`는 SDK의 것과 **합쳐진다**(같은
   * 이름이면 이쪽이 이긴다). 여기 `signal`을 주면 타임아웃 신호와 함께 묶인다 — 다만 이 설정은
   * 프로세스 전역이라 요청마다 다른 신호를 주는 용도로는 쓸 수 없다.
   */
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

/**
 * 지금 쓰는 서버 주소 — 끝의 슬래시를 떼어 돌려준다.
 *
 * 생성된 주소 함수가 이것을 쓴다. 그쪽이 `getConfig().baseUrl`을 직접 읽지 않는 이유: 끝의
 * 슬래시를 떼는 규칙이 생성물마다 복사되면 한 군데만 빠져도 `//auth/...`가 만들어진다.
 */
export function baseUrl(): string {
  return currentConfig.baseUrl.replace(/\/+$/, "");
}

/** 현재 유효한 설정을 반환한다 — `configure()`를 한 번도 안 불렀어도 기본값을 반환한다(예외를 던지지 않음). */
export function getConfig(): CrawlingSdkConfig & { baseUrl: string; maxRetries: number } {
  return currentConfig;
}
