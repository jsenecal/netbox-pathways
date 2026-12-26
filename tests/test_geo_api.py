"""Tests for the GeoJSON API endpoints and the geo utility module."""

import pytest
from dcim.models import Site
from django.contrib.gis.geos import LineString, Point
from django.db import connection
from django.test.utils import CaptureQueriesContext

from netbox_pathways.geo import (
    LEAFLET_SRID,
    get_srid,
    linestring_to_coords,
    point_to_latlon,
    point_to_lonlat,
    to_leaflet,
)
from netbox_pathways.models import CableSegment, Pathway, Structure

from .request_helpers import api_client_for, parse_json_script, render_map, user_with_view_permission

# ---------------------------------------------------------------------------
# geo.py utility functions
# ---------------------------------------------------------------------------


class TestGeoUtilities:
    def test_get_srid_returns_int(self):
        srid = get_srid()
        assert isinstance(srid, int)
        assert srid > 0

    def test_to_leaflet_none(self):
        assert to_leaflet(None) is None

    def test_to_leaflet_transforms(self):
        srid = get_srid()
        pt = Point(100, 200, srid=srid)
        result = to_leaflet(pt)
        assert result.srid == LEAFLET_SRID

    def test_to_leaflet_preserves_original(self):
        srid = get_srid()
        pt = Point(100, 200, srid=srid)
        to_leaflet(pt)
        assert pt.srid == srid  # original unchanged

    def test_point_to_lonlat_none(self):
        assert point_to_lonlat(None) is None

    def test_point_to_lonlat_returns_tuple(self):
        srid = get_srid()
        pt = Point(100, 200, srid=srid)
        result = point_to_lonlat(pt)
        assert isinstance(result, tuple)
        assert len(result) == 2

    def test_point_to_latlon_none(self):
        assert point_to_latlon(None) is None

    def test_point_to_latlon_swaps_lonlat(self):
        srid = get_srid()
        pt = Point(100, 200, srid=srid)
        lonlat = point_to_lonlat(pt)
        latlon = point_to_latlon(pt)
        assert latlon == (lonlat[1], lonlat[0])

    def test_linestring_to_coords_none(self):
        assert linestring_to_coords(None) == []

    def test_linestring_to_coords_returns_list(self):
        srid = get_srid()
        line = LineString((100, 200), (300, 400), srid=srid)
        result = linestring_to_coords(line)
        assert isinstance(result, list)
        assert len(result) == 2
        # Each coord is [lon, lat]
        assert len(result[0]) == 2


# ---------------------------------------------------------------------------
# GeoJSON API — fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def srid():
    return get_srid()


@pytest.fixture
def site():
    return Site.objects.create(name="GeoAPI Test Site", slug="geoapi-test")


@pytest.fixture
def structures(srid, site):
    return [
        Structure.objects.create(
            name=f"Geo-S{i}",
            geometry=Point(i * 100, i * 100, srid=srid),
            site=site,
            structure_type="manhole",
        )
        for i in range(1, 4)
    ]


@pytest.fixture
def conduits(structures, srid):
    return [
        Pathway.objects.create(
            pathway_type="conduit",
            label=f"Geo-C{i}",
            start_structure=structures[i],
            end_structure=structures[i + 1],
            geometry=LineString(
                (i * 100, i * 100),
                ((i + 1) * 100, (i + 1) * 100),
                srid=srid,
            ),
            length=100,
        )
        for i in range(2)
    ]


@pytest.fixture
def aerial_span(structures, srid):
    return Pathway.objects.create(
        pathway_type="aerial",
        label="Geo-A1",
        start_structure=structures[0],
        end_structure=structures[1],
        geometry=LineString((100, 100), (200, 200), srid=srid),
        length=50,
    )


@pytest.fixture
def direct_buried(structures, srid):
    return Pathway.objects.create(
        pathway_type="direct_buried",
        label="Geo-DB1",
        start_structure=structures[1],
        end_structure=structures[2],
        geometry=LineString((200, 200), (300, 300), srid=srid),
        length=75,
    )


@pytest.fixture
def conduit_bank(structures, srid):
    return Pathway.objects.create(
        pathway_type="conduit_bank",
        label="Geo-CB1",
        start_structure=structures[0],
        end_structure=structures[2],
        geometry=LineString((100, 100), (300, 300), srid=srid),
        length=200,
    )


