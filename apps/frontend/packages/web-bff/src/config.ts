import { validateBaseUrl } from "@rada/api-client";
import { z } from "zod";

import { CLIENT_IP_SOURCES, type ClientIpConfig, isLoopbackApi } from "./guards";

const CLIENT_IP_KEY_ID = /^[a-z0-9-]{1,32}$/;
const CLIENT_IP_KEY = /^[A-Za-z0-9+/=_.~-]{32,256}$/;

function clientIpConfig(apiUrl: string): ClientIpConfig {
  const {
    RADA_CLIENT_IP_KEY_ID: keyId,
    RADA_CLIENT_IP_KEY: key,
    RADA_CLIENT_IP_SOURCE: source,
  } = z
    .object({
      RADA_CLIENT_IP_KEY_ID: z.string().optional(),
      RADA_CLIENT_IP_KEY: z.string().optional(),
      RADA_CLIENT_IP_SOURCE: z.string().optional(),
    })
    .parse(process.env);
  if (source && !CLIENT_IP_SOURCES.includes(source as ClientIpConfig["source"])) {
    throw new Error(`RADA_CLIENT_IP_SOURCE must be one of: ${CLIENT_IP_SOURCES.join(", ")}`);
  }
  if (Boolean(keyId) !== Boolean(key)) {
    throw new Error("RADA_CLIENT_IP_KEY_ID and RADA_CLIENT_IP_KEY are set together or not at all");
  }
  if (keyId && !CLIENT_IP_KEY_ID.test(keyId)) {
    throw new Error("RADA_CLIENT_IP_KEY_ID must match [a-z0-9-]{1,32}");
  }
  if (key && !CLIENT_IP_KEY.test(key)) {
    throw new Error("RADA_CLIENT_IP_KEY must be 32 to 256 characters of A-Z a-z 0-9 + / = _ . ~ -");
  }
  if (process.env.NODE_ENV === "production" && !isLoopbackApi(apiUrl)) {
    if (!key) {
      throw new Error(
        "RADA_CLIENT_IP_KEY_ID and RADA_CLIENT_IP_KEY are required when the API is not on loopback: unsigned, every visitor shares this server's address",
      );
    }
    if (!source) {
      throw new Error(
        `RADA_CLIENT_IP_SOURCE is required when the API is not on loopback: name the header your proxy sets (${CLIENT_IP_SOURCES.join(", ")})`,
      );
    }
  }

  return {
    source: (source || "x-real-ip") as ClientIpConfig["source"],
    ...(keyId && key ? { signing: { keyId, key } } : {}),
  };
}

export function serverConfig() {
  const {
    RADA_API_BASE_URL: apiUrl,
    RADA_WEB_ORIGIN: origin,
    RADA_SESSION_KEY: secret,
  } = z
    .object({
      RADA_API_BASE_URL: z.string().min(1),
      RADA_WEB_ORIGIN: z.string().min(1),
      RADA_SESSION_KEY: z.string().regex(/^[a-fA-F0-9]{64}$/),
    })
    .parse(process.env);
  if (!apiUrl) {
    throw new Error("Missing RADA_API_BASE_URL");
  }
  if (!URL.canParse(apiUrl)) {
    throw new Error("RADA_API_BASE_URL must be an absolute URL");
  }
  const insecureApi = process.env.NODE_ENV !== "production" || isLoopbackApi(apiUrl);
  validateBaseUrl(apiUrl, insecureApi);
  const clientIp = clientIpConfig(apiUrl);
  if (!origin || new URL(origin).origin !== origin) {
    throw new Error("Invalid RADA_WEB_ORIGIN");
  }
  if (process.env.NODE_ENV === "production" && !origin.startsWith("https://")) {
    throw new Error("RADA_WEB_ORIGIN requires HTTPS");
  }
  if (!secret || !/^[a-fA-F0-9]{64}$/.test(secret)) {
    throw new Error("RADA_SESSION_KEY must contain 64 hex characters");
  }

  return {
    apiUrl,
    clientIp,
    insecureApi,
    origin,
    secret,
  };
}
