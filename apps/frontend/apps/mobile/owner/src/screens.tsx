import { createAlertCommands, createAlertsGateway } from "@rada/alerts";
import { ApiError } from "@rada/api-client";
import type {
  AlertOut,
  FleetDayOut,
  FleetVehiclePosition,
  ListParams,
  PaymentsHesabu,
  VehicleOut,
} from "@rada/contracts";
import { isOperationAvailable } from "@rada/contracts";
import { colors } from "@rada/design-tokens";
import { createFleetGateway, createFleetPositionsGateway } from "@rada/fleet";
import { formatDate, formatDistance, formatMoney, formatTime } from "@rada/format";
import { createIdentityGateway } from "@rada/identity";
import { useNativeMutation, useNativeQuery } from "@rada/native-runtime";
import { createPaymentsGateway } from "@rada/payments";
import { createReportsGateway } from "@rada/reports";
import {
  NativeButton,
  NativeCard,
  NativeError,
  NativeLabel,
  NativePagedList,
} from "@rada/ui-native";
import { memo, type ReactElement, useCallback, useMemo, useState } from "react";
import { Alert, type ListRenderItem, ScrollView, StyleSheet, Text, View } from "react-native";

import { CashEntry } from "./cash-entry";
import { useOwnerSession } from "./context";

function ScreenHeading({ title, description }: { title: string; description: string }) {
  const { demo } = useOwnerSession();

  return (
    <View style={styles.heading}>
      {demo ? <Text style={styles.sample}>SAMPLE DATA · changes stay in this session</Text> : null}
      <Text style={styles.title}>{title}</Text>
      <Text style={styles.description}>{description}</Text>
    </View>
  );
}
const VehicleCard = memo(function VehicleCard({
  vehicle,
  position,
}: {
  vehicle: VehicleOut;
  position?: FleetVehiclePosition | undefined;
}) {
  return (
    <NativeCard>
      <View style={styles.row}>
        <Text style={styles.plate}>{vehicle.plate}</Text>
        <Text style={position?.online && !position.stale ? styles.good : styles.muted}>
          {position?.online && !position.stale
            ? position.moving
              ? "Moving"
              : "Stopped"
            : "Not current"}
        </Text>
      </View>
      <Text style={styles.description}>
        {vehicle.model ?? "Vehicle"} ·{" "}
        {vehicle.seats === null ? "Seats not recorded" : `${vehicle.seats} seats`}
      </Text>
      <Text style={styles.description}>
        {vehicle.status} · {vehicle.current_imei ?? "No tracker linked"}
      </Text>
      <NativeLabel>Payment target</NativeLabel>
      <Text style={styles.description}>
        {vehicle.payment_target_kind ?? "Not set"} {vehicle.payment_target_ref ?? ""}
      </Text>
      <Text style={styles.description}>Tracker linked {formatDate(vehicle.device_since)}</Text>
      <View style={styles.divider} />
      <NativeLabel>Last reported area</NativeLabel>
      <Text style={styles.location}>{position?.zone_name ?? "No named area"}</Text>
      <Text style={styles.description}>
        {position?.stale
          ? "Last known position"
          : position?.speed === null || position?.speed === undefined
            ? "Speed unavailable"
            : `${position.speed} km/h`}{" "}
        · {formatTime(position?.time)}
      </Text>
    </NativeCard>
  );
});

