// The fork's mechanical upstream sync keeps the fork's migrations after upstream's newest.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

import {
	Escalate,
	fixMigrationLeaves,
	planMigrationRenumber,
	readMigrations,
} from "../sync-fork-upstream.mjs";

const MIGRATIONS_DIR = "backend/server/adventures/migrations";

function migrationFile(name, dependencies) {
	const deps = dependencies.map((dependency) => `        ('adventures', '${dependency}'),`).join("\n");
	return `# ${name}

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
${deps}
    ]

    operations = []
`;
}

function migration(number, suffix, dependencies) {
	const name = `${number}_${suffix}`;
	return { name, file: `${name}.py`, number: Number(number), dependencies };
}

/** Build a scratch repo holding the given migrations, the way the sync finds them. */
function scratchRepo(files) {
	const root = mkdtempSync(join(tmpdir(), "fork-sync-test-"));
	const dir = join(root, MIGRATIONS_DIR);
	mkdirSync(dir, { recursive: true });
	writeFileSync(join(dir, "__init__.py"), "");
	for (const [file, source] of Object.entries(files)) writeFileSync(join(dir, file), source);
	const git = (...args) => spawnSync("git", args, { cwd: root, encoding: "utf8" });
	git("init", "-q");
	git("add", "-A");
	git("-c", "user.email=test@example.com", "-c", "user.name=test", "commit", "-q", "-m", "fixture");
	return { root, git, dir };
}

function population(entries) {
	const files = {};
	for (const entry of entries) files[entry.file] = migrationFile(entry.name, entry.dependencies);
	return files;
}

test("a sync where upstream adds no migration renumbers nothing", () => {
	// Given upstream's newest migration is still the fork migrations' dependency
	const repo = scratchRepo(
		population([
			migration("0091", "activity_heart_rate", ["0090_previous"]),
			migration("0092", "local_place", ["0091_activity_heart_rate"]),
			migration("0093", "localplace_region", ["0092_local_place"]),
		]),
	);
	try {
		// When the leaves are planned
		const migrations = readMigrations(repo.root);
		const plan = planMigrationRenumber(
			migrations,
			new Set(["0092_local_place", "0093_localplace_region"]),
		);
		// Then there is one leaf and nothing is renamed
		assert.equal(plan, null);
	} finally {
		rmSync(repo.root, { recursive: true, force: true });
	}
});

test("both fork migrations move behind a new upstream migration, still chained", () => {
	// Given upstream shipped its own 0092 on top of 0091
	const repo = scratchRepo(
		population([
			migration("0091", "activity_heart_rate", ["0090_previous"]),
			migration("0092", "upstream_index", ["0091_activity_heart_rate"]),
			migration("0092", "local_place", ["0091_activity_heart_rate"]),
			migration("0093", "localplace_region", ["0092_local_place"]),
		]),
	);
	try {
		// When the fork migrations are renumbered
		const migrations = readMigrations(repo.root);
		const plan = planMigrationRenumber(
			migrations,
			new Set(["0092_local_place", "0093_localplace_region"]),
		);

		// Then localplace_region follows local_place, both after upstream's 0092
		assert.deepEqual(
			plan.moves.map((move) => [move.from, move.to]),
			[
				[`${MIGRATIONS_DIR}/0092_local_place.py`, `${MIGRATIONS_DIR}/0093_local_place.py`],
				[`${MIGRATIONS_DIR}/0093_localplace_region.py`, `${MIGRATIONS_DIR}/0094_localplace_region.py`],
			],
		);
		assert.equal(plan.dependency, "0092_upstream_index");
		const [first, second] = plan.moves;
		assert.match(first.source, /\('adventures', '0092_upstream_index'\)/u);
		assert.match(second.source, /\('adventures', '0093_local_place'\)/u);
	} finally {
		rmSync(repo.root, { recursive: true, force: true });
	}
});

