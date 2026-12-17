import { execSync, spawnSync } from "node:child_process";
import fs from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import {
  aimAt,
  APPS,
  bundleGaps,
  exportEnv,
  installedDrift,
  publishProblems,
  readRequest,
  Refusal,
  releaseEnv,
  rollbackPlan,
  UsageError,
} from "./mobile-update-rules.mjs";

const USAGE = `Over-the-air updates for the phone apps. Without --yes it is a rehearsal and changes nothing.

  node tooling/mobile-update.mjs status   --app owner|fundi [--channel production|preview]
  node tooling/mobile-update.mjs publish  --app owner|fundi --platform android|ios --message "What changes" [--build 11] [--yes]
  node tooling/mobile-update.mjs rollback --app owner|fundi --platform android|ios --message "Why" [--group id] [--to-store] [--yes]

How and when to use it: docs/runbooks/mobile-updates.md`;

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const workspace = path.join(root, ".local-verification/mobile-update");
const readJson = (file) => JSON.parse(fs.readFileSync(file, "utf8"));

function capture(command, args, { cwd = root, env = process.env } = {}) {
  const result = spawnSync(command, args, {
    cwd,
    env,
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
    stdio: ["ignore", "pipe", "pipe"],
  });
  if (result.status !== 0) {
    const detail = (result.stderr || result.stdout || String(result.error ?? "")).trim();
    throw new Refusal(`${path.basename(args[0] ?? command)} ${args[1] ?? ""} failed.\n${detail}`);
  }

  return result.stdout;
}

/** The app's own pin rules, so this can never accept a setting the app would refuse to start with. */
async function appPinPolicy(release) {
  const source = path.join(root, "packages/native-runtime/src/pin-policy.ts");
  const compiled = path.join(workspace, "pin-policy.mjs");
  fs.mkdirSync(workspace, { recursive: true });
  fs.writeFileSync(
    compiled,
    stripTypeScriptTypes(fs.readFileSync(source, "utf8"), { mode: "transform" }),
  );
  const { readPinPolicy } = await import(pathToFileURL(compiled).href);

  return readPinPolicy(
    release.EXPO_PUBLIC_API_BASE_URL,
    { pins: release.EXPO_PUBLIC_API_PINS, expiry: release.EXPO_PUBLIC_API_PIN_EXPIRY },
    false,
  );
}

function easCommand() {
  const command = path.join(
    execSync("npm root -g", { encoding: "utf8" }).trim(),
    "eas-cli/bin/run",
  );
  if (!fs.existsSync(command)) {
    throw new Refusal("Install Expo's tool first: npm install --global eas-cli, then eas login");
  }

  return command;
}

const system = {
  print: (line) => console.log(line),
  now: () => Date.now(),
  pinPolicy: appPinPolicy,
  easConfig: (directory) => readJson(path.join(root, directory, "eas.json")),
  git: (...args) => capture("git", args),
  drift: () =>
    installedDrift(
      readJson(path.join(root, "package-lock.json")),
      readJson(path.join(root, "node_modules/.package-lock.json")),
    ),
  eas: (directory, args, env) =>
    JSON.parse(
      capture(process.execPath, [easCommand(), ...args, "--json", "--non-interactive"], {
        cwd: path.join(root, directory),
        ...(env ? { env } : {}),
      }),
    ),
  runtime: (directory, platform, env) =>
    JSON.parse(
      capture(
        process.execPath,
        [
          path.join(root, "node_modules/expo-updates/bin/cli.js"),
          "runtimeversion:resolve",
          "--platform",
          platform,
          "--workflow",
          "managed",
        ],
        { cwd: path.join(root, directory), env },
      ),
    ).runtimeVersion,
  bundle: (directory, platform, env) => {
    const output = path.join(workspace, `${path.basename(directory)}-${platform}`);
    capture(
      process.execPath,
      [
        path.join(root, "node_modules/expo/bin/cli"),
        "export",
        "--platform",
        platform,
        "--output-dir",
        output,
        "--clear",
        "--max-workers",
        "2",
      ],
      { cwd: path.join(root, directory), env },
    );
    const { fileMetadata } = readJson(path.join(output, "metadata.json"));

    return { output, code: fs.readFileSync(path.join(output, fileMetadata[platform].bundle)) };
  },
};

const listBuilds = (tools, { directory }, platform, channel) =>
  tools.eas(directory, [
    "build:list",
    "--platform",
    platform,
    "--channel",
    channel,
    "--status",
    "finished",
    "--limit",
    "10",
  ]);
const listUpdates = (tools, { directory }, channel) =>
  tools.eas(directory, ["update:list", "--branch", channel, "--limit", "50"]).currentPage;
const orNone = (labels) => labels.join(", ") || "none";

