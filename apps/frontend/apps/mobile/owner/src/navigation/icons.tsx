import { brand, statusColors } from "@rada/design-tokens";
import {
  Banknote,
  Bell,
  ChartColumn,
  Gauge,
  House,
  Lock,
  type LucideIcon,
  MapPin,
  Pause,
  Route,
  Signal,
  UserRound,
  Wallet,
  WifiOff,
} from "lucide-react-native";
import { StyleSheet, View } from "react-native";

const TABS: Record<"Home" | "Fleet" | "Alerts" | "Reports" | "Account", LucideIcon> = {
  Home: House,
  Fleet: MapPin,
  Alerts: Bell,
  Reports: ChartColumn,
  Account: UserRound,
};

/** The bottom tab icons; the focused tab draws a heavier stroke. */
export function TabIcon({
  name,
  color,
  focused,
}: {
  name: keyof typeof TABS;
  color: string;
  focused: boolean;
}) {
  const Icon = TABS[name];

  return <Icon color={color} size={24} strokeWidth={focused ? 2.4 : 1.9} />;
}

const STATUS: Record<string, { icon: LucideIcon; color: string }> = {
  live: { icon: Signal, color: statusColors.live },
  stopped: { icon: Pause, color: brand.orange },
  offline: { icon: WifiOff, color: brand.muted },
};

/** White-backed, bordered circular badge with the tracker-status icon. Anything unknown shows the lock. */
export function StatusBadgeIcon({ kind }: { kind: string }) {
  const { icon: Icon, color } = STATUS[kind] ?? { icon: Lock, color: brand.navy };

  return (
    <View style={styles.badgeCircle}>
      <Icon color={color} size={17} strokeWidth={2.2} />
    </View>
  );
}

const REPORTS: Record<"collected" | "cash" | "trips" | "distance", LucideIcon> = {
  collected: Wallet,
  cash: Banknote,
  trips: Route,
  distance: Gauge,
};

/** White-backed, bordered circular badge for the Reports KPI cards. */
export function ReportBadgeIcon({ kind }: { kind: keyof typeof REPORTS }) {
  const Icon = REPORTS[kind];

  return (
    <View style={styles.badgeCircle}>
      <Icon color={brand.navy} size={17} strokeWidth={2.2} />
    </View>
  );
}

const styles = StyleSheet.create({
  badgeCircle: {
    width: 34,
    height: 34,
    borderRadius: 17,
    backgroundColor: brand.paper,
    borderWidth: 1,
    borderColor: brand.line,
    alignItems: "center",
    justifyContent: "center",
  },
});
