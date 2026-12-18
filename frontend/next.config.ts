import type { NextConfig } from "next";
import { MAX_FILE_SIZE_BYTES } from "./constants/config";

const nextConfig: NextConfig = {
  output: "standalone",
  experimental: {
    agentFeedback: true,
    serverActions: {
      // SSSOM uploads go through a server action to the API.
      bodySizeLimit: MAX_FILE_SIZE_BYTES,
    },
  },
  cacheComponents: true,
  partialPrefetching: true,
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
