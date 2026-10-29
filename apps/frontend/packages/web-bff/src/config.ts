import { validateBaseUrl } from "@rada/api-client";
import { z } from "zod";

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
  validateBaseUrl(apiUrl, process.env.NODE_ENV !== "production");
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
    origin,
    secret,
  };
}
