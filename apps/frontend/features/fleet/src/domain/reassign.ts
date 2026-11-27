export const REASSIGN_REASON_MAX = 200;

export function reassignReasonGiven(reason: string): boolean {
  const given = reason.trim();

  return given.length > 0 && given.length <= REASSIGN_REASON_MAX;
}

/** What staff are told before a vehicle moves fleet, in the order it matters to the fleet losing it. */
export function reassignConsequence(
  plate: string,
  toFleet: string,
  fromFleet: string | null,
): string {
  const leaving = fromFleet ?? "its current fleet";

  return [
    `${plate} moves to ${toFleet}.`,
    "Its tracker moves with it.",
    `Past trips, takings and invoices stay with ${leaving}.`,
    "The open payment target is closed.",
    "This cannot be undone from this screen.",
  ].join(" ");
}
