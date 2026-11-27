import copy
import hashlib
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from openpyxl import load_workbook


MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
DOC_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
ET.register_namespace("", MAIN_NS)
ET.register_namespace("r", REL_NS)


def _hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _style_signature(workbook):
    result = {}
    for sheet in workbook.worksheets:
        result[sheet.title] = {
            "cells": {
                cell.coordinate: (
                    str(cell._style),
                    cell.number_format,
                    str(cell.alignment),
                    str(cell.protection),
                )
                for row in sheet.iter_rows()
                for cell in row
                if cell.has_style
            },
            "widths": {key: (value.width, value.hidden, value.outlineLevel) for key, value in sheet.column_dimensions.items()},
            "heights": {key: (value.height, value.hidden, value.outlineLevel) for key, value in sheet.row_dimensions.items()},
            "merged": sorted(str(item) for item in sheet.merged_cells.ranges),
            "images": len(sheet._images),
            "charts": len(sheet._charts),
        }
    return result


def _style_mapper(template, standard):
    cache = {}

    def add(collection_name, value):
        collection = getattr(template, collection_name)
        key = str(value)
        cache_key = (collection_name, key)
        if cache_key not in cache:
            collection.append(copy.copy(value))
            cache[cache_key] = len(collection) - 1
        return cache[cache_key]

    def map_style(style):
        key = str(style)
        cache_key = ("style", key)
        if cache_key in cache:
            return copy.copy(template._cell_styles[cache[cache_key]])
        mapped = copy.copy(style)
        mapped.fontId = add("_fonts", standard._fonts[style.fontId])
        mapped.fillId = add("_fills", standard._fills[style.fillId])
        mapped.borderId = add("_borders", standard._borders[style.borderId])
        if style.numFmtId >= 164:
            mapped.numFmtId = 164 + add("_number_formats", standard._number_formats[style.numFmtId - 164])
        mapped.alignmentId = add("_alignments", standard._alignments[style.alignmentId])
        mapped.protectionId = add("_protections", standard._protections[style.protectionId])
        template._cell_styles.append(mapped)
        cache[cache_key] = len(template._cell_styles) - 1
        return copy.copy(mapped)

    return map_style


def _copy_sheet(source, target, title, map_style):
    target.title = title
    for row in source.iter_rows():
        for source_cell in row:
            target_cell = target.cell(source_cell.row, source_cell.column, source_cell.value)
            if source_cell.has_style:
                target_cell._style = map_style(source_cell._style)
            if source_cell.hyperlink:
                target_cell._hyperlink = copy.copy(source_cell.hyperlink)
            if source_cell.comment:
                target_cell.comment = copy.copy(source_cell.comment)
    for key, value in source.column_dimensions.items():
        target.column_dimensions[key].width = value.width
        target.column_dimensions[key].hidden = value.hidden
        target.column_dimensions[key].outlineLevel = value.outlineLevel
    for key, value in source.row_dimensions.items():
        target.row_dimensions[key].height = value.height
        target.row_dimensions[key].hidden = value.hidden
        target.row_dimensions[key].outlineLevel = value.outlineLevel
    for merged in source.merged_cells.ranges:
        target.merge_cells(str(merged))
    target.freeze_panes = source.freeze_panes
    target.auto_filter.ref = source.auto_filter.ref
    target.print_area = source.print_area
    target.print_title_rows = source.print_title_rows
    target.sheet_format = copy.copy(source.sheet_format)
    target.sheet_properties = copy.copy(source.sheet_properties)
    target.page_margins = copy.copy(source.page_margins)
    target.page_setup = copy.copy(source.page_setup)
    target.print_options = copy.copy(source.print_options)
    target.sheet_view.zoomScale = source.sheet_view.zoomScale
    target.sheet_view.showGridLines = source.sheet_view.showGridLines
    target.sheet_state = source.sheet_state


def _cached_formulas(path):
    formulas = load_workbook(path, data_only=False, read_only=True)
    values = load_workbook(path, data_only=True, read_only=True)
    result = {}
    for sheet_name in formulas.sheetnames:
        result[sheet_name] = {}
        formula_sheet = formulas[sheet_name]
        value_sheet = values[sheet_name]
        for row in formula_sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    result[sheet_name][cell.coordinate] = value_sheet[cell.coordinate].value
    formulas.close()
    values.close()
    return result


