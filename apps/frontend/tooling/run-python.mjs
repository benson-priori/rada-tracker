// Runs a tooling script with the first real Python 3 on PATH; on Windows `python3` is often the Store stub.
import { spawnSync } from "node:child_process";

const args = process.argv.slice(2);
for (const command of ["python3", "python", "py"]) {
  const probe = spawnSync(command, ["-c", "import sys; print(sys.version_info[0])"], {
    encoding: "utf8",
  });
  if (probe.status !== 0 || probe.stdout.trim() !== "3") {
    continue;
  }
  const result = spawnSync(command, args, { stdio: "inherit" });
  process.exit(result.status ?? 1);
}
console.error("Python 3 is required for this check and was not found on PATH.");
process.exit(1);
