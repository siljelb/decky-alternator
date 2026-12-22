// @vitest-environment happy-dom
/** Exercise the actual route with React and a small replacement for Steam's UI host. */
import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { test, expect, vi } from "vitest";

const mock = vi.hoisted(() => ({
  launch: vi.fn(),
  add: vi.fn(),
  upgrade: vi.fn(),
  jobs: [] as unknown[],
  updates: {} as Record<string, Record<string, number>>,
  steamMenu: false,
  release: null as unknown,
  web: vi.fn(),
  modal: vi.fn(),
  toast: vi.fn(),
  route: vi.fn(),
  remove: vi.fn(),
  patch: vi.fn(),
  unpatch: vi.fn(),
}));
vi.mock("@decky/api", () => ({
  useQuickAccessVisible: () => true,
  definePlugin: (init: unknown) => init,
  routerHook: {
    addRoute: mock.route,
    removeRoute: mock.remove,
    addPatch: mock.patch,
    removePatch: mock.unpatch,
  },
  callable:
    (method: string) =>
    async (...args: unknown[]) => {
      if (method === "launch") return mock.launch(...args);
      if (method === "mods") return [];
      if (method === "add") return mock.add(...args);
      if (method === "upgrade") return mock.upgrade(...args);
      if (method === "changelog")
        return "# Changelog\n\n## 1.1.0\n* **Fixed** the [map](https://x)\n\n## 1.0.0\n* Old news\n";
      if (method === "updates")
        return [
          {
            id: "A-Mod",
            current: "1.0.0",
            latest: "1.1.0",
            source: "thunderstore",
            transitive: false,
          },
          {
            id: "B-Lib",
            current: "1.0.0",
            latest: "2.0.0",
            source: "thunderstore",
            transitive: true,
          },
          {
            id: "C-New",
            current: null,
            latest: "1.0.0",
            source: "thunderstore",
            transitive: true,
          },
        ];
      if (method === "alternator_release") return mock.release ?? "";
      if (method === "jobs") return [];
      if (method === "preview")
        return {
          added: [
            {
              id: "A-Mod",
              version: "1.1.0",
              source: "Thunderstore",
              transitive: false,
            },
          ],
          removed: [],
          changed: [],
        };
      if (method === "browse")
        return {
          count: 1,
          warnings: [],
          categories: [],
          items: [
            {
              id: "a-mod",
              variants: [
                {
                  source: "Hexium",
                  owner: "A",
                  name: "Mod",
                  icon: "",
                  downloads: 5,
                  updated: "",
                  categories: [],
                  description: "Adds things",
                  releases: [
                    { version: "1.1.0", dependencies: [] },
                    { version: "1.0.0", dependencies: [] },
                  ],
                },
              ],
            },
          ],
        };
      if (method === "status")
        return {
          data: "/data/alternator",
          home: "/home/deck",
          jobs: mock.jobs,
          updates: mock.updates,
          checked: 0,
          version: "0.5.0",
          prefs: {
            steamMenu: mock.steamMenu,
            profileFavourites: {
              valheim: ["Gone", "Solo", "Friends"],
              "among-us": ["Solo"],
            },
          },
          games: [
            {
              slug: "valheim",
              name: "Valheim",
              appid: 892970,
              installed: true,
              profiles: ["Friends", "Solo"],
              galeProfiles: [],
              proton: true,
              nativeLoader: false,
              stores: [],
            },
          ],
        };
      return "";
    },
  toaster: { toast: mock.toast },
  FileSelectionType: {},
}));
vi.mock("@decky/ui", () => ({
  staticClasses: {},
  appDetailsClasses: { InnerContainer: "details-page" },
  appActionButtonClasses: { PlayButtonContainer: "native-play" },
  GamepadButton: { DIR_LEFT: 11, DIR_RIGHT: 12 },
  findInReactTree: (node: any, match: (n: any) => boolean) =>
    match(node) ? node : null,
  Router: {},
  Navigation: { NavigateToExternalWeb: mock.web },
  PanelSection: ({ children }: any) => <section>{children}</section>,
  PanelSectionRow: ({ children }: any) => <div>{children}</div>,
  DropdownItem: ({ selectedOption }: any) => <div>{selectedOption}</div>,
  ButtonItem: ({ children, disabled, onClick }: any) => (
    <button disabled={disabled} onClick={onClick}>
      {children}
    </button>
  ),
  DialogButton: ({ children, disabled, onClick }: any) => (
    <button disabled={disabled} onClick={onClick}>
      {children}
    </button>
  ),
  Focusable: ({ children, className, "flow-children": flow }: any) => (
    <section className={className} data-flow={flow}>
      {children}
    </section>
  ),
  Dropdown: ({ selectedOption }: any) => <div>{selectedOption}</div>,
  TextField: () => null,
  ToggleField: ({ label, description, checked, onChange }: any) => (
    <label>
      {description}
      <input
        type="checkbox"
        checked={checked}
        onChange={() => onChange(!checked)}
      />
      {label}
    </label>
  ),
  ConfirmModal: (props: any) => (
    <div className="modal">
      <h2>{props.strTitle}</h2>
      {props.strDescription}
      <button disabled={props.bOKDisabled} onClick={props.onOK}>
        {props.strOKButtonText}
      </button>
      {/* Like Steam, any middle handler shows a button, with a default label. */}
      {props.onMiddleButton && (
        <button onClick={props.onMiddleButton}>
          {props.strMiddleButtonText ?? "Update"}
        </button>
      )}
    </div>
  ),
  showModal: mock.modal,
}));

