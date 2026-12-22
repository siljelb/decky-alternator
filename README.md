# <img src="./src/alternator-symbol-wave.svg" alt="" width="40" height="40"> Alternator

[![CI](https://github.com/siljelb/decky-alternator/actions/workflows/ci.yml/badge.svg)](https://github.com/siljelb/decky-alternator/actions/workflows/ci.yml)

A controller-first mod manager for [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader). Create profiles, install mods from Thunderstore and Hexium, keep them updated and launch modded or vanilla through Steam, all from Gaming Mode.

**Development build.** The target is Linux Gaming Mode with native Steam and Decky Loader. Valheim is the reference game. Every BepInEx game in the Thunderstore ecosystem schema is listed when installed in Steam. They need individual testing, particularly under Proton. Games using other loaders (MelonLoader, Northstar and so on) are not supported as of now.

## Install and play

1. Install Decky Loader. Install the game in Steam and, for Proton games, start it once without mods so Steam creates its prefix.
2. In Decky settings, enable **Developer Mode**.
3. Install Alternator in one of these ways:
   - **From URL** (easiest on the device): open **Decky settings → Developer → Install Plugin from URL**, enter **`https://github.com/siljelb/decky-alternator/releases/latest/download/Alternator.zip`** and select **Install**. This URL always points to the newest stable release. Each [release](https://github.com/siljelb/decky-alternator/releases) also lists a link to its own ZIP.
   - **From a ZIP file:** download `Alternator.zip` from a [release](https://github.com/siljelb/decky-alternator/releases), or build it with the commands below, and copy it to the device. Use **Decky settings → Developer → Install Plugin from ZIP File** and select the ZIP without extracting it.

   After that, Alternator updates itself: see [Updating Alternator](#updating-alternator).
4. Open **Quick Access → Decky → Alternator → Open Alternator**, or turn on **Alternator in the Steam menu** in Settings to open it from the Steam button menu. Create a profile under **Profiles**, add mods under **Discover**, then choose **Play modded** or **Play vanilla**.

Alternator is a new Decky plugin identity. Uninstall any existing Turbine plugin before installing it; old profiles and settings are not migrated.

Use left and right to move between actions in a row and up and down to change rows. Game and profile grids support both axes. The fullscreen view supports **A** to select, **B** to return and **LB/RB** to change tabs. Use Steam’s keyboard for text fields.

| Tab | What you can do |
| --- | --- |
| Games | Browse installed games, pin a game, select a profile, launch, review pending updates |
| Profiles | Create, rename, duplicate and delete profiles; enable, disable, update and remove mods; repair files; export an .r2z or get a profile code |
| Discover | Search both stores, filter by category or source, compare versions and install a release into the selected profile |
| Settings | Alternator in the Steam menu, automatic update checks and installs, import a profile code, .r2z file or Gale profile, remove unused downloads, review Valheim launch options |

### Managing mods

Installing from **Discover** first shows every mod and dependency that will be added or changed. Dependencies come from the same store when they exist there, and fall back to the other store otherwise. Choosing the newest release follows future updates; choosing an older one pins it.

Removing a mod also removes dependencies nothing else needs. Its config files stay unless you choose **Remove with configs**. Disabling a mod renames its files and works offline. Profile changes run in the background; progress shows on the Games and Profiles tabs and in Quick Access, and each can be cancelled.

Downloads are stored once in Alternator’s data folder (`~/.local/share/alternator`) and hard-linked into profiles, so duplicate profiles take little space. **Remove unused downloads** deletes archives no profile uses.

### Updates

Alternator checks every profile for updates as soon as it loads and every six hours after that. Profiles show how many updates are waiting, and the counts are remembered across restarts, so badges show straight away. **Review updates** on Alternator's Games page, in Quick Access, in a profile's mod list or on a profile shortcut lists each update with its current and new version; turn off any you want to skip, for example to match a server. **Changelog** beside a mod shows what changed since your installed version. The confirm button names what it will do, such as **Update Jotunn, then play**, and the line above it lists every mod that will change. Dependencies a selected update needs are updated too and listed as new dependencies when they weren't installed. Playing a profile with waiting updates, from Alternator, Quick Access or a Steam shortcut, opens the review first with **Update and play** and **Play without updating**. Turn on **Install updates automatically** to apply them in the background; Alternator skips a profile while its game runs. Configs are always kept across updates.

### Updating Alternator

Each time Alternator loads, it checks GitHub for a newer release and shows a notification when there is one. **Update Alternator** in Quick Access, or **Update to …** under **Settings → About Alternator**, hands the release to Decky's installer. Decky asks for confirmation, verifies the download's checksum, replaces Alternator and reloads it. Profiles, mods and settings are kept. **About Alternator** also shows the installed version, the release notes, links to the project and changelog, and where the logs are. Turn off **Check for Alternator updates** there to stop the check; installing a release by URL or ZIP still works.

### Importing and sharing

**Settings → Import** accepts a Thunderstore profile code (as created by r2modman, Gale or Alternator) or an .r2z file, and lists the game’s Gale profiles. Each import becomes a new profile with the same mod versions, enabled state and config files. Gale’s own data is only read. Mods missing from both stores are reported.

**Profiles → Share** writes `<profile>.r2z` to `~/Downloads` or uploads it for a profile code. r2modman doesn’t know Hexium, so Hexium mods are left out and listed.

### How launching works

Alternator copies BepInEx’s loader files from the profile into the game folder and asks Steam to start the game with Doorstop arguments pointing at the profile. Play vanilla passes arguments that disable Doorstop. For Proton games Alternator also sets Wine’s `winhttp` DLL override in the game’s prefix. Steam’s own Play button keeps its last launch options.

### Profile shortcuts on Steam

Select a profile and choose **☆ Favourite profile**. On the game’s Steam page, move right from **Play** through the starred profiles in the order you added them, then **Open Alternator**. When the Play bar is unavailable, look for the shortcuts beneath the game artwork. **Pin game** raises the game in Alternator’s own list.

A number on a profile shortcut, and on **Play modded** in Alternator, shows how many mods have updates. Playing opens the update review first: **Update and play** updates the selected mods, then starts the game when the update succeeds; **Play without updating** keeps the current versions, for example when a server needs them. Press **Y** on either button to review updates without playing. If the profile is still installing or updating, playing waits for that task to finish.

### Native Valheim setup

Native Linux Valheim loads BepInEx through `start_game_bepinex.sh`, which Steam has to run. Open Valheim’s Steam library page and go to **Alternator → Settings** to review the proposed `./start_game_bepinex.sh %command%` launch option. Alternator stores the previous value first, leaves custom commands alone, and offers **Restore original options** while the setting matches what it applied. Proton installs need no launch options.

### Troubleshooting

| Symptom | Check |
| --- | --- |
| “Start the game once without mods” | Proton creates the prefix on first launch. Start the game from Steam, quit, then play modded. |
| “BepInEx is not installed” | The profile has no BepInEx pack. Install the game’s BepInExPack from Discover, or use **Repair files**. |
| Mods don’t load on native Valheim | Apply the launch option under Settings. Check `BepInEx/LogOutput.log` in the game folder. |
| Install or update failed | The error appears in a toast and on the profile. A failed download never leaves the profile half-changed; use **Repair files** to finish an interrupted install. |
| Store unavailable | Use **Refresh** on Discover. The last successful catalogue for each source is retained independently. |
| Library shortcut absent | Open the Quick Access Menu. Steam’s private page layout changes between builds. |
| Steam menu entry absent | Steam’s menu layout changes between builds; the entry gives up after a minute. Use Quick Access instead. |

## Development

Use Node.js 22.12+ with npm and Python 3.11+. Python runtime dependencies are the standard library and Decky’s injected `decky` module.

```sh
npm ci
npm test
npm run package
```

The package command type-checks TypeScript, builds the Decky bundle and writes `out/Alternator.zip`. Run `npm run watch` for continuous frontend builds and `npm run format` to format TypeScript and project configuration. The Python and React tests use fixtures. They do not launch games, call the public stores or touch real profiles.

See [Development notes](DEVELOPMENT.md) for the RPC contract, the integration boundaries and the on-device checklist. Record user-visible changes under **Unreleased** in the [changelog](CHANGELOG.md).

Licensed under [Apache-2.0](LICENSE). See [NOTICE](NOTICE) for attributions. The mod engine is a Python port of [tempest](https://github.com/Kesomannen/tempest) and [loadsmith](https://github.com/Kesomannen/loadsmith) (Apache-2.0). Alternator is an independent plugin. Gale, Steam, Thunderstore and Hexium are separate projects.
