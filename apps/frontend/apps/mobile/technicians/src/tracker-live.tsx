import type { DeviceStatusOut, FixOut, IdentifyReplyOut } from "@rada/contracts";
import { colors } from "@rada/design-tokens";
import {
  type IdentifyPort,
  type TrackerFreshness,
  trackerFreshness,
  type TrackerLivePort,
} from "@rada/install";
import { NativeButton, NativeCard, NativeError, NativeLabel } from "@rada/ui-native";
import { Platform, StyleSheet, Text, View } from "react-native";

import { type IdentifyState, useIdentify, useScreenActive, useTrackerLive } from "./live-hooks";

const clock = new Intl.DateTimeFormat("en-KE", {
  timeZone: "Africa/Nairobi",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

const clockTime = (instant: string | null | undefined) =>
  instant && !Number.isNaN(Date.parse(instant)) ? clock.format(new Date(instant)) : "—";

function ago(ms: number): string {
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) {
    return `${seconds} s ago`;
  }
  const minutes = Math.round(seconds / 60);

  return minutes < 60 ? `${minutes} min ago` : `${Math.round(minutes / 60)} h ago`;
}

const ignitionLabel = (value: number | null) =>
  value === null ? "not reported" : value > 0 ? "on" : "off";

const voltageLabel = (millivolts: number | null) =>
  millivolts === null ? "not reported" : `${(millivolts / 1000).toFixed(1)} V`;

const speedLabel = (kmh: number | null) => (kmh === null ? "not reported" : `${kmh} km/h`);

const fixSummary = (fix: FixOut) =>
  [
    `speed ${speedLabel(fix.speed)}`,
    `ignition ${ignitionLabel(fix.ignition)}`,
    `${fix.sats} sats`,
    voltageLabel(fix.voltage_mv),
  ].join(" · ");

const FRESHNESS: Record<TrackerFreshness, { label: string; tone: "positive" | "warn" | "bad" }> = {
  reporting: { label: "Reporting", tone: "positive" },
  quiet: { label: "Quiet", tone: "warn" },
  connected: { label: "Connected, no report yet", tone: "warn" },
  offline: { label: "Not reporting", tone: "bad" },
};

const CHECK_WINDOWS = [
  ["power_started_at", "power"],
  ["ignition_started_at", "ignition"],
  ["gps_started_at", "gps"],
  ["sim_started_at", "sim"],
] as const;

const MAX_REPLY_CHARS = 2000;

function identifyMessage(state: IdentifyState): string | null {
  if (state.phase === "idle" || state.phase === "failed") {
    return null;
  }
  const reply = state.reply;
  if (state.phase === "stopped") {
    return "Stopped waiting when you left this screen. Ask again to see the answer.";
  }
  if (state.phase === "waiting") {
    return !reply
      ? "Asking the tracker…"
      : reply.status === "queued"
        ? "Queued. It goes out as soon as the tracker is connected."
        : `Sent at ${clockTime(reply.sent_at)}. Waiting for the tracker to answer…`;
  }
  if (!state.settled) {
    return "No answer yet. The request stays queued; ask again to keep waiting for it.";
  }
  if (reply?.status === "answered") {
    return `The tracker answered at ${clockTime(reply.answered_at)}.`;
  }
  if (reply?.status === "timeout") {
    return "The tracker took the request but did not answer within a minute. Check its power and signal, then ask again.";
  }
  if (reply?.status === "expired") {
    return "The request expired before the tracker connected. Check that it is powered and has signal, then ask again.";
  }

  return "The request was cancelled. Ask again.";
}

function IdentifyCard({
  port,
  jobId,
  active,
}: {
  port: IdentifyPort;
  jobId: string;
  active: boolean;
}) {
  const identify = useIdentify(port, jobId, active);
  const { state } = identify;
  const message = identifyMessage(state);
  const reply: IdentifyReplyOut | null = "reply" in state ? state.reply : null;

  return (
    <NativeCard>
      <NativeLabel>Identify the tracker</NativeLabel>
      <Text style={styles.description}>
        Ask the scanned tracker to report who it is, to confirm the unit in your hand is the one
        answering.
      </Text>
      <NativeButton
        label={state.phase === "waiting" ? "Waiting for the tracker…" : "Identify tracker"}
        disabled={state.phase === "waiting"}
        onPress={() => void identify.run()}
      />
      {message ? (
        <Text
          accessibilityLiveRegion="polite"
          style={reply?.status === "answered" ? styles.good : styles.description}
        >
          {message}
        </Text>
      ) : null}
      {reply?.status === "answered" && reply.response ? (
        <Text selectable style={styles.reply}>
          {reply.response.slice(0, MAX_REPLY_CHARS)}
        </Text>
      ) : null}
      <NativeError error={state.phase === "failed" ? state.error : null} />
    </NativeCard>
  );
}

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.detail}>
      <Text style={styles.detailLabel}>{label}</Text>
      <Text style={styles.detailValue}>{value}</Text>
    </View>
  );
}

