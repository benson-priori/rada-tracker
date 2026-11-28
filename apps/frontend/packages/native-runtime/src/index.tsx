import { holdsKind } from "@rada/access";
import { ApiClient, ApiError, type ApiTransport, AuthApi, SessionManager } from "@rada/api-client";
import {
  type DeviceCredentials,
  EmailAddress,
  type Me,
  MeSchema,
  operationPath,
  SessionTokensSchema,
  StepUpInSchema,
  StepUpOutSchema,
  type TokenPair,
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
export * from "./deletion";
export { forgetOnReinstall } from "./install";
export { googleMapsKeyed } from "./maps";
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
  sendCode: (email: string) => Promise<void>;
  verifyCode: (
    email: string,
    code: string,
  ) => Promise<{
    enrolled: boolean;
    pending: boolean;
  }>;
  selectTenant: (tenantId: string) => Promise<void>;
  stepUp: () => Promise<void>;
  /** The phone's stored registration, or null before the first sign-in on it. */
  device: () => Promise<DeviceCredentials | null>;
  /** Checks a code and registers this phone. While the enrolment is open, `http` acts for the account; `finish`
   *  ends that bootstrap session and must run once the caller is done with it. */
  enrolDevice: (email: string, code: string) => Promise<DeviceEnrolment>;
  /** Opens a mobile session from a pair the API gives this phone for its own credentials, such as a PIN check,
   *  and ends the session it replaces. */
  signInWithDevice: (obtain: ObtainMobileSession) => Promise<void>;
}

export interface DeviceEnrolment {
  pending: boolean;
  http: ApiTransport;
  finish: () => Promise<void>;
}

export type ObtainMobileSession = (
  device: DeviceCredentials,
  http: ApiTransport,
) => Promise<TokenPair>;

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
      if (!holdsKind(me, kind === "owner" ? "owner_user" : "technician")) {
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
    if (!actor) {
      return;
    }
    const listener = AppState.addEventListener("change", (state) => {
      if (state !== "active") {
        setLoading(true);
      } else {
        void reload();
      }
    });

    return () => listener.remove();
  }, [actor, reload]);
  const sendCode = useCallback(
    async (email: string) => {
      await runtime.auth.sendOtp(EmailAddress.parse(email));
    },
    [runtime],
  );
  const expectedKind = kind === "owner" ? "owner_user" : "technician";
  const signInWithDevice = useCallback(
    async (obtain: ObtainMobileSession) => {
      const existing = await runtime.devices.read();
      if (!existing) {
        throw new ApiError(403, "device_mismatch");
      }
      const previous = await runtime.manager.read();
      const pair = await obtain(existing, runtime.authHttp).catch(async (caught: unknown) => {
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
      if (!holdsKind(me, expectedKind) || me.device_id !== existing.device_id) {
        setLocked(true);
        await runtime.manager.revokeCurrent();
        setLocked(false);
        throw new ApiError(403, "wrong_app");
      }
      await runtime.devices.write({
        ...existing,
        status: "active",
      });
      if (previous && previous.pair.session_id !== pair.session_id) {
        await runtime.http
          .request(`/sessions/${previous.pair.session_id}`, z.undefined(), { method: "DELETE" })
          .catch(() => undefined);
      }
      setError(null);
      setLocked(false);
      await reload();
    },
    [runtime, reload, expectedKind],
  );
  const enrolDevice = useCallback(
    async (email: string, code: string): Promise<DeviceEnrolment> => {
      const target = EmailAddress.parse(email);
      const bootstrap = await runtime.auth.verifyOtp(target, code, "web");
      if (bootstrap.kind !== "web") {
        throw new ApiError(502, "invalid_response");
      }
      await runtime.manager.accept(bootstrap);
      const authorization = {
        Authorization: `Bearer ${bootstrap.access_token}`,
      };
      const bootstrapHttp: ApiTransport = {
        request: (path, decoder, request = {}) =>
          runtime.authHttp.request(path, decoder, {
            ...request,
            headers: { ...request.headers, ...authorization },
          }),
      };
      try {
        await runtime.manager.lock();
        const bootstrapActor = await bootstrapHttp.request("/me", MeSchema);
        if (!holdsKind(bootstrapActor, expectedKind)) {
          await runtime.manager.revokeCurrent();
          throw new ApiError(403, "wrong_app");
        }
        const registered = await bootstrapHttp.request(
          "/devices/register",
          z.object({
            device_id: z.string().uuid(),
            device_secret: z.string().regex(/^rada_ds_[A-Za-z0-9_-]{43}$/),
            status: z.enum(["active", "pending"]),
          }),
          {
            method: "POST",
            body: {
              name: Platform.OS === "ios" ? "Rada on iPhone" : "Rada on Android",
              platform: Platform.OS === "ios" ? "ios" : "android",
            },
          },
        );
        await runtime.devices.write({
          email: target,
          ...registered,
        });
        let finished: Promise<void> | null = null;

        return {
          pending: registered.status === "pending",
          http: bootstrapHttp,
          finish: () =>
            (finished ??= (async () => {
              try {
                await bootstrapHttp.request(`/sessions/${bootstrap.session_id}`, z.undefined(), {
                  method: "DELETE",
                });
                await runtime.manager.clear();
                setLocked(false);
              } catch (caught) {
                setLocked(true);
                setError(caught);
                throw caught;
              }
            })()),
        };
      } catch (caught) {
        setLocked(true);
        setError(caught);
        throw caught;
      }
    },
    [runtime, expectedKind],
  );
  const verifyCode = useCallback(
    async (email: string, code: string) => {
      const target = EmailAddress.parse(email);
      const existing = await runtime.devices.read();
      if (existing?.email === target) {
        await signInWithDevice((device, http) =>
          new AuthApi(http).verifyOtp(target, code, "mobile", {
            device_id: device.device_id,
            device_secret: device.device_secret,
          }),
        );

        return {
          enrolled: false,
          pending: false,
        };
      }
      const enrolment = await enrolDevice(target, code);
      await enrolment.finish();

      return {
        enrolled: true,
        pending: enrolment.pending,
      };
    },
    [runtime, signInWithDevice, enrolDevice],
  );
  const device = useCallback(() => runtime.devices.read(), [runtime]);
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
    device,
    enrolDevice,
    signInWithDevice,
  };
}
