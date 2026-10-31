/**
 * 로그인·갱신·로그아웃을 FE가 쓰는 모양으로 묶은 계층 — **이 파일만 손으로 쓴다.**
 *
 * 역할/범위: 토큰을 언제 받고 어디에 두고 언제 버리는지를 정한다. 엔드포인트를 **부르는 일**은
 * `sdk/scripts/gen-sdk.mjs`가 만든 `auth` 그룹 함수가 하고(생성물은 git에 커밋하지 않는다),
 * 토큰을 요청에 붙이는 일은 `client.ts`가 한다. 이 파일은 그 사이의 순서만 갖는다.
 *
 * ## 왜 생성하지 않고 손으로 쓰는가
 *
 * 생성기는 openapi 문서가 말하는 것만 만든다 — 그 문서에는 "401을 받으면 갱신하고 다시
 * 보낸다", "Refresh는 저장소에 두고 Access는 메모리에 둔다" 같은 **정책**이 없다. 생성기에
 * 그것을 넣으면 openapi가 바뀔 때마다 정책이 함께 흔들린다.
 *
 * 그래서 경계가 이렇다: **엔드포인트를 부르는 코드는 생성, 언제 부를지는 손으로.**
 *
 * ## 쓰는 순서
 *
 * ```ts
 * import { installAuth, restoreSession, signIn, signOut } from "@scope/crawling-sdk";
 *
 * // 1. 앱이 뜰 때 한 번. 저장소와 "로그아웃됐다"는 알림을 정한다.
 * installAuth({ onSignedOut: () => router.push("/login") });
 *
 * // 2. 지난 로그인을 되살린다. Access는 메모리에만 있으므로 새로고침하면 반드시 필요하다.
 * await restoreSession();
 *
 * // 3. 제공자 로그인 결과를 넘긴다.
 * await signIn("google", googleIdToken);
 *
 * // 4. 이후 모든 호출은 그냥 부른다 — 토큰은 SDK가 붙이고 만료되면 알아서 갱신한다.
 * const profile = await getMyProfile();
 * ```
 *
 * ## 되살리기를 따로 두는 이유
 *
 * Access 토큰을 저장소에 두지 않기로 했으므로(유출 면적을 늘리지 않는다) 새로고침하면 메모리의
 * 토큰이 사라진다. 그 상태에서 보호된 호출을 하면 토큰 없이 나가 401을 받고, 그러면 **갱신이
 * 일어나 결과적으로는 성공한다.** 그래도 `restoreSession()`을 두는 이유는, 그 경로가 모든 첫
 * 호출에 왕복 한 번을 더 얹고 FE가 "로그인 상태인가"를 렌더 전에 알 수 없기 때문이다.
 *
 * ## 갱신은 동시에 여러 번 일어나지 않는다
 *
 * 화면 하나가 보호된 호출 다섯 개를 동시에 보내면 401이 다섯 개 온다. 각자 갱신하면 같은 일을
 * 다섯 번 하고, 마지막에 도착한 응답의 토큰만 남아 그 사이 다른 넷이 받은 토큰은 버려진다 —
 * 외부 호출 네 번이 그냥 낭비다. 그래서 갱신을 하나로 묶는다.
 *
 * 서버가 **쓰인 Refresh 토큰을 아직 폐기하지 않으므로** 지금은 그 다섯이 모두 성공한다. 그
 * 동작이 바뀌면(폐기하게 되면) 묶지 않은 쪽은 뒤의 넷이 실패해 사용자가 아무 잘못 없이
 * 로그아웃되므로, 그때를 대비해 묶어 둔다.
 */

import {
  type TokenStorage,
  accessToken,
  browserStorage,
  clearTokens,
  epoch,
  notifySignedOut,
  refreshToken,
  resetForTests,
  setRefresher,
  setSignedOutHandler,
  setAccessOnly,
  setTokens,
  setTokensIfCurrent,
  useStorage,
} from "./auth-state.js";
import { ApiUnauthenticatedError } from "./errors.js";
import {
  logIn,
  signInUrl,
  logOut,
  logOutEverywhere,
  refreshTokens,
} from "./generated/endpoints/auth.js";
import type { components } from "./generated/schema.js";

/** 경로에 쓰는 제공자 이름. 서버의 허용 값에서 생성된 타입이므로 두 벌이 되지 않는다. */
export type AuthProvider = components["schemas"]["ProviderPath"];

