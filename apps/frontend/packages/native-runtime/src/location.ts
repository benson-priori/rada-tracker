import { ApiError } from "@rada/api-client";
import * as Location from "expo-location";

export interface PhoneFix {
  lat: number;
  lon: number;
  accuracy_m: number;
}

/** Where the phone is now: the first fix as accurate as asked, or the best one so far when the wait runs out. */
export async function currentPhoneFix({
  goodEnoughM = Infinity,
  waitMs = 20_000,
}: { goodEnoughM?: number; waitMs?: number } = {}): Promise<PhoneFix> {
  const permission = await Location.requestForegroundPermissionsAsync();
  if (!permission.granted) {
    throw new ApiError(400, "location_permission_required");
  }

  return new Promise((resolve, reject) => {
    let subscription: Location.LocationSubscription | null = null;
    let best: PhoneFix | null = null;
    let settled = false;
    const finish = (settle: () => void) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timer);
      subscription?.remove();
      settle();
    };
    const fail = (error: unknown) =>
      finish(() =>
        reject(error instanceof Error ? error : new ApiError(400, "location_unavailable")),
      );
    const timer = setTimeout(() => {
      const kept = best;
      if (kept) {
        finish(() => resolve(kept));
      } else {
        fail(new ApiError(504, "request_timeout"));
      }
    }, waitMs);
    void Location.watchPositionAsync(
      {
        accuracy: Location.Accuracy.High,
        timeInterval: 1000,
        distanceInterval: 0,
      },
      ({ coords }) => {
        if (!coords.accuracy || coords.accuracy <= 0) {
          fail(new ApiError(400, "location_unavailable"));

          return;
        }
        const fix = { lat: coords.latitude, lon: coords.longitude, accuracy_m: coords.accuracy };
        if (!best || fix.accuracy_m < best.accuracy_m) {
          best = fix;
        }
        if (fix.accuracy_m <= goodEnoughM) {
          finish(() => resolve(fix));
        }
      },
    ).then((value) => {
      subscription = value;
      if (settled) {
        value.remove();
      }
    }, fail);
  });
}
