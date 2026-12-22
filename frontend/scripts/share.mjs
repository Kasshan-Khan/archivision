// Serves shared 3D models to other devices in the network, and nothing else.
//
// The editor has no accounts, so it must not be reachable from outside this computer. This small
// server stands in front of it and passes on only what a visitor with a read-only link needs.
//
//   SHARE_PORT  port to listen on (3002)
//   SHARE_HOST  address to listen on (0.0.0.0, all networks)
//   APP_URL     where ArchiVision runs (looks at ports 3000 and 3001 of this computer)
import { createHash } from "node:crypto";
import http from "node:http";
import os from "node:os";

const PORT = Number(process.env.SHARE_PORT || 3002);
const HOST = process.env.SHARE_HOST || "0.0.0.0";

/** Finds the running app. */
async function findApp() {
  const places = process.env.APP_URL ? [process.env.APP_URL] : ["http://127.0.0.1:3000", "http://127.0.0.1:3001"];
  for (const place of places) {
    try {
      const res = await fetch(new URL("/api/health", place), { signal: AbortSignal.timeout(20000) });
      if (res.ok && (await res.json()).service === "archivision-backend") return new URL(place);
    } catch {
      // Nothing there, or another program
    }
  }
  console.error(`ArchiVision was not found at ${places.join(" or ")}. Start the backend and the frontend first.`);
  process.exit(1);
}
const APP = await findApp();

const ALLOWED = [
  /^\/view\/[A-Za-z0-9_-]{20,64}$/,
  /^\/api\/shared\/[A-Za-z0-9_-]{20,64}$/,
  /^\/api\/assets\/furniture\/[a-z_]+\.glb$/,
  /^\/_next\/static\/[\w./()[\]%@~-]+$/,
  /^\/favicon\.ico$/,
];

/** Addresses of this computer in its networks, without those that only virtual machines can reach. */
function addresses() {
  return Object.entries(os.networkInterfaces())
    .filter(([name]) => !/vEthernet|VirtualBox|VMware|docker|^br-|^veth/i.test(name))
    .flatMap(([, list]) => list)
    .filter((i) => i && i.family === "IPv4" && !i.internal && !i.address.startsWith("169.254."))
    .map((i) => `http://${i.address}:${PORT}`);
}

const server = http.createServer((req, res) => {
  const refuse = (code, text) => {
    res.writeHead(code, { "content-type": "text/plain; charset=utf-8" });
    res.end(text);
  };
  if (req.method !== "GET" && req.method !== "HEAD") return refuse(405, "This address only shows models.");
  let url;
  try {
    url = new URL(req.url ?? "/", "http://share");
    if (decodeURIComponent(url.pathname).includes("..")) return refuse(404, "Not found");
  } catch {
    return refuse(400, "Bad address");
  }

  // Lets the editor on this computer show the address to pass on
  if (url.pathname === "/share-status") {
    if (!["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(req.socket.remoteAddress ?? "")) return refuse(404, "Not found");
    // Only the editor may read it, not any website that happens to be open
    const origin = req.headers.origin ?? "";
    const own = /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin);
    res.writeHead(200, {
      "content-type": "application/json",
      "cache-control": "no-store",
      vary: "origin",
      ...(own ? { "access-control-allow-origin": origin } : {}),
    });
    return res.end(JSON.stringify({ addresses: addresses() }));
  }
  if (!ALLOWED.some((path) => path.test(url.pathname))) return refuse(404, "Not found");

  const pass = http.request(
    {
      hostname: APP.hostname,
      port: APP.port || 80,
      method: req.method,
      path: url.pathname + url.search,
      headers: {
        host: APP.host,
        accept: req.headers.accept ?? "*/*",
        ...(req.headers["accept-encoding"] ? { "accept-encoding": req.headers["accept-encoding"] } : {}),
        ...(req.headers["if-none-match"] ? { "if-none-match": req.headers["if-none-match"] } : {}),
      },
    },
    (up) => {
      const headers = { ...up.headers };
      delete headers["set-cookie"];
      res.writeHead(up.statusCode ?? 502, { ...headers, "x-robots-tag": "noindex", "referrer-policy": "no-referrer" });
      up.pipe(res);
    }
  );
  pass.on("error", () => (res.headersSent ? res.destroy() : refuse(502, "ArchiVision is not running on this computer.")));
  res.on("close", () => pass.destroy());
  pass.end();
});

// In development mode a page reloads again and again when it cannot reach the "file changed"
// socket. Visitors get one that stays silent; nothing is passed on to the app.
server.on("upgrade", (req, socket) => {
  const key = req.headers["sec-websocket-key"];
  if (!key || !(req.url ?? "").startsWith("/_next/webpack-hmr")) return socket.destroy();
  const accept = createHash("sha1").update(`${key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11`).digest("base64");
  socket.on("error", () => socket.destroy());
  socket.write(
    `HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`
  );
  socket.on("end", () => socket.end());
  socket.resume();
});

server.on("error", (err) => {
  console.error(err.code === "EADDRINUSE" ? `Port ${PORT} is in use. Sharing may already be running.` : err.message);
  process.exit(1);
});
server.listen(PORT, HOST, () => {
  console.log("Sharing read-only models from", APP.href);
  for (const a of addresses()) console.log(`  ${a}/view/<link>`);
  console.log("Windows may ask whether to allow access: choose private networks. Stop with Ctrl+C.");
});
