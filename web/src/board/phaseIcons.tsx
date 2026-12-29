/* Phase glyphs from phase-rs/phase, client/src/components/controls/phaseIcons.tsx
 * (MIT or Apache-2.0), geometry adapted there from Tabler Icons (MIT).
 * See phaseIcons.NOTICE.txt. */

const BOX = "M3 5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-14a2 2 0 0 1-2-2v-14";

export interface Step {
  id: string;
  name: string;
  /** Nobody gets priority in it, so it cannot be stopped at. */
  noStop?: boolean;
  paths: string[];
}

export const STEPS: Step[] = [
  { id: "untap", name: "Untap", noStop: true, paths: ["M4.05 11a8 8 0 1 1 .5 4m-.5 5v-5h5"] },
  {
    id: "upkeep",
    name: "Upkeep",
    paths: [
      "M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 0 0 2.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 0 0 1.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 0 0-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 0 0-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 0 0-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 0 0-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 0 0 1.066-2.573c-.94-1.543.826-3.31 2.37-2.37c1 .608 2.296.07 2.572-1.065",
      "M9 12a3 3 0 1 0 6 0a3 3 0 0 0-6 0",
    ],
  },
  {
    id: "draw",
    name: "Draw",
    paths: ["M19 5v14a2 2 0 0 1-2 2h-10a2 2 0 0 1-2-2v-14a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2", "M12 16l-3-4l3-4l3 4l-3 4"],
  },
  { id: "precombat_main", name: "Main 1", paths: [BOX, "M10 10l2-2v8"] },
  {
    id: "beginning_of_combat",
    name: "Combat",
    paths: ["M21 3v5l-11 9l-4 4l-3-3l4-4l9-11l5 0", "M5 13l6 6", "M14.32 17.32l3.68 3.68l3-3l-3.365-3.365", "M10 5.5l-2-2.5h-5v5l3 2.5"],
  },
  { id: "declare_attackers", name: "Attack", paths: ["M20 4v5l-9 7l-4 4l-3-3l4-4l7-9l5 0", "M6.5 11.5l6 6"] },
  { id: "declare_blockers", name: "Block", paths: ["M12 3l7 2.5v5.5c0 5.5-7 9-7 9s-7-3.5-7-9v-5.5l7-2.5"] },
  {
    id: "combat_damage",
    name: "Damage",
    paths: [
      "M12 10.941c2.333-3.308.167-7.823-1-8.941c0 3.395-2.235 5.299-3.667 6.706c-1.43 1.408-2.333 3.294-2.333 5.588c0 3.704 3.134 6.706 7 6.706c3.866 0 7-3.002 7-6.706c0-1.712-1.232-4.403-2.333-5.588c-2.084 3.353-3.257 3.353-4.667 2.235",
    ],
  },
  { id: "end_of_combat", name: "End combat", paths: ["M5 14h14l-4.5-4.5l4.5-4.5h-14v16"] },
  {
    id: "postcombat_main",
    name: "Main 2",
    paths: [BOX, "M10 8h3a1 1 0 0 1 1 1v2a1 1 0 0 1-1 1h-2a1 1 0 0 0-1 1v2a1 1 0 0 0 1 1h3"],
  },
  { id: "end_step", name: "End step", paths: ["M7 3h10M7 21h10M8 3v3l4 4l4-4V3M8 21v-3l4-4l4 4v3"] },
  {
    id: "cleanup",
    name: "Cleanup",
    noStop: true,
    paths: ["M3 21v-4a4 4 0 1 1 4 4h-4", "M21 3a16 16 0 0 0-12.8 10.2", "M21 3a16 16 0 0 1-10.2 12.8", "M10.6 9a9 9 0 0 1 4.4 4.4"],
  },
];

export function PhaseIcon({ paths }: { paths: string[] }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {paths.map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}
