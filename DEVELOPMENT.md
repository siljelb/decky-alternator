# Developing Alternator

## Runtime model

Decky loads `main.py` as the desktop user and supplies React, UI components, the router and RPC transport to the frontend. No service or additional IPC server is installed. The ZIP contains a single Alternator directory. The build uses an explicit file list to avoid packaging developer files, caches and user data.

The entry point in `src/index.tsx` registers the Quick Access Menu, the `/alternator` route and an optional patch to Steam’s library detail view. The patch in `src/library.tsx` inserts a slot in the app details container. Big Picture uses a different header renderer from desktop Steam. A React portal places the controls in a dedicated host beside the native Play column, located through Decky’s `PlayButtonContainer` class. A page-local observer moves the same host back into the slot if Steam replaces the header. Only the plugin host moves. Steam keeps its Play control and activation behaviour. The controller bridge handles left and right between the last native control and the shortcut strip. Cleanup disconnects the observer, removes the listeners and releases the host. When the `steamMenu` preference is on, `src/index.tsx` registers an Alternator entry for `/alternator` in Steam's main menu through `src/steamMenu.tsx`. That file is Steamcord's shared menu contract, copied unchanged under BSD-3-Clause, so one patch serves Alternator and Necrosiak's plugins; replace it only with a newer upstream copy, and keep it out of Prettier.

Steam builds its gamepad navigation tree independently of CSS. Use `Focusable` with `flow-children="row"` for action rows, `grid` for wrapping cards and `column` for vertical sections. Only the strip of shortcuts should scroll horizontally. Keep this integration optional. Test both the library page and plugin reload whenever Steam or Decky changes its router.

The menu and fullscreen page live in separate React roots. `src/api.ts` shares one snapshot and a busy flag between them. Quick mutations return fresh snapshots. Profile changes start backend jobs; `start` in `src/api.ts` polls `status` while any job runs and toasts each outcome. `launchAfter` queues a launch on a job id and drops it if the job fails or is cancelled; the library shortcuts use it for **Update and play** and for playing a busy profile. `src/updates.tsx` holds `playProfile`, which every modded Play button uses (queue behind a running job, else review waiting updates, else launch), the shared `UpdateBadge` and the update review dialog; it reads `updates` and passes the chosen ids to `upgrade`, or no ids when everything is selected. Catalogue, artwork and icon reads use independent requests. Responses from stale components are ignored. `src/model.ts` ranks installed games, favourites and recent launches, and resolves the selected profile. A missing saved profile deliberately blocks modded play until the user chooses a replacement.

## RPC contract

The TypeScript call signatures in `src/api.ts` correspond to async methods on `Plugin` in `main.py`, which delegate to `Library` in `backend/library.py`. Pass serialisable values as positional arguments. Raise a descriptive `ValueError` on failure so the caller can surface it in a toast. Methods marked *job* validate synchronously, then return a job object (`id`, `kind`, `slug`, `profile`, `label`, `state`, `error`, `result`, `progress`) and continue in a background thread. Only one job runs per profile.

| Method | Input | Result |
| --- | --- | --- |
| `status` | None | Data folder, home, preferences, games (with `installed`, `proton`, `nativeLoader`, `profiles`, `stores`, `galeProfiles`), jobs, update counts, last check time, `checking` and Alternator's `version` |
| `configure` | Action, game slug, value | Updated status. Actions are game, select, favourite (game pin), profileFavourite (named shortcut), recent, backup, root (Gale folder), autoUpdate, autoUpgrade, steamMenu and selfUpdate |
| `profile` | Action (create, rename, clone, delete), slug, name, new name | Updated status |
| `launch` | Game slug, profile name or null for vanilla | Message after syncing the profile, preparing the game folder and requesting `steam -applaunch` |
| `mods` | Slug, profile | Locked packages with version, source, explicit, enabled, installed and dependants |
| `preview` | Slug, profile, package id, source, version requirement | Added, removed and changed packages. Writes nothing |
| `add` / `remove` / `toggle` / `upgrade` / `repair` | Slug, profile and package arguments | *Job* |
| `updates` | Slug, profile, force | Packages that `upgrade` would change |
| `changelog` | Slug, source, package id, version | The release's Markdown changelog from the store's `api/experimental/.../changelog/` endpoint, or "" when none was published; cached in memory |
| `check_all` | None | Update counts for every profile; may auto-install |
| `alternator_release` | Force | The newest Alternator release: current and latest version, `available`, ZIP URL, SHA-256, notes, page and check time |
| `job` / `jobs` / `cancel` | Job id | Job objects |
| `clean` | None | Number of unused store entries deleted |
| `import_profile` | Slug, profile code or .r2z path, optional name | *Job* creating a new profile |
| `import_gale` | Slug, Gale profile name, optional name | *Job* creating a new profile |
| `export_profile` | Slug, profile, optional folder | Path of the written .r2z and Hexium mods left out |
| `share_profile` | Slug, profile | Thunderstore profile code and Hexium mods left out |
| `artwork` | Game slug | Local Steam hero JPEG data URI or empty string |
| `browse` | Game slug, filter object | Up to 12 grouped entries, category choices, total count and per-source warnings |
| `icon` | Store image URL | Cached raster data URI or empty string |

