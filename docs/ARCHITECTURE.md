# ArchiVision architecture

## Data flow

```
upload ─► processor (image / PDF / DXF / DWG→DXF) ─► recognition ─► IAR (iar.json)
                                                                   │  ▲
                                                 2D editor edits ──┘  │ recompute-rooms
                                                                   ▼
                                    configuration ─► reconstructor ─► scene (model_3d.json)
                                                                   ▼
                                     customisation + furniture ─► exporter (GLB / glTF / OBJ)
IAR + scene ─► plan_exports (DXF / PDF), drawing_sheets (PDF), ifc_export (IFC4),
               quantities (CSV), design_checks
```

Analysis and 3D generation run as FastAPI background tasks. The project status moves
`uploaded → analyzing → analyzed → generating_3d → ready`, with `error` on failure. The
frontend polls the status. While a project is busy, endpoints that would change it return
409. Saving any architectural change (IAR, config or calibration) deletes the generated scene
and sets the status back to `analyzed`, so a model built from an older plan is never shown or
exported.

## Processors (`backend/app/processors/`)

- `image_processor.py`: page rectification for photos (perspective and lighting), skew correction,
  resolution normalisation, denoising, adaptive and Otsu thresholding,
  morphological cleanup, wall mask, thin-line (glazing) mask.
- `pdf_processor.py`: vector paths and text with PyMuPDF when the PDF has them, otherwise
  rasterisation.
- `dxf_processor.py`: `LINE`, `LWPOLYLINE`, `POLYLINE`, `ARC`, `TEXT`, `MTEXT` and `INSERT`
  entities, with the scale taken from `$INSUNITS`.
- `dwg_processor.py`: calls an external converter (`ODAFileConverter`, `dwg2dxf`); if none is
  installed, the upload fails with a clear error.

The straightened image is used for the preview, OCR and recognition alike, so they share one
coordinate system. PDFs with text or vector content are not straightened, because their text and
line positions come from page coordinates.

## Recognition (`backend/app/recognition/`)

- `wall_detector.py`: skeletonise, then Hough segments. Collinear segments are merged (the
  merge frame is re-evaluated after every merge), endpoints are snapped into a graph (a
  corner takes X from vertical walls and Y from horizontal walls, so axis-aligned walls stay
  axis-aligned), small corner chamfers are removed, duplicates are dropped, and walls are
  classified as exterior or interior.
- `opening_detector.py`: closes gaps between collinear wall pieces using evidence. The real
  free length is measured on the wall mask. Glazing lines across an exterior gap make it a
  window; a swing arc, or a door-sized gap, makes it a door. A gap with no evidence is left
  open (open-plan passage). For DXF, doors are placed at the centre of the leaf, between the
  hinge and the end of the arc.
- `room_segmenter.py`: `shapely.polygonize` over the wall graph, matched to room labels.
  Also provides:
  - `estimate_scale_from_overall_dimensions`: needs at least two overall dimension labels
    that agree with the wall extents.
  - `rebuild_rooms_from_walls`: used by the 2D editor; carries names and types over by area
    overlap.
- `ocr_extractor.py`: RapidOCR for dimension text (metric and feet-inch).
- `staircase_detector.py`: merges the two edges of each drawn tread, then follows treads of equal
  width at a regular spacing.
- `validator.py`: consistency checks shown in the Diagnostics panel: disconnected walls,
  unintended gaps, duplicate walls, invalid rooms, openings that do not fit their wall,
  furniture outside its room, and furniture collisions.
- `ml_interface.py`: an interface only (`ArchitecturalMLModel`) for plugging in a learned
  segmentation model later. Nothing in the pipeline calls a model today.

### Scale resolution (`services/pipeline.py`)

The scale comes from several sources, in order of preference:

1. CAD units (DXF), which are exact.
2. Room labels with dimensions ("Bedroom 3.5 x 4.0").
3. Overall dimension labels.

When sources 2 and 3 agree within 10% they are averaged. When they disagree, a
`scale_conflict` warning is added. With no evidence the scale is marked `estimated` and
the user is asked to calibrate.

## IAR (`backend/app/schemas/iar.py`)

The IAR is JSON, with coordinates in metres in plan space (x to the right, y down). It
contains `scale`, `config`, `walls`, `doors`, `windows` (each attached to a wall by
`position_ratio`), `rooms`, `staircases`, `dimensions` and `warnings`. Every element carries
`source` (`detected` | `estimated` | `user`) and `confidence`; uncertain elements are
`flagged`. `ArchitecturalConfig` validates its values against each other: ceiling ≤ wall
height, door height < wall height, and sill height + window height < wall height.

### Floors (`geometry/storeys.py`)

Each floor can have its own drawing. The ground floor's files are in the project folder and those
of floor *n* in `floors/<n>/` (`source/`, `preview.png`, `diagnostics/`, and `floor.json` with the
file name and PDF page).

- All elements share one frame in metres, that of the ground-floor drawing, and carry their
  `floor` index. `IARModel` itself holds the ground floor's `scale` and `image_size`. Each further
  drawing has an entry in `floor_plans` with its own scale, image size and `offset`
  (building = pixels / pixels_per_meter + offset).
- `best_offset` tries shifts that put walls, outlines or stairs on top of each other and keeps the
  one with the most wall above wall. `offset_source` records whether the user moved the floor;
  such floors are never moved automatically.
- A drawing without dimensions borrows the ground floor's scale when the sheet size or the
  outline's proportions match. That scale stays `estimated`, with a warning.
- `IARModel.storey(kind, floor)` is the only place that decides which elements a floor has. A
  floor without a drawing or elements of its own repeats the ground floor.
- Analysis reads one floor at a time and merges it, so a failed drawing leaves the others intact.

