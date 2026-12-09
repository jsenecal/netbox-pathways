# Map Widget On Forms

Every model with a geographic field is edited through a map widget
embedded in the NetBox add/edit form. The widget has two tabs:

- **Map** -- a Leaflet/geoman editor with draw tools and helper buttons.
- **Coordinates** -- a free-text editor accepting GeoJSON, WKT, or DMS.

Both tabs share a single hidden field, so edits in one show up in the
other on tab switch. This page covers what you can do with each tab and
how the widget interacts with the rest of the form.

## Where It Appears

| Model            | Geometry field        | Geometry type                 |
|------------------|-----------------------|-------------------------------|
| Structure        | `geometry`            | Point or Polygon              |
| Pathway (every type) | `geometry`        | LineString                    |
| SiteGeometry     | `geometry`            | Point or Polygon              |
| CircuitGeometry  | `path`                | LineString                    |

The widget configuration (tile layers, default centre, default zoom) is
read from `PLUGINS_CONFIG['netbox_pathways']`. See
[Configuration](../getting-started/configuration.md).

## Drawing Tools

The toolbar in the top-left of the widget shows tools appropriate to the
field's geometry type.

### Points

- **Marker tool** - click anywhere on the map to drop the point.
- **Drag** - move an existing marker by dragging.
- **Delete** - select the marker and press Delete or use the trash icon
  in the toolbar.

### LineStrings

- **Line tool** - click to start, click again to add vertices, double-
  click to finish.
- **Edit vertices** - click the line, then drag any vertex. Drag the
  midpoint diamonds to insert a new vertex.
