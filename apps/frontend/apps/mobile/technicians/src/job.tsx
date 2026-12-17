import { ApiError } from "@rada/api-client";
import { colors } from "@rada/design-tokens";
import { formatTime } from "@rada/format";
import {
  createInstallOperations,
  INSTALL_CHECK_KINDS,
  installationReadiness,
  type InstallCheckKind,
  type InstallJob,
  jobIsOpen,
  RETURN_REASON_MAX,
} from "@rada/install";
import {
  useAppLocked,
  useNativeMutation,
  useNativeQuery,
  useRestartHold,
} from "@rada/native-runtime";
import { currentPhoneFix } from "@rada/native-runtime/location";
import { NativeButton, NativeCard, NativeError, NativeLabel } from "@rada/ui-native";
import { usePreventRemove } from "@react-navigation/native";
import type { NativeStackScreenProps } from "@react-navigation/native-stack";
import { CameraView, useCameraPermissions } from "expo-camera";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Alert,
  KeyboardAvoidingView,
  Modal,
  Platform,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";

import { type JobRoutes, useTechnicianSession } from "./context";
import { captureEvidence } from "./evidence";
import { TrackerPanel } from "./tracker-live";
const labels = {
  power: "Power & connection",
  ignition: "Ignition on, then off",
  gps: "Position matches this phone",
  sim: "Fitted SIM confirmed",
};