### Version history (`services/storage.py`)

Before a changed plan is saved, the previous one is copied to `history/<timestamp>.json`. Identical
plans are skipped and the latest 30 are kept. Replacing or
removing the ground-floor drawing clears them; for another floor, only that floor is dropped from them.

## 3D reconstruction (`backend/app/geometry/`)

- `reconstructor.py`:
  - Wall centrelines are buffered by their thickness and unioned into exterior and interior
    solids, then extruded. Openings cut the walls into full-height, sill and lintel parts.
  - Room floors and ceilings are triangulated with `mapbox_earcut`.
  - Slabs, floors and ceilings are left open above stairs. Stairs on the top floor's drawing are
    the flight arriving from below, so they are not built.
  - The foundation slab and the roof follow the building footprint, not its bounding
    box. Storeys are stacked by their own wall height plus the floor thickness
    (`config.storey_base`); a storey without its own height uses `wall_height`.
  - The scene is centred, with Y up (x → x, plan y → z).
- `roof.py`: right-angled outlines are covered by their largest inscribed rectangles and each gets
  its own gable or hip roof; overlaps form the valleys. Convex outlines get one plane per wall.
- `lower_roofs.py`: roofs over what the storey above does not cover. They lean against the wall
  above, unless a door opens onto them.
- `stairs.py`: straight, L-shaped, U-shaped and spiral stairs, all described by one list of treads.
  The model, the plan symbol, the stairwell and walking on the stairs use the same list.
- `quantities.py`: net room areas (inside the wall faces), wall finishes less openings, mesh
  volumes, roof area and counts. Costs use only the rates stored in the customisation.
- `plan_exports.py`: layered DXF in metres (`A-WALL`, `A-DOOR`, `A-WINDOW`, `A-ROOM`, `A-TEXT`) and
  the PDF report.
- `drawing_sheets.py`: plans with dimension chains, elevations, schedules and a title block, drawn in
  millimetres at the largest standard scale that fits the paper. Says so if the scale is estimated.
- `elevations.py`: views of the model as outlines. Nearer faces are cut out of the ones behind them,
  exactly, so the drawing has no hidden or double lines.
- `ifc_export.py`: IFC4 written directly, without a library. Walls, slabs, columns, doors, windows and
  rooms are real building elements with openings and quantities; the rest is triangulated. GlobalIds
  stay the same between exports of a project. Property sets record source, confidence and scale.
- `design_checks.py`: measured values against `LIMITS`. Changed limits are in
  `customization.check_limits`. The result carries the values, so the page can apply a new limit
  without asking the server again.
- `furniture.py` and `furniture_assets.py`: room-type-aware placement of procedural GLB
  assets at real-world sizes, built from the parts in `furniture_shapes.py`. The page asks for them
  with a version number (`furnitureGlbUrl`), to be raised when they change. Positions are relative to
  `customization.furniture_origin` and are shifted if a regenerated model has a different
  centre.
- `exporter.py`: builds a trimesh scene. Hierarchy:
  `archivision_model / {structure, openings, rooms, furniture}`. Named PBR materials:
  `wall_exterior_*`, `wall_interior_*`, `floor_*`, `ceiling`, `door_*`, `window_frame`,
  `glass`, `foundation_concrete`, `roof`. Output formats: GLB, glTF with embedded buffers,
  and OBJ.

## Frontend (`frontend/`)

- `stores/useProjectStore.ts`: one store per open project. It runs analysis and generation by
  polling until the job finishes, saves architecture/config/customisation, and tracks unsaved
  customisation.
- `features/editor2d`: an SVG editor drawn in image-pixel space. Screen and plan coordinates
  are converted with the SVG `getScreenCTM()`, so picking stays exact at any zoom or pan.
  `lib/floors.ts` presents one floor in its own drawing's frame and merges edits back into the
  building. Edits go through an undo/redo history. Saving after wall edits rebuilds the rooms first.
- `features/viewer3d`: React Three Fiber.
  - The lighting environment is generated locally with `Lightformer`s, so no HDR file is
    downloaded.
  - The dollhouse cutaway is a clipping plane 1.2 m above the top visible floor.
  - `lib/collision.ts` turns the vertical wall faces of a storey into line segments; the walker is
    a 22 cm circle pushed out of them, so it slides along walls and fits through doorways.
  - `lib/stairs.ts` gives the height of the ground under the walker. Steps higher than 0.6 m block
    the way, so stairs are entered at the bottom or top, and stairwell edges are safe.
  - `lib/sun.ts` computes the sun direction from latitude, month, solar time and plan bearing.
  - In orthographic mode the camera zoom fits the building footprint.
- `features/present`: presentation tools.
  - `lib/stillRender.ts` averages many renders. Each moves the camera within a pixel and picks another
    point of the sun, the sky and the ceiling lamps, which gives soft shadows and smooth edges. Plain
    backgrounds keep their exact colour.
  - `lib/tour.ts` plans the tour: around the house, then through every room that can be walked to.
    `lib/recordTour.ts` renders it frame by frame and encodes H.264 (or VP9) with WebCodecs; `lib/mp4.ts` writes
    the file. The speed of the computer changes how long this takes, not how the video looks.
  - `SharedView.tsx` is the read-only page. Its data comes from `/api/shared/<token>`, which leaves out
    costs, limits and client details (`app/api/presentation.py`).
- `scripts/share.mjs`: the sharing server. It has a short list of paths it passes on (shared pages,
  their data, furniture models and the page's scripts) and refuses everything else.
- `lib/units.ts`: geometry is always stored in metres; the units setting only changes how
  values are shown and entered.
- `next.config.ts`: `/api/*` is rewritten to the backend. Dev and production builds use
  separate folders (`.next-dev`, `.next`).
