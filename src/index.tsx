/** Decky entry point. All three entry surfaces use the same game and profile selection. */
import { useEffect, useState } from "react";
import { definePlugin, routerHook, useQuickAccessVisible } from "@decky/api";
import {
  ButtonItem,
  DialogButton,
  DropdownItem,
  Focusable,
  GamepadButton,
  Navigation,
  PanelSection,
  PanelSectionRow,
  Router,
  staticClasses,
} from "@decky/ui";
import {
  change,
  checkAlternator,
  installAlternator,
  launchQueued,
  play,
  refresh,
  rpc,
  snapshot,
  subscribe,
  targetGame,
  useResource,
  useAlternator,
} from "./api";
import {
  busyProfile,
  current,
  describe,
  gameUpdateCount,
  jobFor,
  tabs,
  updateCount,
  type Game,
  type Status,
  type Tab,
} from "./model";
import { Settings } from "./settings";
import { Discover, Picker } from "./discover";
import { Favourite, JobLine, Profiles } from "./profiles";
import { playProfile, reviewUpdates, UpdateBadge } from "./updates";
import { style } from "./style";

import { libraryHook } from "./library";
import { registerSteamMenu } from "./steamMenu";

const path = "/alternator";
function open() {
  Navigation.CloseSideMenus();
  Navigation.Navigate(path);
}
/** Use a vector impeller at both the panel and header sizes. */
function Icon() {
  return (
    <svg
      viewBox="0 0 48 48"
      fill="currentColor"
      width="1em"
      height="1em"
      aria-hidden="true"
    >
      <circle cx="24" cy="24" r="4" />
      {Array.from({ length: 8 }, (_, i) => (
        <path
          key={i}
          transform={"rotate(" + i * 45 + " 24 24)"}
          d="M21 18 Q12 11 17 3 Q23 0 30 3 Q20 8 25 17 Z"
        />
      ))}
    </svg>
  );
}

