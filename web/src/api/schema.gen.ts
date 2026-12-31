// Generated from openapi.json by scripts/gen-types.mjs. Do not edit.

export type AbilitySourceView = {
  "id": string | null;
  "name": string;
  "zone": string | null;
};

export type AbilityView = {
  "cost"?: string | null;
  "index": number;
  "is_mana_ability": boolean;
  "loyalty"?: LoyaltyHintView | null;
  "mana": boolean;
  "mana_amount"?: number | null;
  "mana_choice_count"?: number | null;
  "mana_cost_value"?: number | null;
  "mana_options"?: Array<string> | null;
  "modes"?: ModalHintsView | null;
  "needs_x": boolean;
  "restriction"?: RestrictionView | null;
  "targeting": TargetingProfileView;
  "text": string;
};

export type Action = {
  "ability_index"?: number | null;
  "additional_cost_options"?: Array<AdditionalCostOption>;
  "affordable"?: Affordability;
  "alternative_cost"?: string | null;
  "attacker_id"?: string | null;
  "card_id"?: string | null;
  "color_choice_count"?: number;
  "color_options"?: Array<Color>;
  "cost"?: string | null;
  "decision_candidates"?: Array<string>;
  "decision_option"?: string | null;
  "decision_player_candidates"?: Array<string>;
  "decision_seq"?: number | null;
  "defender"?: string | null;
  "door"?: string | null;
  "from_zone"?: Zone | null;
  "keyword"?: string | null;
  "kind": ActionKind;
  "land_face"?: string | null;
  "mana_cost"?: string | null;
  "modes"?: Array<string>;
  "pays_with"?: Array<ManaPlanEntry>;
  "player": string;
  "produces"?: string | null;
  "restriction"?: string | null;
  "restriction_understood"?: boolean | null;
  "rule": string;
  "spell_face"?: string | null;
  "splice_options"?: Array<SpliceOption>;
  "target_slots"?: Array<TargetSlot>;
  "unaffordable_reason"?: string | null;
  "x_range"?: Array<unknown> | null;
};

export type ActionKind = "cast" | "play_land" | "turn_face_up" | "suspend" | "companion" | "foretell" | "plot" | "dredge" | "unlock_door" | "activate" | "activate_mana" | "activate_off_zone" | "declare_attacker" | "declare_blocker" | "pass_priority" | "concede" | "answer_decision";

export type ActionOutcome = {
  "allowed": boolean | null;
  "log_seq"?: number | null;
  "notices"?: Array<Record<string, unknown>>;
  "paused"?: boolean;
  "pending_decision"?: PendingDecisionView | null;
  "reason"?: string | null;
};

export type ActionRow = {
  "ability_index"?: number | null;
  "acting_for"?: string | null;
  "activate_first"?: Array<ManualManaStepView> | null;
  "additional_cost_options"?: Array<AdditionalCostOption>;
  "affordable"?: Affordability;
  "alternative_cost"?: string | null;
  "attacker_id"?: string | null;
  "card_id"?: string | null;
  "color_choice_count"?: number;
  "color_options"?: Array<Color>;
  "cost"?: string | null;
  "decision_candidates"?: Array<string>;
  "decision_option"?: string | null;
  "decision_player_candidates"?: Array<string>;
  "decision_seq"?: number | null;
  "defender"?: string | null;
  "door"?: string | null;
  "from_zone"?: Zone | null;
  "improvise"?: Array<string> | null;
  "keyword"?: string | null;
  "kind": ActionKind | "equip" | "level_up" | "reconfigure";
  "land_face"?: string | null;
  "mana_cost"?: string | null;
  "modes"?: Array<string>;
  "optional_costs"?: Array<OptionalCostView> | null;
  "pays_with"?: Array<ManaPlanEntry>;
  "player": string;
  "printed_cost"?: string | null;
  "printed_produces"?: string | null;
  "produces"?: string | null;
  "restriction"?: string | null;
  "restriction_understood"?: boolean | null;
  "rule": string;
  "spell_face"?: string | null;
  "splice_options"?: Array<SpliceOption>;
  "target_slots"?: Array<TargetSlot>;
  "unaffordable_reason"?: string | null;
  "unattach"?: boolean | null;
  "unreadable_modes"?: Array<UnreadableModeView> | null;
  "x_costs"?: Array<XCostView> | null;
  "x_range"?: Array<unknown> | null;
};

export type ActionTargets = {
  "more_with"?: string | null;
  "note"?: string | null;
  "slots"?: Array<TargetSlotCandidates> | null;
  "understood": boolean;
};

