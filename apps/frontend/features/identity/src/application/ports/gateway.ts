import type { Me } from "@rada/contracts";

export interface IdentityGateway {
  me(signal?: AbortSignal): Promise<Me>;
}
