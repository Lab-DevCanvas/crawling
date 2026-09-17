/**
 * 요청 실행 코어 — 재시도/에러 변환을 한 곳에 모은다.
 *
 * 재시도 정책(합의된 제약): 네트워크 실패와 5xx만 재시도한다(4xx는 재시도해도 결과가 같으므로
 * 재시도하지 않는다). 지수 백오프: 1차 실패 후 300ms, 2차 실패 후 900ms 대기, 기본 최대 2회 재시도
 * — `300 * 3 ** attempt`(attempt는 0부터 시작하는 이미 실패한 횟수)라서 300ms→900ms로 3배씩
 * 늘어난다. 밑을 3으로 잡은 이유는 흔한 2배(300/600ms)보다 서버 부하 급증 시 회복 시간을 더
 * 넉넉히 주기 위함이고, 기본 최대 2회로 제한한 이유는 무인증 공개 API 특성상 FE가 오래 기다리게
 * 하는 것보다 빨리 실패를 알려주는 쪽을 우선했기 때문이다(더 길게 기다리고 싶으면 `maxRetries` 조정).
 */

import { getConfig } from "./config.js";
import { ApiNetworkError, errorForStatus } from "./errors.js";

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export interface RequestOptions {
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  path: string;
  query?: Record<string, string | number | boolean | undefined>;
  body?: unknown;
}

function buildUrl(baseUrl: string, path: string, query?: RequestOptions["query"]): string {
  const url = new URL(path.replace(/^\//, ""), baseUrl.endsWith("/") ? baseUrl : `${baseUrl}/`);
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined) url.searchParams.set(key, String(value));
    }
  }
  return url.toString();
}

async function parseBody(response: Response): Promise<unknown> {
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
  const url = buildUrl(config.baseUrl, options.path, options.query);

  let attempt = 0;
  // eslint-disable-next-line no-constant-condition
  while (true) {
    let response: Response;
    try {
      response = await fetch(url, {
        method: options.method,
        headers: options.body !== undefined ? { "Content-Type": "application/json" } : undefined,
        body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
        ...config.fetchOptions,
      });
    } catch (cause) {
      if (attempt < maxRetries) {
        await sleep(300 * 3 ** attempt);
        attempt += 1;
        continue;
      }
      throw new ApiNetworkError(options.path, cause);
    }

    if (response.ok) {
      if (response.status === 204) return undefined as T;
      return (await parseBody(response)) as T;
    }

    if (response.status >= 500 && attempt < maxRetries) {
      await sleep(300 * 3 ** attempt);
      attempt += 1;
      continue;
    }

    const body = await parseBody(response);
    throw errorForStatus(response.status, options.path, body);
  }
}