export interface InstallAuthOptions {
  /**
   * Refresh 토큰을 어디에 둘지. 생략하면 브라우저 저장소를 쓰고, **쓸 수 없는 환경에서는
   * 메모리로 떨어진다**(차단된 사이트 데이터, 서버 사이드 렌더링).
   */
  storage?: TokenStorage;
  /**
   * 갱신이 최종 실패해 로그인이 끝났을 때 불린다 — 재로그인 화면으로 보내는 용도다.
   *
   * 망이 끊긴 것만으로는 불리지 않는다. 그때 로그아웃시키면 잠깐의 장애가 로그인 상실로 바뀐다.
   */
  onSignedOut?: () => void;
}

/** 진행 중인 갱신. 동시에 들어온 갱신 요청은 모두 이 하나를 기다린다. */
let inFlightRefresh: Promise<string | null> | null = null;

/**
 * 인증 계층을 켠다. 앱이 뜰 때 한 번 부른다.
 *
 * 부르지 않으면 토큰도 갱신도 없다 — **로그인하지 않는 앱은 지금까지와 똑같이 동작한다.**
 */
export function installAuth(options: InstallAuthOptions = {}): void {
  useStorage(options.storage ?? browserStorage());
  setSignedOutHandler(options.onSignedOut ?? null);
  setRefresher(refreshOnce);
}

/** 인증 계층을 끈다 — 토큰을 버리고 갱신 수단을 떼어낸다. */
export function uninstallAuth(): void {
  inFlightRefresh = null;
  resetForTests();
}

/** 지금 Access 토큰을 들고 있는가. 되살리기 전에는 거짓이다. */
export function isSignedIn(): boolean {
  return accessToken() !== null;
}

/** 저장소에 지난 로그인이 남아 있는가 — 되살릴 수 있는지 렌더 전에 판단하는 용도. */
export function hasStoredSession(): boolean {
  return refreshToken() !== null;
}

/**
 * 제공자 증명으로 로그인하고 토큰을 보관한다.
 *
 * `credential`은 제공자(Google/Apple)가 브라우저에 준 ID 토큰이다. 서버가 제공자의 공개 키로
 * 직접 검증하므로 이 SDK는 그 내용을 열어 보지 않는다.
 */
export async function signIn(
  provider: AuthProvider,
  credential: string,
  clientLabel?: string
): Promise<void> {
  const tokens = await logIn(provider, {
    credential,
    client_label: clientLabel ?? null,
  });
  setTokens(tokens.access_token, tokens.refresh_token);
}

/**
 * 저장된 Refresh 토큰으로 Access 토큰을 다시 받는다. 새로고침 직후에 부른다.
 *
 * 되살릴 것이 없으면 아무것도 하지 않고 `false`를 돌려준다 — 예외를 던지지 않는 이유는, 로그인
 * 하지 않은 첫 방문이 **정상 상태**이고 그것을 예외로 다루면 모든 앱이 try/catch로 감싸게 된다.
 */
export async function restoreSession(): Promise<boolean> {
  // 저장소가 비어 있어도 **서버에 물어본다.** 서버가 브라우저를 직접 상대한 경우 증명은
  // `httpOnly` 쿠키에 있고, 그 쿠키는 스크립트가 읽을 수 없다 — 저장소만 보고 판단하면 그
  // 로그인을 "없다"고 답하게 되고, FE는 멀쩡한 세션 위에 로그아웃 화면을 그린다.
  //
  // 알리지 않는 이유: 이 함수는 "지금 세션이 있는가"를 묻는 자리다. 한 번도 로그인하지 않은
  // 방문자의 첫 화면에서 "로그아웃됐다"를 띄우면 그 알림이 거짓이 된다.
  return (await refreshWithoutNotifying()) !== null;
}

/**
 * 이 기기의 로그인을 끊는다.
 *
 * 서버 호출이 실패해도 **로컬 토큰은 반드시 버린다.** 사용자가 로그아웃을 눌렀는데 망이 끊겼다는
 * 이유로 화면이 로그인 상태로 남으면, 그 기기를 넘겨준 사람에게는 로그아웃이 되지 않은 것이다.
 * 서버 쪽 세션은 수명이 지나면 사라진다.
 */
export async function signOut(): Promise<void> {
  try {
    await logOut();
  } catch {
    // 아래에서 로컬 토큰을 버리는 것이 이 함수의 약속이다.
  } finally {
    inFlightRefresh = null;
    clearTokens();
  }
}

/** 모든 기기의 로그인을 끊는다 — 토큰이 샜다고 판단했을 때 쓰는 통로다. */
export async function signOutEverywhere(): Promise<number> {
  try {
    const result = await logOutEverywhere();
    return result.revoked_sessions;
  } finally {
    inFlightRefresh = null;
    clearTokens();
  }
}

