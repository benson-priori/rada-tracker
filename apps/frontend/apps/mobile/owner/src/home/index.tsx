import { brand, brandFonts } from "@rada/design-tokens";
import { filterLabel, FLEET_STATUSES, offMapLine, splitByMap } from "@rada/fleet";
import { formatDate } from "@rada/format";
import { dayLines } from "@rada/trips";
import { NativeError } from "@rada/ui-native";
import { NativeMap } from "@rada/ui-native/map";
import { useCallback, useMemo } from "react";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";

import { today, useCanOpenMoney, useOperationQuery, useTrackingServices } from "../map/data";
import { pinLine, vehiclePins, zoneMarks } from "../map/layers";
import { useOpen } from "../map/open";
import {
  AlertRow,
  Card,
  look,
  Note,
  Section,
  StatGrid,
  StatusDot,
  TripRow,
  VehicleRow,
} from "../map/parts";
import {
  alertsTarget,
  alertTarget,
  fleetTarget,
  fullMapTarget,
  moneyTarget,
  type Target,
  tripTarget,
  vehicleTarget,
} from "../map/routes";

const HOME_VEHICLES = 5;
const HOME_TRIPS = 3;
const HOME_ALERTS = 3;
const OPEN_ALERTS_READ = 20;

function greeting(hour: number): string {
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

/** Tracking first: where the fleet is, what state each bus is in, what needs a look, then the day's figures. */
export function HomeScreen() {
  const services = useTrackingServices();
  const open = useOpen();
  const day = useMemo(today, []);
  const status = useOperationQuery(
    "liveStatus",
    useCallback((signal: AbortSignal) => services.live.status(signal), [services]),
  );
  const layers = useOperationQuery(
    "liveLayers",
    useCallback((signal: AbortSignal) => services.live.layers(signal), [services]),
  );
  const summary = useOperationQuery(
    "daySummary",
    useCallback(
      (signal: AbortSignal) => services.trips.daySummary(day, undefined, signal),
      [services, day],
    ),
  );
  const trips = useOperationQuery(
    "trips",
    useCallback(
      (signal: AbortSignal) => services.trips.list(day, { limit: HOME_TRIPS }, signal),
      [services, day],
    ),
  );
  const alerts = useOperationQuery(
    "alerts",
    useCallback(
      (signal: AbortSignal) =>
        services.alerts.list({ limit: OPEN_ALERTS_READ }, signal, { status: "open" }),
      [services],
    ),
  );
  const reload = () => {
    status.reload();
    layers.reload();
    summary.reload();
    trips.reload();
    alerts.reload();
  };
  const items = useMemo(() => status.data?.items ?? [], [status.data]);
  const pins = useMemo(() => vehiclePins(items), [items]);
  const zones = useMemo(() => zoneMarks(layers.data), [layers.data]);
  const { onMap, offMap } = splitByMap(items);
  const lead = onMap.find((vehicle) => vehicle.status === "stopped") ?? onMap[0];
  const openAlerts = alerts.data?.items ?? [];
  const openBadge = alerts.data?.next_cursor ? `${OPEN_ALERTS_READ}+` : String(openAlerts.length);
  const money = useCanOpenMoney();
  const lines = summary.data ? dayLines(summary.data.fleet) : null;
  const dayOf = (vehicleId: string) =>
    summary.data?.vehicles.find((vehicle) => vehicle.vehicle_id === vehicleId);
  const go = (target: Target | null) => () => {
    if (target) {
      open(target);
    }
  };

  return (
    <ScrollView
      contentContainerStyle={look.screen}
      refreshControl={<RefreshControl refreshing={status.loading} onRefresh={reload} />}
    >
      <View style={styles.header}>
        <View>
          <Text style={look.eyebrow}>{greeting(new Date().getHours())}</Text>
          <Text style={look.title}>Your fleet</Text>
          <Text style={look.muted}>
            {formatDate(`${day}T12:00:00+03:00`)}
            {status.data ? ` · ${items.length} vehicles` : ""}
          </Text>
        </View>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`Alerts, ${openBadge} open`}
          onPress={() => open(alertsTarget)}
          style={styles.bell}
        >
          <Text style={styles.bellText}>Alerts</Text>
          {openAlerts.length ? <Text style={styles.badge}>{openBadge}</Text> : null}
        </Pressable>
      </View>

      <Card>
        <NativeMap
          label="Map of your fleet's last positions"
          pins={pins}
          zones={zones}
          interactive={false}
          emptyText={
            status.loading
              ? "Loading the map…"
              : status.missing
                ? "The live map is not available yet."
                : "No vehicle has reported a position yet."
          }
          style={styles.map}
        />
        <Pressable
          accessibilityRole="button"
          onPress={() => open(fullMapTarget())}
          style={look.button}
        >
          <Text style={look.buttonText}>Full map</Text>
        </Pressable>
        {lead ? (
          <Pressable
            accessibilityRole="button"
            onPress={go(vehicleTarget(lead.vehicle_id))}
            style={styles.foot}
          >
            <Text style={styles.footPlate}>{lead.plate}</Text>
            <Text style={look.muted}>
              {pinLine(lead)} · {onMap.length} of {items.length} vehicles on the map
            </Text>
          </Pressable>
        ) : null}
        {offMap.length ? <Note>{offMapLine(offMap)}</Note> : null}
        <NativeError error={status.error} />
      </Card>

      <View
        style={styles.states}
        accessibilityRole="toolbar"
        accessibilityLabel="Vehicles by status"
      >
        {FLEET_STATUSES.map((kind) => (
          <Pressable
            key={kind}
            accessibilityRole="button"
            accessibilityLabel={`${status.data?.counts[kind] ?? 0} ${filterLabel(kind)}, show in Fleet`}
            onPress={go(fleetTarget(kind))}
            style={styles.state}
          >
            <Text style={styles.stateCount}>{status.data ? status.data.counts[kind] : "–"}</Text>
            <View style={styles.stateLabel}>
              <StatusDot kind={kind} />
              <Text style={look.muted}>{filterLabel(kind)}</Text>
            </View>
          </Pressable>
        ))}
      </View>

      {openAlerts.length ? (
        <>
          <Section
            title="Needs attention"
            action="All alerts"
            onAction={() => open(alertsTarget)}
          />
          {openAlerts.slice(0, HOME_ALERTS).map((alert) => {
            const target = alertTarget(alert);

            return <AlertRow key={alert.id} alert={alert} onPress={target ? go(target) : null} />;
          })}
        </>
      ) : null}
      <NativeError error={alerts.error} />

      <Section title="Today on the road" />
      <Card>
        {lines ? (
          <>
            <StatGrid
              items={[
                { label: "Trips done", value: lines.trips },
                { label: "Trip km", value: lines.tripKm },
                { label: "Average trip", value: lines.averageTrip },
              ]}
            />
            {lines.mpesa ? (
              <Pressable
                accessibilityRole={money ? "button" : "text"}
                disabled={!money}
                onPress={() => open(moneyTarget)}
                style={styles.money}
              >
                <Text style={look.text}>M-Pesa received</Text>
                <Text style={styles.moneyValue}>{lines.mpesa}</Text>
              </Pressable>
            ) : null}
          </>
        ) : (
          <Note>
            {summary.loading
              ? "Loading today's figures…"
              : summary.missing
                ? "Today's figures are not available yet."
                : "No trip data yet"}
          </Note>
        )}
        <NativeError error={summary.error} />
      </Card>

      <Section title="Vehicles" action="See all" onAction={go(fleetTarget("all"))} />
      {items.slice(0, HOME_VEHICLES).map((vehicle) => (
        <VehicleRow
          key={vehicle.vehicle_id}
          vehicle={vehicle}
          day={dayOf(vehicle.vehicle_id)}
          onPress={go(vehicleTarget(vehicle.vehicle_id))}
        />
      ))}
      {status.data && !items.length ? <Note>No vehicles in your fleet yet.</Note> : null}

      <Section title="Latest trips" />
      <Card>
        {trips.data?.items.length ? (
          trips.data.items.map((trip) => (
            <TripRow
              key={trip.id}
              trip={trip}
              plate={trip.plate}
              money={false}
              onPress={go(tripTarget(trip))}
            />
          ))
        ) : (
          <Note>{trips.loading ? "Loading trips…" : "No trip data yet"}</Note>
        )}
        <NativeError error={trips.error} />
      </Card>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  header: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "flex-start",
  },
  bell: {
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    minHeight: 44,
    paddingHorizontal: 14,
    borderRadius: 22,
    backgroundColor: brand.paper,
    borderWidth: 1,
    borderColor: brand.line,
  },
  bellText: {
    color: brand.navy,
    fontSize: 15,
    fontFamily: brandFonts.heading,
  },
  badge: {
    minWidth: 22,
    paddingHorizontal: 6,
    borderRadius: 11,
    overflow: "hidden",
    textAlign: "center",
    color: brand.navy,
    backgroundColor: brand.orange,
    fontSize: 13,
    fontFamily: brandFonts.number,
  },
  map: {
    height: 220,
  },
  foot: {
    gap: 2,
  },
  footPlate: {
    color: brand.navy,
    fontSize: 16,
    fontFamily: brandFonts.number,
  },
  states: {
    flexDirection: "row",
    gap: 8,
  },
  state: {
    flex: 1,
    gap: 4,
    padding: 10,
    borderRadius: 16,
    backgroundColor: brand.paper,
    borderWidth: 1,
    borderColor: brand.line,
  },
  stateCount: {
    color: brand.navy,
    fontSize: 22,
    fontFamily: brandFonts.number,
  },
  stateLabel: {
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
  },
  money: {
    flexDirection: "row",
    justifyContent: "space-between",
    paddingTop: 10,
    borderTopWidth: 1,
    borderTopColor: brand.line,
  },
  moneyValue: {
    color: brand.navy,
    fontSize: 16,
    fontFamily: brandFonts.number,
  },
});
