#!/usr/bin/env node
// Rebase faekiva/AdventureLog's commit stack onto upstream/main.
//
// Mechanical conflicts resolve by rule; anything else escalates to the bb escalation
// automation. `--describe` prints the contract a run enforces and every failure report
// carries the same lines.
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const AGENTS_PATH = "AGENTS.md";
const FORK_DOC_PATH = "FORK.md";
const SELF_PATH = "scripts/sync-fork-upstream.mjs";
const RUNNER_PATH = "scripts/run-sync-fork-upstream.mjs";
const LOCKFILE_PATH = "frontend/pnpm-lock.yaml";
const PACKAGE_JSON_PATH = "frontend/package.json";
const FORK_OWNED_PATHS = [AGENTS_PATH, FORK_DOC_PATH, SELF_PATH, RUNNER_PATH, "scripts/tests/sync-fork-upstream.test.mjs"];
const FORK_WORKFLOW_PATTERN = /^\.github\/workflows\/fork-[^/]+\.ya?ml$/u;
const FORK_OWNED_PATTERN = /^\.github\/workflows\/fork-[^/]+\.ya?ml$/u;
const MIGRATIONS_DIR = "backend/server/adventures/migrations";
// The fork's own migrations end with one of these names; a migration under that directory that the
// fork's commits added is ours too, so a new fork migration needs no edit here.
const FORK_MIGRATION_SUFFIXES = ["_local_place.py", "_localplace_region.py"];
const FORK_MIGRATION_APP = "adventures";
const GENERATED_TRAILER = "Fork-Sync-Generated: migration";
const CONFLICT_ROUND_LIMIT = 40;
const REBASE_OPTIONS = ["-c", "rerere.enabled=false"];

const scriptDir = dirname(fileURLToPath(import.meta.url));

function resolveRepo() {
  const explicit = process.env.FORK_SYNC_REPO;
  if (explicit) return explicit;
  const candidates = [process.cwd(), dirname(scriptDir)];
  const found = candidates.find((candidate) => existsSync(join(candidate, ".git")));
  if (found === undefined) {
    throw new Error(`no git checkout found among ${candidates.join(", ")}; set FORK_SYNC_REPO`);
  }
  return found;
}

const repo = resolveRepo();
const baseDir = join(tmpdir(), "adventurelog-fork-sync");
const scratch = process.env.FORK_SYNC_WORKTREE ?? join(baseDir, "worktree");
const reportPath = process.env.FORK_SYNC_REPORT ?? join(baseDir, "last-failure.txt");
const dryRun = process.env.FORK_SYNC_DRY_RUN === "1";

class Escalate extends Error {
  constructor(reason) {
    super(reason);
    this.name = "Escalate";
  }
}

function git(args, cwd = repo, env = {}) {
  const result = spawnSync("git", args, {
    cwd,
    encoding: "utf8",
    env: { ...process.env, GIT_EDITOR: "true", GIT_TERMINAL_PROMPT: "0", ...env },
  });
  return {
    ok: result.status === 0,
    out: result.stdout ?? "",
    err: (result.stderr ?? "").trim(),
  };
}

function mustGit(args, cwd = repo) {
  const result = git(args, cwd);
  if (!result.ok) {
    throw new Error(`git ${args.join(" ")} failed: ${result.err || "(no stderr)"}`);
  }
  return result.out;
}