import initialise from "../src/index";
import { LibraryActions, insertLibrarySlot } from "../src/library";
import { message, refresh, snapshot } from "../src/api";
import { About } from "../src/about";

test("route switches tabs, requests a named launch and unregisters hooks", async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  document.body.appendChild(host);
  const root = createRoot(host);
  mock.updates = { valheim: { Friends: 2 } };
  await refresh();
  const plugin = initialise();
  const Fullscreen = mock.route.mock.calls[0][1];
  const press = async (label: string) =>
    act(async () => {
      const btn = Array.from(host.querySelectorAll("button")).find((b) =>
        b.textContent?.includes(label),
      );
      expect(btn).toBeTruthy();
      btn!.click();
    });
  await act(async () => root.render(<Fullscreen />));
  expect(host.textContent).toContain("Friends");
  // CSS flex layouts alone don't create direction-aware Steam focus groups.
  for (const selector of [".tu-nav", ".tu-shade .tu-row"]) {
    expect(host.querySelector(selector)?.getAttribute("data-flow")).toBe("row");
  }
  expect(host.querySelector(".tu-grid")?.getAttribute("data-flow")).toBe(
    "grid",
  );
  await press("Profiles");
  expect(host.querySelector(".tu-grid")?.getAttribute("data-flow")).toBe(
    "grid",
  );
  expect(host.textContent).toContain("Friends · 2 updates");
  expect(host.textContent).toContain("Duplicate");
  expect(host.textContent).toContain("No mods yet");
  await press("Games");
  const primary = Array.from(host.querySelectorAll("button")).find((b) =>
    b.textContent?.includes("Play modded"),
  )!;
  expect(primary.textContent).toBe("▶　 Play modded2");
  expect(host.textContent).toContain("Review updates (2)");
  expect(host.textContent).toContain("2 mod updates");
  mock.modal.mockClear();
  await press("Play modded");
  expect(mock.launch).not.toHaveBeenCalledWith("valheim", "Friends");
  expect(mock.modal.mock.calls[0][0].props).toMatchObject({
    slug: "valheim",
    profile: "Friends",
    play: true,
  });
  mock.modal.mockClear();
  mock.updates = {};
  await act(async () => refresh());
  expect(host.textContent).not.toContain("Review updates");
  await press("Play modded");
  expect(mock.launch).toHaveBeenCalledWith("valheim", "Friends");
  await press("Play vanilla");
  expect(mock.launch).toHaveBeenCalledWith("valheim", null);
  await act(async () => root.unmount());
  plugin.onDismount?.();
  expect(mock.remove).toHaveBeenCalledWith("/alternator");
  expect(mock.unpatch).toHaveBeenCalledOnce();
  host.remove();
});

// The menu renders in a separate React tree and must respect the same profile.
test("Quick Access dispatches the displayed profile", async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  mock.launch.mockClear();
  const host = document.createElement("div");
  const root = createRoot(host);
  const plugin = initialise();
  await act(async () => root.render(plugin.content));
  expect(host.textContent).toContain("Friends");
  await act(async () => host.querySelector("button")!.click());
  expect(mock.launch).toHaveBeenCalledExactlyOnceWith("valheim", "Friends");
  await act(async () => root.unmount());
  plugin.onDismount?.();
});