@pytest.fixture
def occupied_conduit(conduits, _disable_routability_signal):
    """Route a cable through conduits[0], making it and its endpoints occupied."""
    from dcim.models import Cable

    cable = Cable.objects.create(label="geo-occ-cable")
    CableSegment.objects.create(cable=cable, pathway=conduits[0], sequence=1)
    return conduits[0]


@pytest.fixture
def api_client(admin_user):
    return api_client_for(admin_user)


# ---------------------------------------------------------------------------
# GeoJSON API — Structure endpoint
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestStructureGeoAPI:
    def test_features_transformed_to_wgs84(self, api_client, structures):
        resp = api_client.get("/api/plugins/pathways/geo/structures/", format="json")
        data = resp.json()
        for feat in data["features"]:
            assert feat["geometry"] is not None
            assert feat["geometry"]["type"] == "Point"
            assert "coordinates" in feat["geometry"]
            lon, lat = feat["geometry"]["coordinates"]
            # Transformed to WGS84 — coordinates should be in valid range
            assert -180 <= lon <= 180
            assert -90 <= lat <= 90

    def test_etag_header(self, api_client, structures):
        resp = api_client.get("/api/plugins/pathways/geo/structures/", format="json")
        assert "ETag" in resp

    def test_query_count_independent_of_feature_count(self, api_client, srid, site):
        """Every serialized field must load with the page, not one query per feature."""
        url = "/api/plugins/pathways/geo/structures/"
        counts = []
        for total in (2, 6):
            while Structure.objects.count() < total:
                i = Structure.objects.count()
                Structure.objects.create(
                    name=f"Geo-QS{i}",
                    geometry=Point(100 + i, 100 + i, srid=srid),
                    site=site,
                    structure_type="manhole",
                )
            with CaptureQueriesContext(connection) as ctx:
                resp = api_client.get(url, format="json")
            assert len(resp.json()["features"]) == total
            counts.append(len(ctx.captured_queries))
        assert counts[0] == counts[1]

    def test_etag_304_on_second_request(self, api_client, structures):
        resp1 = api_client.get("/api/plugins/pathways/geo/structures/", format="json")
        etag = resp1["ETag"]
        resp2 = api_client.get(
            "/api/plugins/pathways/geo/structures/",
            format="json",
            HTTP_IF_NONE_MATCH=etag,
        )
        assert resp2.status_code == 304

    def test_bbox_filter(self, api_client, structures):
        # Get one structure's WGS84 coords, build tight bbox
        resp = api_client.get("/api/plugins/pathways/geo/structures/", format="json")
        data = resp.json()
        if data["features"]:
            feat = data["features"][0]
            lon, lat = feat["geometry"]["coordinates"]
            bbox = f"{lon - 0.01},{lat - 0.01},{lon + 0.01},{lat + 0.01}"
            resp2 = api_client.get(
                f"/api/plugins/pathways/geo/structures/?bbox={bbox}",
                format="json",
            )
            assert resp2.status_code == 200
            # Should return at least the one structure within bbox
            assert len(resp2.json()["features"]) >= 1

    def test_bbox_filter_excludes_far_features(self, api_client, structures):
        # Use a bbox far from any structures
        resp = api_client.get(
            "/api/plugins/pathways/geo/structures/?bbox=170,80,171,81",
            format="json",
        )
        assert resp.status_code == 200
        assert len(resp.json()["features"]) == 0

    def test_zoom_param_below_cap_returns_features_with_etag(self, api_client, structures):
        """The zoom branch of StructureGeoViewSet.list dispatches between plain
        features and clustering; under the result cap it must return the
        features themselves, ETag intact."""
        resp = api_client.get("/api/plugins/pathways/geo/structures/?zoom=10", format="json")
        assert resp.status_code == 200
        assert len(resp.json()["features"]) == len(structures)
        assert resp["ETag"]

    def test_zoom_branch_honors_etag_304(self, api_client, structures):
        resp1 = api_client.get("/api/plugins/pathways/geo/structures/?zoom=10", format="json")
        resp2 = api_client.get(
            "/api/plugins/pathways/geo/structures/?zoom=10",
            format="json",
            HTTP_IF_NONE_MATCH=resp1["ETag"],
        )
        assert resp2.status_code == 304

    def test_zoom_above_cap_returns_clusters(self, api_client, structures, geo_cap):
        """Over the result cap the zoom branch aggregates into grid clusters;
        every structure must be accounted for in the cluster counts."""
        geo_cap(2)
        resp = api_client.get("/api/plugins/pathways/geo/structures/?zoom=8", format="json")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_count"] == len(structures)
        assert data["features"], "expected at least one cluster feature"
        for feat in data["features"]:
            assert feat["properties"]["cluster"] is True
        assert sum(f["properties"]["point_count"] for f in data["features"]) == len(structures)

    def test_invalid_bbox_ignored(self, api_client, structures):
        resp = api_client.get(
            "/api/plugins/pathways/geo/structures/?bbox=invalid",
            format="json",
        )
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# GeoJSON API — Pathway endpoint (conduits, aerial, direct buried, banks)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestPathwayGeoAPI:
    def test_pathway_etag(self, api_client, conduits):
        resp1 = api_client.get("/api/plugins/pathways/geo/pathways/", format="json")
        etag = resp1.get("ETag")
        assert etag
        resp2 = api_client.get(
            "/api/plugins/pathways/geo/pathways/",
            format="json",
            HTTP_IF_NONE_MATCH=etag,
        )
        assert resp2.status_code == 304

    def test_query_count_independent_of_feature_count(self, api_client, structures, srid):
        """Each feature carries its anchors: they must load with the page, not one query per feature."""

        def bank(i):
            return Pathway.objects.create(
                pathway_type="conduit_bank",
                label=f"Geo-QC{i}",
                start_structure=structures[0],
                end_structure=structures[2],
                geometry=LineString((100, 100), (300, 300 + i), srid=srid),
            )

        url = "/api/plugins/pathways/geo/pathways/?pathway_type=conduit_bank"
        counts = []
        for total in (2, 6):
            while Pathway.objects.filter(pathway_type="conduit_bank").count() < total:
                bank(Pathway.objects.count())
            with CaptureQueriesContext(connection) as ctx:
                resp = api_client.get(url, format="json")
            assert len(resp.json()["features"]) == total
            counts.append(len(ctx.captured_queries))
        assert counts[0] == counts[1]


