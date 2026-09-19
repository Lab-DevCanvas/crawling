/**
 * 상태코드별 타입 에러 클래스.
 *
 * 역할/범위: 이 파일은 손으로 유지보수하는 "에러 형태" 뼈대만 정의한다(코드젠 대상 아님 — 상태코드
 * 4xx/5xx 그룹은 HTTP 표준으로 고정돼 있어 API가 바뀐다고 이 파일이 바뀔 일이 없다). 각 엔드포인트가
 * "왜" 그 상태코드를 던지는지에 대한 구체적 설명은 `src/generated/endpoints/*.ts`의 함수별 TSDoc에
 * openapi.json의 `responses[].description`이 그대로 코드젠되어 있다 — 이 클래스들은 그 설명을
 * 배포하는 그릇일 뿐이다.
 */

/** 서버가 non-2xx를 응답했을 때 SDK가 던지는 에러의 공통 베이스. `instanceof`로 좁혀 쓴다. */
export class ApiError extends Error {
  /** 실패한 요청의 HTTP 상태코드. */
  readonly status: number;
  /** 응답 바디를 파싱한 값(대개 `{ detail: string }`, 파싱 실패 시 원본 텍스트). */
  readonly body: unknown;
  /** 실패한 요청의 경로(예: `/activities/123`). */
  readonly path: string;

  constructor(status: number, path: string, body: unknown, message?: string) {
    super(message ?? `API request to ${path} failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.path = path;
    this.body = body;
  }
}

/** 400 — 요청 자체가 형식적으로 잘못됨(드묾, 대개 422가 대신 쓰임). */
export class ApiBadRequestError extends ApiError {
  constructor(path: string, body: unknown) {
    super(400, path, body);
    this.name = "ApiBadRequestError";
  }
}

/** 404 — 요청한 리소스(activity/crawl job/raw item)가 존재하지 않음. */
export class ApiNotFoundError extends ApiError {
  constructor(path: string, body: unknown) {
    super(404, path, body);
    this.name = "ApiNotFoundError";
  }
}

/** 409 — 상태 충돌(예: 같은 source에 대해 이미 진행 중인 crawl job이 있음). */
export class ApiConflictError extends ApiError {
  constructor(path: string, body: unknown) {
    super(409, path, body);
    this.name = "ApiConflictError";
  }
}

/** 422 — 요청 파라미터/바디 검증 실패, 또는 알 수 없는 source 값 등 의미적으로 처리 불가능한 요청. */
export class ApiValidationError extends ApiError {
  constructor(path: string, body: unknown) {
    super(422, path, body);
    this.name = "ApiValidationError";
  }
}

/** 5xx — 서버 내부 오류. `client.ts`가 이 상태에는 자동 재시도를 먼저 시도한 뒤에만 던진다. */
export class ApiServerError extends ApiError {
  constructor(status: number, path: string, body: unknown) {
    super(status, path, body);
    this.name = "ApiServerError";
  }
}

/** 네트워크 자체가 실패함(서버 응답을 아예 못 받음) — fetch가 reject한 경우. */
export class ApiNetworkError extends ApiError {
  constructor(path: string, cause: unknown) {
    super(0, path, null, `Network request to ${path} failed: ${String(cause)}`);
    this.name = "ApiNetworkError";
    this.cause = cause;
  }
}

/** 상태코드 -> 타입 에러 클래스 매핑. `src/client.ts`가 non-2xx 응답마다 호출한다. */
export function errorForStatus(status: number, path: string, body: unknown): ApiError {
  switch (status) {
    case 400:
      return new ApiBadRequestError(path, body);
    case 404:
      return new ApiNotFoundError(path, body);
    case 409:
      return new ApiConflictError(path, body);
    case 422:
      return new ApiValidationError(path, body);
    default:
      if (status >= 500) return new ApiServerError(status, path, body);
      return new ApiError(status, path, body);
  }
}
