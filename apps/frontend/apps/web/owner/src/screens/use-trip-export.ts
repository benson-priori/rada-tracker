"use client";

import type { ReportsGateway } from "@rada/reports";
import { useCallback, useEffect, useRef, useState } from "react";

interface PreparedFile {
  href: string;
  filename: string;
}

export function useTripExport(reports: ReportsGateway, to: string, days: number) {
  const active = useRef<AbortController | null>(null);
  const objectUrl = useRef<string | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [file, setFile] = useState<PreparedFile | null>(null);
  const release = useCallback(() => {
    if (objectUrl.current) {
      URL.revokeObjectURL(objectUrl.current);
      objectUrl.current = null;
    }
  }, []);
  useEffect(
    () => () => {
      active.current?.abort();
      active.current = null;
      release();
    },
    [release],
  );
  const cancel = useCallback(() => {
    active.current?.abort();
    active.current = null;
    setPending(false);
    setError(null);
  }, []);
  const prepare = useCallback(async () => {
    if (active.current) {
      return;
    }
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    setError(null);
    setFile(null);
    release();
    try {
      const result = await reports.exportTrips({ to, days }, controller.signal);
      if (controller.signal.aborted) {
        return;
      }
      const href = URL.createObjectURL(new Blob([result.csv], { type: "text/csv;charset=utf-8" }));
      objectUrl.current = href;
      setFile({ href, filename: result.filename });
    } catch (caught) {
      if (!controller.signal.aborted) {
        setError(caught);
      }
    } finally {
      if (active.current === controller) {
        active.current = null;
        setPending(false);
      }
    }
  }, [reports, to, days, release]);

  return { pending, error, file, prepare, cancel };
}