# ---------------------------------------------------------------------------
# GeoJSON API -- result cap: refuse rather than truncate
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestGeoResultCap:
    """Over the result cap a layer endpoint returns no features and says so,
    instead of an arbitrary subset that looks complete on the map."""

    def test_over_cap_refuses_with_count(self, api_client, conduits, geo_cap):
        geo_cap(len(conduits) - 1)
        resp = api_client.get("/api/plugins/pathways/geo/pathways/", format="json")
        assert resp.status_code == 200
        data = resp.json()
        assert data["features"] == []
        assert data["too_many"] is True
        assert data["count"] == len(conduits)
        # Cached like any other answer, so a client revalidates instead of refetching
        assert resp["ETag"]

    def test_at_cap_returns_every_feature(self, api_client, conduits, geo_cap):
        geo_cap(len(conduits))
        data = api_client.get("/api/plugins/pathways/geo/pathways/", format="json").json()
        assert len(data["features"]) == len(conduits)
        assert "too_many" not in data

    def test_structures_without_zoom_refuse_over_cap(self, api_client, structures, geo_cap):
        """Without ``zoom`` there is no cluster fallback, so structures refuse too."""
        geo_cap(1)
        data = api_client.get("/api/plugins/pathways/geo/structures/", format="json").json()
        assert data["features"] == []
        assert data["count"] == len(structures)


