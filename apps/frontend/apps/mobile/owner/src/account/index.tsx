import { brand } from "@rada/design-tokens";
import { createIdentityGateway } from "@rada/identity";
import { installedVersion, useAccountDeletion } from "@rada/native-runtime";
import { NativeAccount, NativeActionRow, NativeDeletionRow, NativePushCard } from "@rada/ui-native";
import { useNavigation } from "@react-navigation/native";
import { KeyRound } from "lucide-react-native";
import { useMemo } from "react";
import { StyleSheet, View } from "react-native";

import { useOwnerSession } from "../context";
import { AlertsSection } from "./alerts-section";
import { SecuritySection } from "./security-section";

export function AccountScreen() {
  const session = useOwnerSession();
  const navigation = useNavigation();
  const deletion = useAccountDeletion(session);
  const identity = useMemo(() => createIdentityGateway(session.http), [session.http]);

  return session.actor ? (
    <NativeAccount
      actor={session.actor}
      demo={session.demo}
      version={installedVersion()}
      loadProfile={identity.profile}
      loadSessions={identity.sessions}
      revokeSession={identity.revoke}
      onLogout={session.logout}
      onTenant={session.selectTenant}
      accessRows={
        <>
          <View style={styles.divider}>
            <NativeActionRow
              icon={KeyRound}
              title="Change PIN"
              subtitle="Confirmed with an email code"
              onPress={() => navigation.navigate("ChangePin")}
            />
          </View>
          <View style={styles.divider}>
            <NativeDeletionRow {...deletion} />
          </View>
        </>
      }
    >
      <SecuritySection />
      <AlertsSection />
      <NativePushCard push={session.push} />
    </NativeAccount>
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