/** Match the Steam details page first and fall back to the running or last chosen game. */
function Quick() {
  const { data, target, busy, error, launching, release } = useAlternator();
  const visible = useQuickAccessVisible();
  useEffect(() => {
    if (!visible) return;
    const app = location.pathname.match(/library\/app\/(\d+)/)?.[1];
    const id = app ? Number(app) : Router.MainRunningAppID;
    if (id) targetGame(id);
    refresh();
  }, [visible]);
  if (!data)
    return (
      <PanelSection title={error || "Loading…"}>
        <PanelSectionRow>
          <ButtonItem onClick={refresh}>Refresh</ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    );
  const { game, profile, games } = current(data, target);
  const blocked = busy || !game.installed;
  const job = profile ? jobFor(data, game.slug, profile) : undefined;
  const updates = profile ? updateCount(data, game.slug, profile) : 0;
  return (
    <PanelSection title="Alternator">
      <PanelSectionRow>
        <DropdownItem
          label="Game"
          layout="below"
          disabled={busy}
          selectedOption={game.slug}
          rgOptions={games.map((g) => ({ data: g.slug, label: g.name }))}
          onChange={({ data: slug }) => change("game", slug)}
        />
      </PanelSectionRow>
      {!!game.profiles.length && (
        <PanelSectionRow>
          <DropdownItem
            label="Profile"
            layout="below"
            disabled={busy}
            selectedOption={profile}
            strDefaultLabel="Select a profile"
            rgOptions={game.profiles.map((p) => ({ data: p, label: p }))}
            onChange={(p) => change("select", game.slug, p.data)}
          />
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <ButtonItem
          layout="below"
          disabled={
            blocked || !profile || busyProfile(data, game.slug, profile)
          }
          onClick={() => playProfile(game.slug, profile)}
        >
          {launching?.slug === game.slug && launching.profile === profile
            ? "Launching…"
            : "▶ Play modded"}
        </ButtonItem>
      </PanelSectionRow>
      <PanelSectionRow>
        <ButtonItem
          layout="below"
          disabled={blocked}
          onClick={() => play(true)}
        >
          {launching?.slug === game.slug && launching.profile === null
            ? "Launching…"
            : "Play vanilla"}
        </ButtonItem>
      </PanelSectionRow>
      {!!updates && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={busy || busyProfile(data, game.slug, profile)}
            onClick={() => reviewUpdates(game.slug, profile)}
          >
            {"Review " + updates + (updates === 1 ? " update" : " updates")}
          </ButtonItem>
        </PanelSectionRow>
      )}
      {job?.state === "running" && (
        <PanelSectionRow>{describe(job)}</PanelSectionRow>
      )}
      {release?.available && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            description="Decky asks before installing. Profiles and settings are kept."
            onClick={() => installAlternator(release)}
          >
            Update Alternator to {release.latest}
          </ButtonItem>
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <ButtonItem layout="below" onClick={open}>
          Open Alternator
        </ButtonItem>
      </PanelSectionRow>
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={busy} onClick={refresh}>
          Refresh profiles
        </ButtonItem>
      </PanelSectionRow>
      {(error || !game.installed || !profile) && (
        <PanelSectionRow>
          {error ||
            (!game.installed
              ? "Game unavailable in Steam."
              : "Select a profile or open Alternator to add one.")}
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}

/** Read Steam artwork lazily so the library snapshot stays small. */
function Home({
  game,
  games,
  data,
  profile,
  missing,
  go,
}: {
  game: Game;
  games: Game[];
  data: Status;
  profile: string;
  missing: boolean;
  go: (tab: Tab) => void;
}) {
  const { value: hero } = useResource(game.slug, () => rpc.artwork(game.slug));
  const { busy, launching } = useAlternator();
  const disabled = busy || !game.installed;
  const starred = (g: Game) => data.prefs.favourites?.includes(g.slug);
  const updates = profile ? updateCount(data, game.slug, profile) : 0;
  const running = !!profile && busyProfile(data, game.slug, profile);
  const label = (p: string) => {
    const count = updateCount(data, game.slug, p);
    return count ? `${p} · ${count} ${count === 1 ? "update" : "updates"}` : p;
  };
  return (
    <>
      <div
        className="tu-hero"
        style={hero ? { backgroundImage: "url(" + hero + ")" } : {}}
      >
        <div className="tu-shade">
          <div className="tu-meta">
            {game.installed ? "Steam library" : "Not installed"} ·{" "}
            {game.profiles.length} profiles
          </div>
          <h1>{game.name}</h1>
          <div className="tu-select">
            {game.profiles.length ? (
              <Picker
                label="Select profile"
                items={game.profiles}
                format={label}
                value={profile}
                onChange={(p) => change("select", game.slug, p)}
              />
            ) : (
              <DialogButton onClick={() => go("Profiles")}>
                Create a profile
              </DialogButton>
            )}
          </div>
          {missing && (
            <small>Saved profile missing. Pick another profile.</small>
          )}
          <Focusable className="tu-row" flow-children="row">
            <DialogButton
              preferredFocus
              className="tu-primary"
              disabled={disabled || !profile}
              onClick={() => playProfile(game.slug, profile)}
              onSecondaryActionDescription={
                updates && !running ? "Review updates" : undefined
              }
              onSecondaryButton={
                updates && !running
                  ? () => reviewUpdates(game.slug, profile)
                  : undefined
              }
            >
              <span
                style={{ display: "inline-flex", alignItems: "center", gap: 8 }}
              >
                {launching?.slug === game.slug && launching.profile === profile
                  ? "Launching…"
                  : running
                    ? launchQueued(game.slug, profile)
                      ? "Updating, then playing…"
                      : "▶　 Play when ready"
                    : "▶　 Play modded"}
                {!running && <UpdateBadge count={updates} />}
              </span>
            </DialogButton>
            <DialogButton disabled={disabled} onClick={() => play(true)}>
              {launching?.slug === game.slug && launching.profile === null
                ? "Launching…"
                : "Play vanilla"}
            </DialogButton>
            {!!updates && (
              <DialogButton
                disabled={busy || running}
                onClick={() => reviewUpdates(game.slug, profile)}
              >
                {"Review updates (" + updates + ")"}
              </DialogButton>
            )}
            <Favourite game={game} profile={profile} />
          </Focusable>
          <JobLine data={data} game={game} profile={profile} />
        </div>
      </div>
      <Focusable className="tu-row" flow-children="row">
        <h3 className="tu-grow">Your games</h3>
        <DialogButton
          disabled={busy}
          onClick={() => change("favourite", game.slug)}
        >
          {starred(game) ? "Unpin game" : "Pin game"}
        </DialogButton>
        <DialogButton disabled={busy} onClick={refresh}>
          Refresh
        </DialogButton>
      </Focusable>
      <Focusable className="tu-grid" flow-children="grid">
        {games.map((g) => (
          <DialogButton
            key={g.slug}
            className={game.slug === g.slug ? "tu-game tu-active" : "tu-game"}
            disabled={busy}
            onClick={() => change("game", g.slug)}
          >
            <b>
              {starred(g) ? "★ " : ""}
              {g.name}
            </b>
            <small>
              {!g.installed
                ? "Not installed"
                : (data.prefs.recent?.includes(g.slug)
                    ? "Recently launched · "
                    : "") +
                  g.profiles.length +
                  " profiles"}
            </small>
            {g.installed && gameUpdateCount(data, g.slug) > 0 && (
              <small>{gameUpdateCount(data, g.slug)} mod updates</small>
            )}
          </DialogButton>
        ))}
      </Focusable>
    </>
  );
}

/** Shoulder buttons switch tabs. Child views consume Back before the route closes. */
function Fullscreen() {
  const { data, target, error, busy } = useAlternator();
  const [tab, go] = useState<Tab>("Games");
  const selection = data && current(data, target);
  const game = selection?.game;
  return (
    <Focusable
      className="tu"
      flow-children="column"
      onButtonDown={(event) => {
        const b = event.detail.button;
        if (
          b === GamepadButton.BUMPER_LEFT ||
          b === GamepadButton.BUMPER_RIGHT
        ) {
          event.stopPropagation();
          go(
            tabs[
              (tabs.indexOf(tab) +
                (b === GamepadButton.BUMPER_LEFT ? -1 : 1) +
                tabs.length) %
                tabs.length
            ],
          );
        }
      }}
      onCancel={(e) => {
        e.stopPropagation();
        Navigation.NavigateBack();
      }}
    >
      <style>{style}</style>
      <Focusable className="tu-nav" flow-children="row">
        <div className="tu-brand">
          <Icon />
          ALTERNATOR
        </div>
        {tabs.map((t) => (
          <DialogButton
            key={t}
            className={t === tab ? "tu-tab tu-current" : "tu-tab"}
            onClick={() => go(t)}
          >
            {t}
          </DialogButton>
        ))}
        <div className="tu-end">{busy ? "Working…" : game?.name}</div>
      </Focusable>
      <Focusable
        className="tu-body"
        flow-children="column"
        key={tab}
        onFocus={(e) => {
          if (e.target !== e.currentTarget)
            e.target.scrollIntoView?.({ block: "nearest" });
        }}
      >
        {error && (
          <p role="alert" className="tu-error">
            {error}
          </p>
        )}
        {data && selection && game ? (
          <>
            {tab === "Games" && <Home {...selection} data={data} go={go} />}
            {tab === "Profiles" && (
              <Profiles game={game} profile={selection.profile} data={data} />
            )}
            {tab === "Discover" && <Discover key={game.slug} game={game} />}
            {tab === "Settings" && <Settings game={game} data={data} />}
          </>
        ) : (
          <DialogButton disabled={busy} onClick={refresh}>
            {busy ? "Loading…" : "Retry"}
          </DialogButton>
        )}
      </Focusable>
    </Focusable>
  );
}

/** Mirror the steamMenu preference into an entry in Steam's main menu. */
function steamMenuEntry() {
  let remove: (() => void) | undefined;
  const sync = () => {
    const on = !!snapshot().data?.prefs.steamMenu;
    if (on && !remove)
      remove = registerSteamMenu({
        id: "alternator",
        route: path,
        label: "Alternator",
        icon: <Icon />,
        order: 20,
      });
    else if (!on && remove) {
      remove();
      remove = undefined;
    }
  };
  const unsubscribe = subscribe(sync);
  return () => {
    unsubscribe();
    remove?.();
  };
}

export default definePlugin(() => {
  routerHook.addRoute(path, Fullscreen, { exact: true });
  const removeLibraryHook = libraryHook((id) => {
    targetGame(id);
    open();
  });
  const removeMenuEntry = steamMenuEntry();
  refresh().then(() => {
    if (snapshot().data?.prefs.selfUpdate ?? true) checkAlternator(false, true);
  });
  return {
    name: "Alternator",
    icon: <Icon />,
    content: <Quick />,
    titleView: <div className={staticClasses.Title}>Alternator</div>,
    onDismount() {
      removeMenuEntry();
      removeLibraryHook();
      routerHook.removeRoute(path);
    },
  };
});