export type ActionWithTargets = {
  "ability_index"?: number | null;
  "acting_for"?: string | null;
  "activate_first"?: Array<ManualManaStepView> | null;
  "additional_cost_options"?: Array<AdditionalCostOption>;
  "affordable"?: Affordability;
  "alternative_cost"?: string | null;
  "attacker_id"?: string | null;
  "card_id"?: string | null;
  "color_choice_count"?: number;
  "color_options"?: Array<Color>;
  "cost"?: string | null;
  "decision_candidates"?: Array<string>;
  "decision_option"?: string | null;
  "decision_player_candidates"?: Array<string>;
  "decision_seq"?: number | null;
  "defender"?: string | null;
  "door"?: string | null;
  "from_zone"?: Zone | null;
  "improvise"?: Array<string> | null;
  "keyword"?: string | null;
  "kind": ActionKind | "equip" | "level_up" | "reconfigure";
  "land_face"?: string | null;
  "mana_cost"?: string | null;
  "modes"?: Array<string>;
  "optional_costs"?: Array<OptionalCostView> | null;
  "pays_with"?: Array<ManaPlanEntry>;
  "player": string;
  "printed_cost"?: string | null;
  "printed_produces"?: string | null;
  "produces"?: string | null;
  "restriction"?: string | null;
  "restriction_understood"?: boolean | null;
  "rule": string;
  "spell_face"?: string | null;
  "splice_options"?: Array<SpliceOption>;
  "target_slots"?: Array<TargetSlot>;
  "targets": ActionTargets;
  "unaffordable_reason"?: string | null;
  "unattach"?: boolean | null;
  "unreadable_modes"?: Array<UnreadableModeView> | null;
  "x_costs"?: Array<XCostView> | null;
  "x_range"?: Array<unknown> | null;
};

export type AdditionalCostHintView = {
  "cost": string;
  "keyword"?: string | null;
  "repeatable"?: boolean;
  "rule": string;
  "understood"?: boolean;
};

export type AdditionalCostOption = {
  "cost": string;
  "keyword": string | null;
  "repeatable"?: boolean;
  "rule": string;
  "understood"?: boolean;
};

export type Affordability = "yes" | "no" | "unknown";

export type AffordancesResponse = {
  "alternative_costs"?: Array<AlternativeCostView> | null;
  "candidates": Array<CandidateView>;
  "division"?: DivisionView | null;
  "error"?: string | null;
  "mandatory_costs"?: Array<MandatoryCostView> | null;
  "maximum"?: number | null;
  "minimum"?: number | null;
  "object_costs"?: ObjectCostsView | null;
  "requirements": Array<TargetRequirementView>;
  "targets_anything": boolean;
  "understood": boolean;
};

export type AgentSettings = {
  "effort"?: "low" | "medium" | "high" | "xhigh" | "max";
  "max_thinking_tokens"?: number | null;
  "model": string;
};

export type AlternativeCostView = {
  "alternative_cost": string;
  "available": boolean;
  "candidates"?: Array<ObjectCostCandidateView>;
  "cost"?: string | null;
  "description": string;
  "index": number;
  "keyword"?: string | null;
  "requires": number;
  "rule": string;
  "source": string;
  "source_name": string;
  "unavailable"?: string | null;
};

export type AttackStateView = {
  "blocked": boolean;
  "defender_kind"?: "player" | "planeswalker" | "battle" | null;
};

export type AutoAnswer = {
  "answer": boolean;
  "name": string;
  "prompt": string;
  "text"?: string | null;
};

export type AutoAnsweredView = {
  "answer": Record<string, unknown>;
  "kind": string;
  "why": string;
};

export type Average = {
  "average": number | null;
  "games": number;
};

export type BlockedCastView = {
  "card_id": string;
  "name": string;
  "reason": string;
  "rule": string;
  "spell_face"?: string | null;
  "zone": string;
};

export type Bucket = {
  "games": number;
  "start": string;
  "wins": number;
};

export type BundledDeckFacts = {
  "colors"?: Array<string>;
  "cover_card"?: string | null;
  "file": string;
  "fingerprint": string;
  "name": string;
  "type"?: string | null;
};

export type BundledDeckFactsResponse = {
  "decks": Array<BundledDeckFacts>;
};

export type CandidateView = {
  "controller"?: string | null;
  "id": string;
  "kind": string;
  "name": string;
  "requirements": Array<number>;
  "zone"?: string | null;
};

export type CardFaceView = {
  "land_face"?: boolean | null;
  "mana_cost"?: string | null;
  "name": string;
  "oracle_text"?: string | null;
  "type_line"?: string | null;
};

