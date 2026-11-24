# Commissioning a tracker

Grown from `apps/legacy-fmb-listener/RUNBOOK.md`, which drove the SQLite listener over SSH from a laptop. The
Rada path is the same five checks, run server side through `radactl`. The installer still does almost nothing:
fit the tracker, switch the ignition when asked, send a photo of the label.

Until `radactl install` ships (week 2, app session), Ops runs the steps below; the Fundi app will later call
the same endpoints.

## The installer, at the vehicle

1. Put a SIM with an active data bundle in the tracker, fit it, connect power and ignition.
2. Send a photo of the tracker label (IMEI) and the plate.
3. Stay with the vehicle, outside, and switch the ignition on and off when asked.

## Ops, on the droplet

```
ssh root@100.119.171.20
set -a; . /etc/rada/env; set +a
R=/opt/rada/current/.venv/bin/radactl
A=<your staff id>
```
Every `devices` command runs as `--actor "$A"`, the staff user it is checked and audited as. Super and ops may run
every one, support only the reads; until go-live the only staff user is the bootstrap one (`first-test-drive.md` step 3).

### 1. Add the tracker to stock

```
$R devices add --actor "$A" <IMEI> --model FMB140 --plate "<PLATE>"      # or FMB150
```
A mistyped IMEI is refused by its Luhn check digit (`imei_check_digit`), which is the point of typing it
rather than pasting it. The model decides the configuration profile: the FMB140 and FMB150 differ in their
CAN parameter ids.

### 2. Wait for it to come online

```
$R devices list --actor "$A"
$R devices rejected --actor "$A"        # it knocks here if the IMEI is not in stock yet
journalctl -u rada-listener -o cat -f | jq -c 'select(.imei=="<IMEI>")'
```
Expect `accepted` then `ACK` within ten minutes. If nothing arrives, the table in
`docs/runbooks/tracker-silent.md` section B applies (SIM bundle, coverage, power), plus: the tracker may still
be configured for another server, which FOTA WEB or an SMS `setparam 2004` fixes.

### 3. Check the configuration profile

```
$R devices send --actor "$A" <IMEI> "getparam 2004" --wait 90
$R devices send --actor "$A" <IMEI> getinfo --wait 90
```
The command is one argument: quote anything with a space, or argparse refuses the extra word. Compare against
the stored profile for the model and correct any parameter that differs. The legacy `commission.py` did this in
a loop; the server-side check runner does the same once `install` ships.

**I/O the platform reads.**
- **Total Odometer (AVL ID 16, metres) must stay enabled in every profile.** Reports take each day's km from it.
  Before step 5, check that the first records carry it (`io` has `"16"`). A FOTA WEB push replaces the whole
  configuration, so the stored profile must keep it too.
- **CAN data (FMB140 with LV-CAN200) arrives only if** the element is enabled in the profile and the vehicle's
  program supports it (AVL ID 100 is the program number). Our units have sent no fuel element yet: 84 (level,
  litres x 0.1), 89 (level, %) and 107 (fuel consumed, counted). See "Follow-up".

### 3b. Lock it down (every tracker, every model)

Nobody but our server talks to a tracker, and it sends its backlog in the order the trip engine reads it.

| Setting | Parameter | Value | Why |
|---|---|---|---|
| Bluetooth radio | 800 | `0` (off) | factory state is visible with PIN 5555 (802), so anyone in range can reconfigure it |
| Second server mode | 2010 | `0` (disabled) | no copy of positions to a server we do not run (2007 to 2009 are its address) |
| SMS login and password | 3003, 3004 | random per tracker, at most 5 characters | empty means anyone who knows the SIM number can SMS commands |
| Records sorting ("Sort by") | 1002 | `1` (oldest first) | the default `0` sends a buffered backlog newest first; see below |

Why sorting matters: the worker reads positions newer than its cursor (`telemetry.positions_since`). A record
that arrives after a newer one from an earlier packet lands behind the cursor and never reaches the trip
engine. The listener counts them as `rada_listener_records_out_of_order_total` (alert 33); a tracker sending
newest first shows as a steady stream, and its trips miss records. ID 1002 is from Teltonika's FMB parameter
lists (FMB130, FMB140, FMB150 and the FMB family template on wiki.teltonika-gps.com, "Sort by": Uint8,
0 newest, 1 oldest, default 0), checked 2026-10-23.

