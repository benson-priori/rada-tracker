import { brand, brandFonts } from "@rada/design-tokens";
import { filterLabel, FLEET_STATUSES, offMapLine, splitByMap } from "@rada/fleet";
import { formatDate, onDay } from "@rada/format";
import { dayLines } from "@rada/trips";
import { NativeError, NativeUpdateNotice } from "@rada/ui-native";
import { NativeMap } from "@rada/ui-native/map";
import { useCallback, useMemo } from "react";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";

import { DayBar } from "../days/day-bar";
import { useDays } from "../days/use-days";
import { useBusStyles } from "../map/bus-style-store";
import { useCanOpenMoney, useOperationQuery, useTrackingServices } from "../map/data";
import { emptyNote } from "../map/empty-note";
import { pinLine, vehiclePins, zoneMarks } from "../map/layers";
import { useOpen } from "../map/open";
import {
  AlertRow,
  Card,
  look,
  MetricCard,
  Note,
  ScreenHeader,
  Section,
  StatGrid,
  TrackButton,
  TripRow,
  VehicleRow,
} from "../map/parts";
import { GLANCE_MAP_REFRESH_MS } from "../map/refresh";
import {
  alertsTarget,
  alertTarget,
  fleetTarget,
  followTarget,
  fullMapTarget,
  moneyTarget,
  type Target,
  tripTarget,
  vehicleTarget,
} from "../map/routes";
import { useNamePlace } from "../map/use-name-place";
import { StatusBadgeIcon } from "../navigation/icons";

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
  const { day, span, bounds, choose, isToday } = useDays("reports");
  const when = onDay(day, bounds.today);
  const status = useOperationQuery(
    "liveStatus",
    useCallback((signal: AbortSignal) => services.live.status(signal), [services]),
    { refreshEveryMs: GLANCE_MAP_REFRESH_MS },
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
  const nameHere = useNamePlace(layers.reload);
  const reload = () => {
    status.reload();
    layers.reload();
    summary.reload();
    trips.reload();
    alerts.reload();
  };
  const { styles: busStyles } = useBusStyles();
  const items = useMemo(() => status.data?.items ?? [], [status.data]);
  const pins = useMemo(
    () =>
      vehiclePins(items, {
        open: (vehicleId) => open(vehicleTarget(vehicleId)),
        styles: busStyles,
      }),
    [items, open, busStyles],
  );
  const zones = useMemo(() => zoneMarks(layers.data), [layers.data]);
  const { onMap, offMap } = splitByMap(items);
  const lead = onMap.find((vehicle) => vehicle.status === "stopped") ?? onMap[0];
  const openAlerts = alerts.data?.items ?? [];
  const openBadge = alerts.data?.next_cursor ? `${OPEN_ALERTS_READ}+` : String(openAlerts.length);
  const money = useCanOpenMoney();
  const lines = summary.data ? dayLines(summary.data.fleet) : null;
  const dayOf = useCallback(
    (vehicleId: string) =>
      summary.data?.vehicles.find((vehicle) => vehicle.vehicle_id === vehicleId),
    [summary.data],
  );
  const topActive = useMemo(
    () =>
      [...items]
        .sort((a, b) => {
          const da = dayOf(a.vehicle_id);
          const db = dayOf(b.vehicle_id);
          const tripsDiff = (db?.trips_done ?? 0) - (da?.trips_done ?? 0);
          if (tripsDiff !== 0) {
            return tripsDiff;
          }

          return (db?.km_m ?? 0) - (da?.km_m ?? 0);
        })
        .slice(0, HOME_VEHICLES),
    [items, dayOf],
  );
  const go = (target: Target | null) => () => {
    if (target) {
      open(target);
    }
  };

  return (
    <View style={styles.root}>
      <ScreenHeader
        title="Your fleet"
        subtitle={`${greeting(new Date().getHours())} · ${formatDate(`${bounds.today}T12:00:00+03:00`)}${status.data ? ` · ${items.length} vehicles` : ""}`}
        right={
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`Alerts, ${openBadge} open`}
            onPress={() => open(alertsTarget)}
            style={styles.bell}
          >
            <Text style={styles.bellText}>Alerts</Text>
            {openAlerts.length ? <Text style={styles.badge}>{openBadge}</Text> : null}
          </Pressable>
        }
      />
      <ScrollView
        contentContainerStyle={look.screen}
        refreshControl={<RefreshControl refreshing={status.loading} onRefresh={reload} />}
      >
        <NativeUpdateNotice canWait />
        <Card>
          <NativeMap
            label="Map of your fleet's last positions"
            pins={pins}
            zones={zones}
            interactive={false}
            emptyText={emptyNote(status, {
              loading: "Loading the map…",
              missing: "The live map is not available yet.",
              empty: "No vehicle has reported a position yet.",
            })}
            style={styles.map}
          />
          <View style={styles.mapActions}>
            <Pressable
              accessibilityRole="button"
              onPress={() => open(fullMapTarget)}
              style={[look.button, styles.mapAction]}
            >
              <Text style={look.buttonText}>Full map</Text>
            </Pressable>
            {nameHere ? (
              <Pressable
                accessibilityRole="button"
                onPress={nameHere}
                style={[look.button, styles.mapAction]}
              >
                <Text style={look.buttonText}>Name this place</Text>
              </Pressable>
            ) : null}
          </View>
          {lead ? (
            <View style={styles.lead}>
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
              <TrackButton plate={lead.plate} onPress={go(followTarget(lead.vehicle_id))} />
            </View>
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
            <MetricCard
              key={kind}
              label={filterLabel(kind)}
              value={status.data ? String(status.data.counts[kind]) : "–"}
              icon={<StatusBadgeIcon kind={kind} />}
              accessibilityLabel={`${status.data?.counts[kind] ?? 0} ${filterLabel(kind)}, show in Fleet`}
              onPress={go(fleetTarget(kind))}
            />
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

        <Section title={`On the road ${when}`} />
        <DayBar span={span} bounds={bounds} onChange={choose} />
        <Card>
          {lines ? (
            <>
              <StatGrid
                items={[
                  { label: "Trips done", value: lines.trips },
                  { label: "Km driven", value: lines.kmDriven },
                  { label: "Average trip", value: lines.averageTrip },
                ]}
              />
              {lines.mpesa ? (
                <Pressable
                  accessibilityRole={money && isToday ? "button" : "text"}
                  disabled={!money || !isToday}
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
              {emptyNote(summary, {
                loading: "Loading the day's figures…",
                missing: "The day's figures are not available yet.",
                empty: "No trip data yet",
              })}
            </Note>
          )}
          <NativeError error={summary.error} />
        </Card>

        <Section title="Vehicles" action="See all" onAction={go(fleetTarget("all"))} />
        {topActive.map((vehicle) => (
          <VehicleRow
            key={vehicle.vehicle_id}
            vehicle={vehicle}
            day={dayOf(vehicle.vehicle_id)}
            when={when}
            onPress={go(vehicleTarget(vehicle.vehicle_id, isToday ? undefined : day))}
            onTrack={go(followTarget(vehicle.vehicle_id))}
          />
        ))}
        {status.data && !items.length ? <Note>No vehicles in your fleet yet.</Note> : null}

        <Section title={isToday ? "Latest trips" : `Trips ${when}`} />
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
            <Note>
              {emptyNote(trips, { loading: "Loading trips…", empty: "No trip data yet" })}
            </Note>
          )}
          <NativeError error={trips.error} />
        </Card>
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: brand.cream,
  },
  bell: {
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
    minHeight: 34,
    paddingHorizontal: 11,
    borderRadius: 17,
    backgroundColor: brand.cream,
    borderWidth: 1,
    borderColor: brand.line,
  },
  bellText: {
    color: brand.navy,
    fontSize: 13,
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
  mapActions: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
  },
  mapAction: {
    flexGrow: 1,
  },
  lead: {
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
  },
  foot: {
    flex: 1,
    gap: 2,
  },
  footPlate: {
    color: brand.navy,
    fontSize: 16,
    fontFamily: brandFonts.number,
  },
  states: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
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
