import { OTP_RESEND_COOLDOWN_SECONDS, resendSecondsRemaining, waitText } from "@rada/api-client";

export const PIN_LENGTH = 4;
export const CODE_LENGTH = 6;
export const RESEND_GAP_SECONDS = OTP_RESEND_COOLDOWN_SECONDS;
export const CODE_LIFETIME_MINUTES = 10;

/** The email code as the field should hold it: a typed, pasted or auto-filled code keeps its first six digits. */
export function codeFromInput(text: string): string {
  return text.replace(/\D/g, "").slice(0, CODE_LENGTH);
}

export function isCompleteCode(code: string): boolean {
  return new RegExp(`^\\d{${CODE_LENGTH}}$`).test(code);
}

/** One keypad press on a PIN being entered: a digit adds while there is room, "delete" removes the last one. */
export function pressPinKey(pin: string, key: string): string {
  if (key === "delete") {
    return pin.slice(0, -1);
  }

  return /^\d$/.test(key) && pin.length < PIN_LENGTH ? pin + key : pin;
}

export type NewPinProblem = "incomplete" | "easy" | "mismatch";

/** Why a new PIN entered twice cannot be used, or null when it can. `isEasy` is the shared rule from contracts. */
export function newPinProblem(
  first: string,
  second: string,
  isEasy: (pin: string) => boolean,
): NewPinProblem | null {
  if (first.length !== PIN_LENGTH) {
    return "incomplete";
  }
  if (isEasy(first)) {
    return "easy";
  }

  return second === first ? null : "mismatch";
}

export const NEW_PIN_PROBLEMS: Record<NewPinProblem, string> = {
  incomplete: "Enter four digits.",
  easy: "Pick a PIN that is harder to guess. Avoid repeats like 0000, runs like 1234 and years.",
  mismatch: "The two PINs do not match. Enter the new PIN again.",
};

/** Holds the next code back for `seconds` from `from`, in server time. `refusal` is the error that set the hold, when
 *  the server refused a code. */
export interface ResendHold {
  from: number;
  seconds: number;
  refusal: unknown;
}

export function holdAfterSend(now: number): ResendHold {
  return { from: now, seconds: RESEND_GAP_SECONDS, refusal: null };
}

/** The server's own wait when it names one; otherwise the hold already running stays. */
export function holdAfterRefusal(
  held: ResendHold | null,
  refusal: unknown,
  retryAfterSeconds: number | null,
  now: number,
): ResendHold | null {
  return retryAfterSeconds ? { from: now, seconds: retryAfterSeconds, refusal } : held;
}

/** Whole seconds until a new code may be sent. Never more than the hold's own length, whatever the clock does. */
export function resendSecondsLeft(hold: ResendHold | null, now: number): number {
  return hold === null
    ? 0
    : Math.min(resendSecondsRemaining(hold.from + hold.seconds * 1000, now), hold.seconds);
}

export const CODES_HELD = "Too many codes requested. Send another when the timer ends.";

/** What to show beside the resend timer. A refused code leaves the wait to the timer, so the two never disagree, and
 *  the message goes when the timer ends. */
export function codeProblem(error: unknown, hold: ResendHold | null, secondsLeft: number): unknown {
  if (!error || error !== hold?.refusal) {
    return error;
  }

  return secondsLeft > 0 ? CODES_HELD : null;
}

