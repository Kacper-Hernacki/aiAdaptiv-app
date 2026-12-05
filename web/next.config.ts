import type { NextConfig } from "next";

/**
 * The Python backend (FastAPI) owns every security decision. The web app
 * proxies its routes through rewrites, so the browser sees a single origin and
 * the backend session cookie and OIDC callbacks keep working unchanged.
 *
 * Rewrites are evaluated when `next build` runs and serialized into the
 * standalone server, so API_URL must be set at build time (the Dockerfile does
 * this). Server components read API_URL at request time (see lib/server-api.ts).
 */
const apiUrl = (process.env.API_URL ?? "http://localhost:8000").replace(/\/+$/, "");

const backendPaths = [
  "/api/:path*",
  "/login",
  "/login/:path*",
  "/auth/:path*",
  "/logout",
  "/healthz",
];

const nextConfig: NextConfig = {
  output: "standalone",
  cacheComponents: true,
  partialPrefetching: true,
  poweredByHeader: false,
  experimental: {
    // Proxied requests time out after 30 s by default; a local model can take
    // longer to answer /api/ask.
    proxyTimeout: 180_000,
  },
  async rewrites() {
    return backendPaths.map((source) => ({
      source,
      destination: `${apiUrl}${source}`,
    }));
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
