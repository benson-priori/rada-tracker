import { ApiClient, ApiError, type ApiTransport, AuthApi, SessionManager } from "@rada/api-client";
import {
  type Me,
  MeSchema,
  operationPath,
  SessionTokensSchema,
  StepUpInSchema,
  StepUpOutSchema,
  TokenPairSchema,
} from "@rada/contracts";
import { createDemoTransport, demoActor } from "@rada/demo-data";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AppState, Platform } from "react-native";
import { z } from "zod";

import { type NetworkTrust, pinnedFetch, readPinPolicy, useNetworkTrust } from "./pinning";
import { type NativePush, pushRegistration, useNativePush } from "./push";
import { canRestoreNativeSession, forgetsDevice } from "./restore";
import { deviceVault, nativeVault } from "./vault";

export * from "./app-lock";
export type { NetworkTrust } from "./pinning";
export type { NativePush, PushStatus, PushTap } from "./push";
export { usePushTap } from "./push";
export * from "./query";
export * from "./scope";

export interface NativeSession {
  actor: Me | null;
  loading: boolean;
  error: unknown;
  locked: boolean;
  demo: boolean;
  trust: NetworkTrust;
  push: NativePush;
  http: ApiTransport;
  reload: () => Promise<void>;
  logout: () => Promise<void>;
  sendCode: (phone: string) => Promise<void>;
  verifyCode: (
    phone: string,
    code: string,
  ) => Promise<{
    enrolled: boolean;
    pending: boolean;
  }>;
  selectTenant: (tenantId: string) => Promise<void>;
  stepUp: () => Promise<void>;
}

