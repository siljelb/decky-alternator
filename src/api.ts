/** Typed Decky RPC boundary and the state shared across separate Steam React roots. */
import { callable, toaster } from "@decky/api";
import { useEffect, useState } from "react";
import {
  current,
  type Filters,
  type Job,
  type Mod,
  type Page,
  type Preview,
  type Status,
  type Update,
} from "./model";

type Started = Job;
/** The newest Alternator release on GitHub, compared with the installed version. */
export interface Release {
  current: string;
  latest: string;
  available: boolean;
  url: string;
  sha256: string;
  notes: string;
  page: string;
  checked: number;
}
export const rpc = {
  status: callable<[], Status>("status"),
  configure: callable<[string, string, unknown], Status>("configure"),
  launch: callable<[string, string | null], string>("launch"),
  artwork: callable<[string], string>("artwork"),
  browse: callable<[string, Filters & { refresh: boolean }], Page>("browse"),
  icon: callable<[string], string>("icon"),
  profile: callable<[string, string, string, string?], Status>("profile"),
  mods: callable<[string, string], Mod[]>("mods"),
  preview: callable<[string, string, string, string?, string?], Preview>(
    "preview",
  ),
  add: callable<[string, string, string, string?, string?], Started>("add"),
  remove: callable<[string, string, string, boolean], Started>("remove"),
  toggle: callable<[string, string, string, boolean], Started>("toggle"),
  upgrade: callable<[string, string, string[]?], Started>("upgrade"),
  repair: callable<[string, string], Started>("repair"),
  updates: callable<[string, string, boolean?], Update[]>("updates"),
  changelog: callable<[string, string, string, string], string>("changelog"),
  check_all: callable<[], Record<string, Record<string, number>>>("check_all"),
  alternator_release: callable<[boolean?], Release>("alternator_release"),
  cancel: callable<[number], Job>("cancel"),
  clean: callable<[], number>("clean"),
  import_profile: callable<[string, string, string?], Started>(
    "import_profile",
  ),
  import_gale: callable<[string, string, string?], Started>("import_gale"),
  export_profile: callable<
    [string, string, string?],
    { path: string; skipped: string[] }
  >("export_profile"),
  share_profile: callable<
    [string, string],
    { code: string; skipped: string[] }
  >("share_profile"),
};

interface Snapshot {
  data?: Status;
  target?: number;
  busy: boolean;
  /** A null profile means vanilla. An absent launch means no launch is pending. */
  launching?: { slug: string; profile: string | null };
  error?: string;
  release?: Release;
  releaseChecking?: boolean;
  releaseError?: string;
}
let state: Snapshot = { busy: false };
export const snapshot = () => state;
const listeners = new Set<() => void>();
function publish(change: Partial<Snapshot>) {
  state = { ...state, ...change };
  listeners.forEach((update) => update());
}
/** React subscribers in the QAM and fullscreen route share this single snapshot. */
export function useAlternator() {
  const [, redraw] = useState(0);
  useEffect(() => {
    const update = () => redraw((n) => n + 1);
    listeners.add(update);
    update();
    return () => {
      listeners.delete(update);
    };
  }, []);
  return state;
}
/** Follow the snapshot outside React. Returns the unsubscribe function. */
export function subscribe(update: () => void) {
  listeners.add(update);
  return () => {
    listeners.delete(update);
  };
}
export const targetGame = (target?: number) => publish({ target });
export function notify(body: string) {
  toaster.toast({ title: "Alternator", body });
}
const lastLine = (text: unknown) =>
  String(text ?? "")
    .trim()
    .split("\n")
    .pop()
    ?.trim() ?? "";
/** Decky 4.0 sends Python errors as `message` but reads `error`, leaving the
 * text only in the traceback's last line, e.g. "Exception: Not found." */
export function message(err: unknown) {
  if (!(err instanceof Error)) return lastLine(err) || "Request failed.";
  const traceback = (err as Error & { pythonTraceback?: string | null })
    .pythonTraceback;
  return (
    lastLine(err.message) ||
    lastLine(traceback).replace(/^Exception: /, "") ||
    "Request failed."
  );
}

/** Both views share a lock so one button press cannot dispatch duplicate calls. */
export async function run(task: () => Promise<void>) {
  if (state.busy) return;
  publish({ busy: true, error: undefined });
  try {
    await task();
  } catch (err) {
    const error = message(err);
    publish({ error });
    notify(error);
  } finally {
    publish({ busy: false });
  }
}
export const refresh = () =>
  run(async () => {
    const data = await rpc.status();
    publish({ data });
    follow(data);
  });
export async function save(action: string, slug: string, value: unknown) {
  const data = await rpc.configure(action, slug, value);
  publish({
    data,
    target: ["select", "game"].includes(action) ? undefined : state.target,
  });
}
export const change = (action: string, slug: string, value = "") =>
  run(() => save(action, slug, value));
/** Resolve the profile at click time so both entry points launch the displayed game. */
export function play(vanilla: boolean) {
  if (!state.data) return;
  const { game, profile } = current(state.data, state.target);
  if (!vanilla && !profile) return;
  return launch(game.slug, vanilla ? null : profile);
}

/** Library shortcuts pass their own game and exact name, even when another
 * game is selected in the QAM. An absent profile must never become vanilla. */
