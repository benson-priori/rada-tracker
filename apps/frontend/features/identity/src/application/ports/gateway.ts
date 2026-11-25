import type {
  ListParams,
  Me,
  OtpSentOut,
  Page,
  PhoneChangeOut,
  ProfileOut,
  SessionsOut,
  StepUpOut,
  UserOut,
} from "@rada/contracts";

export interface IdentityGateway {
  me(this: void, signal?: AbortSignal): Promise<Me>;
  profile(this: void, signal?: AbortSignal): Promise<ProfileOut>;
  /** Behind a fresh step-up. The 202 never says whether a code went out, so always ask for one. */
  phoneChange(this: void, phone: string): Promise<PhoneChangeOut>;
  phoneVerify(this: void, code: string): Promise<ProfileOut>;
  sessions(this: void, signal?: AbortSignal): Promise<SessionsOut>;
  revoke(this: void, sessionId: string): Promise<void>;
  stepUpSend(this: void): Promise<OtpSentOut>;
  stepUp(this: void, method: "totp" | "sms_code", code: string): Promise<StepUpOut>;
  staff(this: void, params?: ListParams, signal?: AbortSignal): Promise<Page<UserOut>>;
  technicians(this: void, params?: ListParams, signal?: AbortSignal): Promise<Page<UserOut>>;
  owners(this: void, params?: ListParams, signal?: AbortSignal): Promise<Page<UserOut>>;
  user(this: void, userId: string, signal?: AbortSignal): Promise<UserOut>;
}
