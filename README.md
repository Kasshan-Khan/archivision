# ArchiVision: 2D Floor Plan to 3D House Model

ArchiVision turns a 2D residential floor plan (PNG/JPG, PDF, DXF; DWG through an external
converter) into an editable **Intermediate Architectural Representation (IAR)**. It then
builds an interactive 3D house model from it. You can export the model (GLB, glTF, OBJ), a CAD
drawing (DXF), a BIM model (IFC), dimensioned drawing sheets and reports (PDF) and a quantity
take-off (CSV). You can also render images, film a tour and share a read-only link.

Recognition uses classical computer vision and CAD parsing: OpenCV, Shapely, PyMuPDF, ezdxf
and RapidOCR. It is **not** a trained deep-learning model. Every recognised value records
where it came from (`detected`, `estimated` or `user`) along with a confidence score, and the
2D review step lets you correct anything before the 3D model is built.

## Workflow

1. **Upload**: drop the ground-floor plan, then add a plan for each floor above it, or load one
   of the bundled samples. Files are validated and previewed. Drawings may differ in format,
   scale and position on the sheet. The pages of a multi-page PDF can be used as floors. A floor
   without a drawing repeats the ground floor. Each floor's drawing can be replaced, removed or
   read again; doing that to an upper floor leaves the others unchanged.
2. **Analyse and review (2D editor)**: the backend detects walls, doors, windows, rooms,
   dimension text and stairs. Photos of a page are straightened first. In the editor you can:
   - select, move, draw and delete walls; add, remove and resize doors and windows (width,
     height, sill, swing, type); rename and retype rooms
   - rebuild room polygons from the edited walls (names and types are kept)
   - calibrate the scale from two points with a known distance (m, cm or ft)
   - see where each element came from (detected / estimated / edited) and which ones are
     flagged for checking
   - switch between floors, see the floor below as an overlay, move a floor or line it up
     automatically, or turn a repeated floor into an editable copy
   - draw stairs (straight, L-shaped, U-shaped or spiral), and set their direction, turn and
     number of steps; add columns
   - set an exact wall length, and measure any distance
   - go back to an earlier saved version (the latest 30 are kept per project)
   - zoom towards the cursor, pan, undo and redo (Ctrl+Z, Ctrl+Y), and use keyboard shortcuts
     (V, H, W, D, N, S, M, C, Del, Esc)
3. **Configure**: set units, wall and ceiling height, slab thickness, door and window
   heights, sill height, default wall thickness, number of floors, wall heights of single storeys,
   railing height and the roof (flat, gable or hip, with its pitch). The values are
   validated against each other (for example, the ceiling cannot be higher than the wall).
4. **3D and export**: structural or realistic view, perspective or orthographic camera,
   isometric/top/front/side presets, dollhouse cutaway, roof, ceilings, per-floor view, room
   isolation, room labels, screenshots, a sun study (latitude, month, time, orientation) and a
   first-person walkthrough with solid walls and stairs you can climb. You can change wall, floor and ceiling materials and
   colours (for the house or for one room), door and window styles and lighting, and add, drag,
   rotate or auto-place furniture. The tabs beside the model:
   - **Costs**: floor, wall and roof areas, volumes, door and window counts. A cost is shown only
     for items you enter a rate for.
   - **Checks**: room sizes, door widths, stair steepness and window area against limits you can
     change. This is guidance, not a check against a building code.
   - **Present**: sky, white or dark background; rendered images up to 4K or A4 at 300 dpi; a tour
     through all rooms, played live or saved as MP4; named design options, compared side by side;
     a read-only link.
   - **Export**: drawing sheets (plans with dimensions, four elevations, room, door and window
     schedules, title block; A4 to A1 at a standard scale), PDF report, DXF, IFC 4, GLB, glTF, OBJ
     and CSV.

## Sharing a model

*Present → Create a link* makes an address that shows the model without the editor, costs, client
details or files. *Withdraw the link* ends it at once.

The app itself only answers on this computer, because it has no user accounts. To open links on
other devices in the same network, start the small sharing server while the app runs:

```powershell
cd archivision\frontend
npm run share
```

The Present tab then shows the network address. The sharing server (port 3002) passes on shared
models only, never the editor or its API. Windows may ask once whether Node.js may use the network.
Links work while this computer and both servers are running.

### Opening the whole app over the internet

With the backend running and `cloudflared` installed, run in `frontend`, in two terminals:

```powershell
npm run build; npm start
npm run tunnel
```

The second prints a temporary `https://….trycloudflare.com` address, a new one at every start.
**There is no password: whoever has the address can open, change and delete every project**, also
someone who got a read-only link on that address. Stop it with Ctrl+C.

## Project structure

