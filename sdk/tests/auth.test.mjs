/**
 * 인증 계층의 동작을 고정한다 — 토큰을 붙이는 자리, 401 갱신, 그리고 **갱신이 잘못될 때**.
 *
 * 왜 필요한가: 이 계층이 틀리면 증상이 "로그인이 안 된다"가 아니라 더 나쁜 쪽으로 나타난다.
 * 동시 요청마다 갱신하면 멀쩡한 사용자가 **아무 잘못 없이 로그아웃되고**, 갱신 요청이 자기
 * 갱신 처리를 타면 외부 호출이 무한히 돌고, 망이 끊긴 것을 세션 종료로 다루면 잠깐의 장애가
 * 로그인 상실이 된다. 전부 사람이 재현하기 어렵고 로그만 보고는 원인을 찾기 어렵다.
 *
 * `fetch`를 바꿔 끼워 서버 없이 고정한다 — 붙는 헤더와 부르는 횟수가 이 계층의 계약이고, 그
 * 둘은 요청만 보면 결정적으로 판정된다.
 */
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import {
  ApiForbiddenError,
  ApiUnauthenticatedError,
  configure,
  getMyProfile,
  hasStoredSession,
  installAuth,
  isSignedIn,
  listActivities,
  logIn,
  restoreSession,
  signIn,
  signOut,
  signOutEverywhere,
  uninstallAuth,
  upsertActivity,
} from "../dist/index.js";

const BASE = "http://auth-test.invalid";

/** 이 테스트가 보는 것: 어느 경로로 몇 번 갔고 어떤 Authorization이 붙었는가. */
let calls = [];
/** 경로별 응답 공급자. 배열이면 호출 순서대로 꺼내 쓴다. */
let routes = {};
const realFetch = globalThis.fetch;

