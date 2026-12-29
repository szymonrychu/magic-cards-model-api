/** The player's settings. Passing and the playmat and animation speed are the
 * account's (the browser's without a login), card face and vibration the
 * device's, mute buddy the game's. */
import type { PassingSettings } from "../api/schema.gen";
import type { Face } from "../board/layout";
import { config, http } from "../logic/api";
import { priority, type Stops } from "../logic/priority";

export type Side = "off" | "mine" | "theirs" | "both";
export type Motion = "normal" | "fast" | "off";
export type Playmat = "felt" | "ocean" | "ember" | "slate";

export const PLAYMATS: [Playmat, string][] = [
  ["felt", "Green felt"],
  ["ocean", "Deep blue"],
  ["ember", "Dark red"],
  ["slate", "Slate"],
];

/** The passing settings that are kept for every new game. */
const KEPT = ["stops", "on_stack", "at_own_attack", "keep_priority", "ask_blockers", "auto_pass_nothing", "auto_forced"] as const;
export type KeptPassing = Partial<Pick<PassingSettings, (typeof KEPT)[number]>>;

export interface Account {
  passing: KeptPassing | null;
  animation: Motion;
  playmat: Playmat;
}

export interface Device {
  face: Face | "auto";
  vibration: boolean;
}

const LOCAL = "mcm.settings.v1";
const DEVICE = "mcm.device.v1";
/** Read by the card motion layer. */
const MOTION = "mcm.motion";
const mute = (gameId: string) => `mcm.mute.${gameId}`;

const DEFAULTS: Account = { passing: null, animation: "normal", playmat: "felt" };

export const keptPassing = (settings: PassingSettings): KeptPassing =>
  Object.fromEntries(KEPT.map((key) => [key, settings[key]])) as KeptPassing;

/** The old UI's stops, saved in this browser, in the server's shape. */
export function convertStops(old: Stops): KeptPassing {
  const stops: Record<string, string> = {};
  for (const step of priority.STEPS) {
    const side = priority.stopSide(old, step);
    if (side !== "off" && step !== "untap" && step !== "cleanup") stops[step] = side;
  }
  return {
    stops,
    on_stack: old.onStack,
    at_own_attack: old.askAttackers,
    keep_priority: old.keepPriorityByDefault,
  };
}

function read<T>(storage: Storage | null, key: string): Partial<T> {
  try {
    const value = JSON.parse(storage?.getItem(key) ?? "null") as Partial<T> | null;
    return value && typeof value === "object" ? value : {};
  } catch {
    return {};
  }
}

function write(storage: Storage | null, key: string, value: unknown) {
  try {
    storage?.setItem(key, JSON.stringify(value));
  } catch {
    // storage unavailable: the setting lives for this page only
  }
}

/** What the browser holds without a login. The old UI's stops are converted
 * the first time and not read again. */
export function localAccount(storage: Storage | null): Account {
  const stored = read<Account>(storage, LOCAL);
  if (storage?.getItem(LOCAL)) return { ...DEFAULTS, ...stored };
  let passing: KeptPassing | null = null;
  try {
    if (storage?.getItem("mcm.stops.v2") || storage?.getItem("mcm.stops.v1")) passing = convertStops(priority.loadStops(storage));
  } catch {
    // unreadable: the defaults
  }
  const account = { ...DEFAULTS, passing };
  write(storage, LOCAL, account);
  return account;
}

interface Change {
  ui: Partial<Account>;
  passing: KeptPassing;
  base: KeptPassing;
}

const NOTHING: Change = { ui: {}, passing: {}, base: {} };

const both = (first: Change, then: Change): Change => ({
  ui: { ...first.ui, ...then.ui },
  passing: { ...first.passing, ...then.passing },
  base: { ...first.base, ...then.base },
});

type Preferences = { preferences: { passing?: KeptPassing; ui?: Partial<Account> } & Record<string, unknown> };

export function createSettings(gameId: string, storage: Storage | null) {
  let account = localAccount(storage);
  let device: Device = { face: "auto", vibration: false, ...read<Device>(storage, DEVICE) };
  let muted = storage?.getItem(mute(gameId)) === "1";
  let signedIn = false;
  /** The preferences could not be read, and a login was not ruled out. */
  let unread = false;
  let version = 0;
  const listeners = new Set<() => void>();
  const changed = () => {
    version += 1;
    for (const listener of listeners) listener();
  };
  const path = () => `${config.apiBase()}/me/preferences`;
  const mirrorMotion = () => writeMotion(storage, account.animation);

  const loaded = http
    .api<Preferences>("GET", path())
    .then(({ preferences }) => {
      signedIn = true;
      account = { ...DEFAULTS, ...preferences.ui, passing: preferences.passing ?? null };
      mirrorMotion();
      changed();
    })
    .catch((error: { status?: number }) => {
      // 404 is no login: the browser's own
      unread = error.status !== 404;
      mirrorMotion();
    });

  let saving = Promise.resolve();
  let unsaved: Change = NOTHING;
  /** Only what this tab changed, onto what is stored now: another tab or device
   * may have saved since this one read. */
  function save(change: Change) {
    const local = () => {
      const stored = localAccount(storage);
      const passing = stored.passing || Object.keys(change.passing).length ? { ...(stored.passing ?? change.base), ...change.passing } : null;
      write(storage, LOCAL, { ...stored, ...change.ui, passing });
    };
    if (!signedIn && !unread) return local();
    unsaved = both(unsaved, change);
    saving = saving.then(async () => {
      const now = unsaved;
      unsaved = NOTHING;
      try {
        const { preferences } = await http.api<Preferences>("GET", path());
        const passing = preferences.passing || Object.keys(now.passing).length ? { ...(preferences.passing ?? now.base), ...now.passing } : null;
        await http.api("PUT", path(), { preferences: { ...preferences, ui: { ...preferences.ui, ...now.ui }, ...(passing ? { passing } : {}) } });
      } catch (error) {
        if ((error as { status?: number }).status === 404) return local();
        // goes with the next change
        unsaved = both(now, unsaved);
      }
    });
  }

  return {
    loaded,
    signedIn: () => signedIn,
    unread: () => unread,
    account: () => account,
    device: () => device,
    muted: () => muted,
    version: () => version,
    setAccount(patch: Partial<Omit<Account, "passing">>) {
      account = { ...account, ...patch };
      if (patch.animation) mirrorMotion();
      save({ ...NOTHING, ui: patch });
      changed();
    },
    /** `base` is what a player with nothing stored yet starts from. */
    setPassing(fields: KeptPassing, base: KeptPassing) {
      account = { ...account, passing: { ...(account.passing ?? base), ...fields } };
      save({ ui: {}, passing: fields, base });
      changed();
    },
    setDevice(patch: Partial<Device>) {
      device = { ...device, ...patch };
      write(storage, DEVICE, device);
      changed();
    },
    setMuted(on: boolean) {
      muted = on;
      try {
        storage?.setItem(mute(gameId), on ? "1" : "0");
      } catch {
        // for this page only
      }
      changed();
    },
    subscribe(listener: () => void) {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
  };
}

function writeMotion(storage: Storage | null, motion: Motion) {
  try {
    storage?.setItem(MOTION, motion);
  } catch {
    // for this page only
  }
}

export type Settings = ReturnType<typeof createSettings>;
