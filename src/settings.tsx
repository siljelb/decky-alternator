/** Updates, storage, profile import and reversible, opt-in Steam settings. */
import { useState } from "react";
import {
  Focusable,
  ConfirmModal,
  DialogButton,
  showModal,
  TextField,
  ToggleField,
} from "@decky/ui";
import { FileSelectionType, openFilePicker } from "@decky/api";
import {
  change,
  notify,
  refresh,
  rpc,
  run,
  save,
  start,
  useAlternator,
} from "./api";
import { proposedOptions, wrapper, type Game, type Status } from "./model";
import { About } from "./about";

function launchOptions(id: number): string | undefined {
  return (window as any).appDetailsStore?.GetAppDetails?.(id)?.strLaunchOptions;
}

/** Preview changes, persist the old value first, then wait for Steam to confirm its write. */
function Setup({ game, data }: { game: Game; data: Status }) {
  const current = launchOptions(game.appid);
  const proposal = proposedOptions(current, data.prefs.backup);
  const setOptions = (window as any).SteamClient?.Apps?.SetAppLaunchOptions;
  const supported = game.nativeLoader && typeof setOptions === "function";
  const confirm = () => {
    if (!proposal || current === undefined) return;
    showModal(
      <ConfirmModal
        strTitle="Change Valheim launch options?"
        strOKButtonText="Apply"
        onOK={() =>
          run(async () => {
            if (launchOptions(game.appid) !== current)
              throw Error("Steam settings changed. Refresh first.");
            if (!proposal.restore)
              await save("backup", game.slug, {
                before: current,
                after: proposal.value,
              });
            await (window as any).SteamClient.Apps.SetAppLaunchOptions(
              game.appid,
              proposal.value,
            );
            for (let i = 0; i < 10; i++) {
              await new Promise((resolve) => setTimeout(resolve, 200));
              if (launchOptions(game.appid) === proposal.value) {
                if (proposal.restore) await save("backup", game.slug, null);
                notify("Steam launch options verified.");
                return;
              }
            }
            throw Error(
              "Steam did not confirm the change. Check Valheim properties before retrying.",
            );
          })
        }
      >
        <p>Current · {current || "(empty)"}</p>
        <p>New · {proposal.value || "(empty)"}</p>
        {!proposal.restore && (
          <p>
            This also changes ordinary Steam launches. Use Play vanilla in
            Alternator to explicitly disable Doorstop.
          </p>
        )}
      </ConfirmModal>,
    );
  };
  return (
    <div className="tu-box">
      <h3>Native Valheim · Steam launch options</h3>
      <p>
        Native Linux Valheim starts BepInEx through a wrapper script. Alternator
        copies it into the game folder when you play modded; Steam must run it.
      </p>
      <code>
        {current === undefined
          ? "Open Valheim’s library page to load Steam settings."
          : current || "(empty)"}
      </code>
      {proposal && (supported || proposal.restore) && setOptions ? (
        <DialogButton onClick={confirm}>
          {proposal.restore
            ? "Restore original options"
            : "Review launch setup"}
        </DialogButton>
      ) : (
        <p>
          {!game.nativeLoader
            ? "Valheim runs through Proton here, so no launch options are needed."
            : current === wrapper
              ? "BepInEx launch options are present."
              : "Custom or unavailable Steam options are left untouched. For native BepInEx, review " +
                wrapper +
                " in Steam properties."}
        </p>
      )}
      {data.prefs.backup && (
        <small>
          Original options · {data.prefs.backup.before || "(empty)"}
        </small>
      )}
      {data.prefs.backup && current === data.prefs.backup.before && (
        <DialogButton onClick={() => change("backup", game.slug, "")}>
          Clear unused backup
        </DialogButton>
      )}
    </div>
  );
}

function when(seconds: number) {
  return seconds ? new Date(seconds * 1000).toLocaleString() : "never";
}

