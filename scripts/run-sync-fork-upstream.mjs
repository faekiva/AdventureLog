#!/usr/bin/env node
// The bb script automation's copy. It fetches origin/main and executes that commit's
// scripts/sync-fork-upstream.mjs, so a fix to the sync reaches the schedule by merging to main.
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const SCRIPT_PATH = "scripts/sync-fork-upstream.mjs";
const repo = process.env.FORK_SYNC_REPO ?? process.cwd();

function git(args) {
  return spawnSync("git", ["-C", repo, ...args], {
    encoding: "utf8",
    env: { ...process.env, GIT_EDITOR: "true", GIT_TERMINAL_PROMPT: "0" },
  });
}

function sourceFromMain() {
  const fetched = git(["fetch", "origin", "main", "--prune"]);
  if (fetched.status !== 0) {
    throw new Error(`cannot fetch origin in ${repo}: ${(fetched.stderr ?? "").trim()}`);
  }
  const read = git(["show", `origin/main:${SCRIPT_PATH}`]);
  if (read.status !== 0) {
    throw new Error(
      `cannot read origin/main:${SCRIPT_PATH} in ${repo}: ${(read.stderr ?? "").trim()}`,
    );
  }
  return read.stdout;
}

function run() {
  const directory = mkdtempSync(join(tmpdir(), "adventurelog-fork-sync-runner-"));
  const file = join(directory, SCRIPT_PATH.split("/").at(-1));
  try {
    writeFileSync(file, sourceFromMain(), "utf8");
    const executed = spawnSync(process.execPath, [file, ...process.argv.slice(2)], {
      stdio: "inherit",
      env: process.env,
    });
    return executed.status ?? 1;
  } finally {
    rmSync(directory, { recursive: true, force: true });
  }
}

try {
  process.exitCode = run();
} catch (error) {
  const detail = error instanceof Error ? error.message : String(error);
  process.stdout.write(`FORK SYNC FAILED: ${detail}\n`);
  process.exitCode = 1;
}
