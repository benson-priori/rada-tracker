# Commissioning a new tracker

## The installer (at the vehicle)

1. Put a SIM with an active data bundle in the tracker, fit it and connect power and ignition.
2. Send a photo of the tracker label (IMEI) and the plate number.
3. Stay by the vehicle, with it outside, and switch the ignition on and off when asked.

## You

Once per batch of new trackers (until the FOTA WEB account exists, skip this):
register the IMEIs in FOTA WEB and assign the standard configuration file.

For each tracker, from this folder:

```powershell
.\commission.ps1 -Imei 354002395635202 -Plate "KDA 482Q"
```

The script, on the droplet:

1. allows the IMEI on the listener (a mistyped IMEI is refused by its check digit);
2. waits up to 10 minutes for the tracker to connect, with hints if it does not;
3. reads the settings in `profile.txt` and corrects any that differ;
4. asks the tracker for a live GPS fix and prints a map link;
5. tells you when to have the ignition switched ON and OFF, and watches for both;
6. marks the tracker commissioned.

Use `-SkipIgnition` for a tracker on a bench. Re-running is safe.

## Other commands (on the droplet)

| Command | What it does |
|---|---|
| `fmbctl devices` | allowed trackers, online state, plate, commissioned date |
| `fmbctl rejected` | trackers trying to connect that are not allowed yet |
| `fmbctl send <IMEI> getgps` | any Teltonika command; waits for the answer |
| `fmbctl history [IMEI]` | recent commands and answers |
| `fmbctl allow <IMEI>` | allow without commissioning |

## When it fails

| Step | Usual cause |
|---|---|
| Never connects | SIM without data bundle, no power, FOTA task not done, server not set |
| Shows in `fmbctl rejected` only | IMEI not allowed yet (commission does this) |
| No GPS fix | vehicle under a roof; move it into open sky and run again |
| Ignition not seen | ignition wire not connected to the tracker's ignition input |
