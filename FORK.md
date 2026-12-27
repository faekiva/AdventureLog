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
| `places: normalize search text for Japanese and multi-region names` | `local_source.normalize_query()` is the dataset's normalization (NFKD, drop U+0300–U+036F only, NFKC, casefold, delete apostrophes, other than letters/numbers to space, collapse), so CJK names match on substrings — `一蘭` finds `一蘭 渋谷店` |
| `places: a region column on LocalPlace` | `LocalPlace.region` (migration `0093_localplace_region`, indexed, default `''`) for the loader's per-region swap; rows from another region are no longer labelled Chicago; Dawarich import candidates cover every region |
| `places: rank local search by the map centre and fall through outside it` | `GET /api/places/search/?near=lat,lon`: local rows answer only within 50 km of `near`, ranked by text score then distance, and otherwise Nominatim/Google answer; the map page's search bar sends the viewport centre |
| `places: bias the Nominatim fallback toward the map centre` | with `near`, the Nominatim request carries a `viewbox` around the point (cached per viewbox), so the fallback answers for the map the user is looking at |
| `nearby: fall back to the upstream provider outside local coverage` | with `LOCAL_PLACES_ENABLED`, a point with no `LocalPlace` row within the radius queries Overpass instead of returning nothing |
| `map: pick the places tiles from /tiles/regions.json` | `lib/map/placesLayers.ts`: `places-businesses.pmtiles` / `places-pois.pmtiles` when `regions.json` is published, the legacy Chicago pair when it is missing or unreadable |
| `fork: the upstream sync renumbers the whole fork migration chain` | `scripts/sync-fork-upstream.mjs` moves every fork migration behind upstream's newest, keeping the chain, with tests in `scripts/tests/` that fork CI runs |
| `adventures: merge two places into one` | `services/locations/merge.py` + `GET/POST /api/locations/{id}/merge/`: one transaction moves visits (with activities), trails, collections, images, attachments, itinerary items and Dawarich stop ids onto the kept place, fills its empty fields (its own values win) and deletes the other; tests in `adventures/tests/locations/test_location_merge.py` |
| `frontend: merge a place into another from its page` | `MergeLocationModal.svelte` behind a “Merge into…” item in the place page's menu: pick the place to keep, preview what moves, confirm |
| `integrations: offer the existing place when a new one would duplicate it` | confirming a Dawarich stop with `new` returns 409 `duplicate_location` when an own place within 150 m has a ≥0.7 similar name, with `create_anyway` to override; the review page offers “Use this place” or “Create a new one anyway” |
| `adventures: merge two places into one` | `services/locations/merge.py` + `GET/POST /api/locations/{id}/merge/`: one transaction moves visits (with activities), trails, collections, images, attachments, itinerary items and Dawarich stop ids onto the kept place, fills its empty fields (its own values win) and deletes the other; tests in `adventures/tests/locations/test_location_merge.py` |
| `frontend: merge a place into another from its page` | `MergeLocationModal.svelte` behind a “Merge into…” item in the place page's menu: pick the place to keep, preview what moves, confirm |
| `integrations: offer the existing place when a new one would duplicate it` | confirming a Dawarich stop with `new` returns 409 `duplicate_location` when an own place within 150 m has a ≥0.7 similar name, with `create_anyway` to override; the review page offers “Use this place” or “Create a new one anyway” |
| `dawarich: refresh the nearby stops after a confirm` | the review page re-fetches candidates for pending stops within 400 m of a confirmed one, keeping the user's in-progress choice, typed name and search; `nextSelection`/`stopsNear` live in `lib/dawarich.ts` with unit tests |
| `dawarich: use fix accuracy in stop detection` | a point's reported accuracy (up to 150 m) widens cluster, gap-stop and merge reach, so noisy indoor fixes ~100 m off in a large building still make one stop; tests in `integrations/tests/dawarich/test_stop_detection.py` |
| `places: mark a place as a daily place` | `Location.is_daily_place` (migration `0094_location_is_daily_place`; owner-only) with a Daily place toggle in the place editor and a badge on the place page; the Dawarich import turns all presence at such a place on one local day into one automatic visit |
| `dawarich: one automatic visit per local day at a daily place` | `services/dawarich/daily.py` groups a daily place's readings by local day, tolerating noisy indoor fixes, quiet-while-parked silences and lunch trips away; a closed day creates one Visit and a confirmed `DawarichStop` (`daily_date`, migration `0011_dawarichstop_daily_date`) with no review, an in-progress day holds the cursor, brief pass-bys make no visit, and a detected stop overlapping an existing reviewed/queued stop is not queued again |
| `dawarich: review stops on a full-height map` | `/integrations/dawarich` shows one stop at a time beside a map that fills the screen (`StopMap`, `CandidateList`, `StopQueue`): places are labelled and picked on the map or in the list, “All stops” shows the queue as numbered pins with “Confirm all best guesses”, phones get a “Bigger map” toggle; camera and queue helpers live in `lib/dawarich.ts` with unit tests |
| `dawarich: show the rest of the day while reviewing a stop` | `GET /api/integrations/dawarich/days/{day}/` (`services/dawarich/day.py`) lists one local day from AdventureLog's own data: visits, and the pending, skipped and ignored stops that did not become one; `DayStrip` under the review map shows it in time order, with pins and a “Whole day” view on the map; tests in `integrations/tests/dawarich/test_day.py` |
| `dawarich: search places near the stop, from an index` | the picker's search reads `LocalPlace` rows within 10 km of the stop, nearest first, from the covering index `localplace_search_idx` (migration `0095_localplace_search_idx`, ~0.5 GB for 4M rows) instead of scanning the whole table; the nearby list keeps the closest places when there are more than it can show; tests in `integrations/tests/dawarich/test_local_places_search.py` |
| `map: one Places toggle with kinds of place, everyday ones off` | replaces the Businesses and POIs toggles: `lib/map/placeKindRules.json` sorts the dataset's source categories into twelve kinds, `PlacesLayerControl.svelte` picks which are drawn (trip kinds by default, remembered in the browser), and the layers filter and colour by kind in the map style, so the tiles are unchanged |
| `dawarich: list everyday places last in the stop review` | candidates the map hides by default (offices, clinics, errands) come after the rest under their own heading, and the best guess prefers a trip place within 100 m; name searches stay nearest first. `services/places/place_kind_rules.json` is a copy of the frontend's rules, kept identical by `placeKinds.test.ts` |
| `dawarich: list every place around a stop` | no 500-place cap on the nearby list. `GET …/stops/` returns each stop with only its best `guess`; the review page reads a stop's places when it is opened (`…/candidates?limit=200` for the closest, then all of them when `has_more`) and preloads the next stop, and the list draws rows as it is scrolled; tests in `integrations/tests/dawarich/test_dense_places.py` and `CandidateList.svelte.test.ts` |
| `map: keep the Places menu on the screen on phones` | the kinds-of-place menu is as tall as the room below its button instead of `70vh`, which ran past the bottom of the map page and hid the last buttons; tests in `PlacesLayerControl.svelte.test.ts` |
| `places: spatial and name indexes for the places table` | `LocalPlace` has one GiST index on the position and one trigram index on the name (migration `0096_localplace_spatial_indexes`, needs `pg_trgm`) in place of six b-trees; every read goes through `services/places/local_queries.py`, coordinates skip the table, and without a map position only names the index can look up are searched there |
| `places: search outward from the map` | `GET /api/places/search-outward/` (`services/places/step_search.py`): the view first, then rings to 50 km that leave out what was already read, `next_step` to go on; the map's search bar shows each area as it answers, in a list that only scrolls vertically. `GET /api/places/local/` reads one place |
| `map: one tile file per kind of place` | `PlacesLayer.svelte` fetches only the kinds that are on, from the `kinds` in `/tiles/regions.json`, so nothing is thinned out by a kind that is hidden; details are read when a place is picked |
| `frontend: load maps and editors when they are opened` | the location, lodging and transportation editors and the trip page's map, stats, story and recommendations are `{#await import(…)}`; gzipped script goes from 540 to 108 KB on `/locations` and from 866 to 327 KB on a trip |
| `api: fewer queries for visited places and location suggestions` | `select_related`/`prefetch_related` where a query ran per row |
| `places: find places by address without a map position` | a trigram index on `UPPER(address)` (migration `0097_localplace_address_idx`, SQL because Django needs `django.contrib.postgres` installed to write it); when neither the names nor Nominatim/Google answer a search, the places whose address holds every word do; tests in `adventures/tests/places/test_address_search.py` |
| `core: cache keys tell non-Latin texts apart` | `build_cache_key` hashes a part that is not ASCII; the sanitizer dropped it, so all Japanese Nominatim searches shared one cached answer |
| `places: ask a language model how a place is written locally` | `GET /api/places/search/?suggest=true`, sent by the search boxes only: when typed text finds little or nothing, `services/places/suggested_search.py` searches for what the model (`providers/places/llm.py`) suggests, so results are always real places; a district written with the wrong characters is found by how the ward's real districts are read. Off unless `PLACES_LLM_URL` and `PLACES_LLM_MODEL` are set (`PLACES_LLM_TOKEN_FILE` for a bearer token); tests in `adventures/tests/places/test_suggested_search.py` |