const SIGN_IN_ERRORS: Readonly<Record<string, string>> = {
  invalid_pin: "That PIN is not right. Try again.",
  pin_locked: "Too many wrong PINs. Sign-in is paused for a while.",
  pin_not_set: "Your account has no PIN yet. Tap Forgot PIN? to set one with a code sent by email.",
  invalid_code: "That code is not right or has expired. Check your email or send a new code.",
  app_access_missing:
    "This account does not have access to the owner app. Ask whoever runs your Rada account, or Rada support, to add it.",
  email_invalid: "Enter a valid email address.",
  email_missing: "This account does not have an email address yet. Contact the Rada office.",
  email_undeliverable:
    "Our email service does not accept that email address. Check it for mistakes, or contact the Rada office.",
  email_unavailable:
    "We could not send the email. The problem is on our side, not with your details. Try again in a few minutes. If it keeps failing, contact the Rada office.",
  pin_too_easy: NEW_PIN_PROBLEMS.easy,
  too_many_attempts: "Too many wrong codes. Wait a moment, then send a new code.",
  phone_pending: "This phone is waiting for approval from the Rada office.",
  phone_locked: "This phone can no longer sign in. Sign in again with a code sent by email.",
  invalid_device: "This phone is not registered. Sign in again with a code sent by email.",
  rate_limited: "Too many tries. Wait a moment, then try again.",
  network_unavailable: "No answer from Rada. Check your connection and try again.",
  request_timeout: "Rada is taking too long to answer. Check your connection and try again.",
};

const WAITS: Readonly<Record<string, (wait: string) => string>> = {
  pin_locked: (wait) => `Too many wrong PINs. Try again in ${wait}, or reset your PIN.`,
  too_many_attempts: (wait) => `Too many wrong codes. Try again in ${wait}.`,
  rate_limited: (wait) => `Wait ${wait}, then try again.`,
};

/** The owner's words for a refused sign-in step; null leaves the generic error to the caller. A lockout's end
 *  comes only in the Retry-After header. */
export function signInErrorText(code: string, retryAfterSeconds: number | null): string | null {
  const wait = WAITS[code];
  if (wait && retryAfterSeconds) {
    return wait(waitText(retryAfterSeconds));
  }

  return SIGN_IN_ERRORS[code] ?? null;
}

/** What the owner reads once a PIN reset has signed out their other sessions. */
export function pinUpdatedText(othersSignedOut: number, firstPin = false): string {
  const done = firstPin ? "PIN set." : "PIN updated.";
  if (othersSignedOut === 0) {
    return done;
  }

  return othersSignedOut === 1
    ? `${done} Your other phone or browser was signed out.`
    : `${done} Your other phones and browsers were signed out (${othersSignedOut}).`;
}

/** What the phone reports for a glance sign-in. */
export interface GlancePhone {
  os: string;
  face: boolean;
  fingerprint: boolean;
}

export type GlanceKind = "faceId" | "touchId" | "face" | "fingerprint" | "faceOrFingerprint";

/** An Android phone with a face camera says so whether or not a fingerprint is also there, so the words name both. */
export function glanceKind({ os, face, fingerprint }: GlancePhone): GlanceKind {
  if (os === "ios") {
    return face ? "faceId" : "touchId";
  }
  if (face) {
    return fingerprint ? "faceOrFingerprint" : "face";
  }

  return "fingerprint";
}

/** Where the glance PIN is kept. "guarded": in the Keychain or Keystore, which only the phone's strong biometrics
 *  open. "checked": in the plain secure store, read once the app's own face or fingerprint prompt passes, because
 *  most Android face unlock is the camera kind the Keystore refuses. */
export type GlanceStore = "guarded" | "checked";

export function glanceStore({ os, face }: GlancePhone): GlanceStore {
  return os === "android" && face ? "checked" : "guarded";
}

export const GLANCE_WORDS: Record<
  GlanceKind,
  { name: string; title: string; icon: "face" | "fingerprint" }
> = {
  faceId: { name: "Face ID", title: "Face ID unlock", icon: "face" },
  touchId: { name: "Touch ID", title: "Touch ID unlock", icon: "fingerprint" },
  face: { name: "your face", title: "Face unlock", icon: "face" },
  fingerprint: { name: "your fingerprint", title: "Fingerprint unlock", icon: "fingerprint" },
  faceOrFingerprint: {
    name: "your face or fingerprint",
    title: "Face or fingerprint unlock",
    icon: "face",
  },
};
