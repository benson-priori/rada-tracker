import type { DeviceEnrolment, NativeSession } from "@rada/native-runtime";

import { glance } from "./biometric";

/** Registers this phone for a number once its SMS code checks out. A glance PIN kept for the previous
 *  registration goes with it, so another owner's PIN never stays on the phone or gets sent for this number. */
export async function registerPhone(
  session: NativeSession,
  phone: string,
  code: string,
): Promise<DeviceEnrolment> {
  const enrolment = await session.enrolDevice(phone, code);
  try {
    await glance.turnOff();
  } catch (caught) {
    await enrolment.finish();
    throw caught;
  }

  return enrolment;
}
