import { z } from "zod";
export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}
export const ListParamsSchema = z.object({
  limit: z.number().int().min(1).max(100).default(50),
  cursor: z.string().max(1000).optional(),
  q: z.string().trim().max(100).optional(),
  status: z.string().max(40).optional(),
  days: z.number().int().min(1).max(90).optional()
}).strict();
export type ListParams = z.input<typeof ListParamsSchema>;
export function pageQuery(params: ListParams = {}): Record<string, string | number> {
  const parsed = ListParamsSchema.parse(params);
  return Object.fromEntries(Object.entries(parsed).filter(([, value]) => value !== undefined)) as Record<string, string | number>;
}