export type CardView = {
  "abilities"?: Array<AbilityView> | null;
  "art_crop"?: string | null;
  "attached_to"?: TargetRefView | null;
  "card_name"?: string | null;
  "cast"?: CastHintsView | null;
  "cast_options"?: Array<CastOptionView> | null;
  "choice"?: ChoiceView | null;
  "colors"?: Array<string> | null;
  "controller"?: string | null;
  "counters"?: Record<string, number> | null;
  "damage"?: number | null;
  "exile_pile"?: ExilePileView | null;
  "face_up": boolean;
  "faces"?: Array<CardFaceView> | null;
  "id": string;
  "image"?: string | null;
  "keywords"?: Array<string> | null;
  "mana_cost"?: string | null;
  "mana_value"?: number | null;
  "name": string;
  "oracle_text"?: string | null;
  "owner"?: string | null;
  "power"?: number | null;
  "prepared"?: boolean | null;
  "printed_power"?: number | null;
  "printed_toughness"?: number | null;
  "printed_type_line"?: string | null;
  "small_image"?: string | null;
  "special_actions"?: SpecialActionsView | null;
  "status"?: PermanentStatusView | null;
  "summoning_sick"?: boolean | null;
  "tapped": boolean;
  "target_refs"?: Array<TargetRefView> | null;
  "targets"?: Array<string> | null;
  "toughness"?: number | null;
  "type_line"?: string | null;
  "x_value"?: number | null;
  "zone": string;
};

export type CastChoicesView = {
  "beheld_type"?: string | null;
  "blight_paid"?: boolean | null;
  "casualty_paid"?: number | null;
  "conspire_paid"?: number | null;
  "gift_promised_to"?: string | null;
  "keyword"?: string | null;
  "kicked"?: number | null;
  "offspring_paid"?: boolean | null;
  "replicated"?: number | null;
  "teamwork_paid"?: boolean | null;
  "waterbend_paid"?: boolean | null;
};

export type CastHintsView = {
  "additional_costs"?: Array<AdditionalCostHintView> | null;
  "mana_cost"?: string | null;
  "modes"?: ModalHintsView | null;
  "needs_x": boolean;
  "object_costs"?: Array<ObjectCostHintView> | null;
  "spell_faces"?: Array<SpellFaceHintView> | null;
  "targeting": TargetingProfileView;
};

export type CastOptionView = {
  "alternative_cost"?: string | null;
  "cost": string | null;
  "granted_by"?: string | null;
  "keyword": string | null;
  "pays_mana_cost": boolean;
  "rule": string;
  "usable_now": boolean;
  "why_not": string | null;
};

export type ChoiceView = {
  "kind": string;
  "value": string;
};

export type Color = "W" | "U" | "B" | "R" | "G" | "C";

export type CombatAttackView = {
  "attacker": string;
  "blockers": Array<string>;
  "defender": string;
};

export type CombatView = {
  "attack_states"?: Array<AttackStateView> | null;
  "attacks": Array<CombatAttackView>;
};

export type ContentsCardView = {
  "abilities"?: Array<AbilityView> | null;
  "art_crop"?: string | null;
  "attached_to"?: TargetRefView | null;
  "card_name"?: string | null;
  "cast"?: CastHintsView | null;
  "cast_options"?: Array<CastOptionView> | null;
  "choice"?: ChoiceView | null;
  "colors"?: Array<string> | null;
  "controller"?: string | null;
  "counters"?: Record<string, number> | null;
  "damage"?: number | null;
  "exile_pile"?: ExilePileView | null;
  "face_up": boolean;
  "faces"?: Array<CardFaceView> | null;
  "id"?: string | null;
  "image"?: string | null;
  "keywords"?: Array<string> | null;
  "mana_cost"?: string | null;
  "mana_value"?: number | null;
  "name": string;
  "oracle_text"?: string | null;
  "owner"?: string | null;
  "power"?: number | null;
  "prepared"?: boolean | null;
  "printed_power"?: number | null;
  "printed_toughness"?: number | null;
  "printed_type_line"?: string | null;
  "small_image"?: string | null;
  "special_actions"?: SpecialActionsView | null;
  "status"?: PermanentStatusView | null;
  "summoning_sick"?: boolean | null;
  "tapped": boolean;
  "target_refs"?: Array<TargetRefView> | null;
  "targets"?: Array<string> | null;
  "toughness"?: number | null;
  "type_line"?: string | null;
  "x_value"?: number | null;
  "zone": string;
};

export type ContentsEntryView = {
  "card": ContentsCardView;
  "count": number;
};

export type ConvokeCostView = {
  "candidates": Array<ObjectCostCandidateView>;
  "rule": string;
};

export type CostObjectView = {
  "id": string;
  "name": string;
};

export type CrewCostView = {
  "candidates": Array<ObjectCostCandidateView>;
  "number": number;
  "rule": string;
};

export type CyclingEntry = {
  "cost": string;
  "index": number;
  "keyword": string;
  "sacrifice"?: CyclingSacrificeView | null;
};

