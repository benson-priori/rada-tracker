import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const load = (name) => import(pathToFileURL(`${process.env.RADA_CORE_BUILD}/${name}.mjs`).href);
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const source = (file) => fs.readFileSync(path.join(root, file), "utf8");
const { brand, brandPairs, MIN_INPUT_FONT_SIZE } = await load("tokens");
const {
  codeFromInput,
  codeProblem,
  CODES_HELD,
  GLANCE_WORDS,
  glanceKind,
  glanceStore,
  holdAfterRefusal,
  holdAfterSend,
  isCompleteCode,
  newPinProblem,
  pinUpdatedText,
  pressPinKey,
  resendSecondsLeft,
  signInErrorText,
} = await load("ownerAuthRules");
const { KeptNavigation } = await load("ownerKeptNavigation");

function luminance(hex) {
  const [r, g, b] = [1, 3, 5].map((at) => {
    const channel = parseInt(hex.slice(at, at + 2), 16) / 255;

    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });

  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a, b) {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);

  return (light + 0.05) / (dark + 0.05);
}

const WHITE = new Set(["#fff", "#ffffff", "white"]);

test("the brand kit holds the three brand colours", () => {
  assert.equal(brand.navy, "#030e54");
  assert.equal(brand.orange, "#ff6d00");
  assert.equal(brand.cream, "#ffeedc");
});

test("no brand text pair puts white on orange, and every pair reads at 4.5:1 or better", () => {
  for (const { text, on } of brandPairs) {
    const pair = `${text} on ${on}`;
    assert.ok(
      !(WHITE.has(brand[text].toLowerCase()) && brand[on] === brand.orange),
      `${pair} is white on orange`,
    );
    assert.ok(contrast(brand[text], brand[on]) >= 4.5, `${pair} reads below 4.5:1`);
  }
  assert.ok(
    brandPairs.some(({ text, on }) => text === "navy" && on === "orange"),
    "orange surfaces carry navy text",
  );
});

test("no owner style puts white text on an orange background", () => {
  for (const file of [...sourcesUnder("apps/mobile/owner/src"), "apps/mobile/owner/App.tsx"]) {
    for (const block of source(file).match(/\{[^{}]*\}/g) ?? []) {
      if (/backgroundColor:\s*(brand\.orange|"#ff6d00")/i.test(block)) {
        assert.doesNotMatch(
          block,
          /\bcolor:\s*(brand\.paper|"#fff(fff)?"|"white"|colors\.card)/i,
          `${file} draws white text on orange`,
        );
      }
    }
  }
});

test("email and code fields are at least 16 pt so iOS does not zoom", () => {
  assert.equal(MIN_INPUT_FONT_SIZE, 16);
  const ui = source("apps/mobile/owner/src/auth/ui.tsx");
  assert.match(ui, /fontSize: Math\.max\(MIN_INPUT_FONT_SIZE, \d+\)/);
  const code = ui.match(/code: \{[^}]*\}/)?.[0] ?? "";
  assert.ok(Number(code.match(/fontSize: (\d+)/)?.[1]) >= 16, "code field font size");
});

test("the email field keeps exactly what the owner types and normalises only on submit", () => {
  const ui = source("apps/mobile/owner/src/auth/ui.tsx");
  const field = ui.slice(
    ui.indexOf("export function EmailField"),
    ui.indexOf("export function CodeField"),
  );
  assert.match(field, /onChangeText=\{onChange\}/);
  const step = source("apps/mobile/owner/src/auth/phone-step.tsx");
  assert.match(step, /onChange=\{setTyped\}/);
  assert.match(step, /const email = normaliseEmail\(typed\);/);
  assert.doesNotMatch(step, /setTyped\((?!initial)[^)]/);
});

