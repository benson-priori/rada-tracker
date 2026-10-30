export async function register() {
  if (process.env.NEXT_RUNTIME !== "nodejs") {
    return;
  }
  const { mapStyleOrigin } = await import("@rada/web-bff/csp");
  mapStyleOrigin(process.env);
  if (process.env.NODE_ENV === "production" || process.env.NEXT_PUBLIC_DATA_MODE === "live") {
    const { serverConfig } = await import("@rada/web-bff");
    serverConfig();
  }
}
