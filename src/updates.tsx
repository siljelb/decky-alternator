/** Review updates before applying them, as in Gale: every update starts selected
 * and any can be skipped. Used wherever the user starts an update of several mods. */
import { useState, type ReactNode } from "react";
import {
  ConfirmModal,
  DialogButton,
  Focusable,
  showModal,
  ToggleField,
} from "@decky/ui";
import {
  launch,
  launchAfter,
  rpc,
  snapshot,
  start,
  updateAndLaunch,
  useResource,
} from "./api";
import { jobFor, updateCount, type Update } from "./model";

const title = (id: string) => id.slice(id.indexOf("-") + 1).replace(/_/g, " ");

/** With `play`, the dialog also offers to play without updating. */
export function reviewUpdates(slug: string, profile: string, play = false) {
  showModal(<ReviewUpdates slug={slug} profile={profile} play={play} />);
}

/** Play a profile. Updates are offered, never forced: a server may need the
 * versions the profile has now. A running job queues the launch behind it. */
export function playProfile(slug: string, profile: string) {
  const { data } = snapshot();
  const job = data && jobFor(data, slug, profile);
  if (job?.state === "running") return launchAfter(job);
  if (data && updateCount(data, slug, profile))
    return reviewUpdates(slug, profile, true);
  return launch(slug, profile);
}

export function UpdateBadge({ count }: { count: number }) {
  if (count <= 0) return null;
  return (
    <span
      aria-label={`${count} updates`}
      style={{
        flex: "none",
        display: "inline-block",
        minWidth: 18,
        padding: "0 5px",
        borderRadius: 9,
        background: "#7de3ee",
        color: "#042434",
        fontSize: 12,
        fontWeight: 700,
        lineHeight: "18px",
        textAlign: "center",
      }}
    >
      {count}
    </span>
  );
}

/** Keep only sections newer than `current`: most changelogs list every release
 * under a heading that names its version. Without such a heading, show it all. */
export function since(markdown: string, current: string | null) {
  const lines = markdown.replace(/\r\n?/g, "\n").split("\n");
  if (!current) return { lines, trimmed: false };
  const escaped = current.replace(/[.+]/g, "\\$&");
  const version = new RegExp(`(^|[^\\d.])v?${escaped}([^\\d.]|$)`, "i");
  const end = lines.findIndex(
    (line, i) => i > 0 && /^\s{0,3}#{1,6}\s/.test(line) && version.test(line),
  );
  return end > 0
    ? { lines: lines.slice(0, end), trimmed: true }
    : { lines, trimmed: false };
}

/** Enough Markdown for changelogs: headings, bullets and plain inline text. */
export function Markdown({ lines }: { lines: string[] }) {
  const inline = (text: string) =>
    text
      .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
      .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
      .replace(/<[^>]+>/g, "")
      .replace(/(\*\*|__|`)/g, "");
  return (
    <>
      {lines.map((line, i) => {
        if (/^\s{0,3}(```|~~~)/.test(line)) return null;
        const heading = line.match(/^\s{0,3}(#{1,6})\s+(.*)$/);
        if (heading)
          return (
            <div
              key={i}
              style={{
                fontWeight: 700,
                fontSize: heading[1].length <= 2 ? 18 : 15,
                margin: "10px 0 4px",
              }}
            >
              {inline(heading[2])}
            </div>
          );
        const bullet = line.match(/^(\s*)[-*+]\s+(.*)$/);
        if (bullet)
          return (
            <div key={i} style={{ paddingLeft: 12 + bullet[1].length * 6 }}>
              • {inline(bullet[2])}
            </div>
          );
        return line.trim() ? (
          <div key={i}>{inline(line)}</div>
        ) : (
          <div key={i} style={{ height: 6 }} />
        );
      })}
    </>
  );
}

export function Changelog({
  slug,
  update,
  closeModal,
}: {
  slug: string;
  update: Update;
  closeModal?: () => void;
}) {
  const { value, error } = useResource(
    [slug, update.source, update.id, update.latest].join("/"),
    () => rpc.changelog(slug, update.source, update.id, update.latest),
  );
  const { lines, trimmed } = since(value ?? "", update.current);
  return (
    <ConfirmModal
      closeModal={closeModal}
      bAlertDialog
      strTitle={`${title(update.id)} ${update.latest}`}
      strOKButtonText="Close"
      strDescription={
        error ? (
          <p>{error}</p>
        ) : value === undefined ? (
          <p>Loading changelog…</p>
        ) : !value.trim() ? (
          <p>The author didn’t publish a changelog for this release.</p>
        ) : (
          <Focusable
            onActivate={() => {}}
            noFocusRing
            style={{ maxHeight: "55vh", overflowY: "auto", textAlign: "left" }}
          >
            {trimmed && (
              <small>
                Changes since {update.current}. Scroll with the right stick.
              </small>
            )}
            <Markdown lines={lines} />
          </Focusable>
        )
      }
    />
  );
}

