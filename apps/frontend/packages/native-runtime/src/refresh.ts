import { pollDelayAfter } from "@rada/api-client";

export interface RefreshTimers {
  now: () => number;
  random: () => number;
  setTimeout: (run: () => void, ms: number) => unknown;
  clearTimeout: (handle: unknown) => void;
}

const systemTimers: RefreshTimers = {
  now: () => Date.now(),
  random: () => Math.random(),
  setTimeout: (run, ms) => setTimeout(run, ms),
  clearTimeout: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
};

/**
 * When a screen that shows moving figures, such as the live map, reads them again. It re-reads every `intervalMs`
 * while the screen is in sight and the app is in front, and never otherwise, because every read is charged to the
 * person's daily API allowance. A failed read waits longer each time (`pollDelayAfter`); a refusal that will not
 * change by itself, such as a permission taken away or the session ended, stops it until a read succeeds again.
 * Every read counts, whoever started it, so a pull to refresh or a return to the app moves the next re-read back
 * instead of adding one, and a screen that comes back into sight late reads at once.
 */
export class LiveRefresh {
  private live = false;
  private reading = false;
  private failures = 0;
  private dueAt: number | null = null;
  private timer: unknown = null;

  constructor(
    private readonly intervalMs: number,
    private readonly refresh: () => void,
    private readonly timers: RefreshTimers = systemTimers,
  ) {}

  /** Whether the screen is in sight with the app in front. */
  watch(live: boolean): void {
    this.live = live;
    this.plan();
  }

  started(): void {
    this.reading = true;
    this.cancel();
  }

  succeeded(): void {
    this.reading = false;
    this.failures = 0;
    this.dueAt = this.timers.now() + this.intervalMs;
    this.plan();
  }

  failed(error: unknown): void {
    this.reading = false;
    this.failures += 1;
    const wait = pollDelayAfter(error, this.intervalMs, this.failures, this.timers.random());
    this.dueAt = wait === null ? null : this.timers.now() + wait;
    this.plan();
  }

  stop(): void {
    this.live = false;
    this.cancel();
  }

  private plan(): void {
    this.cancel();
    if (!this.live || this.reading || this.dueAt === null) {
      return;
    }
    this.timer = this.timers.setTimeout(
      () => {
        this.timer = null;
        this.dueAt = null;
        this.refresh();
      },
      Math.max(0, this.dueAt - this.timers.now()),
    );
  }

  private cancel(): void {
    if (this.timer !== null) {
      this.timers.clearTimeout(this.timer);
      this.timer = null;
    }
  }
}
