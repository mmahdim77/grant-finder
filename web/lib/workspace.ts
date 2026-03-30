import path from "path";

/**
 * Repo root containing `src/publicus_ic_sync` and `.venv`.
 * Next dev is usually run from `web/`, so default to parent directory.
 */
export function getWorkspaceRoot(): string {
  if (process.env.PUBLICUS_WORKSPACE_ROOT) {
    return path.resolve(process.env.PUBLICUS_WORKSPACE_ROOT);
  }
  const cwd = process.cwd();
  if (path.basename(cwd) === "web") {
    return path.resolve(cwd, "..");
  }
  return cwd;
}
