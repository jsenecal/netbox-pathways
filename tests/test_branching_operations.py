"""Provision a real branch, change the plant in it, then merge, revert or sync.

These need netbox-branching installed and enabled; they are skipped without it.
Provisioning copies tables over its own connections, so the tests run outside
the usual wrapping transaction.
"""

import uuid
from contextlib import contextmanager

import pytest
from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.gis.geos import LineString, Point
from django.core.exceptions import ValidationError
from django.db import connections
from django.test import RequestFactory
from netbox.context_managers import event_tracking

from netbox_pathways.graph import PathwayGraph
from netbox_pathways.models import CableSegment, ConduitJunction, SiteGeometry, Structure
from netbox_pathways.route_engine import find_route
from netbox_pathways.views import CableRoutingAddSegmentView

from .conftest import build_cable_with_terminations
from .helpers import SRID, coords, make_aerial_span, make_building, make_conduit, make_pole, square

pytestmark = [
    pytest.mark.skipif(not apps.is_installed("netbox_branching"), reason="netbox-branching is not enabled"),
    pytest.mark.django_db(transaction=True),
]

STRATEGIES = ("iterative", "squash")


@contextmanager
def tracked(user, branch=None):
    """Work as `user`, with change logging, in `branch` (in main when None)."""
    from netbox_branching.utilities import activate_branch

    request = RequestFactory().get("/")
    request.id = uuid.uuid4()
    request.user = user
    with activate_branch(branch), event_tracking(request):
        yield request


@pytest.fixture
def user():
    return get_user_model().objects.create_superuser(username="brancher", password="x")  # noqa: S106


@pytest.fixture
def provision(user):
    """Provision a branch of main as it is now; its schema is dropped afterwards."""
    from netbox_branching.models import Branch

    branches = []

    def _do():
        branch = Branch(name=f"branch-{len(branches)}")
        branch.save(provision=False)
        branches.append(branch)
        branch.provision(user=user)
        branch.refresh_from_db()
        return branch

    yield _do
    for branch in branches:
        connections[branch.connection_name].close()
        branch.deprovision()


def merge(branch, user, strategy="iterative"):
    branch.merge_strategy = strategy
    branch.save(provision=False)
    branch.merge(user=user)


def fresh(instance):
    return type(instance).objects.get(pk=instance.pk)


def move(structure, geometry, **changes):
    """Move `structure` the way an edit form does, optionally setting other fields."""
    structure = fresh(structure)
    structure.snapshot()
    structure.geometry = geometry
    for name, value in changes.items():
        setattr(structure, name, value)
    structure.full_clean()
    structure.save()


def edit(instance, **changes):
    instance = fresh(instance)
    instance.snapshot()
    for name, value in changes.items():
        setattr(instance, name, value)
    instance.full_clean()
    instance.save()


def insert_after(user, cable, pathway, sequence):
    request = RequestFactory().post("/", data={"pathway": str(pathway.pk), "after_sequence": str(sequence)})
    request.user = user
    assert CableRoutingAddSegmentView().post(request, cable_pk=cable.pk).status_code == 200


def route(cable):
    return list(CableSegment.objects.filter(cable=cable).order_by("sequence").values_list("sequence", "pathway_id"))


def make_site(name):
    from dcim.models import Site

    return Site.objects.create(name=name, slug=name)


def make_location(name, site):
    from dcim.models import Location

    return Location.objects.create(name=name, slug=name, site=site)


class TestRouteFinding:
    def test_routes_stay_inside_their_branch(self, user, provision):
        """A pathway drawn in a branch is found there and only there (#218)."""
        a, b = make_pole("RF-a", 0, 0), make_pole("RF-b", 100, 0)
        ends = {"start_node": ("structure", a.pk), "end_node": ("structure", b.pk), "include_inactive": True}
        branch = provision()
        assert find_route(**ends) is None

        with tracked(user, branch):
            conduit = make_conduit([(0, 0), (100, 0)], start_structure=a, end_structure=b)
            assert PathwayGraph.build_topology().edge_count == 1
            assert find_route(**ends) == (0, [conduit.pk])

        assert PathwayGraph.build_topology().edge_count == 0
        assert find_route(**ends) is None


