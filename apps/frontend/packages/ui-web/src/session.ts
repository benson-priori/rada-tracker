"use client";

import { holdsKind } from "@rada/access";
import { ApiClient, ApiError } from "@rada/api-client";
import { type ActorKind, type Me, MeSchema } from "@rada/contracts";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { z } from "zod";
let refreshFlight: Promise<boolean> | null = null;
const authHttp = () =>
  new ApiClient({
    baseUrl: "/api",
    credentials: "same-origin",
    getHeaders: async () => ({
      "X-Rada-Client": "web",
    }),
  });

async function refreshAcrossTabs(): Promise<boolean> {
  if (refreshFlight) {
    return refreshFlight;
  }
  if (!navigator.locks) {
    return false;
  }
  const flight: Promise<boolean> = Promise.resolve(
    navigator.locks.request("rada-session-refresh", async () => {
      try {
        const http = authHttp();
        const status = await http.request(
          "/auth/status",
          z.object({
            authenticated: z.boolean(),
            expires_at: z.number(),
            locked: z.boolean(),
          }),
        );
        if (!status.authenticated || status.locked) {
          return false;
        }
        if (status.expires_at > Date.now() + 10_000) {
          return true;
        }
        await http.request(
          "/auth/refresh",
          z.object({
            authenticated: z.literal(true),
          }),
          {
            method: "POST",
            body: {},
          },
        );

        return true;
      } catch {
        return false;
      }
    }),
  ).finally(() => {
    refreshFlight = null;
  });

  refreshFlight = flight;

  return flight;
}

export function browserClient(baseUrl = "/api/rada", tenantId: string | null = null): ApiClient {
  return new ApiClient({
    baseUrl,
    credentials: "same-origin",
    getHeaders: async () => ({
      "X-Rada-Client": "web",
      ...(tenantId
        ? {
            "X-Rada-Tenant": tenantId,
          }
        : {}),
    }),
    fetchImpl: async (input, init) => {
      const response = await fetch(input, init);
      if (
        response.status === 401 &&
        (init?.method ?? "GET") === "GET" &&
        !init?.signal?.aborted &&
        (await refreshAcrossTabs())
      ) {
        return fetch(input, init);
      }

      return response;
    },
  });
}

function addressedTenant(): string | null {
  const candidate = z
    .string()
    .uuid()
    .safeParse(new URL(window.location.href).searchParams.get("tenant"));

  return candidate.success ? candidate.data : null;
}

/** The signed-in person, kept while they move between pages. Each new page checks the session again behind the screen:
 * an ended session leads to sign-in, changed rights apply, and an address naming another business opens that one. */
export function useWebSession(expected: ActorKind, demoActor?: Me) {
  const [actor, setActor] = useState<Me | null>(demoActor ?? null);
  const [tenantId, updateTenantId] = useState<string | null>(() => {
    if (demoActor) {
      return demoActor.tenant_id;
    }

    return typeof window === "undefined" ? null : addressedTenant();
  });
  const setTenantId = useCallback((id: string) => {
    const selected = z.string().uuid().parse(id);
    const url = new URL(window.location.href);
    url.searchParams.set("tenant", selected);
    window.history.replaceState(null, "", url);
    setActor(null);
    updateTenantId(selected);
  }, []);
  const [loading, setLoading] = useState(!demoActor);
  const [error, setError] = useState<unknown>(null);
  const [locked, setLocked] = useState(false);
  const client = useMemo(() => browserClient("/api/rada", tenantId), [tenantId]);
  const readActor = useCallback(
    async (signal?: AbortSignal) => {
      const me = await browserClient("/api", tenantId).request(
        "/auth/me",
        MeSchema,
        signal ? { signal } : {},
      );
      if (!holdsKind(me, expected)) {
        throw new ApiError(403, "wrong_app");
      }

      return me;
    },
    [expected, tenantId],
  );
  const refuse = useCallback((caught: unknown) => {
    setActor(null);
    if (!(caught instanceof ApiError && caught.status === 401)) {
      setError(caught);
    }
    if (caught instanceof ApiError && caught.code === "logout_pending") {
      setLocked(true);
    }
  }, []);
  const reload = useCallback(async () => {
    if (demoActor) {
      setActor(demoActor);
      setLoading(false);

      return;
    }
    setLoading(true);
    setActor(null);
    setError(null);
    try {
      setActor(await readActor());
    } catch (caught) {
      refuse(caught);
    } finally {
      setLoading(false);
    }
  }, [demoActor, readActor, refuse]);
  useEffect(() => {
    void reload();
  }, [reload]);
  const page = usePathname();
  const checkedPage = useRef(page);
  const signedIn = actor !== null;
  const openTenant = tenantId ?? actor?.tenant_id ?? null;
  useEffect(() => {
    if (demoActor || !signedIn || checkedPage.current === page) {
      return;
    }
    checkedPage.current = page;
    const addressed = addressedTenant();
    if (addressed && addressed !== openTenant) {
      setTenantId(addressed);

      return;
    }
    const check = new AbortController();
    readActor(check.signal).then(
      (me) => {
        if (!check.signal.aborted) {
          setActor((held) => (JSON.stringify(held) === JSON.stringify(me) ? held : me));
        }
      },
      (caught: unknown) => {
        const refused =
          caught instanceof ApiError && (caught.status === 401 || caught.status === 403);
        if (refused && !check.signal.aborted) {
          refuse(caught);
        }
      },
    );

    return () => check.abort();
  }, [demoActor, openTenant, page, readActor, refuse, setTenantId, signedIn]);
  const logout = useCallback(async () => {
    setActor(null);
    if (demoActor) {
      return;
    }
    setLocked(true);
    setError(null);
    try {
      await authHttp().request("/auth/logout", z.undefined(), {
        method: "POST",
        body: {},
      });
      setLocked(false);
    } catch (caught) {
      setError(caught);
    }
  }, [demoActor]);

  return {
    actor,
    loading,
    error,
    locked,
    client,
    tenantId,
    setTenantId,
    reload,
    logout,
  };
}
