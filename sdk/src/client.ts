/**
 * 요청 실행 코어 — 재시도/타임아웃/에러 변환을 한 곳에 모은다.
 *
 * ## 재시도
 *
 * **읽기 전용 요청만 재시도한다.** 네트워크 실패와 5xx에 한해, 지수 백오프로 기본 최대 2회
 * (`300 * 3 ** attempt` → 300ms, 900ms). 밑을 3으로 잡은 이유는 흔한 2배보다 서버 부하 급증 시
 * 회복 시간을 넉넉히 주기 위함이고, 2회로 제한한 이유는 FE가 오래 기다리는 것보다 빨리 실패를
 * 알려주는 쪽이 낫기 때문이다(`maxRetries`로 조정).
 *
 * 쓰기 요청(POST/PUT/PATCH/DELETE)은 재시도하지 않는다. 서버가 요청을 처리한 뒤 응답만 유실돼도
 * 재시도는 **그 일을 한 번 더 시킨다** — 작업 생성이 중복되거나, 1차가 성공했는데 2차가 받은
 * 409/404가 사용자에게 "실패"로 보고된다. 둘 다 재시도가 없을 때보다 나쁘다.
 *
 * ## 타임아웃
 *
 * 응답이 없을 때 영구히 기다리지 않도록 기본 타임아웃을 둔다. 없으면 FE의 Promise가 영원히
 * pending 상태로 남아 그 화면이 복구되지 않는다.
 *
 * ## 취소
 *
 * 호출자가 취소한 것과 망이 끊긴 것은 다른 사건이므로 섞지 않는다 — 취소는 `ApiAbortError`로
 * 던지고 재시도하지 않는다. 재시도하면 이미 취소된 요청을 백오프까지 기다리며 또 보낸다.
 *
 * ## 인증
 *
 * Access 토큰이 있으면 `Authorization` 헤더로 붙인다. 토큰이 없으면 아무것도 붙이지 않으므로
 * **로그인하지 않은 호출은 지금까지와 똑같이 동작한다** — 인증을 들이면서 기존 FE 호출이
 * 깨지지 않아야 하기 때문이다.
 *
 * 401을 받으면 **갱신을 한 번** 시도하고 원래 요청을 **한 번** 다시 보낸다. 갱신 수단이
 * 등록되지 않았거나(인증 계층을 쓰지 않는 앱) 갱신이 실패하면 401을 그대로 던진다.
 *
 * ### 401 재시도는 쓰기 요청에도 한다
 *
 * 위 재시도 규칙(읽기만)과 다른 이유: 401은 서버가 요청을 **거부한** 것이므로 그 일은 일어나지
 * 않았다. 네트워크 실패나 5xx는 "했는데 응답만 유실됐을 수 있다"라서 재시도가 같은 일을 두 번
 * 시킬 수 있지만, 401에는 그 위험이 없다.
 *
 * ### 한 번만, 그리고 갱신 자체는 재시도하지 않는다
 *
 * 두 번 이상 시도하면 만료가 아닌 401(위조·세션 종료)에서 갱신→401→갱신이 끝없이 돈다. 갱신
 * 요청 자체를 이 경로에 태우지 않는 이유도 같다 — 갱신이 401을 받으면 자기를 다시 부른다.
 */

import { accessToken, refresher } from "./auth-state.js";
import { getConfig } from "./config.js";
import { ApiAbortError, ApiNetworkError, ApiRequestError, errorForStatus } from "./errors.js";

/** 기본 요청 타임아웃(밀리초). `configure({ timeoutMs })`로 바꾸고, 0이면 끄는 뜻이다. */
export const DEFAULT_TIMEOUT_MS = 15_000;

