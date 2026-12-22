// The sharing server is what keeps the editor off the network, so check what it lets through.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { after, before, test } from "node:test";

const TOKEN = "aBcDeFgHiJkLmNoPqRsTuVwXyZ012345";
const reached = [];
let app, share, port;

const listen = (server) => new Promise((done) => server.listen(0, "127.0.0.1", () => done(server.address().port)));

/** Sends the path exactly as written, which fetch() would tidy up first. */
function send(target, { method = "GET", headers = {} } = {}) {
  return new Promise((done, fail) => {
    const req = http.request({ host: "127.0.0.1", port, path: target, method, headers }, (res) => {
      let body = "";
      res.on("data", (d) => (body += d));
      res.on("end", () => done({ status: res.statusCode, headers: res.headers, body }));
    });
    req.on("error", fail);
    req.end();
  });
}

before(async () => {
  app = http.createServer((req, res) => {
    if (req.url === "/api/health") return res.end(JSON.stringify({ service: "archivision-backend" }));
    reached.push({ method: req.method, url: req.url, headers: req.headers });
    res.setHeader("set-cookie", "secret=1");
    res.end("from the app");
  });
  const appPort = await listen(app);
  const free = net.createServer();
  port = await listen(free);
  await new Promise((done) => free.close(done));
  share = spawn(process.execPath, [path.join(import.meta.dirname, "share.mjs")], {
    env: { ...process.env, APP_URL: `http://127.0.0.1:${appPort}`, SHARE_HOST: "127.0.0.1", SHARE_PORT: String(port) },
  });
  await new Promise((done, fail) => {
    share.stdout.once("data", done);
    share.once("exit", (code) => fail(new Error(`The sharing server stopped with code ${code}`)));
  });
});

after(() => {
  share?.kill();
  app?.close();
});

test("passes on what a visitor needs", async () => {
  for (const url of [
    `/view/${TOKEN}`,
    `/api/shared/${TOKEN}`,
    "/api/assets/furniture/sofa.glb?v=3",
    "/_next/static/chunks/app/view/%5Btoken%5D/page.js",
  ]) {
    const res = await send(url, { headers: { cookie: "a=b", origin: "http://192.168.1.5:3002" } });
    assert.equal(res.status, 200, url);
    assert.equal(res.headers["set-cookie"], undefined);
    const seen = reached.at(-1);
    assert.equal(seen.url, url);
    assert.equal(seen.headers.cookie, undefined);
    assert.equal(seen.headers.origin, undefined);
  }
});

test("refuses the editor, its API and tricks to reach them", async () => {
  const before = reached.length;
  for (const url of [
    "/",
    "/project/abc",
    "/api/projects",
    "/api/projects/abc/share",
    "/api/shared/short",
    `/api/shared/${TOKEN}/../../projects`,
    `/view/${TOKEN}/%2e%2e/%2e%2e/api/projects`,
    "/_next/static/../../api/projects",
    "/_next/static/%2e%2e/%2e%2e/api/projects",
    "/_next/static/..%2f..%2fapi/projects",
    "/_next/static/..\\..\\api\\projects",
    "/_next/image?url=/api/projects",
    "//127.0.0.1/api/projects",
    "http://127.0.0.1/api/projects",
  ]) {
    const res = await send(url);
    assert.ok(res.status === 404 || res.status === 400, `${url} gave ${res.status}`);
  }
  assert.equal(reached.length, before);
});

test("only reads", async () => {
  const before = reached.length;
  for (const method of ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"]) {
    assert.equal((await send(`/api/shared/${TOKEN}`, { method })).status, 405, method);
  }
  assert.equal(reached.length, before);
});

test("tells the addresses to the editor on this computer only", async () => {
  const own = await send("/share-status", { headers: { origin: "http://localhost:3001" } });
  assert.equal(own.headers["access-control-allow-origin"], "http://localhost:3001");
  assert.ok(Array.isArray(JSON.parse(own.body).addresses));
  for (const origin of ["https://example.com", "http://localhost.example.com", "http://192.168.1.5:3002"]) {
    const other = await send("/share-status", { headers: { origin } });
    assert.equal(other.headers["access-control-allow-origin"], undefined, origin);
  }
});
