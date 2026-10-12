/**
 * 상태코드별 타입 에러 클래스.
 *
 * 역할/범위: 이 파일은 손으로 유지보수하는 "에러 형태" 뼈대만 정의한다(코드젠 대상 아님 — 상태코드
 * 4xx/5xx 그룹은 HTTP 표준으로 고정돼 있어 API가 바뀐다고 이 파일이 바뀔 일이 없다). 각 엔드포인트가
 * "왜" 그 상태코드를 던지는지에 대한 구체적 설명은 `src/generated/endpoints/*.ts`의 함수별 TSDoc에
 * openapi.json의 `responses[].description`이 그대로 코드젠되어 있다 — 이 클래스들은 그 설명을
 * 배포하는 그릇일 뿐이다.
 */

import type { components } from "./generated/schema.js";

/**
 * 서버가 보내는 에러 바디의 모양. 생성된 스펙 타입을 그대로 쓴다 — 서버가 필드를 바꾸면 여기도
 * 함께 바뀌고, 손으로 베껴 적은 모양이 낡는 일이 생기지 않는다.
 */
export type ProblemDetail = components["schemas"]["ProblemDetail"];

/**
 * 받은 바디가 서버의 에러 형식인지 판정한다.
 *
 * **항상 그 형식인 것은 아니다.** 경로가 아예 매칭되지 않은 404나 405는 프레임워크가 직접
 * 응답하므로 `code`가 없고, 중간의 프록시는 HTML을 보낼 수도 있다. 그래서 `code`를 읽기 전에
 * 이 판정을 거치게 하고, 없을 수 있다는 사실을 타입으로 드러낸다.
 */
function isProblemDetail(body: unknown): body is ProblemDetail {
  return typeof body === "object" && body !== null && typeof (body as ProblemDetail).code === "string";
}

/** 서버가 non-2xx를 응답했을 때 SDK가 던지는 에러의 공통 베이스. `instanceof`로 좁혀 쓴다. */
export class ApiError extends Error {
  /** 실패한 요청의 HTTP 상태코드. */
  readonly status: number;
  /** 응답 바디를 파싱한 값. 서버의 에러 형식이면 `problem`이 같은 값을 타입과 함께 준다. */
  readonly body: unknown;
  /** 실패한 요청의 경로(예: `/activities/123`). */
  readonly path: string;
  /**
   * 바디가 서버의 에러 형식일 때 그 값, 아니면 `undefined`.
   *
   * 이것이 있으면 `problem.code`로 분기할 수 있다 — 상태코드만으로는 같은 400 안의 여러 사유를
   * 가릴 수 없다. `undefined`인 경우(경로 미매칭 404, 프록시의 HTML 등)를 타입이 강제로
   * 생각하게 만든다.
   */
  readonly problem?: ProblemDetail;

  constructor(status: number, path: string, body: unknown, message?: string) {
    super(message ?? `API request to ${path} failed with status ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.path = path;
    this.body = body;
    if (isProblemDetail(body)) this.problem = body;
  }

  /** 서버가 준 에러 코드(없으면 `undefined`). `problem?.code`의 줄임이다. */
  get code(): string | undefined {
    return this.problem?.code;
  }

  /** 서버 로그와 맞춰 보기 위한 추적 식별자(없으면 `undefined`). */
  get correlationId(): string | undefined {
    return this.problem?.correlationId;
  }
}

/** 400 — 요청 자체가 형식적으로 잘못됨(드묾, 대개 422가 대신 쓰임). */
export class ApiBadRequestError extends ApiError {
  constructor(path: string, body: unknown) {
    super(400, path, body);
    this.name = "ApiBadRequestError";
  }
}

/**
 * 401 — 요청자가 누구인지 확인할 수 없음(토큰이 없거나 만료·위조됐거나 세션이 끊김).
 *
 * 403과 **가르는 이유**: 401은 "다시 로그인하면 될 수 있다"이고 403은 "다시 로그인해도 안
 * 된다"다. 섞으면 클라이언트가 갱신을 무한히 시도한다.
 *
 * 인증 계층(`auth.ts`)을 켜 두면 이 에러가 **호출자에게 닿기 전에** 갱신 1회와 재시도가
 * 일어난다. 그래도 받았다면 갱신도 실패했다는 뜻이므로 재로그인으로 보내야 한다.
 *
 * 서버는 왜 실패했는지(없음·만료·위조·세션 종료)를 가려 주지 않는다 — 가려 주면 무엇을 고치면
 * 통과하는지 알려주는 것과 같다.
 */
export class ApiUnauthenticatedError extends ApiError {
  constructor(path: string, body: unknown) {
    super(401, path, body);
    this.name = "ApiUnauthenticatedError";
  }
}

/**
 * 403 — 누구인지는 확인됐지만 그 일을 할 권한이 없음(운영자 전용 경로를 사용자 역할로 호출).
 *
 * 이 에러에는 **갱신을 시도하지 않는다.** 토큰을 새로 받아도 역할은 그대로다.
 */
export class ApiForbiddenError extends ApiError {
  constructor(path: string, body: unknown) {
    super(403, path, body);
    this.name = "ApiForbiddenError";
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

/**
 * 요청이 서버에 닿기 전에, 또는 응답이 약속된 모양이 아니어서 실패함.
 *
 * 망 문제(`ApiNetworkError`)와 구분한다 — 이쪽은 **다시 보내도 같은 결과**다(설정이 틀렸거나,
 * 바디를 직렬화할 수 없거나, 2xx인데 JSON이 아니거나). 하나로 묶으면 FE가 "재시도하면 될 일"과
 * "고쳐야 할 일"을 가릴 수 없다.
 */
export class ApiRequestError extends ApiError {
  constructor(path: string, reason: string, cause?: unknown) {
    // 경로를 알 수 없는 자리(경로 파라미터를 만들다 실패한 경우)에서는 경로를 빼고 적는다 —
    // "Request to  failed"처럼 빈 칸이 남으면 읽는 사람이 무언가 잘렸다고 의심한다.
    super(0, path, null, path ? `Request to ${path} failed: ${reason}` : `Request failed: ${reason}`);
    this.name = "ApiRequestError";
    if (cause !== undefined) this.cause = cause;
  }
}

/**
 * 호출자가 취소했거나 타임아웃으로 중단됨.
 *
 * 망 실패와 섞지 않는다 — 사용자가 화면을 떠나 취소한 것을 "네트워크 오류"로 보여주면 안 된다.
 * 이 에러는 재시도하지 않는다(이미 그만두기로 한 요청이다).
 */
export class ApiAbortError extends ApiError {
  constructor(path: string, cause: unknown) {
    super(0, path, null, `Request to ${path} was aborted: ${String(cause)}`);
    this.name = "ApiAbortError";
    this.cause = cause;
  }
}

/** 상태코드 -> 타입 에러 클래스 매핑. `src/client.ts`가 non-2xx 응답마다 호출한다. */
export function errorForStatus(status: number, path: string, body: unknown): ApiError {
  switch (status) {
    case 400:
      return new ApiBadRequestError(path, body);
    case 401:
      return new ApiUnauthenticatedError(path, body);
    case 403:
      return new ApiForbiddenError(path, body);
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
