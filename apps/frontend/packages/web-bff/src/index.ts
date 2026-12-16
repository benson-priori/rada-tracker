import { randomUUID } from "node:crypto";

import { ApiClient, ApiError, AuthApi, SessionManager } from "@rada/api-client";
import {
  matchOperation,
  MeSchema,
  OtpSendInputSchema,
  PasswordLinkInSchema,
  PasswordLinkRedeemInSchema,
  type SessionTokens,
  SessionTokensSchema,
  StaffCodeInputSchema,
  StaffLoginInputSchema,
  TokenPairSchema,
  tripExportFilename,
  validateMutationBody,
  validateOperationQuery,
  WebOtpInputSchema,
} from "@rada/contracts";
import { getIronSession, type SessionOptions } from "iron-session";
import { cookies } from "next/headers";
import { z } from "zod";

import { serverConfig } from "./config";
import { clientHeaders, OriginRejected, readJsonBody, requireSameOrigin } from "./guards";
type PortalKind = "owner" | "office";

/** The server faults whose own code reaches the browser; every other one is only `unavailable`. */
const SPOKEN_FAULTS = new Set(["response_too_large", "email_unavailable"]);

interface WebSession {
  tokens?: SessionTokens;
  pending?: {
    token: string;
  };
  locked?: boolean;
}

async function sessionFor(kind: PortalKind) {
  const config = serverConfig();

  const jar = await cookies();

  type Cookie = Omit<NonNullable<SessionOptions["cookieOptions"]>, "expires"> & {
    name: string;
    value: string;
    expires?: Date | number;
  };

  function setCookie(name: string, value: string, options?: Partial<Cookie>): void;
  function setCookie(options: Cookie): void;
  function setCookie(
    nameOrOptions: string | Cookie,
    value = "",
    options: Partial<Cookie> = {},
  ): void {
    const cookie =
      typeof nameOrOptions === "string"
        ? { ...options, name: nameOrOptions, value }
        : nameOrOptions;
    jar.set(cookie);
  }

  return getIronSession<WebSession>(
    { get: (name) => jar.get(name), set: setCookie },
    {
      password: config.secret,
      cookieName:
        process.env.NODE_ENV === "production" ? `__Host-rada-${kind}` : `rada-${kind}-dev`,
      ttl: 12 * 3600,
      cookieOptions: {
        httpOnly: true,
        secure: process.env.NODE_ENV === "production",
        sameSite: "strict",
        path: "/",
        maxAge: 12 * 3600,
      },
    },
  );
}
interface RequestTrace {
  requestId: string;
  group: string;
}

function apiFor(request: Request, trace: RequestTrace, token?: string) {
  const config = serverConfig();
  const tenant = request.headers.get("x-rada-tenant");
  if (tenant) {
    z.string().uuid().parse(tenant);
  }

  return new ApiClient({
    baseUrl: config.apiUrl,
    timeoutMs: 12_000,
    allowInsecureLocalhost: config.insecureApi,
    getHeaders: async () => ({
      ...clientHeaders(request.headers, config.clientIp),
      ...(token
        ? {
            Authorization: `Bearer ${token}`,
          }
        : {}),
      ...(tenant
        ? {
            "X-Rada-Tenant": tenant,
          }
        : {}),
    }),
    onResponse: ({ status, requestId }) =>
      console.info(
        JSON.stringify({
          event: "bff.upstream_response",
          request_id: trace.requestId,
          upstream_request_id: requestId,
          group: trace.group,
          status,
        }),
      ),
  });
}

async function signIn(
  session: Awaited<ReturnType<typeof sessionFor>>,
  pair: SessionTokens["pair"],
  kind: SessionTokens["pair"]["kind"],
) {
  if (pair.kind !== kind) {
    throw new ApiError(502, "invalid_response");
  }
  session.tokens = {
    version: 1,
    pair,
    accessExpiresAt: Date.now() + pair.expires_in * 1000,
  };
  delete session.pending;
  await session.save();
}

function validSession(value: unknown): SessionTokens {
  const parsed = SessionTokensSchema.safeParse(value);
  if (!parsed.success) {
    throw new ApiError(401, "unauthenticated");
  }

  return parsed.data;
}

