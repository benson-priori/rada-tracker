import { ApiError } from "./client";
import type { ApiTransport, Decoder, TokenVault } from "./contracts";
import type { SessionTokens, TokenPair } from "./schemas";

export interface SessionCodecs {
  pair: Decoder<TokenPair>;
  session: {
    safeParse(input: unknown):
      | {
          success: true;
          data: SessionTokens;
        }
      | {
          success: false;
        };
  };
}
const noContent: Decoder<void> = {
  parse(value) {
    if (value !== undefined) {
      throw new Error("Unexpected response");
    }
  },
};

/** Session-scoped rotation coordinator. It never retries a rotating refresh request. */
export class SessionManager {
  private refreshFlight: {
    generation: number;
    promise: Promise<SessionTokens>;
  } | null = null;
  private generation = 0;
  private locallyLocked = false;
  private vaultFlight: Promise<void> = Promise.resolve();
  constructor(
    private readonly vault: TokenVault,
    private readonly auth: ApiTransport,
    private readonly codecs: SessionCodecs,
    private readonly now: () => number = Date.now,
    private readonly deviceHeaders: () => Promise<
      Readonly<Record<string, string>>
    > = async () => ({}),
  ) {}
  async accept(pair: TokenPair): Promise<void> {
    const validated = this.codecs.pair.parse(pair);
    this.generation += 1;
    const generation = this.generation;
    this.locallyLocked = false;
    try {
      await this.persist(
        {
          version: 1,
          pair: validated,
          accessExpiresAt: this.now() + validated.expires_in * 1000,
        },
        generation,
      );
    } catch {
      if (generation !== this.generation) {
        throw new ApiError(401, "session_changed");
      }
      await this.clear();
      throw new ApiError(401, "session_storage_failed");
    }
  }
  async read(): Promise<SessionTokens | null> {
    await this.vaultFlight;
    const raw = await this.vault.read();
    if (raw === null) {
      return null;
    }
    const parsed = this.codecs.session.safeParse(raw);
    if (parsed.success) {
      return parsed.data;
    }
    await this.clear();

    return null;
  }
  async headers(): Promise<Readonly<Record<string, string>>> {
    let session = await this.read();
    if (!session) {
      throw new ApiError(401, "unauthenticated");
    }
    if (session.locked || this.locallyLocked) {
      throw new ApiError(401, "logout_pending");
    }
    if (session.accessExpiresAt <= this.now() + 5_000) {
      session = await this.refresh(session);
    }
    if (session.locked || this.locallyLocked) {
      throw new ApiError(401, "logout_pending");
    }

    return {
      Authorization: `Bearer ${session.pair.access_token}`,
    };
  }
  /** Resolves once no renewal is under way and its tokens are stored. A restart before that would leave the phone
   *  holding a refresh token the server has already replaced, which signs the person out. */
  async settled(): Promise<void> {
    await this.refreshFlight?.promise.catch(() => undefined);
    await this.vaultFlight;
  }
  async clear(): Promise<void> {
    const generation = ++this.generation;
    this.locallyLocked = true;
    await this.queueVault(async () => {
      if (generation === this.generation) {
        await this.vault.clear();
      }
    });
  }
  async lock(): Promise<void> {
    this.locallyLocked = true;
    const generation = this.generation;
    await this.queueVault(async () => {
      if (generation !== this.generation) {
        return;
      }
      const raw = await this.vault.read();
      if (raw === null) {
        return;
      }
      const parsed = this.codecs.session.safeParse(raw);
      if (parsed.success) {
        await this.vault.write({
          ...parsed.data,
          locked: true,
        });
      } else {
        await this.vault.clear();
      }
    });
  }
  async revokeCurrent(): Promise<void> {
    let session = await this.read();
    if (!session) {
      return;
    }
    await this.lock();
    session = await this.read();
    if (!session) {
      return;
    }
    try {
      if (session.accessExpiresAt <= this.now()) {
        session = await this.refresh(session);
      }
      try {
        await this.auth.request(`/sessions/${session.pair.session_id}`, noContent, {
          method: "DELETE",
          headers: {
            Authorization: `Bearer ${session.pair.access_token}`,
          },
        });
      } catch (error) {
        if (!(error instanceof ApiError) || error.status !== 401) {
          throw error;
        }
        session = await this.refresh(session);
        await this.auth.request(`/sessions/${session.pair.session_id}`, noContent, {
          method: "DELETE",
          headers: {
            Authorization: `Bearer ${session.pair.access_token}`,
          },
        });
      }
      await this.clear();
    } catch (error) {
      if (error instanceof ApiError && (error.status === 404 || error.status === 401)) {
        await this.clear();

        return;
      }
      throw error;
    }
  }
  private refresh(session: SessionTokens): Promise<SessionTokens> {
    if (this.refreshFlight?.generation === this.generation) {
      return this.refreshFlight.promise;
    }
    const generation = this.generation;
    const promise = this.rotate(session, generation).finally(() => {
      if (this.refreshFlight?.promise === promise) {
        this.refreshFlight = null;
      }
    });
    this.refreshFlight = {
      generation,
      promise,
    };

    return promise;
  }
  private async rotate(session: SessionTokens, generation: number): Promise<SessionTokens> {
    try {
      const pair = await this.auth.request("/auth/refresh", this.codecs.pair, {
        method: "POST",
        body: {
          refresh_token: session.pair.refresh_token,
        },
        headers: await this.deviceHeaders(),
      });
      if (pair.session_id !== session.pair.session_id || pair.kind !== session.pair.kind) {
        throw new ApiError(502, "invalid_response", null, "unknown");
      }
      if (generation !== this.generation) {
        throw new ApiError(401, "session_changed");
      }
      const renewed: SessionTokens = {
        version: 1,
        pair,
        accessExpiresAt: this.now() + pair.expires_in * 1000,
        ...(session.locked || this.locallyLocked
          ? {
              locked: true,
            }
          : {}),
      };
      try {
        await this.persist(renewed, generation);
      } catch {
        if (generation !== this.generation) {
          throw new ApiError(401, "session_changed");
        }
        await this.clear();
        throw new ApiError(401, "session_storage_failed");
      }

      return renewed;
    } catch (error) {
      if (
        generation === this.generation &&
        error instanceof ApiError &&
        (error.status === 401 ||
          error.outcome === "unknown" ||
          error.outcome === "invalid_response")
      ) {
        await this.clear();
      }
      throw error;
    }
  }
  private queueVault<T>(action: () => Promise<T>): Promise<T> {
    const task = this.vaultFlight.then(action);
    this.vaultFlight = task.then(
      () => undefined,
      () => undefined,
    );

    return task;
  }
  private async persist(tokens: SessionTokens, generation: number): Promise<void> {
    await this.queueVault(async () => {
      if (generation !== this.generation) {
        throw new ApiError(401, "session_changed");
      }
      await this.vault.write({
        ...tokens,
        ...(this.locallyLocked
          ? {
              locked: true,
            }
          : {}),
      });
    });
    if (generation !== this.generation) {
      throw new ApiError(401, "session_changed");
    }
  }
}
