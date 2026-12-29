/** Life, turn, phase, power and toughness and the chips stay above the arrow
 * bodies: a copy of each one that is in sight lies over them. */
const SOURCES = [
  "[data-testid=turn]",
  "[data-testid=phase]",
  ".step.is-current",
  ".life",
  ".zone .card-stats b",
  ".zone .chip",
  ".card-count",
].join(", ");

const STYLES = [
  "font-family", "font-size", "font-weight", "font-variant-numeric", "line-height", "letter-spacing", "white-space", "color",
  "background-color", "border-top", "border-right", "border-bottom", "border-left", "border-radius", "padding", "display",
  "align-items", "justify-content", "flex-direction", "text-align",
];

export const plateSources = (root: HTMLElement) => [...root.querySelectorAll<HTMLElement>(SOURCES)];

export function drawPlates(layer: HTMLElement, sources: HTMLElement[], crossed: (r: DOMRect) => boolean) {
  layer.replaceChildren();
  for (const source of sources) {
    const r = source.getBoundingClientRect();
    if (!r.width || !crossed(r)) continue;
    const x = r.x + r.width / 2;
    const y = r.y + r.height / 2;
    // in sight: nothing but its own card or panel lies on it
    const card = source.closest(".card");
    const hit = document.elementFromPoint(x, y);
    if (!hit || (card ? hit.closest(".card") !== card : !source.contains(hit) && !hit.contains(source))) continue;
    const style = getComputedStyle(source);
    const copy = document.createElement("div");
    copy.innerHTML = source.matches(".step") ? source.innerHTML : "";
    if (!source.matches(".step")) copy.textContent = source.textContent;
    for (const name of STYLES) copy.style.setProperty(name, style.getPropertyValue(name));
    if (source.matches("[data-testid=turn], [data-testid=phase]")) copy.style.backgroundColor = "#121715";
    const turned = card?.classList.contains("is-tapped");
    const w = source.offsetWidth;
    const h = source.offsetHeight;
    Object.assign(copy.style, {
      position: "absolute",
      boxSizing: "border-box",
      overflow: "hidden",
      left: `${x - w / 2}px`,
      top: `${y - h / 2}px`,
      width: `${w}px`,
      height: `${h}px`,
      margin: "0",
      transform: turned ? "rotate(90deg)" : "none",
    });
    layer.appendChild(copy);
  }
}
