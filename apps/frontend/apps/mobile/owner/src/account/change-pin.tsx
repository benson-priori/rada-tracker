import { useNavigation } from "@react-navigation/native";
import { useEffect, useState } from "react";

import { glance } from "../auth/biometric";
import { PinReset } from "../auth/pin-reset";
import { AuthFrame } from "../auth/ui";
import { useOwnerSession } from "../context";

/** Change PIN while signed in: a code to this phone's own number, then the new PIN twice. */
export function ChangePinScreen() {
  const session = useOwnerSession();
  const navigation = useNavigation();
  const [phone, setPhone] = useState<string | null>(null);
  useEffect(() => {
    void session.device().then((device) => setPhone(device?.phone ?? null));
  }, [session]);

  return (
    <AuthFrame>
      {phone ? (
        <PinReset
          session={session}
          fixedPhone={phone}
          initialPhone={phone}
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
