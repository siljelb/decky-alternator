/** Profile management and the installed mod list. Every change runs as a backend job. */
import { useState } from "react";
import {
  ConfirmModal,
  DialogButton,
  Focusable,
  showModal,
  TextField,
} from "@decky/ui";
import {
  change,
  notify,
  profileAction,
  rpc,
  run,
  start,
  useResource,
  useAlternator,
} from "./api";
import {
  busyProfile,
  describe,
  jobFor,
  updateCount,
  type Game,
  type Mod,
  type Status,
} from "./model";
import { reviewUpdates } from "./updates";

/** A favourite is a named launch shortcut, independent of Alternator’s game sort order. */
export function Favourite({ game, profile }: { game: Game; profile: string }) {
  const { data, busy } = useAlternator();
  const saved = data?.prefs.profileFavourites?.[game.slug]?.includes(profile);
  return (
    <DialogButton
      disabled={busy || !profile}
      onOKActionDescription={
        saved ? "Remove Steam shortcut" : "Add Steam shortcut"
      }
      onClick={() => change("profileFavourite", game.slug, profile)}
    >
      {saved ? "★ Unfavourite profile" : "☆ Favourite profile"}
    </DialogButton>
  );
}

/** Show the running or last job of this profile, with a cancel action while it runs. */
export function JobLine({
  data,
  game,
  profile,
}: {
  data: Status;
  game: Game;
  profile: string;
}) {
  const job = profile ? jobFor(data, game.slug, profile) : undefined;
  if (!job) return null;
  return (
    <Focusable className="tu-row" flow-children="row">
      <span className={"tu-grow" + (job.state === "failed" ? " tu-error" : "")}>
        {describe(job)}
      </span>
      {job.state === "running" && (
        <DialogButton
          onClick={() => run(async () => void (await rpc.cancel(job.id)))}
        >
          Cancel
        </DialogButton>
      )}
    </Focusable>
  );
}

function confirmDelete(game: Game, profile: string) {
  showModal(
    <ConfirmModal
      strTitle={"Delete " + profile + "?"}
      strDescription="Its mods and config files are removed. Downloads shared with other profiles stay."
      strOKButtonText="Delete"
      onOK={() => profileAction("delete", game.slug, profile)}
    />,
  );
}

function confirmRemove(game: Game, profile: string, mod: Mod) {
  showModal(
    <ConfirmModal
      strTitle={"Remove " + mod.name + "?"}
      strDescription="Dependencies no other mod needs are removed too. Config files are kept unless you remove them as well."
      strOKButtonText="Remove"
      strMiddleButtonText="Remove with configs"
      onOK={() => start(() => rpc.remove(game.slug, profile, mod.id, false))}
      onMiddleButton={() =>
        start(() => rpc.remove(game.slug, profile, mod.id, true))
      }
    />,
  );
}

/** One row per locked package. Dependencies can't be removed or updated on their own. */
function Mods({ game, profile }: { game: Game; profile: string }) {
  const { data, busy } = useAlternator();
  const job = data && jobFor(data, game.slug, profile);
  // Reload after every job on this profile finishes.
  const version = job ? job.id + job.state : "";
  const key = game.slug + "/" + profile + "/" + version;
  const { value: mods, error } = useResource(key, () =>
    rpc.mods(game.slug, profile),
  );
  const [updates, setUpdates] = useState<Record<string, string>>();
  const working = busy || (!!data && busyProfile(data, game.slug, profile));
  const count = data ? updateCount(data, game.slug, profile) : 0;
  const check = () =>
    run(async () => {
      const found = await rpc.updates(game.slug, profile, true);
      setUpdates(Object.fromEntries(found.map((u) => [u.id, u.latest])));
      if (!found.length) notify(profile + " is up to date.");
    });
  if (error) return <p className="tu-error">{error}</p>;
  if (!mods) return <p>Reading mods…</p>;
  const explicit = mods.filter((m) => m.explicit);
  return (
    <div className="tu-box">
      <Focusable className="tu-row" flow-children="row">
        <h3 className="tu-grow">
          {explicit.length} mods · {mods.length - explicit.length} dependencies
        </h3>
        <DialogButton disabled={working} onClick={check}>
          Check for updates
        </DialogButton>
        <DialogButton
          disabled={working || (!count && !Object.keys(updates ?? {}).length)}
          onClick={() => reviewUpdates(game.slug, profile)}
        >
          {"Review updates" +
            (count || updates
              ? " (" + (Object.keys(updates ?? {}).length || count) + ")"
              : "")}
        </DialogButton>
      </Focusable>
      {!mods.length && (
        <p>
          No mods yet. Use Discover to install some, or import a profile in
          Settings.
        </p>
      )}
      {mods.map((mod) => (
        <Focusable key={mod.id} className="tu-row tu-mod" flow-children="row">
          <span className="tu-grow">
            <b style={mod.enabled ? {} : { opacity: 0.5 }}>{mod.name}</b>
            <small>
              {" "}
              {mod.owner} · {mod.version} · {mod.source}
              {!mod.explicit && " · needed by " + mod.dependants.join(", ")}
              {!mod.installed && " · not installed yet"}
              {updates?.[mod.id] && " · update " + updates[mod.id]}
            </small>
          </span>
          {updates?.[mod.id] && mod.explicit && (
            <DialogButton
              disabled={working}
              onClick={() =>
                start(() => rpc.upgrade(game.slug, profile, [mod.id]))
              }
            >
              Update
            </DialogButton>
          )}
          <DialogButton
            disabled={working}
            onClick={() =>
              start(() => rpc.toggle(game.slug, profile, mod.id, !mod.enabled))
            }
          >
            {mod.enabled ? "Disable" : "Enable"}
          </DialogButton>
          {mod.explicit && (
            <DialogButton
              disabled={working}
              onClick={() => confirmRemove(game, profile, mod)}
            >
              Remove
            </DialogButton>
          )}
        </Focusable>
      ))}
    </div>
  );
}