/** 재시도해도 안전한 메서드 — 서버 상태를 바꾸지 않는 것만. */
const RETRYABLE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * 경로에 끼울 파라미터 하나를 안전한 조각으로 만든다. 코드젠된 엔드포인트 함수가 쓴다.
 *
 * 두 가지를 막는다:
 *   - **경로 탈출** — 값에 `/`나 `..`가 있으면 경로 구분자로 읽혀 다른 엔드포인트로 요청이 나간다.
 *     원본 사이트가 준 식별자를 그대로 넣는 호출에서는 실제로 그런 값이 들어올 수 있다.
 *   - **빈 값** — 빈 문자열은 조각 자체를 사라지게 해 단건 경로가 목록 경로가 된다. 서버는 404가
 *     아니라 **목록을 돌려주므로**, FE는 단건을 받은 줄 알고 쓰다가 엉뚱한 자리에서 터진다.
 *     보내기 전에 막는 쪽이 원인에서 가깝다.
 */
export function pathParam(name: string, value: string | number): string {
  const text = String(value);
  if (text === "") {
    throw new ApiRequestError("", `경로 파라미터 ${name}이 비어 있다`);
  }
  // `.`과 `..`는 **인코딩해도 그대로 남는다**(둘 다 예약되지 않은 문자다). 그래서 인코딩만으로는
  // 상위 경로 참조를 막지 못하고, 조각이 통째로 `..`이면 한 단계 위로 올라가 다른 엔드포인트로
  // 요청이 나간다. 보내기 전에 거절한다 — 서버가 404를 주는 것이 아니라 **엉뚱한 응답을 주는**
  // 쪽이라 받은 자리에서는 잘못을 알 수 없다.
  if (text === "." || text === "..") {
    throw new ApiRequestError("", `경로 파라미터 ${name}이 상위 경로 참조(${text})다`);
  }
  return encodeURIComponent(text);
}

/**
 * 이 요청에 붙일 인증 헤더. 토큰이 없거나 인증을 뺀 요청이면 아무것도 붙이지 않는다.
 *
 * 토큰이 없을 때 빈 헤더를 붙이지 않는 이유: `Authorization: Bearer `처럼 값이 빈 헤더를 보내면
 * 서버는 **모양이 틀린 증명**으로 보고 401을 주는데, 로그인하지 않은 공개 조회는 그대로 성공해야
 * 한다.
 *
 * ## 쿠키가 있는데도 헤더를 남기는 이유
 *
 * 브라우저는 토큰을 `httpOnly` 쿠키로 받고, 이 SDK는 그 값을 **읽을 수 없다**(그게 그 표시의
 * 목적이다). 그러면 이 함수는 아무것도 붙이지 않고, 인증은 쿠키로 이루어진다.
 *
 * 그런데 브라우저가 아닌 호출자(Node 스크립트, 서버 간 호출, 시험)는 쿠키 저장고를 갖지 않는다.
 * 그쪽은 응답 몸통으로 받은 토큰을 이 SDK에 넣어 두고 헤더로 보낸다 — 헤더 경로를 없애면
 * **그 호출자들이 전부 막힌다.**
 *
 * 서버는 쿠키를 **먼저** 본다. 그래서 둘이 함께 있을 때 낡은 헤더가 새 쿠키를 이기는 일이 없다.
 */
