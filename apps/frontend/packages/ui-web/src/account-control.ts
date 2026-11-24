"use client";

import type { SessionOut, SessionsOut } from "@rada/contracts";
import { useCallback, useRef, useState } from "react";

import { useMutation, useResource } from "./hooks";

export function useSessionControl(
  load: (signal: AbortSignal) => Promise<SessionsOut>,
  revoke: (id: string) => Promise<void>,
) {
  const [blocked, setBlocked] = useState(true);
  const [selected, setSelected] = useState<SessionOut | null>(null);
  const [message, setMessage] = useState("");
  const inFlight = useRef(false);
  const sessions = useResource(
    useCallback(
      async (signal: AbortSignal) => {
        const result = await load(signal);
        if (!signal.aborted && !inFlight.current) {
          setBlocked(false);
        }

        return result;
      },
      [load],
    ),
  );
  const mutation = useMutation(revoke);
  const resetMutation = mutation.reset;
  const sessionsLoading = sessions.loading;
  const reloadSessions = sessions.reload;
  const select = useCallback(
    (row: SessionOut) => {
      if (!row.current && !blocked && !sessionsLoading && !inFlight.current) {
        resetMutation();
        setMessage("");
        setSelected(row);
      }
    },
    [blocked, sessionsLoading, resetMutation],
  );
  const close = useCallback(() => {
    if (!inFlight.current) {
      setSelected(null);
    }
  }, []);
  const confirm = async () => {
    if (!selected || selected.current || blocked || sessions.loading || inFlight.current) {
      return;
    }
    inFlight.current = true;
    setBlocked(true);
    const result = await mutation.run(selected.session_id);
    inFlight.current = false;
    setSelected(null);
    if (result.ok) {
      setMessage("The device was signed out. Refreshing your sessions…");
      reloadSessions();
    } else {
      setMessage("The request was not confirmed. Refresh sessions before another sign-out.");
    }
  };
  const refresh = useCallback(() => {
    if (!inFlight.current) {
      setBlocked(true);
      setSelected(null);
      reloadSessions();
    }
  }, [reloadSessions]);

  return { sessions, selected, select, close, confirm, refresh, mutation, blocked, message };
}