/** 갱신을 하나로 묶는다. 이미 진행 중이면 그것을 기다린다(모듈 docstring 참고). */
/** 세션이 있는지만 확인한다 — 없다고 해서 "로그아웃됐다"고 알리지 않는다. */
function refreshWithoutNotifying(): Promise<string | null> {
  if (inFlightRefresh) return inFlightRefresh;
  inFlightRefresh = runRefresh(false).finally(() => {
    inFlightRefresh = null;
  });
  return inFlightRefresh;
}

function refreshOnce(): Promise<string | null> {
  if (inFlightRefresh) return inFlightRefresh;
  inFlightRefresh = runRefresh().finally(() => {
    // 성공이든 실패든 비운다. 비우지 않으면 한 번 실패한 결과가 이후 모든 갱신의 답이 된다.
    inFlightRefresh = null;
  });
  return inFlightRefresh;
}

async function runRefresh(notify = true): Promise<string | null> {
  // 저장소에 없으면 **쿠키에 있다고 보고 보낸다.** 서버는 쿠키를 먼저 보고 없을 때만 몸통을
  // 쓴다(src/api/auth/transport.py). 둘 다 없으면 401이고, 아래가 그것을 처리한다.
  const stored = refreshToken();
  // 시작 시점의 세대를 들고 간다 — 사이에 로그아웃이 있었으면 결과를 버린다.
  const startedAt = epoch();

  try {
    const tokens = await refreshTokens({ refresh_token: stored });
    // 저장소에 증명이 없던 호출은 **쿠키로 선 세션**이다. 그 응답에 Refresh 토큰이 함께 와도
    // 저장하지 않는다 — 머리말 참고.
    const reflected = stored
      ? setTokensIfCurrent(tokens.access_token, tokens.refresh_token, startedAt)
      : setAccessOnly(tokens.access_token, startedAt);
    if (!reflected) return null;
    return tokens.access_token;
  } catch (error) {
    if (error instanceof ApiUnauthenticatedError) {
      // 서버가 거부했다 — 만료됐거나 로그아웃됐거나 다른 기기에서 세션이 끊겼다. 되살릴 방법이
      // 없으므로 버리고 알린다.
      clearTokens();
      if (notify) notifySignedOut();
      return null;
    }
    // 망·서버 장애는 **버리지 않는다.** 잠깐의 장애로 로그인을 잃게 하면, 사용자는 다시
    // 로그인해야 하는 이유를 알 수 없다. 토큰을 남기면 다음 시도에서 되살아난다.
    return null;
  }
}


/**
 * 로그인을 시작할 자리 — 브라우저의 `location`이 이 모양이다.
 *
 * @public
 */
export interface NavigationTarget {
  /** 그 주소로 이동한다. */
  assign(url: string): void;
}

/**
 * 서버가 브라우저를 직접 상대하는 로그인을 **시작한다** — 제공자 화면으로 이동한다.
 *
 * 이 길은 호출이 아니라 이동이다. 제공자의 동의 화면을 사람이 봐야 하므로 `fetch`로는 끝낼 수
 * 없고, 그래서 이 함수는 값을 돌려주지 않는다. 돌아온 뒤 세션을 집어 오는 일은
 * {@link restoreSession}이 한다 — 서버가 심는 쿠키는 `httpOnly`라 이 코드가 읽을 수 없다.
 *
 * 주소를 만드는 일은 생성물(`signInUrl`)이 한다. 그래야 경로가 서버 명세에 묶인다.
 *
 * @param provider - 제공자 경로 이름(예: `"google"`).
 * @param target - 이동할 자리. 생략하면 브라우저의 `location`을 쓴다. 브라우저 밖(서버
 *   렌더링, 시험)에서는 반드시 넘긴다 — 안에서 전역을 집으면 그 환경에서 **불러오는 것만으로**
 *   깨지고, 이 경로를 시험할 방법도 사라진다.
 * @throws {Error} 브라우저 밖인데 `target`을 넘기지 않았을 때.
 * @example
 * ```ts
 * // 로그인 버튼
 * startSignIn("google");
 *
 * // 돌아온 화면에서
 * installAuth({ onSignedOut: () => location.assign("/login") });
 * if (await restoreSession()) {
 *   const me = await getMyAccount();
 * }
 * ```
 * @public
 */
export function startSignIn(provider: AuthProvider, target?: NavigationTarget): void {
  const destination = target ?? (typeof location === "undefined" ? undefined : location);
  if (!destination) {
    throw new Error("이동할 자리가 없다 — 브라우저 밖에서는 startSignIn에 target을 넘길 것");
  }
  destination.assign(signInUrl(provider));
}