test("the code field is one input the phone can fill from the email", () => {
  const ui = source("apps/mobile/owner/src/auth/ui.tsx");
  const field = ui.slice(ui.indexOf("export function CodeField"), ui.indexOf("const KEYS"));
  assert.equal(field.match(/<TextInput/g)?.length, 1);
  assert.match(field, /textContentType="oneTimeCode"/);
  assert.match(field, /autoComplete="one-time-code"/);
  assert.match(field, /maxLength=\{6\}/);
  assert.match(field, /onChangeText=\{\(text\) => onChange\(codeFromInput\(text\)\)\}/);
});

test("a typed, pasted or auto-filled code keeps its six digits", () => {
  assert.equal(codeFromInput("123456"), "123456");
  assert.equal(codeFromInput("123 456"), "123456");
  assert.equal(codeFromInput("Your Rada code is 482913"), "482913");
  assert.equal(codeFromInput("4829131"), "482913");
  assert.equal(codeFromInput("48"), "48");
  assert.ok(isCompleteCode(codeFromInput(" 482-913 ")));
  assert.ok(!isCompleteCode("48291"));
});

test("a new PIN entered twice is refused when easy, short or different", () => {
  const easy = (pin) => pin === "1234";
  assert.equal(newPinProblem("1234", "1234", easy), "easy");
  assert.equal(newPinProblem("4829", "4828", easy), "mismatch");
  assert.equal(newPinProblem("482", "482", easy), "incomplete");
  assert.equal(newPinProblem("4829", "4829", easy), null);
});

test("the new-PIN screen uses the shared easy-PIN rule from contracts", () => {
  const screen = source("apps/mobile/owner/src/auth/new-pin.tsx");
  assert.ok(screen.includes(`import { isEasyPin } from "@rada/contracts";`));
  assert.equal(screen.match(/newPinProblem\([^)]*isEasyPin\)/g)?.length, 2);
});

test("the PIN pad takes four digits and deletes the last", () => {
  let pin = "";
  for (const key of ["4", "8", "x", "2", "9", "7"]) {
    pin = pressPinKey(pin, key);
  }
  assert.equal(pin, "4829");
  assert.equal(pressPinKey(pin, "delete"), "482");
  assert.equal(pressPinKey("", "delete"), "");
});

test("a new code can be sent 60 seconds after the last one", () => {
  const hold = holdAfterSend(1_000);
  assert.equal(resendSecondsLeft(null, 5_000), 0);
  assert.equal(resendSecondsLeft(hold, 1_000), 60);
  assert.equal(resendSecondsLeft(hold, 60_500), 1);
  assert.equal(resendSecondsLeft(hold, 61_000), 0);
  assert.equal(resendSecondsLeft(hold, -3_600_000), 60, "a clock that moves back adds no wait");
});

test("a refused code moves the resend timer to the server's wait, and one message goes with it", () => {
  const sent = holdAfterSend(0);
  const refusal = new Error("rate_limited");
  const held = holdAfterRefusal(sent, refusal, 2_101, 46_000);
  assert.equal(resendSecondsLeft(sent, 46_000), 14);
  assert.equal(resendSecondsLeft(held, 46_000), 2_101);
  assert.equal(codeProblem(refusal, held, 2_101), CODES_HELD);
  assert.doesNotMatch(CODES_HELD, /\d/, "the timer alone says how long");
  assert.equal(codeProblem(refusal, held, 0), null, "the message ends with the timer");
  const wrongCode = new Error("invalid_code");
  assert.equal(codeProblem(wrongCode, held, 2_101), wrongCode);
  assert.equal(codeProblem(null, sent, 14), null);
});

test("a send that fails with no wait named keeps the timer already running", () => {
  const sent = holdAfterSend(0);
  assert.equal(holdAfterRefusal(sent, new Error("network_unavailable"), null, 5_000), sent);
  assert.equal(holdAfterRefusal(null, new Error("network_unavailable"), null, 5_000), null);
});

