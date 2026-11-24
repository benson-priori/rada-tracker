import type { ListParams } from "@rada/contracts";
import { colors } from "@rada/design-tokens";
import { formatDate, formatTime } from "@rada/format";
import {
  createInstallGateway,
  type InstallJob,
  type JobDateChoice,
  jobDateRange,
} from "@rada/install";
import { NativeButton, NativeCard, NativePagedList } from "@rada/ui-native";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { memo, useCallback, useMemo, useState } from "react";
import { type ListRenderItem, Pressable, StyleSheet, Text, View } from "react-native";

import { type JobRoutes, useTechnicianSession } from "./context";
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

export function JobsScreen({ navigation }: NativeStackScreenProps<JobRoutes, "Jobs">) {
  const account = useCallback(() => navigation.navigate("Account"), [navigation]);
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
      header={
        <View style={styles.heading}>
          <NativeButton label="Account & sessions" onPress={account} />
          {session.demo ? (
            <Text style={styles.sample}>SAMPLE DATA · no live device is activated</Text>
          ) : null}
          <Text style={styles.title}>My installations.</Text>
          <Text style={styles.detail}>
            Jobs assigned to you, for the fleets you are allowed to serve.
          </Text>
          <JobFilters
            status={status}
            date={dates.choice}
            onStatus={setStatus}
            onDate={chooseDate}
          />
        </View>
      }
    />
  );
}
const styles = StyleSheet.create({
  heading: {
    paddingVertical: 14,
    gap: 10,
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
