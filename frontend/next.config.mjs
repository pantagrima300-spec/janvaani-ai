// The browser talks only to this origin; /api is proxied to the FastAPI backend (no CORS, one TLS endpoint).
const BACKEND = process.env.BACKEND_URL || "http://127.0.0.1:8000";
const dev = process.env.NODE_ENV !== "production";

// Static CSP. 'unsafe-inline' for scripts is required because Next injects inline bootstrap scripts; a nonce-based CSP
// (via middleware) is stricter but forces dynamic rendering of every page. Revisit before a public launch.
const csp = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  // HSTS is only honoured over HTTPS; it is sent in production builds and ignored on plain-http localhost.
  ...(dev ? [] : [{ key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" }]),
];

/** @type {import('next').NextConfig} */
export default {
  reactStrictMode: true,
  poweredByHeader: false,
  output: "standalone", // self-contained server for the Docker image (frontend/Dockerfile)
  // Default proxy timeout is 30 s, which cuts off slow local-LLM generation (backend LLM_TIMEOUT is 120 s).
  experimental: { proxyTimeout: 180_000 },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND}/api/:path*` }];
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};
