"use client";

import type { Me } from "@rada/contracts";
import { AccountView } from "@rada/ui-web/client";

import type { OwnerServices } from "../services";

export default function Account({ services, actor }: { services: OwnerServices; actor: Me }) {
  return (
    <AccountView
      actor={actor}
      loadProfile={services.identity.profile}
      loadSessions={services.identity.sessions}
      revokeSession={services.identity.revoke}
    />
  );
}
