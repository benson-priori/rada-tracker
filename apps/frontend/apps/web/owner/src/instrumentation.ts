export async function register() {
  if (
    process.env.NEXT_RUNTIME === "nodejs" &&
    (process.env.NODE_ENV === "production" || process.env.NEXT_PUBLIC_DATA_MODE === "live")
  ) {
    const { serverConfig } = await import("@rada/web-bff");
    serverConfig();
  }
}
