import { ApiError } from "@rada/api-client";
import { colors } from "@rada/design-tokens";
import { formatTime } from "@rada/format";
import {
  createInstallOperations,
  INSTALL_CHECK_KINDS,
  installationReadiness,
  type InstallCheckKind,
} from "@rada/install";
import { useNativeMutation, useNativeQuery } from "@rada/native-runtime";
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
import { captureEvidence, currentPhoneFix } from "./evidence";
const labels = {
  power: "Power & connection",
  ignition: "Ignition on, then off",
  gps: "Position matches this phone",
  sim: "Fitted SIM confirmed",
};

export function JobScreen({ route, navigation }: NativeStackScreenProps<JobRoutes, "Job">) {
  const session = useTechnicianSession();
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
  const [imei, setImei] = useState(job.imei ?? "");
  useEffect(() => {
    if (current.data) {
      setImei(current.data.job.imei ?? "");
    }
  }, [current.data]);
  const [scanning, setScanning] = useState(false);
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
    useCallback(() => operations.activate(job.id), [operations, job.id]),
  );
  const pending =
    camera.pending || scan.pending || check.pending || photo.pending || activate.pending;
  const requiresReview = [scan.error, check.error, photo.error, activate.error].some(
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

  return (
    <KeyboardAvoidingView
      style={styles.flex}
      behavior={Platform.OS === "ios" ? "padding" : "height"}
    >
      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        <Text style={styles.title}>{job.plate}</Text>
        <Text style={styles.description}>
          {job.status === "live"
            ? "Installation is active."
            : "Follow every step. Activation is confirmed only when the service accepts all evidence."}
        </Text>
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
            editable={!blocked && job.status !== "live"}
          />
          <View style={styles.actions}>
            <NativeButton
              label="Scan label"
              disabled={blocked || job.status === "live"}
              onPress={() => void camera.run(undefined)}
            />
            <NativeButton
              label="Confirm tracker"
              disabled={blocked || !/^\d{15}$/.test(imei) || job.status === "live"}
              onPress={() => void scanDevice()}
            />
          </View>
          <NativeError error={camera.error ?? scan.error} />
        </NativeCard>
        <NativeCard>
          <NativeLabel>2 · Installation evidence</NativeLabel>
          <Text style={styles.description}>
            Take a photo before fitting and another after the tracker is securely fitted.
          </Text>
          <NativeButton
            label={readiness.before ? "Before photo uploaded" : "Take before photo"}
            disabled={blocked || readiness.before || !job.imei || job.status === "live"}
            onPress={() => void photo.run("before")}
          />
          <View style={styles.spacer} />
          <NativeButton
            label={readiness.after ? "After photo uploaded" : "Take after photo"}
            disabled={blocked || readiness.after || !job.imei || job.status === "live"}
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
                  disabled={blocked || !job.imei || job.status === "live"}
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
          disabled={blocked || !readiness.ready || job.status === "live"}
          onPress={confirmActivation}
        />
      </ScrollView>
      <Modal visible={scanning} onRequestClose={() => setScanning(false)} animationType="slide">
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
