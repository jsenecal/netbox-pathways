"""Tests for the netbox-branching support shipped with the plugin (#103).

These run without netbox-branching: its hooks are called directly, and the map
extent is checked for routing through the database router rather than through
a live branch. test_branching_operations.py uses real branches.
"""

import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from dcim.models import Site
from django.contrib.gis.geos import LineString, Point
from django.core.exceptions import ValidationError

from netbox_pathways.branching import (
    end_replay,
    lashed_with_resolver,
    order_renumbered_segments,
    register_branching_support,
    start_merge,
    start_revert,
)
from netbox_pathways.models import CableSegment, ConduitJunction, Pathway, Structure
from netbox_pathways.views import MapView

from .conftest import build_cable_with_terminations
from .helpers import SRID, coords, make_aerial_span, make_building, make_conduit, make_pole, square


def test_lashed_with_resolver_claims_only_the_through_table():
    """The auto-created lashed_with M2M table is branchable; other models are left to branching."""
    assert lashed_with_resolver(CableSegment.lashed_with.through) is True
    assert lashed_with_resolver(Structure) is None


def test_support_is_registered_only_when_branching_is_installed():
    """With netbox-branching importable its hooks are used; without it nothing happens."""
    utilities, signals = MagicMock(), MagicMock()
    fake_modules = {
        "netbox_branching": MagicMock(utilities=utilities, signals=signals),
        "netbox_branching.merge_strategies": MagicMock(),
        "netbox_branching.utilities": utilities,
        "netbox_branching.signals": signals,
    }
    with patch.dict(sys.modules, fake_modules):
        register_branching_support()
    utilities.register_branching_resolver.assert_called_once_with(lashed_with_resolver)
    signals.squash_dependency_graph_built.connect.assert_called_once_with(order_renumbered_segments)
    signals.pre_merge.connect.assert_called_once_with(start_merge)
    signals.pre_revert.connect.assert_called_once_with(start_revert)
    signals.post_merge.connect.assert_called_once_with(end_replay)
    signals.pre_sync.connect.assert_not_called()

    with patch.dict(sys.modules, dict.fromkeys(fake_modules)):
        register_branching_support()


def _segment_changes(*moves):
    """Squashed changes of one cable's segments, numbered from 1, from (old, new) sequences."""

    def data(sequence):
        return {"cable": 1, "sequence": sequence} if sequence else {}

    return {
        ("netbox_pathways.cablesegment", pk): SimpleNamespace(
            key=("netbox_pathways.cablesegment", pk),
            final_action="update" if old and new else "create" if new else "delete",
            prechange_data=data(old),
            postchange_data=data(new),
            depends_on=set(),
            depended_by=set(),
        )
        for pk, (old, new) in enumerate(moves, start=1)
    }


@pytest.mark.parametrize(
    ("moves", "expected"),
    [
        pytest.param([(2, 3), (3, 4), (None, 2)], {1: {2}, 2: set(), 3: {1}}, id="insert"),
        pytest.param([(1, None), (2, 1)], {1: set(), 2: {1}}, id="delete-and-close-up"),
        pytest.param([(1, 1), (2, 2)], {1: set(), 2: set()}, id="not-moved"),
        pytest.param([(1, 2), (2, 1), (3, 5)], {1: set(), 2: set(), 3: set()}, id="traded-places"),
    ],
)
def test_segment_changes_wait_for_their_place(moves, expected):
    """A squash merge moves the holder of a place before the segment that takes it (#215)."""
    changes = _segment_changes(*moves)
    changes["dcim.cable", 1] = SimpleNamespace(key=("dcim.cable", 1))
    order_renumbered_segments(sender=None, collapsed_changes=changes, operation="merge")

    segments = {key[1]: change for key, change in changes.items() if key[0] != "dcim.cable"}
    assert {pk: {key[1] for key in change.depends_on} for pk, change in segments.items()} == expected


@pytest.mark.django_db
def test_data_extent_reads_through_the_router():
    """A branch-only structure counts: the extent query uses the connection the router picks."""
    make_pole("BR-extent", 1000, 2000)

    with patch("django.db.router.db_for_read", return_value="default") as db_for_read:
        extent = MapView()._data_extent()

    db_for_read.assert_any_call(Structure)
    assert extent is not None
    west, south, east, north = extent
    assert west == pytest.approx(east)
    assert south == pytest.approx(north)


