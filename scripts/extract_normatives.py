#!/usr/bin/env python3
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "normatives"
HTML_DIR = ROOT / "references" / "normatives" / "html"

DOCS = [
    {
        "document_id": "SP50-2024",
        "slug": "sp-50-13330-2024",
        "designation": "СП 50.13330.2024",
        "title": "Тепловая защита зданий",
        "edition": "Редакция от 15.05.2024",
        "url": "https://meganorm.ru/mega_doc/norm/pasport_forma/0/sp_50_13330_2024_svod_pravil_teplovaya_zashchita_zdaniy.html",
        "md": "references/normatives/sp-50-13330-2024.md",
        "pdf": "references/normatives/pdf/sp-50-13330-2024.pdf",
    },
    {
        "document_id": "SP60-2020",
        "slug": "sp-60-13330-2020",
        "designation": "СП 60.13330.2020",
        "title": "Отопление, вентиляция и кондиционирование воздуха",
        "edition": "Редакция от 26.05.2026 с изменениями № 1–6",
        "url": "https://meganorm.ru/mega_doc/norm_update_01082026/metodika/0/sp_60_13330_2020_svod_pravil_otoplenie_ventilyatsiya_i.html",
        "md": "references/normatives/sp-60-13330-2020.md",
        "pdf": "references/normatives/pdf/sp-60-13330-2020.pdf",
    },
    {
        "document_id": "SP131-2025",
        "slug": "sp-131-13330-2025",
        "designation": "СП 131.13330.2025",
        "title": "Строительная климатология",
        "edition": "Редакция от 08.08.2025",
        "url": "https://meganorm.ru/mega_doc/norm_update_01112025/pravila/0/sp_131_13330_2025_svod_pravil_stroitelnaya_klimatologiya.html",
        "md": "references/normatives/sp-131-13330-2025.md",
        "pdf": "references/normatives/pdf/sp-131-13330-2025.pdf",
    },
    {
        "document_id": "SP230-2015",
        "slug": "sp-230-1325800-2015",
        "designation": "СП 230.1325800.2015",
        "title": "Конструкции ограждающие зданий. Характеристики теплотехнических неоднородностей",
        "edition": "Редакция от 12.12.2022 с изменениями № 1–2",
        "url": "https://meganorm.ru/mega_doc/norm/pravila/0/sp_230_1325800_2015_svod_pravil_konstruktsii.html",
        "md": "references/normatives/sp-230-1325800.md",
        "pdf": "references/normatives/pdf/sp-230-1325800-2015.pdf",
    },
]

FORCE_LAYOUT = {
    "SP50-2024": {1, 2, 3, 4, 5},
    "SP60-2020": {1, 2, 4, 11, 12},
    "SP230-2015": {1, 2, 3},
}

