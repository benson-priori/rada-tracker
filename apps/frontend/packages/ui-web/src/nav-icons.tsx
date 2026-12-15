import {
  Banknote,
  Bell,
  BellRing,
  Building2,
  Car,
  ChartColumn,
  Circle,
  ClipboardCheck,
  Cpu,
  FlaskConical,
  LayoutDashboard,
  type LucideIcon,
  MapPinned,
  MessageSquareText,
  Package,
  Route,
  ScrollText,
  Settings2,
  ShieldCheck,
  Signpost,
  SlidersHorizontal,
  Truck,
  UserRound,
  Users,
  Wrench,
} from "lucide-react";

/** One icon per workspace section, by its nav href, for the owner and office sidebars. */
const NAV_ICONS: Record<string, LucideIcon> = {
  "/dashboard": LayoutDashboard,
  "/fleet": Truck,
  "/trips": Route,
  "/money": Banknote,
  "/alerts": Bell,
  "/reports": ChartColumn,
  "/rules-preview": FlaskConical,
  "/zones": MapPinned,
  "/stage-names": Signpost,
  "/team": Users,
  "/account": UserRound,
  "/customers": Building2,
  "/vehicles": Car,
  "/packages": Package,
  "/installations": ClipboardCheck,
  "/devices": Cpu,
  "/technicians": Wrench,
  "/staff": ShieldCheck,
  "/audit": ScrollText,
  "/sms-wordings": MessageSquareText,
  "/noise-visibility": SlidersHorizontal,
  "/alert-rules": BellRing,
  "/engine-settings": Settings2,
};

export function NavIcon({ href }: { href: string }) {
  const Icon = NAV_ICONS[href] ?? Circle;

  return <Icon size={18} aria-hidden="true" />;
}
