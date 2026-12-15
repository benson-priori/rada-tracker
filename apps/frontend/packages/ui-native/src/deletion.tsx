import { type DeletionRequest, type DeletionRequestOpened } from "@rada/contracts";
import { brand } from "@rada/design-tokens";
import { TriangleAlert } from "lucide-react-native";
import { useEffect, useState } from "react";
import { Modal, Pressable, StyleSheet, Text, View } from "react-native";

import { NativeError } from "./auth";
import { NativeActionRow, NativeCard } from "./controls";
import { type DeletionStage, deletionView } from "./deletion-view";

export interface NativeDeletionCardProps {
  load: () => Promise<DeletionRequest | null>;
  request: () => Promise<DeletionRequestOpened>;
  onRequested: () => void;
}

/** Compact row for the Access card; tapping opens a bottom-sheet confirmation modal. */
export function NativeDeletionRow({ load, request, onRequested }: NativeDeletionCardProps) {
  const [open, setOpen] = useState<DeletionRequest | null>(null);
  const [stage, setStage] = useState<DeletionStage>("idle");
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    let live = true;
    load()
      .then((current) => live && setOpen(current))
      .catch((caught: unknown) => live && setError(caught));

    return () => {
      live = false;
    };
  }, [load]);

  const send = () => {
    setStage("sending");
    setError(null);
    request()
      .then((opened) => {
        setOpen(opened.request);
        setStage("idle");
        onRequested();
      })
      .catch((caught: unknown) => {
        setError(caught);
        setStage("confirming");
      });
  };

  const view = deletionView(open, stage);
  const modalVisible = view.kind === "confirm";

  return (
    <>
      <NativeActionRow
        icon={TriangleAlert}
        title={view.kind === "requested" ? "Deletion requested" : "Delete account"}
        subtitle={view.kind === "requested" ? "Request pending" : "Remove your account permanently"}
        onPress={() => setStage("confirming")}
        disabled={view.kind === "requested"}
        tone="danger"
        showChevron={view.kind !== "requested"}
      />
      <NativeError error={error} />

      <Modal
        transparent
        visible={modalVisible}
        animationType="slide"
        onRequestClose={() => setStage("idle")}
      >
        <View style={styles.modalBg}>
          <View style={styles.sheet}>
            <View style={styles.sheetHead}>
              <Text style={styles.sheetTitle}>Delete your account?</Text>
              <Pressable
                accessibilityRole="button"
                onPress={() => setStage("idle")}
                style={styles.closeBtn}
              >
                <Text style={styles.closeText}>✕</Text>
              </Pressable>
            </View>
            <Text style={styles.sheetCopy}>
              Your access ends once your request is processed. This cannot be undone.
            </Text>
            <NativeError error={error} />
            <View style={styles.actions}>
              <Pressable
                accessibilityRole="button"
                disabled={view.kind === "confirm" && view.busy}
                onPress={() => setStage("idle")}
                style={styles.cancelBtn}
              >
                <Text style={styles.cancelText}>Cancel</Text>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                disabled={view.kind === "confirm" && view.busy}
                onPress={send}
                style={styles.confirmBtn}
              >
                <Text style={styles.confirmText}>
                  {view.kind === "confirm" && view.busy ? "Deleting…" : "Delete account"}
                </Text>
              </Pressable>
            </View>
          </View>
        </View>
      </Modal>
    </>
  );
}

export function NativeDeletionCard(props: NativeDeletionCardProps) {
  return (
    <NativeCard>
      <NativeDeletionRow {...props} />
    </NativeCard>
  );
}

const styles = StyleSheet.create({
  modalBg: {
    flex: 1,
    justifyContent: "flex-end",
    backgroundColor: "rgba(3, 14, 84, 0.45)",
  },
  sheet: {
    backgroundColor: brand.paper,
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    padding: 18,
    gap: 12,
  },
  sheetHead: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  sheetTitle: { color: brand.navy, fontSize: 17, fontWeight: "700" },
  closeBtn: {
    width: 30,
    height: 30,
    borderRadius: 15,
    backgroundColor: brand.cream,
    alignItems: "center",
    justifyContent: "center",
  },
  closeText: { color: brand.navy, fontSize: 14, fontWeight: "700" },
  sheetCopy: { color: brand.muted, fontSize: 13, lineHeight: 19 },
  actions: { flexDirection: "row", gap: 10, marginTop: 4 },
  cancelBtn: {
    flex: 1,
    minHeight: 42,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: brand.line,
    backgroundColor: brand.paper,
    alignItems: "center",
    justifyContent: "center",
  },
  cancelText: { color: brand.navy, fontSize: 13, fontWeight: "700" },
  confirmBtn: {
    flex: 1,
    minHeight: 42,
    borderRadius: 12,
    backgroundColor: brand.dangerSoft,
    alignItems: "center",
    justifyContent: "center",
  },
  confirmText: { color: brand.danger, fontSize: 13, fontWeight: "700" },
});