SEMANTIC = {
    "SP50-2024:T4": {
        "columns": {
            "c001": {"id": "surface", "title": "Внутренняя поверхность ограждения", "type": "string"},
            "c002": {"id": "alpha_w_m2k", "title": "Коэффициент теплоотдачи αв", "type": "number", "unit": "W/(m2·K)", "display_unit": "Вт/(м²·°C)", "minimum": 0},
        },
        "rows": {
            2: "wall_floor_smooth_ceiling",
            3: "ribbed_ceiling",
            4: "window",
            5: "skylight",
        },
    },
    "SP50-2024:T6": {
        "columns": {
            "c001": {"id": "surface", "title": "Наружная поверхность ограждения", "type": "string"},
            "c002": {"id": "alpha_w_m2k", "title": "Коэффициент теплоотдачи αн", "type": "number", "unit": "W/(m2·K)", "display_unit": "Вт/(м²·°C)", "minimum": 0},
        },
        "rows": {
            2: "external_wall",
            3: "unheated_space_17",
            4: "ventilated_attic_12",
            5: "unventilated_space_6",
        },
    },
    "SP131-2025:T5.1": {
        "columns": {
            "c001": {"id": "location", "title": "Республика, край, автономный округ, область, пункт", "type": "string"},
            "c002": {"id": "cold_days_098", "title": "Температура наиболее холодных суток с обеспеченностью 0,98", "type": "number", "unit": "°C"},
            "c003": {"id": "cold_days_092", "title": "Температура наиболее холодных суток с обеспеченностью 0,92", "type": "number", "unit": "°C"},
            "c004": {"id": "cold_five_day_098", "title": "Температура наиболее холодной пятидневки с обеспеченностью 0,98", "type": "number", "unit": "°C"},
            "c005": {"id": "cold_five_day_092", "title": "Температура наиболее холодной пятидневки с обеспеченностью 0,92", "type": "number", "unit": "°C"},
            "c006": {"id": "temp_094", "title": "Температура воздуха с обеспеченностью 0,94", "type": "number", "unit": "°C"},
            "c007": {"id": "abs_min_temp", "title": "Абсолютная минимальная температура", "type": "number", "unit": "°C"},
            "c008": {"id": "amplitude_cold_month", "title": "Средняя суточная амплитуда наиболее холодного месяца", "type": "number", "unit": "°C"},
            "c009": {"id": "period_0_duration", "title": "Продолжительность периода ≤ 0 °C", "type": "integer", "unit": "day"},
            "c010": {"id": "period_0_avg_temp", "title": "Средняя температура периода ≤ 0 °C", "type": "number", "unit": "°C"},
            "c011": {"id": "period_8_duration", "title": "Продолжительность периода ≤ 8 °C", "type": "integer", "unit": "day"},
            "c012": {"id": "period_8_avg_temp", "title": "Средняя температура периода ≤ 8 °C", "type": "number", "unit": "°C"},
            "c013": {"id": "period_10_duration", "title": "Продолжительность периода ≤ 10 °C", "type": "integer", "unit": "day"},
            "c014": {"id": "period_10_avg_temp", "title": "Средняя температура периода ≤ 10 °C", "type": "number", "unit": "°C"},
            "c015": {"id": "humidity_cold_month", "title": "Относительная влажность наиболее холодного месяца", "type": "number", "unit": "%"},
            "c016": {"id": "humidity_15h", "title": "Относительная влажность в 15 ч наиболее холодного месяца", "type": "number", "unit": "%"},
            "c017": {"id": "precipitation_nov_mar", "title": "Осадки за ноябрь — март", "type": "number", "unit": "mm"},
            "c018": {"id": "prevailing_wind_winter", "title": "Преобладающее направление ветра за декабрь — февраль", "type": "string"},
            "c019": {"id": "max_wind_jan", "title": "Максимальная из средних скоростей ветра по румбам за январь", "type": "number", "unit": "m/s"},
            "c020": {"id": "avg_wind_heating_8", "title": "Средняя скорость ветра за период ≤ 8 °C", "type": "number", "unit": "m/s"},
        },
    },
}


def clean(text):
    return " ".join(text.replace("\xa0", " ").split())


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_value(text):
    value = clean(text)
    if not value:
        return None, "empty"
    if re.fullmatch(r"[-+−]?\d+(?:[ \u202f]\d{3})*(?:[,.]\d+)?", value):
        normalized = value.replace("−", "-").replace(" ", "").replace("\u202f", "").replace(",", ".")
        if re.fullmatch(r"[-+]?\d+", normalized):
            return int(normalized), "integer"
        return float(normalized), "number"
    if value in ("-", "—", "–"):
        return None, "not_applicable"
    return value, "string"


def table_caption(table):
    texts = []
    node = table
    for _ in range(8):
        node = node.find_previous(["p", "div"])
        if node is None:
            break
        text = clean(node.get_text(" ", strip=True))
        if text and text not in texts:
            texts.append(text)
    number = None
    for text in texts[:5]:
        match = re.fullmatch(r"Таблица\s+([A-Za-zА-Яа-я0-9.]+)", text, re.I)
        if match:
            number = match.group(1)
            break
    title_parts = [text for text in texts if not re.fullmatch(r"Таблица\s+.+", text, re.I)]
    title = " ".join(reversed(title_parts[:2]))
    return number, title, texts


