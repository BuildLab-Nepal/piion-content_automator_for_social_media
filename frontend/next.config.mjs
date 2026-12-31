const apiOrigin = (process.env.SOCIAL_STUDIO_API_ORIGIN ?? "http://127.0.0.1:8000").replace(/\/$/, "");

export default {
  devIndicators: false,
  async rewrites() {
    return [
      { source: "/api/:path*/", destination: `${apiOrigin}/api/:path*/` },
    ];
  },
  skipTrailingSlashRedirect: true,
};