# ---------------------------------------------------------------------------
# GeoJSON API — exclude_status (issue #68: hide inactive infrastructure)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestExcludeStatus:
    def test_structures_exclude_status(self, api_client, structures):
        retired = structures[0]
        retired.status = "retired"
        retired.save()
        resp = api_client.get(
            "/api/plugins/pathways/geo/structures/?exclude_status=retired",
            format="json",
        )
        assert resp.status_code == 200
        ids = [f["id"] for f in resp.json()["features"]]
        assert retired.pk not in ids
        assert len(ids) == len(structures) - 1

    def test_conduits_exclude_multiple_statuses(self, api_client, conduits):
        conduits[0].status = "retired"
        conduits[0].save()
        conduits[1].status = "abandoned"
        conduits[1].save()
        resp = api_client.get(
            "/api/plugins/pathways/geo/pathways/?pathway_type=conduit&exclude_status=retired&exclude_status=abandoned",
            format="json",
        )
        assert resp.json()["features"] == []

    def test_exclude_status_accepts_comma_separated_values(self, api_client, conduits):
        """The map frontend sends one comma-joined param."""
        conduits[0].status = "retired"
        conduits[0].save()
        conduits[1].status = "abandoned"
        conduits[1].save()
        resp = api_client.get(
            "/api/plugins/pathways/geo/pathways/?pathway_type=conduit&exclude_status=retired,abandoned",
            format="json",
        )
        assert resp.json()["features"] == []

    def test_exclude_status_changes_etag(self, api_client, conduits):
        conduits[0].status = "retired"
        conduits[0].save()
        plain = api_client.get("/api/plugins/pathways/geo/pathways/?pathway_type=conduit", format="json")
        excluded = api_client.get(
            "/api/plugins/pathways/geo/pathways/?pathway_type=conduit&exclude_status=retired",
            format="json",
        )
        assert plain["ETag"] != excluded["ETag"]

    def test_circuit_layer_ignores_exclude_status(self, api_client, db):
        # CircuitGeometry has no own status field; the param must not 500
        resp = api_client.get(
            "/api/plugins/pathways/geo/circuits/?exclude_status=retired",
            format="json",
        )
        assert resp.status_code == 200

    def test_info_counts_respect_exclude_status(self, api_client, structures, conduits):
        conduits[0].status = "retired"
        conduits[0].save()
        structures[0].status = "abandoned"
        structures[0].save()
        resp = api_client.get(
            "/api/plugins/pathways/geo/info/?exclude_status=retired&exclude_status=abandoned",
            format="json",
        )
        counts = resp.json()["counts"]
        assert counts["conduits"] == len(conduits) - 1
        assert counts["structures"] == len(structures) - 1

    def test_info_etag_varies_with_exclude_status(self, api_client, structures):
        plain = api_client.get("/api/plugins/pathways/geo/info/", format="json")
        excluded = api_client.get(
            "/api/plugins/pathways/geo/info/?exclude_status=retired",
            format="json",
        )
        assert plain["ETag"] != excluded["ETag"]

    def test_info_lists_available_statuses(self, api_client, db):
        resp = api_client.get("/api/plugins/pathways/geo/info/", format="json")
        statuses = resp.json()["statuses"]
        values = [s["value"] for s in statuses]
        assert "active" in values
        assert "retired" in values
        for s in statuses:
            assert set(s) == {"value", "label", "color"}


# ---------------------------------------------------------------------------
# GeoJSON API — ?occupied= (Hide unoccupied map toggle)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestOccupiedParam:
    def test_cluster_counts_respect_occupied(self, api_client, structures, occupied_conduit, geo_cap):
        """The clustered branch must aggregate the same filtered queryset the
        plain branch serializes, or cluster counts disagree with the points
        rendered after zooming in. Regression scope: issue #112."""
        geo_cap(1)
        resp = api_client.get("/api/plugins/pathways/geo/structures/?zoom=8&occupied=true", format="json")
        assert resp.status_code == 200
        data = resp.json()
        # occupied_conduit runs structures[0] -> structures[1]; structures[2] is empty
        assert data["total_count"] == 2
        assert sum(f["properties"]["point_count"] for f in data["features"]) == 2

    def test_info_counts_respect_occupied(self, api_client, structures, conduits, occupied_conduit):
        resp = api_client.get("/api/plugins/pathways/geo/info/?occupied=true", format="json")
        counts = resp.json()["counts"]
        assert counts["conduits"] == 1
        assert counts["structures"] == 2

    def test_info_etag_varies_with_occupied(self, api_client, structures, conduits, occupied_conduit):
        plain = api_client.get("/api/plugins/pathways/geo/info/", format="json")
        occupied = api_client.get("/api/plugins/pathways/geo/info/?occupied=true", format="json")
        assert plain["ETag"] != occupied["ETag"]


