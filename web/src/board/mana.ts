// CR 106.6: the pool's limited mana is a part of `floating`, not on top of it.
import type { ManaPool } from "../cards/types";

export interface Limit {
  amounts: [string, number][];
  understood: boolean;
  sentence: string;
}

export interface ManaChip {
  colour: string;
  amount: number;
  limit?: Limit;
}

export function manaLimits(pool: ManaPool): Limit[] {
  return (pool.restricted ?? []).flatMap(({ restriction: { text, understood }, amounts }) => {
    const held = Object.entries(amounts).filter(([, amount]) => amount > 0);
    const sentence = understood ? text : `Cannot be used, this limit could not be read: "${text}"`;
    return held.length ? [{ amounts: held, understood, sentence }] : [];
  });
}

export function manaChips(pool: ManaPool): ManaChip[] {
  const limited = manaLimits(pool).flatMap((limit) => limit.amounts.map(([colour, amount]) => ({ colour, amount, limit })));
  return Object.entries(pool.floating).flatMap(([colour, total]) => {
    const own = limited.filter((chip) => chip.colour === colour);
    const free = total - own.reduce((sum, chip) => sum + chip.amount, 0);
    return [...(free > 0 ? [{ colour, amount: free }] : []), ...own];
  });
}