async function respond(
  group: string,
  action: (trace: RequestTrace) => Promise<Response>,
): Promise<Response> {
  const requestId = randomUUID().replaceAll("-", "");
  const started = Date.now();
  try {
    const response = await action({
      requestId,
      group,
    });
    response.headers.set("Cache-Control", "private, no-store");
    response.headers.set("X-Content-Type-Options", "nosniff");
    response.headers.set("X-Request-Id", requestId);
    console.info(
      JSON.stringify({
        event: "bff.request_completed",
        request_id: requestId,
        group,
        status: response.status,
        duration_ms: Date.now() - started,
      }),
    );

    return response;
  } catch (error) {
    const apiError =
      error instanceof ApiError
        ? error
        : error instanceof z.ZodError
          ? new ApiError(400, "invalid")
          : new ApiError(500, "internal");
    const reference = apiError.requestId ?? requestId;
    console.error(
      JSON.stringify({
        event: "bff.request_failed",
        request_id: requestId,
        upstream_request_id: apiError.requestId,
        group,
        status: apiError.status,
        code: apiError.code,
        ...(apiError instanceof OriginRejected ? apiError.logDetail : {}),
        duration_ms: Date.now() - started,
      }),
    );

    return Response.json(
      {
        error: {
          code:
            apiError.status >= 500 && !SPOKEN_FAULTS.has(apiError.code)
              ? "unavailable"
              : apiError.code,
          status: apiError.status,
          request_id: reference,
          ...(apiError.status === 400 && apiError.fields.length ? { fields: apiError.fields } : {}),
        },
      },
      {
        status: apiError.status,
        headers: {
          "Cache-Control": "no-store",
          "X-Content-Type-Options": "nosniff",
          "X-Request-Id": reference,
          ...(apiError.retryAfter
            ? {
                "Retry-After": String(apiError.retryAfter),
              }
            : {}),
        },
      },
    );
  }
}