export type CyclingSacrificeView = {
  "candidates": Array<CostObjectView>;
  "count": number;
};

export type DecideForcedResponse = {
  "accepted"?: boolean | null;
  "auto_answered"?: AutoAnsweredView | null;
  "forced": boolean;
  "log_seq"?: number | null;
  "notices"?: Array<Record<string, unknown>>;
  "paused"?: boolean;
  "pending_decision"?: PendingDecisionView | null;
  "reason"?: string | null;
};

export type DecideResponse = {
  "accepted": boolean;
  "log_seq"?: number | null;
  "notices"?: Array<Record<string, unknown>>;
  "paused"?: boolean;
  "pending_decision"?: PendingDecisionView | null;
  "reason"?: string | null;
};

export type DecisionAbilityView = {
  "controller"?: string | null;
  "id": string;
  "kind"?: "ability";
  "name": string;
  "source_card_id"?: string | null;
  "target_refs"?: Array<TargetRefView> | null;
  "targets"?: Array<string> | null;
  "text": string;
  "zone"?: string | null;
};

export type DeckProblem = {
  "card"?: string | null;
  "message": string;
};

export type DeckSupportClause = {
  "outcome": string;
  "reason": string;
  "text": string;
};

export type DeckSupportWarning = {
  "card": string;
  "clauses": Array<DeckSupportClause>;
  "status": "silent" | "notice" | "unaudited";
};

export type DeckTally = {
  "deck": string | null;
  "games": number;
  "name": string | null;
  "wins": number;
};

export type DeckValidation = {
  "errors": Array<DeckProblem>;
  "mainboard_size"?: number | null;
  "sideboard_size"?: number | null;
  "support_warnings"?: Array<DeckSupportWarning>;
  "valid": boolean;
  "warnings": Array<DeckProblem>;
};

export type DelveCostView = {
  "candidates": Array<ObjectCostCandidateView>;
  "rule": string;
};

export type DivisionView = {
  "amount"?: number | null;
  "amount_from"?: "x" | "count" | "source_power" | null;
  "doubled_if_x_at_least"?: number | null;
  "what": string;
};

export type DungeonMarkView = {
  "card_id": string;
  "name": string;
  "room": string;
};

export type ExilePileView = {
  "linked_permanent_id"?: string | null;
  "marker": string;
  "owner"?: string | null;
  "turn_exiled"?: number | null;
};

export type GameLogResponse = {
  "last_seq": number;
  "log": Array<Record<string, unknown>>;
  "omitted"?: number | null;
};

export type GameMarksView = {
  "day_night"?: "day" | "night" | null;
};

export type GameStateView = {
  "active_player"?: string | null;
  "battlefield": Array<CardView>;
  "combat": CombatView;
  "command": Array<CardView>;
  "conceded": Array<string>;
  "deciding_for"?: Array<string> | null;
  "decklists"?: Record<string, string> | null;
  "drawn": boolean;
  "exile": Array<CardView>;
  "exile_pile": Array<CardView>;
  "first_strike_damage_step"?: boolean;
  "game_id": string;
  "graveyards": Record<string, Array<CardView>>;
  "hand_known_to_opponents"?: Record<string, Array<string>> | null;
  "hands": Record<string, Array<CardView>>;
  "known_cards"?: Record<string, KnownCardsView> | null;
  "last_event"?: number | null;
  "libraries"?: Record<string, Array<CardView>> | null;
  "library_contents"?: Record<string, Array<ContentsEntryView>> | null;
  "losers": Array<string>;
  "marks"?: GameMarksView | null;
  "pending_decision"?: PendingDecisionView | null;
  "phase"?: string | null;
  "phased_out"?: Array<CardView> | null;
  "play_permissions": Record<string, Array<PlayPermissionView>>;
  "player_control"?: Record<string, string> | null;
  "players": Array<PlayerView>;
  "pregame"?: PregameView | null;
  "priority_holder"?: string | null;
  "sideboard_contents"?: Record<string, Array<ContentsEntryView>> | null;
  "sideboards"?: Record<string, Array<CardView>> | null;
  "stack": Array<StackSpellView | StackAbilityView>;
  "step": string;
  "turn_number"?: number | null;
  "turns_taken"?: number | null;
  "undo"?: Record<string, UndoView> | null;
  "winner"?: string | null;
  "you"?: string | null;
};

export type ImproviseCostView = {
  "candidates": Array<ObjectCostCandidateView>;
  "rule": string;
};

export type KnownCardsView = {
  "hand": Array<CardView>;
  "library": Array<KnownLibraryCardView>;
  "sideboard": Array<CardView>;
};

