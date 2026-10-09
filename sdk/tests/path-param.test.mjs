/**
 * 경로 파라미터 방어를 고정한다.
 *
 * 왜 필요한가: 이 조각이 경로를 탈출하면 **서버가 404를 주는 게 아니라 다른 엔드포인트의 응답을
 * 준다.** 받은 자리에서는 잘못을 알 수 없고, FE는 엉뚱한 데이터를 한참 쓰다가 먼 자리에서
 * 터진다. 인코딩만으로는 막히지 않는 경우가 있어(`..`는 인코딩해도 그대로다) 테스트로 고정한다.
 */
import assert from "node:assert/strict";
import { test } from "node:test";

import { pathParam } from "../dist/client.js";

test("상위 경로 참조는 거절한다", () => {
  // 인코딩해도 그대로 남는 문자들이라 인코딩만으로는 막히지 않는다.
  for (const value of ["..", "."]) {
    assert.throws(() => pathParam("activity_id", value), /상위 경로 참조/);
  }
});

test("빈 값은 거절한다", () => {
  // 빈 조각은 단건 경로를 목록 경로로 만든다 — 서버가 404가 아니라 목록을 돌려준다.
  assert.throws(() => pathParam("activity_id", ""), /비어 있다/);
});

test("슬래시와 공백은 인코딩해 경로 안에 묶어 둔다", () => {
  assert.equal(pathParam("id", "a/b c"), "a%2Fb%20c");
  assert.equal(pathParam("id", "../metrics"), "..%2Fmetrics");
});

test("평범한 식별자는 그대로 통과한다", () => {
  // 과잉 차단을 막는다 — 멀쩡한 값이 막히면 그 엔드포인트를 아예 쓸 수 없다.
  assert.equal(pathParam("id", "normal-id"), "normal-id");
  assert.equal(pathParam("id", "2015122300020871"), "2015122300020871");
  assert.equal(pathParam("id", 12345), "12345");
});

test("점이 섞인 평범한 값은 막지 않는다", () => {
  // 조각이 통째로 `.`/`..`일 때만 위험하다.
  assert.equal(pathParam("id", "v1.2"), "v1.2");
  assert.equal(pathParam("id", "a..b"), "a..b");
});
