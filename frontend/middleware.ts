import { NextResponse, type NextRequest } from "next/server";

/**
 * For hosting on the internet. Both settings are optional and off on a local computer:
 *   APP_PASSWORD         asks for this password (any user name) before the editor opens
 *   ARCHIVISION_API_KEY  sent to the backend, which refuses requests without it
 */
const OPEN = [/^\/view\/[^/]+$/, /^\/api\/shared\/[^/]+$/, /^\/api\/assets\/furniture\/[^/]+$/, /^\/api\/health$/];

function passwordOf(header: string | null): string | null {
  if (!header?.startsWith("Basic ")) return null;
  try {
    const bytes = Uint8Array.from(atob(header.slice(6)), (c) => c.charCodeAt(0));
    const text = new TextDecoder().decode(bytes);
    return text.slice(text.indexOf(":") + 1);
  } catch {
    return null;
  }
}

export function middleware(req: NextRequest) {
  const path = req.nextUrl.pathname;
  const password = process.env.APP_PASSWORD;
  const open = (req.method === "GET" || req.method === "HEAD") && OPEN.some((p) => p.test(path));
  if (password && !open && passwordOf(req.headers.get("authorization")) !== password) {
    return new NextResponse("Password needed", {
      status: 401,
      headers: { "www-authenticate": 'Basic realm="ArchiVision", charset="UTF-8"' },
    });
  }
  const headers = new Headers(req.headers);
  headers.delete("authorization");
  headers.delete("x-archivision-key"); // never taken from a visitor
  const key = process.env.ARCHIVISION_API_KEY;
  if (key && path.startsWith("/api/")) headers.set("x-archivision-key", key);
  return NextResponse.next({ request: { headers } });
}

export const config = { matcher: ["/((?!_next/static|favicon.ico).*)"] };
