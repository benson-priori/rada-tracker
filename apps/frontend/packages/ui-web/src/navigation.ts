export function isWorkspaceSection(section: string): boolean {
  return /^[a-z-]+$/.test(section);
}

/** Tenant identifiers are navigation context. The API independently validates membership. */
export function scopedPath(path: string, tenantId: string | null): string {
  if (!path.startsWith("/") || !isWorkspaceSection(path.slice(1))) {
    throw new Error("Invalid workspace path");
  }

  return tenantId ? `${path}?tenant=${encodeURIComponent(tenantId)}` : path;
}
