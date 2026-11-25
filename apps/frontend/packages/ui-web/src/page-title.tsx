"use client";

import type { ReactNode } from "react";
import { createContext, useContext, useEffect, useState } from "react";
import { createPortal } from "react-dom";

export const PageTitleTargetContext = createContext<HTMLElement | null | undefined>(undefined);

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
  const target = useContext(PageTitleTargetContext);
  const [canPortal, setCanPortal] = useState(false);
  const pageTitle = (
    <div className="rada-page-title">
      <div>
        <span>{eyebrow}</span>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
      {children ? <div className="rada-page-actions">{children}</div> : null}
    </div>
  );

  useEffect(() => {
    setCanPortal(true);
  }, []);

  if (!canPortal || !target) {
    return pageTitle;
  }

  return createPortal(pageTitle, target);
}
