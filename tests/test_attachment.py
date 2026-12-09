"""resolve_anchor and anchor_geometry: what a pathway end attaches to, and where.

Fixture plant (the example used in docs/user-guide/attachment.md):

    Site "Building A"   -- SiteGeometry.structure --> B (building outline)
     |- Floor 1
     |   '- Room 101
     '- Vault Row A     <-- Structure.location --  V1
         '- Shelf 3
"""

import pytest
from dcim.models import Location, Site

from netbox_pathways.attachment import anchor_geometry, resolve_anchor
from netbox_pathways.models import ConduitJunction, Pathway, SiteGeometry
from tests.helpers import make_building, make_conduit, make_pole


@pytest.fixture
def plant(db):
    site = Site.objects.create(name="Building A", slug="building-a")
    building = make_building("B", 0, 0, size=50)
    SiteGeometry.objects.create(site=site, structure=building)
    floor = Location.objects.create(name="Floor 1", slug="floor-1", site=site)
    room = Location.objects.create(name="Room 101", slug="room-101", site=site, parent=floor)
    vault_row = Location.objects.create(name="Vault Row A", slug="vault-row-a", site=site)
    shelf = Location.objects.create(name="Shelf 3", slug="shelf-3", site=site, parent=vault_row)
    vault = make_pole("V1", 10, 10)
    vault.location = vault_row
    vault.save()
    return {"site": site, "B": building, "room": room, "vault_row": vault_row, "shelf": shelf, "V1": vault}


def test_direct_structure_wins(plant):
    pole = make_pole("P9", 200, 0)
    assert resolve_anchor(pole, plant["room"]) == pole


def test_location_with_its_own_structure_attaches_to_it(plant):
    assert resolve_anchor(None, plant["vault_row"]) == plant["V1"]


def test_child_location_attaches_to_nearest_ancestor_structure(plant):
    assert resolve_anchor(None, plant["shelf"]) == plant["V1"]


def test_location_without_structure_above_it_attaches_to_the_site_structure(plant):
    assert resolve_anchor(None, plant["room"]) == plant["B"]


def test_location_in_a_site_without_structure_is_unattached(db):
    site = Site.objects.create(name="Bare", slug="bare")
    loc = Location.objects.create(name="Closet", slug="closet", site=site)
    assert resolve_anchor(None, loc) is None


def test_no_endpoint_is_unattached(db):
    assert resolve_anchor(None, None) is None


@pytest.fixture
def junction(db):
    """A junction halfway along a 300 m trunk conduit."""
    west, east = make_pole("J-W", 1000, 0), make_pole("J-E", 1300, 0)
    trunk = make_conduit([(1000, 0), (1300, 0)], start_structure=west, end_structure=east)
    branch = make_conduit([(1150, 0), (1150, 100)], end_structure=make_pole("J-N", 1150, 100))
    return ConduitJunction.objects.create(
        trunk_conduit=trunk, branch_conduit=branch, towards_structure=east, position_on_trunk=0.5
    )


def test_anchor_geometry_prefers_the_structure_over_the_location(plant):
    pole = make_pole("P9", 200, 0)
    geom, kind, structure = anchor_geometry(pole, plant["room"])
    assert (geom.coords, kind, structure) == ((200.0, 0.0), "structure", pole)


def test_anchor_geometry_of_a_location_is_its_enclosing_structure(plant):
    geom, kind, structure = anchor_geometry(None, plant["room"])
    assert (kind, structure) == ("structure", plant["B"])
    assert geom.equals(plant["B"].geometry)


def test_anchor_geometry_of_a_junction_is_its_point_on_the_trunk(junction):
    geom, kind, structure = anchor_geometry(None, None, junction)
    assert (geom.coords, kind, structure) == ((1150.0, 0.0), "junction", None)


def test_only_a_type_that_can_hang_from_a_junction_anchors_to_it(junction):
    """A junction left on a pathway whose type was changed away from conduit is not an anchor."""
    geom, kind, structure = Pathway(pathway_type="conduit", start_junction=junction).anchor_details("start")
    assert (geom.coords, kind, structure) == ((1150.0, 0.0), "junction", None)

    assert Pathway(pathway_type="direct_buried", start_junction=junction).anchor_details("start") == (None, None, None)


def test_anchor_geometry_of_an_unattached_location_is_empty(db):
    site = Site.objects.create(name="Bare-2", slug="bare-2")
    loc = Location.objects.create(name="Closet-2", slug="closet-2", site=site)
    assert anchor_geometry(None, loc) == (None, None, None)
