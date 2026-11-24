import type { InitialState, NavigationState } from "@react-navigation/native";

/** Where the owner was when the app locked, held in memory only, so the PIN unlock returns to that screen. It belongs
 *  to one account: its routes carry that account's vehicle and trip ids, so another account starts at Home. */
export class KeptNavigation {
  private kept: { scope: string; state: NavigationState } | null = null;

  remember(scope: string | null, state: NavigationState | undefined): void {
    this.kept = scope && state ? { scope, state } : null;
  }

  restore(scope: string | null): InitialState | undefined {
    return scope !== null && this.kept?.scope === scope ? this.kept.state : undefined;
  }
}
