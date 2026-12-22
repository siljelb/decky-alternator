/** Optional integration for the Steam game details route. Don't replace Steam's
 * Play action: it can also become Install, Update, Resume or Stop. */
import { routerHook } from "@decky/api";
import {
  afterPatch,
  appActionButtonClasses,
  appDetailsClasses,
  GamepadButton,
  createReactTreePatcher,
  DialogButton,
  findInReactTree,
  Focusable,
  Router,
  type Patch,
} from "@decky/ui";
import { useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { launchQueued, useAlternator } from "./api";
import { jobFor, updateCount } from "./model";
import { playProfile, reviewUpdates, UpdateBadge } from "./updates";

const libraryPath = "/library/app/:appid";
type OpenGame = (id: number) => void;

/** The content stays mounted while Steam replaces or moves its native bar. */
export function LibraryActions({ id, open }: { id: number; open: OpenGame }) {
  const anchor = useRef<HTMLDivElement>(null);
  const [host, setHost] = useState<HTMLDivElement>();
  const { data, busy } = useAlternator();
  const game = data?.games.find((g) => g.appid === id);

  useLayoutEffect(() => {
    const slot = anchor.current;
    if (!slot || !game) return;
    const strip = slot.ownerDocument.createElement("div");
    strip.className = "alternator-shortcut-host";
    strip.style.cssText =
      "display:flex;min-width:0;flex:0 1 auto;align-items:center";
    setHost(strip);
    return attachStrip(slot, strip);
  }, [id, !!game]);

  if (!data || !game) return null;
  const favourites = (data.prefs.profileFavourites?.[game.slug] ?? []).filter(
    (name) => game.profiles.includes(name),
  );
  const disabled = busy || !game.installed || Router.MainRunningAppID === id;
  const buttonStyle = {
    width: "auto",
    minWidth: 0,
    flex: "none",
    padding: "9px 13px",
    lineHeight: "20px",
    fontSize: "14px",
  };
  return (
    <div
      ref={anchor}
      className="alternator-library-slot"
      style={{ marginInline: "2.8vw" }}
    >
      {host &&
        createPortal(
          <Focusable
            flow-children="row"
            className="alternator-shortcuts"
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              overflowX: "auto",
              scrollbarWidth: "none",
              maxWidth: "36vw",
              minWidth: 0,
              padding: "5px",
              marginRight: 6,
            }}
            onFocus={(e) => {
              // Restrict scrolling to this strip. Scrolling the whole library page
              // would collapse Steam's header while the player moves between buttons.
              const strip = e.currentTarget;
              const bounds = strip.getBoundingClientRect();
              const button = e.target.getBoundingClientRect();
              if (button.right > bounds.right - 5)
                strip.scrollLeft += button.right - bounds.right + 5;
              else if (button.left < bounds.left + 5)
                strip.scrollLeft += button.left - bounds.left - 5;
            }}
          >
            {favourites.map((name) => (
              <ProfileButton
                key={name}
                slug={game.slug}
                name={name}
                style={buttonStyle}
                disabled={disabled}
              />
            ))}
            <DialogButton
              style={{ ...buttonStyle, whiteSpace: "nowrap" }}
              onClick={() => open(id)}
            >
              Open Alternator
            </DialogButton>
          </Focusable>,
          host,
        )}
    </div>
  );
}

/** Play a favourite profile through `playProfile`. Y reviews updates without playing. */
function ProfileButton({
  slug,
  name,
  style,
  disabled,
}: {
  slug: string;
  name: string;
  style: React.CSSProperties;
  disabled: boolean;
}) {
  const { data, launching } = useAlternator();
  if (!data) return null;
  const count = updateCount(data, slug, name);
  const job = jobFor(data, slug, name);
  const running = job?.state === "running" ? job : undefined;
  const label =
    launching?.slug === slug && launching.profile === name
      ? "Launching…"
      : running
        ? launchQueued(slug, name)
          ? `Updating ${name}, then playing…`
          : `Updating ${name}…`
        : "▶ " + name;
  return (
    <DialogButton
      style={style}
      disabled={disabled}
      onOKActionDescription={running ? "Play when ready" : "Play " + name}
      onSecondaryActionDescription={
        count && !running ? "Review updates" : undefined
      }
      onSecondaryButton={
        count && !running ? () => reviewUpdates(slug, name) : undefined
      }
      onClick={() => playProfile(slug, name)}
    >
      <span
        title={name}
        style={{
          display: "flex",
          alignItems: "center",
          gap: 6,
          maxWidth: "20vw",
          whiteSpace: "nowrap",
        }}
      >
        <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
          {label}
        </span>
        {!running && <UpdateBadge count={count} />}
      </span>
    </DialogButton>
  );
}

/** Find the immediate child of the horizontal action bar containing Play.
 * Big Picture nests Play and its progress indicator inside a vertical column.
 * Resolve classes through Decky; Steam changes the generated names on updates. */
