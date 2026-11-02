"use client";

import type { Me } from "@rada/contracts";
import { AccountView } from "@rada/ui-web/client";

import type { OwnerServices } from "../services";
import { PhoneChange } from "./phone-change";

/** The phone change shows with `phone_change`, a permission in the active business; the API checks it again. */
export default function Account({ services, actor }: { services: OwnerServices; actor: Me }) {
  return (
    <AccountView
      actor={actor}
      loadProfile={services.identity.profile}
      loadSessions={services.identity.sessions}
      revokeSession={services.identity.revoke}
      phoneChange={
        actor.permissions.includes("phone_change")
          ? (onChanged) => <PhoneChange services={services} onChanged={onChanged} />
          : undefined
      }
    />
  );
}
