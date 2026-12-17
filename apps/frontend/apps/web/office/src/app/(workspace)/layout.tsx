import type { ReactNode } from "react";

import Portal from "../../portal";

/** The workspace stays mounted across sections: a link between them re-renders only the page below. */
export default function WorkspaceLayout({ children }: { children: ReactNode }) {
  return <Portal>{children}</Portal>;
}