```
archivision/
  frontend/                Next.js 15 (App Router) + React 19 + React Three Fiber
    app/                   Dashboard and project workspace pages
    features/upload/       One drawing per floor: upload, replace, remove, analyse
    features/editor2d/     2D review editor and scale calibration
    features/configure/    Building configuration (units, heights, floors)
    features/viewer3d/     3D scene, customisation, furniture, checks, export
    features/present/      Rendered images, video tour, design options, shared view
    scripts/               The sharing server and its tests
    components/            Diagnostics and version history dialogs
    lib/                   API client, units, walkthrough collisions, sun position
    stores/                Zustand project store (status polling, save/generate flow)
    types/                 TypeScript mirror of the backend schemas
  backend/                 FastAPI + OpenCV + Shapely + trimesh
    app/api/               REST endpoints
    app/processors/        Image, PDF, DXF and DWG input handling
    app/recognition/       Walls, openings, rooms, stairs, OCR, validator, ML hook
    app/geometry/          3D reconstruction, roofs, stairs, furniture, quantities, checks, exports
    app/schemas/           Pydantic IAR and project models
    app/services/          Storage and the background analysis/generation pipeline
    tests/                 Pytest suite, including ground-truth accuracy tests
  samples/                 Sample plans (PNG, vector PDF, DXF) and their generator
  docs/ARCHITECTURE.md     Pipeline and data-model details
```

## Setup (Windows / PowerShell)

### Backend: Python 3.13

Use Python 3.13. Some dependencies (onnxruntime for RapidOCR, among others) do not yet ship
wheels for 3.14.

```powershell
cd archivision\backend
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --reload --port 8000
```

Projects are stored under `backend/data/projects/<id>/` (source file, preview, `iar.json`,
`model_3d.json`, exports). Jobs that were still running when the server stopped are marked
as failed on the next start, so they can be re-run.

### Frontend: Node 20+

```powershell
cd archivision\frontend
npm install
npm run dev
```

Open http://localhost:3000. If port 3000 is taken, run `npx next dev -H 127.0.0.1 --port 3001`.

`next dev` writes to `.next-dev/` and `next build` writes to `.next/`. Keeping them apart
stops a production build from corrupting the dev server's cache. That corruption caused the
`Cannot find module './vendor-chunks/…'` error. If you ever see it again, stop the dev server
and delete `.next-dev/`.

### Docker

```powershell
docker compose up --build
```

Then open http://localhost:3000. Projects are kept in the `projects` volume. The app has no user
accounts, so the compose file only publishes it on this computer. Put it behind a proxy with a
login before exposing it to a network.

### Vercel and Render

The web app runs on Vercel, the Python backend on Render. Render reads the code from a Git
repository, so push this folder to a **private** GitHub repository first.

1. **Render**: *New → Blueprint*, choose the repository. `render.yaml` sets up everything on the
   free plan. **That plan deletes all projects whenever the service restarts**, also after about 15
   minutes without visitors, so export what you want to keep. Waking up takes about a minute, and
   large plans may need more than its 512 MB of memory. `render.yaml` says how to use a paid plan
   with a disk instead.
   Copy the service address and, under *Environment*, the value of `ARCHIVISION_API_KEY`.
2. **Vercel**: *Add New → Project*, choose the repository, set **Root Directory** to `frontend`, and add
   - `BACKEND_INTERNAL_URL`: the Render address, `https://….onrender.com`
   - `ARCHIVISION_API_KEY`: the value from Render
   - `APP_PASSWORD`: a password of your choice. **Without it, anyone can change and delete all projects.**
3. Deploy, open the address and enter the password (any user name). Read-only links open without it.
   After changing a variable, redeploy.

Projects on this computer are not copied. Vercel may refuse uploads of more than about 4 MB.

### Environment variables

| Variable | Where | Default | Purpose |
|---|---|---|---|
| `BACKEND_INTERNAL_URL` | frontend (server) | `http://127.0.0.1:8000` | Target of the Next.js `/api/*` rewrite. A production build fixes it at build time |
| `NEXT_PUBLIC_API_URL` | frontend (browser) | *(empty, same origin)* | Call the backend directly instead of through the rewrite |
| `APP_PASSWORD` | frontend (server) | *(empty, no password)* | Password for everything except read-only links |
| `ARCHIVISION_API_KEY` | both, same value | *(empty, off)* | The backend refuses requests without it, except the health check |
| `ARCHIVISION_ORIGINS` | backend | *(empty)* | Further web addresses, separated by commas, that may call the API from a browser. Only pages from this computer may by default |
| `SHARE_PORT`, `SHARE_HOST`, `APP_URL` | `npm run share` | `3002`, `0.0.0.0`, *(found automatically)* | Where the sharing server listens, and the app it passes models on from |

## Testing

```powershell
cd archivision\backend
.venv\Scripts\python -m pytest -q
```

The suite (124 tests) includes **accuracy tests against the known geometry of the sample
plans**, not just checks that something was detected:

