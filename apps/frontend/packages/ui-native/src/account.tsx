import type { Me, ProfileOut, SessionOut, SessionsOut } from "@rada/contracts";
import { brand } from "@rada/design-tokens";
import { formatDate } from "@rada/format";
import { useNativeMutation, useNativeQuery } from "@rada/native-runtime";
import {
  BriefcaseBusiness,
  type LucideIcon,
  Monitor,
  ShieldCheck,
  Smartphone,
} from "lucide-react-native";
import { memo, type ReactNode, useCallback, useRef, useState } from "react";
import {
  ActivityIndicator,
  Alert,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { NativeError } from "./auth";
import { NativeButton, NativeCard, RefreshIcon } from "./controls";

interface NativeAccountProps {
  actor: Me;
  loadProfile: (signal: AbortSignal) => Promise<ProfileOut>;
  loadSessions: (signal: AbortSignal) => Promise<SessionsOut>;
  revokeSession: (id: string) => Promise<void>;
  onLogout: () => Promise<void>;
  onTenant?: (id: string) => Promise<void>;
  demo: boolean;
  /** The installed app's version, shown under the sign-out button. */
  version?: string | null;
  accessRows?: ReactNode;
  children?: ReactNode;
}

function initialsOf(name: string | null | undefined, email: string | null | undefined): string {
  const source = (name ?? email ?? "R").trim();
  const parts = source.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0]?.[0] ?? ""}${parts[1]?.[0] ?? ""}`.toUpperCase();
  }

  return source.slice(0, 2).toUpperCase();
}

function SectionHeader({
  title,
  badge,
  badgeTone = "muted",
}: {
  title: string;
  badge?: string;
  badgeTone?: "live" | "muted";
}) {
  return (
    <View style={styles.sectionHead}>
      <Text style={styles.sectionTitle}>{title}</Text>
      {badge ? (
        <Text style={[styles.sectionBadge, badgeTone === "live" && styles.sectionBadgeLive]}>
          {badge}
        </Text>
      ) : null}
    </View>
  );
}

function IconCircle({ bg, fg, icon: Icon }: { bg: string; fg: string; icon: LucideIcon }) {
  return (
    <View style={[styles.iconCircle, { backgroundColor: bg }]}>
      <Icon color={fg} size={16} strokeWidth={2.2} />
    </View>
  );
}

const SessionRow = memo(function SessionRow({
  row,
  disabled,
  select,
  isFirst,
}: {
  row: SessionOut;
  disabled: boolean;
  select: (row: SessionOut) => void;
  isFirst: boolean;
}) {
  const open = useCallback(() => select(row), [select, row]);

  return (
    <View style={[styles.sessionRow, !isFirst && styles.rowDivider]}>
      <IconCircle
        bg={row.current ? brand.liveSoft : brand.navySoft}
        fg={row.current ? brand.live : brand.navy}
        icon={row.kind === "mobile" ? Smartphone : Monitor}
      />
      <View style={styles.sessionBody}>
        <View style={styles.sessionTitleRow}>
          <Text style={styles.rowTitle} numberOfLines={1}>
            {row.device_name ?? row.user_agent ?? "Unnamed device"}
          </Text>
          {row.current ? (
            <View style={styles.currentPill}>
              <Text style={styles.currentPillText}>● This device</Text>
            </View>
          ) : null}
        </View>
        <Text style={styles.rowSub} numberOfLines={1}>
          Active {formatDate(row.last_seen)}
          {row.trusted_until ? ` · Trusted` : ""}
        </Text>
      </View>
      {!row.current ? (
        <Pressable
          accessibilityRole="button"
          disabled={disabled}
          onPress={open}
          style={[styles.signOutChip, disabled && styles.disabled]}
        >
          <Text style={styles.signOutChipText}>Sign out</Text>
        </Pressable>
      ) : null}
    </View>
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
  version,
  accessRows,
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
  const sessionItems = sessions.data?.items ?? [];
  const otherSessions = sessionItems.filter((row) => !row.current);
  const signOutAllOthers = useCallback(() => {
    if (!otherSessions.length || blocked || loadingSessions || inFlight.current) {
      return;
    }
    Alert.alert(
      "Sign out all other devices?",
      `This will end ${otherSessions.length} active session${otherSessions.length === 1 ? "" : "s"} while keeping this device signed in.`,
      [
        { text: "Cancel", style: "cancel" },
        {
          text: "Sign Out All",
          style: "destructive",
          onPress: () => {
            void (async () => {
              inFlight.current = true;
              setBlocked(true);
              setMessage("");
              for (const row of otherSessions) {
                await run(row.session_id);
              }
              inFlight.current = false;
              setMessage("Signed out of all other devices.");
              reloadSessions();
            })();
          },
        },
      ],
    );
  }, [otherSessions, blocked, loadingSessions, run, reloadSessions]);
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

  return (
    <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
      <View style={styles.stickyHeader}>
        <View style={styles.headerSpacer} />
        <Text accessibilityRole="header" style={styles.stickyTitle}>
          Account
        </Text>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Refresh account"
          disabled={mutation.pending || sessions.loading}
          onPress={refresh}
          style={[styles.refreshBtn, (mutation.pending || sessions.loading) && styles.disabled]}
        >
          <RefreshIcon color={brand.navy} size={15} />
        </Pressable>
      </View>

      <ScrollView contentContainerStyle={styles.content}>
        {demo ? (
          <Text style={styles.rowSub}>SAMPLE DATA · changes stay in this session</Text>
        ) : null}
        {profile.loading ? (
          <ActivityIndicator accessibilityLabel="Loading profile" color={brand.navy} />
        ) : (
          <NativeError error={profile.error} />
        )}

        <NativeCard>
          <View style={styles.profileTop}>
            <View style={styles.avatarWrap}>
              <View style={styles.avatar}>
                <Text style={styles.avatarText}>
                  {initialsOf(profile.data?.name, profile.data?.email)}
                </Text>
              </View>
              <View style={styles.verifiedDot}>
                <Text style={styles.verifiedCheck}>✓</Text>
              </View>
            </View>
            <View style={styles.profileMeta}>
              <Text style={styles.profileName} numberOfLines={1}>
                {profile.data?.name ?? "Rada member"}
              </Text>
              <Text style={styles.rowSub} numberOfLines={1}>
                {profile.data?.email ?? "Email not set"}
              </Text>
              <View style={styles.pillRow}>
                {profile.data?.phone ? (
                  <View style={styles.metaPill}>
                    <Text style={styles.metaPillText}>{profile.data.phone}</Text>
                  </View>
                ) : null}
                <View style={styles.rolePill}>
                  <Text style={styles.rolePillText}>{actor.role ?? actor.kind}</Text>
                </View>
              </View>
            </View>
          </View>
          {profile.data ? (
            <View style={styles.profileFoot}>
              <Text style={styles.rowSub}>Member since {formatDate(profile.data.created_at)}</Text>
              <Text style={styles.rowSub}>
                {actor.memberships.length}{" "}
                {actor.memberships.length === 1 ? "business" : "businesses"}
              </Text>
            </View>
          ) : null}
        </NativeCard>

        <SectionHeader title="ACCESS" />
        <NativeCard>
          <View style={styles.infoRow}>
            <IconCircle bg={brand.navySoft} fg={brand.navy} icon={BriefcaseBusiness} />
            <View style={styles.sessionBody}>
              <Text style={styles.rowTitle}>Workspace role</Text>
              <Text style={styles.rowSub}>
                {actor.memberships.length}{" "}
                {actor.memberships.length === 1 ? "business" : "businesses"}
              </Text>
            </View>
            <View style={styles.rolePill}>
              <Text style={styles.rolePillText}>{actor.role ?? actor.kind}</Text>
            </View>
          </View>
          <View style={[styles.infoRow, styles.rowDivider]}>
            <IconCircle bg={brand.cream} fg={brand.orange} icon={ShieldCheck} />
            <View style={styles.sessionBody}>
              <Text style={styles.rowTitle}>Verification</Text>
              <Text style={styles.rowSub}>
                {actor.stepped_up_until
                  ? `Verified until ${formatDate(actor.stepped_up_until)}`
                  : "Confirmed by email code when needed"}
              </Text>
            </View>
          </View>
          {accessRows}
          {onTenant && actor.memberships.length > 1 ? (
            <View style={[styles.memberships, styles.rowDivider]}>
              {actor.memberships.map((membership, index) => (
                <MembershipButton
                  key={membership.tenant_id}
                  id={membership.tenant_id}
                  selected={membership.tenant_id === actor.tenant_id}
                  index={index}
                  onTenant={onTenant}
                />
              ))}
            </View>
          ) : null}
        </NativeCard>

        {children}

        <SectionHeader title="WHERE YOU ARE SIGNED IN" badge={`${sessionItems.length} active`} />
        {message ? (
          <Text accessibilityRole="alert" style={styles.rowSub}>
            {message}
          </Text>
        ) : null}
        <NativeError error={mutation.error} />
        <NativeError error={sessions.error} />
        <NativeCard>
          {sessions.loading && !sessionItems.length ? (
            <ActivityIndicator accessibilityLabel="Loading sessions" color={brand.navy} />
          ) : sessionItems.length ? (
            <>
              {sessionItems.map((row, index) => (
                <SessionRow
                  key={row.session_id}
                  row={row}
                  isFirst={index === 0}
                  disabled={blocked || mutation.pending}
                  select={select}
                />
              ))}
              {otherSessions.length > 0 ? (
                <View style={styles.signOutAllWrap}>
                  <Pressable
                    accessibilityRole="button"
                    disabled={blocked || mutation.pending}
                    onPress={signOutAllOthers}
                    style={[styles.signOutAllBtn, (blocked || mutation.pending) && styles.disabled]}
                  >
                    <Text style={styles.signOutAllText}>Sign out all other devices</Text>
                  </Pressable>
                </View>
              ) : null}
            </>
          ) : !sessions.error ? (
            <Text style={styles.rowSub}>No sessions returned. Refresh to check your sign-ins.</Text>
          ) : null}
        </NativeCard>

        <Pressable
          accessibilityRole="button"
          disabled={mutation.pending}
          onPress={logout}
          style={[styles.logoutBtn, mutation.pending && styles.disabled]}
        >
          <Text style={styles.logoutText}>
            {demo ? "Reload sample workspace" : "Sign out of this phone"}
          </Text>
        </Pressable>
        {version ? <Text style={styles.version}>App version {version}</Text> : null}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: brand.cream },
  version: { color: brand.muted, fontSize: 13, textAlign: "center" },
  stickyHeader: {
    height: 48,
    paddingHorizontal: 14,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    backgroundColor: brand.paper,
    borderBottomWidth: 1,
    borderBottomColor: brand.line,
  },
  headerSpacer: { width: 32 },
  stickyTitle: { color: brand.navy, fontSize: 17, fontWeight: "700" },
  refreshBtn: {
    width: 32,
    height: 32,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: brand.line,
    backgroundColor: brand.cream,
    alignItems: "center",
    justifyContent: "center",
  },
  content: { padding: 12, gap: 10, paddingBottom: 24 },
  profileTop: { flexDirection: "row", alignItems: "center", gap: 12 },
  avatarWrap: { position: "relative" },
  avatar: {
    width: 54,
    height: 54,
    borderRadius: 14,
    backgroundColor: brand.navySoft,
    alignItems: "center",
    justifyContent: "center",
  },
  avatarText: { color: brand.navy, fontSize: 18, fontWeight: "800" },
  verifiedDot: {
    position: "absolute",
    right: -3,
    bottom: -3,
    width: 18,
    height: 18,
    borderRadius: 9,
    backgroundColor: brand.live,
    borderWidth: 2,
    borderColor: brand.paper,
    alignItems: "center",
    justifyContent: "center",
  },
  verifiedCheck: { color: brand.paper, fontSize: 10, fontWeight: "800" },
  profileMeta: { flex: 1, gap: 3 },
  profileName: { color: brand.navy, fontSize: 17, fontWeight: "700" },
  pillRow: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 2 },
  metaPill: {
    paddingHorizontal: 8,
    paddingVertical: 2,
    borderRadius: 8,
    backgroundColor: brand.cream,
  },
  metaPillText: { color: brand.navy, fontSize: 11, fontWeight: "600" },
  rolePill: {
    paddingHorizontal: 8,
    paddingVertical: 2,
    borderRadius: 8,
    backgroundColor: brand.navySoft,
  },
  rolePillText: { color: brand.navy, fontSize: 11, fontWeight: "700" },
  profileFoot: {
    flexDirection: "row",
    justifyContent: "space-between",
    paddingTop: 8,
    marginTop: 4,
    borderTopWidth: 1,
    borderTopColor: brand.line,
  },
  sectionHead: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginTop: 4,
    paddingHorizontal: 2,
  },
  sectionTitle: {
    color: brand.muted,
    fontSize: 11,
    fontWeight: "700",
    letterSpacing: 0.6,
  },
  sectionBadge: { color: brand.muted, fontSize: 11, fontWeight: "600" },
  sectionBadgeLive: { color: brand.live },
  infoRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    paddingVertical: 4,
  },
  sessionRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    paddingVertical: 6,
  },
  rowDivider: {
    marginTop: 6,
    paddingTop: 10,
    borderTopWidth: 1,
    borderTopColor: brand.line,
  },
  iconCircle: {
    width: 34,
    height: 34,
    borderRadius: 17,
    alignItems: "center",
    justifyContent: "center",
  },
  sessionBody: { flex: 1, gap: 2 },
  sessionTitleRow: { flexDirection: "row", alignItems: "center", gap: 6 },
  rowTitle: { color: brand.navy, fontSize: 14, fontWeight: "700", flexShrink: 1 },
  rowSub: { color: brand.muted, fontSize: 12 },
  currentPill: {
    paddingHorizontal: 7,
    paddingVertical: 2,
    borderRadius: 8,
    backgroundColor: brand.liveSoft,
  },
  currentPillText: { color: brand.live, fontSize: 10, fontWeight: "700" },
  signOutChip: {
    paddingHorizontal: 10,
    paddingVertical: 6,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: brand.line,
    backgroundColor: brand.paper,
  },
  signOutChipText: { color: brand.navy, fontSize: 12, fontWeight: "600" },
  signOutAllWrap: {
    marginTop: 8,
    paddingTop: 10,
    borderTopWidth: 1,
    borderTopColor: brand.line,
  },
  signOutAllBtn: {
    minHeight: 38,
    borderRadius: 10,
    backgroundColor: brand.dangerSoft,
    alignItems: "center",
    justifyContent: "center",
  },
  signOutAllText: { color: brand.danger, fontSize: 12, fontWeight: "700" },
  memberships: { gap: 8 },
  logoutBtn: {
    minHeight: 42,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: brand.line,
    backgroundColor: brand.paper,
    alignItems: "center",
    justifyContent: "center",
    marginTop: 4,
  },
  logoutText: { color: brand.navy, fontSize: 13, fontWeight: "700" },
  disabled: { opacity: 0.5 },
});
