import type { ListParams } from "@rada/contracts";
import { brand, colors } from "@rada/design-tokens";
import { formatDate, formatTime } from "@rada/format";
import {
  createInstallGateway,
  type InstallJob,
  type JobDateChoice,
  jobDateRange,
} from "@rada/install";
import { NativeCard, NativePagedList, NativeUpdateNotice } from "@rada/ui-native";
import type { BottomTabScreenProps } from "@react-navigation/bottom-tabs";
import type { CompositeScreenProps } from "@react-navigation/native";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { memo, useCallback, useMemo, useState } from "react";
import { type ListRenderItem, Pressable, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { type JobRoutes, type TechnicianTabParams, useTechnicianSession } from "./context";
import { JobFilters, type JobStatusChoice, jobStatusLabel } from "./job-filters";
const JobCard = memo(function JobCard({
  job,
  open,
}: {
  job: InstallJob;
  open: (job: InstallJob) => void;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`Open installation for ${job.plate}`}
      onPress={() => open(job)}
    >
      <NativeCard>
        <View style={styles.row}>
          <Text style={styles.plate}>{job.plate}</Text>
          <Text style={styles.tag}>{jobStatusLabel(job.status)}</Text>
        </View>
        <Text style={styles.detail}>
          {formatDate(job.scheduled_for)} · from {formatTime(job.scheduled_for)}
        </Text>
        <Text style={styles.detail}>
          {job.imei ? `Tracker ${job.imei}` : "Tracker not scanned"}
        </Text>
        <Text style={styles.open}>Open installation →</Text>
      </NativeCard>
    </Pressable>
  );
});
const jobKey = (job: InstallJob) => job.id;

export function JobsScreen({
  navigation,
}: CompositeScreenProps<
  BottomTabScreenProps<TechnicianTabParams, "Jobs">,
  NativeStackScreenProps<JobRoutes>
>) {
  const session = useTechnicianSession();
  const gateway = useMemo(() => createInstallGateway(session.http), [session.http]);
  const [status, setStatus] = useState<JobStatusChoice>("all");
  const [dates, setDates] = useState<{
    choice: JobDateChoice;
    range: ReturnType<typeof jobDateRange>;
  }>({ choice: "any", range: {} });
  const chooseDate = useCallback(
    (choice: JobDateChoice) => setDates({ choice, range: jobDateRange(choice, new Date()) }),
    [],
  );
  const load = useCallback(
    (params: ListParams, signal: AbortSignal) =>
      gateway.list(
        {
          ...params,
          ...(status === "all" ? {} : { status }),
          ...dates.range,
        },
        signal,
      ),
    [gateway, status, dates],
  );
  const open = useCallback(
    (job: InstallJob) =>
      navigation.navigate("Job", {
        job,
      }),
    [navigation],
  );
  const render: ListRenderItem<InstallJob> = useCallback(
    ({ item }) => <JobCard job={item} open={open} />,
    [open],
  );

  return (
    <NativePagedList
      load={load}
      rowKey={jobKey}
      renderItem={render}
      stickyTop={
        <SafeAreaView edges={["top", "left", "right"]} style={styles.stickyWrap}>
          <View style={styles.stickyHeader}>
            <Text accessibilityRole="header" style={styles.headerTitle}>
              Rada Fundi
            </Text>
          </View>
          <View style={styles.filterBar}>
            <JobFilters
              status={status}
              date={dates.choice}
              onStatus={setStatus}
              onDate={chooseDate}
            />
          </View>
        </SafeAreaView>
      }
      header={
        <View style={styles.heading}>
          {session.demo ? (
            <Text style={styles.sample}>SAMPLE DATA · no live device is activated</Text>
          ) : null}
          <NativeUpdateNotice canWait />
          <Text style={styles.title}>My installations.</Text>
          <Text style={styles.detail}>
            Jobs assigned to you, for the fleets you are allowed to serve.
          </Text>
        </View>
      }
    />
  );
}
const styles = StyleSheet.create({
  stickyWrap: {
    backgroundColor: brand.paper,
    borderBottomWidth: 1,
    borderBottomColor: brand.line,
  },
  stickyHeader: {
    height: 48,
    paddingHorizontal: 14,
    justifyContent: "center",
    backgroundColor: brand.paper,
  },
  headerTitle: {
    fontSize: 17,
    fontWeight: "700",
    color: brand.navy,
  },
  filterBar: {
    paddingHorizontal: 12,
    paddingBottom: 10,
    backgroundColor: brand.paper,
  },
  heading: {
    paddingVertical: 8,
    gap: 6,
  },
  title: {
    fontSize: 28,
    fontWeight: "700",
    color: colors.night,
  },
  plate: {
    fontSize: 20,
    fontWeight: "700",
    color: colors.night,
  },
  row: {
    flexDirection: "row",
    justifyContent: "space-between",
    gap: 10,
  },
  tag: {
    color: colors.warning,
    fontSize: 11,
    backgroundColor: colors.warningSoft,
    padding: 5,
    borderRadius: 5,
  },
  detail: {
    color: colors.muted,
    fontSize: 13,
    lineHeight: 22,
    marginTop: 7,
  },
  open: {
    color: colors.night,
    fontSize: 12,
    fontWeight: "700",
    marginTop: 14,
  },
  sample: {
    color: colors.warning,
    backgroundColor: colors.warningSoft,
    padding: 10,
    borderRadius: 8,
    fontSize: 10,
  },
});