# ---------------------------------------------------------------------------
# GeoJSON API — /info endpoint
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestMapInfoAPI:
    URL = "/api/plugins/pathways/geo/info/"

    def test_returns_counts_keys(self, api_client, structures, conduits, conduit_bank, aerial_span, direct_buried):
        resp = api_client.get(self.URL, format="json")
        assert resp.status_code == 200
        data = resp.json()
        assert "counts" in data
        counts = data["counts"]
        for key in (
            "structures",
            "conduit_banks",
            "conduits",
            "aerial_spans",
            "direct_buried",
            "submarine",
            "circuits",
        ):
            assert key in counts
            assert isinstance(counts[key], int)

    def test_counts_match_objects(self, api_client, structures, conduits, conduit_bank, aerial_span, direct_buried):
        resp = api_client.get(self.URL, format="json")
        counts = resp.json()["counts"]
        # Conduit endpoint excludes those in a bank; both fixture conduits stand alone
        assert counts["structures"] == len(structures)
        assert counts["conduit_banks"] == 1
        assert counts["conduits"] == len(conduits)
        assert counts["aerial_spans"] == 1
        assert counts["direct_buried"] == 1

    def test_empty_bbox(self, api_client, structures, conduits):
        # Bbox far from any feature
        resp = api_client.get(f"{self.URL}?bbox=170,80,171,81", format="json")
        assert resp.status_code == 200
        counts = resp.json()["counts"]
        assert counts["structures"] == 0
        assert counts["conduits"] == 0

    def test_bbox_filters_results(self, api_client, structures, conduits):
        # Without bbox we should see every feature
        full = api_client.get(self.URL, format="json").json()
        # A bbox far from any feature should match nothing
        far = api_client.get(f"{self.URL}?bbox=170,80,171,81", format="json").json()
        assert full["counts"]["structures"] >= far["counts"]["structures"]
        assert full["counts"]["structures"] > 0
        assert far["counts"]["structures"] == 0

    def test_etag_header_present(self, api_client, structures):
        resp = api_client.get(self.URL, format="json")
        assert resp.get("ETag")

    def test_etag_304_on_match(self, api_client, structures):
        resp1 = api_client.get(self.URL, format="json")
        etag = resp1["ETag"]
        resp2 = api_client.get(self.URL, format="json", HTTP_IF_NONE_MATCH=etag)
        assert resp2.status_code == 304

    def test_invalid_bbox_ignored(self, api_client, structures):
        resp = api_client.get(f"{self.URL}?bbox=garbage", format="json")
        assert resp.status_code == 200
        assert resp.json()["counts"]["structures"] >= len(structures)

    def test_excludes_banked_conduits(self, api_client, conduit_bank, srid):
        # A conduit that lives inside a bank should not be counted in "conduits"
        Pathway.objects.create(
            pathway_type="conduit",
            label="In-bank",
            parent=conduit_bank,
            position="A1",
            geometry=LineString((100, 100), (300, 300), srid=srid),
            length=200,
        )
        resp = api_client.get(self.URL, format="json")
        counts = resp.json()["counts"]
        assert counts["conduit_banks"] == 1
        # The banked conduit is not counted in the conduits layer
        assert counts["conduits"] == 0

    def test_returns_bbox_when_supplied(self, api_client, structures):
        bbox = "-10,-10,10,10"
        resp = api_client.get(f"{self.URL}?bbox={bbox}", format="json")
        data = resp.json()
        assert data.get("bbox") == [-10.0, -10.0, 10.0, 10.0]

    def test_thresholds_in_response(self, api_client, structures):
        resp = api_client.get(self.URL, format="json")
        data = resp.json()
        assert "thresholds" in data
        t = data["thresholds"]
        assert t["structures"] == {"cluster": 200, "hide": 5000}
        # A pathway layer is withheld only when the endpoint could not draw it whole
        for key in ("conduit_banks", "conduits", "aerial_spans", "direct_buried", "submarine"):
            assert t[key] == {"hide": 2000}
        assert t["circuits"] == {"hide": 500}

    def test_pathway_hide_follows_configured_cap(self, api_client, structures, geo_cap):
        """An operator who changes ``max_geo_results`` moves the pathway hide
        point with it, so the map withholds a layer exactly where its endpoint
        would start refusing."""
        geo_cap(750)
        t = api_client.get(self.URL, format="json").json()["thresholds"]
        assert t["conduits"] == {"hide": 750}
        assert t["circuits"] == {"hide": 500}

    def test_plugin_config_threshold_override(self, api_client, structures, settings):
        # Shallow-merged per-layer key
        settings.PLUGINS_CONFIG = {
            **settings.PLUGINS_CONFIG,
            "netbox_pathways": {
                **settings.PLUGINS_CONFIG.get("netbox_pathways", {}),
                "map_thresholds": {"conduit_banks": {"hide": 1500}},
            },
        }
        resp = api_client.get(self.URL, format="json")
        t = resp.json()["thresholds"]
        assert t["conduit_banks"] == {"hide": 1500}
        # Other layers keep their defaults
        assert t["structures"] == {"cluster": 200, "hide": 5000}
        assert t["conduits"] == {"hide": 2000}

    def test_external_reference_layer_counted(self, api_client, conduits):
        from netbox_pathways.registry import LayerStyle, MapLayerRegistration, registry

        # Reference-mode layer: queryset of Conduits, geometry via start_structure FK
        registry.register(
            MapLayerRegistration(
                name="ext_ref",
                label="External Ref",
                geometry_type="Point",
                source="reference",
                queryset=lambda r: Pathway.objects.filter(pathway_type="conduit"),
                geometry_field="start_structure",
                style=LayerStyle(color="#000"),
                max_features=42,
            )
        )
        try:
            resp = api_client.get(self.URL, format="json")
        finally:
            registry.unregister("ext_ref")
        data = resp.json()
        assert "external" in data["counts"]
        assert data["counts"]["external"]["ext_ref"] == len(conduits)
        assert data["thresholds"]["external"]["ext_ref"] == {"hide": 42}

    def test_external_tuple_geometry_field_counted_with_bbox(self, api_client):
        """MapInfoView._count must resolve tuple geometry_fields the same way
        the GeoJSON endpoint does, or a layer renders while its count is
        missing and the client's gating breaks (#90)."""
        from dcim.models import Location, Site
        from django.contrib.gis.geos import LineString, Point

        from netbox_pathways.geo import get_srid, to_leaflet
        from netbox_pathways.models import Structure
        from netbox_pathways.registry import LayerStyle, MapLayerRegistration, registry

        srid = get_srid()
        site = Site.objects.create(name="Info-Site", slug="info-site")
        loc = Location.objects.create(name="Info-HH", slug="info-hh", site=site)
        anchor = Structure.objects.create(name="INFO-S0", geometry=Point(0, 0, srid=srid))
        identity = Structure.objects.create(name="INFO-HH", geometry=Point(10, 20, srid=srid), site=site, location=loc)
        Pathway.objects.create(
            pathway_type="conduit",
            label="INFO-C1",
            start_structure=anchor,
            end_location=loc,
            geometry=LineString((0, 0), (10, 20), srid=srid),
        )

        registry.register(
            MapLayerRegistration(
                name="ext_tuple",
                label="External Tuple",
                geometry_type="Point",
                source="reference",
                queryset=lambda r: Pathway.objects.filter(label="INFO-C1"),
                geometry_field=("end_location", "start_structure"),
                style=LayerStyle(color="#000"),
            )
        )
        try:
            # bbox tightly around the identity structure, away from the anchor
            pt = to_leaflet(identity.geometry)
            bbox = f"{pt.x - 0.001},{pt.y - 0.001},{pt.x + 0.001},{pt.y + 0.001}"
            resp = api_client.get(self.URL, {"bbox": bbox}, format="json")
        finally:
            registry.unregister("ext_tuple")

        assert resp.json()["counts"]["external"]["ext_tuple"] == 1

    def test_url_mode_external_layer_omitted(self, api_client, structures):
        from netbox_pathways.registry import LayerStyle, MapLayerRegistration, registry

        registry.register(
            MapLayerRegistration(
                name="ext_url",
                label="External URL",
                geometry_type="LineString",
                source="url",
                url="https://example.com/layer.geojson",
                style=LayerStyle(color="#000"),
            )
        )
        try:
            resp = api_client.get(self.URL, format="json")
        finally:
            registry.unregister("ext_url")
        data = resp.json()
        # url-mode layers are not counted server-side
        assert "ext_url" not in data["counts"].get("external", {})
        assert "ext_url" not in data["thresholds"].get("external", {})