class TestInsertSegment:
    @pytest.fixture
    def plant(self):
        poles = [make_pole(f"IS-{i}", i * 100, 0) for i in range(5)]
        pathways = [
            make_conduit([(i * 100, 0), (i * 100 + 100, 0)], start_structure=poles[i], end_structure=poles[i + 1])
            for i in range(4)
        ]
        cable = build_cable_with_terminations(label="IS", site=make_site("is"))
        for sequence, pathway in enumerate(pathways[:3], start=1):
            CableSegment.objects.create(cable=cable, pathway=pathway, sequence=sequence)
        return cable, pathways

    @pytest.mark.parametrize("strategy", STRATEGIES)
    def test_insert_merges_and_reverts(self, user, provision, plant, strategy):
        """Segments inserted mid-route renumber the rest in main as in the branch (#215)."""
        cable, pathways = plant
        before = route(cable)
        branch = provision()
        with tracked(user, branch):
            insert_after(user, cable, pathways[3], 1)
            # Touches the last segment again, after the ones that must move behind it.
            insert_after(user, cable, pathways[3], 3)
            expected = route(cable)
        assert [sequence for sequence, _ in expected] == [1, 2, 3, 4, 5]

        merge(branch, user, strategy)
        assert route(cable) == expected

        branch.revert(user=user)
        assert route(cable) == before


class TestAnchors:
    @pytest.fixture
    def room_conduit(self):
        """A conduit from a room to a pole; the room's site has no structure yet."""
        site = make_site("an")
        room = make_location("an-room", site)
        building = make_building("AN-b", 0, 0)
        conduit = make_conduit([(10, 5), (100, 5)], start_location=room, end_structure=make_pole("AN-p", 100, 5))
        assert conduit.start_anchor_id is None
        return site, room, building, conduit

    @pytest.mark.parametrize(("strategy", "link"), [("iterative", "site"), ("squash", "location")])
    def test_merge_refreshes_anchors(self, user, provision, room_conduit, strategy, link):
        """What a merge links to a structure attaches existing pathways to it (#217)."""
        site, room, building, conduit = room_conduit
        branch = provision()
        with tracked(user, branch):
            if link == "site":
                structure = building
                SiteGeometry.objects.create(site=site, structure=building)
            else:
                structure = Structure.objects.create(name="AN-new", location=room, geometry=square(0, 0))
            assert fresh(conduit).start_anchor_id == structure.pk
        assert fresh(conduit).start_anchor_id is None

        merge(branch, user, strategy)
        assert fresh(conduit).start_anchor_id == structure.pk

        branch.revert(user=user)
        assert fresh(conduit).start_anchor_id is None

    def test_sync_refreshes_anchors(self, user, provision, room_conduit):
        """A link made in main attaches the branch's pathways when it is synced (#217)."""
        from netbox_branching.utilities import activate_branch

        site, _room, building, conduit = room_conduit
        branch = provision()
        with tracked(user):
            SiteGeometry.objects.create(site=site, structure=building)
        branch.sync(user=user)
        with activate_branch(branch):
            assert fresh(conduit).start_anchor_id == building.pk

    def test_merged_pathway_attaches_by_the_links_of_main(self, user, provision, room_conduit):
        """A pathway drawn in a branch gets the anchor main gives its room, not the branch's (#217)."""
        site, room, building, conduit = room_conduit
        branch = provision()
        with tracked(user, branch):
            drawn = make_conduit([(10, 5), (100, 5)], start_location=room, end_structure=conduit.end_structure)
        SiteGeometry.objects.create(site=site, structure=building)

        merge(branch, user)
        assert fresh(drawn).start_anchor_id == building.pk