## Mod engine

`backend/engine/` is a standard-library Python port of [tempest](https://github.com/Kesomannen/tempest) and [loadsmith](https://github.com/Kesomannen/loadsmith). Ported modules name their origin, and note any deliberate deviation, in a header.

- A profile is a folder under `~/.local/share/alternator/<game>/profiles/<name>/` holding `alternator.json` (requested mods, default source, disabled list), `alternator.lock` (resolved versions, sources, URLs, dependencies) and `.alternator/state.json` (files installed per package). The mod files themselves sit where BepInEx expects them inside the profile.
- `manifest.resolve` walks dependencies breadth-first and picks the newest version matching every requirement, reusing locked versions unless updating. Dependencies prefer the source of the mod that needs them and fall back to the other store.
- `profile.Engine.apply` resolves before writing anything, then saves the manifest and lockfile and syncs. `sync` diffs state against the lockfile, removes stale packages (keeping configs unless purged), downloads missing archives to the shared store with retries, installs them using the schema's install rules and saves state after each package. An interrupted sync is finished by the next one.
- `store.py` keeps one extracted copy per package version. Profiles hard-link to it, falling back to copies across filesystems. Config files are always real copies.
- `schema.py` converts the Thunderstore ecosystem schema (cached daily) into install rules. `loaders.py` holds the BepInEx launch logic; `steam.py` finds games, compatibility tools and the Proton prefix.
- `r2z.py` reads and writes r2modman exports (`export.r2x` plus configs), Thunderstore profile codes and Gale profile folders. Imports seed a lockfile with the exported versions, so they are kept until the user updates. A successful Gale import writes `.alternator/origin.json` with the Gale folder, which hides that Gale profile from `galeProfiles` while the Alternator profile exists.
- `backend/updater.py` checks every profile in a daemon thread when the plugin loads and six-hourly after, and upgrades when `autoUpgrade` is on and the game is not running. Counts persist in `updates.json` in the runtime dir; a failed check keeps the last count, and each profile job recounts its profile from the cached index before it reports done. `checking` in the status keeps the frontend polling until a check ends.

## Launching

`Library.launch` refuses while the game or a profile job is running. It syncs the profile, copies the loader's top-level files and Doorstop libraries into the game folder (skipping identical files), and calls `steam -applaunch <appid> <args>` in the desktop session's environment. Modded arguments enable Doorstop and target the profile's preloader; vanilla arguments disable it when a loader is present. For Proton games the backend adds `"winhttp"="native,builtin"` to the prefix's `user.reg`; a missing prefix produces an error asking for one vanilla start. Native Linux Valheim only honours the arguments when Steam runs `./start_game_bepinex.sh %command%`, which the Settings tab can apply reversibly.

## Files and catalogue

- Decky settings contain `alternator.json` with game preferences, update preferences, the Gale folder and the optional Steam options backup. The legacy `favourites` list stores pinned game slugs. The `profileFavourites` map stores ordered, case-sensitive profile names by slug. Renames and deletes update both. Settings are replaced atomically.
- The Decky runtime directory contains `catalogue/` with compressed store snapshots, the ecosystem schema and cached icons. The cache can be discarded while the plugin is stopped.
- Catalogue reads use each community's compressed package listing index. Individual sources refresh after 30 minutes, retry after 90 seconds on failure and can be refreshed manually. Old results remain available on failure.
- Network access is limited to HTTPS on the Thunderstore and Hexium domains, including their CDNs, with bounded response sizes. Archives are extracted with path, size and entry-count checks. Deprecated and mature listings are excluded from Discover.
- Network access is limited to HTTPS on the Thunderstore and Hexium domains, including their CDNs, with bounded response sizes. Archives are extracted with path, size and entry-count checks. Deprecated and mature listings are excluded from Discover.
- Decky's bundled OpenSSL looks for CA certificates in `/usr/lib/ssl`, which SteamOS and Arch-based systems lack, and Decky does not configure TLS for plugins. `engine/net.py` therefore falls back to the system CA bundle, or to the certifi bundle shipped with Decky.
- Gale's data folder is read only, for its game list and profile imports. Alternator never writes to it or reads its SQLite database.

## Logs

- Alternator writes to Decky's per-plugin log, `~/homebrew/logs/Alternator/<start time>.log`, and Decky keeps the newest five files. RPC errors are logged there: user-facing `ValueError`s as warnings, anything else with a traceback. Failed jobs and failed store index refreshes, including the underlying network error, are logged as well.
- Decky's own journal, `journalctl -u plugin_loader`, also records each failed RPC, but only with the loader's traceback.
- Decky 4.0 delivers Python exceptions to the frontend with an empty message. `message()` in `src/api.ts` reads the text from the traceback's last line instead.

## Verification before releasing

1. Run `npm test` and `npm run package`. Inspect the ZIP with `unzip -t out/Alternator.zip`. Install the ZIP in a local Decky development session.
2. Test Quick Access and fullscreen navigation using only the controller at handheld and TV resolutions. Check the keyboard, tab changes, focus restoration and Back from package details and modals.
3. Create a profile, install a mod with dependencies from each store, disable and re-enable it, remove it with and without configs, duplicate and rename the profile, and delete it. Watch progress and cancel a large download.
4. Launch two Valheim profiles and vanilla from Gaming Mode, on native Linux (with the launch option) and under Proton. Inspect `BepInEx/LogOutput.log` for the expected plugins and confirm vanilla loads none. Check that editing `user.reg` while Steam runs persists, and that profiles on an SD card fall back to copies. Repeat with another Proton game before claiming support.
5. Import a known profile code, an .r2z file and a Gale profile, and compare mod versions and configs. Export and share a profile and import it in r2modman or Gale.
6. Leave an outdated mod in a profile, restart the plugin, and confirm the saved count shows at once and the check finishes shortly after; enable automatic installs and confirm it skips a running game.
7. Test search and launching offline. Confirm the unavailable store is labelled and installed profiles still launch. Reload the plugin twice and verify the library shortcut is unique and the route disappears on unload.
8. On a disposable native Valheim setup, verify the launch option preview, cancellation and restoration. Confirm edits made outside Alternator are preserved.

## Continuous integration and releases

`.github/workflows/ci.yml` runs on every push and pull request. It checks formatting, runs the Python tests on 3.11 and the newest Python, runs the React tests, builds `out/Alternator.zip` and keeps it as a workflow artifact.

`.github/workflows/release.yml` runs when a `v*` tag is pushed. It fails unless the tag matches `package.json`'s version and `CHANGELOG.md` has a section for it. Then it runs the tests, builds the ZIP and publishes a GitHub release with the install URLs, a `<!-- changelog -->` marker and that section as the notes and `Alternator.zip` attached. Versions with a suffix such as `-beta.1` are marked as pre-releases. Others become GitHub's latest release, available from `https://github.com/siljelb/decky-alternator/releases/latest/download/Alternator.zip`.

To release:

1. Finish the on-device checks above.
2. Move the **Unreleased** entries in `CHANGELOG.md` under a new `## [x.y.z] - YYYY-MM-DD` heading, and update the compare links at the bottom.
3. Run `npm version x.y.z --no-git-tag-version`, then commit.
4. Tag and push: `git tag -a vx.y.z -m "Alternator x.y.z" && git push origin main vx.y.z`.

`backend/selfupdate.py` reads the newest release from GitHub's releases API, pre-releases included, and caches it for an hour. It takes the notes after the marker and the ZIP's SHA-256 from the asset's `digest`. `installAlternator` in `src/api.ts` calls Decky's `utilities/install_plugin` route over `window.DeckyBackend` with install type 2 (update), the same route as Decky's store. Decky prompts, checks the hash and reloads the plugin. The route is internal to Decky; when it is missing, Alternator shows the URL instead.
