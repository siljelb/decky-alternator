/** Serializable RPC types and deterministic selection rules used by both views. */
export interface Game {
  slug: string;
  appid: number;
  name: string;
  installed: boolean;
  /** Runs through Proton, so launches set a Wine DLL override. */
  proton: boolean;
  /** Native Linux build, which needs the BepInEx wrapper in Steam's launch options. */
  nativeLoader: boolean;
  profiles: string[];
  stores: string[];
  /** Gale profile folders that can be imported. */
  galeProfiles: string[];
}
export interface Progress {
  step: string;
  done: number;
  total: number;
  current: string;
  bytes: number;
}
export interface Job {
  id: number;
  kind: string;
  slug: string;
  profile: string;
  label: string;
  state: "running" | "done" | "failed" | "cancelled";
  error: string;
  result: any;
  progress: Progress;
}
export interface Mod {
  id: string;
  owner: string;
  name: string;
  version: string;
  source: string;
  /** Requested by the user rather than pulled in as a dependency. */
  explicit: boolean;
  requested: string;
  enabled: boolean;
  installed: boolean;
  dependants: string[];
}
export interface Update {
  id: string;
  current: string | null;
  latest: string;
  source: string;
  transitive: boolean;
}
export interface Preview {
  added: { id: string; version: string; source: string; transitive: boolean }[];
  removed: { id: string; version: string; source: string }[];
  changed: { id: string; version: string; current: string; source: string }[];
}
export interface Status {
  data: string;
  home: string;
  games: Game[];
  jobs: Job[];
  /** Update counts from the background checker, by game and profile. */
  updates: Record<string, Record<string, number>>;
  checked: number;
  /** An update check is running; counts change when it ends. */
  checking?: boolean;
  /** Alternator's own version, from package.json. */
  version?: string;
  prefs: {
    game?: string;
    selected?: Record<string, string>;
    /** Existing 0.4 game sorting preference, shown as Pin game. */
    favourites?: string[];
    /** Launch shortcuts in insertion order, keyed by game slug. */
    profileFavourites?: Record<string, string[]>;
    recent?: string[];
    backup?: { before: string; after: string } | null;
    /** Gale data folder used for profile import. */
    root?: string;
    autoUpdate?: boolean;
    autoUpgrade?: boolean;
    steamMenu?: boolean;
    /** Check GitHub for newer Alternator releases when Alternator loads. */
    selfUpdate?: boolean;
  };
}
export interface Variant {
  source: string;
  owner: string;
  name: string;
  icon: string;
  downloads: number;
  updated: string;
  categories: string[];
  description: string;
  releases: { version: string; dependencies: string[] }[];
}
export interface Entry {
  id: string;
  variants: Variant[];
}
export interface Page {
  count: number;
  warnings: string[];
  items: Entry[];
  categories: string[];
}
export interface Filters {
  source: string;
  category: string;
  text: string;
  sort: string;
  page: number;
}
export const tabs = ["Games", "Profiles", "Discover", "Settings"] as const;
export type Tab = (typeof tabs)[number];

export function library(status: Status) {
  const { favourites = [], recent = [] } = status.prefs;
  const rank = (g: Game) =>
    (g.installed ? 0 : 100) +
    (favourites.includes(g.slug) ? 0 : 30) +
    (recent.includes(g.slug)
      ? recent.indexOf(g.slug)
      : g.profiles.length
        ? 11
        : 12);
  return [...status.games].sort(
    (a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name),
  );
}

/** Keep missing selections explicit. Never silently launch a different mod list. */
export function current(status: Status, target?: number) {
  const games = library(status);
  const game =
    games.find((g) => g.appid === target) ??
    games.find((g) => g.slug === status.prefs.game) ??
    games[0];
  const selected = status.prefs.selected?.[game.slug];
  const missing = !!selected && !game.profiles.includes(selected);
  const profile = missing ? "" : selected || game.profiles[0] || "";
  return { game, profile, missing, games };
}

/** The newest job touching a profile, preferring one that is still running. */
export function jobFor(status: Status, slug: string, profile: string) {
  const mine = status.jobs.filter(
    (j) => j.slug === slug && j.profile.toLowerCase() === profile.toLowerCase(),
  );
  return mine.find((j) => j.state === "running") ?? mine[mine.length - 1];
}
export const busyProfile = (status: Status, slug: string, profile: string) =>
  jobFor(status, slug, profile)?.state === "running";
export const updateCount = (status: Status, slug: string, profile: string) =>
  status.updates?.[slug]?.[profile] ?? 0;
/** Updates waiting across every profile of a game. */
export const gameUpdateCount = (status: Status, slug: string) =>
  Object.values(status.updates?.[slug] ?? {}).reduce((a, b) => a + b, 0);

export function describe(job: Job) {
  const { step, done, total, bytes } = job.progress;
  if (job.state === "failed") return job.label + " failed: " + job.error;
  if (job.state === "cancelled") return job.label + " cancelled";
  if (job.state === "done") return job.label + " · done";
  const size = bytes ? " · " + (bytes / 1048576).toFixed(1) + " MB" : "";
  return (
    job.label +
    (step ? " · " + step + (total ? " " + done + "/" + total : "") : "…") +
    size
  );
}

export const wrapper = "./start_game_bepinex.sh %command%";
/** Only replace empty options or restore our own exact value. Custom commands are user-owned. */
export function proposedOptions(
  current: string | undefined,
  backup: Status["prefs"]["backup"],
) {
  if (current === undefined) return null;
  if (backup)
    return current === backup.after
      ? { value: backup.before, restore: true }
      : null;
  if (current.trim() && current.trim() !== "%command%") return null;
  return { value: wrapper, restore: false };
}
