import { z } from "zod";

export const Uuid = z.string().uuid();

export const IsoDateTime = z.string().datetime({
  offset: true,
});

export const MinorUnits = z
  .number()
  .int()
  .safe()
  .min(0)
  .max(10 ** 13);

export const PhoneE164 = z.string().regex(/^\+[1-9]\d{7,14}$/);

// Spelled out, not `\s`: Python's and JavaScript's `\s` differ, and phones.py uses this same list.
const PHONE_SEPARATORS =
  /[\t\n\v\f\r \u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff\-().]/g;
const KENYAN_MOBILE = /^\+254[17]\d{8}$/;

// Mirrors the API's `rada/identity/phones.py`; both pass `vectors/phones.json`.
export function normaliseKenyanPhone(value: string): string | null {
  const raw = value.replace(PHONE_SEPARATORS, "");
  const digits = raw.startsWith("+")
    ? raw.slice(1)
    : raw.startsWith("00")
      ? raw.slice(2)
      : raw.startsWith("0") && raw.length === 10
        ? `254${raw.slice(1)}`
        : /^[71]/.test(raw) && raw.length === 9
          ? `254${raw}`
          : raw;
  const phone = `+${digits}`;

  return KENYAN_MOBILE.test(phone) ? phone : null;
}

export const EmailAddress = z.string().trim().toLowerCase().email().max(254);

export function normaliseEmail(value: string): string | null {
  const parsed = EmailAddress.safeParse(value);

  return parsed.success ? parsed.data : null;
}

export const VerificationCode = z.string().regex(/^\d{6}$/);

/** Which app a sign-in is for. The API sends a code only to an account that can use it, and emails anyone else a
 * notice instead, so the screen reads the same either way. */
export const SignInApp = z.enum(["owner", "fundi"]);
export type SignInApp = z.infer<typeof SignInApp>;

export const OtpSendInputSchema = z
  .object({
    email: EmailAddress,
    app: SignInApp.optional(),
  })
  .strict();

export const WebOtpInputSchema = z
  .object({
    email: EmailAddress,
    code: VerificationCode,
  })
  .strict();

export const OtpVerifyInputSchema = z
  .object({
    email: EmailAddress,
    code: VerificationCode,
    client: z.enum(["web", "mobile"]),
    app: SignInApp.optional(),
    trusted: z.literal(false),
    device_id: Uuid.optional(),
    device_secret: z
      .string()
      .regex(/^rada_ds_[A-Za-z0-9_-]{43}$/)
      .optional(),
  })
  .strict()
  .refine((value) => value.client !== "mobile" || Boolean(value.device_id && value.device_secret), {
    message: "A mobile login requires enrolled device credentials",
  });

export const StaffLoginInputSchema = z
  .object({
    email: EmailAddress,
    password: z.string().min(1).max(128),
  })
  .strict();

export const StaffCodeInputSchema = z
  .object({
    code: VerificationCode,
  })
  .strict();

export const StaffTotpInputSchema = z
  .object({
    login_token: z.string().regex(/^rada_lt_[A-Za-z0-9_-]{43}$/),
    code: VerificationCode,
  })
  .strict();

export const AcceptedSchema = z.object({
  status: z.literal("sent_if_registered"),
});

export const OtpSentSchema = AcceptedSchema.extend({
  code: VerificationCode.nullable().optional(),
});

export const TokenPairSchema = z.object({
  access_token: z.string().regex(/^rada_at_[A-Za-z0-9_-]{43}$/),
  refresh_token: z.string().regex(/^rada_rt_[A-Za-z0-9_-]{43}$/),
  token_type: z.literal("Bearer"),
  expires_in: z.number().int().positive().max(3600),
  session_id: Uuid,
  kind: z.enum(["web", "mobile", "staff"]),
  new_device: z.boolean(),
});

export const PendingStaffLoginSchema = z.object({
  login_token: z.string().regex(/^rada_lt_[A-Za-z0-9_-]{43}$/),
  expires_in: z.number().int().positive().max(600),
  totp_required: z.literal(true),
  code: VerificationCode.nullable().optional(),
});

/** A password-only staff user's sign-in: the session itself, with no email code step. */
export const StaffSignedInSchema = TokenPairSchema.extend({
  totp_required: z.literal(false),
});

export const StaffLoginStartSchema = z.discriminatedUnion("totp_required", [
  PendingStaffLoginSchema,
  StaffSignedInSchema,
]);

