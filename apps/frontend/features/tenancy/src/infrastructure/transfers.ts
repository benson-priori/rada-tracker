import type { ApiTransport } from "@rada/api-client";
import {
  operationPath,
  type TransferOut,
  TransferOutSchema,
  type TransfersOut,
  TransfersOutSchema,
  type TransferStartedOut,
  TransferStartedOutSchema,
  TransferStartInSchema,
} from "@rada/contracts";
import { z } from "zod";

const Uuid = z.string().uuid();

export {
  type TransferOut,
  TransferOutSchema,
  type TransfersOut,
  TransfersOutSchema,
  type TransferStartedOut,
  TransferStartedOutSchema,
  TransferStartInSchema,
};

export function createTransfersGateway(http: ApiTransport) {
  const read = (signal?: AbortSignal) => (signal ? { signal } : {});

  return {
    list: (signal?: AbortSignal) =>
      http.request(operationPath("transfersList"), TransfersOutSchema, read(signal)),
    start: (phone: string) =>
      http.request(operationPath("transferStart"), TransferStartedOutSchema, {
        method: "POST",
        body: TransferStartInSchema.parse({ phone }),
      }),
    cancel: (transferId: string) =>
      http.request(
        operationPath("transferCancel", { transferId: Uuid.parse(transferId) }),
        z.undefined(),
        { method: "DELETE" },
      ),
    myList: (signal?: AbortSignal) =>
      http.request(operationPath("myTransfers"), TransfersOutSchema, read(signal)),
    accept: (transferId: string) =>
      http.request(
        operationPath("myTransferAccept", { transferId: Uuid.parse(transferId) }),
        TransferOutSchema,
        { method: "POST" },
      ),
    decline: (transferId: string) =>
      http.request(
        operationPath("myTransferDecline", { transferId: Uuid.parse(transferId) }),
        z.undefined(),
        { method: "DELETE" },
      ),
    staffList: (tenantId: string, signal?: AbortSignal) =>
      http.request(
        operationPath("staffTransfersList", { tenantId: Uuid.parse(tenantId) }),
        TransfersOutSchema,
        read(signal),
      ),
    staffConfirm: (transferId: string) =>
      http.request(
        operationPath("staffTransferConfirm", { transferId: Uuid.parse(transferId) }),
        TransferOutSchema,
        { method: "POST" },
      ),
    staffCancel: (transferId: string) =>
      http.request(
        operationPath("staffTransferCancel", { transferId: Uuid.parse(transferId) }),
        z.undefined(),
        { method: "DELETE" },
      ),
  };
}