export function JobScreen({ route, navigation }: NativeStackScreenProps<JobRoutes, "Job">) {
  const session = useTechnicianSession();
  const { stepUp } = session;
  const operations = useMemo(() => createInstallOperations(session.http), [session.http]);
  const jobId = route.params.job.id;
  const current = useNativeQuery(
    useCallback(
      async (signal: AbortSignal) => {
        const [job, checks, photos] = await Promise.all([
          operations.get(jobId, signal),
          operations.checks(jobId, signal),
          operations.photos(jobId, signal),
        ]);

        return {
          job,
          checks,
          photos,
        };
      },
      [operations, jobId],
    ),
  );
  const reloadJob = current.reload;
  const job = current.data?.job ?? route.params.job;
  const visitOpen = jobIsOpen(job);
  useRestartHold(visitOpen);
  const [imei, setImei] = useState(job.imei ?? "");
  const [reason, setReason] = useState("");
  useEffect(() => {
    if (current.data) {
      setImei(current.data.job.imei ?? "");
    }
  }, [current.data]);
  const [scanning, setScanning] = useState(false);
  const locked = useAppLocked();
  const [permission, requestPermission] = useCameraPermissions();
  const camera = useNativeMutation(
    useCallback(async () => {
      if (!(permission?.granted || (await requestPermission()).granted)) {
        throw new ApiError(400, "camera_permission_required");
      }
      setScanning(true);
    }, [permission?.granted, requestPermission]),
  );
  const scan = useNativeMutation(
    useCallback((value: string) => operations.scan(job.id, value), [operations, job.id]),
  );
  const [windows, setWindows] = useState<Partial<Record<InstallCheckKind, string | null>>>({});
  const check = useNativeMutation(
    useCallback(
      async (kind: InstallCheckKind) => {
        await operations.beginCheck(job.id, kind);
        const run = await operations.runCheck(
          job.id,
          kind,
          kind === "gps" ? await currentPhoneFix() : undefined,
        );
        setWindows((open) => ({ ...open, [kind]: run.result === "pending" ? run.ends_at : null }));
        reloadJob();
      },
      [operations, job.id, reloadJob],
    ),
  );
  const photo = useNativeMutation(
    useCallback(
      async (kind: "before" | "after") => {
        await captureEvidence(operations, job.id, kind);
        reloadJob();
      },
      [operations, job.id, reloadJob],
    ),
  );
  const activate = useNativeMutation(
    useCallback(async () => {
      await stepUp();

      return operations.activate(job.id);
    }, [stepUp, operations, job.id]),
  );
  const jobReturn = useNativeMutation(
    useCallback((why: string) => operations.returnJob(job.id, why), [operations, job.id]),
  );
  const pending =
    camera.pending ||
    scan.pending ||
    check.pending ||
    photo.pending ||
    activate.pending ||
    jobReturn.pending;
  const requiresReview = [
    scan.error,
    check.error,
    photo.error,
    activate.error,
    jobReturn.error,
  ].some(
    (error) => error instanceof ApiError && (error.outcome === "unknown" || error.status === 409),
  );
  const blocked =
    pending || requiresReview || current.loading || !current.data || Boolean(current.error);
  usePreventRemove(pending, ({ data }) =>
    Alert.alert(
      "An action is still pending",
      "Leaving will not cancel a request already sent. Reload this job before trying the action again.",
      [
        {
          text: "Stay",
          style: "cancel",
        },
        {
          text: "Leave",
          onPress: () => navigation.dispatch(data.action),
        },
      ],
    ),
  );
  const scanDevice = async () => {
    const result = await scan.run(imei);
    if (result.ok) {
      reloadJob();
    }
  };
  const readiness = installationReadiness(
    job.id,
    current.data?.checks.items ?? [],
    current.data?.photos.items ?? [],
  );
  const reload = () => {
    scan.reset();
    check.reset();
    photo.reset();
    activate.reset();
    jobReturn.reset();
    reloadJob();
  };
  const confirmActivation = () =>
    Alert.alert(
      `Activate ${job.plate}?`,
      "This links the tracker, makes the vehicle live and may start billing. Rada will verify the evidence again before activation.",
      [
        {
          text: "Cancel",
          style: "cancel",
        },
        {
          text: "Activate",
          onPress: () => {
            void activate.run(undefined).then((result) => {
              if (result.ok) {
                reloadJob();
              }
            });
          },
        },
      ],
    );
  const confirmReturn = () =>
    Alert.alert(
      `Return ${job.plate}?`,
      "The job ends without activation and goes back to the office, which reads your reason and schedules the visit again.",
      [
        {
          text: "Cancel",
          style: "cancel",
        },
        {
          text: "Return job",
          style: "destructive",
          onPress: () => {
            void jobReturn.run(reason).then((result) => {
              if (result.ok) {
                setReason("");
                reloadJob();
              }
            });
          },
        },
      ],
    );

  return (
    <KeyboardAvoidingView
      style={styles.flex}
      behavior={Platform.OS === "ios" ? "padding" : "height"}
    >
      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        <Text style={styles.title}>{job.plate}</Text>
        <Text style={styles.description}>{summary(job)}</Text>
        <NativeCard>
          <NativeLabel>1 · Scan the tracker</NativeLabel>
          <Text style={styles.description}>
            Check that the tracker belongs on this assigned vehicle.
          </Text>
          <TextInput
            accessibilityLabel="Tracker IMEI"
            style={styles.input}
            keyboardType="number-pad"
            maxLength={15}
            value={imei}
            onChangeText={setImei}
            editable={!blocked && visitOpen}
          />
          <View style={styles.actions}>
            <NativeButton
              label="Scan label"
              disabled={blocked || !visitOpen}
              onPress={() => void camera.run(undefined)}
            />
            <NativeButton
              label="Confirm tracker"
              disabled={blocked || !/^\d{15}$/.test(imei) || !visitOpen}
              onPress={() => void scanDevice()}
            />
          </View>
          <NativeError error={camera.error ?? scan.error} />
        </NativeCard>
        {job.imei && job.status === "checks_running" ? (
          <TrackerPanel key={job.imei} port={operations} jobId={job.id} />
        ) : null}
        <NativeCard>
          <NativeLabel>2 · Installation evidence</NativeLabel>
          <Text style={styles.description}>
            Take a photo before fitting and another after the tracker is securely fitted.
          </Text>
          <NativeButton
            label={readiness.before ? "Before photo uploaded" : "Take before photo"}
            disabled={blocked || readiness.before || !job.imei || !visitOpen}
            onPress={() => void photo.run("before")}
          />
          <View style={styles.spacer} />
          <NativeButton
            label={readiness.after ? "After photo uploaded" : "Take after photo"}
            disabled={blocked || readiness.after || !job.imei || !visitOpen}
            onPress={() => void photo.run("after")}
          />
          <NativeError error={photo.error} />
        </NativeCard>
        <NativeCard>
          <NativeLabel>3 · Live checks</NativeLabel>
          <Text style={styles.description}>
            Stand beside the vehicle. For the ignition check, switch ignition on and then off.
          </Text>
          {INSTALL_CHECK_KINDS.map((kind) => {
            const until = windows[kind];
            const status = until
              ? `checking until ${formatTime(until)}, then check again`
              : (readiness.latest.get(kind)?.result ?? "not started");

            return (
              <View style={styles.check} key={kind}>
                <View style={styles.checkText}>
                  <Text style={styles.checkTitle}>{labels[kind]}</Text>
                  <Text style={status === "pass" ? styles.good : styles.description}>{status}</Text>
                </View>
                <NativeButton
                  label={until ? "Check again" : "Start"}
                  disabled={blocked || !job.imei || !visitOpen}
                  onPress={() => void check.run(kind)}
                />
              </View>
            );
          })}
          <NativeError error={check.error} />
        </NativeCard>
        <NativeError error={current.error} />
        <NativeButton
          label={current.loading ? "Loading latest job…" : "Reload latest job"}
          disabled={pending || current.loading}
          onPress={reload}
        />
        <NativeError error={activate.error} />
        <NativeButton
          label={
            job.status === "live"
              ? "Installation active"
              : activate.pending
                ? "Activating…"
                : "Activate installation"
          }
          disabled={blocked || !readiness.ready || !visitOpen}
          onPress={confirmActivation}
        />
        {visitOpen ? (
          <NativeCard>
            <NativeLabel>Can't finish this install?</NativeLabel>
            <Text style={styles.description}>
              Return the job with the reason. Nothing is activated, and the office schedules the
              visit again.
            </Text>
            <TextInput
              accessibilityLabel="Why the install cannot be finished"
              placeholder="For example: the owner was not there"
              style={styles.input}
              multiline
              maxLength={RETURN_REASON_MAX}
              value={reason}
              onChangeText={setReason}
              editable={!blocked}
            />
            <NativeError error={jobReturn.error} />
            <NativeButton
              label={jobReturn.pending ? "Returning…" : "Return job"}
              disabled={blocked || !reason.trim()}
              onPress={confirmReturn}
            />
          </NativeCard>
        ) : null}
      </ScrollView>
      <Modal
        visible={scanning && !locked}
        onRequestClose={() => setScanning(false)}
        animationType="slide"
      >
        <View style={styles.scanner}>
          <CameraView
            style={styles.flex}
            barcodeScannerSettings={{
              barcodeTypes: ["code128", "qr", "ean13"],
            }}
            onBarcodeScanned={({ data }) => {
              if (/^\d{15}$/.test(data)) {
                setImei(data);
                setScanning(false);
              }
            }}
          />
          <NativeButton label="Close scanner" onPress={() => setScanning(false)} />
        </View>
      </Modal>
    </KeyboardAvoidingView>
  );
}

