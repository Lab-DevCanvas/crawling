#!/usr/bin/env node
/**
 * 이전에 배포된 openapi.json 스냅샷(`sdk/.openapi-snapshot.json`)과 현재 `../openapi.json`을
 * 비교해 major/minor/patch/none을 판단한다. `.github/workflows/sdk-publish.yml`이 이 결과로
 * `npm version <bump>`를 실행한다.
 *
 * 판정 규칙(보수적으로 잡는다 — 애매하면 더 큰 bump 쪽으로):
 *   major: 기존 경로/오퍼레이션 제거, 기존 스키마 필드 제거, 옵셔널이던 필드가 required로 바뀜,
 *          필드 타입/enum/배열 아이템/$ref 대상 변경, 기존 오퍼레이션에 새 required 파라미터 추가,
 *          기존 파라미터가 optional -> required로 바뀜, 기존 파라미터 제거
 *   minor: 새 경로/오퍼레이션 추가, 새 옵셔널 필드/파라미터 추가, 새 응답 상태코드 추가
 *   patch: 그 외 변경(설명 텍스트 등), 또는 **스펙은 같은데 손으로 쓴 SDK 소스가 바뀐 경우**
 *
 * 스펙이 그대로여도 손으로 쓴 소스(`sdk/src/` 중 생성물 아닌 것, `sdk/scripts/`,
 * `tsconfig.json`)가 바뀌면 patch로 배포한다 — 재시도·타임아웃·에러 변환처럼 FE 동작을
 * 바꾸는 코드가 거기 있고, 스펙만 보던 이전 규칙에서는 그 수정이 npm에 영원히 나가지 않았다.
 *
 * 표준 출력(한 단어만 stdout에 출력, CI가 그대로 캡처):
 *   "initial" — 스냅샷이 아직 없음(최초 배포) — package.json의 현재 버전 그대로 배포
 *   "skip"    — 스펙도 손으로 쓴 소스도 직전 배포와 동일함 — 배포하지 않음
 *   "major" | "minor" | "patch" — 위 규칙대로 버전을 올리고 배포
 */
