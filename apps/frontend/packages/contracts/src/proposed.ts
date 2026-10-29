import { z } from "zod";

/** Read models required by the supplied UI; these need completed API agreement. */
export const CustomerSchema = z.object({
  id: z.string().uuid(),
  name: z.string().max(200),
  contact_name: z.string().max(80).nullable(),
  phone_masked: z.string().max(40).nullable(),
  package_code: z.string(),
  vehicle_count: z.number().int().nonnegative(),
  status: z.string(),
  created_at: z.string().datetime({
    offset: true,
  }),
  version: z.number().int().nonnegative(),
});

export const MemberSchema = z.object({
  user_id: z.string().uuid(),
  name: z.string().max(80).nullable(),
  phone_masked: z.string().max(40).nullable(),
  role: z.string(),
  status: z.string(),
  vehicle_scope: z.array(z.string()).nullable(),
  version: z.number().int().nonnegative(),
});

export const AuditEventSchema = z.object({
  id: z.string(),
  at: z.string().datetime({
    offset: true,
  }),
  actor_label: z.string(),
  action: z.string(),
  subject: z.string(),
  request_id: z.string().nullable(),
});

export type Customer = z.infer<typeof CustomerSchema>;

export type Member = z.infer<typeof MemberSchema>;

export type AuditEvent = z.infer<typeof AuditEventSchema>;
