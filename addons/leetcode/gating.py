import re
from dataclasses import dataclass

from anki.cards import Card, CardId
from anki.collection import Collection, OpChanges
from anki.consts import QUEUE_TYPE_NEW, QUEUE_TYPE_SIBLING_BURIED, QUEUE_TYPE_SUSPENDED

from .notetype import NOTETYPE_NAME

TIER_PATTERN = re.compile(r"^(\d+)-")
UNDO_NAME = "Gate LeetCode cards"


@dataclass(frozen=True)
class Plan:
    bury: list[CardId]
    release: list[CardId]

    def __bool__(self) -> bool:
        return bool(self.bury or self.release)


def _tier(col: Collection, card: Card) -> int | None:
    leaf = col.decks.name(card.did).split("::")[-1]
    match = TIER_PATTERN.match(leaf)
    return int(match.group(1)) if match else None


def plan(col: Collection) -> Plan:
    cards = []
    for card_id in col.find_cards(f'"note:{NOTETYPE_NAME}" is:new'):
        card = col.get_card(card_id)
        tier = _tier(col, card)
        if tier is not None:
            cards.append((card, tier, card.note().tags))

    lowest_pending: dict[str, int] = {}
    for card, tier, tags in cards:
        if card.queue == QUEUE_TYPE_SUSPENDED:
            continue
        for tag in tags:
            lowest_pending[tag] = min(tier, lowest_pending.get(tag, tier))

    bury, release = [], []
    for card, tier, tags in cards:
        blocked = any(lowest_pending.get(tag, tier) < tier for tag in tags)
        if blocked and card.queue == QUEUE_TYPE_NEW:
            bury.append(card.id)
        elif not blocked and card.queue == QUEUE_TYPE_SIBLING_BURIED:
            release.append(card.id)
    return Plan(bury, release)


def apply(col: Collection, changes: Plan) -> None:
    if changes.bury:
        col.sched.bury_cards(changes.bury, manual=False)
    if changes.release:
        col.sched.unbury_cards(changes.release)


def gate(col: Collection) -> OpChanges:
    changes = plan(col)
    if not changes:
        return OpChanges()
    target = col.add_custom_undo_entry(UNDO_NAME)
    apply(col, changes)
    return col.merge_undo_entries(target)


def gate_after_answer(col: Collection) -> None:
    changes = plan(col)
    if not changes:
        return
    target = col.undo_status().last_step
    apply(col, changes)
    col.merge_undo_entries(target)