export function playColumn(page: HTMLElement): HTMLElement | null {
  const name = appActionButtonClasses?.PlayButtonContainer;
  const view = page.ownerDocument.defaultView;
  if (!name || !view) return null;
  const control = page.getElementsByClassName(name)[0] as
    HTMLElement | undefined;
  if (!control) return null;
  let column = control;
  // Search only near Play, never attach to an unrelated ancestor of the page.
  for (let level = 0; level < 3; level++) {
    const parent = column.parentElement;
    if (!parent || parent === page) return null;
    const css = view.getComputedStyle(parent);
    if (
      css.display === "flex" &&
      css.flexDirection === "row" &&
      parent.children.length > 1
    )
      return column;
    column = parent;
  }
  return null;
}

/** Portals keep React context from the original page slot. Bridge the horizontal
 * boundary explicitly, leaving the native streaming selector and other keys alone. */
function bridge(row: HTMLElement, column: HTMLElement, strip: HTMLElement) {
  const controls = (node: HTMLElement) =>
    Array.from(
      node.querySelectorAll<HTMLElement>(
        'button:not(:disabled),[tabindex="0"]',
      ),
    ).filter(
      (el) =>
        !el.matches(':disabled,[aria-disabled="true"]') &&
        el.getClientRects().length > 0,
    );

  const move = (event: Event) => {
    const key = (event as KeyboardEvent).key;
    const button = (event as CustomEvent).detail?.button;
    const direction =
      key === "ArrowRight" || button === GamepadButton.DIR_RIGHT
        ? 1
        : key === "ArrowLeft" || button === GamepadButton.DIR_LEFT
          ? -1
          : 0;
    if (!direction || event.defaultPrevented) return;
    const native = controls(column).pop();
    if (!native) return;
    const buttons = [native, ...controls(strip)];
    const index = buttons.findIndex(
      (el) => el === event.target || el.contains(event.target as Node),
    );
    const next = buttons[index + direction];
    if (index < 0 || !next) return;
    next.focus({ preventScroll: true });
    if (next.ownerDocument.activeElement === next) {
      event.preventDefault();
      event.stopPropagation();
    }
  };
  for (const type of ["keydown", "vgp_onbuttondown"])
    row.addEventListener(type, move, true);
  return () => {
    for (const type of ["keydown", "vgp_onbuttondown"])
      row.removeEventListener(type, move, true);
  };
}

/** Only move our own portal host, never Steam's elements. If the header is
 * missing or replaced, immediately use the original 0.4.0 location instead. */
export function attachStrip(slot: HTMLElement, strip: HTMLElement) {
  const page = slot.parentElement!;
  let active: HTMLElement | null = null;
  let detach: (() => void) | undefined;
  const place = () => {
    const target = playColumn(page);
    if (target && active === target && target.nextElementSibling === strip)
      return;
    detach?.();
    detach = undefined;
    active = target;
    if (target) {
      target.after(strip);
      detach = bridge(target.parentElement!, target, strip);
    } else if (strip.parentElement !== slot) slot.appendChild(strip);
  };
  place();
  const observer = new MutationObserver(place);
  observer.observe(page, { childList: true, subtree: true });
  return () => {
    observer.disconnect();
    detach?.();
    strip.remove();
  };
}

/** Keep the working top-level page insertion independent of Steam's nested
 * desktop/Big Picture renderers. A game change must not reuse an old AppID. */
export function insertLibrarySlot(tree: any, id: number, open: OpenGame) {
  const name = appDetailsClasses?.InnerContainer;
  if (!name || !id) return tree;
  const children = findInReactTree(
    tree,
    (x: any) =>
      Array.isArray(x?.props?.children) &&
      x?.props?.className?.includes?.(name),
  )?.props?.children;
  if (!children || Object.isFrozen(children)) return tree;
  const previous = children.findIndex(
    (child: any) => child?.key === "alternator-link",
  );
  const slot = <LibraryActions key="alternator-link" id={id} open={open} />;
  if (previous < 0) children.splice(1, 0, slot);
  else if (children[previous].props.id !== id) children[previous] = slot;
  return tree;
}

export function libraryHook(open: OpenGame) {
  const hooks = new Set<Patch>();
  const seen = new WeakSet<object>();
  let enabled = true;
  const patch = routerHook.addPatch(libraryPath, (tree) => {
    const props = findInReactTree(
      tree,
      (x: any) => typeof x?.renderFunc === "function",
    );
    if (!props || Object.isFrozen(props) || seen.has(props)) return tree;
    seen.add(props);
    const handler = createReactTreePatcher(
      [
        (node) =>
          findInReactTree(
            node,
            (x: any) => !!x?.props?.children?.props?.overview,
          )?.props?.children,
      ],
      (args, result) => {
        const id =
          args[0]?.overview?.appid ??
          args[0]?.props?.overview?.appid ??
          Number(location.pathname.match(/library\/app\/(\d+)/)?.[1]);
        return enabled ? insertLibrarySlot(result, id, open) : result;
      },
      "Alternator library",
    );
    hooks.add(afterPatch(props, "renderFunc", handler));
    return tree;
  });
  return () => {
    enabled = false;
    routerHook.removePatch(libraryPath, patch);
    hooks.forEach((p) => p.unpatch());
  };
}