# ---------------------------------------------------------------------------
# MapView -- _data_extent, _resolve_selection and _feature_extent
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestMapViewExtent:
    def test_data_extent_with_structures(self, structures):
        from netbox_pathways.views import MapView

        view = MapView()
        extent = view._data_extent()
        assert extent is not None
        west, south, east, north = extent
        assert west <= east
        assert south <= north

    def test_data_extent_empty_db(self):
        from netbox_pathways.views import MapView

        # Delete all structures and pathways to test empty case
        Structure.objects.all().delete()
        view = MapView()
        view._data_extent()  # should not crash on empty DB

    def test_resolve_selection_structure(self, structures, admin_user):
        from netbox_pathways.views import MapView

        s = structures[0]
        assert MapView._resolve_selection(f"structure-{s.pk}", admin_user) == s

    @pytest.mark.parametrize("param", ["unknown-123", "noid", "structure-999999", None])
    def test_resolve_selection_unresolvable(self, param, admin_user):
        from netbox_pathways.views import MapView

        assert MapView._resolve_selection(param, admin_user) is None

    def test_feature_extent_structure_is_wgs84(self, structures):
        from netbox_pathways.views import MapView

        west, south, east, north = MapView._feature_extent(structures[0])
        assert -180 <= west <= east <= 180
        assert -90 <= south <= north <= 90

    def test_feature_extent_conduit(self, conduits):
        from netbox_pathways.views import MapView

        assert MapView._feature_extent(conduits[0]) is not None


