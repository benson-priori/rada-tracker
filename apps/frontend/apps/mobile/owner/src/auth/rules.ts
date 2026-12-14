import { OTP_RESEND_COOLDOWN_SECONDS, resendSecondsRemaining } from "@rada/api-client";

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

/** Whole seconds until a new code may be sent, anchored to server time. */
export function resendSecondsLeft(sentAt: number | null, now: number): number {
  if (sentAt === null) {
    return 0;
  }

  return resendSecondsRemaining(sentAt + RESEND_GAP_SECONDS * 1000, now);
}

export function waitText(seconds: number): string {
  if (seconds < 60) {
    return `${seconds} s`;
  }
  const minutes = Math.ceil(seconds / 60);

  return minutes === 1 ? "1 minute" : `${minutes} minutes`;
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
  email_undeliverable: "We could not deliver a code to that email address.",
  email_unavailable: "Email delivery is temporarily unavailable. Wait a moment, then try again.",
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
