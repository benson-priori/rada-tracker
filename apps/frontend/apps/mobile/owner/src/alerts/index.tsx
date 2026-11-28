import { can } from "@rada/access";
import { createAlertCommands, createAlertPreferences } from "@rada/alerts";
import { ApiError } from "@rada/api-client";
import type { AlertOut, ListParams } from "@rada/contracts";
import { DEFAULT_PAGE_SIZE, isOperationAvailable } from "@rada/contracts";
import { brand, brandFonts } from "@rada/design-tokens";
import { useNativeMutation } from "@rada/native-runtime";
import { NativeButton, NativeError, NativePagedList } from "@rada/ui-native";
import { useRoute } from "@react-navigation/native";
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type ListRenderItem, Pressable, StyleSheet, Text, View } from "react-native";
import { z } from "zod";

import { useOwnerSession } from "../context";
import { useOperationQuery, useTrackingServices } from "../map/data";
import { useOpen } from "../map/open";
import { AlertRow, ScreenHeader } from "../map/parts";
import { alertTarget } from "../map/routes";
import { alertsEmptyText, alertsTitle } from "./copy";

const OpenedAlertSchema = z.object({
  alertId: z.guid(),
  notice: z.string().min(1).max(200),
});

const AlertItem = memo(function AlertItem({
  alert,
  opened,
  onSaved,
}: {
  alert: AlertOut;
  opened: boolean;
  onSaved: () => void;
}) {
  const session = useOwnerSession();
  const open = useOpen();
  const commands = useMemo(() => createAlertCommands(session.http), [session.http]);
  const mutation = useNativeMutation(
    useCallback(() => commands.acknowledge(alert.id), [commands, alert.id]),
  );
  const requiresReview =
    mutation.error instanceof ApiError &&
    (mutation.error.outcome === "unknown" || mutation.error.status === 409);
  const target = alertTarget(alert);
  const acknowledge = async () => {
    const result = await mutation.run(undefined);
    if (result.ok) {
      onSaved();
    }
  };

  return (
    <View style={styles.item}>
      {opened ? <Text style={styles.opened}>Opened from your notification</Text> : null}
      <AlertRow alert={alert} onPress={target ? () => open(target) : null} />
      <NativeError error={mutation.error} />
      {requiresReview ? <NativeButton label="Reload alerts" onPress={onSaved} /> : null}
      {can(session.actor, "alerts_manage") && alert.status === "open" ? (
        <View style={styles.ackRow}>
          <Pressable
            accessibilityRole="button"
            disabled={mutation.pending || requiresReview}
            onPress={() => void acknowledge()}
            style={[styles.ackBtn, (mutation.pending || requiresReview) && styles.ackBtnDisabled]}
          >
            <Text style={styles.ackText}>{mutation.pending ? "Saving…" : "Acknowledge"}</Text>
          </Pressable>
        </View>
      ) : null}
    </View>
  );
});

/**
 * Every alert the owner has switched on, newest first. Tapping one opens its bus; so does tapping its notification,
 * which carries only the alert id, so the alert is read back from the server first.
 */
export function AlertsScreen() {
  const session = useOwnerSession();
  const services = useTrackingServices();
  const preferencesStore = useMemo(() => createAlertPreferences(session.http), [session.http]);
  const open = useOpen();
  const [revision, setRevision] = useState(0);
  const [openCount, setOpenCount] = useState<number | null>(null);
  const onSaved = useCallback(() => setRevision((value) => value + 1), []);
  const opened = OpenedAlertSchema.safeParse(useRoute().params).data;
  const openedId = opened?.alertId ?? null;
  const notice = opened?.notice ?? null;
  const shownNotice = useRef(notice);
  const followed = useRef<string | null>(null);
  const [pushError, setPushError] = useState<unknown>(null);
  const preferences = useOperationQuery(
    "alertPreferences",
    useCallback((signal: AbortSignal) => preferencesStore.get(signal), [preferencesStore]),
  );
  useEffect(() => {
    if (notice && notice !== shownNotice.current) {
      shownNotice.current = notice;
      onSaved();
    }
  }, [notice, onSaved]);
  useEffect(() => {
    if (!openedId || !notice || followed.current === notice) {
      return;
    }
    if (!session.demo && !isOperationAvailable("alert")) {
      return;
    }
    followed.current = notice;
    const controller = new AbortController();
    setPushError(null);
    services.alerts.get(openedId, controller.signal).then(
      (alert) => {
        const target = alertTarget(alert);
        if (target && !controller.signal.aborted) {
          open(target);
        }
      },
      (error: unknown) => {
        if (!controller.signal.aborted) {
          setPushError(error);
        }
      },
    );

    return () => controller.abort();
  }, [openedId, notice, services, open, session.demo]);
  const load = useCallback(
    async (params: ListParams, signal: AbortSignal) => {
      const loaded = await services.alerts.list(params, signal);
      setOpenCount(loaded.items.filter((alert) => alert.status === "open").length);

      return loaded;
    },
    [services],
  );
  const render: ListRenderItem<AlertOut> = useCallback(
    ({ item }) => <AlertItem alert={item} opened={item.id === openedId} onSaved={onSaved} />,
    [onSaved, openedId],
  );

  return (
    <View style={styles.root}>
      <ScreenHeader
        title="Alerts"
        subtitle={openCount === null ? undefined : alertsTitle(openCount)}
      />
      <NativePagedList
        revision={revision}
        pageSize={DEFAULT_PAGE_SIZE}
        load={load}
        rowKey={alertKey}
        renderItem={render}
        emptyText={alertsEmptyText(preferences.data)}
        header={<NativeError error={pushError} />}
      />
    </View>
  );
}

const alertKey = (row: AlertOut) => row.id;

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: brand.cream,
  },
  item: {
    gap: 6,
  },
  ackRow: {
    flexDirection: "row",
    justifyContent: "flex-end",
  },
  ackBtn: {
    paddingHorizontal: 14,
    paddingVertical: 7,
    borderRadius: 10,
    backgroundColor: brand.navySoft,
    borderWidth: 1,
    borderColor: brand.line,
  },
  ackBtnDisabled: {
    opacity: 0.5,
  },
  ackText: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 12,
  },
  opened: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 13,
  },
});
