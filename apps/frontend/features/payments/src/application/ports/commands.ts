import type { PaymentsCashHandin } from "@rada/contracts";

export interface RecordCash {
  vehicleId: string;
  day: string;
  amountCents: number;
  note: string;
  version: number | null;
}

export interface PaymentCommands {
  recordCash(input: RecordCash): Promise<PaymentsCashHandin>;
}
