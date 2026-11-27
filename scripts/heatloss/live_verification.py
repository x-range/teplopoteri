import json
from pathlib import Path

import jsonschema

from .workbook_map import load_workbook_map, resolve_pointer


class LiveVerificationError(ValueError):
    pass


def compare_cell_value(expected, actual, tolerance=1e-6):
    if actual is None:
        return {"expected": expected, "actual": actual, "kind": "missing"}
    if isinstance(expected, (int, float)) and not isinstance(expected, bool) and isinstance(actual, (int, float)) and not isinstance(actual, bool):
        difference = abs(float(expected) - float(actual))
        allowed = max(tolerance, tolerance * max(abs(float(expected)), abs(float(actual))))
        if difference > allowed:
            return {"expected": expected, "actual": actual, "difference": difference, "kind": "mismatch"}
        return None
    if expected != actual:
        return {"expected": expected, "actual": actual, "kind": "mismatch"}
    return None


def load_live_readback(path, schema_path):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    errors = list(jsonschema.Draft202012Validator(schema).iter_errors(value))
    if errors:
        raise LiveVerificationError("Ошибка live readback: " + "; ".join(error.message for error in errors))
    return value


def verify_live_readback(readback, map_document, calculation_result, tolerance=1e-6):
    cells = {(item["sheet"], item["cell"]): item for item in readback["cells"]}
    mismatches = []
    missing = []
    error_cells = []
    checked = 0
    for formula in map_document["formulas"]:
        key = (formula["sheet"], formula["cell"])
        checked += 1
        expected = resolve_pointer(calculation_result, formula["pointer"])
        actual = cells.get(key)
        if actual is None:
            missing.append({"sheet": formula["sheet"], "cell": formula["cell"], "pointer": formula["pointer"], "error": "Ячейка отсутствует в readback"})
            continue
        reference = {"sheet": formula["sheet"], "cell": formula["cell"], "pointer": formula["pointer"]}
        if actual["error"]:
            error_cells.append(dict(reference, error=actual["error"]))
            continue
        if not actual["is_formula"]:
            mismatches.append(dict(reference, expected="formula", actual=actual.get("formula"), error="В ячейке больше нет формулы"))
            continue
        comparison = compare_cell_value(expected, actual["value"], tolerance)
        if comparison is None:
            continue
        if comparison["kind"] == "missing":
            missing.append(dict(reference, expected=expected, formula=formula["formula"]))
        else:
            mismatches.append(dict(reference, expected=expected, actual=actual["value"], difference=comparison.get("difference"), formula=formula["formula"]))
    status = "failed" if mismatches or missing or error_cells else "passed"
    return {
        "status": status,
        "interaction": "live",
        "engine": readback.get("engine"),
        "engine_type": readback["engine_type"],
        "engine_version": readback.get("engine_version"),
        "bridge_version": readback.get("bridge_version"),
        "mcp_version": readback.get("mcp_version"),
        "workbook_id": readback.get("workbook_id") or map_document["workbook_id"],
        "formula_cells_checked": checked,
        "mismatches": mismatches,
        "missing_values": missing,
        "error_cells": error_cells,
        "message": "Формулы открытой книги совпали с контрольными значениями Python" if status == "passed" else "Обнаружены расхождения, ошибки или пустые результаты в открытой книге",
    }


def verify_live_files(readback_path, map_path, result_path, output_path, readback_schema_path, map_schema_path):
    readback = load_live_readback(readback_path, readback_schema_path)
    map_document = load_workbook_map(map_path, map_schema_path)
    calculation_result = json.loads(Path(result_path).read_text(encoding="utf-8"))
    result = verify_live_readback(readback, map_document, calculation_result)
    if output_path:
        from .session_state import atomic_write_json
        atomic_write_json(output_path, result)
    return result
