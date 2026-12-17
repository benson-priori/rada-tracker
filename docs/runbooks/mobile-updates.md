# Updating the phone apps without the store

The owner app and Rada Fundi can take a change over the air, through EAS Update, when the change is only code, wording or
pictures. Anything that changes the native side still goes through Google Play and the App Store.

## What people see

- The phone looks for an update each time the app starts, and again when someone comes back to an app that has been open
  for an hour. The app never waits for this. With no signal it opens as usual and says nothing.
- A downloaded update is used at the next start. Until then Home (owner), Jobs (Fundi) and Account show "An update is
  ready" with **Restart now**.
- The app never restarts by itself. **Restart now** is refused while a PIN or form is open, a job is open in Fundi, a
  place is half named, or a request is still being sent.
- Account shows the store version and, under it, the update in use, such as `Update 3F9C21AB, 17 Dec 2026, 14:05`. Ask
  for both lines when someone reports a problem.

## Which way does my change go?

| Change                                                                     | Goes by     |
| -------------------------------------------------------------------------- | ----------- |
| Screens, wording, rules, images, API calls, certificate pins               | Update      |
| A native package added, removed or upgraded; Expo or React Native upgraded | Store build |
| `app.json` or `app.config.ts`: permissions, icons, splash screen, plugins  | Store build |

You do not have to judge this. Each build carries a fingerprint of its native side as its runtime version, and the tool
refuses to publish when the code here has another one. `status` shows which builds an update would reach.

Every build up to owner Android 10, owner iPhone 12, Fundi Android 6 and Fundi iPhone 5 has the runtime `1.0.0`. The
tool never publishes to it, so those phones keep working and get nothing over the air. They join once they install a
store build made from this code.

## Publish

You need `eas-cli` (`npm install --global eas-cli`), a sign-in with `eas login`, and a clean checkout of `main` with
`npm ci` run in `apps/frontend`. Run these from `apps/frontend`.

1. See where things stand:

   ```
   node tooling/mobile-update.mjs status --app owner
   ```

2. Rehearse. This makes every check and builds the update, but sends nothing:

   ```
   node tooling/mobile-update.mjs publish --app owner --platform android --message "Fix the trip list"
   ```

3. Read the app, platform, channel, runtime and builds it prints. Run the same line with `--yes` to publish.
4. Do the same with `--platform ios`, and with `--app fundi` if the change touches both apps.
5. On a phone, open the app, wait a minute, close it, open it again, and compare Account with the code the tool printed.

Never run `eas update` by hand. It ignores the settings in `eas.json`, so the update would carry no certificate pins and
the app would not start. The tool builds with the store profile's settings and reads the address and every pin back out
of the finished update before it sends it.

Publishing is refused when files are not committed, the commit is not on `main` (production only), installed packages
differ from the lockfile, the pins have expired, or the native side differs from the newest store build. After a newer
store build exists, `--build 11` updates build 11 from its own older code.

`--channel preview` publishes to preview builds instead.

## Roll back

1. Rehearse. It prints what is taken back and what phones get instead:

   ```
   node tooling/mobile-update.mjs rollback --app owner --platform android --message "Trip list is empty"
   ```

2. Check the `Phones get` line, then add `--yes`. Do the other platform too.

Phones get the update before it, or the store version if there was none. Add `--to-store` to go straight to the store
version. Use it when rolling back for the second time in a row: the update "before" is then the bad one you already took
back.

A phone follows at its next start with a signal, and uses it at the start after that, or on **Restart now**.

If an update crashes before its first screen appears, the phone goes back to the last version that worked by itself. A
fault that shows later needs the rollback above.

## Try it on a phone before relying on it

This has not been done yet. It needs one new build of each app on a phone.

1. Install the new build, and note the Account lines: `No update since it was installed`.
2. Publish a small wording change. Open, wait, reopen. Check the wording and the new Account line.
3. Publish a second change and use **Restart now**. Check it is refused with a form open.
4. Roll back once and check the first change is back. Roll back with `--to-store` and check Account says
   `No update since it was installed`.
5. Turn on flight mode and open the app. It must open as fast as before.
6. Check the owner map still shows on Android while an update is running.

## Limits and rules

Checked on 17 December 2026.

- The Expo account is on the Free plan: 1,000 phones updated and 100 GiB a month, and 15 Android and 15 iPhone builds.
- Signed updates need Expo's Production or Enterprise plan. Until then an update is protected by HTTPS and by who can sign
  in to the Expo account, so keep two-step sign-in on for everyone in it. Do not add a signing certificate to `app.json`
  before the plan allows it: phones would then refuse every update.
- Apple allows downloaded JavaScript that does not change what the app is for. Google allows it as long as the app
  downloads no native code. Use updates for fixes and small changes to what was reviewed, and send new features through
  the stores.
- Google Play and TestFlight still update the whole app in the usual way.

## Adding native modules or offline work later

- `apps/frontend/apps/mobile/owner/fingerprint.config.cjs` keeps the Maps keys and the Firebase file out of the
  fingerprint, because Expo's builders have them and other computers do not. If `app.config.ts` starts reading another
  setting from the environment, add it there. `tests/mobile-runtime.test.mjs` fails when the two sides stop matching.
- A queue of unsent work must hold off restarts. `packages/sync/README.md` says how.
