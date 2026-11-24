import type { CashHandinOut, PaymentOut } from "@rada/contracts";

export interface RecordCash {
  vehicleId: string;
  day: string;
  amountCents: number;
  note: string;
  version: number | null;
}

/** A hand assignment is `assigned`, never `matched`; the API refuses a trip the vehicle was not on at the time. */
export interface AssignPayment {
  paymentId: string;
  tripId: string;
  reason: string;
}

export interface PaymentCommands {
  recordCash(input: RecordCash): Promise<CashHandinOut>;
  assign(input: AssignPayment): Promise<PaymentOut>;
}
