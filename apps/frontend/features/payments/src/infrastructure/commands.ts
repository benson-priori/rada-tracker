import { operationPath, pageQuery, type ListParams } from "@rada/contracts";
import { z } from "zod";
import { PaymentsCashHandinSchema, PaymentsPaymentSchema, MinorUnits, pageSchema } from "@rada/contracts";
import type { ApiTransport } from "@rada/api-client";
import type { PaymentCommands } from "../application/ports/commands";
const CashInput = z.object({
  vehicleId: z.string().uuid(),
  day: z.iso.date(),
  amountCents: MinorUnits,
  note: z.string().trim().max(200),
  version: z.number().int().nonnegative().nullable()
}).strict();
export function createPaymentCommands(http: ApiTransport): PaymentCommands {
  return {
    recordCash: raw => {
      const input = CashInput.parse(raw);
      return http.request(operationPath("cashHandin", {
        vehicleId: input.vehicleId
      }), PaymentsCashHandinSchema, {
        method: "PUT",
        body: {
          operating_day: input.day,
          amount_cents: input.amountCents,
          note: input.note || null,
          version: input.version
        }
      });
    }
  };
}
export function createUnmatchedPaymentsGateway(http: ApiTransport) {
  return {
    list: (params: ListParams = {}, signal?: AbortSignal) => http.request(operationPath("unmatched"), pageSchema(PaymentsPaymentSchema), {
      query: pageQuery(params),
      ...(signal ? {
        signal
      } : {})
    })
  };
}
export function createCashReadGateway(http: ApiTransport) {
  return {
    current: (vehicleId: string, day: string, signal?: AbortSignal) => http.request(operationPath("cashGet", {
      vehicleId: z.string().uuid().parse(vehicleId)
    }), PaymentsCashHandinSchema.nullable(), {
      query: {
        operating_day: z.iso.date().parse(day)
      },
      ...(signal ? {
        signal
      } : {})
    })
  };
}