def table_id(document_id, number, html_index):
    if number:
        return "{}:T{}".format(document_id, number)
    return "{}:H{:03d}".format(document_id, html_index)


def file_id(table_id):
    return table_id.split(":", 1)[1].replace(".", "-").lower()


def nearest_anchor(table):
    anchor = table.find_previous("a", id=True)
    if not anchor:
        return None, ""
    paragraph = anchor.find_parent(["p", "div"])
    return anchor["id"], clean(paragraph.get_text(" ", strip=True)) if paragraph else anchor.get("title", "")


def is_layout(table, number, title, rows):
    if number:
        return False
    cells = [clean(cell.get_text(" ", strip=True)) for row in rows for cell in row]
    if len(rows) == 1 and len(cells) <= 4 and not title:
        return True
    if len(rows) <= 3 and all(len(text) > 120 for text in cells):
        return True
    return False


def make_columns(table, rows, semantic):
    first_cells = rows[0].find_all(["td", "th"], recursive=False) if rows else []
    count = max([len(row.find_all(["td", "th"], recursive=False)) for row in rows] + [1])
    columns = []
    for index in range(1, count + 1):
        key = "c{:03d}".format(index)
        header = clean(first_cells[index - 1].get_text(" ", strip=True)) if index <= len(first_cells) else ""
        column = {"id": key, "title": header or "Столбец {}".format(index), "type": "string"}
        if key in semantic.get("columns", {}):
            column.update(semantic["columns"][key])
            column["source_id"] = key
            column["id"] = semantic["columns"][key]["id"]
        columns.append(column)
    return columns


def convert_table(doc, table, html_index):
    number, title, previous = table_caption(table)
    table_id_value = table_id(doc["document_id"], number, html_index)
    semantic = SEMANTIC.get(table_id_value, {})
    rows_html = table.find_all("tr")
    layout = html_index in FORCE_LAYOUT.get(doc["document_id"], set()) or is_layout(table, number, title, rows_html)
    columns = make_columns(table, rows_html, semantic)
    rows = []
    for row_number, row_html in enumerate(rows_html, 1):
        cells = []
        values = {}
        for column_number, cell in enumerate(row_html.find_all(["td", "th"], recursive=False), 1):
            text = clean(cell.get_text(" ", strip=True))
            value, value_type = parse_value(text)
            source_column = "c{:03d}".format(column_number)
            column = columns[column_number - 1] if column_number <= len(columns) else {"id": source_column}
            column_id = column["id"]
            values[column_id] = value
            cells.append({
                "column_id": column_id,
                "source_column": source_column,
                "text": text,
                "value": value,
                "value_type": value_type,
                "row_span": int(cell.get("rowspan", 1)),
                "col_span": int(cell.get("colspan", 1)),
            })
        row_id = semantic.get("rows", {}).get(row_number, "r{:03d}".format(row_number))
        rows.append({
            "row_id": row_id,
            "source_row": row_number,
            "description": clean(row_html.get_text(" ", strip=True))[:500],
            "values": values,
            "cells": cells,
        })
    anchor, clause_title = nearest_anchor(table)
    kind = "layout" if layout else "normative"
    description = "Таблица {} «{}». Документ: {}. Строк: {}. Источник: HTML-таблица {}. {}".format(
        number or "без номера",
        title or "без названия",
        doc["designation"],
        max(0, len(rows) - 1),
        html_index,
        "Оформительская таблица, не предназначена для расчётных запросов." if layout else "Значения доступны для машиночитаемых запросов после проверки схемы.",
    )
    data = {
        "schema_version": "1.0",
        "table_id": table_id_value,
        "document_id": doc["document_id"],
        "number": number,
        "title": title or "Без названия",
        "description": description,
        "table_kind": kind,
        "applicability": "Не использовать как источник нормативных значений." if layout else "Применять с учётом описания, примечаний и пункта документа.",
        "source": {
            "document_url": doc["url"],
            "html_table_index": html_index,
            "md": doc["md"],
            "pdf": doc["pdf"],
            "anchor": anchor,
            "clause_title": clause_title,
        },
        "columns": columns,
        "header_rows": [1] if rows else [],
        "rows": rows,
        "notes": [],
        "review_status": "machine_checked",
        "review": {
            "method": "Структурная выгрузка HTML и автоматическая проверка схемы",
            "checked_at": "2026-11-27",
            "source_cell_count": len(table.find_all(["td", "th"])),
            "extracted_cell_count": sum(len(row["cells"]) for row in rows),
        },
    }
    if not number:
        data["continuation_possible"] = True
    return data