/** Export writes an .r2z for r2modman or Gale; Share uploads it for a Thunderstore code. */
function Sharing({ game, profile }: { game: Game; profile: string }) {
  const { busy } = useAlternator();
  const [code, setCode] = useState("");
  const skipped = (list: string[]) =>
    list.length ? " Hexium mods left out: " + list.join(", ") + "." : "";
  return (
    <div className="tu-box">
      <h3>Share {profile}</h3>
      <Focusable className="tu-row" flow-children="row">
        <DialogButton
          disabled={busy}
          onClick={() =>
            run(async () => {
              const result = await rpc.export_profile(game.slug, profile);
              notify("Saved " + result.path + "." + skipped(result.skipped));
            })
          }
        >
          Export .r2z file
        </DialogButton>
        <DialogButton
          disabled={busy}
          onClick={() =>
            run(async () => {
              const result = await rpc.share_profile(game.slug, profile);
              setCode(result.code);
              notify(
                "Profile code " + result.code + "." + skipped(result.skipped),
              );
            })
          }
        >
          Get profile code
        </DialogButton>
      </Focusable>
      {code && <code>{code}</code>}
      <small>
        Codes and exports contain mod versions and config files. r2modman and
        Gale can import both.
      </small>
    </div>
  );
}

/** Create, rename, duplicate and delete real profiles in Alternator's data folder. */
export function Profiles({
  game,
  profile,
  data,
}: {
  game: Game;
  profile: string;
  data: Status;
}) {
  const [name, edit] = useState("");
  const { busy } = useAlternator();
  const favourites = data.prefs.profileFavourites?.[game.slug] ?? [];
  const working = busy || (!!profile && busyProfile(data, game.slug, profile));
  const typed = name.trim();
  return (
    <div className="tu-stack">
      <div className="tu-box">
        <h3>{game.name} profiles</h3>
        <Focusable className="tu-grid" flow-children="grid">
          {game.profiles.map((p) => (
            <DialogButton
              key={p}
              className={profile === p ? "tu-active" : ""}
              onClick={() => change("select", game.slug, p)}
            >
              {profile === p ? "✓ " : ""}
              {favourites.includes(p) ? "★ " : ""}
              {p}
              {updateCount(data, game.slug, p)
                ? " · " + updateCount(data, game.slug, p) + " updates"
                : ""}
            </DialogButton>
          ))}
        </Focusable>
        {!game.profiles.length && (
          <p>
            No profiles yet. Create one below, or import one from Gale, r2modman
            or a profile code in Settings.
          </p>
        )}
        <Focusable className="tu-row" flow-children="row">
          <div className="tu-grow">
            <TextField
              value={name}
              placeholder="Profile name"
              onChange={(e) => edit(e.target.value)}
            />
          </div>
          <DialogButton
            disabled={busy || !typed}
            onClick={() => profileAction("create", game.slug, typed)}
          >
            Create
          </DialogButton>
          <DialogButton
            disabled={working || !typed || !profile}
            onClick={() => profileAction("rename", game.slug, profile, typed)}
          >
            Rename
          </DialogButton>
          <DialogButton
            disabled={working || !typed || !profile}
            onClick={() => profileAction("clone", game.slug, profile, typed)}
          >
            Duplicate
          </DialogButton>
        </Focusable>
        {profile && (
          <Focusable className="tu-row" flow-children="row">
            <Favourite game={game} profile={profile} />
            <DialogButton
              disabled={working}
              onClick={() => start(() => rpc.repair(game.slug, profile))}
            >
              Repair files
            </DialogButton>
            <DialogButton
              disabled={working}
              onClick={() => confirmDelete(game, profile)}
            >
              Delete profile
            </DialogButton>
          </Focusable>
        )}
        <small>
          Favourite a profile to launch it directly beside Play on this game’s
          Steam page. Rename and Duplicate use the name typed above.
        </small>
        {favourites
          .filter((p) => !game.profiles.includes(p))
          .map((p) => (
            <DialogButton
              key={p}
              onClick={() => change("profileFavourite", game.slug, p)}
            >
              Remove missing shortcut · {p}
            </DialogButton>
          ))}
        <JobLine data={data} game={game} profile={profile} />
      </div>
      {profile && <Mods key={profile} game={game} profile={profile} />}
      {profile && <Sharing game={game} profile={profile} />}
    </div>
  );
}