export type KnownLibraryCardView = {
  "card": CardView;
  "index_from_top": number;
  "source"?: string | null;
};

export type LegalActionsResponse = {
  "actions": Array<ActionWithTargets | ActionRow | Action>;
  "last_seq"?: number;
  "not_now"?: Array<BlockedCastView>;
};

export type LobbyGameSummary = {
  "active_player"?: string | null;
  "advisors"?: Record<string, string>;
  "agents": Record<string, AgentSettings>;
  "created_at"?: string | null;
  "decks"?: Record<string, string>;
  "game_id": string;
  "is_over": boolean;
  "phase"?: string | null;
  "players": Array<string>;
  "post_game_work"?: boolean;
  "recorded_ending"?: number | null;
  "seats": Record<string, string>;
  "turn_number"?: number | null;
  "unloadable"?: string | null;
};

export type LobbyGamesResponse = {
  "games": Array<LobbyGameSummary>;
};

export type LoyaltyHintView = {
  "amount"?: number | null;
  "amount_from"?: "x" | null;
  "label": string;
};

export type ManaPlanEntry = Record<string, unknown>;

export type ManaPoolView = {
  "floating": Record<string, number>;
  "restricted": Array<RestrictedManaView>;
  "snow": Record<string, number>;
  "spend_effects": Array<SpendEffectManaView>;
};

export type MandatoryCostView = {
  "candidates": Array<ObjectCostCandidateView>;
  "choice_group"?: number | null;
  "count_is_x"?: boolean;
  "description": string;
  "key"?: string | null;
  "kind": string;
  "maximum": number;
  "minimum": number;
  "or_pay"?: string | null;
};

export type ManualManaStepView = {
  "ability_index": number;
  "adds": string;
  "card_id": string;
  "color"?: string | null;
  "cost"?: string | null;
  "name": string;
};

export type MatchGameView = {
  "game_id": string;
  "game_number": number;
  "outcome": "won" | "lost" | "drawn" | "abandoned" | null;
  "turns": number | null;
};

export type MatchReview = {
  "failed": boolean;
  "game_id": string;
  "game_number": number;
  "text": string | null;
};

export type MatchSummary = {
  "ai": boolean;
  "best_of": number;
  "created_at": string;
  "deck": ResultDeck;
  "draws": number;
  "finished_at": string | null;
  "games": Array<MatchGameView>;
  "losses": number;
  "match_id": string;
  "opponent": string;
  "opponent_deck": ResultDeck;
  "player": string;
  "status": "playing" | "between" | "won" | "lost" | "abandoned";
  "wins": number;
};

export type MatchTally = {
  "matches": number;
  "wins": number;
};

export type MatchView = {
  "advisor_uid": string | null;
  "ai": boolean;
  "ai_answer": "awaited" | "arrived" | "fallback" | null;
  "best_of": number;
  "chooser": string | null;
  "created_at": string;
  "deck": ResultDeck;
  "decklist": string | null;
  "draws": number;
  "finished_at": string | null;
  "game_id": string | null;
  "games": Array<MatchGameView>;
  "losses": number;
  "match_id": string;
  "next_game_number": number | null;
  "on_the_play": boolean | null;
  "opponent": string;
  "opponent_deck": ResultDeck;
  "opponent_on_the_play": boolean | null;
  "player": string;
  "registered_decklist": string;
  "seat_uid": string | null;
  "status": "playing" | "between" | "won" | "lost" | "abandoned";
  "wins": number;
};

export type MatchesResponse = {
  "matches": Array<MatchSummary>;
};

export type Matchup = {
  "deck": string | null;
  "games": number;
  "opponent_deck": string | null;
  "wins": number;
};

export type ModalHintsView = {
  "entwine_cost"?: string | null;
  "escalate_cost"?: string | null;
  "instruction": string;
  "maximum": number;
  "minimum": number;
  "options": Array<ModeOptionView>;
  "repeatable": boolean;
  "understood": boolean;
};

export type ModeChoiceView = {
  "number": number;
  "text"?: string | null;
};

export type ModeOptionView = {
  "notice"?: string | null;
  "number": number;
  "text": string;
  "understood"?: boolean;
};

export type ModelTally = {
  "effort": string | null;
  "games": number;
  "model": string;
  "wins": number;
};

export type NewUiGameResponse = {
  "admin_key"?: string | null;
  "advisor_uids"?: Record<string, string>;
  "agents": Record<string, AgentSettings>;
  "ai_players": Array<string>;
  "game_id": string;
  "seat_uids": Record<string, string>;
  "support_warnings"?: Record<string, Array<DeckSupportWarning>>;
};

export type ObjectCostCandidateView = {
  "controller"?: string | null;
  "id": string;
  "kind": string;
  "name": string;
  "pays"?: string | null;
  "power"?: number | null;
  "zone"?: string | null;
};

