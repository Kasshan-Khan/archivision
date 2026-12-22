"""
Recognition benchmark:  python -m benchmarks.run [style ...] [--save DIR]

Prints how well each drawing style is read. --save also writes each drawing with the result over it.
"""
import argparse
import os
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2

from benchmarks.plans import HOUSE, STYLES, write_dxf, write_pdf


def overlay(plan, iar):
    img = cv2.addWeighted(plan.image_bgr, 0.45, 255 * (plan.image_bgr * 0 + 1), 0.55, 0)
    k = iar.scale.pixels_per_meter
    at = lambda p: (int(round(p[0] * k)), int(round(p[1] * k)))  # noqa: E731
    walls = {w.id: w for w in iar.walls}
    for w in iar.walls:
        cv2.line(img, at(w.start), at(w.end), (200, 90, 0) if w.is_exterior else (200, 0, 160), 3, cv2.LINE_AA)
    for items, colour in ((iar.doors, (0, 150, 0)), (iar.windows, (0, 140, 255))):
        for o in items:
            w = walls[o.wall_id]
            dx, dy = w.end[0] - w.start[0], w.end[1] - w.start[1]
            n = max((dx * dx + dy * dy) ** 0.5, 1e-6)
            cx, cy = w.start[0] + dx * o.position_ratio, w.start[1] + dy * o.position_ratio
            r = o.width / 2 / n
            cv2.line(img, at((cx - dx * r, cy - dy * r)), at((cx + dx * r, cy + dy * r)), colour, 9)
    for r in iar.rooms:
        cx = sum(p[0] for p in r.polygon) / len(r.polygon)
        cy = sum(p[1] for p in r.polygon) / len(r.polygon)
        cv2.putText(img, f"{r.name} {r.area_sqm:.1f}", at((cx - 0.6, cy - 0.4)), 0, 0.45, (0, 0, 200), 1, cv2.LINE_AA)
    return img


def load(name: str):
    from app.processors.dxf_processor import process_dxf_file
    from app.processors.image_processor import preprocess_image_array
    from app.processors.pdf_processor import process_pdf_file

    if name in STYLES:
        return preprocess_image_array(STYLES[name]())
    write, read = {"cad_dxf": (write_dxf, process_dxf_file), "vector_pdf": (write_pdf, process_pdf_file)}[name]
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / f"plan.{name[-3:]}"
        write(file)
        return read(file)


ALL = [*STYLES, "cad_dxf", "vector_pdf"]


def run_style(name: str, save: str | None = None):
    from app.schemas.iar import ArchitecturalConfig
    from app.services.pipeline import recognise_plan
    from benchmarks.score import score

    cv2.setNumThreads(1)
    t = time.perf_counter()
    plan = load(name)
    iar = recognise_plan(plan, ArchitecturalConfig())
    result = score(iar, HOUSE)
    result["seconds"] = round(time.perf_counter() - t, 1)
    if save:
        Path(save).mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(Path(save) / f"{name}.png"), overlay(plan, iar))
    return name, result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("styles", nargs="*", default=[])
    ap.add_argument("--save")
    args = ap.parse_args()
    names = args.styles or ALL
    # One core per drawing: text recognition would otherwise start a thread per core in every process
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    with ProcessPoolExecutor(max_workers=min(4, len(names))) as pool:
        rows = list(pool.map(run_style, names, [args.save] * len(names)))
    keys = list(rows[0][1])
    print(f"{'style':18}" + "".join(f"{k[:12]:>13}" for k in keys))
    for name, r in rows:
        print(f"{name:18}" + "".join(f"{r.get(k, 0):>13}" for k in keys))


if __name__ == "__main__":
    main()
