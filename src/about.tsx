/** Alternator's version, its own updates, links and credits. */
import {
  ConfirmModal,
  DialogButton,
  Focusable,
  Navigation,
  showModal,
  ToggleField,
} from "@decky/ui";
import {
  change,
  checkAlternator,
  installAlternator,
  useAlternator,
  type Release,
} from "./api";
import type { Status } from "./model";
import { Markdown } from "./updates";

const REPO = "https://github.com/siljelb/decky-alternator";

function ReleaseNotes({
  release,
  closeModal,
}: {
  release: Release;
  closeModal?: () => void;
}) {
  return (
    <ConfirmModal
      closeModal={closeModal}
      bAlertDialog
      strTitle={"What's new in Alternator " + release.latest}
      strOKButtonText="Close"
      strDescription={
        <Focusable
          onActivate={() => {}}
          style={{ maxHeight: "55vh", overflowY: "auto", padding: 4 }}
        >
          {release.notes.trim() ? (
            <Markdown lines={release.notes.split(/\r?\n/)} />
          ) : (
            <p>This release has no notes.</p>
          )}
        </Focusable>
      }
    />
  );
}

export const showReleaseNotes = (release: Release) =>
  showModal(<ReleaseNotes release={release} />);

const web = (url: string) => () => Navigation.NavigateToExternalWeb(url);

export function About({ data }: { data: Status }) {
  const { busy, release, releaseChecking, releaseError } = useAlternator();
  const enabled = data.prefs.selfUpdate ?? true;
  const state = releaseChecking
    ? "Checking for a new version…"
    : releaseError
      ? releaseError
      : release?.available
        ? `Alternator ${release.latest} is available.`
        : release
          ? `Up to date · checked ${new Date(release.checked * 1000).toLocaleString()}`
          : "Not checked yet.";
  return (
    <div className="tu-box">
      <h3>About Alternator</h3>
      <p>
        Version {data.version || "unknown"} · {state}
      </p>
      <Focusable className="tu-row" flow-children="row">
        {release?.available && (
          <>
            <DialogButton onClick={() => installAlternator(release)}>
              Update to {release.latest}
            </DialogButton>
            <DialogButton onClick={() => showReleaseNotes(release)}>
              What's new
            </DialogButton>
          </>
        )}
        <DialogButton
          disabled={releaseChecking}
          onClick={() => checkAlternator(true)}
        >
          Check for a new version
        </DialogButton>
      </Focusable>
      <ToggleField
        label="Check for Alternator updates"
        description="When Alternator loads, pre-releases included. Decky asks before installing, and profiles and settings are kept."
        checked={enabled}
        disabled={busy}
        onChange={(on) => change("selfUpdate", "", on as any)}
      />
      <Focusable className="tu-row" flow-children="row">
        <DialogButton onClick={web(REPO)}>Project page</DialogButton>
        <DialogButton onClick={web(`${REPO}/blob/main/CHANGELOG.md`)}>
          Changelog
        </DialogButton>
        <DialogButton onClick={web(`${REPO}/issues`)}>
          Report a problem
        </DialogButton>
      </Focusable>
      <p>
        Logs are in <code>{data.home}/homebrew/logs/Alternator</code>. Attach
        the newest one when reporting a problem.
      </p>
      <small>
        Apache-2.0. The mod engine is based on tempest and loadsmith by
        Kesomannen. The Steam menu entry uses Steamcord's menu integration by
        Necrosiak. Mods come from Thunderstore and Hexium; Alternator is not
        affiliated with either.
      </small>
    </div>
  );
}