export function launch(slug: string, profile: string | null) {
  return run(async () => {
    // Display progress in the initiating control. A Decky success toast can
    // leave an opaque overlay during Gamescope's transition into the game.
    publish({ launching: { slug, profile } });
    try {
      await rpc.launch(slug, profile);
    } finally {
      publish({ launching: undefined });
    }
    publish({ data: await rpc.status() });
  });
}
/** Profile changes run as backend jobs. Poll the snapshot while any job or update check runs
 * and toast the outcome of jobs this session saw running. */
const watched = new Set<number>();
let polling = false;
async function poll() {
  if (polling) return;
  polling = true;
  try {
    for (;;) {
      await new Promise((resolve) => setTimeout(resolve, 700));
      let data: Status;
      try {
        data = await rpc.status();
      } catch {
        continue;
      }
      publish({ data });
      for (const job of data.jobs) {
        if (job.state === "running") watched.add(job.id);
        else if (watched.delete(job.id)) finished(job);
      }
      if (!data.jobs.some((j) => j.state === "running")) {
        watched.clear();
        if (!data.checking) return;
      }
    }
  } finally {
    polling = false;
  }
}
function finished(job: Job) {
  const then = queued.get(job.id);
  queued.delete(job.id);
  if (job.state === "failed") notify(job.label + " failed: " + job.error);
  else if (then && job.state === "done") then();
  else if (job.state === "done" && job.kind === "import") {
    const missing: string[] = job.result?.missing ?? [];
    notify(
      "Imported " +
        job.result?.profile +
        (missing.length ? ". Not found: " + missing.join(", ") : "."),
    );
  } else if (job.state === "done") notify(job.label + " · done");
}
/** Start a job and follow it. Validation errors surface immediately as toasts. */
export const start = (task: () => Promise<Job>) =>
  run(async () => {
    const job = await task();
    watched.add(job.id);
    publish({ data: await rpc.status() });
    poll();
  });
/** Resume polling after a refresh finds jobs started elsewhere, e.g. auto-updates. */
export function follow(data: Status) {
  data.jobs.forEach((j) => j.state === "running" && watched.add(j.id));
  if (data.checking || data.jobs.some((j) => j.state === "running")) poll();
}
/** Launches waiting for a job, by job id. A failed or cancelled job drops its launch. */
const queued = new Map<number, () => void>();
export const launchQueued = (slug: string, profile: string) =>
  [...queued.keys()].some((id) =>
    state.data?.jobs.some(
      (j) =>
        j.id === id &&
        j.slug === slug &&
        j.profile.toLowerCase() === profile.toLowerCase(),
    ),
  );
/** Play once the profile's running task finishes. */
export function launchAfter(job: Job) {
  watched.add(job.id);
  queued.set(job.id, () => launch(job.slug, job.profile));
  publish({});
  poll();
}
/** Update the given mods (all by default), then play if the update succeeds. */
export const updateAndLaunch = (
  slug: string,
  profile: string,
  ids?: string[],
) =>
  run(async () => {
    const job = await rpc.upgrade(slug, profile, ids);
    publish({ data: await rpc.status() });
    launchAfter(job);
  });
export const profileAction = (
  action: "create" | "rename" | "clone" | "delete",
  slug: string,
  name: string,
  newName?: string,
) =>
  run(async () =>
    publish({ data: await rpc.profile(action, slug, name, newName) }),
  );

/** Ignore stale results when a new game, icon or profile supersedes this key. */
export function useResource<T>(key: string, read: () => Promise<T>) {
  const [result, set] = useState<{ key: string; value?: T; error?: string }>();
  useEffect(() => {
    let alive = true;
    read()
      .then((value) => {
        if (alive) set({ key, value });
      })
      .catch((e) => {
        if (alive) set({ key, error: message(e) });
      });
    return () => {
      alive = false;
    };
  }, [key]);
  return result?.key === key ? result : { value: undefined, error: undefined };
}

let announced = "";
/** Looks for a newer Alternator on GitHub. `announce` toasts each new version once per session. */
export async function checkAlternator(force = false, announce = false) {
  if (state.releaseChecking) return;
  publish({ releaseChecking: true, releaseError: undefined });
  try {
    const release = await rpc.alternator_release(force);
    publish({ release });
    if (announce && release.available && announced !== release.latest) {
      announced = release.latest;
      notify(
        `Alternator ${release.latest} is available. Update it from Quick Access or Alternator's Settings.`,
      );
    }
  } catch (err) {
    publish({ releaseError: message(err) });
  } finally {
    publish({ releaseChecking: false });
  }
}

/** Decky's PluginInstallType.UPDATE. */
const UPDATE = 2;
/** Hands the release to Decky's installer, the same route as its plugin store. Decky
 * asks before installing, checks the hash, replaces the files and reloads Alternator. */
export async function installAlternator(release: Release) {
  const backend = (window as any).DeckyBackend;
  if (typeof backend?.call !== "function") {
    notify(
      `Install ${release.url} from Decky settings → Developer → Install Plugin from URL.`,
    );
    return;
  }
  try {
    await backend.call(
      "utilities/install_plugin",
      release.url,
      "Alternator",
      release.latest,
      release.sha256,
      UPDATE,
    );
  } catch (err) {
    notify(message(err));
  }
}
