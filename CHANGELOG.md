# Changelog

All notable changes to Turbine are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.5.0] - 2026-12-22

First release.

### Added

- Built-in mod manager for Thunderstore and Hexium. It installs, removes, enables, disables and updates mods for several games, with several profiles per game. The engine is a Python port of [tempest](https://github.com/Kesomannen/tempest) and [loadsmith](https://github.com/Kesomannen/loadsmith).
- Dependencies come from the same store as the mod when they exist there, and fall back to the other store otherwise.
- **Discover** tab: search both stores, filter by category or source, compare versions and preview every change before installing. Choosing an older release pins it.
- Profiles: create, rename, duplicate, delete and repair. Mod configs are kept across updates.
- Import r2modman `.r2z` files, Thunderstore profile codes and Gale profiles, keeping the exported mod versions. A Gale profile's import button disappears once it has been imported.
- Export a profile as an `.r2z` file or share it as a Thunderstore profile code.
- Automatic update checks when Turbine loads and every six hours after that, with counts remembered across restarts and optional automatic installs that skip a running game.
- **Review updates** dialog wherever several mods can be updated: Turbine's Games page, a profile's mod list, Quick Access and the profile shortcuts on a game's Steam page. Each update can be skipped, and **Changelog** shows what changed since the installed version.
- Playing a profile with waiting updates offers **Update and play** or **Play without updating**. Playing a profile that is still installing or updating waits for that task to finish.
- Update-count badges on profile shortcuts and **Play modded**, and per-game counts in Turbine's game list.
- **Y** on a profile shortcut or **Play modded** opens the update review without playing.
- Optional **Turbine in the Steam menu** entry, sharing Steamcord's menu integration.
- Backend errors are written to Turbine's Decky log.

[Unreleased]: https://github.com/siljelb/decky-turbine/compare/v0.5.0...HEAD
[0.5.0]: https://github.com/siljelb/decky-turbine/releases/tag/v0.5.0