def table_schema(data):
    value_properties = {}
    for column in data["columns"]:
        source_id = column.get("source_id", column["id"])
        value_properties[column["id"]] = {"type": ["number", "integer", "string", "boolean", "null"]}
        if source_id != column["id"]:
            value_properties[source_id] = {"type": ["number", "integer", "string", "boolean", "null"]}
    row_ids = [row["row_id"] for row in data["rows"]]
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://local.teplopoteri/{}/{}.schema.json".format(data["document_id"], data["table_id"]),
        "title": data["title"],
        "description": data["description"],
        "type": "object",
        "additionalProperties": False,
        "required": ["schema_version", "table_id", "document_id", "table_kind", "columns", "rows", "review_status"],
        "properties": {
            "schema_version": {"const": "1.0"},
            "table_id": {"const": data["table_id"]},
            "document_id": {"const": data["document_id"]},
            "number": {"const": data["number"]},
            "title": {"const": data["title"]},
            "description": {"type": "string", "minLength": 20},
            "table_kind": {"const": data["table_kind"]},
            "columns": {"type": "array", "minItems": 1},
            "header_rows": {"type": "array", "items": {"type": "integer", "minimum": 1}},
            "rows": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["row_id", "source_row", "values", "cells"],
                    "properties": {
                        "row_id": {"enum": row_ids} if row_ids else {"type": "string"},
                        "source_row": {"type": "integer", "minimum": 1},
                        "description": {"type": "string"},
                        "values": {
                            "type": "object",
                            "properties": value_properties,
                            "additionalProperties": False,
                        },
                        "cells": {"type": "array"},
                    },
                },
            },
            "review_status": {"enum": ["machine_checked", "reviewed"]},
            "source": {"type": "object"},
            "notes": {"type": "array"},
            "applicability": {"type": "string"},
            "continuation_possible": {"type": "boolean"},
            "review": {"type": "object"},
            "schema": {"type": "string"},
        },
    }
    return schema


