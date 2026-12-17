import type { Point } from "./area";

const KEEP_MS = 2 * 60 * 60 * 1000;

/** Where a stretch being named began, held in memory only, so the drive to its far end survives the app locking on
 *  the way. It belongs to one account and is dropped after two hours. */
export class AreaStart {
  private kept: { scope: string; point: Point; at: number } | null = null;

  keep(scope: string, point: Point, now: number): void {
    this.kept = { scope, point, at: now };
  }

  read(scope: string, now: number): Point | null {
    return this.kept?.scope === scope && now - this.kept.at < KEEP_MS ? this.kept.point : null;
  }

  waiting(now: number): boolean {
    return this.kept !== null && now - this.kept.at < KEEP_MS;
  }

  forget(): void {
    this.kept = null;
  }
}
