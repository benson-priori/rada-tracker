import { can } from "@rada/access";
import { createAlertCommands, createAlertsGateway } from "@rada/alerts";
import { ApiError } from "@rada/api-client";
import type {
  AlertOut,
  FleetDayOut,
  HesabuRowOut,
  ListParams,
  PositionOut,
  VehicleOut,
} from "@rada/contracts";
import { DEFAULT_PAGE_SIZE, isOperationAvailable } from "@rada/contracts";
import { colors } from "@rada/design-tokens";
import { createFleetGateway, createFleetPositionsGateway } from "@rada/fleet";
import {
  formatDate,
  formatDistance,
  formatMoney,
  formatTime,
  paymentTargetLabel,
} from "@rada/format";
import { NoScreenCapture, useNativeMutation, useNativeQuery } from "@rada/native-runtime";
import {
  CASH_DAYS_BACK,
  createHesabuReader,
  createPaymentsGateway,
  takesCash,
} from "@rada/payments";
import { createReportsGateway } from "@rada/reports";
import {
  NativeButton,
  NativeCard,
  NativeError,
  NativeLabel,
  NativePagedList,
} from "@rada/ui-native";
import { useIsFocused, useRoute } from "@react-navigation/native";
import { memo, type ReactElement, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type ListRenderItem, StyleSheet, Text, View } from "react-native";
import { z } from "zod";

import { CashEntry } from "./cash-entry";
import { useOwnerSession } from "./context";
import { DayBar } from "./days/day-bar";
import { useDays } from "./days/use-days";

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
  position?: PositionOut | undefined;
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
        {paymentTargetLabel(vehicle.payment_target_kind, vehicle.payment_target_ref)}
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
          : Promise.resolve({ items: [] }),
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
      pageSize={DEFAULT_PAGE_SIZE}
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
  opened,
  onSaved,
}: {
  alert: AlertOut;
  opened: boolean;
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
      {opened ? <Text style={styles.opened}>Opened from your notification</Text> : null}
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
      {can(session.actor, "alerts_manage") && alert.status === "open" ? (
        <NativeButton
          label={mutation.pending ? "Saving…" : "Acknowledge"}
          disabled={mutation.pending || requiresReview}
          onPress={() => void acknowledge()}
        />
      ) : null}
    </NativeCard>
  );
});

const OpenedAlertSchema = z.object({
  alertId: z.guid(),
  notice: z.string().min(1).max(200),
});

export function AlertsScreen() {
  const [revision, setRevision] = useState(0);
  const onSaved = useCallback(() => setRevision((value) => value + 1), []);
  const opened = OpenedAlertSchema.safeParse(useRoute().params).data;
  const openedId = opened?.alertId ?? null;
  const notice = opened?.notice ?? null;
  const shownNotice = useRef(notice);
  useEffect(() => {
    if (notice && notice !== shownNotice.current) {
      shownNotice.current = notice;
      onSaved();
    }
  }, [notice, onSaved]);
  const { http } = useOwnerSession();
  const gateway = useMemo(() => createAlertsGateway(http), [http]);
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) => gateway.list(params, signal),
    [gateway],
  );
  const render: ListRenderItem<AlertOut> = useCallback(
    ({ item }) => <AlertCard alert={item} opened={item.id === openedId} onSaved={onSaved} />,
    [onSaved, openedId],
  );

  return (
    <NativePagedList
      revision={revision}
      pageSize={DEFAULT_PAGE_SIZE}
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
  row: HesabuRowOut;
  canRecord: boolean;
  onRecord: (row: HesabuRowOut) => void;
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
  const focused = useIsFocused();
  const { day, span, bounds, choose, isToday } = useDays("payments");
  const read = useMemo(
    () => createHesabuReader(createPaymentsGateway(http), isToday ? undefined : day),
    [http, isToday, day],
  );
  const [operatingDay, setOperatingDay] = useState<string | null>(null);
  const [selected, setSelected] = useState<HesabuRowOut | null>(null);
  const [revision, setRevision] = useState(0);
  const mayRecord = can(actor, "cash_record");
  const canRecord = Boolean(operatingDay && mayRecord && takesCash(operatingDay, bounds.today));
  const close = useCallback(() => {
    setSelected(null);
    setRevision((value) => value + 1);
  }, []);
  const load = useCallback(
    async (params: ListParams, signal: AbortSignal) => {
      const page = await read(params, signal);
      setOperatingDay(page.day);

      return page;
    },
    [read],
  );
  const render: ListRenderItem<HesabuRowOut> = useCallback(
    ({ item }) => <MoneyCard row={item} canRecord={canRecord} onRecord={setSelected} />,
    [canRecord],
  );

  return (
    <>
      {focused ? <NoScreenCapture /> : null}
      <NativePagedList
        revision={revision}
        searchLabel="Search plates"
        searchMaxLength={16}
        pageSize={DEFAULT_PAGE_SIZE}
        load={load}
        rowKey={hesabuKey}
        renderItem={render}
        header={
          <>
            <ScreenHeading
              title="Every shilling in view."
              description={
                mayRecord && operatingDay && !canRecord
                  ? `Cash can be recorded up to ${CASH_DAYS_BACK} days back.`
                  : cashAdvice
              }
            />
            <DayBar span={span} bounds={bounds} onChange={choose} />
          </>
        }
      />
      {selected && operatingDay ? (
        <CashEntry row={selected} day={operatingDay} onClose={close} />
      ) : null}
    </>
  );
}
const hesabuKey = (row: HesabuRowOut) => row.vehicle_id;
const cashAdvice = "Review cash before following up on an estimated shortfall.";

const styles = StyleSheet.create({
  opened: {
    color: colors.info,
    fontSize: 12,
    fontWeight: "700",
  },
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
