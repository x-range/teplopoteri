import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from openpyxl import load_workbook


def find_soffice(explicit=None):
    if explicit:
        path = shutil.which(explicit) or (explicit if Path(explicit).is_file() else None)
        if not path:
            raise FileNotFoundError("Не найден исполняемый файл LibreOffice: {}".format(explicit))
        return str(path)
    for name in ("soffice", "libreoffice"):
        path = shutil.which(name)
        if path:
            return path
    mac_path = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
    return str(mac_path) if mac_path.is_file() else None


def compare_cached_values(workbook_path, recalculated_path, tolerance=1e-6):
    original_formula = load_workbook(workbook_path, data_only=False, read_only=True)
    original_values = load_workbook(workbook_path, data_only=True, read_only=True)
    recalculated_values = load_workbook(recalculated_path, data_only=True, read_only=True)
    checked = 0
    mismatches = []
    missing = []
    for sheet_name in original_formula.sheetnames:
        if sheet_name not in recalculated_values.sheetnames:
            mismatches.append({"cell": sheet_name, "error": "Лист отсутствует после пересчёта"})
            continue
        formula_sheet = original_formula[sheet_name]
        original_sheet = original_values[sheet_name]
        recalculated_sheet = recalculated_values[sheet_name]
        for row in formula_sheet.iter_rows():
            for cell in row:
                if cell.data_type != "f":
                    continue
                checked += 1
                expected = original_sheet[cell.coordinate].value
                actual = recalculated_sheet[cell.coordinate].value
                if actual is None:
                    missing.append({"cell": "{}!{}".format(sheet_name, cell.coordinate), "formula": cell.value, "expected": expected})
                    continue
                if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
                    difference = abs(float(expected) - float(actual))
                    allowed = max(tolerance, tolerance * max(abs(float(expected)), abs(float(actual))))
                    if difference > allowed:
                        mismatches.append({"cell": "{}!{}".format(sheet_name, cell.coordinate), "formula": cell.value, "python": expected, "excel": actual, "difference": difference})
                elif expected != actual:
                    mismatches.append({"cell": "{}!{}".format(sheet_name, cell.coordinate), "formula": cell.value, "python": expected, "excel": actual})
    for workbook in (original_formula, original_values, recalculated_values):
        workbook.close()
    return {
        "status": "failed" if mismatches or missing else "passed",
        "formula_cells_checked": checked,
        "mismatches": mismatches,
        "missing_values": missing,
    }


def verify_workbook(workbook_path, soffice=None, output_path=None):
    workbook_path = Path(workbook_path).resolve()
    executable = find_soffice(soffice)
    if not executable:
        result = {
            "status": "not_run",
            "engine": None,
            "message": "LibreOffice не найден. Формулы и кэшированные значения Python записаны, но независимый пересчёт книги не выполнялся.",
            "formula_cells_checked": 0,
            "mismatches": [],
            "missing_values": [],
        }
    else:
        with tempfile.TemporaryDirectory(prefix="teplopoteri-recalc-") as temp_dir:
            temp = Path(temp_dir)
            source = temp / workbook_path.name
            recalculated_dir = temp / "recalculated"
            profile = temp / "profile"
            recalculated_dir.mkdir()
            shutil.copy2(workbook_path, source)
            command = [
                executable,
                "--headless",
                "-env:UserInstallation={}".format(profile.resolve().as_uri()),
                "--convert-to",
                "xlsx",
                "--outdir",
                str(recalculated_dir),
                str(source),
            ]
            process = subprocess.run(command, capture_output=True, text=True, timeout=120)
            recalculated = recalculated_dir / workbook_path.name
            if process.returncode != 0 or not recalculated.exists():
                result = {
                    "status": "failed",
                    "engine": executable,
                    "message": "LibreOffice не смог пересчитать книгу: {} {}".format(process.stdout, process.stderr).strip(),
                    "formula_cells_checked": 0,
                    "mismatches": [],
                    "missing_values": [],
                }
            else:
                result = compare_cached_values(workbook_path, recalculated)
                result["engine"] = executable
                result["message"] = "Пересчитанные формулы совпали с контрольными значениями Python" if result["status"] == "passed" else "Обнаружены расхождения формул Excel и Python или пустые результаты"
    if output_path:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
    return result
