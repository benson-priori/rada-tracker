import { z } from "zod";

export const DeletionRequestStatusSchema = z.enum(["open", "completed", "declined"]);

export const DeletionRequestSchema = z.object({
  id: z.string().uuid(),
  status: DeletionRequestStatusSchema,
  reason: z.string().nullable(),
  requested_at: z.string(),
  due_by: z.string(),
});

export const DeletionRequestInSchema = z
  .object({ reason: z.string().min(1).max(200).optional() })
  .strict();

export const DeletionRequestOpenedSchema = z.object({
  request: DeletionRequestSchema,
  created: z.boolean(),
});

export const MyDeletionRequestSchema = z.object({ request: DeletionRequestSchema.nullable() });

export type DeletionRequest = z.infer<typeof DeletionRequestSchema>;
export type DeletionRequestIn = z.infer<typeof DeletionRequestInSchema>;
export type DeletionRequestOpened = z.infer<typeof DeletionRequestOpenedSchema>;
export type MyDeletionRequest = z.infer<typeof MyDeletionRequestSchema>;
