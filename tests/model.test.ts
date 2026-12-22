/** UI rules that run without Steam or a Decky installation. */
import { expect, test } from "vitest";
import {
  busyProfile,
  current,
  describe,
  jobFor,
  proposedOptions,
  wrapper,
  type Status,
} from "../src/model";

const status: Status = {
  data: "/data/alternator",
  home: "/home/player",
  jobs: [],
  updates: {},
  checked: 0,
  prefs: {},
  games: [
    {
      slug: "among-us",
      appid: 945360,
      name: "Among Us",
      installed: false,
      profiles: ["First"],
      galeProfiles: [],
      proton: true,
      nativeLoader: false,
      stores: [],
    },
    {
      slug: "valheim",
      appid: 892970,
      name: "Valheim",
      installed: true,
      profiles: ["Default", "Friends"],
      galeProfiles: [],
      proton: false,
      nativeLoader: true,
      stores: [],
    },
  ],
};

test("prefer installed games and honour explicit library context", () => {
  expect(current(status).game.name).toBe("Valheim");
  expect(current(status, 945360).game.name).toBe("Among Us");
});
test("a removed selection needs user input", () => {
  const snapshot = { ...status, prefs: { selected: { valheim: "Missing" } } };
  expect(current(snapshot).missing).toBe(true);
  expect(current(snapshot).profile).toBe("");
});
test("launch setup and restore never replace a custom command", () => {
  expect(proposedOptions(undefined, null)).toBeNull();
  expect(proposedOptions("custom %command%", null)).toBeNull();
  expect(proposedOptions("", null)?.value).toBe(wrapper);
  expect(proposedOptions(wrapper, { before: "", after: wrapper })?.value).toBe(
    "",
  );
  expect(
    proposedOptions("later edit", { before: "", after: wrapper }),
  ).toBeNull();
});
test("a profile's running job wins over older finished ones, matched case-insensitively", () => {
  const job = (id: number, state: string, profile = "Friends") => ({
    id,
    kind: "add",
    slug: "valheim",
    profile,
    label: "Installing A-Mod",
    state,
    error: state === "failed" ? "offline" : "",
    result: null,
    progress: {
      step: "download",
      done: 1,
      total: 3,
      current: "",
      bytes: 2097152,
    },
  });
  const snapshot = {
    ...status,
    jobs: [
      job(1, "failed"),
      job(2, "running", "friends"),
      job(3, "done", "Other"),
    ],
  } as Status;
  expect(jobFor(snapshot, "valheim", "Friends")?.id).toBe(2);
  expect(busyProfile(snapshot, "valheim", "Friends")).toBe(true);
  expect(describe(jobFor(snapshot, "valheim", "Friends")!)).toBe(
    "Installing A-Mod · download 1/3 · 2.0 MB",
  );
  expect(describe(snapshot.jobs[0])).toBe("Installing A-Mod failed: offline");
});