def shared_schemas():
    source = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://local.teplopoteri/source.schema.json",
        "type": "object",
        "additionalProperties": False,
        "required": ["document_url", "html_table_index", "md", "pdf"],
        "properties": {
            "document_url": {"type": "string", "format": "uri"},
            "html_table_index": {"type": "integer", "minimum": 1},
            "md": {"type": "string"},
            "pdf": {"type": "string"},
            "anchor": {"type": ["string", "null"]},
            "clause_title": {"type": "string"},
        },
    }
    unit = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://local.teplopoteri/unit.schema.json",
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "unit": {"type": ["string", "null"]},
            "display_unit": {"type": ["string", "null"]},
        },
    }
    cell = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://local.teplopoteri/cell.schema.json",
        "type": "object",
        "additionalProperties": False,
        "required": ["column_id", "source_column", "text", "value", "value_type", "row_span", "col_span"],
        "properties": {
            "column_id": {"type": "string"},
            "source_column": {"type": "string", "pattern": "^c[0-9]{3}$"},
            "text": {"type": "string"},
            "value": {"type": ["number", "integer", "string", "boolean", "null"]},
            "value_type": {"enum": ["number", "integer", "string", "boolean", "empty", "not_applicable"]},
            "row_span": {"type": "integer", "minimum": 1},
            "col_span": {"type": "integer", "minimum": 1},
        },
    }
    table = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://local.teplopoteri/table.schema.json",
        "type": "object",
        "required": ["schema_version", "table_id", "document_id", "table_kind", "source", "columns", "rows", "review_status"],
        "properties": {
            "schema_version": {"const": "1.0"},
            "table_id": {"type": "string"},
            "document_id": {"type": "string"},
            "table_kind": {"enum": ["normative", "example", "reference", "layout"]},
            "source": {"$ref": "source.schema.json"},
            "columns": {"type": "array"},
            "rows": {"type": "array"},
            "review_status": {"enum": ["draft", "needs_review", "machine_checked", "reviewed", "deprecated"]},
        },
    }
    clause = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://local.teplopoteri/clause.schema.json",
        "type": "object",
        "additionalProperties": False,
        "required": ["clause_id", "title", "tables"],
        "properties": {
            "clause_id": {"type": "string"},
            "number": {"type": ["string", "null"]},
            "title": {"type": "string"},
            "description": {"type": "string"},
            "local_anchor": {"type": ["string", "null"]},
            "tables": {"type": "array", "items": {"type": "object", "required": ["table_id", "role"], "properties": {"table_id": {"type": "string"}, "role": {"type": "string"}}}},
            "formula_ids": {"type": "array", "items": {"type": "string"}},
        },
    }
    document = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://local.teplopoteri/document.schema.json",
        "type": "object",
        "additionalProperties": False,
        "required": ["schema_version", "document_id", "designation", "title", "edition", "source", "tables", "clauses"],
        "properties": {
            "schema_version": {"const": "1.0"},
            "document_id": {"type": "string"},
            "designation": {"type": "string"},
            "title": {"type": "string"},
            "edition": {"type": "string"},
            "source": {"type": "object"},
            "tables": {"type": "array"},
            "clauses": {"type": "array"},
            "slug": {"type": "string"},
            "url": {"type": "string"},
            "md": {"type": "string"},
            "pdf": {"type": "string"},
            "coverage": {"type": "object"},
        },
    }
    return {"source.schema.json": source, "unit.schema.json": unit, "cell.schema.json": cell, "table.schema.json": table, "clause.schema.json": clause, "document.schema.json": document}


def validate_table(data, schema, errors):
    if data["review"]["source_cell_count"] != data["review"]["extracted_cell_count"]:
        errors.append("{}: потеряны ячейки".format(data["table_id"]))
    row_ids = [row["row_id"] for row in data["rows"]]
    if len(row_ids) != len(set(row_ids)):
        errors.append("{}: дублируются row_id".format(data["table_id"]))
    required = schema["required"]
    for key in required:
        if key not in data:
            errors.append("{}: отсутствует {}".format(data["table_id"], key))
    for row in data["rows"]:
        for cell in row["cells"]:
            if cell["column_id"] not in row["values"]:
                errors.append("{} / {}: ячейка не представлена в values".format(data["table_id"], row["row_id"]))


