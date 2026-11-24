# Sprint 5: trip CSV downloads

The existing API already authorizes and streams `GET /reports/trips.csv`. This
increment connects it to the owner reports screen. API, database and business
rules remain unchanged.

## Threat model and invariants

Assets are fleet trip records, financial visibility, account credentials and tenant
scope. Actors include unauthorized members, members outside the selected vehicle
scope, a cross-site caller and an upstream returning malformed or oversized data.
Boundaries are browser to BFF, BFF to API and the user's explicit file download.

- API permissions and database scope remain authoritative. The export control is
  shown only to members with `export`; successful report reads do not grant it.
- The API's generated query contract validates the required operating-day anchor
  and the 1–31-day range. A shared helper supplies a deterministic safe filename.
- Binary formats do not pass through JSON parsing. CSV must have the expected media
  type and valid UTF-8, and an error response still uses the shared JSON envelope.
- Preparation completes before a download link exists. An interrupted, cancelled
  or oversized response produces no downloadable partial file. Deadlines and
  refresh behavior remain those of the existing read transport.
- Browser and BFF memory are bounded by an 8 MiB CSV response cap. The server
  already pages export rows in the database. Larger exports require a narrower
  date range; an asynchronous export/storage service is future backend work.
- A period, tenant, page or user change cancels preparation and releases its object
  URL. Downloads are explicitly initiated by the user. No file enters browser
  storage or an offline cache. Sample workspaces do not export invented records.
- CSV contents, including hidden-money blanks and the server's formula escaping,
  are preserved. Filename and response headers cannot come from arbitrary upstream
  header values. Logs retain request metadata without file contents or credentials.

## Responsibilities and verification

The shared transport handles bounded decoding and errors. Contracts own operation
matching, query validation and filenames. The report adapter owns the export port.
The BFF maps the result to a private attachment response. An app hook owns request
state, cancellation and URL cleanup; the component renders controls and status.
No generic download framework or new dependency is needed for this one format.

Tests cover query/permission boundaries, literal route matching, Unicode/BOM
preservation, JSON errors, response caps, deadlines and cancellation. Browser
journeys cover a real downloadable file from fixtures, no export permission,
errors, changing periods and cancellation. Actual local BFF tests exercise
upstream bytes, cookies, scope headers and private attachment headers. Existing
source, web/mobile build and browser gates stay enabled.
