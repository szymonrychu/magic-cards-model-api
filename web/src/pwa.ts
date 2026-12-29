/** Touch screens only, as the old page did: registers `public/sw.js`. */
export function registerWorker(): void {
  if (!matchMedia("(pointer: coarse)").matches || !navigator.serviceWorker) return;
  navigator.serviceWorker.register("/sw.js").catch((e: Error) => console.error(`could not install the app: ${e.message}`));
}