class TestMovedStructure:
    @pytest.mark.parametrize("strategy", STRATEGIES)
    def test_merge_and_revert(self, user, provision, strategy):
        """Every kind of end follows its structure through merge and revert (#216).

        The building moves by less than its own size, so ends drawn for one
        position also touch the other one.
        """
        building = make_building("MS-b", 0, 0)
        poles = [make_pole(f"MS-{i}", 100, i * 50) for i in range(3)]
        site = make_site("ms")
        SiteGeometry.objects.create(site=site, structure=building)
        paths = {
            "outline": make_conduit([(10, 2), (50, 9), (100, 0)], start_structure=building, end_structure=poles[0]),
            "wall": make_conduit([(7, 0), (100, 50)], start_structure=building, end_structure=poles[1]),
            "indoor": make_conduit(
                [(6, 6), (100, 100)], start_location=make_location("ms-room", site), end_structure=poles[2]
            ),
            "aerial": make_aerial_span(building, poles[0]),
        }
        junction = ConduitJunction.objects.create(
            trunk_conduit=paths["wall"],
            branch_conduit=paths["indoor"],
            towards_structure=poles[1],
            position_on_trunk=0.5,
        )
        tee = junction.derived_geometry
        paths["tee"] = make_conduit([(tee.x, tee.y), (100, 100)], start_junction=junction, end_structure=poles[2])
        before = {name: coords(path) for name, path in paths.items()}
        branch = provision()
        with tracked(user, branch):
            move(building, square(4, 0))
            move(poles[0], Point(100, 30, srid=SRID))
            # The structures' last changes now come after their pathways'.
            edit(building, comments="moved")
            edit(poles[0], comments="moved")
            expected = {name: coords(fresh(path)) for name, path in paths.items()}
        assert all(expected[name] != before[name] for name in paths)

        merge(branch, user, strategy)
        assert {name: coords(fresh(path)) for name, path in paths.items()} == expected

        branch.revert(user=user)
        assert {name: coords(fresh(path)) for name, path in paths.items()} == before

    @pytest.mark.parametrize("strategy", STRATEGIES)
    def test_pathway_only_main_knows_follows(self, user, provision, strategy):
        """A pathway drawn in main meanwhile still moves with the structure (#216)."""
        a, b = make_pole("MM-a", 0, 0), make_pole("MM-b", 100, 0)
        branch = provision()
        with tracked(user, branch):
            move(a, Point(0, 40, srid=SRID))
        conduit = make_conduit([(0, 0), (100, 0)], start_structure=a, end_structure=b)

        merge(branch, user, strategy)
        assert coords(fresh(conduit)) == [(0, 40), (100, 0)]
        branch.revert(user=user)
        assert coords(fresh(conduit)) == [(0, 0), (100, 0)]

    @pytest.mark.parametrize("strategy", STRATEGIES)
    def test_end_left_off_its_structure_blocks_the_merge(self, user, provision, strategy):
        """An end that no change of the branch lands on its structure is refused, then and later (#216)."""
        a, b = make_pole("OF-a", 0, 0), make_pole("OF-b", 100, 0)
        conduit = make_conduit([(0, 0), (100, 0)], start_structure=a, end_structure=b)
        branch = provision()
        with tracked(user, branch):
            edit(conduit, geometry=LineString((0, 0), (50, 20), (100, 0), srid=SRID))
        move(a, Point(0, 40, srid=SRID))

        with pytest.raises(ValidationError, match="too far from the start structure"):
            merge(branch, user, strategy)
        assert coords(fresh(conduit)) == [(0, 40), (100, 0)]

        # The failed merge must not leave the check relaxed for ordinary edits.
        with pytest.raises(ValidationError, match="too far from the start structure"):
            edit(conduit, geometry=LineString((0, 0), (100, 0), srid=SRID))


class TestRoutedCable:
    @pytest.mark.parametrize("strategy", STRATEGIES)
    @pytest.mark.parametrize("new_devices", (True, False))
    def test_cable_created_and_routed(self, user, provision, strategy, new_devices):
        """A cable created and routed in one branch merges and reverts (#216)."""
        site = make_site("rc")
        conduit = make_conduit(
            [(0, 0), (9, 0)], start_structure=make_pole("RC-a", 0, 0), end_structure=make_pole("RC-b", 9, 0)
        )
        ports = None if new_devices else _ports(site)
        branch = provision()
        with tracked(user, branch):
            cable = _connect(ports or _ports(site))
            CableSegment(cable=cable, pathway=conduit).save()

        merge(branch, user, strategy)
        assert route(cable) == [(1, conduit.pk)]
        branch.revert(user=user)
        assert route(cable) == []

    def test_deleted_routed_cable_is_restored(self, user, provision):
        """Reverting the squashed deletion of a routed cable brings its route back (#216).

        Only squash: NetBox's own interfaces fail an iterative one, as they
        are validated before the cable they name is back.
        """
        conduit = make_conduit(
            [(0, 0), (9, 0)], start_structure=make_pole("RD-a", 0, 0), end_structure=make_pole("RD-b", 9, 0)
        )
        cable = _connect(_ports(make_site("rd")))
        CableSegment(cable=cable, pathway=conduit).save()
        branch = provision()
        with tracked(user, branch):
            fresh(cable).delete()

        merge(branch, user, "squash")
        assert route(cable) == []
        branch.revert(user=user)
        assert route(cable) == [(1, conduit.pk)]


def _ports(site):
    """Two interfaces on two new devices."""
    from dcim.models import Device, DeviceRole, DeviceType, Interface, Manufacturer

    manufacturer = Manufacturer.objects.create(name="rc", slug="rc")
    kind = {
        "device_type": DeviceType.objects.create(manufacturer=manufacturer, model="rc", slug="rc"),
        "role": DeviceRole.objects.create(name="rc", slug="rc"),
        "site": site,
    }
    return [
        Interface.objects.create(name="eth0", type="1000base-t", device=Device.objects.create(name=f"rc-{end}", **kind))
        for end in "ab"
    ]


def _connect(ports):
    from dcim.models import Cable

    cable = Cable(a_terminations=[ports[0]], b_terminations=[ports[1]])
    cable.full_clean()
    cable.save()
    return cable
