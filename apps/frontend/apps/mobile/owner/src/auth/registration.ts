import type { DeviceEnrolment, NativeSession } from "@rada/native-runtime";

import { glance } from "./biometric";

/** Registers this phone for an account once its email code checks out. A glance PIN kept for the previous
 *  registration goes with it, so another owner's PIN never stays on the phone or gets sent for this account. */
export async function registerPhone(
  session: NativeSession,
  email: string,
  code: string,
): Promise<DeviceEnrolment> {
  const enrolment = await session.enrolDevice(email, code);
  try {
    await glance.turnOff();
  } catch (caught) {
    await enrolment.finish();
    throw caught;
  }

  return enrolment;
}
