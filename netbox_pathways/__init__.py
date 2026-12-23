import logging

from netbox.plugins import PluginConfig

__version__ = "0.4.0"

logger = logging.getLogger(__name__)


class NetBoxPathwaysConfig(PluginConfig):
    name = "netbox_pathways"
    verbose_name = "NetBox Pathways"
    description = "Physical cable plant infrastructure documentation with GIS capabilities"
    version = __version__
    author = "Jonathan Senecal"
    author_email = "contact@jonathansenecal.com"
    base_url = "pathways"
    min_version = "4.7.0"
    graphql_schema = "graphql.schema.schema"
    required_settings = ["srid"]
    default_settings = {
        "map_center_lat": 45.5017,
        "map_center_lon": -73.5673,
        "map_zoom": 10,
        "map_tiles": "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
        "map_max_native_zoom": 19,
        # Zoom-out floor for the geometry edit widget (full-page map stays at
        # 1); 14 shows about 5 km across a typical widget at mid-latitudes
        "map_widget_min_zoom": 14,
        # Zoom at or above which structures with an area geometry draw their
        # real footprint; below it they collapse to a single icon marker
        "map_structure_polygon_zoom": 18,
        "map_attribution": "&copy; OpenStreetMap contributors",
        "map_overlays": [],
        # Decimal digits shown on computed geo_length values (0 = whole metres)
        "geo_length_decimals": 2,
        # Most features a map layer endpoint returns for one request; over it
        # the endpoint refuses instead of sending a partial layer. Pathway
        # layers hide on the map at the same count unless map_thresholds says
        # otherwise
        "max_geo_results": 2000,
    }
    django_apps = [
        "django.contrib.gis",
        "rest_framework_gis",
    ]

    # Populated in ready(), consumed by template_content.py
    _map_config = {}

    def ready(self):
        from django.conf import settings

        plugin_cfg = settings.PLUGINS_CONFIG.get("netbox_pathways", {})
        max_zoom = 22

        base_layers = plugin_cfg.get("map_base_layers")
        if base_layers:
            tiles = []
            for layer in base_layers:
                tile = dict(layer.items())
                tile.setdefault("maxZoom", max_zoom)
                tiles.append(tile)
        else:
            tiles_url = plugin_cfg.get(
                "map_tiles",
                "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
            )
            max_native = plugin_cfg.get("map_max_native_zoom", 19)
            attribution = plugin_cfg.get(
                "map_attribution",
                "&copy; OpenStreetMap contributors",
            )
            tiles = [
                {
                    "name": "Street",
                    "url": tiles_url,
                    "maxZoom": max_zoom,
                    "maxNativeZoom": max_native,
                    "attribution": attribution,
                },
                {
                    "name": "Satellite",
                    "url": (
                        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
                    ),
                    "maxZoom": max_zoom,
                    "maxNativeZoom": 19,
                    "attribution": "Esri World Imagery",
                },
            ]

        NetBoxPathwaysConfig._map_config = {
            "baseLayers": tiles,
            "center": [
                plugin_cfg.get("map_center_lat", 45.5017),
                plugin_cfg.get("map_center_lon", -73.5673),
            ],
            "zoom": plugin_cfg.get("map_zoom", 10),
            "minZoom": 1,
            "maxZoom": max_zoom,
            "widgetMinZoom": plugin_cfg.get("map_widget_min_zoom", 14),
            "structurePolygonZoom": plugin_cfg.get("map_structure_polygon_zoom", 18),
        }

        super().ready()

        from django.core.checks import register

        from . import signals  # noqa: F401
        from .branching import register_branching_resolvers
        from .checks import check_geometry_column_srids

        register(check_geometry_column_srids)
        register_branching_resolvers()

        logger.info("%s plugin loaded", self.name)


config = NetBoxPathwaysConfig