async function status({ channel }, app, tools) {
  const release = releaseEnv(tools.easConfig(app.directory), channel);
  const env = exportEnv(process.env, release);
  const updates = listUpdates(tools, app, channel);
  for (const platform of ["android", "ios"]) {
    const runtime = tools.runtime(app.directory, platform, env);
    const { reached, missed } = aimAt(listBuilds(tools, app, platform, channel), runtime);
    const [latest] = updates.filter((update) => update.platforms.includes(platform));
    tools.print(`${app.name}, ${platform}, ${channel}`);
    tools.print(`  Runtime of this code: ${runtime}`);
    tools.print(`  Builds an update from this code would reach: ${orNone(reached)}`);
    tools.print(`  Builds that need the store instead: ${orNone(missed)}`);
    tools.print(
      latest
        ? `  Latest update: ${latest.message}, group ${latest.group}, runtime ${latest.runtimeVersion}`
        : "  Latest update: none published yet",
    );
  }
}

async function publish(request, app, tools) {
  const { channel, platform, message } = request;
  const release = releaseEnv(tools.easConfig(app.directory), channel);
  const policy = await tools.pinPolicy(release);
  const env = exportEnv(process.env, release);
  const runtime = tools.runtime(app.directory, platform, env);
  const aim = aimAt(listBuilds(tools, app, platform, channel), runtime, request.build);
  const problems = publishProblems({
    channel,
    runtime,
    target: aim.target,
    changed: tools
      .git("status", "--porcelain")
      .split("\n")
      .filter(Boolean)
      .map((line) => line.slice(3)),
    onMain:
      tools.git("branch", "--remotes", "--contains", "HEAD", "--list", "*/main").trim() !== "",
    drift: tools.drift(),
    expired: policy.expiresAt <= tools.now(),
  });
  tools.print(`App:      ${app.name}`);
  tools.print(`Platform: ${platform}`);
  tools.print(`Channel:  ${channel}`);
  tools.print(`Runtime:  ${runtime}`);
  tools.print(`Message:  ${message}`);
  tools.print(`Reaches builds: ${orNone(aim.reached)}`);
  tools.print(`Cannot reach, need the store: ${orNone(aim.missed)}`);
  if (problems.length) {
    throw new Refusal(`Refused:\n${problems.map((problem) => `  - ${problem}`).join("\n")}`);
  }
  tools.print("Building the update…");
  const { output, code } = tools.bundle(app.directory, platform, env);
  const gaps = bundleGaps(code, release, policy);
  if (gaps.length) {
    throw new Refusal(`Refused: the update does not carry ${gaps.join(", ")}`);
  }
  tools.print(`The update carries the API address and all ${policy.pins.length} certificate pins.`);
  if (!request.yes) {
    tools.print("Rehearsal only, nothing was published. Add --yes to publish.");

    return;
  }
  const [published] = tools.eas(
    app.directory,
    [
      "update",
      "--channel",
      channel,
      "--platform",
      platform,
      "--message",
      message,
      "--environment",
      channel,
      "--skip-bundler",
      "--input-dir",
      output,
    ],
    env,
  );
  tools.print(`Published. Group ${published.group}`);
  tools.print(`Phones show it on Account as: Update ${published.id.slice(0, 8).toUpperCase()}`);
  tools.print(
    `To take it back: node tooling/mobile-update.mjs rollback --app ${request.app} --platform ${platform} ` +
      `--channel ${channel} --group ${published.group} --message "Why" --yes`,
  );
  if (published.runtimeVersion !== runtime) {
    throw new Refusal(
      `Expo filed it under runtime ${published.runtimeVersion}, not ${runtime}. Take it back now.`,
    );
  }
}

async function rollback(request, app, tools) {
  const { channel, platform, message } = request;
  const { latest, before } = rollbackPlan(
    listUpdates(tools, app, channel),
    platform,
    request.group,
  );
  const target = request.toStore ? null : before;
  tools.print(`App:        ${app.name}`);
  tools.print(`Platform:   ${platform}`);
  tools.print(`Channel:    ${channel}`);
  tools.print(`Runtime:    ${latest.runtimeVersion}`);
  tools.print(`Takes back: ${latest.message}, group ${latest.group}`);
  tools.print(
    `Phones get: ${target ? `${target.message}, group ${target.group}` : "the version they installed from the store"}`,
  );
  if (!request.yes) {
    tools.print("Rehearsal only, nothing was changed. Add --yes to roll back.");

    return;
  }
  tools.eas(
    app.directory,
    target
      ? ["update:rollback", latest.group, "--platform", platform, "--message", message]
      : [
          "update:roll-back-to-embedded",
          "--channel",
          channel,
          "--runtime-version",
          latest.runtimeVersion,
          "--platform",
          platform,
          "--message",
          message,
        ],
  );
  tools.print(
    "Rolled back. Phones fetch it at their next start with a signal and use it at the start after that.",
  );
}

const COMMANDS = { status, publish, rollback };

export async function mobileUpdate(argv, tools = system) {
  const request = readRequest(argv);
  await COMMANDS[request.command](request, APPS[request.app], tools);
}

export { system as expoTools };

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    await mobileUpdate(process.argv.slice(2));
  } catch (error) {
    if (!(error instanceof Refusal)) {
      throw error;
    }
    console.error(error instanceof UsageError ? `${error.message}\n\n${USAGE}` : error.message);
    process.exitCode = 1;
  }
}
