import { createIdentityGateway } from "@rada/identity";
import { useNavigation } from "@react-navigation/native";
import { useEffect, useState } from "react";
import { ActivityIndicator } from "react-native";

import { glance } from "../auth/biometric";
import { PinReset } from "../auth/pin-reset";
import { AuthFrame, Body, Heading, LinkButton } from "../auth/ui";
import { useOwnerSession } from "../context";

/** Change PIN while signed in: a code to this account's email, then the new PIN twice. */
export function ChangePinScreen() {
  const session = useOwnerSession();
  const navigation = useNavigation();
  const [email, setEmail] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let live = true;
    void (async () => {
      const device = await session.device();
      let resolved = device?.email ?? null;
      if (!resolved && !session.demo) {
        const profile = await createIdentityGateway(session.http)
          .profile()
          .catch(() => null);
        resolved = profile?.email ?? null;
      }
      if (live) {
        setEmail(resolved);
        setReady(true);
      }
    })();

    return () => {
      live = false;
    };
  }, [session]);

  if (session.demo) {
    return (
      <AuthFrame>
        <Heading>Change PIN</Heading>
        <Body>PIN changes are disabled in sample data mode.</Body>
        <LinkButton label="Back" onPress={() => navigation.goBack()} />
      </AuthFrame>
    );
  }

  return (
    <AuthFrame>
      {!ready ? (
        <ActivityIndicator />
      ) : (
        <PinReset
          session={session}
          fixedEmail={email}
          initialEmail={email ?? ""}
          onUpdated={(pin) =>
            void glance
              .isOn()
              .then((on) => (on ? glance.turnOn(pin) : undefined))
              .catch(() => glance.turnOff())
          }
          onFinish={() => navigation.goBack()}
          onCancel={() => navigation.goBack()}
        />
      )}
    </AuthFrame>
  );
}
