import { useNavigation } from "@react-navigation/native";
import { useEffect, useState } from "react";

import { glance } from "../auth/biometric";
import { PinReset } from "../auth/pin-reset";
import { AuthFrame } from "../auth/ui";
import { useOwnerSession } from "../context";

/** Change PIN while signed in: a code to this account's email, then the new PIN twice. */
export function ChangePinScreen() {
  const session = useOwnerSession();
  const navigation = useNavigation();
  const [email, setEmail] = useState<string | null>(null);
  useEffect(() => {
    void session.device().then((device) => setEmail(device?.email ?? null));
  }, [session]);

  return (
    <AuthFrame>
      {email ? (
        <PinReset
          session={session}
          fixedEmail={email}
          initialEmail={email}
          onUpdated={(pin) =>
            void glance
              .isOn()
              .then((on) => (on ? glance.turnOn(pin) : undefined))
              .catch(() => glance.turnOff())
          }
          onFinish={() => navigation.goBack()}
          onCancel={() => navigation.goBack()}
        />
      ) : null}
    </AuthFrame>
  );
}