# ---------------------------------------------------------------------------
# MapView.get — select param triggers feature extent
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestMapViewSelect:
    def test_select_param_sets_bounds(self, structures, admin_user):
        content = render_map(f"select=structure-{structures[0].pk}", user=admin_user)
        assert parse_json_script(content, "pathways-map-init")["bounds"] is not None

    def test_select_param_invalid_uses_fallback(self, admin_user):
        content = render_map("select=bad-999", user=admin_user)
        config = parse_json_script(content, "pathways-map-init")
        assert config["select"] == "bad-999"
        assert config["bounds"] is None


# ---------------------------------------------------------------------------
# GeoJSON API -- object permission enforcement
# ---------------------------------------------------------------------------


@pytest.fixture
def tenant_structures(srid, site):
    """Two structures in different tenants, for constraint tests."""
    from tenancy.models import Tenant

    tenant_a = Tenant.objects.create(name="Geo Tenant A", slug="geo-tenant-a")
    tenant_b = Tenant.objects.create(name="Geo Tenant B", slug="geo-tenant-b")
    a = Structure.objects.create(
        name="Geo-Perm-A",
        structure_type="manhole",
        tenant=tenant_a,
        geometry=Point(100, 100, srid=srid),
        site=site,
    )
    b = Structure.objects.create(
        name="Geo-Perm-B",
        structure_type="manhole",
        tenant=tenant_b,
        geometry=Point(200, 200, srid=srid),
        site=site,
    )
    return a, b


@pytest.fixture
def constrained_client(tenant_structures):
    """API client for a user whose Structure view permission is constrained to tenant A."""
    user = user_with_view_permission("geo-constrained", Structure, {"tenant__slug": "geo-tenant-a"})
    return api_client_for(user)


@pytest.mark.django_db
class TestGeoObjectPermissions:
    """Regression tests for issue #123: geo endpoints leaked objects across
    ObjectPermission constraints (multi-tenant isolation bypass)."""

    def test_structures_endpoint_honours_constraints(self, constrained_client, tenant_structures):
        resp = constrained_client.get("/api/plugins/pathways/geo/structures/", format="json")
        assert resp.status_code == 200
        names = {f["properties"]["name"] for f in resp.json()["features"]}
        assert names == {"Geo-Perm-A"}

    def test_info_counts_honour_constraints(self, constrained_client, tenant_structures):
        resp = constrained_client.get("/api/plugins/pathways/geo/info/", format="json")
        assert resp.status_code == 200
        # Only the tenant-A structure may be counted; the user holds no
        # permission at all on the other layer models, so those count 0.
        counts = resp.json()["counts"]
        assert counts["structures"] == 1
        assert counts["conduits"] == 0
