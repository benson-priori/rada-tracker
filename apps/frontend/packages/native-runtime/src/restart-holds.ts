export type ReleaseHold = () => void;

/** Work a restart would lose. While anything is held, the app does not restart to use an update. */
export class RestartHolds {
  private readonly open = new Set<() => boolean>();
  private readonly closing = new Set<() => Promise<void>>();

  /** Holds until released, and, when `needed` is given, only while it says so. */
  take(needed: () => boolean = () => true): ReleaseHold {
    const hold = () => needed();
    this.open.add(hold);

    return () => {
      this.open.delete(hold);
    };
  }

  /** Something short the app does on its own, which a restart waits for instead of being refused. */
  before(finish: () => Promise<void>): ReleaseHold {
    const task = () => finish();
    this.closing.add(task);

    return () => {
      this.closing.delete(task);
    };
  }

  async settle(): Promise<void> {
    await Promise.all([...this.closing].map((finish) => finish()));
  }

  get held(): boolean {
    return [...this.open].some((needed) => needed());
  }
}

export const restartHolds = new RestartHolds();