test("the files on disk are renamed and their dependencies rewritten", () => {
	// Given a scratch checkout with upstream's new 0092 beside the fork's two migrations
	const repo = scratchRepo(
		population([
			migration("0091", "activity_heart_rate", ["0090_previous"]),
			migration("0092", "upstream_index", ["0091_activity_heart_rate"]),
			migration("0092", "local_place", ["0091_activity_heart_rate"]),
			migration("0093", "localplace_region", ["0092_local_place"]),
		]),
	);
	try {
		// When the sync renumbers them
		const change = fixMigrationLeaves(repo.root, { changedBefore: [] });

		// Then only the new names exist and they chain off upstream's leaf
		const names = readdirSync(repo.dir).filter((name) => name.endsWith(".py") && name !== "__init__.py").sort();
		assert.deepEqual(names, [
			"0091_activity_heart_rate.py",
			"0092_upstream_index.py",
			"0093_local_place.py",
			"0094_localplace_region.py",
		]);
		assert.match(readFileSync(join(repo.dir, "0093_local_place.py"), "utf8"), /'0092_upstream_index'/u);
		assert.match(readFileSync(join(repo.dir, "0094_localplace_region.py"), "utf8"), /'0093_local_place'/u);
		assert.equal(change.dependency, "0092_upstream_index");
		// And the migration graph has a single leaf
		const migrations = readMigrations(repo.root);
		const referenced = new Set(migrations.flatMap((item) => item.deps));
		assert.deepEqual(
			migrations.filter((item) => !referenced.has(item.name)).map((item) => item.name),
			["0094_localplace_region"],
		);
	} finally {
		rmSync(repo.root, { recursive: true, force: true });
	}
});

test("a fork migration the fork's commits added is renumbered without a known suffix", () => {
	// Given a fork migration with a suffix the script has never heard of, listed among the fork's changes
	const repo = scratchRepo(
		population([
			migration("0091", "activity_heart_rate", ["0090_previous"]),
			migration("0092", "upstream_index", ["0091_activity_heart_rate"]),
			migration("0092", "local_place", ["0091_activity_heart_rate"]),
			migration("0093", "localplace_region", ["0092_local_place"]),
			migration("0094", "localplace_something", ["0093_localplace_region"]),
		]),
	);
	try {
		// When the sync renumbers the fork's migrations
		const change = fixMigrationLeaves(repo.root, {
			changedBefore: [
				`${MIGRATIONS_DIR}/0092_local_place.py`,
				`${MIGRATIONS_DIR}/0093_localplace_region.py`,
				`${MIGRATIONS_DIR}/0094_localplace_something.py`,
			],
		});

		// Then all three move, in order, to the numbers right after upstream's newest
		assert.deepEqual(
			change.moves.map((move) => move.to.replace(`${MIGRATIONS_DIR}/`, "")),
			["0093_local_place.py", "0094_localplace_region.py", "0095_localplace_something.py"],
		);
	} finally {
		rmSync(repo.root, { recursive: true, force: true });
	}
});

test("two upstream migration leaves escalate instead of guessing", () => {
	// Given two new upstream migrations on top of 0091, both leaves
	const repo = scratchRepo(
		population([
			migration("0091", "activity_heart_rate", ["0090_previous"]),
			migration("0092", "upstream_one", ["0091_activity_heart_rate"]),
			migration("0093", "upstream_two", ["0091_activity_heart_rate"]),
			migration("0092", "local_place", ["0091_activity_heart_rate"]),
			migration("0093", "localplace_region", ["0092_local_place"]),
		]),
	);
	try {
		// When the sync looks at the leaves
		const migrations = readMigrations(repo.root);
		// Then it refuses with an escalation rather than renumbering
		assert.throws(
			() => planMigrationRenumber(migrations, new Set(["0092_local_place", "0093_localplace_region"])),
			(error) => error instanceof Escalate && /one upstream migration leaf/u.test(error.message),
		);
	} finally {
		rmSync(repo.root, { recursive: true, force: true });
	}
});
