/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  images: { unoptimized: true },
  // Docker 部署用 standalone 产物（自带精简 node_modules）。
  // 仅在 next build 时生效，next dev 行为不受影响。
  output: "standalone",
};

export default nextConfig;
