import re
from dataclasses import dataclass, field

from anki.cards import Card, CardId
from anki.collection import Collection, OpChanges
from anki.consts import CARD_TYPE_NEW, CARD_TYPE_REV, QUEUE_TYPE_NEW, QUEUE_TYPE_SIBLING_BURIED

from .notetype import NOTETYPE_NAME

TIER_PATTERN = re.compile(r"^(\d+)-")
UNDO_NAME = "Gate LeetCode cards"
MEDIUM_TIER = 2


@dataclass(frozen=True)
class Rules:
    prerequisites: dict[str, list[str]] = field(default_factory=dict)
    medium_fraction: float = 0.5


@dataclass(frozen=True)
class Plan:
    bury: list[CardId]
    release: list[CardId]

    def __bool__(self) -> bool:
        return bool(self.bury or self.release)


@dataclass(frozen=True)
class _Entry:
    card: Card
    tier: int
    tags: list[str]


def _tier(col: Collection, card: Card) -> int | None:
    leaf = col.decks.name(card.did).split("::")[-1]
    match = TIER_PATTERN.match(leaf)
    return int(match.group(1)) if match else None


def _depths(prerequisites: dict[str, list[str]]) -> dict[str, int]:
    depths: dict[str, int] = {}

    def depth(tag: str, visiting: frozenset[str]) -> int:
        if tag in depths:
            return depths[tag]
        if tag in visiting:
            return 0
        result = max(
            (depth(prerequisite, visiting | {tag}) + 1 for prerequisite in prerequisites.get(tag, [])),
            default=0,
        )
        depths[tag] = result
        return result

    for tag in prerequisites:
        depth(tag, frozenset())
    return depths


def _primary_tags(tags: list[str], depths: dict[str, int]) -> list[str]:
    deepest = max((depths.get(tag, 0) for tag in tags), default=0)
    return [tag for tag in tags if depths.get(tag, 0) == deepest]


def _entries(col: Collection, depths: dict[str, int]) -> list[_Entry]:
    entries = []
    for card_id in col.find_cards(f'"note:{NOTETYPE_NAME}" -is:suspended'):
        card = col.get_card(card_id)
        tier = _tier(col, card)
        if tier is not None:
            entries.append(_Entry(card, tier, _primary_tags(card.note().tags, depths)))
    return entries


def _ready_categories(entries: list[_Entry], fraction: float) -> set[str]:
    totals: dict[str, int] = {}
    graduated: dict[str, int] = {}
    for entry in entries:
        if entry.tier != MEDIUM_TIER:
            continue
        for tag in entry.tags:
            totals[tag] = totals.get(tag, 0) + 1
            if entry.card.type == CARD_TYPE_REV:
                graduated[tag] = graduated.get(tag, 0) + 1
    return {tag for tag, total in totals.items() if graduated.get(tag, 0) >= fraction * total}


def plan(col: Collection, rules: Rules) -> Plan:
    entries = _entries(col, _depths(rules.prerequisites))
    pending = [entry for entry in entries if entry.card.type == CARD_TYPE_NEW]

    lowest_pending: dict[str, int] = {}
    for entry in pending:
        for tag in entry.tags:
            lowest_pending[tag] = min(entry.tier, lowest_pending.get(tag, entry.tier))

    medium_tags = {tag for entry in entries if entry.tier == MEDIUM_TIER for tag in entry.tags}
    ready = _ready_categories(entries, rules.medium_fraction)

    def locked(tag: str) -> bool:
        return any(
            prerequisite in medium_tags and prerequisite not in ready
            for prerequisite in rules.prerequisites.get(tag, [])
        )

    bury, release = [], []
    for entry in pending:
        blocked = any(lowest_pending.get(tag, entry.tier) < entry.tier or locked(tag) for tag in entry.tags)
        if blocked and entry.card.queue == QUEUE_TYPE_NEW:
            bury.append(entry.card.id)
        elif not blocked and entry.card.queue == QUEUE_TYPE_SIBLING_BURIED:
            release.append(entry.card.id)
    return Plan(bury, release)


def apply(col: Collection, changes: Plan) -> None:
    if changes.bury:
        col.sched.bury_cards(changes.bury, manual=False)
    if changes.release:
        col.sched.unbury_cards(changes.release)


def gate(col: Collection, rules: Rules) -> OpChanges:
    changes = plan(col, rules)
    if not changes:
        return OpChanges()
    target = col.add_custom_undo_entry(UNDO_NAME)
    apply(col, changes)
    return col.merge_undo_entries(target)


def gate_after_answer(col: Collection, rules: Rules) -> None:
    changes = plan(col, rules)
    if not changes:
        return
    target = col.undo_status().last_step
    apply(col, changes)
    col.merge_undo_entries(target)