export function FleetScreen(): ReactElement {
  const session = useOwnerSession();
  const services = useMemo(
    () => ({
      fleet: createFleetGateway(session.http),
      positions: createFleetPositionsGateway(session.http),
      reports: createReportsGateway(session.http),
    }),
    [session.http],
  );
  const positions = useNativeQuery(
    useCallback(
      (signal: AbortSignal) =>
        session.demo || isOperationAvailable("positions")
          ? services.positions.latest(signal)
          : Promise.resolve({ items: [], next_cursor: null }),
      [services, session.demo],
    ),
  );
  const report = useNativeQuery(
    useCallback(
      (signal: AbortSignal) =>
        services.reports.list(
          {
            days: 1,
          },
          signal,
        ),
      [services],
    ),
  );
  const day = report.data?.items.at(-1);
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => services.fleet.list(params, signal),
    [services],
  );
  const render: ListRenderItem<VehicleOut> = useCallback(
    ({ item }) => (
      <VehicleCard
        vehicle={item}
        position={positions.data?.items.find((position) => position.vehicle_id === item.id)}
      />
    ),
    [positions.data],
  );

  return (
    <NativePagedList
      searchLabel="Search vehicle plates"
      searchMaxLength={16}
      load={load}
      rowKey={vehicleKey}
      renderItem={render}
      header={
        <>
          <ScreenHeading
            title="Your fleet, in view."
            description={day ? `Operating day · ${day.day}` : "Your latest fleet reports"}
          />
          <NativeError error={positions.error} />
          <NativeError error={report.error} />
          <View style={styles.metrics}>
            <NativeCard>
              <NativeLabel>Trips</NativeLabel>
              <Text style={styles.metric}>{day?.trips ?? "—"}</Text>
            </NativeCard>
            <NativeCard>
              <NativeLabel>M-Pesa</NativeLabel>
              <Text style={styles.metric}>{day ? formatMoney(day.taken_cents) : "—"}</Text>
            </NativeCard>
          </View>
        </>
      }
    />
  );
}
const vehicleKey = (row: VehicleOut) => row.id;
const AlertCard = memo(function AlertCard({
  alert,
  onSaved,
}: {
  alert: AlertOut;
  onSaved: () => void;
}) {
  const session = useOwnerSession();
  const commands = useMemo(() => createAlertCommands(session.http), [session.http]);
  const mutation = useNativeMutation(
    useCallback(() => commands.acknowledge(alert.id), [commands, alert.id]),
  );
  const requiresReview =
    mutation.error instanceof ApiError &&
    (mutation.error.outcome === "unknown" || mutation.error.status === 409);
  const acknowledge = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      onSaved();
    }
  };

  return (
    <NativeCard>
      <NativeLabel>
        {alert.severity} · {alert.plate ?? "Fleet"}
      </NativeLabel>
      <Text style={styles.cardTitle}>{alert.title}</Text>
      <Text style={styles.description}>{alert.body}</Text>
      <Text style={styles.muted}>
        {formatDate(alert.raised_at)} · {formatTime(alert.raised_at)} · {alert.status}
      </Text>
      <Text style={styles.description}>
        Occurrences: {alert.occurrences} · Last seen {formatDate(alert.last_seen_at)} ·{" "}
        {formatTime(alert.last_seen_at)}
      </Text>
      {alert.acknowledged_at ? (
        <Text style={styles.description}>
          Acknowledged {formatDate(alert.acknowledged_at)} · {formatTime(alert.acknowledged_at)}
        </Text>
      ) : null}
      {alert.resolved_at ? (
        <Text style={styles.description}>Resolved {formatDate(alert.resolved_at)}</Text>
      ) : null}
      <NativeError error={mutation.error} />
      {requiresReview ? <NativeButton label="Reload alerts" onPress={onSaved} /> : null}
      {session.actor?.permissions.includes("alerts_manage") && alert.status === "open" ? (
        <NativeButton
          label={mutation.pending ? "Saving…" : "Acknowledge"}
          disabled={mutation.pending || requiresReview}
          onPress={() => void acknowledge()}
        />
      ) : null}
    </NativeCard>
  );
});

export function AlertsScreen() {
  const [revision, setRevision] = useState(0);
  const onSaved = useCallback(() => setRevision((value) => value + 1), []);
  const { http } = useOwnerSession();
  const gateway = useMemo(() => createAlertsGateway(http), [http]);
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => gateway.list(params, signal),
    [gateway],
  );
  const render: ListRenderItem<AlertOut> = useCallback(
    ({ item }) => <AlertCard alert={item} onSaved={onSaved} />,
    [onSaved],
  );

  return (
    <NativePagedList
      revision={revision}
      load={load}
      rowKey={alertKey}
      renderItem={render}
      header={
        <ScreenHeading
          title="Needs your attention."
          description="Payment gaps, tracker issues and fleet events."
        />
      }
    />
  );
}
const alertKey = (row: AlertOut) => row.id;
const DayCard = memo(function DayCard({ day }: { day: FleetDayOut }) {
  return (
    <NativeCard>
      <NativeLabel>{day.day}</NativeLabel>
      <Text style={styles.metric}>{formatMoney(day.taken_cents)}</Text>
      <View style={styles.row}>
        <Text style={styles.description}>{day.trips} trips</Text>
        <Text style={styles.description}>{formatDistance(day.km_m)}</Text>
      </View>
      <Text style={styles.muted}>Cash handed in · {formatMoney(day.cash_cents)}</Text>
    </NativeCard>
  );
});

