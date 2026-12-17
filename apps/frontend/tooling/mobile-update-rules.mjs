export const APPS = {
  owner: { name: "Rada owner app", directory: "apps/mobile/owner" },
  fundi: { name: "Rada Fundi", directory: "apps/mobile/technicians" },
};
const COMMANDS = ["status", "publish", "rollback"];
const PLATFORMS = ["android", "ios"];
const CHANNELS = ["production", "preview"];
const NATIVE_FINGERPRINT = /^[0-9a-f]{40}$/;

export class Refusal extends Error {}
export class UsageError extends Refusal {}

const oneOf = (name, value, allowed) => {
  if (!allowed.includes(value)) {
    throw new UsageError(`${name} must be one of: ${allowed.join(", ")}`);
  }

  return value;
};

export function readRequest(argv) {
  const [command, ...rest] = argv;
  const given = {};
  const switches = { "--yes": "yes", "--to-store": "toStore" };
  for (let at = 0; at < rest.length; at += 1) {
    const name = rest[at];
    if (switches[name]) {
      given[switches[name]] = true;
      continue;
    }
    const value = rest[at + 1];
    if (!["--app", "--platform", "--channel", "--message", "--build", "--group"].includes(name)) {
      throw new UsageError(`Unknown option: ${name}`);
    }
    if (value === undefined || value.startsWith("--")) {
      throw new UsageError(`${name} needs a value`);
    }
    given[name.slice(2)] = value;
    at += 1;
  }
  const request = {
    command: oneOf("The command", command, COMMANDS),
    app: oneOf("--app", given.app, Object.keys(APPS)),
    channel: oneOf("--channel", given.channel ?? "production", CHANNELS),
    yes: given.yes === true,
    toStore: given.toStore === true,
    build: given.build,
    group: given.group,
    message: given.message?.trim(),
  };
  if (request.command === "status") {
    return request;
  }
  if (!request.message) {
    throw new UsageError("--message must say in a few words what this changes");
  }

  return { ...request, platform: oneOf("--platform", given.platform, PLATFORMS) };
}

export function releaseEnv(easConfig, channel) {
  const profiles = Object.entries(easConfig.build).filter(
    ([, profile]) => profile.channel === channel,
  );
  if (profiles.length !== 1) {
    throw new Refusal(`eas.json must have exactly one build profile on the ${channel} channel`);
  }
  const [name, profile] = profiles[0];
  for (const key of [
    "EXPO_PUBLIC_API_BASE_URL",
    "EXPO_PUBLIC_API_PINS",
    "EXPO_PUBLIC_API_PIN_EXPIRY",
  ]) {
    if (!profile.env?.[key]) {
      throw new Refusal(`The ${name} profile in eas.json has no ${key}`);
    }
  }

  return profile.env;
}

/** This computer's own environment without any app setting, then the ones the store build was made with. */
export function exportEnv(inherited, release) {
  return {
    ...Object.fromEntries(
      Object.entries(inherited).filter(([name]) => !name.startsWith("EXPO_PUBLIC_")),
    ),
    ...release,
    EXPO_NO_DOTENV: "1",
  };
}

/** What the finished bundle fails to carry. Without its pins the app refuses to start, so this is read off the bundle. */
export function bundleGaps(bundle, release, policy) {
  const wanted = [
    ["the API address", release.EXPO_PUBLIC_API_BASE_URL],
    ...policy.pins.map((pin, index) => [`certificate pin ${index + 1}`, pin]),
    ["the pin expiry date", release.EXPO_PUBLIC_API_PIN_EXPIRY],
  ];

  return wanted.filter(([, value]) => !bundle.includes(value)).map(([name]) => name);
}

/** Packages installed here at another version than the lockfile's, which the store build was made from. */
export function installedDrift(lock, installed) {
  return Object.entries(installed.packages)
    .filter(([name, found]) => found.version && lock.packages[name]?.version !== found.version)
    .map(([name]) => name.replace(/^.*node_modules\//, ""));
}

const buildLabel = (build) => `${build.appVersion} (${build.appBuildVersion})`;

export function aimAt(builds, runtime, buildNumber) {
  const newestFirst = [...builds].sort((a, b) => b.createdAt.localeCompare(a.createdAt));
  const target = buildNumber
    ? newestFirst.find((build) => build.appBuildVersion === buildNumber)
    : newestFirst[0];

  return {
    target: target && { label: buildLabel(target), runtime: target.runtime?.version ?? null },
    reached: newestFirst
      .filter((build) => build.runtime?.version === runtime)
      .map((build) => buildLabel(build)),
    missed: newestFirst
      .filter((build) => build.runtime?.version !== runtime)
      .map((build) => buildLabel(build)),
  };
}

const someOf = (names, shown = 3) =>
  names.slice(0, shown).join(", ") +
  (names.length > shown ? ` and ${names.length - shown} more` : "");

export function publishProblems({ channel, runtime, target, changed, onMain, drift, expired }) {
  const problems = [];
  if (changed.length) {
    problems.push(`Files are changed but not committed: ${someOf(changed)}`);
  }
  if (channel === "production" && !onMain) {
    problems.push("This commit is not on main yet; production updates come only from main");
  }
  if (drift.length) {
    problems.push(`Run npm ci first; installed versions differ for: ${someOf(drift)}`);
  }
  if (expired) {
    problems.push("The certificate pins in eas.json have expired");
  }
  if (!NATIVE_FINGERPRINT.test(runtime)) {
    problems.push(`The runtime "${runtime}" is not a fingerprint of the native side`);
  }
  if (!target) {
    problems.push("No finished store build was found to update");
  } else if (target.runtime !== runtime) {
    problems.push(
      `The native side here differs from build ${target.label} (runtime ${target.runtime}). ` +
        "This change needs a new store build, or --build <number> from the code of an older one",
    );
  }

  return problems;
}

/** The update to take back, and what phones get in its place: the one before it, or the store version. */
export function rollbackPlan(updates, platform, group) {
  const onPlatform = updates.filter((update) => update.platforms.includes(platform));
  const at = group ? onPlatform.findIndex((update) => update.group === group) : 0;
  const latest = onPlatform[at];
  if (!latest) {
    throw new Refusal(
      group ? `No ${platform} update has the group ${group}` : `No ${platform} update to take back`,
    );
  }
  if (latest.isRollBackToEmbedded) {
    throw new Refusal("The latest update already sends phones back to the store version");
  }
  const sameRuntime = onPlatform.filter(
    (update) => update.runtimeVersion === latest.runtimeVersion,
  );
  const position = sameRuntime.indexOf(latest);
  if (position > 0) {
    throw new Refusal(`Only the newest update can be taken back: ${sameRuntime[0].group}`);
  }
  const before = sameRuntime[1];

  return { latest, before: before && !before.isRollBackToEmbedded ? before : null };
}
