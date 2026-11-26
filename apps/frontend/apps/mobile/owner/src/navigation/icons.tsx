import { brand, statusColors } from "@rada/design-tokens";
import { StyleSheet, View } from "react-native";

/** Crisp geometric tab, status, and report icons matching the Rada mobile prototype. */
export function TabIcon({
  name,
  color,
  focused,
}: {
  name: "Home" | "Fleet" | "Alerts" | "Reports" | "Account";
  color: string;
  focused: boolean;
}) {
  const stroke = focused ? 2.2 : 1.8;

  if (name === "Home") {
    return (
      <View style={styles.box}>
        <View style={[styles.houseRoof, { borderBottomColor: color }]} />
        <View style={[styles.houseBody, { borderColor: color, borderWidth: stroke }]}>
          <View style={[styles.houseDoor, { backgroundColor: color }]} />
        </View>
      </View>
    );
  }
  if (name === "Fleet") {
    return (
      <View style={styles.box}>
        <View style={[styles.pinHead, { borderColor: color, borderWidth: stroke }]}>
          <View style={[styles.pinInner, { backgroundColor: color }]} />
        </View>
        <View style={[styles.pinPoint, { borderTopColor: color }]} />
      </View>
    );
  }
  if (name === "Alerts") {
    return (
      <View style={styles.box}>
        <View style={[styles.bellDome, { borderColor: color, borderWidth: stroke }]} />
        <View style={[styles.bellRim, { backgroundColor: color }]} />
        <View style={[styles.bellClapper, { backgroundColor: color }]} />
      </View>
    );
  }
  if (name === "Reports") {
    return (
      <View style={[styles.box, styles.barsRow]}>
        <View style={[styles.barShort, { backgroundColor: color }]} />
        <View style={[styles.barTall, { backgroundColor: color }]} />
        <View style={[styles.barMid, { backgroundColor: color }]} />
      </View>
    );
  }

  return (
    <View style={styles.box}>
      <View style={[styles.personHead, { borderColor: color, borderWidth: stroke }]} />
      <View style={[styles.personBody, { borderColor: color, borderWidth: stroke }]} />
    </View>
  );
}

/** White-backed, cleanly bordered circular badge with tracker-status icons. */
export function StatusBadgeIcon({ kind }: { kind: string }) {
  return (
    <View style={styles.badgeCircle}>
      {kind === "live" ? (
        <View style={styles.signalWrap}>
          <View style={[styles.signalBar1, { backgroundColor: brand.navy }]} />
          <View style={[styles.signalBar2, { backgroundColor: brand.navy }]} />
          <View style={[styles.signalBar3, { backgroundColor: statusColors.live }]} />
        </View>
      ) : kind === "stopped" ? (
        <View style={styles.stopBox}>
          <View style={[styles.stopBar, { backgroundColor: brand.navy }]} />
          <View style={[styles.stopBar, { backgroundColor: brand.orange }]} />
        </View>
      ) : kind === "offline" ? (
        <View style={styles.offlineWrap}>
          <View style={styles.signalWrap}>
            <View style={[styles.signalBar1, { backgroundColor: brand.line }]} />
            <View style={[styles.signalBar2, { backgroundColor: brand.line }]} />
            <View style={[styles.signalBar3, { backgroundColor: brand.navy }]} />
          </View>
          <View style={styles.offlineSlash} />
        </View>
      ) : (
        <View style={styles.lockWrap}>
          <View style={styles.lockShackle} />
          <View style={styles.lockBody}>
            <View style={styles.lockStrip} />
          </View>
        </View>
      )}
    </View>
  );
}

