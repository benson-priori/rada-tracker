import { z } from "zod";

const BuiltConfigSchema = z.object({
  extra: z.object({ googleMaps: z.object({ ios: z.boolean(), android: z.boolean() }) }),
});

/** Android hands the config over as JSON text, iPhones as an object. */
function readBuiltConfig(raw: unknown): unknown {
  if (typeof raw !== "string") {
    return raw;
  }
  try {
    return JSON.parse(raw);
  } catch {
    return null;
  }
}

export function builtWithMapsKey(raw: unknown, platform: string): boolean {
  const keyed = BuiltConfigSchema.safeParse(readBuiltConfig(raw)).data?.extra.googleMaps;

  return platform === "ios"
    ? keyed?.ios === true
    : platform === "android" && keyed?.android === true;
}
