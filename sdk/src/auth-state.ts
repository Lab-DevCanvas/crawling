/**
 * 토큰이 어디에 사는가 — 그리고 그것을 아는 유일한 자리.
 *
 * 역할/범위: Access·Refresh 토큰을 보관하고, 갱신이 필요할 때 부를 함수를 **슬롯으로** 들고
 * 있다. 갱신을 어떻게 하는지는 모른다(그건 `auth.ts`가 등록한다).
 *
 * ## 왜 모듈을 따로 두는가
 *
 * `client.ts`는 요청마다 Access 토큰을 붙이고 401에 갱신을 시킨다. `auth.ts`는 갱신하려고
 * `client.ts`의 요청 실행기를 쓴다. 둘이 서로를 import하면 순환이 되고, 순환은 번들러와
 * 실행 순서에 따라 **한쪽이 undefined인 상태로 평가되는** 사고를 만든다. 상태와 슬롯만 가진
 * 이 모듈을 두면 양쪽이 이것만 보게 되어 순환이 사라진다.
 *
 * ## Access는 메모리, Refresh는 저장소
 *
 * Access는 짧게 살고 새로 받을 수 있으므로 **디스크에 남길 이유가 없다** — 남기면 유출 면적만
 * 늘어난다. Refresh는 탭을 닫았다 열어도 로그인이 유지되어야 하므로 저장소에 둔다.
 *
 * ## 길이 둘이고, 저장소를 쓰는 쪽은 하나다
 *
 * 제공자 증명을 서버에 보내 토큰을 **응답 몸통으로** 받는 길에서는 Refresh 토큰이 FE 손에
 * 들어오므로 저장소에 둔다. 서버가 브라우저를 직접 상대하고 토큰을 `httpOnly` 쿠키로 심는
 * 길에서는 그 값이 FE 코드에 보이지 않는다 — 그때는 **아무것도 저장하지 않는다.** 저장할 것이
 * 없어서가 아니라, 응답 몸통에 함께 온 그 값을 저장소에 베끼면 쿠키로 옮겨 얻은 것(스크립트가
 * 읽을 수 없다는 사실)을 그 자리에서 되돌리기 때문이다.
 *
 * 쿠키 쪽이 성립하는 조건: 두 출처가 다르면 `SameSite=None`과 `Secure`가 필요하고 `Secure`는
 * HTTPS를 요구한다. 그래서 이 API에 이름과 HTTPS가 붙기 전에는 헤더 쪽만 돈다. 요청에 쿠키를
 * 싣는 일은 `client.ts`가 이미 한다.
 *
 * ## 저장소 접근은 반드시 실패할 수 있다고 본다
 *
 * `localStorage`는 **읽기만 해도 던진다** — 사이트 데이터가 차단된 브라우저, 일부 시크릿 모드,
 * 서버 사이드 렌더링(그 객체가 아예 없다)에서 그렇다. 그 예외가 새어 나가면 로그인과 무관한
 * 첫 렌더가 통째로 깨진다. 그래서 모든 접근을 감싸고, 실패하면 **메모리로 떨어뜨린다** — 그
 * 세션에서는 로그인이 동작하고 탭을 닫으면 사라진다.
 */

/** Refresh 토큰을 어디에 둘지. 브라우저가 아닌 환경이나 다른 저장소로 갈아끼울 수 있게 둔다. */
export interface TokenStorage {
  read(): string | null;
  write(token: string): void;
  clear(): void;
}

/** 저장소를 쓸 수 없을 때 떨어지는 자리. 탭을 닫으면 사라진다. */
export function memoryStorage(): TokenStorage {
  let value: string | null = null;
  return {
    read: () => value,
    write: (token) => {
      value = token;
    },
    clear: () => {
      value = null;
    },
  };
}

/** `localStorage` 키. 다른 앱 데이터와 섞이지 않게 이름을 붙인다. */
export const REFRESH_TOKEN_KEY = "taco-infocroll.refresh-token";

/**
 * 브라우저 저장소. 쓸 수 없으면 **메모리로 떨어진다.**
 *
 * 존재 확인만으로 판단하지 않고 실제로 한 번 써 본다 — 객체는 있는데 접근하면 던지는 환경이
 * 있어서, 있는지만 보면 그 환경에서 첫 로그인 시도에 터진다.
 */
export function browserStorage(): TokenStorage {
  try {
    const probe = `${REFRESH_TOKEN_KEY}.probe`;
    localStorage.setItem(probe, "1");
    localStorage.removeItem(probe);
  } catch {
    return memoryStorage();
  }
  return {
    read: () => {
      try {
        return localStorage.getItem(REFRESH_TOKEN_KEY);
      } catch {
        return null;
      }
    },
    write: (token) => {
      try {
        localStorage.setItem(REFRESH_TOKEN_KEY, token);
      } catch {
        // 쓸 수 없으면 이 탭에서만 유지된다 — 아래 메모리 사본이 그 역할을 한다.
      }
    },
    clear: () => {
      try {
        localStorage.removeItem(REFRESH_TOKEN_KEY);
      } catch {
        // 지울 수 없어도 메모리 사본은 비워지므로 이 탭에서는 로그아웃된다.
      }
    },
  };
}

