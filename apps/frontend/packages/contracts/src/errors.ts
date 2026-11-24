import type { ErrorEnvelope, FieldError } from "./generated/api";

export type { ErrorEnvelope, FieldError };

const MAX_FIELDS = 20;

/** Each refused field as the API names it, such as `body.text` with the rule it breaks; anything else is dropped. */
function fieldErrors(value: unknown): FieldError[] {
  if (!Array.isArray(value)) {
    return [];
  }

  return value
    .slice(0, MAX_FIELDS)
    .filter(
      (item: unknown): item is FieldError =>
        typeof item === "object" &&
        item !== null &&
        "path" in item &&
        "type" in item &&
        typeof item.path === "string" &&
        /^[a-zA-Z0-9_.]{1,120}$/.test(item.path) &&
        typeof item.type === "string" &&
        /^[a-z0-9_]{1,80}$/.test(item.type),
    )
    .map(({ path, type }) => ({ path, type }));
}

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
  const fields = "fields" in error ? fieldErrors(error.fields) : [];

  return {
    error: {
      code: error.code,
      status: error.status,
      request_id: error.request_id,
      ...(fields.length ? { fields } : {}),
    },
  };
}