export type ObjectCostHintView = {
  "keyword": string;
  "rule": string;
};

export type ObjectCostsView = {
  "convoke"?: ConvokeCostView | null;
  "crew"?: CrewCostView | null;
  "delve"?: DelveCostView | null;
  "improvise"?: ImproviseCostView | null;
  "station"?: StationCostView | null;
};

export type OneTimeStop = {
  "object_id"?: string | null;
  "side"?: string | null;
  "step"?: string | null;
};

export type OpeningHandOptionView = {
  "card_id": string;
  "prompt": string;
  "source": string;
};

export type OptionalCostView = {
  "affordable": string;
  "cost"?: string | null;
  "keyword"?: string | null;
  "repeatable": boolean;
  "rule": string;
  "unaffordable_reason"?: string | null;
  "understood"?: boolean;
};

export type Overall = {
  "draws": number;
  "games": number;
  "high": number | null;
  "low": number | null;
  "wins": number;
};

export type OwnDeck = {
  "colors"?: Array<string>;
  "cover_card"?: string | null;
  "created_at": string;
  "errors": Array<DeckProblem>;
  "fingerprint": string;
  "id": string;
  "mainboard_size"?: number | null;
  "name": string;
  "sideboard_size"?: number | null;
  "support_warnings"?: Array<DeckSupportWarning>;
  "text"?: string | null;
  "type"?: string | null;
  "updated_at": string;
  "valid": boolean;
  "warnings": Array<DeckProblem>;
};

export type OwnDecksResponse = {
  "decks": Array<OwnDeck>;
};

export type PassingRun = {
  "passes": number;
  "until": string;
};

export type PassingSettings = {
  "ask_blockers": boolean;
  "at_own_attack": boolean;
  "auto_answers": Array<Record<string, unknown>>;
  "auto_forced": boolean;
  "auto_pass_nothing": boolean;
  "keep_priority": boolean;
  "on_stack": boolean;
  "order_identical_triggers": boolean;
  "skip_idle_stops": boolean;
  "stops": Record<string, string>;
  "yields": Array<Record<string, string | null>>;
};

export type PassingUpdate = {
  "ask_blockers"?: boolean | null;
  "at_own_attack"?: boolean | null;
  "auto_answers"?: Array<AutoAnswer> | null;
  "auto_forced"?: boolean | null;
  "auto_pass_nothing"?: boolean | null;
  "keep_next"?: boolean | null;
  "keep_priority"?: boolean | null;
  "on_stack"?: boolean | null;
  "order_identical_triggers"?: boolean | null;
  "skip_idle_stops"?: boolean | null;
  "stop_before"?: string | null;
  "stop_before_on"?: boolean;
  "stops"?: Record<string, "mine" | "theirs" | "both"> | null;
  "yields"?: Array<Yield> | null;
};

export type PassingView = {
  "active": boolean;
  "one_time_stops": Array<OneTimeStop>;
  "run": PassingRun | null;
  "seq": number;
  "server_answers": boolean;
  "settings": PassingSettings;
  "stopped_because": string | null;
};

export type PastGame = {
  "ai_effort": string | null;
  "ai_model": string | null;
  "deck": ResultDeck;
  "finished_at": string;
  "game_id": string;
  "game_number": number | null;
  "match": PastMatch | null;
  "match_id": string | null;
  "minutes": number | null;
  "on_the_play": boolean | null;
  "opponent": string;
  "opponent_deck": ResultDeck;
  "outcome": "won" | "lost" | "drawn" | "abandoned";
  "player": string;
  "turns": number | null;
};

export type PastGameSetup = {
  "buddy": boolean | null;
  "closed": string | null;
  "decklist": string | null;
  "opponent": string;
  "opponent_ai": boolean;
  "opponent_decklist": string | null;
  "player": string;
};

export type PastGamesResponse = {
  "decks": Array<ResultDeck>;
  "opponent_decks": Array<ResultDeck>;
  "results": Array<PastGame>;
  "total": number;
};

export type PastMatch = {
  "best_of": number;
  "losses": number;
  "status": "running" | "finished" | "abandoned";
  "wins": number;
};