// The page entry is independent of Steam's deeply nested Play bar renderer.
test("the page slot survives duplicate patches and updates to a new app", () => {
  const before = {},
    after = {};
  const children: any[] = [before, after];
  const tree = { props: { className: "details-page Panel", children } };
  const open = vi.fn();
  insertLibrarySlot(tree, 892970, open);
  insertLibrarySlot(tree, 892970, open);
  expect(children).toHaveLength(3);
  expect(children[1].type).toBe(LibraryActions);
  expect(children[1].props.id).toBe(892970);
  insertLibrarySlot(tree, 945360, open);
  expect(children[1].props.id).toBe(945360);
  expect(children[0]).toBe(before);
  expect(children[2]).toBe(after);
  const unknown = { props: { children: [after] } };
  expect(insertLibrarySlot(unknown, 892970, open)).toBe(unknown);
});

/** Big Picture's real structure has a Play container inside a column, then
 * metadata and settings next to that column. It has no bShowingPlayBar prop. */
function steamBar() {
  const row = document.createElement("div");
  row.style.cssText = "display:flex;flex-direction:row";
  row.innerHTML =
    '<div style="display:flex;flex-direction:column"><div class="native-play"><div tabindex="0">Play</div></div></div><div>Game status</div><div>Settings</div>';
  return row;
}

test("Steam shortcuts follow a delayed or replaced Play row and work in fallback", async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  mock.launch.mockClear();
  mock.updates = { valheim: { Friends: 2 } };
  await refresh();
  const page = document.createElement("div");
  document.body.appendChild(page);
  const root = createRoot(page);
  const open = vi.fn();
  const render = (id: number) =>
    act(async () => root.render(<LibraryActions id={id} open={open} />));
  await render(892970);
  const slot = page.querySelector(".alternator-library-slot")!;
  const strip = slot.querySelector(".alternator-shortcut-host")!;
  const buttons = Array.from(strip.querySelectorAll("button"));
  expect(buttons.map((b) => b.textContent)).toEqual([
    "▶ Solo",
    "▶ Friends2",
    "Open Alternator",
  ]);
  expect(
    strip.querySelector(".alternator-shortcuts")?.getAttribute("data-flow"),
  ).toBe("row");
  const row = steamBar();
  page.append(row);
  await vi.waitFor(() => expect(row.children[1]).toBe(strip));
  expect(row.children[2].textContent).toBe("Game status");
  const play = row.querySelector<HTMLElement>("[tabindex]")!;
  // happy-dom has no layout. Supply a visible rect for navigation filtering.
  for (const el of [play, ...buttons])
    Object.defineProperty(el, "getClientRects", { value: () => [{}] });
  play.focus();
  play.dispatchEvent(
    new KeyboardEvent("keydown", { bubbles: true, key: "ArrowRight" }),
  );
  expect(document.activeElement).toBe(buttons[0]);
  buttons[0].dispatchEvent(
    new CustomEvent("vgp_onbuttondown", {
      bubbles: true,
      detail: { button: 11 },
    }),
  );
  expect(document.activeElement).toBe(play);
  await act(async () => buttons[0].click());
  expect(mock.launch).toHaveBeenCalledExactlyOnceWith("valheim", "Solo");
  buttons[2].click();
  expect(open).toHaveBeenCalledWith(892970);

  row.remove();
  await vi.waitFor(() => expect(slot.contains(strip)).toBe(true));
  const replacement = steamBar();
  page.append(replacement);
  await vi.waitFor(() => expect(replacement.children[1]).toBe(strip));
  expect(page.querySelectorAll(".alternator-shortcut-host")).toHaveLength(1);
  await render(123);
  expect(page.querySelector(".alternator-shortcut-host")).toBeNull();
  expect(replacement.firstElementChild?.textContent).toBe("Play");
  mock.updates = {};
  await act(async () => root.unmount());
  page.remove();
});

// Keep the launch transition free of overlays without suppressing actionable errors.
test("only the active launch button shows progress and only errors trigger a toast", async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  const plugin = initialise();
  await act(async () => root.render(plugin.content));
  mock.toast.mockClear();
  const buttons = host.querySelectorAll("button");
  let finish!: (message: string) => void;
  mock.launch.mockImplementationOnce(
    () =>
      new Promise<string>((resolve) => {
        finish = resolve;
      }),
  );
  await act(async () => buttons[0].click());
  expect(buttons[0].textContent).toBe("Launching…");
  expect(buttons[1].textContent).toBe("Play vanilla");
  await act(async () => finish("Launching Friends."));
  expect(buttons[0].textContent).toContain("Play modded");
  expect(mock.toast).not.toHaveBeenCalled();

  mock.launch.mockRejectedValueOnce(new Error("Valheim is already running."));
  await act(async () => buttons[1].click());
  expect(buttons[1].textContent).toBe("Play vanilla");
  expect(mock.toast).toHaveBeenCalledExactlyOnceWith({
    title: "Alternator",
    body: "Valheim is already running.",
  });
  await act(async () => root.unmount());
  plugin.onDismount?.();
});

