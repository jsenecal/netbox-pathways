"""The anchor endpoint: where a pathway end lands, by reference or by map position.

Coordinates are in the plugin SRID (1 unit is 1 metre on a projected SRID);
`near` is sent in WGS84 like the map widget does.
"""

import pytest
from dcim.models import Location, Site
from django.contrib.gis.geos import Point
from tenancy.models import Tenant

from netbox_pathways.geo import to_leaflet
from netbox_pathways.models import ConduitJunction, SiteGeometry, Structure
from tests.helpers import SRID, make_building, make_conduit, make_pole

from .request_helpers import api_client_for, user_with_view_permission

URL = "/api/plugins/pathways/geo/anchor/"


def near(x, y):
    """The `near` value for a point given in storage coordinates."""
    point = to_leaflet(Point(x, y, srid=SRID))
    return f"{point.x!r},{point.y!r}"


def lonlat(geom):
    return [round(value, 6) for value in geom["coordinates"]]


@pytest.fixture
def client(admin_user):
    return api_client_for(admin_user)


@pytest.fixture
def constrained_client(db):
    """A user who may only view the structures of tenant A; returns (client, tenant)."""
    tenant = Tenant.objects.create(name="Anchor A", slug="anchor-a")
    user = user_with_view_permission("anchor-constrained", Structure, {"tenant__slug": "anchor-a"})
    return api_client_for(user), tenant


@pytest.fixture
def room_in_building(db):
    """A location whose site is represented by a building footprint."""
    site = Site.objects.create(name="Anchor Site", slug="anchor-site")
    building = make_building("AN-B", 500, 500, size=20)
    SiteGeometry.objects.create(site=site, structure=building)
    room = Location.objects.create(name="Anchor Room", slug="anchor-room", site=site)
    return room, building


@pytest.mark.django_db
class TestAnchorByReference:
    def test_structure(self, client):
        pole = make_pole("AN-P1", 100, 100)

        anchor = client.get(URL, {"structure": pole.pk}).json()["anchor"]

        assert (anchor["kind"], anchor["via"], anchor["name"]) == ("structure", "structure", "AN-P1")
        assert anchor["structure"] == {"id": pole.pk, "name": "AN-P1"}
        expected = to_leaflet(pole.geometry)
        assert lonlat(anchor["geometry"]) == [round(expected.x, 6), round(expected.y, 6)]

    def test_location_reports_the_enclosing_structure(self, client, room_in_building):
        room, building = room_in_building

        anchor = client.get(URL, {"location": room.pk}).json()["anchor"]

        assert (anchor["kind"], anchor["via"]) == ("structure", "location")
        assert anchor["structure"] == {"id": building.pk, "name": "AN-B"}
        assert anchor["geometry"]["type"] == "Polygon"

    def test_junction(self, client):
        east = make_pole("AN-E", 300, 0)
        trunk = make_conduit([(0, 0), (300, 0)], start_structure=make_pole("AN-W", 0, 0), end_structure=east)
        branch = make_conduit([(150, 0), (150, 100)], end_structure=make_pole("AN-N", 150, 100))
        junction = ConduitJunction.objects.create(
            trunk_conduit=trunk, branch_conduit=branch, towards_structure=east, position_on_trunk=0.5, label="AN-J"
        )

        anchor = client.get(URL, {"junction": junction.pk}).json()["anchor"]

        assert (anchor["kind"], anchor["via"], anchor["structure"], anchor["name"]) == (
            "junction",
            "junction",
            None,
            "AN-J",
        )
        expected = to_leaflet(Point(150, 0, srid=SRID))
        assert lonlat(anchor["geometry"]) == [round(expected.x, 6), round(expected.y, 6)]

    def test_location_without_a_structure_has_no_anchor(self, client):
        site = Site.objects.create(name="Anchor Bare", slug="anchor-bare")
        closet = Location.objects.create(name="Closet", slug="anchor-closet", site=site)

        assert client.get(URL, {"location": closet.pk}).json() == {"anchor": None, "ambiguous": False}

    def test_object_outside_the_view_constraint_is_not_found(self, constrained_client):
        client, tenant = constrained_client
        mine = Structure.objects.create(name="AN-mine", geometry=Point(0, 0, srid=SRID), tenant=tenant)
        other = make_pole("AN-other", 10, 0)

        assert client.get(URL, {"structure": mine.pk}).status_code == 200
        assert client.get(URL, {"structure": other.pk}).status_code == 404

    def test_location_does_not_disclose_a_structure_the_user_may_not_view(self, room_in_building):
        room, _building = room_in_building
        user = user_with_view_permission("anchor-loc-only", Location)

        response = api_client_for(user).get(URL, {"location": room.pk})

        assert response.status_code == 200
        assert response.json()["anchor"] is None

    @pytest.mark.parametrize(
        "params",
        [
            {},
            {"structure": 1, "location": 1},
            {"structure": 1, "near": "0,0", "radius": 5},
            {"structure": "abc"},
        ],
        ids=["none", "two-references", "reference-and-point", "not-a-pk"],
    )
    def test_anything_but_one_query_form_is_rejected(self, client, params):
        assert client.get(URL, params).status_code == 400


