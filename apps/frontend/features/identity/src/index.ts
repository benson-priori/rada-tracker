export type { NewStaff, OnboardOwner, StaffRole, UserCommands } from "./application/ports/commands";
export type { IdentityGateway } from "./application/ports/gateway";
export type { PhoneApprovals } from "./application/ports/phones";
export { createUserCommands } from "./infrastructure/commands";
export { createIdentityGateway } from "./infrastructure/http-gateway";
export {
  createPhoneApprovals,
  type PendingPhoneOut,
  type PendingPhonesOut,
  type PhoneApprovedOut,
  type PhoneDeclinedOut,
} from "./infrastructure/phones";