def _sheet_paths(entries):
    workbook = ET.fromstring(entries["xl/workbook.xml"])
    relationships = ET.fromstring(entries["xl/_rels/workbook.xml.rels"])
    targets = {}
    for relationship in relationships:
        target = relationship.attrib["Target"]
        if target.startswith("/"):
            target = target.lstrip("/")
        else:
            target = "xl/" + target
        targets[relationship.attrib["Id"]] = target
    result = {}
    for sheet in workbook.find("{%s}sheets" % MAIN_NS):
        rel_id = sheet.attrib["{%s}id" % REL_NS]
        result[sheet.attrib["name"]] = targets[rel_id]
    return result


def _patch_caches(path, cache_map):
    path = Path(path)
    with zipfile.ZipFile(path) as archive:
        entries = {item.filename: archive.read(item.filename) for item in archive.infolist()}
        infos = archive.infolist()
    sheet_paths = _sheet_paths(entries)
    for sheet_name, cached_cells in cache_map.items():
        if sheet_name not in sheet_paths:
            continue
        xml_path = sheet_paths[sheet_name]
        root = ET.fromstring(entries[xml_path])
        for cell in root.iter("{%s}c" % MAIN_NS):
            coordinate = cell.attrib.get("r")
            if coordinate not in cached_cells:
                continue
            formula = cell.find("{%s}f" % MAIN_NS)
            if formula is None:
                continue
            cached = cached_cells[coordinate]
            value = cell.find("{%s}v" % MAIN_NS)
            if value is None:
                value = ET.SubElement(cell, "{%s}v" % MAIN_NS)
            if cached is None:
                value.text = None
            elif isinstance(cached, bool):
                cell.attrib["t"] = "b"
                value.text = "1" if cached else "0"
            elif isinstance(cached, (int, float)):
                cell.attrib.pop("t", None)
                value.text = repr(cached)
            else:
                cell.attrib["t"] = "str"
                value.text = str(cached)
        entries[xml_path] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    temporary = path.with_suffix(".tmp.xlsx")
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
        for info in infos:
            archive.writestr(info, entries[info.filename])
    temporary.replace(path)


def append_standard_sheets(template_path, standard_path, output_path):
    template_path = Path(template_path)
    standard_path = Path(standard_path)
    output_path = Path(output_path)
    if not template_path.is_file():
        raise FileNotFoundError("Пользовательский XLSX-шаблон не найден: {}".format(template_path))
    original_hash = _hash(template_path)
    template = load_workbook(template_path)
    original_signatures = _style_signature(template)
    standard = load_workbook(standard_path)
    map_style = _style_mapper(template, standard)
    for source in standard.worksheets:
        title = source.title
        if title in template.sheetnames:
            title = "Расчёт — " + title
        _copy_sheet(source, template.create_sheet(), title, map_style)
    template.save(output_path)
    standard.close()
    template.close()

    original_cache = _cached_formulas(template_path)
    standard_cache = _cached_formulas(standard_path)
    output_formula = load_workbook(output_path, data_only=False, read_only=True)
    output_names = output_formula.sheetnames
    output_formula.close()
    cache_map = {}
    for name in output_names:
        if name in original_cache:
            cache_map[name] = original_cache[name]
        elif name.startswith("Расчёт — "):
            source_name = name.removeprefix("Расчёт — ")
            cache_map[name] = standard_cache.get(source_name, {})
        else:
            cache_map[name] = standard_cache.get(name, {})
    _patch_caches(output_path, cache_map)

    original_after = load_workbook(output_path)
    for sheet_name, signature in original_signatures.items():
        current = _style_signature(original_after)[sheet_name]
        if current != signature:
            raise RuntimeError("Оформление исходного листа {} изменилось; пользовательский шаблон не принят".format(sheet_name))
    original_after.close()
    if _hash(template_path) != original_hash:
        raise RuntimeError("Исходный пользовательский шаблон был изменён")
    return output_path