export type PendingDecisionView = {
  "affirmative_is_legal"?: boolean | null;
  "amount"?: number | null;
  "answer_field"?: string | null;
  "answer_with"?: string | null;
  "card_details"?: Array<CardView | DecisionAbilityView> | null;
  "card_labels"?: Array<string> | null;
  "cards"?: Array<string> | null;
  "default_cards"?: Array<string> | null;
  "default_may"?: boolean | null;
  "exact"?: boolean | null;
  "generation"?: number | null;
  "kept_label"?: string | null;
  "kind": string;
  "lethal_damage"?: Array<number> | null;
  "mana_sources"?: Array<string> | null;
  "moved_label"?: string | null;
  "options"?: Array<string> | null;
  "player": string;
  "players"?: Array<string> | null;
  "prompt": string;
  "quality"?: string | null;
  "source"?: string | null;
  "source_card_id"?: string | null;
  "target_maximum"?: number | null;
  "target_minimum"?: number | null;
  "targets"?: Array<TargetRef> | null;
  "trample"?: boolean | null;
};

export type PermanentStatusView = {
  "class_level"?: number | null;
  "exerted"?: boolean | null;
  "goaded_by"?: Array<string> | null;
  "is_copy"?: boolean | null;
  "loyalty_used"?: boolean | null;
  "monstrous"?: boolean | null;
  "saddled"?: boolean | null;
  "suspected"?: boolean | null;
  "token"?: boolean | null;
  "unlocked_doors"?: Array<string> | null;
};

export type Places = {
  "minutes"?: number | null;
  "places"?: number | null;
  "reason"?: "full" | "no_buddy" | "weekly_limit" | null;
  "resets_at"?: string | null;
  "running"?: number | null;
  "turn"?: number | null;
};

export type PlayPermissionView = {
  "action": string;
  "card": CardView;
  "expired": boolean;
  "expires": string;
  "from_zone": string;
  "granted_by": string;
  "granted_step"?: string | null;
  "immediate": boolean;
  "pays_mana_cost": boolean;
  "rule": string;
  "until_end_of_turn": boolean;
  "usable_now": boolean;
  "why_not"?: string | null;
};

export type PlayerMarksView = {
  "citys_blessing"?: boolean | null;
  "dungeon"?: DungeonMarkView | null;
  "extra_turns"?: number | null;
  "monarch"?: boolean | null;
  "ring_bearer_id"?: string | null;
  "ring_temptations"?: number | null;
  "speed"?: number | null;
};

export type PlayerView = {
  "counters": Record<string, number>;
  "decisions_made_by"?: string | null;
  "graveyard_count": number;
  "hand_count": number;
  "land_allowance"?: number | null;
  "lands_played"?: number | null;
  "library_count": number;
  "life": number;
  "mana_pool": ManaPoolView;
  "marks"?: PlayerMarksView | null;
  "maximum_hand_size": number;
  "own_turns_taken"?: number | null;
  "sideboard_count": number;
  "starting_life"?: number | null;
  "username": string;
};

export type PregameStallView = {
  "kind": string;
  "player": string;
  "reason": string;
  "text": string;
};

export type PregameView = {
  "awaiting_mulligan": Array<string>;
  "can_mulligan": Record<string, boolean>;
  "cards_to_bottom": Record<string, number>;
  "hand_kept": Record<string, boolean>;
  "mulligans_taken": Record<string, number>;
  "opening_hand_actor"?: string | null;
  "opening_hand_notices": Record<string, Array<string>>;
  "opening_hand_options": Record<string, Array<OpeningHandOptionView>>;
  "stalled"?: Array<PregameStallView>;
  "step": string;
};

export type RestrictedManaView = {
  "amounts": Record<string, number>;
  "restriction": RestrictionView;
};

export type RestrictionView = {
  "text": string;
  "understood": boolean;
};

export type ResultDeck = {
  "deck": string | null;
  "name": string | null;
};

export type RunRequest = {
  "expected_seq"?: number | null;
  "side"?: "mine" | "theirs" | "both";
  "step"?: "upkeep" | "draw" | "precombat_main" | "beginning_of_combat" | "declare_attackers" | "declare_blockers" | "first_strike_damage" | "combat_damage" | "end_of_combat" | "postcombat_main" | "end_step" | null;
  "this_turn"?: boolean;
  "until": "something" | "end_of_turn" | "my_turn" | "stack_empty" | "step" | "yield_turn";
};

export type SeatPair = {
  "effort": string;
  "model": string;
};

export type SeatPairsResponse = {
  "pairs": Array<SeatPair>;
  "practice"?: boolean;
  "sessions": boolean;
};

export type SpecialActionEntry = {
  "cost": string;
  "time_counters"?: number | null;
  "x_minimum"?: number | null;
};

export type SpecialActionsView = {
  "cycling"?: Array<CyclingEntry> | null;
  "foretell"?: SpecialActionEntry | null;
  "plot"?: SpecialActionEntry | null;
  "suspend"?: SpecialActionEntry | null;
};

export type SpellFaceHintView = {
  "mana_cost"?: string | null;
  "name": string;
  "needs_x"?: boolean;
  "spell_face"?: string | null;
  "type_line"?: string | null;
};

