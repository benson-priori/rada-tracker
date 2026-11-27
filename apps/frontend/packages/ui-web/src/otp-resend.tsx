"use client";

import {
  ApiError,
  formatCountdown,
  formatServerTime,
  OTP_RESEND_COOLDOWN_SECONDS,
  resendDeadlineMs,
  resendSecondsRemaining,
  serverNowMs,
} from "@rada/api-client";
import { useCallback, useEffect, useState } from "react";

/** Tracks a server-time-synced 60s resend cooldown and exposes the live server clock & remaining seconds. */
export function useOtpResend(initialActive = false) {
  const [deadlineMs, setDeadlineMs] = useState<number | null>(() =>
    initialActive ? resendDeadlineMs(OTP_RESEND_COOLDOWN_SECONDS) : null,
  );
  const [nowMs, setNowMs] = useState(() => serverNowMs());

  const secondsLeft = resendSecondsRemaining(deadlineMs, nowMs);

  useEffect(() => {
    if (deadlineMs === null || secondsLeft <= 0) {
      return;
    }
    const timer = setInterval(() => {
      setNowMs(serverNowMs());
    }, 500);

    return () => clearInterval(timer);
  }, [deadlineMs, secondsLeft]);

  const start = useCallback((seconds = OTP_RESEND_COOLDOWN_SECONDS) => {
    const now = serverNowMs();
    setNowMs(now);
    setDeadlineMs(now + Math.max(0, seconds) * 1000);
  }, []);

  const syncFromError = useCallback(
    (error: unknown) => {
      if (error instanceof ApiError && error.status === 429 && error.retryAfter) {
        start(error.retryAfter);
      }
    },
    [start],
  );

  const reset = useCallback(() => {
    setDeadlineMs(null);
  }, []);

  return {
    secondsLeft,
    serverTimeText: formatServerTime(nowMs),
    start,
    syncFromError,
    reset,
  };
}

export function OtpResendRow({
  secondsLeft,
  serverTimeText,
  pending,
  disabled,
  onResend,
}: {
  secondsLeft: number;
  serverTimeText: string;
  pending: boolean;
  disabled: boolean;
  onResend: () => void;
}) {
  return (
    <div className="otp-resend-row">
      {secondsLeft > 0 ? (
        <span className="muted">
          Didn’t receive a code? Resend in {formatCountdown(secondsLeft)} (server time{" "}
          {serverTimeText})
        </span>
      ) : (
        <>
          <span className="muted">Didn’t receive a code?</span>
          <button type="button" className="text-button" disabled={disabled} onClick={onResend}>
            {pending ? "Sending…" : "Resend code"}
          </button>
        </>
      )}
    </div>
  );
}
