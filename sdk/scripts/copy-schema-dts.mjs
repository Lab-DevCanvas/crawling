// tsc는 이미 .d.ts인 입력 파일(openapi-typescript가 만든 src/generated/schema.d.ts)을
// outDir로 복사하지 않는다 — .ts에서 새로 "생성"하는 게 아니라 이미 선언 파일이라 컴파일
// 대상으로 보지 않기 때문이다. 그래서 `npm run build` 후에도 dist/generated/schema.d.ts가
// 빠지고, index.ts/endpoints/*.ts가 `import type { components, paths } from "./generated/schema.js"`
// 로 참조하는 타입이 SDK 소비자 쪽에서 전부 깨지는 문제가 있었다(2026-09-08 검수에서 발견).
// tsc 실행 뒤 이 스크립트로 그 파일 하나만 그대로 복사해 채워 넣는다.
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const sdkRoot = dirname(dirname(fileURLToPath(import.meta.url)));
const src = join(sdkRoot, "src/generated/schema.d.ts");
const dest = join(sdkRoot, "dist/generated/schema.d.ts");

mkdirSync(dirname(dest), { recursive: true });
copyFileSync(src, dest);
console.log("schema.d.ts를 dist/generated/로 복사 완료");
