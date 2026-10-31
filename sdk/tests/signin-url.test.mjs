/**
 * 브라우저 로그인의 **시작 주소**를 고정한다.
 *
 * 왜 필요한가: 이 길은 호출이 아니라 이동이라, 틀린 주소를 만들어도 SDK 안에서는 아무것도
 * 실패하지 않는다 — 사용자가 눌렀을 때 404나 엉뚱한 화면으로 간다. 그리고 그 주소를 SDK가
 * 만들어 주지 않으면 부르는 쪽이 서버 주소를 또 한 벌 들게 되는데, 그 사본은 저장소의 주소
 * 일치 검사가 볼 수 없는 곳에 있다.
 */
import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import { configure, signInUrl, startSignIn } from "../dist/index.js";

const BASE = "https://api.signin-test.invalid";

afterEach(() => {
  // 설정은 모듈 전역이다 — 되돌리지 않으면 뒤의 시험이 앞의 주소를 물려받는다.
  configure({ baseUrl: BASE });
});

test("시작 주소는 설정한 서버 아래의 제공자 경로다", () => {
  configure({ baseUrl: BASE });

  assert.equal(signInUrl("google"), `${BASE}/auth/google/start`);
});

test("끝의 슬래시가 있어도 주소가 겹치지 않는다", () => {
  configure({ baseUrl: `${BASE}/` });

  assert.equal(signInUrl("google"), `${BASE}/auth/google/start`);
});

test("제공자 이름은 주소에 안전하게 들어간다", () => {
  configure({ baseUrl: BASE });

  assert.equal(signInUrl("a/b"), `${BASE}/auth/a%2Fb/start`);
});

test("로그인 시작은 넘긴 자리로 이동한다", () => {
  configure({ baseUrl: BASE });
  const visited = [];

  startSignIn("google", { assign: (url) => visited.push(url) });

  assert.deepEqual(visited, [`${BASE}/auth/google/start`]);
});

test("브라우저 밖에서 자리를 안 주면 이유를 말하고 멈춘다", () => {
  // 전역을 직접 집으면 서버 렌더링에서 **불러오는 것만으로** 깨진다. 그 대신 여기서 멈춘다.
  const hadLocation = "location" in globalThis;
  assert.equal(hadLocation, false, "이 시험은 브라우저 밖에서 도는 것을 전제한다");

  assert.throws(() => startSignIn("google"), /target/);
});