interface AuthState {
  accessToken: string | null;
  /** 저장소가 막힌 환경에서도 이 탭에서는 갱신이 되도록 들고 있는 사본. */
  refreshToken: string | null;
  storage: TokenStorage;
  /** `auth.ts`가 등록하는 갱신 수단. 등록되지 않았으면 401에 아무것도 하지 않는다. */
  refresher: (() => Promise<string | null>) | null;
  /** 갱신이 최종 실패했을 때 FE에 알리는 통로(재로그인 화면으로 보내는 용도). */
  onSignedOut: (() => void) | null;
  /** 로그아웃·토큰 폐기마다 올라가는 번호. 뒤늦게 끝난 갱신을 가려내는 데 쓴다. */
  epoch: number;
}

const state: AuthState = {
  accessToken: null,
  refreshToken: null,
  storage: memoryStorage(),
  refresher: null,
  onSignedOut: null,
  epoch: 0,
};

/**
 * 저장소 접근 한 번을 감싼다. 실패하면 `fallback`을 돌려준다.
 *
 * 내장 저장소 안에서만 감싸던 것을 여기로 올린 이유: `installAuth({ storage })`로 **직접 넘긴**
 * 저장소가 던지면 그 예외가 그대로 새어 나가 로그인과 무관한 첫 렌더가 깨진다. "모든 접근을
 * 감싼다"는 약속이 내장 저장소에만 적용되고 있었다.
 */
function guarded<T>(work: () => T, fallback: T): T {
  try {
    return work();
  } catch {
    return fallback;
  }
}

/** 저장소를 정한다. 정하는 순간 거기 있던 Refresh 토큰을 읽어 들인다. */
export function useStorage(storage: TokenStorage): void {
  state.storage = storage;
  state.refreshToken = guarded(() => storage.read(), null);
}

export function accessToken(): string | null {
  return state.accessToken;
}

export function refreshToken(): string | null {
  return state.refreshToken;
}

/**
 * Access 토큰만 들인다 — **저장소에는 아무것도 쓰지 않는다.**
 *
 * 서버가 쿠키로 세션을 심은 경우에 쓴다. 그때 갱신에 쓸 증명은 쿠키에 있고 브라우저가 알아서
 * 싣는다. 이 자리에서 Refresh 토큰을 저장소에 베끼면, 스크립트가 읽을 수 없게 하려고 쿠키로
 * 옮긴 것을 스크립트가 읽을 수 있는 곳에 되돌려 놓는 셈이 된다.
 */
export function setAccessOnly(access: string, at: number): boolean {
  if (at !== state.epoch) return false;
  state.accessToken = access;
  return true;
}

export function setTokens(access: string, refresh: string): void {
  state.accessToken = access;
  state.refreshToken = refresh;
  guarded(() => state.storage.write(refresh), undefined);
}

export function clearTokens(): void {
  state.accessToken = null;
  state.refreshToken = null;
  // 세대를 올린다 — 이미 날아간 갱신 요청이 뒤늦게 응답해도 그 토큰을 되살리지 못하게 한다.
  state.epoch += 1;
  guarded(() => state.storage.clear(), undefined);
}

/** 지금 세대. 갱신을 시작한 쪽이 이 값을 들고 있다가 반영 직전에 다시 확인한다. */
export function epoch(): number {
  return state.epoch;
}

/**
 * 그 세대의 토큰을 반영한다. 사이에 로그아웃이 있었으면 **버린다.**
 *
 * 없으면 이런 일이 생긴다: 다른 요청이 띄운 갱신이 날아간 상태에서 사용자가 로그아웃을 누르고,
 * 그 갱신이 뒤늦게 성공해 새 Refresh 토큰을 저장소에 다시 쓴다 — 명시적으로 로그아웃했는데
 * 로그인 상태로 남는다.
 */
export function setTokensIfCurrent(access: string, refresh: string, at: number): boolean {
  if (at !== state.epoch) return false;
  setTokens(access, refresh);
  return true;
}

export function setRefresher(refresher: (() => Promise<string | null>) | null): void {
  state.refresher = refresher;
}

export function refresher(): (() => Promise<string | null>) | null {
  return state.refresher;
}

export function setSignedOutHandler(handler: (() => void) | null): void {
  state.onSignedOut = handler;
}

/** 갱신이 최종 실패했음을 알린다. 처리기가 던져도 원래 실패를 가리지 않는다. */
export function notifySignedOut(): void {
  const handler = state.onSignedOut;
  if (!handler) return;
  try {
    handler();
  } catch {
    // FE 처리기의 실수가 SDK의 에러를 바꿔치지 않게 한다 — 그러면 원인이 사라진다.
  }
}

/**
 * 인증 계층을 끈 상태로 되돌린다.
 *
 * **저장소를 먼저 비운다.** 비우지 않고 메모리 저장소로 갈아치우면 디스크의 Refresh 토큰이 그대로
 * 남아, 다음 `installAuth()`가 그것을 읽어 들여 **버렸다고 생각한 로그인이 되살아난다** —
 * 공용 브라우저에서는 그 토큰이 계속 남아 있는다.
 */
export function resetForTests(): void {
  clearTokens();
  state.storage = memoryStorage();
  state.refresher = null;
  state.onSignedOut = null;
}
