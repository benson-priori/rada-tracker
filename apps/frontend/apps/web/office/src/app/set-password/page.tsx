import type { Metadata } from "next";

import SetPassword from "../../screens/set-password";

export const metadata: Metadata = {
  title: "Set your password · Rada Office",
  referrer: "no-referrer",
  robots: {
    index: false,
    follow: false,
  },
};

export default function Page() {
  return <SetPassword />;
}
