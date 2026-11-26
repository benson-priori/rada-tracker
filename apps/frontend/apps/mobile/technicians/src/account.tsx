import { brand } from "@rada/design-tokens";
import { createIdentityGateway } from "@rada/identity";
import { useAccountDeletion } from "@rada/native-runtime";
import { NativeAccount, NativeDeletionRow } from "@rada/ui-native";
import { useMemo } from "react";
import { StyleSheet, View } from "react-native";

import { useTechnicianSession } from "./context";

export function AccountScreen() {
  const session = useTechnicianSession();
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
      accessRows={
        <View style={styles.divider}>
          <NativeDeletionRow {...deletion} />
        </View>
      }
    />
  ) : null;
}

const styles = StyleSheet.create({
  divider: {
    marginTop: 6,
    paddingTop: 10,
    borderTopWidth: 1,
    borderTopColor: brand.line,
  },
});