function authHeader(options: RequestOptions): Record<string, string> {
  if (options.withoutAuth) return {};
  const token = accessToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export interface RequestOptions {
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  path: string;
  query?: Record<string, string | number | boolean | readonly (string | number | boolean)[] | undefined>;
  body?: unknown;
  /**
   * 이 요청에는 토큰을 붙이지 않고 401에 갱신도 걸지 않는다.
   *
   * 갱신·로그인 요청에 쓴다. 갱신 요청이 이 경로를 타면 401을 받았을 때 자기를 다시 부르고,
   * 그 재귀는 콜스택이 아니라 네트워크에서 돈다 — 즉 무한히 외부 호출을 만든다.
   */
  withoutAuth?: boolean;
}

function buildUrl(baseUrl: string, path: string, query?: RequestOptions["query"]): string {
  let url: URL;
  try {
    url = new URL(path.replace(/^\//, ""), baseUrl.endsWith("/") ? baseUrl : `${baseUrl}/`);
  } catch (cause) {
    // 설정 실수(스킴 누락 등)도 이 SDK의 에러 종류로 던진다 — 생 TypeError가 나가면
    // `catch (e) { if (e instanceof ApiError) ... }` 형태의 처리기를 그냥 빠져나간다.
    throw new ApiRequestError(path, `baseUrl이 올바른 URL이 아니다: ${baseUrl}`, cause);
  }
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (Array.isArray(value)) {
        for (const entry of value) url.searchParams.append(key, String(entry));
      } else if (value !== undefined && value !== null) {
        url.searchParams.set(key, String(value));
      }
    }
  }
  return url.toString();
}

/** 호출자가 준 신호와 타임아웃을 하나로 묶는다. 타임아웃이 꺼져 있으면 호출자 신호만 쓴다. */
function resolveSignal(
  timeoutMs: number,
  callerSignal: AbortSignal | null | undefined
): { signal: AbortSignal | undefined; cancel: () => void } {
  if (!timeoutMs || timeoutMs <= 0) {
    return { signal: callerSignal ?? undefined, cancel: () => {} };
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(new Error(`${timeoutMs}ms 안에 응답이 없다`)), timeoutMs);
  const onCallerAbort = () => controller.abort(callerSignal?.reason);
  callerSignal?.addEventListener("abort", onCallerAbort, { once: true });
  if (callerSignal?.aborted) controller.abort(callerSignal.reason);
  return {
    signal: controller.signal,
    cancel: () => {
      clearTimeout(timer);
      callerSignal?.removeEventListener("abort", onCallerAbort);
    },
  };
}

function isAbort(cause: unknown): boolean {
  return cause instanceof Error && cause.name === "AbortError";
}

/**
 * 성공 응답의 바디를 파싱한다.
 *
 * 2xx인데 JSON이 아니면 **에러로 본다.** 프록시나 로그인 월이 200에 HTML을 끼얹는 일이 있는데,
 * 그 문자열을 응답 객체라고 돌려주면 FE가 한참 뒤 `items.map is not a function`으로 터진다 —
 * 원인에서 먼 자리에서 터지는 쪽이 디버깅이 훨씬 어렵다.
 */
async function parseSuccessBody(response: Response, path: string): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch (cause) {
    throw new ApiRequestError(
      path,
      `${response.status} 응답이 JSON이 아니다(${response.headers.get("content-type") ?? "타입 없음"})`,
      cause
    );
  }
}

