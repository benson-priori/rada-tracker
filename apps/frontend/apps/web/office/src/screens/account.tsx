"use client";

import type { Me } from "@rada/contracts";
import { AccountView } from "@rada/ui-web/client";

import type { OfficeServices } from "../services";

export default function Account({ services, actor }: { services: OfficeServices; actor: Me }) {
  return (
    <AccountView
      actor={actor}
      loadProfile={services.identity.profile}
      loadSessions={services.identity.sessions}
      revokeSession={services.identity.revoke}
    />
  );
}