test("a new phone leaves the used code's screen before its second code is sent", () => {
  const signIn = source("apps/mobile/owner/src/auth/sign-in.tsx");
  assert.match(signIn, /await registerPhone\(session, email, code\);\s*codes\.spent\(\);/);
  assert.match(signIn, /setStage\("confirm"\);\s*await codes\.send\(email\);/);
  assert.match(signIn, /stage === "confirm" && email && !codes\.waiting \? \(\s*<NextCodeStep/);
  const reset = source("apps/mobile/owner/src/auth/pin-reset.tsx");
  assert.match(reset, /await registerPhone\(session, email, value\);\s*codes\.spent\(\);/);
  assert.match(reset, /registered && !codes\.waiting\) \{\s*return \(\s*<NextCodeStep/);
  for (const screen of [signIn, reset]) {
    assert.doesNotMatch(screen, /session\.sendCode/);
  }
});

test("a PIN lockout says how long it lasts", () => {
  assert.match(signInErrorText("pin_locked", 600), /Try again in 10 minutes/);
  assert.match(signInErrorText("pin_locked", 45), /Try again in 45 s/);
  assert.match(signInErrorText("invalid_pin", null), /PIN is not right/);
  assert.match(signInErrorText("too_many_attempts", 120), /Try again in 2 minutes/);
  assert.match(signInErrorText("pin_too_easy", null), /harder to guess/);
  assert.equal(signInErrorText("something_else", null), null);
});

test("a PIN reset says how many other sessions were signed out", () => {
  assert.equal(pinUpdatedText(0), "PIN updated.");
  assert.match(pinUpdatedText(1), /other phone or browser was signed out/);
  assert.match(pinUpdatedText(3), /other phones and browsers were signed out \(3\)/);
});

test("the owner app opens on Home, Fleet, Alerts, Reports and Account, with Fleet taking a status", () => {
  const routes = source("apps/mobile/owner/src/navigation/routes.ts");
  assert.match(routes, /FLEET_STATUSES = \["live", "stopped", "offline", "unknown"\]/);
  assert.match(routes, /Fleet: \{ status\?: FleetStatus \} \| undefined;/);
  for (const route of ["Vehicle:", "Trip:", "FullMap:", "Money:", "Reports:", "ChangePin:"]) {
    assert.ok(routes.includes(route), route);
  }
  const navigator = source("apps/mobile/owner/src/navigation/index.tsx");
  const tabs = [...navigator.matchAll(/<Tab\.Screen name="(\w+)"/g)].map((match) => match[1]);
  assert.deepEqual(tabs, ["Home", "Fleet", "Alerts", "Reports", "Account"]);
});

function sourcesUnder(...dirs) {
  const files = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(path.join(root, dir), { withFileTypes: true })) {
      const next = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        walk(next);
      } else if (/\.tsx?$/.test(entry.name)) {
        files.push(next);
      }
    }
  };
  dirs.forEach(walk);

  return files;
}

test("PINs, codes and sessions stay in the phone's secure store, this device only, out of logs and backups", () => {
  const files = [
    ...sourcesUnder("apps/mobile/owner/src", "packages/native-runtime/src"),
    "apps/mobile/owner/App.tsx",
  ];
  for (const file of files) {
    const text = source(file);
    assert.doesNotMatch(
      text,
      /AsyncStorage|localStorage|MMKV/,
      `${file} keeps data outside the secure store`,
    );
    assert.doesNotMatch(
      text,
      /console\.(log|info|warn|error|debug)/,
      `${file} writes to the device log`,
    );
    assert.doesNotMatch(text, /Clipboard/, `${file} touches the clipboard`);
    for (const [, accessible] of text.matchAll(/keychainAccessible: SecureStore\.(\w+)/g)) {
      assert.match(accessible, /_THIS_DEVICE_ONLY$/, `${file} lets ${accessible} leave the phone`);
    }
  }
  const biometric = source("apps/mobile/owner/src/auth/biometric.ts");
  assert.match(biometric, /requireAuthentication: true/);
  assert.match(biometric, /WHEN_PASSCODE_SET_THIS_DEVICE_ONLY/);
  const app = JSON.parse(source("apps/mobile/owner/app.json"));
  assert.equal(app.expo.android.allowBackup, false);
});

