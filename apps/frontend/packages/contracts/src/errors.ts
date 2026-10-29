import type { ErrorEnvelope } from "./generated/api";

export type { ErrorEnvelope };

export function parseErrorEnvelope(value: unknown): ErrorEnvelope | null {
  if (typeof value !== "object" || value === null || !("error" in value)) {
    return null;
  }
  const error = value.error;
  if (
    typeof error !== "object" ||
    error === null ||
    !("code" in error) ||
    !("status" in error) ||
    !("request_id" in error)
  ) {
    return null;
  }
  if (
    typeof error.code !== "string" ||
    !/^[a-z0-9_]{1,80}$/.test(error.code) ||
    typeof error.status !== "number" ||
    !Number.isInteger(error.status) ||
    error.status < 400 ||
    error.status > 599 ||
    typeof error.request_id !== "string" ||
    !/^[a-zA-Z0-9_-]{1,80}$/.test(error.request_id)
  ) {
    return null;
  }

  return {
    error: {
      code: error.code,
      status: error.status,
      request_id: error.request_id,
    },
  };
}
