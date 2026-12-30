import { blocks, type Inline } from "./parse";
import "./prose.css";

const words = (parts: Inline[]) => parts.map((part, i) => (typeof part === "string" ? part : <part.tag key={i}>{words(part.children)}</part.tag>));

/** A model's text: it only ever becomes React text nodes. */
export function Markdown({ text, testId, className = "" }: { text: string; testId?: string; className?: string }) {
  return (
    <div className={`prose ${className}`} data-testid={testId}>
      {blocks(text).map((block, i) => {
        if ("children" in block) return <p key={i}>{block.tag === "h" ? <b>{words(block.children)}</b> : words(block.children)}</p>;
        const items = block.items.map((item, n) => <li key={n}>{words(item)}</li>);
        return block.tag === "ul" ? <ul key={i}>{items}</ul> : <ol key={i} start={block.start}>{items}</ol>;
      })}
    </div>
  );
}
