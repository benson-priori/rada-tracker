import type {
  PendingPhonesOut,
  PhoneApprovedOut,
  PhoneAutoApproval,
  PhoneAutoApprovals,
  PhoneDeclinedOut,
} from "@rada/contracts";

/** A technician who changes phone waits here until the office approves or declines the new one. */
export interface PhoneApprovals {
  /** Oldest first, at most 100 with `total` counting all. `technicians_view`. */
  pending(this: void, signal?: AbortSignal): Promise<PendingPhonesOut>;
  /** How many phones are waiting, with no names or numbers, for the menu count and alert. `technicians_view`. */
  pendingCount(this: void, signal?: AbortSignal): Promise<number>;
  /** `technicians_edit` and a fresh step-up. The technician's other phones are locked (the active one signed out),
   *  and `sms` says how the text telling them went; approving the active phone again answers `changed: false`,
   *  `sms: "not_sent"`. A disabled technician's phone answers `409 technician_disabled`. */
  approve(this: void, userId: string, deviceId: string): Promise<PhoneApprovedOut>;
  /** `technicians_edit` and a fresh step-up. Locks the waiting phone for good; their active phone is kept and nobody
   *  is texted. Declining it again answers `changed: false`. */
  decline(this: void, userId: string, deviceId: string): Promise<PhoneDeclinedOut>;
  /** Technicians whose new phones are approved on registration, soonest `until` first, at most 100.
   *  `technicians_view`. */
  autoApprovals(this: void, signal?: AbortSignal): Promise<PhoneAutoApprovals>;
  /** `technicians_edit` and a fresh step-up. Until `until`, this technician's new phones need no approval.
   *  `400 until_invalid`, `404 technician_unknown`, `409 user_disabled`. */
  autoApprove(this: void, userId: string, until: string): Promise<PhoneAutoApproval>;
  /** `technicians_edit` and a fresh step-up. Idempotent. */
  stopAutoApprove(this: void, userId: string): Promise<void>;
}
