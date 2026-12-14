import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const projectRoot = resolve(fileURLToPath(new URL("..", import.meta.url)));
const analyticsRoot = join(projectRoot, "services", "analytics");
const pythonPath = process.platform === "win32"
  ? join(analyticsRoot, ".venv", "Scripts", "python.exe")
  : join(analyticsRoot, ".venv", "bin", "python");

if (!existsSync(pythonPath)) {
  console.error("Analytics virtual environment not found. See the setup steps in README.md.");
  process.exit(1);
}

const pythonArgs = ["-m", "uvicorn", "app.main:app", "--port", "8000"];
if (existsSync(join(analyticsRoot, ".env"))) {
  pythonArgs.push("--env-file", ".env");
}

const children = [];
let stopping = false;
let exitCode = 0;

function stopAll(code = 0) {
  if (stopping) return;
  stopping = true;
  exitCode = code;
  for (const child of children) {
    if (child.exitCode === null && !child.killed) child.kill();
  }
  const forceExit = setTimeout(() => process.exit(exitCode), 3000);
  forceExit.unref();
}

function track(child, name) {
  children.push(child);
  child.on("error", (error) => {
    console.error(`[${name}] ${error.message}`);
    stopAll(1);
  });
  child.on("exit", (code, signal) => {
    if (!stopping) {
      console.error(`[${name}] stopped${signal ? ` (${signal})` : ` with exit code ${code}`}.`);
      stopAll(code ?? 1);
    } else if (children.every((process) => process.exitCode !== null)) {
      process.exit(exitCode);
    }
  });
  return child;
}

async function waitForAnalytics(child) {
  const deadline = Date.now() + 45_000;
  while (Date.now() < deadline) {
    if (stopping || child.exitCode !== null) {
      throw new Error("The analytics service exited before it became ready.");
    }
    try {
      const response = await fetch("http://127.0.0.1:8000/health", { signal: AbortSignal.timeout(1000) });
      if (response.ok && (await response.json()).status === "ok") return;
    } catch {
      await new Promise((resolvePromise) => setTimeout(resolvePromise, 300));
    }
  }
  throw new Error("The analytics service did not become ready on port 8000 within 45 seconds.");
}

process.on("SIGINT", () => stopAll(0));
process.on("SIGTERM", () => stopAll(0));

const analytics = track(spawn(pythonPath, pythonArgs, { cwd: analyticsRoot, stdio: "inherit", windowsHide: true }), "FastAPI");
try {
  await waitForAnalytics(analytics);
} catch (error) {
  console.error(error instanceof Error ? error.message : "Unable to start the analytics service.");
  stopAll(1);
}

if (!stopping) {
  console.log("Analytics service ready. Starting the DataPilot web app...");
  const nextCli = join(projectRoot, "node_modules", "next", "dist", "bin", "next");
  track(spawn(process.execPath, [nextCli, "dev"], { cwd: projectRoot, stdio: "inherit", windowsHide: true }), "Next.js");
}
