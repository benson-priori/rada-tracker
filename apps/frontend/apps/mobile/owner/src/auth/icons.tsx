import { brand } from "@rada/design-tokens";
import { Fingerprint } from "lucide-react-native";

/** The fingerprint mark for the biometric sign-in prompts. */
export function FingerprintIcon({
  color = brand.navy,
  size = 24,
}: {
  color?: string;
  size?: number;
}) {
  return <Fingerprint color={color} size={size} strokeWidth={size >= 48 ? 1.6 : 2} />;
}
