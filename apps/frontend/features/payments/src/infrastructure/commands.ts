import type { ApiTransport } from "@rada/api-client";
import {
  CashHandinOutSchema,
  type ListParams,
  MinorUnits,
  numberedPage,
  operationPath,
  PaymentOutSchema,
  PaymentsOutSchema,
} from "@rada/contracts";
import { z } from "zod";

import type { PaymentCommands } from "../application/ports/commands";
const CashInput = z
  .object({
    vehicleId: z.string().uuid(),
    day: z.iso.date(),
    amountCents: MinorUnits,
    note: z.string().trim().max(200),
    version: z.number().int().positive().nullable(),
  })
  .strict();
const AssignInput = z
  .object({
    paymentId: z.string().uuid(),
    tripId: z.string().uuid(),
    reason: z.string().trim().min(1).max(200),
  })
  .strict();

export function createPaymentCommands(http: ApiTransport): PaymentCommands {
  return {
    assign: (raw) => {
      const input = AssignInput.parse(raw);

      return http.request(
        operationPath("assignPayment", {
          paymentId: input.paymentId,
        }),
        PaymentOutSchema,
        {
          method: "POST",
          body: {
            trip_id: input.tripId,
            reason: input.reason,
          },
        },
      );
    },
    recordCash: (raw) => {
      const input = CashInput.parse(raw);

      return http.request(
        operationPath("cashHandin", {
          vehicleId: input.vehicleId,
        }),
        CashHandinOutSchema,
        {
          method: "PUT",
          query: {
            day: input.day,
          },
          body: {
            amount_cents: input.amountCents,
            note: input.note || null,
            version: input.version,
          },
        },
      );
    },
  };
}

export function createUnmatchedPaymentsGateway(http: ApiTransport) {
  return {
    async list(params: ListParams = {}, signal?: AbortSignal) {
      const limit = params.limit ?? 100;
      const response = await http.request(operationPath("unmatched"), PaymentsOutSchema, {
        query: {
          limit,
          ...(params.offset ? { offset: params.offset } : {}),
          ...(params.q ? { q: params.q } : {}),
        },
        ...(signal
          ? {
              signal,
            }
          : {}),
      });

      return numberedPage(response.items, response.total);
    },
  };
}

export function createCashReadGateway(http: ApiTransport) {
  return {
    current: (vehicleId: string, day: string, signal?: AbortSignal) =>
      http.request(
        operationPath("cashGet", {
          vehicleId: z.string().uuid().parse(vehicleId),
        }),
        CashHandinOutSchema.nullable(),
        {
          query: {
            day: z.iso.date().parse(day),
          },
          ...(signal
            ? {
                signal,
              }
            : {}),
        },
      ),
  };
}
