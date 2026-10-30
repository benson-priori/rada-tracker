export const DEFAULT_MAP_STYLE_URL = "https://tiles.openfreemap.org/styles/liberty";

const MAP_STYLE_URL =
  /^(https:\/\/[a-z0-9.-]+|http:\/\/(localhost|127\.0\.0\.1))(:[0-9]{1,5})?(\/[A-Za-z0-9._~-]+)*$/;

/**
 * The origin the live map's style, tiles, sprites and glyphs load from, for `connect-src`.
 * Same pattern as the API's `map_style_url`; a style that spans hosts goes behind our own proxy.
 */
export function mapStyleOrigin(env: Readonly<Record<string, string | undefined>>): string {
  const value = env.RADA_MAP_STYLE_URL?.trim() || DEFAULT_MAP_STYLE_URL;
  if (value.length > 200 || !MAP_STYLE_URL.test(value)) {
    throw new Error("Invalid RADA_MAP_STYLE_URL");
  }

  return new URL(value).origin;
}

export function contentSecurityPolicy({
  nonce,
  dev,
  mapOrigin,
}: {
  nonce: string;
  dev: boolean;
  mapOrigin?: string;
}): string {
  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`,
    `style-src 'self' ${dev ? "'unsafe-inline'" : `'nonce-${nonce}'`}`,
    "img-src 'self' data: blob:",
    "font-src 'self'",
    `connect-src 'self'${mapOrigin ? ` ${mapOrigin}` : ""}${dev ? " ws:" : ""}`,
    ...(mapOrigin ? ["worker-src 'self'"] : []),
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    ...(dev ? [] : ["upgrade-insecure-requests"]),
  ].join("; ");
}