export type SpendEffectManaView = {
  "amounts": Record<string, number>;
  "text": string;
};

export type SpliceOption = {
  "card_id": string;
  "cost": string;
};

export type StackAbilityView = {
  "activation"?: "activated" | "triggered" | null;
  "controller"?: string | null;
  "id": string;
  "kind"?: "ability";
  "modes"?: Array<ModeChoiceView> | null;
  "name": string;
  "source"?: AbilitySourceView | null;
  "target_refs": Array<TargetRefView>;
  "target_states"?: Array<TargetStateView> | null;
  "targets": Array<string>;
  "text": string;
  "x_value"?: number | null;
  "zone"?: "stack";
};

export type StackSpellView = {
  "abilities"?: Array<AbilityView> | null;
  "art_crop"?: string | null;
  "attached_to"?: TargetRefView | null;
  "card_name"?: string | null;
  "cast"?: CastHintsView | null;
  "cast_choices"?: CastChoicesView | null;
  "cast_options"?: Array<CastOptionView> | null;
  "choice"?: ChoiceView | null;
  "colors"?: Array<string> | null;
  "controller"?: string | null;
  "counters"?: Record<string, number> | null;
  "damage"?: number | null;
  "exile_pile"?: ExilePileView | null;
  "face_up": boolean;
  "faces"?: Array<CardFaceView> | null;
  "id": string;
  "image"?: string | null;
  "is_copy"?: boolean | null;
  "keywords"?: Array<string> | null;
  "kind"?: "spell";
  "mana_cost"?: string | null;
  "mana_value"?: number | null;
  "modes"?: Array<ModeChoiceView> | null;
  "name": string;
  "oracle_text"?: string | null;
  "owner"?: string | null;
  "power"?: number | null;
  "prepared"?: boolean | null;
  "printed_power"?: number | null;
  "printed_toughness"?: number | null;
  "printed_type_line"?: string | null;
  "small_image"?: string | null;
  "special_actions"?: SpecialActionsView | null;
  "status"?: PermanentStatusView | null;
  "summoning_sick"?: boolean | null;
  "tapped": boolean;
  "target_refs"?: Array<TargetRefView> | null;
  "target_states"?: Array<TargetStateView> | null;
  "targets"?: Array<string> | null;
  "toughness"?: number | null;
  "type_line"?: string | null;
  "x_value"?: number | null;
  "zone": string;
};

export type StationCostView = {
  "candidates": Array<ObjectCostCandidateView>;
  "rule": string;
};

export type StatisticsResponse = {
  "by_deck": Array<DeckTally>;
  "by_model": Array<ModelTally>;
  "by_opponent_deck": Array<DeckTally>;
  "matches": MatchTally;
  "matchups": Array<Matchup>;
  "minutes": Average;
  "on_the_draw": Tally;
  "on_the_play": Tally;
  "over_time": Array<Bucket>;
  "overall": Overall;
  "turns": Average;
};

export type Tally = {
  "games": number;
  "wins": number;
};

export type TargetRef = {
  "id": string;
  "kind": "card" | "player";
};

export type TargetRefView = {
  "id": string;
  "kind": "card" | "player" | "ability" | "unknown";
  "name": string;
};

export type TargetRequirementView = {
  "count"?: number | null;
  "minimum"?: number | null;
  "mode"?: number | null;
  "mode_text"?: string | null;
  "phrase": string;
  "unbounded"?: boolean | null;
  "variable_count"?: boolean | null;
};

export type TargetSlot = {
  "candidates"?: Array<string>;
  "maximum": number | null;
  "minimum": number;
  "phrase": string;
  "player_candidates"?: Array<string>;
};

export type TargetSlotCandidates = {
  "candidates"?: Array<string> | null;
  "count": number;
  "slot": number;
  "truncated"?: number | null;
};

export type TargetStateView = {
  "amount"?: number | null;
  "legal": boolean;
  "owner": string | null;
  "zone": string | null;
};

export type TargetingProfileView = {
  "division"?: DivisionView | null;
  "maximum"?: number | null;
  "minimum"?: number | null;
  "requirements": Array<TargetRequirementView>;
  "targets_anything": boolean;
  "understood": boolean;
};

export type UndoView = {
  "cancel": boolean;
  "permanents": Array<string>;
  "player": string;
};

export type UnreadableModeView = {
  "mode_number": number;
  "notice": string;
  "text": string;
};

export type XCostView = {
  "cost"?: string | null;
  "mana_cost"?: string | null;
  "x": number;
};

export type Yield = {
  "controller": string;
  "name": string;
  "text"?: string | null;
};

export type Zone = "library" | "hand" | "battlefield" | "graveyard" | "stack" | "exile" | "command" | "ante" | "sideboard";