export function ReportsScreen() {
  const { http } = useOwnerSession();
  const gateway = useMemo(() => createReportsGateway(http), [http]);
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) =>
      gateway.list(
        {
          ...params,
          days: 7,
        },
        signal,
      ),
    [gateway],
  );
  const render: ListRenderItem<FleetDayOut> = useCallback(({ item }) => <DayCard day={item} />, []);

  return (
    <NativePagedList
      load={load}
      rowKey={dayKey}
      renderItem={render}
      header={
        <ScreenHeading
          title="A clearer view of your days."
          description="Collections and distance for the last seven operating days."
        />
      }
    />
  );
}
const dayKey = (row: FleetDayOut) => row.day;
const MoneyCard = memo(function MoneyCard({
  row,
  canRecord,
  onRecord,
}: {
  row: PaymentsHesabu;
  canRecord: boolean;
  onRecord: (row: PaymentsHesabu) => void;
}) {
  return (
    <NativeCard>
      <Text style={styles.plate}>{row.plate}</Text>
      <Text style={styles.description}>{row.trips} trips</Text>
      <View style={styles.divider} />
      <View style={styles.row}>
        <Text style={styles.description}>Expected</Text>
        <Text>{formatMoney(row.expected_cents)}</Text>
      </View>
      <View style={styles.row}>
        <Text style={styles.description}>M-Pesa collected</Text>
        <Text>{formatMoney(row.mpesa_cents)}</Text>
      </View>
      <View style={styles.row}>
        <Text style={styles.description}>Cash handed in</Text>
        <Text>{formatMoney(row.cash_cents)}</Text>
      </View>
      <View style={styles.row}>
        <Text style={styles.cardTitle}>Variance</Text>
        <Text style={styles.cardTitle}>{formatMoney(row.variance_cents)}</Text>
      </View>
      {canRecord ? <NativeButton label="Record cash" onPress={() => onRecord(row)} /> : null}
    </NativeCard>
  );
});

export function MoneyScreen() {
  const { http, actor } = useOwnerSession();
  const gateway = useMemo(() => createPaymentsGateway(http), [http]);
  const reports = useMemo(() => createReportsGateway(http), [http]);
  const day = useNativeQuery(
    useCallback(
      (signal: AbortSignal) =>
        reports.list(
          {
            days: 1,
          },
          signal,
        ),
      [reports],
    ),
  );
  const operatingDay = day.data?.items.at(-1)?.day;
  const [selected, setSelected] = useState<PaymentsHesabu | null>(null);
  const [revision, setRevision] = useState(0);
  const canRecord = Boolean(operatingDay && actor?.permissions.includes("cash_record"));
  const close = useCallback(() => {
    setSelected(null);
    setRevision((value) => value + 1);
  }, []);
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => gateway.list(params, signal),
    [gateway],
  );
  const render: ListRenderItem<PaymentsHesabu> = useCallback(
    ({ item }) => <MoneyCard row={item} canRecord={canRecord} onRecord={setSelected} />,
    [canRecord],
  );

  return (
    <>
      <NativePagedList
        revision={revision}
        load={load}
        rowKey={hesabuKey}
        renderItem={render}
        header={
          <>
            <ScreenHeading
              title="Every shilling in view."
              description="Review cash before following up on an estimated shortfall."
            />
            <NativeError error={day.error} />
          </>
        }
      />
      {selected && operatingDay ? (
        <CashEntry row={selected} day={operatingDay} onClose={close} />
      ) : null}
    </>
  );
}
const hesabuKey = (row: PaymentsHesabu) => row.vehicle_id;

