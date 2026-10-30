import type { NextConfig } from "next";
if (process.env.NODE_ENV === "production" && process.env.NEXT_PUBLIC_DATA_MODE === "demo") {
  throw new Error("Demo mode cannot be deployed");
}
const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  allowedDevOrigins: ["127.0.0.1"],
  reactStrictMode: true,
  transpilePackages: [
    "@rada/alerts",
    "@rada/audit",
    "@rada/billing",
    "@rada/devices",
    "@rada/fleet",
    "@rada/identity",
    "@rada/install",
    "@rada/payments",
    "@rada/reports",
    "@rada/support",
    "@rada/telemetry",
    "@rada/tenancy",
    "@rada/trips",
    "@rada/api-client",
    "@rada/contracts",
    "@rada/access",
    "@rada/context",
    "@rada/design-tokens",
    "@rada/ui-web",
    "@rada/format",
    "@rada/demo-data",
    "@rada/web-bff",
  ],
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          ...(process.env.NODE_ENV === "production"
            ? [
                {
                  key: "Strict-Transport-Security",
                  value: "max-age=31536000",
                },
              ]
            : []),
          {
            key: "X-Content-Type-Options",
            value: "nosniff",
          },
          {
            key: "X-Frame-Options",
            value: "DENY",
          },
          {
            key: "Referrer-Policy",
            value: "strict-origin-when-cross-origin",
          },
          {
            key: "Permissions-Policy",
            value: "camera=(), microphone=(), geolocation=()",
          },
          {
            key: "Cross-Origin-Opener-Policy",
            value: "same-origin",
          },
        ],
      },
    ];
  },
};

export default config;
