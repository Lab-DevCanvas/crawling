#!/usr/bin/env node
/**
 * 손으로 쓴 SDK 소스의 현재 해시를 `sdk/.sources-snapshot.json`에 기록한다.
 *
 * 배포 워크플로가 publish 직후에 부른다 — 그 시점의 소스가 "마지막으로 배포된 것"이 되고,
 * 다음 배포는 그것과 비교해 버전을 올릴지 판단한다(`semver-from-diff.mjs`).
 *
 * 워크플로에 인라인 스크립트로 넣지 않고 파일로 둔 이유: 셸 안의 따옴표가 YAML 파싱을 깨뜨렸고,
 * 그런 코드는 배포가 실제로 돌 때까지 아무도 문법을 확인하지 못한다. 파일이면 로컬에서 그냥
 * 실행해 볼 수 있다.
 */
import { writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { handWrittenSourcesHash } from "./sources-hash.mjs";

const SDK_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SNAPSHOT_PATH = path.join(SDK_ROOT, ".sources-snapshot.json");

const snapshot = {
  comment: "직전 npm 배포 시점의 손-작성 SDK 소스 해시. scripts/sources-hash.mjs가 계산한다.",
  hash: handWrittenSourcesHash(),
};

writeFileSync(SNAPSHOT_PATH, `${JSON.stringify(snapshot, null, 2)}\n`, "utf-8");
process.stdout.write(`.sources-snapshot.json 갱신: ${snapshot.hash}\n`);