function lines(text) {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

function isForkOwned(path) {
  return FORK_OWNED_PATHS.includes(path) || FORK_OWNED_PATTERN.test(path);
}

// ---------- Django migration leaves ----------

function readMigrations(cwd) {
  const dir = join(cwd, MIGRATIONS_DIR);
  if (!existsSync(dir)) return [];
  return readdirSync(dir)
    .filter((name) => /^\d{4}_[a-z0-9_]+\.py$/u.test(name) && name !== "__init__.py")
    .sort()
    .map((file) => {
      const source = readFileSync(join(dir, file), "utf8");
      const number = Number(file.slice(0, 4));
      const name = file.slice(0, -3);
      const deps = [];
      const pattern = new RegExp(
        `\\(\\s*['"]${FORK_MIGRATION_APP}['"]\\s*,\\s*['"](\\d{4}_[a-z0-9_]+)['"]\\s*\\)`,
        "gu",
      );
      let match;
      while ((match = pattern.exec(source)) !== null) deps.push(match[1]);
      return { file, name, number, deps, source, forkOwned: FORK_MIGRATION_SUFFIXES.some((suffix) => file.endsWith(suffix)) };
    });
}

function migrationLeaves(migrations) {
  const referenced = new Set(migrations.flatMap((migration) => migration.deps));
  return migrations.filter((migration) => !referenced.has(migration.name));
}

function isForkMigrationFile(file) {
  return FORK_MIGRATION_SUFFIXES.some((suffix) => file.endsWith(suffix));
}

/** The fork's own migrations: the ones the fork's commits added (or that carry a fork name). */
function forkMigrationNames(migrations, changedPaths = []) {
  const changed = new Set(changedPaths);
  const owned = migrations.filter(
    (migration) => isForkMigrationFile(migration.file) || changed.has(`${MIGRATIONS_DIR}/${migration.file}`),
  );
  return new Set(owned.map((migration) => migration.name));
}

/**
 * Renumber the fork's migrations behind upstream's newest leaf, keeping them chained in order:
 * the first depends on upstream's leaf, each later one on its predecessor.
 */
function planMigrationRenumber(migrations, forkOwned) {
  const leaves = migrationLeaves(migrations);
  if (leaves.length <= 1) return null;
  const forkLeaves = leaves.filter((leaf) => forkOwned.has(leaf.name));
  const upstreamLeaves = leaves.filter((leaf) => !forkOwned.has(leaf.name));
  if (forkLeaves.length === 0) {
    throw new Escalate(
      `upstream's own migrations have ${leaves.length} leaves (${leaves.map((l) => l.file).join(", ")})`,
    );
  }
  if (upstreamLeaves.length !== 1) {
    throw new Escalate(
      `expected one upstream migration leaf alongside the fork's ${forkLeaves.map((l) => l.file).join(", ")}, found ${upstreamLeaves.length}: ${upstreamLeaves.map((l) => l.file).join(", ") || "(none)"}`,
    );
  }
  const target = upstreamLeaves[0];
  const chain = migrations
    .filter((migration) => forkOwned.has(migration.name))
    .sort((a, b) => a.number - b.number);
  for (let i = 1; i < chain.length; i += 1) {
    if (!chain[i].deps.includes(chain[i - 1].name)) {
      throw new Escalate(
        `the fork's migrations are not one chain: ${chain[i].file} does not depend on ${chain[i - 1].file}`,
      );
    }
  }
  // The fork's own migrations are about to move, so the numbers start after upstream's newest.
  let next = Math.max(
    ...migrations.filter((migration) => !forkOwned.has(migration.name)).map((migration) => migration.number),
  );
  const depPattern = new RegExp(
    `\\(\\s*['"]${FORK_MIGRATION_APP}['"]\\s*,\\s*['"]\\d{4}_[a-z0-9_]+['"]\\s*\\)`,
    "gu",
  );
  const moves = [];
  for (const [index, migration] of chain.entries()) {
    next += 1;
    const newName = `${String(next).padStart(4, "0")}${migration.name.slice(4)}`;
    const replacement = index === 0 ? target.name : moves[index - 1].newName;
    moves.push({
      from: `${MIGRATIONS_DIR}/${migration.file}`,
      to: `${MIGRATIONS_DIR}/${newName}.py`,
      oldName: migration.name,
      newName,
      source: migration.source.replace(depPattern, `('${FORK_MIGRATION_APP}', '${replacement}')`),
    });
  }
  return { moves, dependency: target.name };
}

/** Renumber the fork's migrations after upstream's newest, when both are leaves. */
function fixMigrationLeaves(cwd, context = {}) {
  const migrations = readMigrations(cwd);
  const plan = planMigrationRenumber(migrations, forkMigrationNames(migrations, context.changedBefore));
  if (plan === null) return null;
  for (const move of plan.moves) rmSync(join(cwd, move.from));
  for (const move of plan.moves) writeFileSync(join(cwd, move.to), move.source, "utf8");
  for (const move of plan.moves) {
    mustGit(["rm", "--quiet", "--", move.from], cwd);
    mustGit(["add", "--", move.to], cwd);
  }
  return {
    moves: plan.moves.map(({ from, to }) => ({ from, to })),
    dependency: plan.dependency,
  };
}

// ---------- frontend lockfile ----------

function findPnpm() {
  const explicit = process.env.FORK_SYNC_PNPM;
  if (explicit) return explicit;
  const candidates = [
    "pnpm",
    join(process.env.HOME ?? "/root", ".nix-profile", "bin", "pnpm"),
    "/run/current-system/sw/bin/pnpm",
  ];
  for (const candidate of candidates) {
    const probe = spawnSync(candidate, ["--version"], { encoding: "utf8" });
    if (probe.status === 0) return candidate;
  }
  return null;
}

function packageJsonNeedsPmtiles(cwd) {
  const manifest = join(cwd, PACKAGE_JSON_PATH);
  if (!existsSync(manifest)) return false;
  try {
    const parsed = JSON.parse(readFileSync(manifest, "utf8"));
    return Boolean(parsed.dependencies?.pmtiles || parsed.devDependencies?.pmtiles);
  } catch {
    return false;
  }
}

/** Regenerate the lockfile so the fork's dependencies are back after taking upstream's side. */
function regenerateLockfile(cwd, context) {
  const lockPath = join(cwd, LOCKFILE_PATH);
  if (!existsSync(lockPath)) return null;
  const lock = readFileSync(lockPath, "utf8");
  const needsPmtiles = packageJsonNeedsPmtiles(cwd);
  const missing = needsPmtiles && !/\bpmtiles\b/u.test(lock);
  if (!context.lockfileTookUpstream && !missing) return null;
  const pnpm = findPnpm();
  if (pnpm === null) {
    throw new Escalate(
      `${LOCKFILE_PATH} needs regenerating (${context.lockfileTookUpstream ? "took upstream's side in a conflict" : "is missing pmtiles"}) but no pnpm was found on PATH or FORK_SYNC_PNPM`,
    );
  }
  const result = spawnSync(pnpm, ["install", "--lockfile-only", "--ignore-scripts", "--no-frozen-lockfile"], {
    cwd: join(cwd, "frontend"),
    encoding: "utf8",
    env: { ...process.env, CI: "true" },
  });
  if (result.status !== 0) {
    throw new Escalate(
      `pnpm install --lockfile-only failed: ${(result.stderr ?? result.stdout ?? "").trim().split("\n").slice(-3).join(" ")}`,
    );
  }
  mustGit(["add", "--", LOCKFILE_PATH], cwd);
  const changed = !git(["diff", "--cached", "--quiet", "--", LOCKFILE_PATH], cwd).ok;
  return changed ? LOCKFILE_PATH : null;
}

// ---------- generated commit ----------

function commitGenerated(cwd, context) {
  const migrationChange = fixMigrationLeaves(cwd, context);
  const lockChange = regenerateLockfile(cwd, context);
  const paths = [];
  if (migrationChange !== null) {
    for (const move of migrationChange.moves) paths.push(move.from, move.to);
  }
  if (lockChange !== null) paths.push(lockChange);
  if (git(["diff", "--cached", "--quiet"], cwd).ok) return null;
  mustGit(["commit", "-q", "-m", generatedMessage(context, migrationChange, lockChange)], cwd);
  return { paths, migrationChange, lockChange, commit: mustGit(["rev-parse", "HEAD"], cwd).trim() };
}

function generatedMessage(context, migrationChange, lockChange) {
  const body = [];
  if (migrationChange !== null) {
    body.push(
      `Renumber the fork's local places migrations after upstream's newest:`,
      ...migrationChange.moves.map(
        (move, index) =>
          `${move.from} -> ${move.to} (depends on ${index === 0 ? migrationChange.dependency : migrationChange.moves[index - 1].to.replace(`${MIGRATIONS_DIR}/`, "").replace(/\.py$/u, "")}).`,
      ),
    );
  }
  if (lockChange !== null) {
    body.push(`${lockChange} regenerated with pnpm install --lockfile-only from the rebased package.json.`);
  }
  return [
    "Fork sync: generated files for upstream " + context.upstreamTip.slice(0, 9),
    "",
    ...body,
    "The next sync drops this commit and generates it again from upstream's files.",
    "",
    GENERATED_TRAILER,
  ].join("\n");
}

// ---------- contract ----------

function describeContract() {
  return {
    generatedPaths: [MIGRATIONS_DIR, LOCKFILE_PATH],
    generatedCommit: `every sync drops the previous commit carrying "${GENERATED_TRAILER}" and makes a new one at the tip: it renumbers the fork's migrations when they are sibling leaves of an upstream migration, and regenerates frontend/pnpm-lock.yaml when the rebase took upstream's side of it`,
    conflictResolutions: [
      `${LOCKFILE_PATH}: take upstream's side; the generated commit regenerates it with pnpm install --lockfile-only`,
      `${FORK_OWNED_PATHS.join(", ")} and .github/workflows/fork-*.yml: take the fork's side; the fork owns those files`,
      "any other path: escalate, because the fork edits it and upstream changed it, so the merge is a real one",
    ],
    migrationRule: `after the rebase ${FORK_MIGRATION_APP} must have one migration leaf; when the fork's migrations (${FORK_MIGRATION_SUFFIXES.join(", ")}, or any migration the fork's commits added) are sibling leaves of upstream's newest, they are renamed to the numbers after it in chain order and the first one's dependency points at upstream's leaf`,
    verification: [
      "git log --no-merges upstream/main..HEAD holds the fork's previous non-generated commits plus one generated commit",
      "git diff --name-only upstream/base..HEAD names no file outside what the fork changed before the rebase, plus the generated paths",
      "HEAD:AGENTS.md still contains \"## Fork Policy\" and HEAD:FORK.md exists",
      "adventures has exactly one migration leaf",
      "frontend/pnpm-lock.yaml mentions pmtiles when frontend/package.json depends on it",
    ],
    push: "git push --force-with-lease=main:<the report's origin/main sha> origin HEAD:main",
    afterPush: "disable every active GitHub workflow on origin whose file is not .github/workflows/fork-*.yml",
    escalation:
      "a refusal that starts the escalation automation exits 0: the escalation thread owns the rebase, and a failed run is retried about a minute later, rebuilding the scratch worktree under it; a refusal that could not start it exits 2",
    checkout:
      "reset --hard <new origin/main> only when the checkout is clean, on main, and holds no commit missing from the new tip",
  };
}

// ---------- rebase ----------

function resolveConflict(path) {
  if (path === LOCKFILE_PATH) return { stage: 2, path, lockfileTookUpstream: true };
  if (isForkOwned(path)) return { stage: 3, path };
  throw new Escalate(`upstream changed ${path}, which the fork edits; merge the two by hand`);
}

function writeStage(context, { stage, path }) {
  const shown = git(["show", `:${stage}:${path}`], context.scratch);
  if (!shown.ok) {
    throw new Escalate(`${path} was deleted on one side (no stage ${stage}); a modify/delete conflict needs a human`);
  }
  writeFileSync(join(context.scratch, path), shown.out, "utf8");
}

function prepareScratch(context) {
  if (existsSync(scratch)) {
    const removed = git(["worktree", "remove", "--force", scratch]);
    if (!removed.ok) rmSync(scratch, { recursive: true, force: true });
  }
  git(["worktree", "prune"]);
  mustGit(["worktree", "add", "--force", "--detach", scratch, context.oldMain]);
}

function sequenceEditor(dropped) {
  const directory = mkdtempSync(join(tmpdir(), "adventurelog-fork-sync-todo-"));
  const file = join(directory, "drop-generated.mjs");
  writeFileSync(
    file,
    `import { readFileSync, writeFileSync } from "node:fs";
const dropped = ${JSON.stringify(dropped)};
const todo = process.argv[2];
const edited = readFileSync(todo, "utf8")
  .split("\\n")
  .map((line) => {
    const match = line.match(/^pick ([0-9a-f]+) /u);
    if (match && dropped.some((sha) => sha.startsWith(match[1]))) return \`drop \${line.slice(5)}\`;
    return line;
  })
  .join("\\n");
writeFileSync(todo, edited);
`,
    "utf8",
  );
  return { command: `${JSON.stringify(process.execPath)} ${JSON.stringify(file)}`, directory };
}

function rebase(context) {
  const resolved = new Set();
  const editor = sequenceEditor(context.previousGenerated);
  try {
    let result = git(
      [...REBASE_OPTIONS, "rebase", "-i", "--empty=drop", context.upstreamRef],
      context.scratch,
      { GIT_SEQUENCE_EDITOR: editor.command },
    );
    let round = 0;
    while (!result.ok) {
      round += 1;
      if (round > CONFLICT_ROUND_LIMIT) {
        throw new Escalate(`rebase did not converge within ${CONFLICT_ROUND_LIMIT} conflict rounds`);
      }
      const unmerged = lines(mustGit(["diff", "--name-only", "--diff-filter=U"], context.scratch));
      if (unmerged.length === 0) {
        const staged = mustGit(["diff", "--cached", "--name-only"], context.scratch).trim();
        if (staged.length === 0) {
          throw new Escalate(
            `rebase stopped without conflicts: ${result.err.split("\n").at(-1) ?? "(no stderr)"}`,
          );
        }
      } else {
        const resolutions = unmerged.map((path) => resolveConflict(path));
        for (const resolution of resolutions) {
          writeStage(context, resolution);
          resolved.add(resolution.path);
          if (resolution.lockfileTookUpstream) context.lockfileTookUpstream = true;
        }
        mustGit(["add", "--", ...unmerged], context.scratch);
      }
      result = git([...REBASE_OPTIONS, "rebase", "--continue"], context.scratch);
    }
  } finally {
    rmSync(editor.directory, { recursive: true, force: true });
  }
  return resolved;
}

function verify(context, generated) {
  const changed = lines(mustGit(["diff", "--name-only", `${context.upstreamRef}..HEAD`], context.scratch));
  const allowed = new Set([...context.changedBefore, ...(generated?.paths ?? [])]);
  const unexpected = changed.filter((path) => !allowed.has(path));
  if (unexpected.length > 0) {
    throw new Escalate(
      `the rebased tip changes files the fork did not change before the rebase: ${unexpected.join(", ")}`,
    );
  }
  const commits = lines(
    mustGit(["log", "--format=%s", "--no-merges", `${context.upstreamRef}..HEAD`], context.scratch),
  );
  const expected = context.forkCommitCount + (generated === null ? 0 : 1);
  if (commits.length !== expected) {
    throw new Escalate(
      `expected ${expected} fork commits on top of upstream (${context.forkCommitCount} carried over${generated === null ? "" : " + the generated commit"}), found ${commits.length}: ${commits.join(" | ")}`,
    );
  }
  const agentsSource = mustGit(["show", `HEAD:${AGENTS_PATH}`], context.scratch);
  if (!agentsSource.includes("## Fork Policy")) {
    throw new Escalate("the rebased AGENTS.md lost the fork's Fork Policy section");
  }
  if (!git(["cat-file", "-e", `HEAD:${FORK_DOC_PATH}`], context.scratch).ok) {
    throw new Escalate(`${FORK_DOC_PATH} is missing from the rebased tip`);
  }
  const leaves = migrationLeaves(readMigrations(context.scratch));
  if (leaves.length !== 1) {
    throw new Escalate(
      `after the rebase ${FORK_MIGRATION_APP} has ${leaves.length} migration leaves: ${leaves.map((l) => l.file).join(", ")}`,
    );
  }
  if (packageJsonNeedsPmtiles(context.scratch)) {
    const lock = mustGit(["show", `HEAD:${LOCKFILE_PATH}`], context.scratch);
    if (!/\bpmtiles\b/u.test(lock)) {
      throw new Escalate(`${LOCKFILE_PATH} lost the fork's pmtiles entry`);
    }
  }
}

// ---------- push, workflows, checkout ----------

function push(context) {
  if (dryRun) return "not pushed (dry run)";
  const result = git(["push", `--force-with-lease=main:${context.oldMain}`, "origin", "HEAD:main"], context.scratch);
  if (!result.ok) {
    throw new Escalate(
      `push rejected: ${result.err.split("\n").at(-1) ?? "(no stderr)"}; origin/main may have moved`,
    );
  }
  return "pushed";
}

function originRepoSlug() {
  const url = mustGit(["remote", "get-url", "origin"]).trim();
  const match = url.match(/github\.com[:/]([^/]+)\/([^/]+?)(?:\.git)?\/?$/u);
  return match === null ? null : `${match[1]}/${match[2]}`;
}

function disableUpstreamWorkflows() {
  if (dryRun) return "not touched (dry run)";
  const gh = process.env.FORK_SYNC_GH ?? "gh";
  const slug = originRepoSlug();
  if (slug === null) {
    return `could not read a GitHub owner/repo from origin's url: ${mustGit(["remote", "get-url", "origin"]).trim()}`;
  }
  const listed = spawnSync(
    gh,
    ["api", `repos/${slug}/actions/workflows`, "--paginate", "--jq", '.workflows[] | select(.state == "active") | "\\(.id) \\(.path)"'],
    { cwd: repo, encoding: "utf8" },
  );
  if (listed.status !== 0) {
    return `could not list workflows: ${(listed.stderr ?? listed.error?.message ?? "").trim()}`;
  }
  const disabled = [];
  const failed = [];
  for (const line of lines(listed.stdout)) {
    const [id, path] = line.split(" ");
    if (FORK_WORKFLOW_PATTERN.test(path)) continue;
    const result = spawnSync(gh, ["api", "-X", "PUT", `repos/${slug}/actions/workflows/${id}/disable`], {
      cwd: repo,
      encoding: "utf8",
    });
    (result.status === 0 ? disabled : failed).push(path);
  }
  const parts = [];
  if (disabled.length > 0) parts.push(`disabled ${disabled.join(", ")}`);
  if (failed.length > 0) parts.push(`could not disable ${failed.join(", ")}`);
  return parts.length === 0 ? "only fork workflows active" : parts.join("; ");
}

function syncCheckout(context) {
  if (dryRun) return "not touched (dry run)";
  const dirty = mustGit(["status", "--porcelain"]).trim();
  const branch = git(["symbolic-ref", "--short", "HEAD"]);
  if (dirty.length > 0 || !branch.ok || branch.out.trim() !== "main") {
    return "left alone (checkout is dirty or not on main)";
  }
  const head = mustGit(["rev-parse", "HEAD"]).trim();
  const behindOldMain = git(["merge-base", "--is-ancestor", head, context.oldMain]).ok;
  const unique = lines(mustGit(["cherry", context.newTip, head])).filter((line) => line.startsWith("+"));
  if (!behindOldMain && unique.length > 0) {
    return `left alone (checkout holds ${unique.length} commit(s) missing from the new tip)`;
  }
  mustGit(["reset", "--hard", context.newTip]);
  return "reset to the new tip";
}

function cleanup() {
  const removed = git(["worktree", "remove", "--force", scratch]);
  if (!removed.ok) {
    rmSync(scratch, { recursive: true, force: true });
    git(["worktree", "prune"]);
  }
}

// ---------- escalation & report ----------

function triggerEscalation() {
  const automationId = process.env.FORK_SYNC_ESCALATION_AUTOMATION_ID;
  const projectId = process.env.BB_PROJECT_ID;
  if (!automationId || !projectId) {
    return {
      detail: "escalation not triggered (FORK_SYNC_ESCALATION_AUTOMATION_ID or BB_PROJECT_ID unset)",
      started: false,
    };
  }
  const cli = process.env.BB_CLI ?? "bb";
  const args = ["automation", "run", automationId, "--project", projectId];
  const runId = process.env.BB_AUTOMATION_RUN_ID;
  if (runId) args.push("--idempotency-key", `fork-sync-${runId}`);
  const result = spawnSync(cli, args, { encoding: "utf8" });
  if (result.status === 0) {
    return { detail: `escalation automation ${automationId} started`, started: true };
  }
  return {
    detail: `escalation trigger failed: ${(result.stderr ?? result.error?.message ?? "").trim()}`,
    started: false,
  };
}

function buildReport(reason, context) {
  const details = [
    `mode: ${dryRun ? "dry run (nothing was pushed; the escalation must stop and report, not push)" : "live"}`,
    `reason: ${reason}`,
    `origin/main: ${context.oldMain}`,
    `upstream base (${context.upstreamRef}): ${context.upstreamTip}`,
    `failed worktree: ${context.scratch}`,
    `run: ${process.env.BB_AUTOMATION_RUN_ID ?? "manual"}`,
  ];
  if (existsSync(context.scratch)) {
    const unmerged = lines(git(["diff", "--name-only", "--diff-filter=U", "--", "."], context.scratch).out);
    if (unmerged.length > 0) details.push(`unmerged: ${unmerged.join(", ")}`);
    const status = lines(git(["status", "--porcelain"], context.scratch).out);
    if (status.length > 0) details.push(`worktree status: ${status.join(" | ")}`);
    const stop = git(["rebase", "--show-current-patch=diff"], context.scratch);
    if (stop.ok && stop.out.trim().length > 0) {
      details.push(`stopped patch:\n${stop.out.trim().split("\n").slice(0, 120).join("\n")}`);
    }
  }
  const contract = describeContract();
  details.push(`generated paths: ${contract.generatedPaths.join(", ")}`);
  details.push(`generated commit: ${contract.generatedCommit}`);
  details.push(`conflict resolutions: ${contract.conflictResolutions.join(" | ")}`);
  details.push(`migration rule: ${contract.migrationRule}`);
  details.push(`verification: ${contract.verification.join(" | ")}`);
  details.push(`push: ${contract.push}`);
  details.push(`after push: ${contract.afterPush}`);
  details.push(`escalation: ${contract.escalation}`);
  details.push(`checkout: ${contract.checkout}`);
  details.push(`contract source: node ${SELF_PATH} --describe, in a checkout of origin/main`);
  mkdirSync(dirname(reportPath), { recursive: true });
  writeFileSync(reportPath, `${details.join("\n")}\n`, "utf8");
  return details;
}

function report(prefix, reason, context, trailing = []) {
  const details = buildReport(reason, context);
  return [`${prefix}: ${reason}`, ...details, `report: ${reportPath}`, ...trailing]
    .filter((line) => line.length > 0)
    .join("\n");
}

// ---------- main ----------

function main(context) {
  mustGit(["fetch", "upstream", "--tags", "--prune"]);
  mustGit(["fetch", "origin", "--prune"]);
  context.oldMain = mustGit(["rev-parse", "origin/main"]).trim();
  context.upstreamRef = process.env.FORK_SYNC_UPSTREAM_REF ?? "upstream/main";
  context.upstreamTip = mustGit(["rev-parse", `${context.upstreamRef}^{commit}`]).trim();
  const behind = Number(mustGit(["rev-list", "--count", `origin/main..${context.upstreamTip}`]).trim());
  if (behind === 0) return "";
  const base = mustGit(["merge-base", "origin/main", context.upstreamTip]).trim();
  context.changedBefore = lines(mustGit(["diff", "--name-only", `${base}..origin/main`]));
  context.previousGenerated = lines(
    mustGit([
      "log",
      "--format=%H",
      "--no-merges",
      "--fixed-strings",
      `--grep=${GENERATED_TRAILER}`,
      `${context.upstreamTip}..origin/main`,
    ]),
  );
  context.forkCommitCount =
    Number(mustGit(["rev-list", "--count", "--no-merges", `${context.upstreamTip}..origin/main`]).trim()) -
    context.previousGenerated.length;

  prepareScratch(context);
  const resolved = rebase(context);
  const generated = commitGenerated(context.scratch, context);
  verify(context, generated);
  context.newTip = mustGit(["rev-parse", "HEAD"], context.scratch).trim();
  const pushResult = push(context);
  const workflowResult = disableUpstreamWorkflows();
  const checkoutResult = syncCheckout(context);
  cleanup();

  return [
    `Fork sync: ${behind} upstream commits rebased under ${context.forkCommitCount} fork commits; ${pushResult}`,
    `origin/main ${context.oldMain.slice(0, 9)} -> ${context.newTip.slice(0, 9)}`,
    resolved.size === 0 ? "conflicts: none" : `conflicts resolved: ${[...resolved].sort().join(", ")}`,
    `generated: ${
      generated === null
        ? "none"
        : [
            generated.migrationChange === null
              ? ""
              : `migrations ${generated.migrationChange.moves.map((move) => `${move.from} -> ${move.to}`).join(", ")}`,
            generated.lockChange === null ? "" : `${generated.lockChange} regenerated`,
          ]
            .filter(Boolean)
            .join("; ")
    }`,
    `workflows: ${workflowResult}`,
    `checkout: ${checkoutResult}`,
  ].join("\n");
}

export {
  Escalate,
  describeContract,
  fixMigrationLeaves,
  forkMigrationNames,
  migrationLeaves,
  planMigrationRenumber,
  readMigrations,
};

function invokedDirectly() {
  const entry = process.argv[1];
  return entry !== undefined && import.meta.url === pathToFileURL(resolve(entry)).href;
}

if (invokedDirectly()) {
  const context = { repo, oldMain: "", upstreamTip: "", scratch, newTip: "", lockfileTookUpstream: false };
  if (process.argv.includes("--describe")) {
    process.stdout.write(`${JSON.stringify(describeContract(), null, 2)}\n`);
  } else {
    try {
      const summary = main(context);
      if (summary.length > 0) process.stdout.write(`${summary}\n`);
    } catch (error) {
      if (error instanceof Escalate) {
        const escalation = triggerEscalation();
        process.stdout.write(
          `${report("FORK SYNC ESCALATED", error.message, context, [
            escalation.detail,
            escalation.started
              ? "exit: 0, because the escalation thread owns the rebase; a failed run is retried about a minute later, and a retry rebuilds the scratch worktree under that thread"
              : "exit: 2, because no escalation thread started, so this run must stay visible as a failure",
          ])}\n`,
        );
        process.exitCode = escalation.started ? 0 : 2;
      } else {
        const detail = error instanceof Error ? error.message : String(error);
        process.stdout.write(`${report("FORK SYNC FAILED", `mechanical sync failed: ${detail}`, context)}\n`);
        process.exitCode = 1;
      }
    }
  }
}