`scripts/sync-fork-upstream.mjs`, `scripts/run-sync-fork-upstream.mjs`, `scripts/tests/`,
`AGENTS.md`, this file and `.github/workflows/fork-*.yml` are fork infrastructure (see `AGENTS.md`
§ Fork Policy) — a conflict in them resolves to our side.

## Notes for deployments

- **Tiles are not in this repo.** The map's Places toggle reads `/tiles/regions.json` from the app's
  origin: `kinds` names one PMTiles file per kind of place, asked for as `?v=<generated_at>` so they
  can be cached for good. Without it the toggle draws nothing. The tile files and the dataset loader
  for `adventures_localplace` live outside the fork, and carry a copy of
  `backend/server/adventures/services/places/place_kind_rules.json`: change both together. Without the
  table `LOCAL_PLACES_ENABLED` must stay `false` (the default).
- **`LOCAL_PLACES_ENABLED`** (default `false`) switches Nearby recommendations and Places search to
  the `LocalPlace` table. Places search takes the map centre as `near=lat,lon`: local rows answer
  only within 50 km of it, ranked by text score then distance, and outside that range (or when
  nothing matches) Nominatim/Google answer as they do without the table; with no `near` any local
  match answers. Nearby falls back to Overpass when the table has no row within the radius.
  `LocalPlace.region` names the dataset region a row belongs to (default `''`).
  `COOKIE_DOMAIN` is unset by default: Django and the frontend both keep their cookies host-only,
  and a non-empty value opts into that parent domain.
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