// Installs resolve first so dependencies are shown before anything is written.
test("Discover previews an install into the selected profile before starting the job", async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  vi.useFakeTimers({ shouldAdvanceTime: true });
  mock.add.mockResolvedValue({ id: 7, state: "running" });
  const host = document.createElement("div");
  const root = createRoot(host);
  const plugin = initialise();
  const Fullscreen = mock.route.mock.calls.at(-1)[1];
  const press = async (label: string) =>
    act(async () => {
      const btn = Array.from(host.querySelectorAll("button")).find((b) =>
        b.textContent?.includes(label),
      );
      expect(btn).toBeTruthy();
      btn!.click();
    });
  await act(async () => root.render(<Fullscreen />));
  await press("Discover");
  await act(async () => vi.advanceTimersByTimeAsync(400));
  await press("Mod");
  await press("Install into Friends");
  expect(mock.modal).toHaveBeenCalledOnce();
  const modal = mock.modal.mock.calls[0][0];
  expect(modal.props.strTitle).toBe("Install into Friends?");
  await act(async () => modal.props.onOK());
  expect(mock.add).toHaveBeenCalledExactlyOnceWith(
    "valheim",
    "Friends",
    "A-Mod",
    "Hexium",
    undefined,
  );
  // Let the job poll see no running jobs and stop before timers become real again.
  await act(async () => vi.advanceTimersByTimeAsync(800));
  vi.useRealTimers();
  await act(async () => root.unmount());
  plugin.onDismount?.();
});

test("Python errors with an empty message fall back to the traceback", () => {
  const error = Object.assign(new Error(""), {
    pythonTraceback:
      "Traceback (most recent call last):\n  File x\nException: Thunderstore is unavailable.\n",
  });
  expect(message(error)).toBe("Thunderstore is unavailable.");
  expect(message(new Error("Line one\nLine two"))).toBe("Line two");
  expect(message(new Error(""))).toBe("Request failed.");
});

// A profile with updates opens a review first; skipping keeps versions a server may require.
test("game page reviews updates before playing and launches after the update", async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  vi.useFakeTimers({ shouldAdvanceTime: true });
  mock.launch.mockClear();
  mock.modal.mockClear();
  const job = {
    id: 9,
    kind: "upgrade",
    slug: "valheim",
    profile: "Friends",
    label: "Updating A-Mod",
    state: "running",
    error: "",
    progress: { step: "", done: 0, total: 0, bytes: 0 },
  };
  mock.upgrade.mockImplementation(async () => {
    mock.jobs = [job];
    return job;
  });
  mock.updates = { valheim: { Friends: 2 } };
  await refresh();
  const page = document.createElement("div");
  document.body.appendChild(page);
  const root = createRoot(page);
  await act(async () =>
    root.render(<LibraryActions id={892970} open={vi.fn()} />),
  );
  const friends = () =>
    Array.from(page.querySelectorAll("button")).find((b) =>
      b.textContent?.includes("Friends"),
    )!;
  await act(async () => friends().click());
  expect(mock.launch).not.toHaveBeenCalled();

  const dialog = document.createElement("div");
  const modalRoot = createRoot(dialog);
  await act(async () => modalRoot.render(mock.modal.mock.calls[0][0]));
  expect(dialog.querySelector("h2")?.textContent).toBe("Updates for Friends");
  expect(dialog.textContent).toContain("1.0.0 → 1.1.0");
  expect(dialog.textContent).toContain("Will update: Mod 1.1.0, Lib 2.0.0.");
  const buttons = () => Array.from(dialog.querySelectorAll("button"));
  expect(buttons().map((b) => b.textContent)).toEqual([
    "Skip all",
    "Changelog",
    "Changelog",
    "Changelog",
    "Update 2 mods, then play",
    "Play without updating",
  ]);

  mock.modal.mockClear();
  await act(async () => buttons()[1].click());
  const log = document.createElement("div");
  const logRoot = createRoot(log);
  await act(async () => logRoot.render(mock.modal.mock.calls[0][0]));
  expect(log.querySelector("h2")?.textContent).toBe("Mod 1.1.0");
  expect(log.textContent).toContain("Changes since 1.0.0");
  expect(log.textContent).toContain("• Fixed the map");
  expect(log.textContent).not.toContain("Old news");
  await act(async () => logRoot.unmount());

  await act(async () => buttons()[0].click());
  expect(buttons().map((b) => b.textContent)).toEqual([
    "Select all",
    "Changelog",
    "Changelog",
    "Changelog",
    "Play without updating",
  ]);
  expect(dialog.textContent).toContain(
    "Nothing selected. No mods will change.",
  );
  await act(async () => buttons()[0].click());

  const lib = Array.from(dialog.querySelectorAll("label")).find((l) =>
    l.textContent?.includes("Lib"),
  )!;
  await act(async () => lib.querySelector("input")!.click());
  expect(dialog.textContent).toContain("Will update: Mod 1.1.0.");
  const ok = buttons().find((b) => b.textContent === "Update Mod, then play")!;
  await act(async () => ok.click());
  expect(mock.upgrade).toHaveBeenCalledExactlyOnceWith("valheim", "Friends", [
    "A-Mod",
  ]);
  expect(friends().textContent).toBe("Updating Friends, then playing…");
  mock.jobs = [{ ...job, state: "done" }];
  await act(async () => vi.advanceTimersByTimeAsync(800));
  expect(mock.launch).toHaveBeenCalledExactlyOnceWith("valheim", "Friends");
  mock.updates = {};
  mock.jobs = [];
  vi.useRealTimers();
  await act(async () => modalRoot.unmount());
  await act(async () => root.unmount());
  page.remove();
});

