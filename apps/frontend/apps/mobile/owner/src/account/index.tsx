import { createIdentityGateway } from "@rada/identity";
import { useAccountDeletion } from "@rada/native-runtime";
import { NativeAccount, NativeButton, NativeDeletionCard, NativePushCard } from "@rada/ui-native";
import { useNavigation } from "@react-navigation/native";
import { useMemo } from "react";

import { useOwnerSession } from "../context";
import { useOwnerAccess } from "../navigation";
import { AlertsSection } from "./alerts-section";
import { SecuritySection } from "./security-section";

export function AccountScreen() {
  const session = useOwnerSession();
  const access = useOwnerAccess();
  const navigation = useNavigation();
  const deletion = useAccountDeletion(session);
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
      <SecuritySection />
      <AlertsSection />
      <NativePushCard push={session.push} />
      {access.fleet ? (
        <NativeButton label="Reports" onPress={() => navigation.navigate("Reports")} />
      ) : null}
      <NativeDeletionCard {...deletion} />
    </NativeAccount>
  ) : null;
}
