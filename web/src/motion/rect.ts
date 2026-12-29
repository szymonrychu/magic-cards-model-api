/** Where an element will lie once any motion of ours on it has ended. */
export const landing = new WeakMap<Element, DOMRect>();

export const settledRect = (element: Element): DOMRect => landing.get(element) ?? element.getBoundingClientRect();