// The Steam menu entry follows the saved preference through the shared registry.
test("the Steam menu entry follows the setting and leaves with the plugin", async () => {
  const entries = () =>
    (window as any).__necroSteamMenuV1?.entries ?? new Map();
  mock.steamMenu = false;
  await refresh();
  const plugin = initialise();
  await vi.waitFor(() => expect(snapshot().busy).toBe(false));
  expect(entries().has("alternator")).toBe(false);
  mock.steamMenu = true;
  await refresh();
  expect(entries().get("alternator")).toMatchObject({
    route: "/alternator",
    label: "Alternator",
  });
  mock.steamMenu = false;
  await refresh();
  expect(entries().has("alternator")).toBe(false);
  mock.steamMenu = true;
  await refresh();
  plugin.onDismount?.();
  expect(entries().has("alternator")).toBe(false);
  mock.steamMenu = false;
});

test("a newer Alternator is announced once and handed to Decky's installer", async () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true;
  const call = vi.fn(async () => undefined);
  (window as any).DeckyBackend = { call };
  mock.release = {
    current: "0.5.0",
    latest: "0.6.0",
    available: true,
    url: "https://github.com/x/Alternator.zip",
    sha256: "abc",
    notes: "### Fixed\n- Things",
    page: "",
    checked: 1,
  };
  mock.toast.mockClear();
  mock.modal.mockClear();
  const plugin = initialise();
  await vi.waitFor(() => expect(snapshot().release).toBe(mock.release));
  const second = initialise();
  await vi.waitFor(() => expect(snapshot().releaseChecking).toBe(false));
  const announced = mock.toast.mock.calls.filter(([t]) =>
    String(t.body).includes("Alternator 0.6.0 is available"),
  );
  expect(announced).toHaveLength(1);

  const host = document.createElement("div");
  const root = createRoot(host);
  await act(async () => root.render(plugin.content));
  const update = [...host.querySelectorAll("button")].find(
    (b) => b.textContent === "Update Alternator to 0.6.0",
  )!;
  await act(async () => update.click());
  expect(call).toHaveBeenCalledExactlyOnceWith(
    "utilities/install_plugin",
    "https://github.com/x/Alternator.zip",
    "Alternator",
    "0.6.0",
    "abc",
    2,
  );

  await act(async () => root.render(<About data={snapshot().data!} />));
  expect(host.textContent).toContain(
    "Version 0.5.0 · Alternator 0.6.0 is available.",
  );
  const button = (label: string) =>
    [...host.querySelectorAll("button")].find((b) => b.textContent === label)!;
  await act(async () => button("What's new").click());
  expect(mock.modal).toHaveBeenCalledOnce();
  await act(async () => button("Report a problem").click());
  expect(mock.web).toHaveBeenCalledWith(
    "https://github.com/siljelb/decky-alternator/issues",
  );
  await act(async () => root.unmount());
  plugin.onDismount?.();
  second.onDismount?.();
  mock.release = null;
  delete (window as any).DeckyBackend;
});
