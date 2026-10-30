import { createIdentityGateway } from "@rada/identity";
import { NativeAccount } from "@rada/ui-native";
import { useMemo } from "react";

import { useTechnicianSession } from "./context";

export function AccountScreen() {
  const session = useTechnicianSession();
  const identity = useMemo(() => createIdentityGateway(session.http), [session.http]);

  return session.actor ? (
    <NativeAccount
      actor={session.actor}
      demo={session.demo}
      loadProfile={identity.profile}
      loadSessions={identity.sessions}
      revokeSession={identity.revoke}
      onLogout={session.logout}
    />
  ) : null;
}