@pytest.mark.django_db
class TestAnchorByPoint:
    def pick(self, client, x, y, radius):
        response = client.get(URL, {"near": near(x, y), "radius": radius})
        assert response.status_code == 200, response.content
        return response.json()

    def test_nearest_structure_inside_the_radius(self, client):
        pole = make_pole("AP-1", 100, 100)

        body = self.pick(client, 103, 100, 5)

        assert body["ambiguous"] is False
        assert body["anchor"]["structure"] == {"id": pole.pk, "name": "AP-1"}
        assert (body["anchor"]["kind"], body["anchor"]["via"]) == ("structure", "structure")

    def test_nothing_outside_the_radius(self, client):
        make_pole("AP-2", 100, 100)

        assert self.pick(client, 110, 100, 5) == {"anchor": None, "ambiguous": False}

    def test_point_inside_a_footprint_picks_the_building(self, client):
        building = make_building("AP-B", 200, 200, size=40)

        body = self.pick(client, 220, 220, 2)

        assert body["anchor"]["structure"]["id"] == building.pk
        assert body["anchor"]["geometry"]["type"] == "Polygon"

    def test_two_structures_about_as_close_are_ambiguous(self, client):
        make_pole("AP-3", 100, 100)
        make_pole("AP-4", 100.5, 100)

        assert self.pick(client, 100.2, 100, 5) == {"anchor": None, "ambiguous": True}

    def test_the_clearly_nearer_of_two_wins(self, client):
        nearer = make_pole("AP-5", 100, 100)
        make_pole("AP-6", 108, 100)

        body = self.pick(client, 101, 100, 10)

        assert body["ambiguous"] is False
        assert body["anchor"]["structure"]["id"] == nearer.pk

    def test_radius_is_capped(self, client):
        """A huge radius must not turn the pick into a search of the whole plant."""
        make_pole("AP-7", 100, 100)

        assert self.pick(client, 140, 100, 100000)["anchor"] is None
        assert self.pick(client, 124, 100, 100000)["anchor"] is not None

    def test_radius_never_drops_below_the_save_tolerance(self, client):
        """An end the form would accept as attached is always pickable."""
        pole = make_pole("AP-8", 100, 100)

        assert self.pick(client, 100.8, 100, 0.01)["anchor"]["structure"]["id"] == pole.pk

    def test_structures_the_user_may_not_view_are_never_picked(self, constrained_client):
        client, tenant = constrained_client
        make_pole("AP-hidden", 100, 100)
        mine = Structure.objects.create(name="AP-mine", geometry=Point(104, 100, srid=SRID), tenant=tenant)

        body = self.pick(client, 100, 100, 10)

        assert body == {**body, "ambiguous": False}
        assert body["anchor"]["structure"]["id"] == mine.pk

    @pytest.mark.parametrize(
        "params",
        [
            {"near": "abc", "radius": 5},
            {"near": "1,2,3", "radius": 5},
            {"near": "200,95", "radius": 5},
            {"near": "nan,0", "radius": 5},
            {"near": "0,0"},
            {"near": "0,0", "radius": "wide"},
            {"near": "0,0", "radius": -1},
            {"near": "0,0", "radius": "inf"},
            {"radius": 5},
        ],
    )
    def test_malformed_point_queries_are_rejected(self, client, params):
        assert client.get(URL, params).status_code == 400
