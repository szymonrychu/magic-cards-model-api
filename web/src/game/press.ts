/** A button never changes meaning under a pressing finger: a click counts only
 * when its press began while the button already meant what it means now. A
 * click with no press (keyboard, script) counts. */
export function pressGuard() {
  let began: string | null = null;
  return {
    press(meaning: string) {
      began = meaning;
    },
    drop() {
      began = null;
    },
    accept(meaning: string) {
      const then = began;
      began = null;
      return then === null || then === meaning;
    },
  };
}
