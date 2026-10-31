/**
 * 공개 진입점. `request()`(client.ts의 저수준 실행기)는 의도적으로 재노출하지 않는다 —
 * SDK 소비자는 generated/endpoints의 함수와 configure()/에러 클래스, 그리고 인증 계층
 * (`auth.ts`)만 쓰면 된다.
 *
 * `auth-state.ts`도 재노출하지 않는다 — 토큰을 직접 넣고 빼는 통로를 열어 두면 보관 위치 결정이
 * 소비자 코드로 흘러가고, 나중에 쿠키로 옮길 때 그 코드가 전부 걸림돌이 된다. 저장소를 갈아끼울
 * 필요가 있으면 `installAuth({ storage })`로 받는다.
 */

export { configure } from "./config.js";
export type { CrawlingSdkConfig } from "./config.js";
export {
  installAuth,
  uninstallAuth,
  isSignedIn,
  hasStoredSession,
  signIn,
  signOut,
  signOutEverywhere,
  restoreSession,
} from "./auth.js";
export { startSignIn } from "./auth.js";
export type { AuthProvider, InstallAuthOptions, NavigationTarget } from "./auth.js";
export type { TokenStorage } from "./auth-state.js";
export * from "./errors.js";
export * from "./generated/endpoints/index.js";
export type { components, paths } from "./generated/schema.js";
