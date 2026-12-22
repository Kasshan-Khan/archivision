import shutil
import subprocess
import tempfile
from pathlib import Path


class DWGConversionError(RuntimeError):
    pass


def find_dwg_converter() -> str | None:
    """Check if a supported DWG-to-DXF CLI converter is installed on the host."""
    for candidate in ["ODAFileConverter", "dwg2dxf", "libredwg-dwg2dxf"]:
        found = shutil.which(candidate)
        if found:
            return found
    return None


def convert_dwg_to_dxf(dwg_path: Path, out_dxf_path: Path) -> Path:
    converter = find_dwg_converter()
    if converter is None:
        raise DWGConversionError(
            "Direct DWG binary parsing is not available because no external DWG converter "
            "(ODAFileConverter or LibreDWG dwg2dxf) is installed on this server. "
            "Please export your drawing as DXF, PDF, or high-resolution PNG/JPG."
        )

    name = Path(converter).name.lower()
    if "dwg2dxf" in name:
        res = subprocess.run(
            [converter, str(dwg_path), "-o", str(out_dxf_path)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if res.returncode != 0 or not out_dxf_path.exists():
            raise DWGConversionError(f"dwg2dxf failed: {res.stderr.strip()}")
        return out_dxf_path

    # ODAFileConverter CLI: ODAFileConverter <InputDir> <OutputDir> ACAD2018 DXF 0 1
    with tempfile.TemporaryDirectory() as tmp_in, tempfile.TemporaryDirectory() as tmp_out:
        tmp_dwg = Path(tmp_in) / dwg_path.name
        shutil.copy2(dwg_path, tmp_dwg)
        res = subprocess.run(
            [converter, tmp_in, tmp_out, "ACAD2018", "DXF", "0", "1"],
            capture_output=True,
            text=True,
            timeout=90,
        )
        converted = Path(tmp_out) / f"{dwg_path.stem}.dxf"
        if res.returncode != 0 or not converted.exists():
            raise DWGConversionError(f"ODAFileConverter failed: {res.stderr.strip()}")
        shutil.copy2(converted, out_dxf_path)
        return out_dxf_path
