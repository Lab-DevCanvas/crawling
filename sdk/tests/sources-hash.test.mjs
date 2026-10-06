/**
 * 손으로 쓴 소스의 해시가 "무엇을 변경으로 보는가"를 고정한다.
 *
 * 이 판정이 느슨하면 FE 동작을 바꾸는 수정이 **영원히 배포되지 않는다**(실제로 재시도·타임아웃
 * 수정이 그랬고, 패키지 설치 모양 수정도 그랬다). 반대로 너무 넓으면 배포가 다음 배포를 부르는
 * 고리가 생긴다 — 버전 줄이 그 자리다.
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { handWrittenFiles } from "../scripts/sources-hash.mjs";

test("코드젠 산출물은 해시 대상이 아니다", () => {
  // 스펙에서 만들어지므로 스펙 스냅샷이 이미 본다. 넣으면 같은 변경을 두 번 세게 된다.
  assert.ok(!handWrittenFiles().some((file) => file.includes("generated")));
});

test("손으로 유지보수하는 파일이 전부 들어 있다", () => {
  const files = handWrittenFiles();
  for (const expected of [
    "src/client.ts",
    "src/config.ts",
    "src/errors.ts",
    "src/index.ts",
    "scripts/gen-sdk.mjs",
    "tsconfig.json",
  ]) {
    assert.ok(files.includes(expected), `${expected}가 해시 대상에서 빠졌다`);
  }
});

test("패키지 설치 모양을 정하는 파일이 들어 있다", () => {
  // 빠져 있던 동안 진입점 매핑·실행 의존성 수정이 배포되지 않았다.
  const files = handWrittenFiles();
  assert.ok(files.includes("package.json"));
  assert.ok(files.includes("package-lock.json"));
});

test("목록이 정렬돼 있다", () => {
  // 순서가 흔들리면 같은 내용에 다른 해시가 나와 뜻 없는 배포가 돈다.
  const files = handWrittenFiles();
  assert.deepEqual(files, [...files].sort());
});
