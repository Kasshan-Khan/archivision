import type { NextConfig } from "next";
import { PHASE_DEVELOPMENT_SERVER } from "next/constants";

export default function nextConfig(phase: string): NextConfig {
  if (process.env.VERCEL && !process.env.BACKEND_INTERNAL_URL) {
    throw new Error("Set BACKEND_INTERNAL_URL to the address of the backend, for example https://archivision-api.onrender.com");
  }
  return {
    // `next dev` and `next build` must not share an output folder: running a build
    // while the dev server is up overwrites `.next/server/vendor-chunks/*` and the
    // dev server then fails with "Cannot find module './vendor-chunks/…'".
    distDir: phase === PHASE_DEVELOPMENT_SERVER ? ".next-dev" : ".next",
    // The folder above also has a lockfile; without this Next.js guesses the wrong root
    outputFileTracingRoot: process.cwd(),
    // Plans pass through middleware.ts on their way to the backend
    experimental: { middlewareClientMaxBodySize: "100mb" },
    images: {
      unoptimized: true,
    },
    async rewrites() {
      const backend = (process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");
      return [
        {
          source: "/api/:path*",
          destination: `${backend}/api/:path*`,
        },
      ];
    },
  };
}
