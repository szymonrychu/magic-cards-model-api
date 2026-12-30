/** The parts of the game view the board draws. Fields marked optional beyond
 * the API's own come with the view additions of the spec and may be absent. */

export interface TargetRefView {
  kind: "card" | "player" | "ability" | "unknown";
  id: string;
  name: string;
}

export interface PermanentStatus {
  token?: boolean;
  is_copy?: boolean;
  goaded_by?: string[];
  monstrous?: boolean;
  saddled?: boolean;
  suspected?: boolean;
  exerted?: boolean;
  class_level?: number;
  unlocked_doors?: string[];
  loyalty_used?: boolean;
}

export interface CardView {
  id: string;
  name: string;
  zone: string;
  card_name?: string | null;
  controller?: string | null;
  owner?: string | null;
  tapped: boolean;
  face_up: boolean;
  type_line?: string | null;
  printed_power?: number | null;
  printed_toughness?: number | null;
  power?: number | null;
  toughness?: number | null;
  counters?: Record<string, number> | null;
  damage?: number | null;
  summoning_sick?: boolean | null;
  keywords?: string[] | null;
  image?: string | null;
  art_crop?: string | null;
  attached_to?: TargetRefView | null;
  choice?: { kind: string; value: string } | null;
  exile_pile?: { marker?: string; linked_permanent_id?: string | null } | null;
  prepared?: boolean | null;
  status?: PermanentStatus | null;
}

export interface PlayerMarks {
  monarch?: boolean;
  citys_blessing?: boolean;
  speed?: number;
  ring_temptations?: number;
  ring_bearer_id?: string;
  dungeon?: { card_id: string; name: string; room: string };
  extra_turns?: number;
}

export interface ManaPool {
  floating: Record<string, number>;
  /** Parts of `floating`, each under one limit. */
  restricted?: { restriction: { text: string; understood: boolean }; amounts: Record<string, number> }[];
}

export interface PlayerView {
  username: string;
  life: number;
  counters: Record<string, number>;
  mana_pool: ManaPool;
  hand_count: number;
  library_count: number;
  graveyard_count: number;
  marks?: PlayerMarks | null;
}

export interface GameView {
  you: string | null;
  players: PlayerView[];
  battlefield: CardView[];
  phased_out?: CardView[] | null;
  exile: CardView[];
  hands: Record<string, CardView[]>;
  /** By who knows: the hidden cards that player has been shown. */
  known_cards?: Record<string, { hand: CardView[] }> | null;
  /** By owner: its hand cards another player knows. */
  hand_known_to_opponents?: Record<string, string[]> | null;
  combat?: { attacks: { attacker: string; defender: string; blockers: string[] }[] } | null;
  step: string;
  first_strike_damage_step?: boolean;
  active_player: string;
  marks?: { day_night?: "day" | "night" } | null;
}
