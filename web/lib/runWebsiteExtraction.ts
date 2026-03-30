import { spawn } from "node:child_process";
import path from "path";

import { getWorkspaceRoot } from "./workspace";

export type ExtractionRunResult = {
  ok: boolean;
  exitCode: number | null;
  stdout: string;
  stderr: string;
};

const MAX_BUFFER = 200_000;

/**
 * Runs `python -m publicus_ic_sync crawl-websites --dov-id <id>` for a single program.
 * Requires OPEN_API_KEY (or OPENAI_API_KEY) in the server environment.
 */
export function runWebsiteExtractionForDov(dovId: string, timeoutMs = 600_000): Promise<ExtractionRunResult> {
  const root = getWorkspaceRoot();
  const python = path.join(root, ".venv/bin/python");
  const srcPath = path.join(root, "src");

  return new Promise((resolve) => {
    const child = spawn(
      python,
      ["-m", "publicus_ic_sync", "--workspace-root", root, "crawl-websites", "--dov-id", dovId],
      {
        cwd: root,
        env: {
          ...process.env,
          PYTHONPATH: srcPath,
        },
        stdio: ["ignore", "pipe", "pipe"],
      }
    );

    let stdout = "";
    let stderr = "";
    const timer = setTimeout(() => {
      child.kill("SIGTERM");
    }, timeoutMs);

    child.stdout?.on("data", (chunk: Buffer) => {
      stdout += chunk.toString();
      if (stdout.length > MAX_BUFFER) stdout = stdout.slice(-MAX_BUFFER);
    });
    child.stderr?.on("data", (chunk: Buffer) => {
      stderr += chunk.toString();
      if (stderr.length > MAX_BUFFER) stderr = stderr.slice(-MAX_BUFFER);
    });

    child.on("close", (code) => {
      clearTimeout(timer);
      resolve({
        ok: code === 0,
        exitCode: code,
        stdout,
        stderr,
      });
    });

    child.on("error", (err) => {
      clearTimeout(timer);
      resolve({
        ok: false,
        exitCode: null,
        stdout,
        stderr: `${stderr}\n${String(err)}`,
      });
    });
  });
}
