/** The markdown a model writes a review in, as data; the rest stays as written. Pure. */
export type Inline = string | { tag: "b" | "i"; children: Inline[] };
export type Block = { tag: "p" | "h"; children: Inline[] } | { tag: "ul" | "ol"; start: number; items: Inline[][] };

const MARKED = /\*\*(?!\s)([\s\S]+?)(?<!\s)\*\*|(?<![\w*])\*(?![\s*])([^*\n]+?)(?<![\s*])\*(?![\w*])|(?<!\w)_(?![\s_])([^_\n]+?)(?<![\s_])_(?!\w)/g;

export function inline(text: string): Inline[] {
  const out: Inline[] = [];
  let done = 0;
  for (const found of text.matchAll(MARKED)) {
    if (found.index > done) out.push(text.slice(done, found.index));
    out.push({ tag: found[1] ? "b" : "i", children: inline(found[1] ?? found[2] ?? found[3]) });
    done = found.index + found[0].length;
  }
  if (done < text.length) out.push(text.slice(done));
  return out;
}

export function blocks(text: string): Block[] {
  const found: { tag: Block["tag"]; start: number; parts: string[] }[] = [];
  let open = false;
  for (const line of text.split(/\r?\n/)) {
    const heading = /^#{1,6}\s+(.*)/.exec(line);
    const item = /^\s*(?:[-*]|(\d+)[.)])\s+(.*)/.exec(line);
    const last = open ? found.at(-1) : undefined;
    const list = item ? (item[1] ? "ol" : "ul") : null;
    // as in markdown, only "1." may start a list in the middle of a paragraph
    if (heading) found.push({ tag: "h", start: 1, parts: [heading[1]] });
    else if (item && !(last?.tag === "p" && item[1] && item[1] !== "1")) {
      if (last?.tag === list) last.parts.push(item[2]);
      else found.push({ tag: list!, start: Number(item[1] ?? 1), parts: [item[2]] });
    } else if (!line.trim()) void 0;
    else if (last?.tag === "p") last.parts[0] += `\n${line}`;
    else if (last) last.parts[last.parts.length - 1] += ` ${line.trim()}`;
    else found.push({ tag: "p", start: 1, parts: [line] });
    open = !heading && !!line.trim();
  }
  return found.map(({ tag, start, parts }) => (tag === "p" || tag === "h" ? { tag, children: inline(parts[0]) } : { tag, start, items: parts.map(inline) }));
}