export function handleAuth(request: Request, kind: PortalKind): Promise<Response> {
  return respond("auth", async (trace) => {
    const config = serverConfig();
    const path = new URL(request.url).pathname.replace(/^\/api\/auth\//, "");
    const session = await sessionFor(kind);
    const api = apiFor(request, trace);
    const auth = new AuthApi(api);
    if (request.method === "GET" && path === "status") {
      return Response.json({
        authenticated: Boolean(session.tokens),
        expires_at: session.tokens?.accessExpiresAt ?? 0,
        locked: session.locked ?? false,
      });
    }
    if (request.method === "GET" && path === "me") {
      if (session.locked) {
        throw new ApiError(401, "logout_pending");
      }
      const tokens = validSession(session.tokens);

      return Response.json(
        await apiFor(request, trace, tokens.pair.access_token).request("/me", MeSchema),
      );
    }
    if (request.method !== "POST") {
      throw new ApiError(405, "method_not_allowed");
    }
    requireSameOrigin(request, config.origin);
    const body = await readJsonBody(request);
    if (path !== "logout" && session.locked) {
      throw new ApiError(409, "logout_pending");
    }
    if (path === "otp/send" && kind === "owner") {
      const input = OtpSendInputSchema.parse(body);

      return Response.json(await auth.sendOtp(input.email, "owner"), {
        status: 202,
        headers: {
          "X-Rada-Server-Time": new Date().toUTCString(),
        },
      });
    }
    if (path === "otp/verify" && kind === "owner") {
      const input = WebOtpInputSchema.parse(body);
      await signIn(session, await auth.verifyOtp(input.email, input.code, "web", "owner"), "web");

      return Response.json({
        authenticated: true,
      });
    }
    if (path === "staff/login" && kind === "office") {
      const input = StaffLoginInputSchema.parse(body);
      const pending = await auth.startStaffLogin(input.email, input.password);
      if (!pending.totp_required) {
        await signIn(session, TokenPairSchema.parse(pending), "staff");

        return Response.json({
          totp_required: false,
          authenticated: true,
        });
      }
      session.pending = {
        token: pending.login_token,
      };
      await session.save();

      return Response.json(
        {
          totp_required: true,
          ...(pending.code ? { code: pending.code } : {}),
        },
        {
          headers: {
            "X-Rada-Server-Time": new Date().toUTCString(),
          },
        },
      );
    }
    if (path === "staff/resend" && kind === "office") {
      z.object({}).strict().parse(body);
      if (!session.pending) {
        throw new ApiError(401, "sign_in_expired");
      }

      return Response.json(await auth.resendStaffLoginOtp(session.pending.token), {
        status: 202,
        headers: {
          "X-Rada-Server-Time": new Date().toUTCString(),
        },
      });
    }
    if (path === "staff/password-link/check" && kind === "office") {
      const input = PasswordLinkInSchema.parse(body);

      return Response.json(await auth.checkStaffPasswordLink(input.token));
    }
    if (path === "staff/password-link/redeem" && kind === "office") {
      const input = PasswordLinkRedeemInSchema.parse(body);
      await auth.redeemStaffPasswordLink(input.token, input.password);

      return Response.json({
        password_set: true,
      });
    }
    if (path === "staff/totp" && kind === "office") {
      const input = StaffCodeInputSchema.parse(body);
      if (!session.pending) {
        throw new ApiError(401, "sign_in_expired");
      }
      await signIn(
        session,
        await auth.completeStaffLogin(session.pending.token, input.code),
        "staff",
      );

      return Response.json({
        authenticated: true,
      });
    }
    if (path === "refresh") {
      z.object({}).strict().parse(body);
      const old = validSession(session.tokens);
      try {
        const pair = await api.request("/auth/refresh", TokenPairSchema, {
          method: "POST",
          body: {
            refresh_token: old.pair.refresh_token,
          },
        });
        if (pair.session_id !== old.pair.session_id || pair.kind !== old.pair.kind) {
          throw new ApiError(502, "invalid_response", null, "unknown");
        }
        session.tokens = {
          version: 1,
          pair,
          accessExpiresAt: Date.now() + pair.expires_in * 1000,
        };
        await session.save();

        return Response.json({
          authenticated: true,
        });
      } catch (error) {
        if (
          !(error instanceof ApiError) ||
          error.status === 401 ||
          error.outcome === "unknown" ||
          error.outcome === "invalid_response"
        ) {
          session.destroy();
        }
        throw error;
      }
    }
    if (path === "logout") {
      z.object({}).strict().parse(body);
      if (!session.tokens) {
        session.destroy();

        return new Response(null, {
          status: 204,
        });
      }
      validSession(session.tokens);
      session.locked = true;
      await session.save();
      const manager = new SessionManager(
        {
          read: async () => session.tokens ?? null,
          write: async (value) => {
            session.tokens = value;
            await session.save();
          },
          clear: async () => session.destroy(),
        },
        api,
        {
          pair: TokenPairSchema,
          session: SessionTokensSchema,
        },
      );
      await manager.revokeCurrent();

      return new Response(null, {
        status: 204,
      });
    }
    throw new ApiError(404, "not_found");
  });
}

export function handleApi(request: Request, kind: PortalKind): Promise<Response> {
  return respond("api", async (trace) => {
    const config = serverConfig();
    if (request.method !== "GET") {
      requireSameOrigin(request, config.origin);
    }
    const url = new URL(request.url);
    const path = url.pathname.replace(/^\/api\/rada/, "");
    const operation = matchOperation(request.method, path);
    if (!operation || !operation.confirmed || operation.key === "jobPhotos") {
      throw new ApiError(404, "not_found");
    }
    const session = await sessionFor(kind);
    if (session.locked) {
      throw new ApiError(401, "logout_pending");
    }
    const tokens = validSession(session.tokens);
    if ([...url.searchParams].length > 12) {
      throw new ApiError(400, "invalid");
    }
    const entries = [...url.searchParams];
    if (new Set(entries.map(([name]) => name)).size !== entries.length) {
      throw new ApiError(400, "invalid");
    }
    const query = validateOperationQuery(operation, Object.fromEntries(entries));
    const body =
      request.method === "GET"
        ? undefined
        : validateMutationBody(operation, await readJsonBody(request));
    const result = await apiFor(request, trace, tokens.pair.access_token).request(
      path,
      operation.responseType === "csv" ? z.string() : z.unknown(),
      {
        method: operation.method,
        query,
        ...(operation.responseType === "csv"
          ? { responseType: "csv", signal: request.signal }
          : {}),
        ...(body !== undefined
          ? {
              body,
            }
          : {}),
      },
    );
    if (operation.responseType === "csv") {
      return new Response(z.string().parse(result), {
        headers: {
          "Content-Type": "text/csv; charset=utf-8",
          "Content-Disposition": `attachment; filename="${tripExportFilename(String(query.to), Number(query.days ?? 1))}"`,
        },
      });
    }

    return result === undefined
      ? new Response(null, {
          status: 204,
        })
      : Response.json(result);
  });
}

export { serverConfig } from "./config";