export function AccountScreen() {
  const session = useOwnerSession();
  const identity = useMemo(() => createIdentityGateway(session.http), [session.http]);
  const profile = useNativeQuery(
    useCallback((signal: AbortSignal) => identity.profile(signal), [identity]),
  );
  const signOut = () =>
    Alert.alert(
      "Sign out of this phone?",
      "This phone will lose access to your fleet until you sign in again.",
      [
        {
          text: "Cancel",
          style: "cancel",
        },
        {
          text: "Sign out",
          style: "destructive",
          onPress: () => void session.logout(),
        },
      ],
    );

  return (
    <ScrollView contentContainerStyle={styles.account}>
      <ScreenHeading title="Your account." description="Account access and sign-in security." />
      <NativeError error={profile.error} />
      <NativeCard>
        <NativeLabel>Profile</NativeLabel>
        <Text style={styles.cardTitle}>{profile.data?.name ?? "Your account"}</Text>
        <Text style={styles.description}>{profile.data?.phone ?? "Phone not available"}</Text>
        <Text style={styles.description}>{profile.data?.email ?? "Email not available"}</Text>
        <Text style={styles.description}>Member since {formatDate(profile.data?.created_at)}</Text>
      </NativeCard>
      <NativeCard>
        <NativeLabel>Role</NativeLabel>
        <Text style={styles.cardTitle}>{session.actor?.role ?? "Account member"}</Text>
        <Text style={styles.description}>
          {session.actor?.memberships.length ?? 0} business memberships
        </Text>
      </NativeCard>
      {(session.actor?.memberships.length ?? 0) > 1 ? (
        <NativeCard>
          <NativeLabel>Business</NativeLabel>
          {session.actor?.memberships.map((membership, index) => (
            <NativeButton
              key={membership.tenant_id}
              label={`Business ${index + 1}${membership.tenant_id === session.actor?.tenant_id ? " · selected" : ""}`}
              disabled={membership.tenant_id === session.actor?.tenant_id}
              onPress={() => void session.selectTenant(membership.tenant_id)}
            />
          ))}
        </NativeCard>
      ) : null}
      <NativeCard>
        <Text style={styles.cardTitle}>Sign-in security</Text>
        <Text style={styles.description}>
          Your device credentials are stored securely on this phone. Rada may ask for another
          verification before sensitive changes.
        </Text>
      </NativeCard>
      <NativeButton
        label={session.demo ? "Reload sample workspace" : "Sign out"}
        onPress={signOut}
      />
    </ScrollView>
  );
}
const styles = StyleSheet.create({
  heading: {
    gap: 9,
    paddingVertical: 12,
  },
  title: {
    fontSize: 28,
    fontWeight: "700",
    color: colors.night,
    letterSpacing: -0.7,
  },
  description: {
    fontSize: 13,
    color: colors.muted,
    lineHeight: 21,
  },
  sample: {
    padding: 9,
    borderRadius: 7,
    fontSize: 9,
    fontWeight: "700",
    color: colors.warning,
    backgroundColor: colors.warningSoft,
  },
  row: {
    flexDirection: "row",
    justifyContent: "space-between",
    gap: 12,
    alignItems: "center",
    marginVertical: 5,
  },
  plate: {
    fontSize: 19,
    fontWeight: "700",
    color: colors.night,
  },
  good: {
    color: "#126040",
    fontSize: 11,
    fontWeight: "600",
  },
  muted: {
    color: colors.muted,
    fontSize: 11,
    lineHeight: 19,
  },
  location: {
    fontSize: 17,
    fontWeight: "600",
    marginTop: 8,
    color: colors.night,
  },
  divider: {
    height: 1,
    backgroundColor: colors.line,
    marginVertical: 13,
  },
  metrics: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 10,
    marginBottom: 5,
  },
  metric: {
    fontSize: 23,
    fontWeight: "700",
    color: colors.night,
    marginVertical: 10,
  },
  cardTitle: {
    fontSize: 16,
    lineHeight: 23,
    fontWeight: "600",
    color: colors.night,
    marginVertical: 8,
  },
  account: {
    padding: 16,
    gap: 16,
    backgroundColor: colors.ground,
    flexGrow: 1,
  },
});
