const path = require("node:path");

const MAPS = "react-native-maps";
const servicesFile = process.env.GOOGLE_SERVICES_JSON;

function withoutKeys(text) {
  const config = JSON.parse(text);
  delete config.extra?.googleMaps;
  config.plugins = (config.plugins ?? []).map((plugin) =>
    Array.isArray(plugin) && plugin[0] === MAPS ? [MAPS, {}] : plugin,
  );

  return JSON.stringify(config);
}

/**
 * The fingerprint is the runtime version, so it has to come out the same on Expo's builders, which hold the Maps keys
 * and google-services.json, and on the computer that publishes an update, which does not. app.config.ts is hashed
 * because its Android build rules show up nowhere else.
 */
module.exports = {
  extraSources: [{ type: "file", filePath: "app.config.ts", reasons: ["androidBuildRules"] }],
  ignorePaths: [
    "!app.config.ts",
    ...(servicesFile
      ? [path.relative(__dirname, path.resolve(__dirname, servicesFile)).split(path.sep).join("/")]
      : []),
  ],
  fileHookTransform: (source, chunk) =>
    source.type === "contents" && source.id === "expoConfig" && chunk
      ? withoutKeys(chunk.toString())
      : chunk,
};
