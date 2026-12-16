import { addDays } from "@rada/format";

export type { CashHandinOut, HesabuRowOut, PaymentOut } from "@rada/contracts";

/** How far back the API takes a cash hand-in; an older day needs a person to look at it. */
export const CASH_DAYS_BACK = 31;

export function takesCash(day: string, today: string): boolean {
  return day <= today && day >= addDays(today, -CASH_DAYS_BACK);
}