test("a reinstall on iOS starts signed out: every secure-store key is dropped before the first read", () => {
  const install = source("packages/native-runtime/src/install.ts");
  assert.match(install, /Platform\.OS !== "ios" \|\| Settings\.get\(INSTALLED\) === 1/);
  assert.ok(
    install.indexOf("SecureStore.deleteItemAsync(key)") <
      install.indexOf("Settings.set({ [INSTALLED]: 1 })"),
    "the mark is written only after the old items are gone",
  );
  assert.match(install, /settled = null;\s*throw caught;/);
  const vault = source("packages/native-runtime/src/vault.ts");
  assert.equal(vault.match(/async read\(\)[^{]*\{\s*await settleInstall\(\);/g)?.length, 2);
  for (const key of ["`${name}.session`", "`${name}.device`"]) {
    assert.ok(vault.includes(`forgetOnReinstall(${key})`), key);
  }
  assert.match(source("packages/native-runtime/src/push.ts"), /forgetOnReinstall\(key\);/);
  assert.match(
    source("apps/mobile/owner/src/auth/biometric.ts"),
    /forgetOnReinstall\(PIN_KEY, CHECKED_PIN_KEY, ON_KEY, OFFERED_KEY\);/,
  );
});

test("new faces or fingerprints turn the glance off, say so, and offer it again after the PIN", () => {
  const biometric = source("apps/mobile/owner/src/auth/biometric.ts");
  const read = biometric.slice(
    biometric.indexOf("async pin()"),
    biometric.indexOf("async wasOffered"),
  );
  assert.match(read, /catch \{\s*return \{ outcome: "cancelled" \};/);
  assert.match(
    read,
    /await glance\.turnOff\(\);\s*await SecureStore\.deleteItemAsync\(OFFERED_KEY, plain\);\s*return \{ outcome: "voided" \};/,
  );
  const entry = source("apps/mobile/owner/src/auth/pin-entry.tsx");
  assert.match(
    entry,
    /read\.outcome === "voided"\) \{\s*setGlanceKind\(null\);\s*setVoided\(true\);/,
  );
  assert.match(entry, /sign-in with a glance was turned off/);
});

test("iPhones and fingerprint-only Android phones keep the glance PIN behind strong biometrics", () => {
  const cases = [
    [{ os: "ios", face: true, fingerprint: false }, "faceId", "guarded"],
    [{ os: "ios", face: false, fingerprint: true }, "touchId", "guarded"],
    [{ os: "android", face: false, fingerprint: true }, "fingerprint", "guarded"],
    [{ os: "android", face: true, fingerprint: true }, "faceOrFingerprint", "checked"],
    [{ os: "android", face: true, fingerprint: false }, "face", "checked"],
  ];
  for (const [phone, kind, store] of cases) {
    assert.equal(glanceKind(phone), kind, JSON.stringify(phone));
    assert.equal(glanceStore(phone), store, JSON.stringify(phone));
  }
  for (const [kind, words] of Object.entries(GLANCE_WORDS)) {
    assert.equal(words.icon, /face|Face/.test(words.name) ? "face" : "fingerprint", kind);
  }
});

test("Android face unlock opens the PIN only after the app's own face or fingerprint prompt passes", () => {
  const biometric = source("apps/mobile/owner/src/auth/biometric.ts");
  const read = biometric.slice(
    biometric.indexOf("async function readChecked"),
    biometric.indexOf("export const glance"),
  );
  assert.match(read, /biometricsSecurityLevel: "weak"/);
  assert.match(read, /disableDeviceFallback: true/, "the phone's own PIN never opens the Rada PIN");
  assert.match(
    read,
    /if \(!result\.success\) \{\s*throw new Error\(result\.error\);\s*\}\s*return SecureStore\.getItemAsync\(CHECKED_PIN_KEY, plain\);/,
  );
  assert.equal(biometric.match(/getItemAsync\(CHECKED_PIN_KEY/g)?.length, 1, "no other read of it");
  const keep = biometric.slice(
    biometric.indexOf("async function keep"),
    biometric.indexOf("async function readChecked"),
  );
  for (const store of ["CHECKED_PIN_KEY, pin, plain", "PIN_KEY, pin, guarded"]) {
    const at = keep.indexOf(`setItemAsync(${store})`);
    assert.ok(at > -1 && at < keep.indexOf("setItemAsync(ON_KEY", at), store);
    assert.ok(keep.indexOf("setItemAsync(ON_KEY", at) < keep.indexOf("deleteItemAsync", at), store);
  }
  const off = biometric.slice(biometric.indexOf("async turnOff"), biometric.indexOf("async pin()"));
  for (const key of ["ON_KEY", "PIN_KEY", "CHECKED_PIN_KEY"]) {
    assert.match(off, new RegExp(`deleteItemAsync\\(${key},`), key);
  }
  for (const file of [
    "apps/mobile/owner/src/account/security-section.tsx",
    "apps/mobile/owner/src/auth/new-pin.tsx",
    "apps/mobile/owner/src/auth/pin-entry.tsx",
    "apps/mobile/owner/src/auth/after-sign-in.tsx",
  ]) {
    assert.doesNotMatch(
      source(file),
      /your fingerprint|FingerprintIcon/,
      `${file} names only the fingerprint`,
    );
  }
  const app = JSON.parse(source("apps/mobile/owner/app.json"));
  const plugin = app.expo.plugins.find((entry) => entry[0] === "expo-local-authentication");
  assert.match(plugin[1].faceIDPermission, /Face ID/);
});

test("a PIN tried on an account with no PIN goes straight to setting one by email", () => {
  const entry = source("apps/mobile/owner/src/auth/pin-entry.tsx");
  assert.match(
    entry,
    /catch \(caught\) \{\s*if \(caught instanceof ApiError && caught\.code === "pin_not_set"\) \{\s*onNoPin\(\);\s*return;\s*\}\s*setError\(caught\);/,
  );
});

test("the locked app unmounts its screens instead of covering them", () => {
  const lock = source("apps/mobile/owner/src/auth/lock.tsx");
  assert.match(lock, /\) : \(\s*children\s*\)\}/);
  assert.doesNotMatch(lock, /absoluteFill|pointerEvents/);
});

test("a new registration on the phone drops the glance PIN kept for the last one", () => {
  for (const flow of ["sign-in.tsx", "pin-reset.tsx"]) {
    const text = source(`apps/mobile/owner/src/auth/${flow}`);
    assert.doesNotMatch(
      text,
      /session\.enrolDevice\(/,
      `${flow} registers without dropping the glance PIN`,
    );
    assert.match(text, /await registerPhone\(session, /, flow);
  }
  const registration = source("apps/mobile/owner/src/auth/registration.ts");
  assert.ok(
    registration.indexOf("session.enrolDevice(") < registration.indexOf("glance.turnOff()"),
    "the glance PIN goes only once the code checks out",
  );
  assert.match(registration, /catch \(caught\) \{\s*await enrolment\.finish\(\);\s*throw caught;/);
});

test("unlocking returns the owner to the screen they left, never to another account's", () => {
  const kept = new KeptNavigation();
  const state = { index: 1, routes: [{ name: "Tabs" }, { name: "Vehicle", params: { id: "v1" } }] };
  assert.equal(kept.restore("owner-a"), undefined);
  kept.remember("owner-a", state);
  assert.equal(kept.restore("owner-a"), state);
  assert.equal(kept.restore("owner-b"), undefined);
  assert.equal(kept.restore(null), undefined);
  kept.remember("owner-a", undefined);
  assert.equal(kept.restore("owner-a"), undefined);
  const app = source("apps/mobile/owner/App.tsx");
  assert.match(app, /const restored = kept\.restore\(scope\);/);
  assert.match(app, /\{\.\.\.\(restored \? \{ initialState: restored \} : \{\}\)\}/);
  assert.match(app, /onStateChange=\{\(state\) => kept\.remember\(scope, state\)\}/);
});

test("an owner with no PIN yet is asked to set one, not to change it", () => {
  assert.equal(pinUpdatedText(0, true), "PIN set.");
  assert.match(
    pinUpdatedText(2, true),
    /^PIN set\. Your other phones and browsers were signed out \(2\)/,
  );
  const lock = source("apps/mobile/owner/src/auth/lock.tsx");
  assert.match(lock, /onNoPin=\{\(\) => setResetting\("first"\)\}/);
  assert.match(lock, /firstPin=\{resetting === "first"\}/);
  const signIn = source("apps/mobile/owner/src/auth/sign-in.tsx");
  assert.match(signIn, /onNoPin=\{\(\) => \{\s*setFirstPin\(true\);\s*setStage\("reset"\);/);
  assert.match(signIn, /firstPin=\{firstPin\}/);
  const reset = source("apps/mobile/owner/src/auth/pin-reset.tsx");
  assert.match(reset, /firstPin \? "Set your PIN" : "Change your PIN"/);
  assert.match(reset, /pinUpdatedText\(others, firstPin\)/);
});

test("a re-read that gets no answer keeps the owner signed in, and only a real return re-reads", () => {
  const runtime = source("packages/native-runtime/src/index.tsx");
  assert.match(runtime, /const kept = keepsSignedIn\(caught\) && \(await stillStored\(\)\);/);
  assert.match(runtime, /if \(!kept\) \{\s*setActor\(null\);\s*\}/);
  assert.match(runtime, /if \(signedIn && awayMs >= FRESH_FOR_MS\) \{\s*void reload\(\);/);
  assert.doesNotMatch(runtime, /AppState/);
  const query = source("packages/native-runtime/src/query.ts");
  assert.match(query, /if \(state === "background"\) \{\s*leftAt \?\?= Date\.now\(\);/);
  assert.match(query, /data: fresh \? null : previous\.data,/);
});

test("the screens open on the new session, and the old one is closed without waiting", () => {
  const entry = source("apps/mobile/owner/src/auth/pin-entry.tsx");
  assert.match(
    entry,
    /session\.signInWithDevice\(\s*\(device, http\) => pinGateway\.verify\(http, device, value\),\s*\(\) => onSignedIn\(value, viaGlance\),\s*\);/,
  );
  const runtime = source("packages/native-runtime/src/index.tsx");
  const signIn = runtime.slice(
    runtime.indexOf("const signInWithDevice"),
    runtime.indexOf("const enrolDevice"),
  );
  assert.ok(signIn.indexOf("manager.accept(pair)") < signIn.indexOf("onInstalled?.()"));
  assert.equal(signIn.match(/request\("\/me", MeSchema\)/g)?.length, 1);
  assert.match(
    signIn,
    /void runtime\.api\s*\.request\(`\/sessions\/\$\{previous\.pair\.session_id\}`/,
  );
  assert.doesNotMatch(signIn, /await reload\(\)/);
});

test("a tab out of sight waits to refresh until it is opened", () => {
  const data = source("apps/mobile/owner/src/map/data.ts");
  assert.match(data, /\{\s*paused: !focused[,\s}]/);
  assert.match(source("apps/mobile/owner/src/reports/index.tsx"), /\{ paused: !focused \}/);
});
