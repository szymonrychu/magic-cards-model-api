/** How fast cards move: normal, fast or off. */
export type MotionSetting = "normal" | "fast" | "off";

const KEY = "mcm.motion";
/** A check that is about motion sets this to move in an automated browser. */
const ASKED = "mcm.motion.automated";
const OWN_MS = 200;
const THEIRS_MS = 600;

export function motionSetting(): MotionSetting {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return "off";
  // automated tests and agents, whatever the player's stored setting says
  if (navigator.webdriver && !localStorage.getItem(ASKED)) return "off";
  const stored = localStorage.getItem(KEY);
  return stored === "fast" || stored === "off" ? stored : "normal";
}

export function setMotion(setting: MotionSetting): void {
  localStorage.setItem(KEY, setting);
}

export function duration(setting: MotionSetting, theirs: boolean): number {
  if (setting === "off") return 0;
  return (theirs ? THEIRS_MS : OWN_MS) / (setting === "fast" ? 2 : 1);
}
