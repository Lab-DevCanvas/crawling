/** 중분류 배열은 같은 쿼리 키를 반복해서 전달한다. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { configure, listActivities, searchActivities } from "../dist/index.js";

test("목록과 검색 모두 중분류를 반복 파라미터로 보낸다", async (t) => {
  configure({ baseUrl: "https://example.com", maxRetries: 0 });
  const subCategories = ["CONTEST_IDEA", "CONTEST_DESIGN"];
  const urls = [];
  t.mock.method(globalThis, "fetch", async (url) => {
    urls.push(new URL(url));
    return Response.json({ items: [] });
  });
  for (const load of [listActivities, searchActivities]) {
    await load({ mainCategory: "CONTEST", subCategories });
  }
  assert.equal(urls.length, 2);
  for (const { searchParams } of urls) {
    assert.deepEqual(searchParams.getAll("sub_categories"), subCategories);
    assert.equal(searchParams.get("main_category"), "CONTEST");
  }
});
