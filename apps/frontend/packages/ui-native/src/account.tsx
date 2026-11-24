import type { Me, ProfileOut, SessionOut, SessionsOut } from "@rada/contracts";
import { colors } from "@rada/design-tokens";
import { formatDate } from "@rada/format";
import { useNativeMutation, useNativeQuery } from "@rada/native-runtime";
import { memo, type ReactNode, useCallback, useRef, useState } from "react";
import {
  ActivityIndicator,
  Alert,
  FlatList,
  type ListRenderItem,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { NativeError } from "./auth";
import { NativeButton, NativeCard, NativeLabel } from "./controls";

interface NativeAccountProps {
  actor: Me;
  loadProfile: (signal: AbortSignal) => Promise<ProfileOut>;
  loadSessions: (signal: AbortSignal) => Promise<SessionsOut>;
  revokeSession: (id: string) => Promise<void>;
  onLogout: () => Promise<void>;
  onTenant?: (id: string) => Promise<void>;
  demo: boolean;
  children?: ReactNode;
}

const SessionCard = memo(function SessionCard({
  row,
  disabled,
  select,
}: {
  row: SessionOut;
  disabled: boolean;
  select: (row: SessionOut) => void;
}) {
  const open = useCallback(() => select(row), [select, row]);

  return (
    <NativeCard>
      <NativeLabel>{row.kind}</NativeLabel>
      <Text style={styles.name}>{row.device_name ?? row.user_agent ?? "Unnamed device"}</Text>
      <Text style={styles.detail}>Signed in {formatDate(row.created_at)}</Text>
      <Text style={styles.detail}>Last active {formatDate(row.last_seen)}</Text>
      <Text style={styles.detail}>
        {row.trusted_until ? `Trusted until ${formatDate(row.trusted_until)}` : "Not trusted"}
      </Text>
      {row.current ? (
        <Text style={styles.detail}>This session</Text>
      ) : (
        <NativeButton label="Sign out this device" onPress={open} disabled={disabled} />
      )}
    </NativeCard>
  );
});

function MembershipButton({
  id,
  selected,
  index,
  onTenant,
}: {
  id: string;
  selected: boolean;
  index: number;
  onTenant: (id: string) => Promise<void>;
}) {
  const select = useCallback(() => {
    void onTenant(id);
  }, [id, onTenant]);

  return (
    <NativeButton
      label={`Business ${index + 1}${selected ? " · selected" : ""}`}
      disabled={selected}
      onPress={select}
    />
  );
}

export function NativeAccount({
  actor,
  loadProfile,
  loadSessions,
  revokeSession,
  onLogout,
  onTenant,
  demo,
  children,
}: NativeAccountProps) {
  const profile = useNativeQuery(loadProfile);
  const [blocked, setBlocked] = useState(true);
  const [message, setMessage] = useState("");
  const inFlight = useRef(false);
  const sessions = useNativeQuery(
    useCallback(
      async (signal: AbortSignal) => {
        const result = await loadSessions(signal);
        if (!signal.aborted && !inFlight.current) {
          setBlocked(false);
        }

        return result;
      },
      [loadSessions],
    ),
  );
  const mutation = useNativeMutation(revokeSession);
  const { run } = mutation;
  const reloadSessions = sessions.reload;
  const reloadProfile = profile.reload;
  const loadingSessions = sessions.loading;
  const revoke = useCallback(
    async (row: SessionOut) => {
      if (row.current || blocked || loadingSessions || inFlight.current) {
        return;
      }
      inFlight.current = true;
      setBlocked(true);
      setMessage("");
      const result = await run(row.session_id);
      inFlight.current = false;
      if (result.ok) {
        setMessage("Device signed out. Refreshing sessions…");
        reloadSessions();
      } else {
        setMessage("The request was not confirmed. Refresh sessions before another sign-out.");
      }
    },
    [blocked, loadingSessions, reloadSessions, run],
  );
  const select = useCallback(
    (row: SessionOut) => {
      if (row.current || blocked || inFlight.current) {
        return;
      }
      Alert.alert(
        "Sign this device out?",
        `${row.device_name ?? row.user_agent ?? row.kind} will lose access and must sign in again. This session stays signed in.`,
        [
          { text: "Cancel", style: "cancel" },
          {
            text: "Sign out device",
            style: "destructive",
            onPress: () => {
              void revoke(row);
            },
          },
        ],
      );
    },
    [blocked, revoke],
  );
  const refresh = useCallback(() => {
    if (!inFlight.current) {
      setBlocked(true);
      reloadSessions();
      reloadProfile();
    }
  }, [reloadSessions, reloadProfile]);
  const logout = useCallback(() => {
    Alert.alert("Sign out of this phone?", "This phone will lose access until you sign in again.", [
      { text: "Cancel", style: "cancel" },
      {
        text: "Sign out",
        style: "destructive",
        onPress: () => {
          void onLogout();
        },
      },
    ]);
  }, [onLogout]);
  const render: ListRenderItem<SessionOut> = useCallback(
    ({ item }) => <SessionCard row={item} disabled={blocked || mutation.pending} select={select} />,
    [blocked, mutation.pending, select],
  );

  return (
    <SafeAreaView style={styles.safe} edges={["bottom", "left", "right"]}>
      <FlatList
        data={sessions.data?.items ?? []}
        renderItem={render}
        keyExtractor={sessionKey}
        contentContainerStyle={styles.content}
        refreshing={sessions.loading}
        onRefresh={refresh}
        ListHeaderComponent={
          <View style={styles.header}>
            {demo ? (
              <Text style={styles.detail}>SAMPLE DATA · changes stay in this session</Text>
            ) : null}
            <Text accessibilityRole="header" style={styles.title}>
              Your account.
            </Text>
            <NativeButton
              label="Refresh account"
              onPress={refresh}
              disabled={mutation.pending || sessions.loading}
            />
            {profile.loading ? (
              <ActivityIndicator accessibilityLabel="Loading profile" />
            ) : (
              <NativeError error={profile.error} />
            )}
            {profile.data ? (
              <NativeCard>
                <NativeLabel>Profile</NativeLabel>
                <Text style={styles.name}>{profile.data.name ?? "Name not available"}</Text>
                <Text style={styles.detail}>{profile.data.phone ?? "Phone not available"}</Text>
                <Text style={styles.detail}>{profile.data.email ?? "Email not available"}</Text>
                <Text style={styles.detail}>
                  Member since {formatDate(profile.data.created_at)}
                </Text>
                <Text style={styles.detail}>
                  Password: {profile.data.has_password ? "Configured" : "Not configured"}
                </Text>
                <Text style={styles.detail}>
                  Authenticator: {profile.data.has_totp ? "Configured" : "Not configured"}
                </Text>
              </NativeCard>
            ) : null}
            <NativeCard>
              <NativeLabel>Access</NativeLabel>
              <Text style={styles.name}>{actor.role ?? actor.kind}</Text>
              <Text style={styles.detail}>{actor.memberships.length} business memberships</Text>
              <Text style={styles.detail}>
                {actor.stepped_up_until
                  ? `Additional verification until ${formatDate(actor.stepped_up_until)}`
                  : "Additional verification requested when needed"}
              </Text>
              <Text style={styles.detail}>
                {actor.cooling_until
                  ? `Cooling period until ${formatDate(actor.cooling_until)}`
                  : "No cooling period reported"}
              </Text>
              {onTenant && actor.memberships.length > 1
                ? actor.memberships.map((membership, index) => (
                    <MembershipButton
                      key={membership.tenant_id}
                      id={membership.tenant_id}
                      selected={membership.tenant_id === actor.tenant_id}
                      index={index}
                      onTenant={onTenant}
                    />
                  ))
                : null}
            </NativeCard>
            {children}
            <Text accessibilityRole="header" style={styles.name}>
              Where you are signed in
            </Text>
            {message ? (
              <Text accessibilityRole="alert" style={styles.detail}>
                {message}
              </Text>
            ) : null}
            <NativeError error={mutation.error} />
            <NativeError error={sessions.error} />
          </View>
        }
        ListEmptyComponent={
          <View>
            {sessions.loading ? (
              <ActivityIndicator accessibilityLabel="Loading sessions" />
            ) : !sessions.error ? (
              <Text style={styles.detail}>
                No sessions returned. Refresh to check your sign-ins.
              </Text>
            ) : null}
          </View>
        }
        ListFooterComponent={
          <NativeButton
            label={demo ? "Reload sample workspace" : "Sign out"}
            onPress={logout}
            disabled={mutation.pending}
          />
        }
      />
    </SafeAreaView>
  );
}

const sessionKey = (row: SessionOut) => row.session_id;
const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.ground },
  content: { padding: 20, gap: 14 },
  header: { gap: 14 },
  title: { color: colors.night, fontSize: 28, fontWeight: "700" },
  name: { color: colors.ink, fontSize: 18, fontWeight: "600", marginVertical: 6 },
  detail: { color: colors.muted, fontSize: 13, lineHeight: 21, marginVertical: 4 },
});
