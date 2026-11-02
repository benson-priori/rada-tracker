const INVITE_TOKEN = /^[A-Za-z0-9_-]{22}$/;

export function isInviteToken(value: string): boolean {
  return INVITE_TOKEN.test(value);
}

/** The invitation SMS links to `/invite#<token>`; the fragment never reaches a server, so it stays out of logs. */
export function inviteTokenFrom(hash: string): string | null {
  const token = hash.startsWith("#") ? hash.slice(1) : hash;

  return isInviteToken(token) ? token : null;
}
