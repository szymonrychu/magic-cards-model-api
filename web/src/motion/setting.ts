/** How fast cards move: normal, fast or off. */
export type MotionSetting = "normal" | "fast" | "off";

const KEY = "mcm.motion";
const OWN_MS = 200;
const THEIRS_MS = 600;

export function motionSetting(): MotionSetting {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return "off";
  const stored = localStorage.getItem(KEY);
  if (stored === "normal" || stored === "fast" || stored === "off") return stored;
  // automated tests and agents
  return navigator.webdriver ? "off" : "normal";
}

export function setMotion(setting: MotionSetting): void {
  localStorage.setItem(KEY, setting);
}

export function duration(setting: MotionSetting, theirs: boolean): number {
  if (setting === "off") return 0;
  return (theirs ? THEIRS_MS : OWN_MS) / (setting === "fast" ? 2 : 1);
}