export const ActorKindSchema = z.enum(["owner_user", "technician", "staff", "support_grant"]);

export const MeSchema = z.object({
  user_id: Uuid,
  kind: ActorKindSchema,
  kinds: z.array(ActorKindSchema).default([]),
  role: z.string().max(80).nullable(),
  tenant_id: Uuid.nullable(),
  memberships: z.array(
    z.object({
      tenant_id: Uuid,
      role: z.string().max(80),
      vehicle_scope: z.array(z.string().max(12)).nullable(),
    }),
  ),
  permissions: z.array(z.string().max(80)),
  stepped_up_until: IsoDateTime.nullable(),
  cooling_until: IsoDateTime.nullable(),
  device_id: Uuid.nullable(),
});

export const PinCode = z.string().regex(/^[0-9]{4}$/);

// Mirrors the API's `rada/identity/pins.py`; both pass `vectors/pins.json`. Easy: every step +1 or every step -1
// (wrapping 9 to 0), the first pair repeated (0000, 1212), or a year 1900 to 2099.
export function isEasyPin(pin: string): boolean {
  const digits = [...pin].map(Number);
  const steps = new Set(digits.slice(1).map((digit, i) => (digit - (digits[i] ?? 0) + 10) % 10));
  const year = Number(pin) >= 1900 && Number(pin) <= 2099;

  return (
    (steps.size === 1 && (steps.has(1) || steps.has(9))) || pin.slice(0, 2) === pin.slice(2) || year
  );
}

const DeviceSecret = z.string().regex(/^rada_ds_[A-Za-z0-9_-]{43}$/);

/** The first PIN of a user, from their own phone's session; a user who has one changes it by email code. */
export const PinSetInputSchema = z
  .object({
    pin: PinCode,
  })
  .strict();

export const PinStatusSchema = z.object({
  set: z.boolean(),
});

/** A PIN sign-in on an enrolled phone: `401 invalid_pin`, then `429 pin_locked` with Retry-After. */
export const PinVerifyInputSchema = z
  .object({
    device_id: Uuid,
    device_secret: DeviceSecret,
    pin: PinCode,
  })
  .strict();

/** A new PIN by email code on an enrolled phone; the user's other phones are signed out. */
export const PinResetInputSchema = z
  .object({
    email: EmailAddress,
    code: VerificationCode,
    device_id: Uuid,
    device_secret: DeviceSecret,
    pin: PinCode,
  })
  .strict();

export const PinResetSchema = TokenPairSchema.extend({
  others_signed_out: z.number().int().min(0),
});

export type PinStatus = z.infer<typeof PinStatusSchema>;

export type PinReset = z.infer<typeof PinResetSchema>;

export const SessionTokensSchema = z.object({
  version: z.literal(1),
  pair: TokenPairSchema,
  accessExpiresAt: z.number().int().positive(),
  locked: z.boolean().optional(),
});

export const DeviceCredentialsSchema = z.object({
  email: EmailAddress,
  device_id: Uuid,
  device_secret: z.string().regex(/^rada_ds_[A-Za-z0-9_-]{43}$/),
  status: z.enum(["active", "pending"]),
});

export type DeviceCredentials = z.infer<typeof DeviceCredentialsSchema>;

export const SessionInfoSchema = z.object({
  session_id: Uuid,
  kind: z.string(),
  device_id: Uuid.nullable(),
  device_name: z.string().nullable(),
  created_at: IsoDateTime,
  last_seen: IsoDateTime,
  trusted_until: IsoDateTime.nullable(),
  user_agent: z.string().nullable(),
  current: z.boolean(),
});

export const SessionsSchema = z.object({
  items: z.array(SessionInfoSchema),
});

export type ActorKind = z.infer<typeof ActorKindSchema>;
export type Me = z.infer<typeof MeSchema>;

export type TokenPair = z.infer<typeof TokenPairSchema>;

export type PendingStaffLogin = z.infer<typeof PendingStaffLoginSchema>;

export type StaffLoginStart = z.infer<typeof StaffLoginStartSchema>;

export type SessionTokens = z.infer<typeof SessionTokensSchema>;

export function pageSchema<T extends z.ZodType>(item: T) {
  return z.object({
    items: z.array(item).max(200),
    next_cursor: z.string().max(1000).nullable(),
  });
}
