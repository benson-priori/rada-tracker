"use client";

import type { ReportsGateway } from "@rada/reports";
import { Button, Notice, Panel } from "@rada/ui-web";
import { ErrorNotice } from "@rada/ui-web/client";

import { useTripExport } from "./use-trip-export";

export function TripExport({
  reports,
  to,
  days,
}: {
  reports: ReportsGateway;
  to: string;
  days: number;
}) {
  const download = useTripExport(reports, to, days);

  return (
    <Panel>
      <div className="panel-heading">
        <div>
          <h2>Download trip records</h2>
          <span>
            {days === 1 ? "1 operating day" : `${days} operating days`} ending {to}
          </span>
        </div>
        <Button disabled={download.pending} onClick={() => void download.prepare()}>
          {download.pending ? "Preparing CSV…" : "Prepare trip CSV"}
        </Button>
        {download.pending ? (
          <Button className="ghost" onClick={download.cancel}>
            Cancel export
          </Button>
        ) : null}
      </div>
      <div className="panel-body">
        <p>
          The CSV includes trips and the financial figures you are allowed to see. Keep downloaded
          files private. For large fleets, choose a shorter period.
        </p>
        {download.error ? <ErrorNotice error={download.error} /> : null}
        {download.file ? (
          <Notice>
            <span role="status">Your CSV is ready. </span>
            <a className="rada-button" href={download.file.href} download={download.file.filename}>
              Download CSV
            </a>
          </Notice>
        ) : null}
      </div>
    </Panel>
  );
}