import { readFileSync, existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { handWrittenSourcesHash } from "./sources-hash.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SDK_ROOT = path.resolve(__dirname, "..");
const CURRENT_PATH = path.resolve(SDK_ROOT, "..", "openapi.json");
const SNAPSHOT_PATH = path.join(SDK_ROOT, ".openapi-snapshot.json");
const SOURCES_SNAPSHOT_PATH = path.join(SDK_ROOT, ".sources-snapshot.json");

function loadJson(p) {
  return JSON.parse(readFileSync(p, "utf-8"));
}

function operationMap(spec) {
  const map = new Map();
  for (const [p, methods] of Object.entries(spec.paths ?? {})) {
    for (const [method, op] of Object.entries(methods)) {
      map.set(`${method.toUpperCase()} ${p}`, op);
    }
  }
  return map;
}

function resolveRef(schemasMap, ref) {
  if (!ref) return null;
  const name = ref.split("/").pop();
  return schemasMap?.[name] ?? null;
}

/**
 * 필드/파라미터 하나의 "모양"을 비교 가능한 값으로 정규화한다 — type/anyOf/enum/items뿐 아니라
 * `$ref`가 가리키는 스키마 자체(예: enum 값 목록)까지 재귀적으로 따라 들어가서 본다.
 *
 * 이 프로젝트의 실제 enum(RawSource 등)은 프로퍼티에 인라인되지 않고 전부 별도 top-level
 * 스키마 + `$ref`로 분리돼 있다 — `$ref` 문자열만 비교하면 참조 대상의 enum 값이 바뀌어도
 * `$ref` 경로 자체는 그대로라 감지를 못 한다(리뷰에서 실측으로 확인된 gap). `schemasMap`은
 * 이 필드가 속한 스펙(prev면 prev 스펙, cur면 cur 스펙)의 `components.schemas`를 넘겨받아
 * 그 스펙 기준으로 참조를 해석한다 — prev/cur가 서로 다른 스펙이므로 반드시 각자의 맵으로 푼다.
 */
function fieldSignature(schemasMap, schema, depth = 0) {
  if (!schema) return null;
  if (schema.$ref && depth < 6) {
    const resolved = resolveRef(schemasMap, schema.$ref);
    return JSON.stringify({ ref: schema.$ref, resolved: fieldSignature(schemasMap, resolved, depth + 1) });
  }
  return JSON.stringify({
    type: schema.type ?? null,
    anyOf: schema.anyOf ? schema.anyOf.map((s) => fieldSignature(schemasMap, s, depth + 1)) : null,
    enum: schema.enum ?? null,
    items: schema.items ? fieldSignature(schemasMap, schema.items, depth + 1) : null,
  });
}

function compareSchemas(prevSchemas, curSchemas) {
  let major = false;
  let minor = false;
  for (const [name, prevSchema] of Object.entries(prevSchemas ?? {})) {
    const curSchema = curSchemas?.[name];
    if (!curSchema) {
      major = true; // 스키마 자체가 사라짐
      continue;
    }

    // 스키마 자신의 모양(예: RawSource처럼 properties 없이 enum만 있는 스키마)도 비교한다 —
    // properties만 보면 이런 스키마의 enum 값 변경을 완전히 놓친다.
    if (fieldSignature(prevSchemas, prevSchema) !== fieldSignature(curSchemas, curSchema)) {
      major = true;
    }

    const prevProps = prevSchema.properties ?? {};
    const curProps = curSchema.properties ?? {};
    const prevRequired = new Set(prevSchema.required ?? []);
    const curRequired = new Set(curSchema.required ?? []);

    for (const field of Object.keys(prevProps)) {
      if (!(field in curProps)) {
        major = true; // 필드 제거
        continue;
      }
      if (!prevRequired.has(field) && curRequired.has(field)) {
        major = true; // optional -> required
      }
      if (fieldSignature(prevSchemas, prevProps[field]) !== fieldSignature(curSchemas, curProps[field])) {
        major = true; // 타입/enum/배열 아이템/$ref 대상 변경(참조를 따라 들어가서 비교)
      }
    }
    for (const field of Object.keys(curProps)) {
      if (!(field in prevProps)) minor = true; // 새 옵셔널/필수 필드 추가
    }
  }
  for (const name of Object.keys(curSchemas ?? {})) {
    if (!(name in (prevSchemas ?? {}))) minor = true; // 새 스키마 추가
  }
  return { major, minor };
}

/** 같은 오퍼레이션(경로+메서드)에 남아있는 파라미터 목록의 변화를 비교한다. */
function compareParameters(prevOps, curOps, prevSchemas, curSchemas) {
  let major = false;
  let minor = false;
  for (const [key, prevOp] of prevOps.entries()) {
    const curOp = curOps.get(key);
    if (!curOp) continue; // 오퍼레이션 자체 제거는 operationMap 비교 쪽에서 major 처리됨

    const prevParams = new Map((prevOp.parameters ?? []).map((p) => [`${p.in}:${p.name}`, p]));
    const curParams = new Map((curOp.parameters ?? []).map((p) => [`${p.in}:${p.name}`, p]));

    for (const [paramKey, prevParam] of prevParams.entries()) {
      const curParam = curParams.get(paramKey);
      if (!curParam) {
        major = true; // 기존 파라미터 제거 — 그 파라미터를 쓰던 호출부가 깨질 수 있음
        continue;
      }
      if (!prevParam.required && curParam.required) {
        major = true; // optional -> required
      }
      if (fieldSignature(prevSchemas, prevParam.schema) !== fieldSignature(curSchemas, curParam.schema)) {
        major = true; // 파라미터 타입/enum 변경(참조를 따라 들어가서 비교)
      }
    }
    for (const [paramKey, curParam] of curParams.entries()) {
      if (!prevParams.has(paramKey)) {
        if (curParam.required) {
          major = true; // 기존 호출부가 절대 채울 수 없는 새 필수 파라미터
        } else {
          minor = true; // 새 옵셔널 파라미터
        }
      }
    }
  }
  return { major, minor };
}

/**
 * 손으로 쓴 소스가 직전 배포 이후 바뀌었는가.
 *
 * 스냅샷 파일이 없으면 **바뀌지 않은 것으로 본다** — 없다는 사실만으로 배포를 일으키면, 그
 * 파일을 처음 들이는 순간 뜻 없는 배포가 한 번 나간다. 파일은 배포할 때 함께 갱신된다.
 */
function handWrittenSourcesChanged() {
  if (!existsSync(SOURCES_SNAPSHOT_PATH)) return false;
  return loadJson(SOURCES_SNAPSHOT_PATH).hash !== handWrittenSourcesHash();
}

function main() {
  if (!existsSync(SNAPSHOT_PATH)) {
    process.stdout.write("initial\n");
    return;
  }

  const prev = loadJson(SNAPSHOT_PATH);
  const cur = loadJson(CURRENT_PATH);

  const prevOps = operationMap(prev);
  const curOps = operationMap(cur);

  let major = false;
  let minor = false;

  for (const op of prevOps.keys()) {
    if (!curOps.has(op)) major = true; // 기존 엔드포인트 제거
  }
  for (const op of curOps.keys()) {
    if (!prevOps.has(op)) minor = true; // 새 엔드포인트 추가
  }

  const paramDiff = compareParameters(prevOps, curOps, prev.components?.schemas, cur.components?.schemas);
  major = major || paramDiff.major;
  minor = minor || paramDiff.minor;

  const schemaDiff = compareSchemas(prev.components?.schemas, cur.components?.schemas);
  major = major || schemaDiff.major;
  minor = minor || schemaDiff.minor;

  if (JSON.stringify(prev) === JSON.stringify(cur)) {
    // 스펙이 같아도 손으로 쓴 소스가 바뀌었으면 그 수정을 내보내야 한다.
    process.stdout.write(handWrittenSourcesChanged() ? "patch\n" : "skip\n");
  } else if (major) {
    process.stdout.write("major\n");
  } else if (minor) {
    process.stdout.write("minor\n");
  } else {
    process.stdout.write("patch\n");
  }
}

main();
