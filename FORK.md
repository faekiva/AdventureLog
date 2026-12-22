# faekiva/AdventureLog — soft fork

A personal forward-port of [seanmorley15/AdventureLog](https://github.com/seanmorley15/AdventureLog).
`main` is upstream tag **v0.14.0** (`e17bc9a`) plus the commits below, kept as a short stack so a
new upstream release is a rebase, not a merge. Upstream is untouched; nothing here is proposed
upstream unless it is opened as a PR from a branch of its own.

## What the fork carries

One line per commit on top of the base tag, bottom-up:

| Commit | What it does |
|---|---|
| `backend: local places table as a Nearby and Places search source` | `LocalPlace` model + migration `0092_local_place`, `services/places/local_source.py`; with `LOCAL_PLACES_ENABLED=true` Nearby reads the table instead of Overpass and Places search answers from it before Nominatim/Google |
| `quick add: keep the address the caller already has` | `services/quick_add.py` and `map/places.ts`: a result's own street address wins over the reverse-geocoded display name |
| `settings: COOKIE_DOMAIN override for cookie domain` | explicit `COOKIE_DOMAIN` (empty = host-only cookie) for hosts under a private suffix such as `*.ts.net` |
| `map: Businesses and POIs layers from PMTiles` | `BusinessPlacesLayer.svelte`, the map page's Businesses and POIs toggles, `pmtiles@4.5.0` |
| `map: keep the search bar and its results above the floating toolbar` | phone layering fix (`z-30` on the search-bar row) |
| `adventures: a visit with no date makes a place visited` | rules, list/pin/dashboard/stats annotations and the "Visited (date unknown)" UI control |
| `fork: FORK.md, Fork Policy, upstream sync scripts and fork CI` | the fork's own infrastructure (see `AGENTS.md`) |
| `frontend: host-only session cookie and legacy domain cleanup` | `lib/server/session-cookies.ts`: `sessionid` is host-only by default and honours non-empty `COOKIE_DOMAIN`; the legacy parent-domain `sessionid`/`csrftoken` cookies are expired on login, logout and when duplicated in a request |
| `integrations: Dawarich location history import with a place picker` | `DawarichIntegration`, `DawarichStop`, `DawarichIgnoredSpot` (migration `0010_dawarich`), `services/dawarich/` (points client, cluster+gap stop detection, candidate list from own Locations + `LocalPlace`, preselection, confirm/skip/ignore, hourly `jobs.sync_dawarich`), Dawarich settings card, review page `/integrations/dawarich`, navbar stops-to-review badge; key is write-only and must be the existing Dawarich key |

`scripts/sync-fork-upstream.mjs`, `scripts/run-sync-fork-upstream.mjs`, `AGENTS.md`, this file and
`.github/workflows/fork-*.yml` are fork infrastructure (see `AGENTS.md` § Fork Policy) — a conflict
in them resolves to our side.

## Notes for deployments

- **Tiles are not in this repo.** The Businesses and POIs layers read
  `/tiles/chicago-businesses.pmtiles` and `/tiles/chicago-osm-pois.pmtiles` from the app's origin.
  The tile files and the dataset loader for `adventures_localplace` live outside the fork; without
  the tiles the two toggles appear and draw nothing, and without the table `LOCAL_PLACES_ENABLED`
  must stay `false` (the default).
- **`LOCAL_PLACES_ENABLED`** (default `false`) switches Nearby recommendations and Places search to
  the `LocalPlace` table. `COOKIE_DOMAIN` is unset by default: Django and the frontend both keep
  their cookies host-only, and a non-empty value opts into that parent domain.
- **Visited rule:** a place is visited when one of its visits has started (start date today or
  earlier, UTC) or when it has a visit with no start date and an empty end date or an end date today
  or earlier. A visit dated in the future still does not count. The single source of truth is
  `backend/server/adventures/utils/get_is_visited.py` (`is_location_visited` for a model instance,
  `visited_visit_q()` for annotations).
- **Workflows:** upstream's GitHub Actions are disabled on the fork (they publish images and need
  upstream's secrets). Only `.github/workflows/fork-ci.yml` runs: backend tests and frontend build.

## Upgrade

An upstream sync moves `main` only; a deployment moves when the monorepo pin is bumped.

1. **Automated (daily):** the bb automation "Sync fork with upstream/main" runs
   `scripts/run-sync-fork-upstream.mjs`, which fetches `origin/main` and executes that commit's
   `scripts/sync-fork-upstream.mjs`. It rebases the stack onto `upstream/main` in a scratch worktree,
   resolves the mechanical cases (migration renumbering, `pnpm-lock.yaml` regeneration, fork-owned
   files), verifies the stack, pushes with `--force-with-lease`, and disables non-fork workflows. A
   real conflict escalates to the "Fork sync escalation" agent automation and writes
   `/tmp/adventurelog-fork-sync/last-failure.txt`.
2. **By hand:** `git fetch upstream --tags`, rebase the stack onto the new tag (keep it one commit
   per row above), run `python manage.py test` in `backend/server` and `pnpm run build` in
   `frontend`, then push to `main`.
3. **Ship the pin:** in the monorepo, `containers/adventurelog/bump-fork-pin.sh <commit>` verifies
   the commit is on `faekiva/AdventureLog` `main`, rewrites `FORK_COMMIT` in
   `containers/adventurelog/fork-pin.env`, and commits it ready to land.

`node scripts/sync-fork-upstream.mjs --describe` prints the contract a sync run enforces;
`FORK_SYNC_DRY_RUN=1` and `FORK_SYNC_UPSTREAM_REF=<ref>` run it without pushing.
