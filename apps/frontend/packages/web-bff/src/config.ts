import { validateBaseUrl } from "@rada/api-client";
export function serverConfig() {
  const apiUrl = process.env.RADA_API_BASE_URL;
  const origin = process.env.RADA_WEB_ORIGIN;
  const secret = process.env.RADA_SESSION_KEY;
  if (!apiUrl) throw new Error("Missing RADA_API_BASE_URL");
  if (!URL.canParse(apiUrl)) throw new Error("RADA_API_BASE_URL must be an absolute URL");
  validateBaseUrl(apiUrl, process.env.NODE_ENV !== "production");
  if (!origin || new URL(origin).origin !== origin) throw new Error("Invalid RADA_WEB_ORIGIN");
  if (process.env.NODE_ENV === "production" && !origin.startsWith("https://")) throw new Error("RADA_WEB_ORIGIN requires HTTPS");
  if (!secret || !/^[a-fA-F0-9]{64}$/.test(secret)) throw new Error("RADA_SESSION_KEY must contain 64 hex characters");
  return {
    apiUrl,
    origin,
    secret
  };
}
