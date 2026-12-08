import type { NextConfig } from "next";

const apiTarget = process.env.KUBEPILOT_INTERNAL_API_URL || "http://kubepilot-api:8000";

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
