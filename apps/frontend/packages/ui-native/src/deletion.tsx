import { type DeletionRequest, type DeletionRequestOpened } from "@rada/contracts";
import { colors } from "@rada/design-tokens";
import { useEffect, useState } from "react";
import { StyleSheet, Text } from "react-native";

import { NativeError } from "./auth";
import { NativeButton, NativeCard, NativeLabel } from "./controls";
import { type DeletionStage, deletionView } from "./deletion-view";

export interface NativeDeletionCardProps {
  load: () => Promise<DeletionRequest | null>;
  request: () => Promise<DeletionRequestOpened>;
  onRequested: () => void;
}

export function NativeDeletionCard({ load, request, onRequested }: NativeDeletionCardProps) {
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
        onRequested();
      })
      .catch((caught: unknown) => {
        setError(caught);
        setStage("confirming");
      });
  };

  const view = deletionView(open, stage);

  return (
    <NativeCard>
      <NativeLabel>Delete account</NativeLabel>
      {view.kind === "requested" ? <Text style={styles.text}>{view.text}</Text> : null}
      {view.kind === "offer" ? (
        <NativeButton label={view.action} onPress={() => setStage("confirming")} />
      ) : null}
      {view.kind === "confirm" ? (
        <>
          <Text style={styles.title}>{view.title}</Text>
          {view.lines.map((line) => (
            <Text key={line} style={styles.text}>
              {line}
            </Text>
          ))}
          <NativeButton label={view.confirm} onPress={send} disabled={view.busy} />
          <NativeButton
            label="Keep my account"
            onPress={() => setStage("idle")}
            disabled={view.busy}
          />
        </>
      ) : null}
      <NativeError error={error} />
    </NativeCard>
  );
}

const styles = StyleSheet.create({
  title: { color: colors.night, fontSize: 16, fontWeight: "700", marginBottom: 6 },
  text: { color: colors.night, fontSize: 14, marginBottom: 6 },
});
