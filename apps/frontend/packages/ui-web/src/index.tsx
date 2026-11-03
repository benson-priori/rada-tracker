import type { Tone } from "@rada/format";
import type { ButtonHTMLAttributes, HTMLAttributes, ReactNode } from "react";

export * from "./charts";
export {
  type CheckpointState,
  checkpointState,
  type MapCheckpoint,
  type MapZone,
  MARKER_STYLE,
  type MarkerState,
  markerState,
  zoneFeatures,
  zoneRing,
} from "./map-data";
export { isWorkspaceSection, scopedPath } from "./navigation";

export function Button({
  className = "",
  type = "button",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type={type} className={`rada-button ${className}`.trim()} {...props} />;
}

export function Panel({ className = "", ...props }: HTMLAttributes<HTMLElement>) {
  return <section className={`rada-panel ${className}`.trim()} {...props} />;
}

export function Metric({
  label,
  value,
  hint,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
}) {
  return (
    <article className="rada-metric">
      <span>{label}</span>
      <strong>{value}</strong>
      {hint ? <small>{hint}</small> : null}
    </article>
  );
}

export function EmptyState({
  title,
  detail,
  action,
}: {
  title: string;
  detail: string;
  action?: ReactNode;
}) {
  return (
    <div className="rada-empty">
      <div className="rada-empty-mark" aria-hidden="true">
        ↗
      </div>
      <h3>{title}</h3>
      <p>{detail}</p>
      {action}
    </div>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="rada-spinner" role="status" aria-label={label}>
      <span className="sr-only">{label}</span>
    </div>
  );
}

export function StatusPill({ status, tone }: { status: string; tone?: Tone }) {
  return (
    <span className={`rada-pill ${tone ?? statusTone(status.toLowerCase())}`}>
      {status.replaceAll("_", " ")}
    </span>
  );
}

function statusTone(state: string): Tone {
  return ["active", "paid", "live", "pass", "resolved", "online", "complete", "closed"].includes(
    state,
  )
    ? "positive"
    : ["overdue", "failed", "rejected", "offline", "cancelled", "locked", "critical"].includes(
          state,
        )
      ? "negative"
      : [
            "pending",
            "scheduled",
            "checks_running",
            "new",
            "trial",
            "waiting",
            "warning",
            "open",
          ].includes(state)
        ? "warning"
        : "neutral";
}

export function PageTitle({
  eyebrow,
  title,
  description,
  children,
}: {
  eyebrow: string;
  title: string;
  description: string;
  children?: ReactNode;
}) {
  return (
    <header className="rada-page-title">
      <div>
        <span>{eyebrow}</span>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      {children ? <div className="rada-page-actions">{children}</div> : null}
    </header>
  );
}

export function Notice({
  children,
  tone = "info",
}: {
  children: ReactNode;
  tone?: "info" | "warning" | "error";
}) {
  return (
    <div className={`rada-notice ${tone}`} role={tone === "error" ? "alert" : "status"}>
      {children}
    </div>
  );
}

export function DetailList({ items }: { items: readonly { label: string; value: ReactNode }[] }) {
  return (
    <dl className="detail-list">
      {items.map((item) => (
        <div key={item.label}>
          <dt>{item.label}</dt>
          <dd>{item.value ?? "Not available"}</dd>
        </div>
      ))}
    </dl>
  );
}