function StatusDetails({ status }: { status: DeviceStatusOut }) {
  const freshness = trackerFreshness(status);
  const shown = FRESHNESS[freshness.state];
  const windows = CHECK_WINDOWS.filter(([key]) => status[key]).map(
    ([key, kind]) => `${kind} ${clockTime(status[key])}`,
  );

  return (
    <View>
      <View style={styles.badgeRow}>
        <Text style={[styles.badge, styles[shown.tone]]}>{shown.label}</Text>
        <Text style={styles.description}>
          {freshness.ageMs === null
            ? "No report in the last 15 minutes"
            : `Last report ${ago(freshness.ageMs)} · ${clockTime(status.received_at)}`}
        </Text>
      </View>
      {freshness.state === "quiet" ? (
        <Text style={styles.description}>
          A parked tracker can go minutes between reports. Switch the ignition on to make it report.
        </Text>
      ) : null}
      {status.quarantined ? (
        <Text style={[styles.notice, styles.bad]}>
          Rada has quarantined this tracker&apos;s reports, so they do not count for any check. Call
          the office before going on.
        </Text>
      ) : null}
      {freshness.clockBehindMs !== null ? (
        <Text style={[styles.notice, styles.warn]}>
          The tracker&apos;s clock is {ago(freshness.clockBehindMs).replace(" ago", "")} behind. Its
          reports are counted from when Rada received them.
        </Text>
      ) : null}
      <Detail label="Connection" value={status.online ? "connected" : "not connected"} />
      <Detail label="Satellites" value={status.sats === null ? "—" : String(status.sats)} />
      <Detail label="Ignition" value={ignitionLabel(status.ignition)} />
      <Detail label="Speed" value={speedLabel(status.speed)} />
      <Detail label="Supply" value={voltageLabel(status.voltage_mv)} />
      <Detail
        label="Position"
        value={
          status.lat === null || status.lon === null
            ? "—"
            : `${status.lat.toFixed(5)}, ${status.lon.toFixed(5)}`
        }
      />
      <Detail label="SIM reported" value={status.sim_iccid ?? "—"} />
      {status.attested_iccid ? (
        <Detail
          label="SIM confirmed"
          value={`${status.attested_iccid} · ${clockTime(status.attested_at)}`}
        />
      ) : null}
      {windows.length ? <Detail label="Checks started" value={windows.join(", ")} /> : null}
      <Text style={styles.updated}>Rada&apos;s clock at this read: {clockTime(status.at)}</Text>
    </View>
  );
}

function RecentFixes({ fixes }: { fixes: readonly FixOut[] }) {
  if (!fixes.length) {
    return <Text style={styles.description}>No positions in the last 15 minutes.</Text>;
  }

  return (
    <View>
      {[...fixes].reverse().map((fix) => (
        <View style={styles.fix} key={`${fix.time}|${fix.lat}|${fix.lon}`}>
          <Text style={styles.fixTime}>{clockTime(fix.time)}</Text>
          <Text style={styles.fixText}>{fixSummary(fix)}</Text>
        </View>
      ))}
    </View>
  );
}

