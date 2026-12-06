import { execSync } from "node:child_process";
import path from "node:path";

export default function globalSetup() {
  const root = path.resolve(__dirname, "..", "..");
  const mode = execSync("docker compose exec -T api printenv LLM_MODE", { cwd: root }).toString().trim();
  if (mode !== "replay") throw new Error(`e2e tests expect LLM_MODE=replay on the api (found "${mode}")`);
  execSync("docker compose exec -T api python -m scripts.reset_demo --yes", { cwd: root, stdio: "inherit" });
}
