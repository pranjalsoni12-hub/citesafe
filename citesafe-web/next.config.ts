import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Which commit this web build is from (Vercel sets it); shown next to the API's in the footer to expose a skewed deploy.
  env: { NEXT_PUBLIC_BUILD_SHA: (process.env.VERCEL_GIT_COMMIT_SHA || "dev").slice(0, 7) },
};

export default nextConfig;
