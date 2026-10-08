#!/usr/bin/env node
/**
 * 손으로 쓴 SDK 파일들의 내용 해시를 구한다.
 *
 * 왜 필요한가: 배포 여부와 버전은 `openapi.json`의 차이로만 판단해 왔다. 그래서 **스펙이
 * 그대로인 채 손으로 쓴 클라이언트를 고치면 `skip`이 나와 그 수정이 npm에 영원히 나가지
 * 않았다** — 재시도·타임아웃·에러 변환처럼 FE에 직접 영향을 주는 코드가 전부 그쪽에 있다.
 * 그 변경도 배포를 일으켜야 하므로, 스펙 스냅샷과 같은 방식으로 소스 스냅샷을 둔다.
 *
 * 해시 대상에서 빼는 것과 그 이유:
 *   - `src/generated/`  — 스펙에서 만들어지므로 스펙 스냅샷이 이미 본다.
 *   - `README.md`       — 코드젠 산출물이다.
 *
 * `package.json`과 잠금 파일은 **버전 줄만 빼고** 본다. 통째로 빼 두었더니 "패키지가 설치되는
 * 모양" 자체의 수정이 영원히 배포되지 않았다 — 진입점(`exports`/`main`/`types`) 매핑, 실행
 * 의존성 추가, `files`에서 빠진 파일 추가가 모두 그랬다. 통째로 넣으면 배포가 올린 버전 때문에
 * 다음 배포가 또 일어나는 고리가 생기므로, 그 한 줄만 지우고 해시한다.
 *
 * 줄바꿈은 LF로 맞춰 해시한다 — Windows 작업본은 CRLF가 될 수 있는데, 그걸 내용 변경으로 보면
 * 사람이 아무것도 고치지 않았는데 배포가 돈다.
 */
import { createHash } from "node:crypto";
import { readFileSync, readdirSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SDK_ROOT = path.resolve(__dirname, "..");

/** 해시에 넣는 뿌리들. 각 항목은 sdk/ 기준 상대 경로다. */
const ROOTS = ["src", "scripts", "tests", "tsconfig.json", "package.json", "package-lock.json"];

/** 해시할 때 지우는 키. 배포가 스스로 올리는 값이라 남기면 배포가 다음 배포를 부른다. */
const VERSION_KEYS = ["version"];

/** package.json / 잠금 파일에서 버전 값을 걷어낸 뒤 비교 가능한 문자열로 만든다. */
function withoutVersion(text) {
  const parsed = JSON.parse(text);
  for (const key of VERSION_KEYS) {
    delete parsed[key];
  }
  // 잠금 파일은 자기 패키지를 `packages[""]`에도 적는다 — 그쪽 버전도 같이 지운다.
  if (parsed.packages && parsed.packages[""]) {
    for (const key of VERSION_KEYS) {
      delete parsed.packages[""][key];
    }
  }
  return JSON.stringify(parsed);
}
const EXCLUDED_DIRS = new Set(["generated", "node_modules", "dist"]);

function walk(relative) {
  const absolute = path.join(SDK_ROOT, relative);
  const stat = statSync(absolute);
  if (stat.isFile()) return [relative];
  return readdirSync(absolute)
    .filter((name) => !EXCLUDED_DIRS.has(name))
    .flatMap((name) => walk(path.posix.join(relative, name)));
}

/** 손으로 쓴 파일 목록(sdk/ 기준 상대 경로, 정렬됨). */
export function handWrittenFiles() {
  return ROOTS.flatMap(walk).sort();
}

/** 그 파일들의 내용 해시. 경로도 함께 넣어 파일 이름만 바뀐 경우도 변경으로 본다. */
export function handWrittenSourcesHash() {
  const hash = createHash("sha256");
  for (const file of handWrittenFiles()) {
    const raw = readFileSync(path.join(SDK_ROOT, file), "utf-8").replace(/\r\n/g, "\n");
    const isPackageFile = file.endsWith("package.json") || file.endsWith("package-lock.json");
    const content = isPackageFile ? withoutVersion(raw) : raw;
    hash.update(file);
    hash.update("\0");
    hash.update(content);
    hash.update("\0");
  }
  return hash.digest("hex");
}

if (process.argv[1] && path.resolve(process.argv[1]) === path.resolve(fileURLToPath(import.meta.url))) {
  process.stdout.write(`${handWrittenSourcesHash()}\n`);
}