function LiveCard({
  port,
  jobId,
  active,
}: {
  port: TrackerLivePort;
  jobId: string;
  active: boolean;
}) {
  const live = useTrackerLive(port, jobId, active);

  return (
    <NativeCard>
      <NativeLabel>Tracker live status</NativeLabel>
      <Text style={styles.description}>Updates every 15 seconds while this screen is open.</Text>
      {live.status ? (
        <StatusDetails status={live.status} />
      ) : live.loading ? (
        <Text style={styles.description}>Reading the tracker&apos;s status…</Text>
      ) : null}
      <Text style={styles.section}>Recent reports</Text>
      <RecentFixes fixes={live.fixes} />
      {live.paused ? (
        <Text style={styles.description}>Live updates paused. Refresh to try again.</Text>
      ) : null}
      <NativeError error={live.error} />
      <View style={styles.spacer} />
      <NativeButton
        label={live.loading ? "Refreshing…" : "Refresh now"}
        disabled={live.loading}
        onPress={live.refresh}
      />
    </NativeCard>
  );
}

/** The scanned unit's identify and live status, read only while its checks run. */
export function TrackerPanel({
  port,
  jobId,
}: {
  port: IdentifyPort & TrackerLivePort;
  jobId: string;
}) {
  const active = useScreenActive();

  return (
    <>
      <IdentifyCard port={port} jobId={jobId} active={active} />
      <LiveCard port={port} jobId={jobId} active={active} />
    </>
  );
}
const styles = StyleSheet.create({
  description: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 21,
    marginVertical: 8,
  },
  good: {
    color: "#126040",
    fontSize: 12,
    lineHeight: 21,
    marginVertical: 8,
  },
  positive: {
    color: "#126040",
    backgroundColor: colors.greenSoft,
  },
  warn: {
    color: colors.warning,
    backgroundColor: colors.warningSoft,
  },
  bad: {
    color: colors.danger,
    backgroundColor: colors.dangerSoft,
  },
  reply: {
    fontFamily: Platform.select({ ios: "Menlo", default: "monospace" }),
    fontSize: 11,
    lineHeight: 17,
    color: colors.ink,
    backgroundColor: colors.ground,
    borderRadius: 8,
    padding: 10,
  },
  badgeRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
    gap: 10,
  },
  badge: {
    fontSize: 11,
    fontWeight: "700",
    paddingHorizontal: 8,
    paddingVertical: 4,
    borderRadius: 6,
    overflow: "hidden",
  },
  notice: {
    fontSize: 12,
    lineHeight: 19,
    padding: 10,
    borderRadius: 8,
    marginVertical: 6,
  },
  detail: {
    flexDirection: "row",
    justifyContent: "space-between",
    gap: 12,
    paddingVertical: 6,
    borderBottomWidth: 1,
    borderColor: colors.line,
  },
  detailLabel: {
    color: colors.muted,
    fontSize: 12,
  },
  detailValue: {
    flexShrink: 1,
    textAlign: "right",
    color: colors.night,
    fontSize: 12,
    fontWeight: "600",
  },
  updated: {
    color: colors.muted,
    fontSize: 11,
    marginTop: 8,
  },
  section: {
    color: colors.night,
    fontSize: 13,
    fontWeight: "600",
    marginTop: 14,
  },
  fix: {
    flexDirection: "row",
    gap: 12,
    paddingVertical: 6,
    borderBottomWidth: 1,
    borderColor: colors.line,
  },
  fixTime: {
    color: colors.night,
    fontSize: 12,
    fontWeight: "600",
    fontVariant: ["tabular-nums"],
  },
  fixText: {
    flex: 1,
    color: colors.muted,
    fontSize: 12,
  },
  spacer: {
    height: 12,
  },
});
