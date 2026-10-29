/** Tenant identifiers are navigation context. The API independently validates membership. */
export function scopedPath(path: string, tenantId: string | null): string {
  if (!/^\/[a-z-]+$/.test(path)) {
    throw new Error("Invalid workspace path");
  }

  return tenantId ? `${path}?tenant=${encodeURIComponent(tenantId)}` : path;
}