const showChangelog = (slug: string, update: Update) =>
  showModal(<Changelog slug={slug} update={update} />);

function Row({
  slug,
  update,
  children,
}: {
  slug: string;
  update: Update;
  children: ReactNode;
}) {
  return (
    <Focusable
      flow-children="row"
      style={{ display: "flex", alignItems: "center", gap: 8 }}
    >
      <div style={{ flex: 1, minWidth: 0 }}>{children}</div>
      <DialogButton
        style={{ width: "auto", minWidth: 0, flex: "none" }}
        onClick={() => showChangelog(slug, update)}
      >
        Changelog
      </DialogButton>
    </Focusable>
  );
}

export function ReviewUpdates({
  slug,
  profile,
  play,
  closeModal,
}: {
  slug: string;
  profile: string;
  play: boolean;
  closeModal?: () => void;
}) {
  const { value: updates, error } = useResource(
    slug + "/" + profile + "/review",
    () => rpc.updates(slug, profile, false),
  );
  const [skipped, setSkipped] = useState<Set<string>>(new Set());
  // Mods already installed can be skipped. New dependencies follow the mods that need them.
  const choices = (updates ?? []).filter((u) => u.current);
  const added = (updates ?? []).filter((u) => !u.current);
  const chosen = choices.filter((u) => !skipped.has(u.id));
  const toggle = (u: Update, on: boolean) =>
    setSkipped((old) => {
      const next = new Set(old);
      if (on) next.delete(u.id);
      else next.add(u.id);
      return next;
    });
  const ids =
    chosen.length === choices.length ? undefined : chosen.map((u) => u.id);
  const empty = !!updates && !updates.length;
  // Only new dependencies change when every listed update is already current.
  const changing = choices.length ? chosen : added;
  const ready = !!updates && !empty && changing.length > 0;
  const loading = !updates && !error;
  const names = changing.map((u) => `${title(u.id)} ${u.latest}`).join(", ");
  const what =
    changing.length === 1 ? title(changing[0].id) : `${changing.length} mods`;

  let description;
  if (error) description = <p>{error}</p>;
  else if (!updates) description = <p>Checking for updates…</p>;
  else if (empty) description = <p>Every mod in {profile} is up to date.</p>;
  else
    description = (
      <Focusable style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        <p style={{ margin: "0 0 8px" }}>
          Turn off any update you want to skip, for example to match a server.
        </p>
        {choices.length > 1 && (
          <DialogButton
            style={{ alignSelf: "flex-start", width: "auto" }}
            onClick={() =>
              setSkipped(
                chosen.length ? new Set(choices.map((u) => u.id)) : new Set(),
              )
            }
          >
            {chosen.length ? "Skip all" : "Select all"}
          </DialogButton>
        )}
        {choices.map((u) => (
          <Row key={u.id} slug={slug} update={u}>
            <ToggleField
              label={title(u.id)}
              description={
                `${u.current} → ${u.latest} · ${u.id.split("-")[0]}` +
                (u.transitive ? " · dependency" : "")
              }
              checked={!skipped.has(u.id)}
              onChange={(on) => toggle(u, on)}
            />
          </Row>
        ))}
        {added.length > 0 && (
          <>
            <p style={{ margin: "8px 0 0" }}>
              New dependencies, added when a selected update needs them:
            </p>
            {added.map((u) => (
              <Row key={u.id} slug={slug} update={u}>
                {title(u.id)} {u.latest}
              </Row>
            ))}
          </>
        )}
        <p style={{ margin: "8px 0 0" }}>
          {ready
            ? "Will update: " + names + "."
            : "Nothing selected. No mods will change."}
        </p>
      </Focusable>
    );

  const update = () =>
    play
      ? updateAndLaunch(slug, profile, ids)
      : start(() => rpc.upgrade(slug, profile, ids));
  const ok = loading
    ? "Checking…"
    : ready
      ? `Update ${what}${play ? ", then play" : ""}`
      : play
        ? "Play without updating"
        : empty || error
          ? "Close"
          : "Nothing selected";
  return (
    <ConfirmModal
      closeModal={closeModal}
      strTitle={"Updates for " + profile}
      strDescription={description}
      strOKButtonText={ok}
      bOKDisabled={loading || (!ready && !play && !empty && !error)}
      onOK={() => (ready ? update() : play ? launch(slug, profile) : undefined)}
      // Steam draws a middle button, with its own label, whenever a handler is set.
      {...(ready && play
        ? {
            strMiddleButtonText: "Play without updating",
            onMiddleButton: () => launch(slug, profile),
          }
        : {})}
    />
  );
}
