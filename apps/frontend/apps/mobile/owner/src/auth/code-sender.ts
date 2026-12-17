import { ApiError, serverNowMs } from "@rada/api-client";
import type { NativeSession } from "@rada/native-runtime";
import { useState } from "react";

import { holdAfterRefusal, holdAfterSend, type ResendHold } from "./rules";

export interface CodeSender {
  /** A code is in the inbox and not yet used. */
  waiting: boolean;
  hold: ResendHold | null;
  /** Changes whenever the code field should start empty. */
  round: number;
  send: (email: string) => Promise<void>;
  /** The server accepted the last code, so it is gone and the server lets the next one go at once. */
  spent: () => void;
}

/** Sends email codes and keeps when the next one may go: a gap after each send, or the wait the server names when it
 *  refuses one. */
export function useCodeSender(session: Pick<NativeSession, "sendCode">): CodeSender {
  const [waiting, setWaiting] = useState(false);
  const [hold, setHold] = useState<ResendHold | null>(null);
  const [round, setRound] = useState(0);
  const send = async (email: string) => {
    try {
      await session.sendCode(email);
    } catch (caught) {
      const limited = caught instanceof ApiError && caught.status === 429;
      setHold((held) =>
        holdAfterRefusal(held, caught, limited ? caught.retryAfter : null, serverNowMs()),
      );
      throw caught;
    }
    setHold(holdAfterSend(serverNowMs()));
    setWaiting(true);
    setRound((value) => value + 1);
  };
  const spent = () => {
    setHold(null);
    setWaiting(false);
    setRound((value) => value + 1);
  };

  return { waiting, hold, round, send, spent };
}