/** 에러 응답의 바디는 JSON이 아니어도 그대로 넘긴다 — 프록시의 HTML 오류 문서도 단서가 된다. */
async function parseErrorBody(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

/**
 * 코드젠된 endpoints/*.ts 함수들이 공통으로 쓰는 저수준 요청 실행기.
 * 성공(2xx)이면 파싱된 바디를 그대로 반환하고, 실패면 `src/errors.ts`의 타입 에러를 던진다.
 */
export async function request<T>(options: RequestOptions): Promise<T> {
  const config = getConfig();
  const maxRetries = config.maxRetries ?? 2;
  const timeoutMs = config.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const url = buildUrl(config.baseUrl, options.path, options.query);
  const retryable = RETRYABLE_METHODS.has(options.method);

  // 직렬화는 요청 루프 **밖에서** 한다. 안에서 하면 직렬화 실패가 네트워크 실패로 오분류돼
  // 아무것도 보내지 않은 채 재시도 대기만 반복한다.
  let serializedBody: string | undefined;
  if (options.body !== undefined) {
    try {
      serializedBody = JSON.stringify(options.body);
    } catch (cause) {
      throw new ApiRequestError(options.path, "요청 바디를 JSON으로 만들 수 없다", cause);
    }
  }

  const { fetchOptions, ...rest } = config;
  void rest;

  // 401을 받고 갱신에 성공했을 때 **한 번만** 다시 보낸다. 이 깃발이 왜 필요한가: 갱신 직후에도
  // 401이 오는 경우(위조된 토큰, 서버가 세션을 끊은 경우)가 있고, 그때 또 갱신하면 갱신→401→갱신이
  // 끝없이 돈다 — 그 반복은 콜스택이 아니라 네트워크에서 돌아 외부 호출을 무한히 만든다.
  let refreshed = false;

  let attempt = 0;
  for (;;) {
    const { signal, cancel } = resolveSignal(timeoutMs, fetchOptions?.signal);
    let response: Response;
    try {
      response = await fetch(url, {
        // 호출자 옵션을 **먼저** 펼친다. 뒤에 두면 추적 헤더 하나를 넣으려다 Content-Type이
        // 사라져 모든 쓰기 요청이 원인 불명의 422로 전멸한다(method/body도 같은 이유).
        ...fetchOptions,
        method: options.method,
        headers: {
          ...(serializedBody !== undefined ? { "Content-Type": "application/json" } : {}),
          // 토큰을 **매 시도마다 다시 읽는다.** 루프 밖에서 한 번 읽으면 갱신 후 재시도가 방금
          // 버린 토큰을 그대로 들고 나가 또 401을 받는다.
          ...authHeader(options),
          // 호출자 헤더를 뒤에 둔다 — 같은 이름이면 호출자가 이긴다는 기존 약속을 지킨다.
          ...fetchOptions?.headers,
        },
        body: serializedBody,
        // 쿠키를 함께 보낸다. 서버는 토큰을 `httpOnly` 쿠키로 심으므로, 이것이 없으면
        // **다른 출처에서는 그 쿠키가 실리지 않고** 모든 보호된 호출이 401이 된다.
        //
        // `include`인 이유: 같은 출처만 보내는 기본값(`same-origin`)으로는 프런트와 API가
        // 다른 출처인 이 구성에서 쿠키가 나가지 않는다. 서버가 그 쿠키를 `SameSite=None`으로
        // 심는 것과 짝이다 — 한쪽만 바꾸면 로그인은 성공하는데 그 뒤가 전부 막힌다.
        credentials: "include",
        signal,
      });
    } catch (cause) {
      if (isAbort(cause)) throw new ApiAbortError(options.path, cause);
      if (retryable && attempt < maxRetries) {
        await sleep(300 * 3 ** attempt);
        attempt += 1;
        continue;
      }
      throw new ApiNetworkError(options.path, cause);
    } finally {
      cancel();
    }

    if (response.ok) {
      if (response.status === 204) return undefined as T;
      return (await parseSuccessBody(response, options.path)) as T;
    }

    if (response.status >= 500 && retryable && attempt < maxRetries) {
      await sleep(300 * 3 ** attempt);
      attempt += 1;
      continue;
    }

    // 401은 서버가 요청을 **거부한** 것이므로 그 일은 일어나지 않았다. 그래서 위 재시도 규칙
    // (읽기만)과 달리 쓰기 요청도 다시 보낸다 — 같은 일을 두 번 시킬 위험이 없다.
    if (response.status === 401 && !refreshed && !options.withoutAuth) {
      const refresh = refresher();
      if (refresh) {
        // 바디를 읽어 버린다. 읽지 않고 버리면 일부 런타임에서 연결이 반환되지 않는다.
        await parseErrorBody(response);
        refreshed = true;
        if (await refresh()) continue;
        // 갱신이 실패했으면 아래로 내려가 401을 그대로 던진다 — 갱신 실패를 다른 에러로 바꾸면
        // 호출자는 "무엇이 실패했는지"가 아니라 "마지막에 무엇이 터졌는지"만 보게 된다.
        throw errorForStatus(401, options.path, null);
      }
    }

    throw errorForStatus(response.status, options.path, await parseErrorBody(response));
  }
}