```
$R devices send --actor "$A" <IMEI> "setparam 800:0;2010:0;1002:1" --wait 90
$R devices send --actor "$A" <IMEI> "getparam 800;2010;1002" --wait 90
```
Keep a `getparam` to four IDs or fewer: larger batches time out. Set and read the SMS credentials with the
credentials tool, never by typing them into a command line that lands in the shell history and the command log;
on the legacy listener that is `fmbctl lock <IMEI>` and `fmbctl credentials <IMEI>`. The legacy lock applies 800
and 2010 but not 1002 yet; until it does, queue `setparam 1002:1` with `fmbctl send <IMEI> "setparam 1002:1"`.
The user decides when the setting goes to the trackers already in the field (it goes with the KDM295M lockdown
batch). Before the first batch, read `getparam 1002` from one tracker on the bench to confirm the ID and its
default on our firmware.

### 4. Live checks (the three that decide billing)

| Check | How | Pass |
|---|---|---|
| tracker online | `$R devices list --actor "$A"` | last seen under 60 s ago |
| tracker at the vehicle | compare the latest position with the installer's reported location | within 100 m |
| ignition works | ask for ignition on, then off | both edges seen within 5 minutes |

```
$R devices positions --actor "$A" <IMEI> --hours 1       # watch IO 239 flip 1 then 0
```
Billing starts only when all three pass. That is a product rule, not a formality: a tracker that cannot see
ignition cannot derive trips.

### 5. Mark it commissioned

```
$R devices commissioned --actor "$A" <IMEI>
```

## When it fails

| Step | Usual cause |
|---|---|
| never connects | SIM without a data bundle, no power, tracker still pointed at another server |
| shows only in `devices rejected` | IMEI not in stock, or typed wrongly and accepted elsewhere |
| no GPS fix | vehicle under a roof; move it into open sky and retry |
| ignition not seen | the ignition wire is not on the tracker's ignition input |
| ICCID attestation mismatch | the SIM in the tracker is not the one in inventory: flagged in Office and `show`, positions keep counting (below) |

### An ICCID attestation mismatch

The listener asks every tracker for its SIM (`getimeiccid`) once each time it connects. When the reported SIM is
not the inventory SIM, Rada flags it and keeps its positions (flag only, the user's decision 2026-11-08). Office
shows a "SIM changed" panel on the tracker; `show` gives both ICCIDs:
```
$R devices show --actor "$A" <IMEI>      # quarantined no, inventory SIM, reported SIM, SIM matches NO
```
- **The reported SIM is the right one** (the installer fitted a new SIM and its ICCID matches the label photo):
  `$R devices clear-quarantine --actor "$A" <IMEI> --accept-iccid --expected-iccid <the reported SIM from show>`.
  It becomes the inventory SIM. `attestation_changed` means the tracker reported another SIM after your `show`, so
  nothing was written: run `show` again and decide on the SIM it gives now. `iccid_in_use` means another device
  holds it, so find out which before going on.
  In Office this is "Use reported SIM" on the tracker, behind the same authenticator check.
- **The inventory SIM is the right one:** refit it, wait for the tracker to reconnect, and check that `show` now
  says `SIM matches   yes`. Nothing else to clear.
- **Nobody can account for the swap:** tell the user and the security track. A tracker whose SIM changed
  without a job is a tamper signal, not paperwork, and its positions keep counting until someone acts.

## Follow-up

- Record the plate, IMEI, model, SIM and the date; inventory is the system of record, not a spreadsheet.
- A tracker commissioned against a droplet address rather than the reserved IP is a future outage: check
  `getparam 2004` points at the reserved IP (`docs/runbooks/rebuild-droplet.md`).
- Re-read `getparam 800;2010;1002` after a FOTA configuration push, which replaces the whole configuration, and
  after a firmware update. Check that ID 16 still arrives.
- **Fuel from CAN is not a feature until a bench check shows it**, on one unit with the ignition on:
  1. Read the program number (AVL ID 100). Compare it with Teltonika's LV-CAN200 vehicle list for that make,
     model and year.
  2. Confirm the fuel elements are enabled in the profile.
  3. Watch for 84, 89 or 107.
  Fuel the vehicle does not broadcast never appears, whatever the profile says. ALL-CAN300 is a paid licence
  (FOTA WEB) that reads more, but it adds no fuel the vehicle does not send.
