/**
 * 버전 증가 폭 판정을 고정한다.
 *
 * 왜 이 테스트가 필요한가: 이 판정이 틀리면 **파괴적 변경이 안전한 버전으로 배포된다.** FE는
 * 버전 번호만 보고 올리므로, 잘못 내려간 판정은 그쪽 빌드를 깨뜨린다. 실제로 응답 비교가 아예
 * 빠져 있어 성공 응답 스키마를 갈아치우는 변경이 patch로 나가던 상태였다.
 *
 * `node --test`로 돈다 — 새 의존성이 없다.
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { decideBump } from "../scripts/semver-from-diff.mjs";

/** 최소한의 스펙 하나. 각 테스트가 이것을 깊은 복사해 한 곳만 바꾼다. */
function baseSpec() {
  return {
    paths: {
      "/things/{id}": {
        get: {
          parameters: [{ in: "path", name: "id", required: true, schema: { type: "string" } }],
          responses: {
            200: { content: { "application/json": { schema: { $ref: "#/components/schemas/Thing" } } } },
            404: { content: { "application/json": { schema: { type: "object" } } } },
          },
        },
      },
    },
    components: {
      schemas: {
        Thing: { type: "object", properties: { name: { type: "string" } }, required: ["name"] },
        ThingCreate: { type: "object", properties: { name: { type: "string" } }, required: ["name"] },
      },
    },
  };
}

function changed(mutate) {
  const cur = baseSpec();
  mutate(cur);
  return decideBump(baseSpec(), cur);
}

test("스펙과 소스가 그대로면 배포하지 않는다", () => {
  assert.equal(decideBump(baseSpec(), baseSpec()), "skip");
});

test("스펙이 그대로여도 손으로 쓴 소스가 바뀌면 patch로 내보낸다", () => {
  assert.equal(
    decideBump(baseSpec(), baseSpec(), { handWrittenSourcesChanged: true }),
    "patch"
  );
});

test("성공 응답의 본문 스키마가 바뀌면 major", () => {
  // 호출부의 반환 타입이 다른 것으로 바뀐다 — 가장 직접적인 파괴적 변경이다.
  const bump = changed((s) => {
    s.paths["/things/{id}"].get.responses[200].content["application/json"].schema = { type: "string" };
  });
  assert.equal(bump, "major");
});

test("기존 응답 상태코드가 사라지면 major", () => {
  // 그 상태코드로 분기하던 호출부가 깨진다.
  assert.equal(changed((s) => delete s.paths["/things/{id}"].get.responses[404]), "major");
});

test("응답의 미디어타입이 바뀌면 major", () => {
  const bump = changed((s) => {
    const response = s.paths["/things/{id}"].get.responses[200];
    response.content = { "text/plain": { schema: { type: "string" } } };
  });
  assert.equal(bump, "major");
});

test("새 응답 상태코드가 추가되면 minor", () => {
  assert.equal(
    changed((s) => {
      s.paths["/things/{id}"].get.responses[418] = { description: "teapot" };
    }),
    "minor"
  );
});

test("새 required 필드가 추가되면 major", () => {
  // 기존 호출부가 절대 채울 수 없다 — 전부 컴파일 에러가 된다.
  const bump = changed((s) => {
    s.components.schemas.ThingCreate.properties.extra = { type: "string" };
    s.components.schemas.ThingCreate.required.push("extra");
  });
  assert.equal(bump, "major");
});

test("새 옵셔널 필드가 추가되면 minor", () => {
  // 과잉 판정을 막는다 — 안전한 추가까지 major로 올리면 FE가 매번 수동 확인을 하게 된다.
  const bump = changed((s) => {
    s.components.schemas.Thing.properties.extra = { type: "string" };
  });
  assert.equal(bump, "minor");
});

test("기존 필드가 사라지면 major", () => {
  assert.equal(changed((s) => delete s.components.schemas.Thing.properties.name), "major");
});

test("옵셔널이던 필드가 required가 되면 major", () => {
  const bump = changed((s) => {
    s.components.schemas.Thing.properties.note = { type: "string" };
    const prev = baseSpec();
    prev.components.schemas.Thing.properties.note = { type: "string" };
    s.components.schemas.Thing.required.push("note");
    assert.equal(decideBump(prev, s), "major");
  });
  assert.ok(bump);
});

test("엔드포인트가 사라지면 major, 추가되면 minor", () => {
  assert.equal(changed((s) => delete s.paths["/things/{id}"]), "major");
  assert.equal(
    changed((s) => {
      s.paths["/other"] = { get: { responses: { 200: {} } } };
    }),
    "minor"
  );
});

test("새 required 쿼리 파라미터는 major, 옵셔널은 minor", () => {
  assert.equal(
    changed((s) => {
      s.paths["/things/{id}"].get.parameters.push({
        in: "query", name: "must", required: true, schema: { type: "string" },
      });
    }),
    "major"
  );
  assert.equal(
    changed((s) => {
      s.paths["/things/{id}"].get.parameters.push({
        in: "query", name: "opt", required: false, schema: { type: "string" },
      });
    }),
    "minor"
  );
});

test("참조가 가리키는 enum 값이 바뀌면 major", () => {
  // $ref 문자열만 비교하면 이것을 놓친다 — 참조를 따라 들어가야 한다.
  const prev = baseSpec();
  prev.components.schemas.Kind = { type: "string", enum: ["a", "b"] };
  prev.components.schemas.Thing.properties.kind = { $ref: "#/components/schemas/Kind" };
  const cur = JSON.parse(JSON.stringify(prev));
  cur.components.schemas.Kind.enum = ["a"];
  assert.equal(decideBump(prev, cur), "major");
});

test("설명 문구만 바뀌면 patch", () => {
  assert.equal(
    changed((s) => {
      s.paths["/things/{id}"].get.summary = "바뀐 설명";
    }),
    "patch"
  );
});
