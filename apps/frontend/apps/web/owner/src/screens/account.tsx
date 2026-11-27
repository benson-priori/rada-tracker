"use client";

import { can } from "@rada/access";
import type { Me } from "@rada/contracts";
import { AccountView } from "@rada/ui-web/client";

import type { OwnerServices } from "../services";
import { OwnershipPanel } from "./ownership-transfer";
import { PhoneChange } from "./phone-change";

/** The phone change shows with `phone_change`, a permission in the active business; the API checks it again.
 * The ownership hand-over is for the fleet's owner only; the API checks that too. */
export default function Account({ services, actor }: { services: OwnerServices; actor: Me }) {
  return (
    <>
      <AccountView
        actor={actor}
        loadProfile={services.identity.profile}
        loadSessions={services.identity.sessions}
        revokeSession={services.identity.revoke}
        phoneChange={
          can(actor, "phone_change")
            ? (onChanged) => <PhoneChange services={services} onChanged={onChanged} />
            : undefined
        }
      />
      {actor.role === "owner" ? <OwnershipPanel services={services} /> : null}
    </>
  );
}
