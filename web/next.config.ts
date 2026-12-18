import type { NextConfig } from "next";

const apiTarget = process.env.KUBEPILOT_INTERNAL_API_URL ||
  (process.env.NODE_ENV === "development" ? "http://127.0.0.1:8000" : "http://kubepilot-api:8000");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  output: "standalone",
  async rewrites() {
    return [{
      source: "/api/:path*",
      destination: `${apiTarget}/:path*`,
    }];
  },
};

export default nextConfig;
