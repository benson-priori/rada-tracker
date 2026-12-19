import { holdsKind } from "@rada/access";
import { ApiClient, ApiError, type ApiTransport, AuthApi, SessionManager } from "@rada/api-client";
import {
  type DeviceCredentials,
  EmailAddress,
  type Me,
  MeSchema,
  operationPath,
  SessionTokensSchema,
  type SignInApp,
  StepUpInSchema,
  StepUpOutSchema,
  type TokenPair,
  TokenPairSchema,
} from "@rada/contracts";
import { createDemoTransport, demoActor } from "@rada/demo-data";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Platform } from "react-native";
import { z } from "zod";

import { readPinPolicy } from "./pin-policy";
import { type NetworkTrust, pinnedFetch, useNetworkTrust } from "./pinning";
import { type NativePush, pushRegistration, useNativePush } from "./push";
import { FRESH_FOR_MS, useReturnFromBackground } from "./query";
import { restartHolds } from "./restart-holds";
import { canRestoreNativeSession, endsSession, forgetsDevice, keepsSignedIn } from "./restore";
import { deviceVault, nativeVault } from "./vault";

export * from "./app-lock";
export * from "./deletion";
export { forgetOnReinstall, settleInstall } from "./install";
export { googleMapsKeyed } from "./maps";
export type { NetworkTrust } from "./pinning";
export type { NativePush, PushStatus, PushTap } from "./push";
export { usePushTap } from "./push";
export * from "./query";
export { restartHolds } from "./restart-holds";
export * from "./scope";
export { type RestartOutcome, type RunningBundle, runningUpdateText } from "./update-flow";
export * from "./updates";
export { installedVersion } from "./version";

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
  /** Resolves to the code itself only for an account the server is set to show it to (a store review account). */
  sendCode: (email: string) => Promise<string | null>;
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
   *  and ends the session it replaces. `onInstalled` runs as soon as the new session is the one requests use, before
   *  the account is re-read, so a caller can show its screens without them reading with the session being replaced. */
  signInWithDevice: (obtain: ObtainMobileSession, onInstalled?: () => void) => Promise<void>;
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
  const sessionEnded = useRef<() => void>(() => undefined);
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
    const api: ApiTransport = demo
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
    // What the screens use. A refusal that means the session has ended (its renewal was lost on a bad signal, or it
    // was signed out elsewhere) re-reads the session, which sends the person to the PIN pad instead of leaving every
    // screen on "session expired" until the app is next reopened.
    const http: ApiTransport = {
      request: (path, decoder, request) =>
        api.request(path, decoder, request).catch((caught: unknown) => {
          if (endsSession(caught)) {
            sessionEnded.current();
          }
          throw caught;
        }),
    };

    return {
      vault,
      devices,
      authHttp,
      auth: new AuthApi(authHttp),
      manager,
      api,
      http,
      pins,
      push: pushRegistration(`rada.${kind}`, http, demo),
    };
  }, [apiUrl, demo, kind]);
  useEffect(() => restartHolds.before(() => runtime.manager.settled()), [runtime]);
  const trust = useNetworkTrust(runtime.pins);
  const [actor, setActor] = useState<Me | null>(
    demo ? demoActor(kind === "owner" ? "owner" : "technician") : null,
  );
  const [loading, setLoading] = useState(!demo);
  const [error, setError] = useState<unknown>(null);
  const [locked, setLocked] = useState(false);
  const actorRevision = useRef(0);
  const reloading = useRef(0);
  const push = useNativePush(runtime.push, actor?.user_id ?? null);
  const expectedKind = kind === "owner" ? "owner_user" : "technician";
  const app: SignInApp = kind === "owner" ? "owner" : "fundi";
  /** An owner on no fleet yet acts for their first one, which takes a second read of the account. */
  const inTenant = useCallback(
    async (me: Me): Promise<Me> => {
      if (demo || kind !== "owner" || me.tenant_id || !me.memberships[0]) {
        return me;
      }
      selectedTenant.current = me.memberships[0].tenant_id;

      return runtime.api.request("/me", MeSchema);
    },
    [runtime, demo, kind],
  );
  /** Whether a usable session is still stored: a lost renewal clears it, and then a kept account is a ghost. */
  const stillStored = useCallback(async (): Promise<boolean> => {
    if (demo) {
      return true;
    }
    try {
      const [stored, device] = await Promise.all([runtime.manager.read(), runtime.devices.read()]);

      return stored !== null && canRestoreNativeSession(stored, device);
    } catch {
      return false;
    }
  }, [runtime, demo]);
  const reload = useCallback(async () => {
    const revision = ++actorRevision.current;
    const current = () => revision === actorRevision.current;
    reloading.current += 1;
    setLoading(true);
    setError(null);
    try {
      if (!demo) {
        const stored = await runtime.manager.read();
        if (!current()) {
          return;
        }
        if (!stored) {
          setActor(null);

          return;
        }
        const device = await runtime.devices.read();
        if (!current()) {
          return;
        }
        if (!canRestoreNativeSession(stored, device)) {
          setActor(null);
          setLocked(true);
          await runtime.manager.lock();

          return;
        }
      }
      let me = await runtime.api.request("/me", MeSchema);
      if (!current()) {
        return;
      }
      if (!holdsKind(me, expectedKind)) {
        throw new ApiError(403, "wrong_app");
      }
      if (!demo) {
        const device = await runtime.devices.read();
        if (!current()) {
          return;
        }
        if (!device || me.device_id !== device.device_id) {
          setLocked(true);
          await runtime.manager.lock();
          throw new ApiError(403, "device_mismatch");
        }
      }
      me = await inTenant(me);
      if (current()) {
        setActor(me);
      }
    } catch (caught) {
      if (!current()) {
        return;
      }
      if (caught instanceof ApiError && caught.status === 403) {
        selectedTenant.current = null;
      }
      // A re-read that got no answer keeps the person where they were. Signing them out here is what sent owners
      // back to the PIN pad, with every screen gone, each time the app came back on a weak signal.
      const kept = keepsSignedIn(caught) && (await stillStored());
      if (!current()) {
        return;
      }
      if (!kept) {
        setActor(null);
      }
      setError(caught);
    } finally {
      reloading.current -= 1;
      if (current()) {
        setLoading(false);
      }
    }
  }, [runtime, demo, expectedKind, inTenant, stillStored]);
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
  const signedIn = actor !== null;
  useEffect(() => {
    // Re-read only while signed in and not already re-reading, so a burst of refused calls costs one re-read.
    sessionEnded.current =
      signedIn && !demo
        ? () => {
            if (reloading.current === 0) {
              void reload();
            }
          }
        : () => undefined;
  }, [signedIn, demo, reload]);
  // The account is re-read when the app returns from the background, not from iOS's `inactive` (a Face ID prompt, the
  // notification shade), and not after a glance shorter than `FRESH_FOR_MS`: each re-read is charged to the daily
  // API budget, and while it runs nothing is covered or signed out.
  useReturnFromBackground(
    useCallback(
      (awayMs: number) => {
        if (signedIn && awayMs >= FRESH_FOR_MS) {
          void reload();
        }
      },
      [signedIn, reload],
    ),
  );
  const sendCode = useCallback(
    async (email: string) => {
      return (await runtime.auth.sendOtp(EmailAddress.parse(email), app)).code ?? null;
    },
    [runtime, app],
  );
  /** PIN or code checked, the new session is installed and the account read once, then the old session is closed in
   *  the background. It used to read the account twice and wait for the close: four or five round trips on a slow
   *  line between the right PIN and the owner's own screens. */
  const signInWithDevice = useCallback(
    async (obtain: ObtainMobileSession, onInstalled?: () => void) => {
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
      // A re-read still in flight was reading the session being replaced; what it finds no longer counts.
      const revision = ++actorRevision.current;
      try {
        await runtime.manager.accept(pair);
        setLocked(false);
        onInstalled?.();
        let me = await runtime.api.request("/me", MeSchema);
        if (!holdsKind(me, expectedKind) || me.device_id !== existing.device_id) {
          setLocked(true);
          await runtime.manager.revokeCurrent();
          setLocked(false);
          throw new ApiError(403, "wrong_app");
        }
        me = await inTenant(me);
        await runtime.devices.write({
          ...existing,
          status: "active",
        });
        if (previous && previous.pair.session_id !== pair.session_id) {
          void runtime.api
            .request(`/sessions/${previous.pair.session_id}`, z.undefined(), { method: "DELETE" })
            .catch(() => undefined);
        }
        if (revision === actorRevision.current) {
          setActor(me);
          setError(null);
        }
      } finally {
        if (revision === actorRevision.current) {
          setLoading(false);
        }
      }
    },
    [runtime, expectedKind, inTenant],
  );
  const enrolDevice = useCallback(
    async (email: string, code: string): Promise<DeviceEnrolment> => {
      const target = EmailAddress.parse(email);
      const bootstrap = await runtime.auth.verifyOtp(target, code, "web", app);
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
    [runtime, expectedKind, app],
  );
  const verifyCode = useCallback(
    async (email: string, code: string) => {
      const target = EmailAddress.parse(email);
      const existing = await runtime.devices.read();
      if (existing?.email === target) {
        await signInWithDevice((device, http) =>
          new AuthApi(http).verifyOtp(target, code, "mobile", app, {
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
    [runtime, signInWithDevice, enrolDevice, app],
  );
  const device = useCallback(() => runtime.devices.read(), [runtime]);
  const logout = useCallback(async () => {
    // Signing out refuses the calls still in flight; none of them may start a re-read that signs the person back in.
    sessionEnded.current = () => undefined;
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