def extract():
    DATA.mkdir(parents=True, exist_ok=True)
    HTML_DIR.mkdir(parents=True, exist_ok=True)
    schemas_dir = DATA / "_schemas"
    schemas_dir.mkdir(exist_ok=True)
    for name, content in shared_schemas().items():
        (schemas_dir / name).write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
    coverage = {"generated_at": "2026-11-27", "documents": [], "totals": {"tables": 0, "normative": 0, "layout": 0, "cells": 0, "errors": 0}}
    all_errors = []
    for doc in DOCS:
        target_dir = DATA / doc["slug"]
        tables_dir = target_dir / "tables"
        tables_dir.mkdir(parents=True, exist_ok=True)
        html_path = HTML_DIR / (doc["slug"] + ".html")
        if not html_path.exists():
            body = urlopen(Request(doc["url"], headers={"User-Agent": "Mozilla/5.0"}), timeout=120).read()
            html_path.write_bytes(body)
        raw = html_path.read_bytes()
        soup = BeautifulSoup(raw, "html.parser")
        content = soup.find("div", class_="contener_doc")
        if content is None:
            raise RuntimeError("Не найден контент " + doc["document_id"])
        index = {"schema_version": "1.0", "document_id": doc["document_id"], "tables": [], "clauses": []}
        clause_map = {}
        doc_errors = []
        for html_index, table in enumerate(content.find_all("table"), 1):
            data = convert_table(doc, table, html_index)
            schema = table_schema(data)
            validate_table(data, schema, doc_errors)
            filename = file_id(data["table_id"])
            data["schema"] = "tables/{}.schema.json".format(filename)
            (tables_dir / (filename + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            (tables_dir / (filename + ".schema.json")).write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
            table_sha256 = sha256(tables_dir / (filename + ".json"))
            anchor = data["source"]["anchor"]
            if anchor:
                if anchor not in clause_map:
                    clause_map[anchor] = {
                        "clause_id": anchor,
                        "number": None,
                        "title": data["source"]["clause_title"] or "Пункт документа",
                        "description": "Связь установлена по ближайшему якорю источника.",
                        "local_anchor": anchor,
                        "tables": [],
                        "formula_ids": [],
                    }
                clause_map[anchor]["tables"].append({"table_id": data["table_id"], "role": data["table_kind"]})
            index["tables"].append({
                "table_id": data["table_id"],
                "number": data["number"],
                "title": data["title"],
                "description": data["description"],
                "table_kind": data["table_kind"],
                "path": "tables/{}.json".format(filename),
                "schema": "tables/{}.schema.json".format(filename),
                "review_status": data["review_status"],
                "row_count": len(data["rows"]),
                "cell_count": data["review"]["extracted_cell_count"],
                "sha256": table_sha256,
                "clause_id": anchor,
            })
        index["clauses"] = list(clause_map.values())
        document = dict(doc)
        document.update({
            "schema_version": "1.0",
            "source": {
                "url": doc["url"],
                "html": str(html_path.relative_to(ROOT)),
                "html_sha256": sha256(html_path),
                "md": doc["md"],
                "pdf": doc["pdf"],
            },
            "tables": index["tables"],
            "clauses": index["clauses"],
            "coverage": {
                "html_tables": len(index["tables"]),
                "normative_tables": sum(item["table_kind"] == "normative" for item in index["tables"]),
                "layout_tables": sum(item["table_kind"] == "layout" for item in index["tables"]),
                "errors": len(doc_errors),
            },
        })
        (target_dir / "document.json").write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        (target_dir / "clauses.json").write_text(json.dumps({"schema_version": "1.0", "document_id": doc["document_id"], "clauses": index["clauses"]}, ensure_ascii=False, indent=2), encoding="utf-8")
        (target_dir / "tables" / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
        doc_schema = shared_schemas()["document.schema.json"]
        (target_dir / "document.schema.json").write_text(json.dumps(doc_schema, ensure_ascii=False, indent=2), encoding="utf-8")
        clause_schema = shared_schemas()["clause.schema.json"]
        (target_dir / "clauses.schema.json").write_text(json.dumps({"type": "object", "required": ["schema_version", "document_id", "clauses"], "properties": {"schema_version": {"const": "1.0"}, "document_id": {"const": doc["document_id"]}, "clauses": {"type": "array", "items": clause_schema}}}, ensure_ascii=False, indent=2), encoding="utf-8")
        coverage["documents"].append({"document_id": doc["document_id"], **document["coverage"]})
        coverage["totals"]["tables"] += len(index["tables"])
        coverage["totals"]["normative"] += document["coverage"]["normative_tables"]
        coverage["totals"]["layout"] += document["coverage"]["layout_tables"]
        coverage["totals"]["cells"] += sum(item["cell_count"] for item in index["tables"])
        coverage["totals"]["errors"] += len(doc_errors)
        all_errors.extend(doc_errors)
        print(doc["document_id"], document["coverage"], flush=True)
    (DATA / "coverage-report.json").write_text(json.dumps(coverage, ensure_ascii=False, indent=2), encoding="utf-8")
    if all_errors:
        print("\n".join(all_errors), file=sys.stderr)
        return 2
    print("Итого:", coverage["totals"])
    return 0


if __name__ == "__main__":
    raise SystemExit(extract())
