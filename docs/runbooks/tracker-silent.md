# A tracker has gone silent

Alert 9 (`rada_positions_lag_seconds` above an hour in operating hours for one vehicle). Plan 9.2 failure 7
and 9.3 vector 7: crews unplug trackers at peak, so silence is a business signal, not only a technical one.
One silent tracker is different from every tracker silent; if it is every tracker, use
`docs/runbooks/listener-down.md`.

## Symptoms

- One vehicle's positions stop while others keep flowing.
- `devices list` shows it offline, or online with an old `last_seen`.
- Power-loss, unplug or jamming device events for that IMEI.

## First checks

```
ssh root@100.119.171.20
set -a; . /etc/rada/env; set +a
R=/opt/rada/current/.venv/bin/radactl
A=<your staff id>                       # every devices command is checked and audited as this user
$R devices list --actor "$A"
$R devices positions --actor "$A" <IMEI> --hours 6
$R devices rejected --actor "$A"
journalctl -u rada-listener -o cat | jq -c 'select(.imei=="<IMEI>")' | tail -30
```

| Observation | Likely cause | Next |
|---|---|---|
| last position ends abruptly, power-loss event just before | unplugged or fuse pulled | A |
| the owner's alert says the tracker lost power | the last report came without the vehicle's power | A |
| positions stop, no event, device offline | no GSM coverage, SIM bundle out, or power cut without the event | B |
| device online, positions have `sats` 0 or no fix | GPS blocked (indoor, metal, jammer) | C |
| the IMEI appears in `devices rejected` | the device was retired or replaced in inventory | D |
| ignition still 1, positions frozen at one point | tracker alive, vehicle parked (not a fault) | none |
| the same IMEI connecting from two peers | duplicate session, possible cloned IMEI | E |

## A. Power removed

The tracker reports power loss and runs on its backup battery for a short while, which is why the event
usually arrives. Tell the owner: the vehicle is not being tracked and collection cannot be checked for those
trips. Schedule a technician. Repeated unplugging on the same vehicle is a pattern worth showing the owner
alongside its collection share.

## B. No coverage, SIM, or silent power cut

```
$R devices send --actor "$A" <IMEI> getinfo --wait 120     # queued; answered when it reconnects
```
The command stays queued until the tracker returns, which is itself the test. Check the SIM's data bundle
(`docs/ops/dependencies.md`). A tracker in a parked vehicle in a basement is simply out of coverage.

## C. No GPS fix

```
$R devices send --actor "$A" <IMEI> getgps --wait 120
```
A tracker that answers with no fix is powered and online but cannot see satellites: usually parked under
cover. If it persists while the vehicle is clearly moving, suspect a jammer (IO 249) or a damaged antenna and
schedule a technician.

## D. Retired or replaced in inventory

A device that is no longer in stock is refused and counted. Either it was retired by mistake (`devices
list` shows its status) or the tracker was swapped and the new IMEI was never added. Add the correct device to
stock; do not re-accept a retired IMEI to make the alert stop.

## E. Duplicate session or cloned IMEI

`device.duplicate_session` means two peers used the same IMEI. The listener keeps the newest and closes the
older, which is right for a reconnect through a NAT change, and suspicious if the two peers persist. Check
the ICCID attestation result for that device: a mismatch is flagged (`SIM matches NO`) but does not quarantine its
positions. If attestation failed, treat it as a possible spoof and tell the security track at once, since its
positions keep counting.

## Verification

```
$R devices positions --actor "$A" <IMEI> --hours 1
curl -s 127.0.0.1:9101/metrics | grep rada_positions_lag_seconds
```
Positions resuming and the lag gauge falling for that plate.

## Follow-up

- Record which vehicles go silent and for how long; the owner's weekly "data coverage" line depends on it.
- A tracker that goes silent repeatedly at the same time of day is a crew pattern, not a fault: show the
  owner, do not escalate it as an outage.
