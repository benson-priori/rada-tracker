import type { ListParams, Me, Page, ProfileOut, SessionsOut, UserOut } from "@rada/contracts";

export interface IdentityGateway {
  me(this: void, signal?: AbortSignal): Promise<Me>;
  profile(this: void, signal?: AbortSignal): Promise<ProfileOut>;
  sessions(this: void, signal?: AbortSignal): Promise<SessionsOut>;
  revoke(this: void, sessionId: string): Promise<void>;
  staff(this: void, params?: ListParams, signal?: AbortSignal): Promise<Page<UserOut>>;
  technicians(this: void, params?: ListParams, signal?: AbortSignal): Promise<Page<UserOut>>;
}