/** White-backed, cleanly bordered circular badge for Reports KPI cards (no letter initials). */
export function ReportBadgeIcon({ kind }: { kind: "collected" | "cash" | "trips" | "distance" }) {
  return (
    <View style={styles.badgeCircle}>
      {kind === "collected" ? (
        <View style={styles.walletBody}>
          <View style={styles.walletTop} />
          <View style={styles.walletClasp} />
        </View>
      ) : kind === "cash" ? (
        <View style={styles.cashNote}>
          <View style={styles.cashDot} />
        </View>
      ) : kind === "trips" ? (
        <View style={styles.routeWrap}>
          <View style={styles.routeStart} />
          <View style={styles.routeLine} />
          <View style={styles.routeEnd} />
        </View>
      ) : (
        <View style={styles.gaugeArc}>
          <View style={styles.gaugeNeedle} />
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  box: { width: 24, height: 24, alignItems: "center", justifyContent: "center" },
  houseRoof: {
    width: 0,
    height: 0,
    borderLeftWidth: 10,
    borderRightWidth: 10,
    borderBottomWidth: 8,
    borderLeftColor: "transparent",
    borderRightColor: "transparent",
  },
  houseBody: {
    width: 14,
    height: 10,
    borderTopWidth: 0,
    borderBottomLeftRadius: 2,
    borderBottomRightRadius: 2,
    alignItems: "center",
    justifyContent: "flex-end",
  },
  houseDoor: { width: 4, height: 5, borderTopLeftRadius: 1, borderTopRightRadius: 1 },
  pinHead: {
    width: 14,
    height: 14,
    borderRadius: 7,
    alignItems: "center",
    justifyContent: "center",
  },
  pinInner: { width: 4, height: 4, borderRadius: 2 },
  pinPoint: {
    width: 0,
    height: 0,
    marginTop: -2,
    borderLeftWidth: 4,
    borderRightWidth: 4,
    borderTopWidth: 5,
    borderLeftColor: "transparent",
    borderRightColor: "transparent",
  },
  bellDome: {
    width: 12,
    height: 12,
    borderTopLeftRadius: 6,
    borderTopRightRadius: 6,
    borderBottomWidth: 0,
  },
  bellRim: { width: 16, height: 2, borderRadius: 1 },
  bellClapper: {
    width: 4,
    height: 2.5,
    marginTop: 1,
    borderBottomLeftRadius: 2,
    borderBottomRightRadius: 2,
  },
  barsRow: { flexDirection: "row", alignItems: "flex-end", gap: 3, paddingBottom: 3 },
  barShort: { width: 3, height: 7, borderRadius: 1.5 },
  barTall: { width: 3, height: 15, borderRadius: 1.5 },
  barMid: { width: 3, height: 10, borderRadius: 1.5 },
  personHead: { width: 8, height: 8, borderRadius: 4, marginBottom: 1.5 },
  personBody: {
    width: 16,
    height: 8,
    borderTopLeftRadius: 8,
    borderTopRightRadius: 8,
    borderBottomWidth: 0,
  },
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
  signalWrap: { flexDirection: "row", alignItems: "flex-end", gap: 2.5, height: 14 },
  signalBar1: { width: 3, height: 5, borderRadius: 1.5 },
  signalBar2: { width: 3, height: 9, borderRadius: 1.5 },
  signalBar3: { width: 3, height: 13, borderRadius: 1.5 },
  stopBox: {
    width: 16,
    height: 16,
    borderRadius: 4,
    borderWidth: 2,
    borderColor: brand.navy,
    backgroundColor: brand.paper,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 2.5,
  },
  stopBar: { width: 2.5, height: 8, borderRadius: 1 },
  offlineWrap: { alignItems: "center", justifyContent: "center" },
  offlineSlash: {
    position: "absolute",
    width: 18,
    height: 2,
    borderRadius: 1,
    backgroundColor: statusColors.offline,
    transform: [{ rotate: "-45deg" }],
  },
  lockWrap: { alignItems: "center" },
  lockShackle: {
    width: 9,
    height: 6,
    borderWidth: 2,
    borderBottomWidth: 0,
    borderTopLeftRadius: 5,
    borderTopRightRadius: 5,
    borderColor: brand.navy,
  },
  lockBody: {
    width: 14,
    height: 10,
    borderRadius: 3,
    backgroundColor: brand.navy,
    alignItems: "center",
    justifyContent: "center",
  },
  lockStrip: { width: 6, height: 2.5, borderRadius: 1.5, backgroundColor: brand.orange },
  walletBody: {
    width: 16,
    height: 12,
    borderRadius: 3,
    borderWidth: 2,
    borderColor: brand.navy,
    backgroundColor: brand.paper,
    justifyContent: "space-between",
    padding: 1.5,
  },
  walletTop: { height: 2, borderRadius: 1, backgroundColor: brand.navy },
  walletClasp: {
    alignSelf: "flex-end",
    width: 5,
    height: 3.5,
    borderRadius: 1.5,
    backgroundColor: brand.orange,
  },
  cashNote: {
    width: 17,
    height: 11,
    borderRadius: 2.5,
    borderWidth: 2,
    borderColor: brand.navy,
    backgroundColor: brand.paper,
    alignItems: "center",
    justifyContent: "center",
  },
  cashDot: { width: 5, height: 5, borderRadius: 2.5, backgroundColor: brand.orange },
  routeWrap: { flexDirection: "row", alignItems: "center", gap: 2 },
  routeStart: { width: 5, height: 5, borderRadius: 2.5, backgroundColor: brand.navy },
  routeLine: { width: 6, height: 2, backgroundColor: brand.navy },
  routeEnd: { width: 5, height: 5, borderRadius: 2.5, backgroundColor: brand.orange },
  gaugeArc: {
    width: 16,
    height: 10,
    borderTopLeftRadius: 8,
    borderTopRightRadius: 8,
    borderWidth: 2,
    borderBottomWidth: 0,
    borderColor: brand.navy,
    alignItems: "center",
    justifyContent: "flex-end",
  },
  gaugeNeedle: {
    width: 2,
    height: 6,
    borderRadius: 1,
    backgroundColor: brand.orange,
    transform: [{ rotate: "35deg" }],
  },
});
