import { type DeletionRequest } from "@rada/contracts";

export type DeletionStage = "idle" | "confirming" | "sending";

export const DELETION_CONSEQUENCES = [
  "You are signed out on every phone straight away.",
  "Rada staff finish the deletion within 30 days: your name, phone number, PIN and devices are erased.",
  "Payment and billing records are kept as the law requires, without your name or phone number.",
] as const;

const day = (iso: string) =>
  new Date(iso).toLocaleDateString("en-KE", { day: "numeric", month: "long", year: "numeric" });

export function openRequestText(request: DeletionRequest) {
  return `Deletion requested on ${day(request.requested_at)}. We will finish by ${day(request.due_by)}.`;
}

export function deletionView(request: DeletionRequest | null, stage: DeletionStage) {
  if (request?.status === "open") {
    return { kind: "requested", text: openRequestText(request) } as const;
  }
  if (stage === "idle") {
    return { kind: "offer", action: "Delete my account" } as const;
  }

  return {
    kind: "confirm",
    title: "Delete your Rada account?",
    lines: DELETION_CONSEQUENCES,
    confirm: stage === "sending" ? "Requesting…" : "Yes, delete my account",
    busy: stage === "sending",
  } as const;
}
