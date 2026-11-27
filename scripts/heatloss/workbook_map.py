import hashlib
import json
import uuid
from pathlib import Path

import jsonschema
from xlsxwriter.utility import xl_rowcol_to_cell

from . import __version__
from .session_state import atomic_write_json


class WorkbookMapError(ValueError):
    pass


def resolve_pointer(document, pointer):
    value = document
    for raw_part in pointer.lstrip("/").split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            try:
                value = value[int(part)]
            except (ValueError, IndexError) as error:
                raise WorkbookMapError("Недействительный JSON Pointer: {}".format(pointer)) from error
        elif isinstance(value, dict) and part in value:
            value = value[part]
        else:
            raise WorkbookMapError("Недействительный JSON Pointer: {}".format(pointer))
    return value


class WorkbookMapBuilder:
    def __init__(self, result):
        self.result = result
        self.workbook_id = uuid.uuid4().hex
        self.inputs = {}
        self.results = []
        self.formulas = []
        self.row_identity = {}

    def register_input(self, pointer, sheet_name, row, col, value_type, entity_id=None, writable=True):
        entry = {
            "sheet": sheet_name,
            "cell": xl_rowcol_to_cell(row, col),
            "writable": writable,
            "value_type": value_type,
        }
        if entity_id is not None:
            entry["entity_id"] = entity_id
        self.inputs[pointer] = entry
        self.register_row(sheet_name, row, entity_id)

    def register_formula(self, pointer, sheet_name, row, col, formula):
        cell = xl_rowcol_to_cell(row, col)
        self.formulas.append({"pointer": pointer, "sheet": sheet_name, "cell": cell, "formula": formula})
        self.results.append({"pointer": pointer, "sheet": sheet_name, "cell": cell})
        self.register_row(sheet_name, row, resolve_pointer(self.result, pointer) if pointer else None)

    def register_row(self, sheet_name, row, entity_id):
        if entity_id is None or isinstance(entity_id, (dict, list)):
            return
        self.row_identity.setdefault(sheet_name, {})[str(row + 1)] = str(entity_id)

    def document(self):
        document = {
            "schema_version": "1.0",
            "workbook_id": self.workbook_id,
            "generator_version": __version__,
            "inputs": self.inputs,
            "results": self.results,
            "formulas": self.formulas,
            "row_identity": self.row_identity,
        }
        payload = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        document["structure_sha256"] = hashlib.sha256(payload).hexdigest()
        return document


def remap_standard_sheets(document, template_sheet_names):
    for collection in (document["inputs"], document["results"], document["formulas"]):
        entries = collection.values() if isinstance(collection, dict) else collection
        for entry in entries:
            if entry["sheet"] in template_sheet_names:
                entry["sheet"] = "Расчёт — " + entry["sheet"]
    remapped_rows = {}
    for sheet_name, rows in document["row_identity"].items():
        target = "Расчёт — " + sheet_name if sheet_name in template_sheet_names else sheet_name
        remapped_rows[target] = rows
    document["row_identity"] = remapped_rows
    document.pop("structure_sha256", None)
    payload = json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    document["structure_sha256"] = hashlib.sha256(payload).hexdigest()
    return document


def write_workbook_map(document, output_path, schema_path):
    errors = list(jsonschema.Draft202012Validator(json.loads(Path(schema_path).read_text(encoding="utf-8"))).iter_errors(document))
    if errors:
        raise WorkbookMapError("Ошибка карты книги: " + "; ".join(error.message for error in errors))
    return atomic_write_json(output_path, document)


def load_workbook_map(path, schema_path):
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    errors = list(jsonschema.Draft202012Validator(json.loads(Path(schema_path).read_text(encoding="utf-8"))).iter_errors(document))
    if errors:
        raise WorkbookMapError("Ошибка карты книги: " + "; ".join(error.message for error in errors))
    return document
