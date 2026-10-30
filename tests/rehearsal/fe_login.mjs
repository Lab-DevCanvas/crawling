/**
 * Drive the real server through the built SDK, the way a front end would.
 *
 * Run it through `tests/rehearsal/rehearse_fe_login.py` -- that script boots the server and
 * passes the addresses in. Running this file alone has nothing to talk to.
 *
 * ## Why a cookie jar lives here
 *
 * The server plants tokens as `httpOnly` cookies, and a browser stores and resends them on its
 * own. Node's `fetch` does not: it ignores `credentials` and keeps no jar. Without one, the path
 * where the server owns the browser dance cannot be walked at all -- every call after the
 * callback would arrive with no token and the rehearsal would report a failure that no browser
 * would ever see.
 *
 * So this file does what the browser does, and nothing more: it stores what the server sets and
 * sends it back to the same origin. It does NOT model `SameSite` or `Secure`. Those decide
 * whether a real browser would send the cookie at all, and that question is pinned by the
 * automated checks instead -- a jar written here could only agree with itself.
 *
 * Output stays ASCII on purpose: this runs on a console whose code page is not UTF-8.
 */

const [baseUrl, frontOrigin, credential, expectedEmail] = process.argv.slice(2);
if (!baseUrl) {
  console.error("usage: node fe_login.mjs <baseUrl> <frontOrigin> <credential> <email>");
  process.exit(2);
}

const sdk = await import("../../sdk/dist/index.js");

// --------------------------------------------------------------------------
// the browser's half: a jar, and the Origin header a browser would attach
// --------------------------------------------------------------------------
const jar = new Map();
const realFetch = globalThis.fetch;

function rememberCookies(response) {
  const headers = response.headers.getSetCookie?.() ?? [];
  for (const line of headers) {
    const [pair] = line.split(";");
    const index = pair.indexOf("=");
    if (index < 0) continue;
    const name = pair.slice(0, index).trim();
    // An empty value comes back quoted (`name=""`), because that is how the standard cookie
    // writer emits one. Reading it raw makes a deletion look like a value two characters long,
    // and then the jar keeps a cookie the server just told it to drop.
    const value = pair.slice(index + 1).trim().replace(/^"(.*)"$/, "$1");
    // A server deletes a cookie by sending it back empty with an expiry already past.
    if (value === "" || /max-age=0|expires=thu, 01 jan 1970/i.test(line)) jar.delete(name);
    else jar.set(name, value);
  }
}

function cookieHeader() {
  if (jar.size === 0) return undefined;
  return [...jar].map(([name, value]) => `${name}=${value}`).join("; ");
}

globalThis.fetch = async (input, init = {}) => {
  const headers = new Headers(init.headers ?? {});
  const cookie = cookieHeader();
  if (cookie) headers.set("Cookie", cookie);
  // A browser attaches these itself and page code cannot forge them. The server reads them to
  // decide whether a write started on another site, so leaving them off would quietly exercise
  // the "not a browser" path instead of the one a front end actually takes.
  if ((init.method ?? "GET").toUpperCase() !== "GET") {
    headers.set("Origin", frontOrigin);
    headers.set("Sec-Fetch-Site", "cross-site");
  }
  const response = await realFetch(input, { ...init, headers });
  rememberCookies(response);
  return response;
};

// --------------------------------------------------------------------------
// the rehearsal
// --------------------------------------------------------------------------
const results = [];

async function step(name, work) {
  try {
    await work();
    results.push([name, "ok", ""]);
  } catch (error) {
    results.push([name, "FAILED", String(error?.message ?? error)]);
  }
}

function must(condition, message) {
  if (!condition) throw new Error(message);
}

sdk.configure({ baseUrl });

await step("server hands the browser off to the provider", async () => {
  const response = await realFetch(`${baseUrl}/auth/google/start`, { redirect: "manual" });
  must(response.status === 307 || response.status === 302, `status ${response.status}`);
  rememberCookies(response);
  const location = response.headers.get("location") ?? "";
  must(location.startsWith("https://accounts.google.com/"), `location ${location}`);
  const sent = new URL(location);
  must(sent.searchParams.get("response_type") === "code", "response_type is not code");
  must((sent.searchParams.get("scope") ?? "").includes("openid"), "scope lacks openid");
  must(Boolean(sent.searchParams.get("state")), "no state was sent");
  must(jar.has("taco_oauth_state"), "no state cookie was planted");
  globalThis.__state = sent.searchParams.get("state");
});

await step("callback plants the session and sends the browser home", async () => {
  const url = `${baseUrl}/auth/google/callback?code=rehearsal-code&state=${globalThis.__state}`;
  const response = await realFetch(url, {
    redirect: "manual",
    headers: { Cookie: cookieHeader() ?? "" },
  });
  rememberCookies(response);
  must(response.status === 307 || response.status === 302, `status ${response.status}`);
  must((response.headers.get("location") ?? "").startsWith(frontOrigin), "went somewhere else");
  must(jar.has("taco_access"), "no access cookie");
  must(jar.has("taco_refresh"), "no refresh cookie");
  must(!jar.has("taco_oauth_state"), "the state cookie was left behind");
});

await step("SDK recognises the session the server planted", async () => {
  sdk.installAuth();
  must((await sdk.restoreSession()) === true, "restoreSession said there is no session");
  must(sdk.isSignedIn() === true, "isSignedIn said no");
});

await step("a protected read works through the SDK", async () => {
  const profile = await sdk.getMyProfile();
  must(profile !== undefined, "no profile came back");
});

await step("a write from the allowed front is not refused", async () => {
  // Every write a front end makes carries `Sec-Fetch-Site: cross-site`, because the front end
  // lives at another address. If that alone were refused, login would break with a 403.
  await sdk.signOut();
  must(sdk.isSignedIn() === false, "still signed in after signing out");
});

await step("the other path works too: provider credential in, tokens out", async () => {
  jar.clear();
  sdk.uninstallAuth();
  sdk.installAuth();
  await sdk.signIn("google", credential);
  must(sdk.isSignedIn() === true, "not signed in");
  const profile = await sdk.getMyProfile();
  must(profile !== undefined, "no profile came back");
});

await step("the signed-in account is the one the provider named", async () => {
  const me = await sdk.getMyAccount();
  must(me?.email === expectedEmail, `email is ${me?.email}`);
});

// --------------------------------------------------------------------------
// report
// --------------------------------------------------------------------------
const width = Math.max(...results.map(([name]) => name.length));
console.log("");
for (const [name, verdict, detail] of results) {
  console.log(`  ${name.padEnd(width)}  ${verdict}${detail ? `  ${detail}` : ""}`);
}
const failed = results.filter(([, verdict]) => verdict !== "ok").length;
console.log("");
console.log(`  ${results.length - failed}/${results.length} passed`);
process.exit(failed === 0 ? 0 : 1);