@pytest.fixture
def running():
    """A revert in progress, without a branch; set `running.exists.return_value` False to end it."""
    models = MagicMock()
    query = models.Branch.objects.filter.return_value
    query.exists.return_value = True
    fakes = {
        "netbox_branching": MagicMock(),
        "netbox_branching.choices": MagicMock(),
        "netbox_branching.models": models,
    }
    with patch.dict(sys.modules, fakes):
        start_revert(sender=None, branch=SimpleNamespace(pk=1))
        yield query
        end_replay(sender=None)


def _replay_path(pathway, path):
    """Write a logged path the way netbox-branching does."""
    pathway = Pathway.objects.get(pk=pathway.pk)
    pathway.geometry = LineString(path, srid=SRID)
    pathway.full_clean()
    pathway.save()


@pytest.mark.django_db
def test_replayed_path_is_not_dragged_by_its_structure(running):
    """A path put back before its building stays where it was logged (#216)."""
    building, pole = make_building("RP-b", 4, 0), make_pole("RP-p", 100, 0)
    conduit = make_conduit([(14, 2), (100, 0)], start_structure=building, end_structure=pole)

    _replay_path(conduit, [(10, 2), (100, 0)])
    building.geometry = square(0, 0)
    building.save()
    Pathway.objects.get(pk=conduit.pk).update_dependent_objects()
    assert coords(conduit, refresh=True) == [(10, 2), (100, 0)]


@pytest.mark.django_db
def test_replayed_aerial_span_ends_on_its_supports(running):
    """A span that no replayed change makes fit is straightened at the end, as on any save (#216)."""
    span = make_aerial_span(make_pole("RA-a", 0, 0), make_pole("RA-b", 100, 0))
    _replay_path(span, [(0, 5), (100, 0)])
    assert coords(span, refresh=True) == [(0, 5), (100, 0)]
    Pathway.objects.get(pk=span.pk).update_dependent_objects()
    assert coords(span, refresh=True) == [(0, 0), (100, 0)]


@pytest.mark.django_db
def test_replayed_path_off_its_structure_is_refused_at_the_end(running):
    """The check is put off, not dropped, and applies again once the operation is over (#216)."""
    ends = {"start_structure": make_pole("RO-a", 0, 0), "end_structure": make_pole("RO-b", 100, 0)}
    conduit = make_conduit([(0, 0), (100, 0)], **ends)
    off = [(0, 40), (100, 0)]
    _replay_path(conduit, off)
    with pytest.raises(ValidationError, match="too far from the start structure"):
        Pathway.objects.get(pk=conduit.pk).update_dependent_objects()

    # netbox-branching sends no signal when an operation fails.
    running.exists.return_value = False
    with pytest.raises(ValidationError, match="too far from the start structure"):
        _replay_path(conduit, off)


@pytest.mark.django_db
def test_replayed_branch_is_checked_again_when_its_trunk_is_dragged(running):
    """A path that fitted its junction is refused if a structure then moves the trunk away (#216)."""
    pole = make_pole("RJ-a", 0, 0)
    other = make_pole("RJ-b", 100, 0)
    trunk = make_conduit([(0, 0), (100, 0)], start_structure=pole, end_structure=other)
    end = make_pole("RJ-c", 50, 100)
    stub = make_conduit([(50, 0), (50, 100)], start_structure=other, end_structure=end)
    junction = ConduitJunction.objects.create(
        trunk_conduit=trunk, branch_conduit=stub, towards_structure=other, position_on_trunk=0.5
    )
    tee = make_conduit([(50, 0), (50, 100)], start_junction=junction, end_structure=end)

    _replay_path(tee, [(50, 0), (60, 50), (50, 100)])
    pole.geometry = Point(0, 40, srid=SRID)
    pole.save()
    assert coords(tee, refresh=True) == [(50, 0), (60, 50), (50, 100)]
    with pytest.raises(ValidationError, match="too far from the start junction"):
        Pathway.objects.get(pk=tee.pk).update_dependent_objects()


@pytest.mark.django_db
def test_replayed_segment_may_precede_its_terminations(running):
    """A segment is accepted before its cable's terminations, and refused if they never come (#216)."""
    site = Site.objects.create(name="RS", slug="rs")
    cable = build_cable_with_terminations(label="RS", site=site, terminate_b=False)
    segment = CableSegment(cable=cable, sequence=1)
    segment.full_clean()
    segment.save()
    segment.full_clean()
    with pytest.raises(ValidationError, match="A and B terminations"):
        segment.update_dependent_objects()

    running.exists.return_value = False
    with pytest.raises(ValidationError, match="A and B terminations"):
        segment.save()
