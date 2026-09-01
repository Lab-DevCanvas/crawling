/**
 * 공개 진입점. `request()`(client.ts의 저수준 실행기)는 의도적으로 재노출하지 않는다 —
 * SDK 소비자는 generated/endpoints의 함수와 configure()/에러 클래스만 쓰면 된다.
 */

export { configure } from "./config.js";
export type { CrawlingSdkConfig } from "./config.js";
export * from "./errors.js";
export * from "./generated/endpoints/index.js";
export type { components, paths } from "./generated/schema.js";
