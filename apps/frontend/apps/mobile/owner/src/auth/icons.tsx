import { brand } from "@rada/design-tokens";
import { Fingerprint, ScanFace } from "lucide-react-native";

import { GLANCE_WORDS, type GlanceKind } from "./rules";

/** The face or fingerprint mark for the biometric sign-in prompts, whichever this phone uses. */
export function GlanceIcon({
  kind,
  color = brand.navy,
  size = 24,
}: {
  kind: GlanceKind;
  color?: string;
  size?: number;
}) {
  const Mark = GLANCE_WORDS[kind].icon === "face" ? ScanFace : Fingerprint;

  return <Mark color={color} size={size} strokeWidth={size >= 48 ? 1.6 : 2} />;
}
