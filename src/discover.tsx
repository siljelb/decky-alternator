/** Browse cached store data and install an explicit source and release into a profile. */
import { useEffect, useState } from "react";
import {
  ConfirmModal,
  DialogButton,
  Dropdown,
  Focusable,
  showModal,
  TextField,
} from "@decky/ui";
import { message, rpc, run, start, useResource, useAlternator } from "./api";
import {
  busyProfile,
  current,
  type Entry,
  type Filters,
  type Game,
  type Page,
  type Preview,
  type Variant,
} from "./model";

/** Map the empty filter value to the default label, retaining exact profile names. */
export function Picker({
  items,
  value,
  onChange,
  label,
  format = (data) => data,
}: {
  items: string[];
  value: string;
  onChange: (value: string) => void;
  label: string;
  format?: (value: string) => string;
}) {
  return (
    <Dropdown
      selectedOption={value}
      menuLabel={label}
      rgOptions={items.map((data) => ({ data, label: format(data) || label }))}
      onChange={(option) => onChange(option.data)}
    />
  );
}
/** Cache through Python rather than asking Steam to render third-party URLs. */
function Icon({ mod }: { mod: Variant }) {
  const { value } = useResource(mod.icon, () =>
    mod.icon ? rpc.icon(mod.icon) : Promise.resolve(""),
  );
  return value ? (
    <img className="tu-icon" src={value} alt="" />
  ) : (
    <span className="tu-icon">{mod.name.slice(0, 2).toUpperCase()}</span>
  );
}
function Changes({ preview }: { preview: Preview }) {
  const line = (id: string, text: string) => (
    <div key={id}>
      {id} · {text}
    </div>
  );
  return (
    <>
      {preview.added.map((m) =>
        line(
          m.id,
          m.version + (m.transitive ? " (dependency)" : "") + " · " + m.source,
        ),
      )}
      {preview.changed.map((m) => line(m.id, m.current + " → " + m.version))}
      {preview.removed.map((m) => line(m.id, "removed"))}
      {!preview.added.length &&
        !preview.changed.length &&
        !preview.removed.length && (
          <div>Already installed. Nothing changes.</div>
        )}
    </>
  );
}

/** Resolve first so the player sees every dependency and version change before installing. */
function install(
  game: Game,
  profile: string,
  id: string,
  source: string,
  version?: string,
) {
  return run(async () => {
    const preview = await rpc.preview(game.slug, profile, id, source, version);
    showModal(
      <ConfirmModal
        strTitle={"Install into " + profile + "?"}
        strOKButtonText="Install"
        onOK={() =>
          start(() => rpc.add(game.slug, profile, id, source, version))
        }
      >
        <Changes preview={preview} />
      </ConfirmModal>,
    );
  });
}

/** Every store variant owns its own release list and dependency metadata. */
function Details({
  entry,
  close,
  game,
}: {
  entry: Entry;
  close: () => void;
  game: Game;
}) {
  const { busy, data, target } = useAlternator();
  const [source, choose] = useState(entry.variants[0].source);
  const mod = entry.variants.find((v) => v.source === source)!;
  const [index, version] = useState(0);
  const release = mod.releases[index];
  const profile = data ? current(data, target).profile : "";
  const working = !data || !profile || busyProfile(data, game.slug, profile);
  return (
    <Focusable
      className="tu-box"
      onCancel={(e) => {
        e.stopPropagation();
        close();
      }}
    >
      <DialogButton preferredFocus onClick={close}>
        ‹ Back to results
      </DialogButton>
      <Focusable className="tu-row" flow-children="row">
        <Icon mod={mod} />
        <div>
          <h2>{mod.name}</h2>
          {mod.owner}
        </div>
      </Focusable>
      <p>{mod.description}</p>
      <Focusable className="tu-row" flow-children="row">
        <Picker
          label="Store"
          items={entry.variants.map((v) => v.source)}
          value={source}
          onChange={(s) => {
            choose(s);
            version(0);
          }}
        />
        <Picker
          label="Release"
          items={mod.releases.map((r) => r.version)}
          value={release.version}
          onChange={(n) =>
            version(mod.releases.findIndex((r) => r.version === n))
          }
        />
      </Focusable>
      <div className="tu-meta">
        {mod.categories.join(" · ")} · {mod.downloads.toLocaleString()}{" "}
        downloads
      </div>
      <h3>Dependencies</h3>
      <p>{release.dependencies.join(", ") || "None listed"}</p>
      <DialogButton
        className="tu-primary"
        disabled={busy || working}
        onClick={() =>
          install(
            game,
            profile,
            mod.owner + "-" + mod.name,
            source,
            // The newest release follows future updates; an older one is pinned.
            index ? "=" + release.version : undefined,
          )
        }
      >
        {profile ? "Install into " + profile : "Create a profile first"}
      </DialogButton>
      <p>Dependencies are installed from the same store when available.</p>
    </Focusable>
  );
}

