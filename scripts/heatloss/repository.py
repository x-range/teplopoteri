import copy
import hashlib
import json
import unicodedata
from pathlib import Path

import jsonschema

from .paths import ROOT


class NormativeLookupError(ValueError):
    pass


class TableNotFound(NormativeLookupError):
    pass


class RowNotFound(NormativeLookupError):
    pass


class ColumnNotFound(NormativeLookupError):
    pass


class AmbiguousQuery(NormativeLookupError):
    pass


class UnreviewedData(NormativeLookupError):
    pass


def normalize_text(value):
    value = unicodedata.normalize("NFKC", str(value)).casefold()
    return " ".join(value.replace("–", "-").replace("—", "-").split())


def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class NormativeRepository:
    def __init__(self, data_dir=None):
        self.data_dir = Path(data_dir) if data_dir else ROOT / "data" / "normatives"
        self._documents = {}
        self._tables = {}
        for document_path in sorted(self.data_dir.glob("sp-*/document.json")):
            with document_path.open(encoding="utf-8") as handle:
                document = json.load(handle)
            self._documents[document["document_id"]] = (document_path.parent, document)

    def list_documents(self):
        return [copy.deepcopy(document["document_id"]) for _, document in self._documents.values()]

    def document(self, document_id):
        if document_id not in self._documents:
            raise TableNotFound("Неизвестный документ: {}".format(document_id))
        return copy.deepcopy(self._documents[document_id][1])

    def _table_reference(self, document_id, table_id):
        directory, document = self._documents[document_id]
        if ":" in table_id:
            wanted = table_id
        else:
            wanted = "{}:{}".format(document_id, table_id if table_id.startswith(("T", "H")) else "T" + table_id)
        for reference in document["tables"]:
            if reference["table_id"] == wanted:
                return directory, reference
        raise TableNotFound("Таблица {} не найдена в {}".format(table_id, document_id))

    def get_table(self, document_id, table_id, allow_layout=False):
        if document_id not in self._documents:
            raise TableNotFound("Неизвестный документ: {}".format(document_id))
        directory, reference = self._table_reference(document_id, table_id)
        if reference["review_status"] not in ("machine_checked", "reviewed"):
            raise UnreviewedData("Таблица {} не проверена".format(reference["table_id"]))
        if reference["table_kind"] == "layout" and not allow_layout:
            raise UnreviewedData("Таблица {} является оформительской".format(reference["table_id"]))
        path = directory / reference["path"]
        if file_sha256(path) != reference.get("sha256"):
            raise UnreviewedData("Контрольная сумма таблицы {} изменилась".format(reference["table_id"]))
        key = (document_id, reference["table_id"])
        if key not in self._tables:
            with path.open(encoding="utf-8") as handle:
                self._tables[key] = json.load(handle)
        return copy.deepcopy(self._tables[key])

    def get_row(self, document_id, table_id, row_id):
        table = self.get_table(document_id, table_id)
        for row in table["rows"]:
            if row["row_id"] == row_id:
                return self._enrich_row(table, row)
        raise RowNotFound("Строка {} не найдена в {}".format(row_id, table["table_id"]))

    def find_rows(self, document_id, table_id, filters=None, normalize=False, skip_headers=True):
        table = self.get_table(document_id, table_id)
        filters = filters or {}
        header_rows = set(table.get("header_rows", [])) if skip_headers else set()
        result = []
        for row in table["rows"]:
            if row["source_row"] in header_rows:
                continue
            matched = True
            for column_id, expected in filters.items():
                if column_id not in row["values"]:
                    raise ColumnNotFound("Колонка {} отсутствует в {}".format(column_id, table["table_id"]))
                actual = row["values"][column_id]
                if normalize:
                    matched = normalize_text(actual) == normalize_text(expected)
                else:
                    matched = actual == expected
                if not matched:
                    break
            if matched:
                result.append(self._enrich_row(table, row))
        return result

    def one_row(self, document_id, table_id, filters=None, normalize=False):
        rows = self.find_rows(document_id, table_id, filters, normalize)
        if not rows:
            raise RowNotFound("Строка не найдена в {} по фильтру {}".format(table_id, filters))
        if len(rows) > 1:
            raise AmbiguousQuery("Найдено {} строк в {} по фильтру {}".format(len(rows), table_id, filters))
        return rows[0]

    def get_value(self, document_id, table_id, row_id, column_id):
        row = self.get_row(document_id, table_id, row_id)
        if column_id not in row["values"]:
            raise ColumnNotFound("Колонка {} не найдена в {}".format(column_id, row["table_id"]))
        column = next((item for item in row["columns"] if item["id"] == column_id), None)
        if column is None:
            raise ColumnNotFound("Описание колонки {} не найдено".format(column_id))
        value = row["values"][column_id]
        if value is None:
            raise NormativeLookupError("Значение {} / {} / {} неприменимо или отсутствует".format(row["table_id"], row_id, column_id))
        return {
            "value": value,
            "unit": column.get("unit"),
            "display_unit": column.get("display_unit"),
            "document_id": row["document_id"],
            "table_id": row["table_id"],
            "row_id": row_id,
            "column_id": column_id,
            "clause_id": row["source"]["anchor"],
            "source": row["source"],
        }

    def climate(self, city, parameter):
        row = self.one_row("SP131-2025", "T5.1", {"location": city}, normalize=True)
        return self.get_value("SP131-2025", "T5.1", row["row_id"], parameter)

    def tables_for_clause(self, document_id, clause_id):
        _, document = self._documents[document_id]
        for clause in document["clauses"]:
            if clause["clause_id"] == clause_id:
                return copy.deepcopy(clause["tables"])
        raise TableNotFound("Пункт {} не найден в {}".format(clause_id, document_id))

    def _enrich_row(self, table, row):
        result = copy.deepcopy(row)
        for key in ("document_id", "table_id", "columns", "source", "title", "description", "table_kind"):
            result[key] = copy.deepcopy(table[key])
        return result

    def validate(self):
        errors = []
        table_count = 0
        for document_id, (directory, document) in self._documents.items():
            document_schema_path = directory / "document.schema.json"
            try:
                with document_schema_path.open(encoding="utf-8") as handle:
                    schema = json.load(handle)
                jsonschema.Draft202012Validator(schema).validate(document)
            except Exception as error:
                errors.append("{}: {}".format(document_id, error))
            clauses_path = directory / "clauses.json"
            clauses_schema_path = directory / "clauses.schema.json"
            if clauses_path.exists() and clauses_schema_path.exists():
                try:
                    with clauses_path.open(encoding="utf-8") as handle:
                        clauses = json.load(handle)
                    with clauses_schema_path.open(encoding="utf-8") as handle:
                        clauses_schema = json.load(handle)
                    jsonschema.Draft202012Validator(clauses_schema).validate(clauses)
                except Exception as error:
                    errors.append("{} clauses: {}".format(document_id, error))
            for reference in document["tables"]:
                table_count += 1
                path = directory / reference["path"]
                schema_path = directory / reference["schema"]
                try:
                    if file_sha256(path) != reference.get("sha256"):
                        raise UnreviewedData("Контрольная сумма не совпадает")
                    with path.open(encoding="utf-8") as handle:
                        table = json.load(handle)
                    with schema_path.open(encoding="utf-8") as handle:
                        schema = json.load(handle)
                    jsonschema.Draft202012Validator(schema).validate(table)
                    if table["review"]["source_cell_count"] != table["review"]["extracted_cell_count"]:
                        raise ValueError("Количество исходных и выгруженных ячеек различается")
                except Exception as error:
                    errors.append("{}: {}".format(reference["table_id"], error))
        return {"documents": len(self._documents), "tables": table_count, "errors": errors}