export function useNativeSession(kind: "owner" | "technician"): NativeSession {
  const apiUrl = z.string().optional().parse(process.env.EXPO_PUBLIC_API_BASE_URL);
  const demo = __DEV__ && !apiUrl;
  const selectedTenant = useRef<string | null>(null);
  const runtime = useMemo(() => {
    const vault = nativeVault(`rada.${kind}`);
    const devices = deviceVault(`rada.${kind}`);
    if (!apiUrl && !demo) {
      throw new Error("EXPO_PUBLIC_API_BASE_URL is required");
    }
    if (apiUrl && !/^https?:\/\//i.test(apiUrl)) {
      throw new Error("EXPO_PUBLIC_API_BASE_URL must be absolute");
    }
    const pins = apiUrl
      ? readPinPolicy(
          apiUrl,
          {
            pins: z.string().optional().parse(process.env.EXPO_PUBLIC_API_PINS),
            expiry: z.string().optional().parse(process.env.EXPO_PUBLIC_API_PIN_EXPIRY),
          },
          __DEV__,
        )
      : null;
    const fetchImpl = pinnedFetch(pins);
    const authHttp = new ApiClient({
      baseUrl: apiUrl ?? "https://example.invalid",
      allowInsecureLocalhost: __DEV__,
      fetchImpl,
    });
    const manager = new SessionManager(
      vault,
      authHttp,
      {
        pair: TokenPairSchema,
        session: SessionTokensSchema,
      },
      Date.now,
      async () => {
        const device = await devices.read();

        return device
          ? {
              "X-Device-Secret": device.device_secret,
            }
          : {};
      },
    );
    const http: ApiTransport = demo
      ? createDemoTransport(kind === "owner" ? "owner" : "technician")
      : new ApiClient({
          baseUrl: apiUrl ?? "https://example.invalid",
          allowInsecureLocalhost: __DEV__,
          fetchImpl,
          getHeaders: async () => ({
            ...(await manager.headers()),
            ...(kind === "owner" && selectedTenant.current
              ? {
                  "X-Rada-Tenant": selectedTenant.current,
                }
              : {}),
          }),
        });

    return {
      vault,
      devices,
      authHttp,
      auth: new AuthApi(authHttp),
      manager,
      http,
      pins,
      push: pushRegistration(`rada.${kind}`, http, demo),
    };
  }, [apiUrl, demo, kind]);
  const trust = useNetworkTrust(runtime.pins);
  const [actor, setActor] = useState<Me | null>(
    demo ? demoActor(kind === "owner" ? "owner" : "technician") : null,
  );
  const [loading, setLoading] = useState(!demo);
  const [error, setError] = useState<unknown>(null);
  const [locked, setLocked] = useState(false);
  const actorRevision = useRef(0);
  const push = useNativePush(runtime.push, actor?.user_id ?? null);
  const reload = useCallback(async () => {
    const revision = ++actorRevision.current;
    setLoading(true);
    setError(null);
    try {
      if (!demo) {
        const stored = await runtime.manager.read();
        if (revision !== actorRevision.current) {
          return;
        }
        if (!stored) {
          setActor(null);

          return;
        }
        const device = await runtime.devices.read();
        if (revision !== actorRevision.current) {
          return;
        }
        if (!canRestoreNativeSession(stored, device)) {
          setActor(null);
          setLocked(true);
          await runtime.manager.lock();

          return;
        }
      }
      let me = await runtime.http.request("/me", MeSchema);
      if (revision !== actorRevision.current) {
        return;
      }
      if (me.kind !== (kind === "owner" ? "owner_user" : "technician")) {
        throw new ApiError(403, "wrong_app");
      }
      if (!demo) {
        const device = await runtime.devices.read();
        if (revision !== actorRevision.current) {
          return;
        }
        if (!device || me.device_id !== device.device_id) {
          setLocked(true);
          await runtime.manager.lock();
          throw new ApiError(403, "device_mismatch");
        }
      }
      if (!demo && kind === "owner" && !me.tenant_id && me.memberships[0]) {
        selectedTenant.current = me.memberships[0].tenant_id;
        me = await runtime.http.request("/me", MeSchema);
      }
      if (revision === actorRevision.current) {
        setActor(me);
      }
    } catch (caught) {
      if (revision === actorRevision.current) {
        if (caught instanceof ApiError && caught.status === 403) {
          selectedTenant.current = null;
        }
        setActor(null);
        setError(caught);
      }
    } finally {
      if (revision === actorRevision.current) {
        setLoading(false);
      }
    }
  }, [runtime, demo, kind]);
  const selectTenant = useCallback(
    async (tenantId: string) => {
      if (kind !== "owner" || !actor?.memberships.some((item) => item.tenant_id === tenantId)) {
        throw new ApiError(403, "tenant_forbidden");
      }
      selectedTenant.current = tenantId;
      setActor(null);
      await reload();
    },
    [actor, kind, reload],
  );
  useEffect(() => {
    void reload();
  }, [reload]);
  useEffect(() => {
    const listener = AppState.addEventListener("change", (state) => {
      if (state !== "active") {
        setLoading(true);
      } else {
        void reload();
      }
    });

    return () => listener.remove();
  }, [reload]);
  const sendCode = useCallback(
    async (phone: string) => {
      await runtime.auth.sendOtp(phone);
    },
    [runtime],
  );
  const verifyCode = useCallback(
    async (phone: string, code: string) => {
      const existing = await runtime.devices.read();
      if (existing?.phone === phone) {
        const pair = await runtime.auth
          .verifyOtp(phone, code, "mobile", {
            device_id: existing.device_id,
            device_secret: existing.device_secret,
          })
          .catch(async (caught: unknown) => {
            if (forgetsDevice(caught)) {
              await runtime.devices.clear();
            }
            throw caught;
          });
        if (pair.kind !== "mobile") {
          throw new ApiError(502, "invalid_response");
        }
        await runtime.manager.accept(pair);
        const me = await runtime.http.request("/me", MeSchema);
        if (
          me.kind !== (kind === "owner" ? "owner_user" : "technician") ||
          me.device_id !== existing.device_id
        ) {
          setLocked(true);
          await runtime.manager.revokeCurrent();
          setLocked(false);
          throw new ApiError(403, "wrong_app");
        }
        await runtime.devices.write({
          ...existing,
          status: "active",
        });
        setError(null);
        setLocked(false);
        await reload();

        return {
          enrolled: false,
          pending: false,
        };
      }
      const bootstrap = await runtime.auth.verifyOtp(phone, code, "web");
      if (bootstrap.kind !== "web") {
        throw new ApiError(502, "invalid_response");
      }
      await runtime.manager.accept(bootstrap);
      try {
        await runtime.manager.lock();
        const bootstrapActor = await runtime.authHttp.request("/me", MeSchema, {
          headers: {
            Authorization: `Bearer ${bootstrap.access_token}`,
          },
        });
        if (bootstrapActor.kind !== (kind === "owner" ? "owner_user" : "technician")) {
          await runtime.manager.revokeCurrent();
          throw new ApiError(403, "wrong_app");
        }
        const registered = await runtime.authHttp.request(
          "/devices/register",
          z.object({
            device_id: z.string().uuid(),
            device_secret: z.string().regex(/^rada_ds_[A-Za-z0-9_-]{43}$/),
            status: z.enum(["active", "pending"]),
          }),
          {
            method: "POST",
            headers: {
              Authorization: `Bearer ${bootstrap.access_token}`,
            },
            body: {
              name: Platform.OS === "ios" ? "Rada on iPhone" : "Rada on Android",
              platform: Platform.OS === "ios" ? "ios" : "android",
            },
          },
        );
        await runtime.devices.write({
          phone,
          ...registered,
        });
        await runtime.authHttp.request(`/sessions/${bootstrap.session_id}`, z.undefined(), {
          method: "DELETE",
          headers: {
            Authorization: `Bearer ${bootstrap.access_token}`,
          },
        });
        await runtime.manager.clear();
        setLocked(false);

        return {
          enrolled: true,
          pending: registered.status === "pending",
        };
      } catch (caught) {
        setLocked(true);
        setError(caught);
        throw caught;
      }
    },
    [runtime, reload, kind],
  );
  const logout = useCallback(async () => {
    actorRevision.current += 1;
    setActor(null);
    setError(null);
    selectedTenant.current = null;
    if (demo) {
      await reload();

      return;
    }
    await runtime.push.release().catch(() => undefined);
    setLocked(true);
    try {
      await runtime.manager.lock();
      await runtime.manager.revokeCurrent();
      setLocked(false);
    } catch (caught) {
      setError(caught);
    } finally {
      setLoading(false);
    }
  }, [runtime, demo, reload]);
  const stepUp = useCallback(async () => {
    if (demo) {
      return;
    }
    const device = await runtime.devices.read();
    if (!device) {
      throw new ApiError(403, "device_mismatch");
    }
    await runtime.http.request(operationPath("stepUp"), StepUpOutSchema, {
      method: "POST",
      body: StepUpInSchema.parse({ method: "device", device_secret: device.device_secret }),
    });
  }, [runtime, demo]);

  return {
    actor,
    loading,
    error,
    locked,
    demo,
    trust,
    push,
    http: runtime.http,
    reload,
    logout,
    sendCode,
    verifyCode,
    selectTenant,
    stepUp,
  };
}