function summary(job: InstallJob) {
  switch (job.status) {
    case "live":
      return "Installation is active.";
    case "returned":
      return `Returned: ${job.return_reason ?? "no reason recorded"}. The office will schedule it again.`;
    case "cancelled":
      return "This job was cancelled.";
    default:
      return "Follow every step. Activation is confirmed only when the service accepts all evidence.";
  }
}

const styles = StyleSheet.create({
  flex: {
    flex: 1,
  },
  content: {
    padding: 16,
    gap: 18,
    backgroundColor: colors.ground,
  },
  title: {
    fontSize: 28,
    fontWeight: "700",
    color: colors.night,
  },
  description: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 21,
    marginVertical: 8,
  },
  input: {
    marginVertical: 15,
    borderColor: colors.line,
    borderWidth: 1,
    borderRadius: 10,
    padding: 14,
    fontSize: 17,
    color: colors.ink,
  },
  actions: {
    gap: 10,
  },
  spacer: {
    height: 12,
  },
  check: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    paddingVertical: 13,
    borderBottomWidth: 1,
    borderColor: colors.line,
  },
  checkText: {
    flex: 1,
  },
  checkTitle: {
    fontSize: 13,
    fontWeight: "600",
    color: colors.night,
  },
  good: {
    color: "#126040",
    fontSize: 12,
    marginTop: 7,
  },
  scanner: {
    flex: 1,
    paddingBottom: 30,
    backgroundColor: colors.night,
  },
});
