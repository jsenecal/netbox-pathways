"""netbox-branching support.

netbox-branching is optional: register_branching_support() does nothing when
it is not installed.

It only replicates models it recognises as branchable. The auto-created
through table of the symmetric ``CableSegment.lashed_with`` many-to-many is
not a NetBox model, so branching cannot classify it on its own and branch
provisioning fails on it. ``lashed_with_resolver`` claims that one table and
leaves every other model to branching's default rules.

A squash merge replays one net change per object, ordered by foreign keys
only. ``order_renumbered_segments`` adds the order cable segments need when
their sequences moved.

Changes also replay in orders in which a change is not valid yet: a revert
puts a pathway back before the structure it hangs from, and a squash merge can
route a cable before its terminations exist. ``current_replay`` tells the
models that such an operation is running, so they can put these checks off to
its end; see ``Replay``.
"""

from contextvars import ContextVar
from dataclasses import dataclass, field

LASHED_WITH_THROUGH = "netbox_pathways.cablesegment_lashed_with"
CABLE_SEGMENT = "netbox_pathways.cablesegment"


def lashed_with_resolver(model):
    """Return True for the lashed_with through table, None (no opinion) otherwise."""
    if model._meta.label_lower == LASHED_WITH_THROUGH:
        return True
    return None


@dataclass
class Replay:
    """A squash merge or a revert in progress, and what it still has to check.

    netbox-branching calls update_dependent_objects() on every object it
    changed once all changes are replayed, inside the operation's transaction.
    The models settle what they deferred there; an object that is still
    invalid then raises, which rolls the whole operation back.
    """

    branch_pk: int
    # Pathways whose logged path was written; structures must not drag them.
    placed: set = field(default_factory=set)
    # Pathways whose ends are to be checked once their structures are in place.
    unsettled: set = field(default_factory=set)
    # Cable segments whose cable had no terminations yet.
    unterminated: set = field(default_factory=set)


_replay = ContextVar("netbox_pathways_replay", default=None)


def current_replay():
    """The squash merge or revert running in this context, or None.

    netbox-branching sends no signal when an operation fails, so the mark set
    at its start can outlive it. The branch's status cannot: it is only
    "merging" or "reverting" while the operation runs. Asking for it here
    keeps every later save fully validated.
    """
    replay = _replay.get()
    if replay is None:
        return None
    from netbox_branching.choices import BranchStatusChoices
    from netbox_branching.models import Branch

    running = (BranchStatusChoices.MERGING, BranchStatusChoices.REVERTING)
    if Branch.objects.filter(pk=replay.branch_pk, status__in=running).exists():
        return replay
    _replay.set(None)
    return None


def start_merge(sender, branch, **kwargs):
    """Defer checks in a squash merge only: any other replays changes in the order they were made."""
    from netbox_branching.choices import BranchMergeStrategyChoices

    squash = branch.merge_strategy == BranchMergeStrategyChoices.SQUASH
    _replay.set(Replay(branch.pk) if squash else None)


def start_revert(sender, branch, **kwargs):
    _replay.set(Replay(branch.pk))


def end_replay(sender, **kwargs):
    _replay.set(None)


def order_renumbered_segments(sender, collapsed_changes, **kwargs):
    """Make each cable segment change wait for the one that frees its place.

    (cable, sequence) is unique, so a segment can only take a place once its
    previous holder has moved on or is gone. A revert replays the same order
    backwards, which frees the old places in turn.
    """
    segments = [change for key, change in collapsed_changes.items() if key[0] == CABLE_SEGMENT]
    holders = {}
    for change in segments:
        if place := _place(change.prechange_data):
            holders[place] = change
    waits_for = {}
    for change in segments:
        place = _place(change.postchange_data)
        holder = holders.get(place)
        if place and holder is not None and holder is not change and change.final_action != "delete":
            waits_for[change.key] = holder
    for change in segments:
        holder = waits_for.get(change.key)
        if holder is not None and not _waits_for_itself(change.key, waits_for):
            change.depends_on.add(holder.key)
            holder.depended_by.add(change.key)


def _place(data):
    """The (cable, sequence) a segment's change data gives it, or None."""
    if not data or data.get("sequence") is None:
        return None
    return data["cable"], data["sequence"]


def _waits_for_itself(key, waits_for):
    """Whether following `waits_for` from `key` leads back to it.

    Segments that traded places have no order that works. They are left to
    fail on the unique constraint, whose message names the segment.
    """
    seen = {key}
    holder = waits_for.get(key)
    while holder is not None and holder.key not in seen:
        seen.add(holder.key)
        holder = waits_for.get(holder.key)
    return holder is not None and holder.key == key


def register_branching_support():
    """Hook into netbox-branching when it is installed."""
    try:
        from netbox_branching import signals
        from netbox_branching.merge_strategies import MergeStrategy
        from netbox_branching.utilities import register_branching_resolver
    except ImportError:
        return
    register_branching_resolver(lashed_with_resolver)
    signals.squash_dependency_graph_built.connect(order_renumbered_segments)
    # Before 1.2.2 nothing calls update_dependent_objects(), so nothing would
    # make up for a deferred check. A sync needs no deferring: it replays main's
    # changes in the order they were made.
    if hasattr(MergeStrategy, "_update_dependent_objects"):
        signals.pre_merge.connect(start_merge)
        signals.pre_revert.connect(start_revert)
        for signal in (signals.post_merge, signals.post_revert):
            signal.connect(end_replay)
