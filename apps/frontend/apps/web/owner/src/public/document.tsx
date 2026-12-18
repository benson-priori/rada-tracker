import "./document.css";

import Link from "next/link";
import type { ReactNode } from "react";

const approved = false;

const pages = [
  { href: "/privacy", label: "Privacy" },
  { href: "/terms", label: "Terms" },
  { href: "/support", label: "Support" },
  { href: "/delete-account", label: "Delete your account" },
] as const;

export function PublicDocument({ title, children }: { title: string; children: ReactNode }) {
  return (
    <main className="legal-page">
      <header className="legal-header">
        <strong>Rada</strong>
        <nav aria-label="Rada information">
          {pages.map((page) => (
            <Link key={page.href} href={page.href}>
              {page.label}
            </Link>
          ))}
        </nav>
      </header>
      {approved ? null : (
        <p className="legal-draft" role="note">
          Draft: this page has not been approved yet and may change.
        </p>
      )}
      <article className="legal-article">
        <h1>{title}</h1>
        {children}
      </article>
      <footer className="legal-footer">
        Contact: <a href="mailto:maina@veripay.co.ke">maina@veripay.co.ke</a>,{" "}
        <a href="tel:+254724455511">+254 724 455 511</a>.
      </footer>
    </main>
  );
}