function json(status, body) {
  return new Response(body === undefined ? "" : JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function tokenPair(suffix) {
  return {
    access_token: `access-${suffix}`,
    refresh_token: `refresh-${suffix}`,
    access_expires_at: "2026-01-01T00:15:00Z",
    refresh_expires_at: "2026-01-15T00:00:00Z",
  };
}

/** 저장소를 흉내낸다 — 테스트가 그 내용을 직접 들여다볼 수 있게. */
function fakeStorage(initial = null) {
  let value = initial;
  return {
    read: () => value,
    write: (token) => {
      value = token;
    },
    clear: () => {
      value = null;
    },
    get value() {
      return value;
    },
  };
}

beforeEach(() => {
  calls = [];
  routes = {};
  configure({ baseUrl: BASE, maxRetries: 0, timeoutMs: 0 });
  globalThis.fetch = async (url, init) => {
    const path = new URL(url).pathname;
    calls.push({
      path,
      method: init.method,
      authorization: new Headers(init.headers).get("Authorization"),
      // 쿠키를 함께 보내라는 지시. 이것이 없으면 다른 출처에서 **서버가 심은 쿠키가
      // 실리지 않고** 보호된 호출이 전부 401이 된다.
      credentials: init.credentials,
    });
    const route = routes[path];
    if (route === undefined) throw new Error(`테스트가 준비하지 않은 경로: ${path}`);
    const next = Array.isArray(route) ? route.shift() : route;
    if (next === undefined) throw new Error(`${path}에 준비된 응답을 다 썼다`);
    return next();
  };
});

afterEach(() => {
  globalThis.fetch = realFetch;
  uninstallAuth();
});

function pathCount(path) {
  return calls.filter((call) => call.path === path).length;
}

// ---------------------------------------------------------------------------
// 인증을 쓰지 않는 앱
// ---------------------------------------------------------------------------
test("인증 계층을 켜지 않으면 Authorization을 붙이지 않는다", async () => {
  // 인증을 들이면서 기존 FE 호출이 깨지지 않아야 한다 — 그것이 이 계층의 첫 조건이다.
  routes["/accounts/me/profile"] = () => json(200, { profile_id: "p" });

  await getMyProfile();

  assert.equal(calls[0].authorization, null);
});

test("인증 계층을 켜지 않으면 401에 갱신을 시도하지 않는다", async () => {
  routes["/accounts/me/profile"] = () => json(401, { code: "UNAUTHENTICATED" });

  await assert.rejects(getMyProfile(), ApiUnauthenticatedError);
  assert.equal(pathCount("/auth/refresh"), 0);
});

// ---------------------------------------------------------------------------
// 로그인과 토큰 부착
// ---------------------------------------------------------------------------
test("로그인하면 이후 요청에 Access 토큰이 붙는다", async () => {
  const storage = fakeStorage();
  installAuth({ storage });
  routes["/auth/google/login"] = () => json(200, tokenPair("1"));
  routes["/accounts/me/profile"] = () => json(200, { profile_id: "p" });

  await signIn("google", "provider-id-token");
  await getMyProfile();

  assert.equal(isSignedIn(), true);
  assert.equal(calls[1].authorization, "Bearer access-1");
});

test("Refresh 토큰만 저장소에 남고 Access는 남지 않는다", async () => {
  // Access는 짧게 살고 새로 받을 수 있으므로 디스크에 남길 이유가 없다 — 남기면 유출 면적만 는다.
  const storage = fakeStorage();
  installAuth({ storage });
  routes["/auth/google/login"] = () => json(200, tokenPair("1"));

  await signIn("google", "t");

  assert.equal(storage.value, "refresh-1");
});

test("로그인 요청 자체에는 토큰을 붙이지 않는다", async () => {
  const storage = fakeStorage();
  installAuth({ storage });
  routes["/auth/google/login"] = [() => json(200, tokenPair("1")), () => json(200, tokenPair("2"))];

  await signIn("google", "t");
  await signIn("google", "t");

  assert.equal(calls[1].authorization, null);
});

test("로그인이 401로 실패하면 갱신을 시도하지 않는다", async () => {
  // 그러면 "증명이 틀렸다"가 "세션이 만료됐다"로 둔갑하고, 저장소의 멀쩡한 토큰까지 교체된다.
  installAuth({ storage: fakeStorage("refresh-old") });
  routes["/auth/google/login"] = () => json(401, { code: "UNAUTHENTICATED" });

  await assert.rejects(logIn("google", { credential: "forged" }), ApiUnauthenticatedError);
  assert.equal(pathCount("/auth/refresh"), 0);
});

// ---------------------------------------------------------------------------
// 401 → 갱신 → 재시도
// ---------------------------------------------------------------------------
test("401을 받으면 갱신하고 원래 요청을 다시 보낸다", async () => {
  installAuth({ storage: fakeStorage("refresh-old") });
  routes["/auth/refresh"] = () => json(200, tokenPair("new"));
  routes["/accounts/me/profile"] = [
    () => json(401, { code: "UNAUTHENTICATED" }),
    () => json(200, { profile_id: "p" }),
  ];

  const profile = await getMyProfile();

  assert.equal(profile.profile_id, "p");
  assert.equal(pathCount("/accounts/me/profile"), 2);
  // 재시도는 **새** 토큰으로 나가야 한다. 루프 밖에서 토큰을 한 번 읽으면 방금 버린 토큰을
  // 그대로 들고 나가 또 401을 받는다.
  assert.equal(calls.at(-1).authorization, "Bearer access-new");
});

test("갱신 요청에는 토큰을 붙이지 않는다", async () => {
  // **로그인한 상태**에서 본다. 토큰이 없는 상태로 보면 붙일 토큰 자체가 없어 자동으로
  // 통과하고, 그러면 생성기의 `withoutAuth` 표시를 지워도 이 테스트가 잡지 못한다.
  installAuth({ storage: fakeStorage() });
  routes["/auth/google/login"] = () => json(200, tokenPair("1"));
  await signIn("google", "t");
  routes["/auth/refresh"] = () => json(200, tokenPair("new"));

  await restoreSession();

  const refresh = calls.find((call) => call.path === "/auth/refresh");
  assert.ok(refresh, "갱신 요청이 나가지 않았다");
  assert.equal(refresh.authorization, null);
});

test("쓰기 요청도 401에는 다시 보낸다", async () => {
  // 401은 서버가 요청을 **거부한** 것이므로 그 일은 일어나지 않았다 — 5xx 재시도를 쓰기에서
  // 금지한 이유(같은 일을 두 번 시킬 수 있다)가 여기에는 없다.
  installAuth({ storage: fakeStorage("refresh-old") });
  routes["/auth/refresh"] = () => json(200, tokenPair("new"));
  routes["/activities"] = [() => json(401, { code: "UNAUTHENTICATED" }), () => json(200, { id: "a" })];

  await upsertActivity({ source: "linkareer", source_native_id: "1", title: "t" });

  assert.equal(pathCount("/activities"), 2);
});

test("갱신 후에도 401이면 더 갱신하지 않고 던진다", async () => {
  // 한 번으로 제한하지 않으면 만료가 아닌 401(위조·세션 종료)에서 갱신→401→갱신이 끝없이 돈다.
  installAuth({ storage: fakeStorage("refresh-old") });
  routes["/auth/refresh"] = () => json(200, tokenPair("new"));
  routes["/accounts/me/profile"] = [
    () => json(401, { code: "UNAUTHENTICATED" }),
    () => json(401, { code: "UNAUTHENTICATED" }),
  ];

  await assert.rejects(getMyProfile(), ApiUnauthenticatedError);
  assert.equal(pathCount("/auth/refresh"), 1);
  assert.equal(pathCount("/accounts/me/profile"), 2);
});

test("403에는 갱신하지 않는다", async () => {
  // 토큰을 새로 받아도 역할은 그대로다. 갱신하면 권한 없음이 세션 문제로 보인다.
  installAuth({ storage: fakeStorage("refresh-old") });
  routes["/auth/refresh"] = () => json(200, tokenPair("new"));
  routes["/accounts/me/profile"] = () => json(403, { code: "FORBIDDEN" });

  await assert.rejects(getMyProfile(), ApiForbiddenError);
  assert.equal(pathCount("/auth/refresh"), 0);
});

test("동시에 401을 받은 요청들이 갱신을 한 번만 한다", async () => {
  // 각자 갱신하면 Refresh 토큰이 여러 번 교체를 시도하고, 서버가 쓰인 토큰을 그 자리에서
  // 무효로 만들기 때문에 뒤의 것들이 실패한다 — 사용자는 아무 잘못 없이 로그아웃된다.
  installAuth({ storage: fakeStorage("refresh-old") });
  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  routes["/auth/refresh"] = async () => {
    await gate;
    return json(200, tokenPair("new"));
  };
  routes["/accounts/me/profile"] = [
    () => json(401, { code: "UNAUTHENTICATED" }),
    () => json(401, { code: "UNAUTHENTICATED" }),
    () => json(401, { code: "UNAUTHENTICATED" }),
    () => json(200, { profile_id: "a" }),
    () => json(200, { profile_id: "b" }),
    () => json(200, { profile_id: "c" }),
  ];

  const pending = [getMyProfile(), getMyProfile(), getMyProfile()];
  // 셋이 모두 401을 받고 갱신을 기다리는 상태가 되게 한 뒤 풀어 준다.
  await new Promise((resolve) => setTimeout(resolve, 10));
  release();
  await Promise.all(pending);

  assert.equal(pathCount("/auth/refresh"), 1);
  assert.equal(pathCount("/accounts/me/profile"), 6);
});

// ---------------------------------------------------------------------------
// 갱신이 실패할 때
// ---------------------------------------------------------------------------
test("갱신이 401이면 토큰을 버리고 로그아웃을 알린다", async () => {
  const storage = fakeStorage("refresh-old");
  let signedOut = 0;
  installAuth({ storage, onSignedOut: () => (signedOut += 1) });
  routes["/auth/refresh"] = () => json(401, { code: "UNAUTHENTICATED" });
  routes["/accounts/me/profile"] = () => json(401, { code: "UNAUTHENTICATED" });

  await assert.rejects(getMyProfile(), ApiUnauthenticatedError);

  assert.equal(storage.value, null);
  assert.equal(signedOut, 1);
  assert.equal(isSignedIn(), false);
});

test("망이 끊겨 갱신이 실패하면 토큰을 버리지 않는다", async () => {
  // 잠깐의 장애로 로그인을 잃게 하면 사용자는 다시 로그인해야 하는 이유를 알 수 없다.
  const storage = fakeStorage("refresh-old");
  let signedOut = 0;
  installAuth({ storage, onSignedOut: () => (signedOut += 1) });
  routes["/auth/refresh"] = () => {
    throw new TypeError("network down");
  };
  routes["/accounts/me/profile"] = () => json(401, { code: "UNAUTHENTICATED" });

  await assert.rejects(getMyProfile(), ApiUnauthenticatedError);

  assert.equal(storage.value, "refresh-old");
  assert.equal(signedOut, 0);
});

test("로그아웃 알림이 던져도 원래 에러가 그대로 전달된다", async () => {
  // FE 처리기의 실수가 SDK의 에러를 바꿔치면 원인이 사라진다.
  installAuth({
    storage: fakeStorage("refresh-old"),
    onSignedOut: () => {
      throw new Error("라우터 실수");
    },
  });
  routes["/auth/refresh"] = () => json(401, {});
  routes["/accounts/me/profile"] = () => json(401, {});

  await assert.rejects(getMyProfile(), ApiUnauthenticatedError);
});

test("갱신이 한 번 실패해도 다음 시도가 다시 간다", async () => {
  // 진행 중 표시를 비우지 않으면 한 번 실패한 결과가 이후 모든 갱신의 답이 된다.
  const storage = fakeStorage("refresh-old");
  installAuth({ storage });
  routes["/auth/refresh"] = [
    () => {
      throw new TypeError("network down");
    },
    () => json(200, tokenPair("new")),
  ];

  assert.equal(await restoreSession(), false);
  assert.equal(await restoreSession(), true);
  assert.equal(pathCount("/auth/refresh"), 2);
});

// ---------------------------------------------------------------------------
// 되살리기와 로그아웃
// ---------------------------------------------------------------------------
test("저장소가 비어 있어도 서버에 물어보고, 세션이 없으면 거짓을 돌려준다", async () => {
  // 로그인하지 않은 첫 방문은 정상 상태다 — 예외로 다루면 모든 앱이 try/catch로 감싼다.
  //
  // **묻지 않고 거짓을 돌려주지는 않는다.** 서버가 브라우저를 직접 상대한 경우 증명은
  // `httpOnly` 쿠키에 있고 그 쿠키는 스크립트가 읽을 수 없다. 저장소만 보고 판단하면 멀쩡한
  // 세션을 "없다"고 답하게 되고, FE는 그 위에 로그아웃 화면을 그린다.
  installAuth({ storage: fakeStorage(null) });
  routes["/auth/refresh"] = () => json(401, { detail: "no" });

  assert.equal(hasStoredSession(), false);
  assert.equal(await restoreSession(), false);
  assert.equal(pathCount("/auth/refresh"), 1);
});

test("쿠키로 선 세션을 되살리고, 그 Refresh 토큰은 저장하지 않는다", async () => {
  // 서버가 토큰을 `httpOnly` 쿠키로 심은 뒤 프런트로 돌려보낸 상태다. 요청에 쿠키를 싣는 일은
  // client.ts가 하므로, 여기서 보는 것은 **그 응답을 어떻게 받아 두는가**다.
  //
  // 응답 몸통에 함께 온 Refresh 토큰을 저장소에 베끼면, 스크립트가 읽을 수 없게 하려고 쿠키로
  // 옮긴 것을 스크립트가 읽을 수 있는 곳에 되돌려 놓는 셈이 된다.
  const storage = fakeStorage(null);
  installAuth({ storage });
  routes["/auth/refresh"] = () => json(200, tokenPair("from-cookie"));

  assert.equal(await restoreSession(), true);
  assert.equal(isSignedIn(), true);
  assert.equal(storage.value, null);
});

test("세션이 없을 때의 되살리기는 로그아웃됐다고 알리지 않는다", async () => {
  // 한 번도 로그인하지 않은 방문자의 첫 화면에서 그 알림을 띄우면 거짓이 된다 — 그리고 보통
  // 그 처리기는 로그인 화면으로 보내므로, 둘러보려던 사람이 로그인 화면에 갇힌다.
  let signedOut = 0;
  installAuth({ storage: fakeStorage(null), onSignedOut: () => (signedOut += 1) });
  routes["/auth/refresh"] = () => json(401, { detail: "no" });

  assert.equal(await restoreSession(), false);
  assert.equal(signedOut, 0);
});

test("저장된 Refresh 토큰으로 로그인을 되살린다", async () => {
  installAuth({ storage: fakeStorage("refresh-old") });
  routes["/auth/refresh"] = () => json(200, tokenPair("new"));

  assert.equal(hasStoredSession(), true);
  assert.equal(await restoreSession(), true);
  assert.equal(isSignedIn(), true);
});

test("로그아웃은 서버 호출이 실패해도 로컬 토큰을 버린다", async () => {
  // 사용자가 로그아웃을 눌렀는데 망이 끊겼다는 이유로 화면이 로그인 상태로 남으면, 그 기기를
  // 넘겨준 사람에게는 로그아웃이 되지 않은 것이다.
  const storage = fakeStorage("refresh-old");
  installAuth({ storage });
  routes["/auth/google/login"] = () => json(200, tokenPair("1"));
  await signIn("google", "t");
  routes["/auth/logout"] = () => {
    throw new TypeError("network down");
  };

  await signOut();

  assert.equal(storage.value, null);
  assert.equal(isSignedIn(), false);
});

test("로그아웃 요청에는 토큰을 붙인다", async () => {
  // 어느 세션을 끊을지 서버가 토큰으로 판단한다 — 붙이지 않으면 401이 되고 아무 세션도 끊기지 않는다.
  const storage = fakeStorage();
  installAuth({ storage });
  routes["/auth/google/login"] = () => json(200, tokenPair("1"));
  await signIn("google", "t");
  routes["/auth/logout"] = () => json(200, { revoked_sessions: 1 });

  await signOut();

  assert.equal(calls.at(-1).authorization, "Bearer access-1");
});

// ---------------------------------------------------------------------------
// 저장소를 쓸 수 없는 환경
// ---------------------------------------------------------------------------
test("던지는 저장소를 그대로 넘겨도 설치와 로그인이 동작한다", async () => {
  // 감싸지 않고 **그대로** 넘긴다. 테스트가 미리 감싸면 SDK의 가드가 한 번도 돌지 않고,
  // 그 가드를 전부 지워도 이 테스트가 통과한다(실제로 그 상태였다).
  //
  // `localStorage`는 읽기만 해도 던진다 — 사이트 데이터가 차단된 브라우저, 일부 시크릿 모드,
  // 서버 사이드 렌더링. 그 예외가 새면 로그인과 무관한 첫 렌더가 통째로 깨진다.
  const hostile = {
    read() {
      throw new Error("blocked");
    },
    write() {
      throw new Error("blocked");
    },
    clear() {
      throw new Error("blocked");
    },
  };

  installAuth({ storage: hostile });
  routes["/auth/google/login"] = () => json(200, tokenPair("1"));
  routes["/accounts/me/profile"] = () => json(200, { profile_id: "p" });

  await signIn("google", "t");
  await getMyProfile();

  // 저장소에 남지 않아도 이 탭에서는 갱신까지 동작해야 한다.
  assert.equal(isSignedIn(), true);
  assert.equal(hasStoredSession(), true);
  assert.equal(calls.at(-1).authorization, "Bearer access-1");
});

test("내장 저장소는 쓸 수 없는 환경에서 메모리로 떨어진다", () => {
  // `browserStorage()`가 실제로 돌아야 확인되는 자리다 — 위 테스트는 주입한 저장소를 쓴다.
  const original = globalThis.localStorage;
  globalThis.localStorage = {
    setItem() {
      throw new Error("blocked");
    },
    getItem() {
      throw new Error("blocked");
    },
    removeItem() {
      throw new Error("blocked");
    },
  };
  try {
    installAuth();
    assert.equal(hasStoredSession(), false);
    assert.equal(isSignedIn(), false);
  } finally {
    if (original === undefined) delete globalThis.localStorage;
    else globalThis.localStorage = original;
  }
});

test("인증 계층을 끄면 저장소의 Refresh 토큰도 지운다", async () => {
  // 메모리 저장소로 갈아치우기만 하면 디스크의 토큰이 남아, 다음 설치가 그것을 읽어 들여
  // 버렸다고 생각한 로그인이 되살아난다.
  const storage = fakeStorage();
  installAuth({ storage });
  routes["/auth/google/login"] = () => json(200, tokenPair("1"));
  await signIn("google", "t");
  assert.equal(storage.value, "refresh-1");

  uninstallAuth();

  assert.equal(storage.value, null);
  installAuth({ storage });
  assert.equal(hasStoredSession(), false);
});

test("로그아웃 뒤에 끝난 갱신은 토큰을 되살리지 않는다", async () => {
  // 없으면 명시적으로 로그아웃했는데 로그인 상태로 남는다.
  const storage = fakeStorage();
  installAuth({ storage });
  routes["/auth/google/login"] = () => json(200, tokenPair("1"));
  await signIn("google", "t");

  let release;
  const gate = new Promise((resolve) => {
    release = resolve;
  });
  routes["/auth/refresh"] = async () => {
    await gate;
    return json(200, tokenPair("late"));
  };
  routes["/accounts/me/profile"] = () => json(401, {});
  routes["/auth/logout"] = () => json(200, { revoked_sessions: 1 });

  const pending = getMyProfile().catch(() => null);
  await new Promise((resolve) => setTimeout(resolve, 10));
  await signOut();
  release();
  await pending;

  assert.equal(isSignedIn(), false);
  assert.equal(storage.value, null);
});


test("전체 로그아웃도 로컬 토큰을 버린다", async () => {
  // 테스트에 import조차 되어 있지 않아, 이 함수에서 토큰 폐기를 지워도 전체 스위트가 통과했다.
  // 그 상태에서는 "모든 기기에서 로그아웃"을 누른 뒤에도 이 탭이 로그인 상태로 남는다.
  const storage = fakeStorage();
  installAuth({ storage });
  routes["/auth/google/login"] = () => json(200, tokenPair("1"));
  await signIn("google", "t");
  routes["/auth/logout-all"] = () => json(200, { revoked_sessions: 3 });

  const revoked = await signOutEverywhere();

  assert.equal(revoked, 3);
  assert.equal(isSignedIn(), false);
  assert.equal(storage.value, null);
});

test("전체 로그아웃이 실패해도 로컬 토큰을 버린다", async () => {
  // 단일 로그아웃과 같은 약속이어야 한다 — 기기를 넘겨준 사람에게는 실패한 쪽이 더 위험하다.
  const storage = fakeStorage();
  installAuth({ storage });
  routes["/auth/google/login"] = () => json(200, tokenPair("1"));
  await signIn("google", "t");
  routes["/auth/logout-all"] = () => {
    throw new TypeError("network down");
  };

  await assert.rejects(signOutEverywhere());

  assert.equal(isSignedIn(), false);
  assert.equal(storage.value, null);
});


// ---------------------------------------------------------------------------
// 쿠키 전제 — 서버가 토큰을 httpOnly 쿠키로 심는다
// ---------------------------------------------------------------------------
test("모든 요청이 쿠키를 함께 보낸다", async () => {
  // 서버는 토큰을 `httpOnly` 쿠키로 심는다. 그 쿠키는 **기본 설정으로는 다른 출처로 나가지
  // 않으므로**, 이 지시가 빠지면 로그인은 성공하는데 그 뒤 모든 보호된 호출이 401이 된다.
  // 그 증상은 "로그인이 안 된다"가 아니라 "로그인했는데 아무것도 안 된다"로 나타난다.
  routes["/activities"] = () => json(200, { items: [], total: 0 });

  await listActivities();

  assert.equal(calls.at(-1).credentials, "include");
});

test("로그인 요청도 쿠키를 함께 보낸다", async () => {
  // 로그인 응답이 쿠키를 심으려면 그 요청이 자격증명을 실어야 한다 — 빠지면 브라우저가 응답의
  // `Set-Cookie`를 **버린다.**
  routes["/auth/google/login"] = () => json(200, tokenPair("one"));

  await logIn("google", { credential: "c", client_label: null });

  assert.equal(calls.at(-1).credentials, "include");
});

test("쿠키만으로 인증될 때는 헤더를 붙이지 않는다", async () => {
  // SDK는 `httpOnly` 쿠키를 읽을 수 없다. 읽은 척하고 빈 헤더를 붙이면 서버가 **모양이 틀린
  // 증명**으로 보고 401을 준다 — 쿠키로 통과했어야 하는 요청이 막힌다.
  installAuth();
  routes["/activities"] = () => json(200, { items: [], total: 0 });

  await listActivities();

  assert.equal(calls.at(-1).authorization, null);
});
