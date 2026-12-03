"use client";

import { ApiError } from "@rada/api-client";
import { stageRefusal } from "@rada/fleet";
import { Notice } from "@rada/ui-web";
import { ErrorNotice } from "@rada/ui-web/client";

/** A sentence for a refusal the stage forms expect, else the general error with its reference. */
export function StageRefusal({ error }: { error: unknown }) {
  const sentence = stageRefusal(error instanceof ApiError ? error.code : null);

  return sentence ? <Notice tone="warning">{sentence}</Notice> : <ErrorNotice error={error} />;
}