- **Endpoint snapping** - the first and last vertex snap to the start
  and end chosen in the form, when drawn close to them. See
  [Start And End On The Map](#start-and-end-on-the-map).

### Polygons

- **Polygon tool** - click vertices in order, double-click to close.
- **Edit** - drag vertices or midpoints exactly as for lines. The shape
  closes automatically.

## Start And End On The Map

On the Pathway form the map and the Start/End fields follow each other,
so the line you draw and the endpoints you select cannot quietly
disagree.

**Choosing in the form shows on the map.** Selecting a start or end
structure, location or conduit junction draws a locked orange marker
where that end lands -- the structure itself (a dashed outline for a
building footprint), the structure a location is attached to, or the
junction's point on its trunk conduit -- and, when no line is drawn
yet, moves the map to it. A location that no structure encloses has
nothing to show.

**Drawing on the map fills the form.** When you finish or edit a line
and its first or last vertex sits on a structure, that structure becomes
the Start or End structure and the vertex lands exactly on it:

- Only an empty side is filled: one with no structure, location or
  junction selected. What you selected yourself is never replaced.
- A side the map filled keeps following the line: drag that end onto
  another structure and the selection changes with it; drag it away from
  every structure and the selection is cleared. Change the field by hand
  and it is yours from then on. (After the form reloads -- a pathway
  type change, a validation error -- every filled side counts as
  selected by hand.)
- The nearby structures layer must be on (see
  [below](#nearby-structures-reference-layer)), so you can see what the
  end will attach to. The widget says so once when it is off.
- "On a structure" means within 20 pixels on screen, and never farther
  than 25 metres or closer than the 1 metre a save accepts anyway;
  inside a building footprint always counts. The server measures in
  the units of the storage SRID, so these distances assume a projected,
  metre-based one (see
  [Snapping And Tolerance](#snapping-and-tolerance)).
- When two structures are about equally close (a pole and its riser at
  the same spot), nothing is picked and a notice asks you to choose in
  the field.
- Nothing is picked while a **Parent** is selected: the pathway inherits
  the parent's endpoints.
- Only structures are picked. Locations and conduit junctions are chosen
  in their fields; the map then shows and snaps to them as above.
- Only the line's two ends attach. Intermediate vertices never snap to
  structures, and coordinates typed in the Coordinates tab or added with
  the point helpers do not pick anything.

**An end snaps only when it is close.** An end moves onto its selected
structure or junction when it is within the same 20 pixels and 25
metres. Farther away it stays where you drew it and a notice says so,
for example `End is 140 m from MH-100; move it onto the structure or
change End structure. The form will not save as drawn.` Either the line
or the selection is wrong, and the widget does not guess which. Two
exceptions:

- An end drawn inside a building footprint, on a side that names a
  location, is an indoor end and stays where it is. (When the side names
  the building itself the end lands on the outline.)
- An aerial span is always the straight line between its two structures:
  once both are known the line is redrawn between them whatever was
  drawn. An end the map filled still follows a drag: drop it on another
  structure and the span is redrawn to that one.

Lines are not reversed for you: if you draw from the end structure to
the start structure, both ends report that they are far from their
structure.

## Snapping And Tolerance

The map only keeps the editor honest; the save decides.

When you draw or edit a pathway `geometry`, the plugin's `Pathway.clean()` method
checks each endpoint against the related Structure or Junction:

- For Point structures, the path endpoint must be within
  **1.0 metre** of the structure's point. If it is, the endpoint is
  snapped exactly onto the structure point. If not, you get a
  `ValidationError` on submit.
- For Polygon structures, the endpoint must be inside the polygon or
  within 1.0 metre of its boundary. Endpoints inside the polygon are
  snapped onto the boundary at the closest point. Outside that
  tolerance, submit fails.
- For Junctions, the endpoint must be within 1.0 metre of the
  junction's location (which is interpolated from the trunk
  conduit's geometry).

The 1 metre tolerance is in the units of your storage SRID. If you have
configured a degree-based SRID like `4326`, "1 metre" really means
"1 degree", which is far too lax. Use a metric projected SRID for
production deployments. See [SRID Selection](../getting-started/srid.md).

## Coordinate Reference Systems In The Widget

The widget uses Leaflet, which is hard-coded to WGS84. Behind the
scenes:

1. Stored geometry is read from the database in your storage SRID.
2. PostGIS transforms it to EPSG:4326 before serialising.
3. Leaflet displays it.
4. On save, the widget posts WGS84 GeoJSON; the plugin transforms back
   to the storage SRID before writing to the database.

You should never have to enter raw coordinates in your storage SRID
manually. If you do need to (for instance, copying a coordinate from
another system or recording field-survey GPS data), use the
**Coordinates** tab or one of the point helpers described below.

## Manual Coordinate Entry

Switch to the **Coordinates** tab to paste or hand-edit geometry as
free text. The parser is forgiving and accepts:

- **GeoJSON** -- a `Geometry`, a `Feature` (the `geometry` is unwrapped),
  or a `FeatureCollection` (the first feature wins). Pretty-printed JSON
  is fine.
- **WKT** -- `POINT(lon lat)`, `LINESTRING(lon lat, lon lat, ...)`, or
  `POLYGON((lon lat, ...))`. Case-insensitive, whitespace-tolerant.
- **DMS** -- e.g. `45 30 15 N 73 34 00 W` or `45°30'15"N 73°34'00"W`.
  N/S/E/W letters are optional; if omitted, the parser assumes the
  Google-Maps convention of latitude-first.
- **Decimal lat,lon** -- e.g. `41.40338, 2.17403`. Latitude first
  (Google Maps style). Whitespace or comma separator.

All coordinates are interpreted as WGS84 (EPSG:4326). Parse errors are
shown inline below the textarea; the previous geometry is preserved
until you submit a valid value or switch tabs.

## Map Tab Helpers

The Map tab has a small toolbar above the map:

- **Use my location** -- calls `navigator.geolocation` to drop a marker
  at your current position. Requires HTTPS (browsers refuse on plain
  HTTP) and the user must grant permission. Best used on a phone or
  tablet during a field survey.
- **Paste lat/lon...** -- opens an inline two-field form. Type a
  latitude and a longitude (decimal degrees), press Enter or click
  **Add**. Coordinates are validated against `[-90, 90]` / `[-180, 180]`.

### Point widgets

The helpers set or replace the marker at the chosen location.

### LineString widgets

The helpers append a vertex to the existing line. When no line has been
started yet, the first invocation stashes the point as a pending vertex
(shown as a faded marker with a "Pending vertex (1 of 2)" tooltip) and
the info slot shows `Vertex 1 of 2 saved -- add one more to form a line.`
The second invocation materializes a two-vertex LineString. Drawing a
shape with the geoman tool or trashing the geometry clears any pending
vertex.

## Full Screen

The **Full screen** button (the expand icon in the top-right corner of
the map) grows the map to fill the browser window. The 400px box that
fits beside a form is cramped for tracing a route with many
intermediate vertices; full screen removes the constant zoom-and-pan
without leaving the form.

Press **Escape** or click the button again (it turns into a collapse
icon) to return. Nothing is lost on the way in or out -- the geometry
is held in the form field the entire time, and the form is still there,
underneath, when you come back.

If the paste-coordinate panel is open, the first Escape closes that
panel and leaves full screen alone.

## Nearby Structures Reference Layer

The Map tab can show the structures already recorded in the plugin as
faded, read-only markers, so you can line the geometry up against the
surrounding plant without flipping between the form and the
infrastructure map. A toolbar button (the multi-marker icon under the
point helpers) toggles the layer; the choice is remembered in the
browser across forms and defaults to on. The button fills with the
accent colour while the layer is on, and its tooltip reads **Hide
nearby structures**; unfilled with **Show nearby structures** means the
layer is off.

- Markers reuse the shapes and colours of the main infrastructure map
  at reduced size and opacity, and they never intercept clicks --
  clicking "through" a reference marker places a vertex at that spot
  as usual.
- The layer fetches the current viewport from the GeoJSON API on every
  pan or zoom, starting at zoom 13. Structure names appear as labels
  from zoom 17. Structures sitting exactly on the pathway's locked
  start/end markers are hidden so those stay visible, and reappear when
  the endpoint is changed.
- On a Structure form, the structure being edited is left out of the
  layer -- otherwise its own faded copy would sit under the editable
  marker, and stay behind as a ghost at the old position once you moved
  the marker. Other structures at the same spot are still drawn, since
  coincident plant is exactly the context the layer is for.
- Reference markers never attract a vertex while you draw or drag. On
  the Pathway form, a line's first or last vertex left on one sets that
  structure as Start or End when the side is still empty (see
  [Start And End On The Map](#start-and-end-on-the-map)); intermediate
  vertices never attach. If a run physically passes intermediate
  structures, model it as one span per adjacent structure pair rather
  than bending a single polyline through them.

## CSV Bulk Import

The same forgiving parser is wired into the bulk-import forms for
`Structure` (column name `geometry`), `SiteGeometry` (column name
`geometry`), and the LineString models `Pathway` (column name
`geometry`) and `CircuitGeometry` (column name `path`). Spreadsheets can
supply any of the textarea
formats:

- GeoJSON Geometry, Feature, or FeatureCollection
- WKT (`POINT(lon lat)` or `LINESTRING(lon lat, lon lat, ...)`)
- DMS with N/S/E/W hemispheres
- DMS without hemispheres (lat-first)
- Decimal `lat, lon` pairs in Google Maps order

Coordinates are interpreted as WGS84 and reprojected to the configured
storage SRID at save time. The pathway `geometry` column may be left empty: rows
whose endpoints are both structures get a straight-line path between
the two structures auto-generated at import time (the same fallback the
interactive form applies), and location-to-location (indoor) rows need
no geographic path at all. The auto-generated or omitted geometry can
be refined later through the form widget.

## Multiple Base Layers

If `map_base_layers` is configured (typically Mapbox), the widget shows
a layer control in the top-right where you can switch between Street,
Light, Dark, and Satellite styles. The selection is per-tab, not
persisted.

## Detail-Page Mini Maps

Detail pages for the same models embed a smaller, read-only version of
the same map showing only that record. The mini map uses the same tile
configuration as the form widget.
