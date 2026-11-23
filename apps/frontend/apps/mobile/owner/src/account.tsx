import { createIdentityGateway } from "@rada/identity";
import { NativeAccount, NativePushCard } from "@rada/ui-native";
import { useMemo } from "react";

import { useOwnerSession } from "./context";

export function AccountScreen() {
  const session = useOwnerSession();
  const identity = useMemo(() => createIdentityGateway(session.http), [session.http]);

  return session.actor ? (
    <NativeAccount
      actor={session.actor}
      demo={session.demo}
      loadProfile={identity.profile}
      loadSessions={identity.sessions}
      revokeSession={identity.revoke}
      onLogout={session.logout}
      onTenant={session.selectTenant}
    >
      <NativePushCard push={session.push} />
    </NativeAccount>
  ) : null;
}
