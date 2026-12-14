import { ArrowRight } from "lucide-react";

/** The arrow that ends a "go on" button or link ("Sign in", "View all"). Decorative: the words carry the meaning,
 * so screen readers and test selectors see only the label. */
export function NextIcon({ size = 16 }: { size?: number }) {
  return <ArrowRight className="next-icon" size={size} aria-hidden="true" />;
}
