"""Keep pathway ends attached to the structures they hang from.

When a structure's geometry changes, every pathway end anchored to it moves
with it: the end vertex only, so a conduit keeps its surveyed bends, while an
aerial span is rebuilt as the straight line it always is. Conduits that branch
off a moved conduit at a junction follow the junction's new position.

Writes that bypass Structure.save() (queryset update(), bulk_update, raw SQL)
leave ends behind; find_drift() and repair() serve the reanchor_pathways
command that puts them back.

Each pathway change goes through snapshot() + save() so NetBox records it in
the changelog like any other edit.
"""

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from .attachment import refresh_anchors
from .branching import current_replay
from .landing import attaches, end_point, landing_on, relocate, translate, with_end
from .registry import LOCATION_IDENTITY_ACCESSOR

SIDES = ("start", "end")


def _rewrite(pathway, placements):
    """Move ends to `placements` ({side: Point}), straighten aerial spans, save.

    A legacy aerial span with a detached end cannot be straightened; its
    anchored end still moves, which is the best that can be done for it.
    """
    pathway.snapshot()
    for side, point in placements.items():
        pathway.geometry = with_end(pathway.geometry, side, point)
    if pathway.spec.derives_geometry:
        try:
            pathway.straighten()
        except ValidationError:
            pass
    pathway.save()


def pathways_anchored_to(structure):
    """Pathways with a path whose start or end resolves to `structure`."""
    from .models import Pathway

    return Pathway.objects.touching(structure).filter(geometry__isnull=False)


def with_anchors_loaded(pathways, with_path=True):
    """`pathways` (with a geometry, unless `with_path` is False) in pk order, anchors preloaded.

    One query instead of several per pathway: the endpoint structures,
    location identity structures and junction trunks that anchor
    resolution walks are fetched with select_related.
    """
    if with_path:
        pathways = pathways.filter(geometry__isnull=False)
    return pathways.select_related(
        "start_structure",
        "end_structure",
        f"start_location__{LOCATION_IDENTITY_ACCESSOR}",
        f"end_location__{LOCATION_IDENTITY_ACCESSOR}",
        "start_junction__trunk_conduit",
        "end_junction__trunk_conduit",
    ).order_by("pk")


def reanchor_structure(structure, old_geom):
    """Move every pathway end anchored to `structure` from `old_geom` to its geometry.

    While a netbox-branching merge or revert replays, a pathway whose logged
    path is already written stays put: it was drawn for where the structure is
    going, not for `old_geom`.
    """
    replay = current_replay()
    placed = replay.placed if replay else frozenset()
    with transaction.atomic():
        moved = []
        for pathway in with_anchors_loaded(pathways_anchored_to(structure)):
            if pathway.pk in placed:
                replay.unsettled.add(pathway.pk)
                moved.append(pathway)
                continue
            placements = {}
            for side in SIDES:
                if getattr(pathway.anchor_structure(side), "pk", None) != structure.pk:
                    continue
                # Indoor ends keep their place in the footprint; others follow the outline.
                move = translate if pathway.is_indoor_end(side, old_geom) else relocate
                placements[side] = move(old_geom, structure.geometry, end_point(pathway.geometry, side))
            _rewrite(pathway, placements)
            moved.append(pathway)
        _cascade_junctions(moved, replay)


def _cascade_junctions(moved, replay=None):
    """Drag branch conduit ends to the new position of their junction.

    A branch that moves may itself be a trunk for further junctions, so the
    walk continues until no junction is left to visit. Pathways `replay` has
    already placed stay put, and are checked again at its end.
    """
    from .models import ConduitJunction, Pathway

    placed = replay.placed if replay else frozenset()
    visited = set()
    queue = [pathway for pathway in moved if pathway.pathway_type == "conduit"]
    while queue:
        trunk = queue.pop()
        for junction in ConduitJunction.objects.filter(trunk_conduit=trunk).exclude(pk__in=visited):
            visited.add(junction.pk)
            junction.trunk_conduit = trunk
            target = junction.derived_geometry
            branches = Pathway.objects.filter(
                Q(start_junction=junction) | Q(end_junction=junction), pathway_type="conduit", geometry__isnull=False
            )
            for branch in branches:
                if branch.pk in placed:
                    replay.unsettled.add(branch.pk)
                else:
                    sides = [side for side in SIDES if getattr(branch, f"{side}_junction_id") == junction.pk]
                    _rewrite(branch, dict.fromkeys(sides, target))
                queue.append(branch)


# --- Repair: ends left behind by writes that bypassed Structure.save() -------


@dataclass
class Drift:
    """A pathway whose ends no longer sit on what they are attached to."""

    pathway: object
    problems: list = field(default_factory=list)
    # A detached aerial span has no structure to land on: report, never rewrite.
    repairable: bool = True


def find_drift(pathways):
    """Drift for each pathway in `pathways` that has a problem, in order."""
    from .models import ENDPOINT_TOLERANCE

    found = []
    for pathway in with_anchors_loaded(pathways, with_path=False):
        is_aerial = pathway.spec.derives_geometry
        problems = []
        repairable = True
        try:
            pathway.check_one_endpoint_kind()
        except ValidationError as exc:
            # Which end is meant is a human decision: report, never rewrite.
            problems.extend(message for messages in exc.message_dict.values() for message in messages)
            repairable = False
        if pathway.resolved_anchor_ids() != (pathway.start_anchor_id, pathway.end_anchor_id):
            problems.append("stored anchors are stale")
        if pathway.geometry is None:
            if problems:
                found.append(Drift(pathway, problems, repairable))
            continue
        for side in SIDES:
            geom, _kind = pathway.anchor_geometry(side)
            if geom is None:
                if is_aerial:
                    problems.append(f"{side} vertex is not attached to a structure")
                    repairable = False
                continue
            end = end_point(pathway.geometry, side)
            if not attaches(geom, end, ENDPOINT_TOLERANCE):
                distance = landing_on(geom, end).distance(end)
                problems.append(f"{side} vertex is {distance:.2f} from its anchor")
        vertices = len(pathway.geometry.coords)
        if is_aerial and vertices > 2:
            problems.append(f"aerial span has {vertices} vertices, not 2")
        if problems:
            found.append(Drift(pathway, problems, repairable))
    return found


def repair(pathway):
    """Land each attached end on its anchor, straighten aerial spans, refresh anchors.

    The geometry the anchor had before the bulk write is unknown here, so an
    end on an area structure goes to the nearest point of its boundary.
    Junction branches of a repaired conduit follow it.
    """
    from .models import Pathway

    if pathway.geometry is None:
        refresh_anchors(Pathway.objects.filter(pk=pathway.pk))
        return
    placements = {}
    for side in SIDES:
        geom, _kind = pathway.anchor_geometry(side)
        if geom is not None and not pathway.is_indoor_end(side, geom):
            placements[side] = landing_on(geom, end_point(pathway.geometry, side))
    # save() inside _rewrite() also stores fresh anchors.
    _rewrite(pathway, placements)
    _cascade_junctions([pathway])
