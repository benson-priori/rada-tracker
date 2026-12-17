export const LOOK_AGAIN_AFTER_MS = 60 * 60_000;

export type RestartOutcome = "restarting" | "held" | "failed";

export interface UpdatePorts {
  enabled: boolean;
  /** Whether the server has something this phone should take: a newer update, or an order to go back. */
  check: () => Promise<boolean>;
  download: () => Promise<void>;
  restart: () => Promise<void>;
  held: () => boolean;
  settle: () => Promise<void>;
  now: () => number;
}

/**
 * Looks for an update while the app stays open, and restarts into one only when the person asks. The phone itself
 * already looks at every start without delaying it, so this covers an app left open for days. A failed look is quiet:
 * the next one tries again.
 */
export class UpdateFlow {
  private lookedAt: number;
  private looking = false;
  private restarting = false;

  constructor(
    private readonly ports: UpdatePorts,
    private readonly lookAgainAfterMs = LOOK_AGAIN_AFTER_MS,
  ) {
    this.lookedAt = ports.now();
  }

  async look(): Promise<void> {
    const now = this.ports.now();
    if (!this.ports.enabled || this.looking || now - this.lookedAt < this.lookAgainAfterMs) {
      return;
    }
    this.looking = true;
    this.lookedAt = now;
    try {
      if (await this.ports.check()) {
        await this.ports.download();
      }
    } catch {
      return;
    } finally {
      this.looking = false;
    }
  }

  async restart(): Promise<RestartOutcome> {
    if (this.restarting) {
      return "restarting";
    }
    if (this.ports.held()) {
      return "held";
    }
    this.restarting = true;
    try {
      await this.ports.settle();
      if (this.ports.held()) {
        this.restarting = false;

        return "held";
      }
      await this.ports.restart();

      return "restarting";
    } catch {
      this.restarting = false;

      return "failed";
    }
  }
}

export interface RunningBundle {
  fromStore: boolean;
  id: string | null;
  madeAt: Date | null;
}

/** What to read out to support: when the running update was made and the first block of its id. */
export function runningUpdateText(
  bundle: RunningBundle,
  when: (at: Date) => string,
): string | null {
  if (!bundle.id) {
    return null;
  }
  if (bundle.fromStore) {
    return "No update since it was installed";
  }
  const code = bundle.id.slice(0, 8).toUpperCase();

  return bundle.madeAt ? `Update ${code}, ${when(bundle.madeAt)}` : `Update ${code}`;
}