const defaults: Filters = {
  text: "",
  source: "",
  category: "",
  sort: "Downloads",
  page: 0,
};
/** Debounce virtual keyboard input and discard late responses from older searches. */
export function Discover({ game }: { game: Game }) {
  const [filters, set] = useState(defaults);
  const [page, results] = useState<Page>();
  const [error, fail] = useState("");
  const [loading, loadingNow] = useState(false);
  const [selected, select] = useState<Entry>();
  const [reload, retry] = useState(0);
  const [refreshed, mark] = useState(0);
  function filter(patch: Partial<Filters>) {
    set((old) => ({ ...old, page: 0, ...patch }));
  }
  useEffect(() => {
    let active = true;
    const timer = setTimeout(async () => {
      loadingNow(true);
      fail("");
      try {
        const data = await rpc.browse(game.slug, {
          ...filters,
          refresh: reload !== refreshed,
        });
        if (active) {
          results(data);
          mark(reload);
        }
      } catch (e) {
        if (active) fail(message(e));
      } finally {
        if (active) loadingNow(false);
      }
    }, 300);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [filters, game.slug, reload]);
  // Steam restores the previously opened package via preferredFocus when the list remounts.
  const [previous, remember] = useState("");
  if (selected)
    return (
      <Details entry={selected} game={game} close={() => select(undefined)} />
    );
  return (
    <div className="tu-box">
      <Focusable className="tu-row" flow-children="row">
        <div style={{ flex: 1 }}>
          <TextField
            placeholder="Search mods, authors and descriptions"
            value={filters.text}
            onChange={(e) => filter({ text: e.target.value })}
            bShowClearAction
          />
        </div>
        <DialogButton disabled={loading} onClick={() => retry((n) => n + 1)}>
          Refresh
        </DialogButton>
      </Focusable>
      <Focusable className="tu-row" flow-children="row">
        <Picker
          label="All stores"
          items={["", ...game.stores]}
          value={filters.source}
          onChange={(source) => filter({ source })}
        />
        <Picker
          label="All categories"
          items={["", ...(page?.categories || [])]}
          value={filters.category}
          onChange={(category) => filter({ category })}
        />
        <Picker
          label="Sort by"
          items={["Downloads", "Updated", "Name"]}
          value={filters.sort}
          onChange={(sort) => filter({ sort })}
        />
      </Focusable>
      {error && <p className="tu-error">{error}</p>}
      {page?.warnings.map((w) => (
        <div className="tu-error" key={w}>
          {w}
        </div>
      ))}
      <Focusable className="tu-row" flow-children="row">
        <strong>
          {loading || (!error && !page)
            ? "Loading catalogue…"
            : (page?.count || 0).toLocaleString() + " packages"}
        </strong>
        {!!page?.count && (
          <>
            <DialogButton
              disabled={!filters.page || loading}
              onClick={() => filter({ page: filters.page - 1 })}
            >
              ‹ Previous
            </DialogButton>
            {filters.page + 1} / {Math.ceil(page.count / 12)}
            <DialogButton
              disabled={loading || (filters.page + 1) * 12 >= page.count}
              onClick={() => filter({ page: filters.page + 1 })}
            >
              Next ›
            </DialogButton>
          </>
        )}
      </Focusable>
      {page?.items.map((entry) => {
        const mod = entry.variants[0];
        return (
          <DialogButton
            key={entry.id}
            className="tu-entry"
            preferredFocus={entry.id === previous}
            onClick={() => {
              remember(entry.id);
              select(entry);
            }}
          >
            <Icon mod={mod} />
            <span className="tu-grow">
              <b>{mod.name}</b>
              <small>
                {mod.owner} · {mod.description}
              </small>
            </span>
            <span className="tu-source">
              {entry.variants.map((v) => v.source).join(" + ")}
              <small>{mod.releases[0].version}</small>
            </span>
          </DialogButton>
        );
      })}
    </div>
  );
}