/** File pickers return host paths. The backend validates archives before importing. */
export function Settings({ game, data }: { game: Game; data: Status }) {
  const { busy } = useAlternator();
  const [code, setCode] = useState("");
  const pick = async (folder: boolean) => {
    let path;
    try {
      path = (
        await openFilePicker(
          folder ? FileSelectionType.FOLDER : FileSelectionType.FILE,
          data.home,
          !folder,
          true,
          undefined,
          folder ? undefined : ["r2z"],
          true,
        )
      ).path;
    } catch {
      return;
    }
    if (!path) return;
    if (folder) change("root", game.slug, path);
    else start(() => rpc.import_profile(game.slug, path));
  };
  const autoUpdate = data.prefs.autoUpdate ?? true;
  return (
    <div className="tu-stack">
      <div className="tu-box">
        <h3>Steam</h3>
        <ToggleField
          label="Alternator in the Steam menu"
          description="Adds Alternator to the menu opened with the Steam button. Quick Access stays available either way."
          checked={!!data.prefs.steamMenu}
          disabled={busy}
          onChange={(on) => change("steamMenu", game.slug, on as any)}
        />
      </div>
      <div className="tu-box">
        <h3>Updates</h3>
        <ToggleField
          label="Check for mod updates"
          description="When Steam starts and every few hours after. Profiles show how many updates are waiting."
          checked={autoUpdate}
          disabled={busy}
          onChange={(on) => change("autoUpdate", game.slug, on as any)}
        />
        <ToggleField
          label="Install updates automatically"
          description="Skipped while the game is running. Mod configs are kept."
          checked={!!data.prefs.autoUpgrade}
          disabled={busy || !autoUpdate}
          onChange={(on) => change("autoUpgrade", game.slug, on as any)}
        />
        <Focusable className="tu-row" flow-children="row">
          <DialogButton
            disabled={busy || !!data.checking}
            onClick={() =>
              run(async () => {
                await rpc.check_all();
                await refresh();
              })
            }
          >
            Check all profiles now
          </DialogButton>
        </Focusable>
        <small>
          {data.checking
            ? "Checking for updates…"
            : `Last checked · ${when(data.checked)}`}
        </small>
      </div>
      <div className="tu-box">
        <h3>Import a profile into {game.name}</h3>
        <TextField
          placeholder="Paste a profile code"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          bShowClearAction
        />
        <Focusable className="tu-row" flow-children="row">
          <DialogButton
            disabled={busy || !code.trim()}
            onClick={() =>
              start(() => rpc.import_profile(game.slug, code.trim()))
            }
          >
            Import code
          </DialogButton>
          <DialogButton disabled={busy} onClick={() => pick(false)}>
            Choose .r2z file
          </DialogButton>
        </Focusable>
        <p>
          Codes and .r2z files from r2modman, Gale or Alternator become a new
          profile with the same mod versions and configs.
        </p>
        <h3>Gale profiles</h3>
        {game.galeProfiles.length ? (
          <Focusable className="tu-grid" flow-children="grid">
            {game.galeProfiles.map((name) => (
              <DialogButton
                key={name}
                disabled={busy}
                onClick={() => start(() => rpc.import_gale(game.slug, name))}
              >
                Import {name}
              </DialogButton>
            ))}
          </Focusable>
        ) : (
          <p>No Gale profiles found for {game.name}.</p>
        )}
        <code>{data.prefs.root || "Gale’s default data folder"}</code>
        <Focusable className="tu-row" flow-children="row">
          <DialogButton onClick={() => pick(true)}>
            Choose Gale folder
          </DialogButton>
          <DialogButton onClick={() => change("root", game.slug)}>
            Use default
          </DialogButton>
        </Focusable>
        <small>
          Gale’s profiles are copied. Gale itself is left unchanged.
        </small>
      </div>
      <div className="tu-box">
        <h3>Storage</h3>
        <p>Profiles share one download store at {data.data}.</p>
        <DialogButton
          disabled={busy}
          onClick={() =>
            run(async () => {
              const removed = await rpc.clean();
              notify(
                removed
                  ? "Removed " + removed + " unused downloads."
                  : "No unused downloads.",
              );
            })
          }
        >
          Remove unused downloads
        </DialogButton>
      </div>
      {game.slug === "valheim" && <Setup game={game} data={data} />}
      <About data={data} />
    </div>
  );
}