| Sample | Checked |
|---|---|
| `sample_2bhk_apartment.png` | Scale read from the dimension labels; 10.0 × 7.0 m extent; 5 rooms; living room 17.1 m²; 4 doors with realistic widths |
| `sample_modern_villa.pdf` | Vector-PDF scale from the overall dimensions; 12 × 8 m; room areas |
| `sample_studio_office.dxf` | `$INSUNITS` scale; 9 × 6 m; door centres placed from the swing arcs |
| `sample_l_shaped_house.png` | An open-plan gap is **not** turned into a window; 3 windows; scale flagged as estimated |
| `sample_irregular_angled_home.png` | Only the real diagonal wall stays diagonal (no tilted walls) |

The suite also covers export completeness (hierarchy, named materials, self-contained glTF),
invalidating the generated model after an edit, config validation, calibration rescaling,
rebuilding rooms after wall edits, removing the source file, and path-traversal rejection.
`test_features.py` checks roofs and quantities against hand calculations, the DXF, PDF and CSV
exports, straightening, and version history. `test_floors.py` checks separate drawings per floor:
scale and alignment against the known geometry of the two-storey sample, calibration of one floor,
stairwells, PDF pages, and that replacing one floor leaves the others alone.
`test_drawing_styles.py` draws plans in different styles and measures how well they are read.
`test_buildings.py` covers stair shapes, storey heights, lower roofs, balconies, columns, room
finishes and furniture. `test_presentation.py` covers design options and what a shared link gives
away. `test_professional.py` reads the IFC file back with a separate parser and compares it with the
model, and checks the drawing sheets, elevations and design checks against hand calculations.

Frontend: `npm run lint`, `npx tsc --noEmit`, `npm test` (sharing server) and `npm run build`. The GitHub Actions workflow in
`.github/workflows/ci.yml` runs all of these.

## Accuracy and limitations

- **Scale**: the scale is marked *detected* only when CAD units, or dimension annotations
  that agree with the wall geometry, support it. Otherwise it is *estimated*, a warning is
  shown, and every size is approximate until you calibrate it in the 2D editor.
- **Raster recognition** works best on clean, high-contrast plans with solid or double-line
  walls. Hand-drawn sketches, heavy hatching, furniture symbols drawn over walls, or very
  low resolution will need manual correction in the editor. Door widths can be off by about
  0.3 m where a door jamb is not drawn (seen on the L-shaped sample).
- **Doors and windows**: openings are classified from gap width, swing arcs and glazing lines.
  Gaps with no such evidence (open-plan passages) are left open on purpose.
- **Vertical information** (wall, door, window and sill heights) is never in a 2D plan. It
  comes from the configuration step and is shown as an assumption.
- **Multiple floors**: floors are lined up by matching walls and stairs with the floor below. The
  position is an estimate, so check it in the 2D editor. Replacing the *ground-floor* drawing
  discards the analysis of every floor, because all floors are placed relative to it. Where a floor
  is smaller than the one below, the rest gets a lower roof, or a terrace if a door opens onto it.
- **Stairs** are recognised as at least five parallel, evenly spaced treads. A plan does not say
  which end is the bottom, so check the direction. Set L-shaped, U-shaped and spiral stairs in the
  2D editor.
- **Photos**: perspective is corrected when all four page corners are visible on a darker
  background. A photo has no reliable proportions, so check a known dimension afterwards.
- **Roof**: gable and hip roofs are built for right-angled outlines, one roof per wing. Convex
  outlines with angled walls always get a hip roof. Outlines with both inward corners and angled
  walls get a flat roof, and the viewer says so.
- **Quantities** are measured from the model, so they depend on the scale and the configured
  heights. Check on site before ordering.
- **Sun study** uses solar time, not clock time, and ignores neighbouring buildings and terrain.
- **Furniture** is generic, at typical real-world sizes, and placed by simple per-room rules that
  keep doorways and stairs clear. In the walkthrough it is not solid.
- **Drawing sheets** are marked with a warning while the scale is estimated. They are not
  construction documents.
- **Design checks** compare sizes only. They do not cover structure, headroom above stairs, escape
  routes, fire protection or insulation.
- **IFC**: checked by reading the file back and comparing it with the model. It has not been opened
  in Revit or ArchiCAD. Stairs, railings, pitched roofs and furniture are triangulated shapes there.
- **Images and video** are made by the browser and need WebGL 2; video also needs WebCodecs, as in
  current versions of Chrome and Edge.
- **DWG** needs `ODAFileConverter`, `dwg2dxf` or `libredwg-dwg2dxf` on the server's `PATH`.
  Otherwise the upload is refused with an explanation. Export DXF from your CAD tool instead.
- **ML**: `recognition/ml_interface.py` is only an extension hook for a future segmentation
  model. No model is bundled or used.
