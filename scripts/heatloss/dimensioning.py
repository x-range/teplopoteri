import json
import math
import re
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import jsonschema

from .paths import ROOT


class DimensioningError(ValueError):
    pass


RULES_PATH = ROOT / "data" / "normatives" / "dimensioning-rules.json"
RULES_SCHEMA_PATH = ROOT / "schemas" / "dimensioning-rules.schema.json"
AUDIT_SCHEMA_PATH = ROOT / "schemas" / "dimension-audit.schema.json"
LINEAR_DIMENSION_TYPES = {"rotated", "aligned"}
SUPPORTED_PROFILES = {"A2_axes", "A3_internal_surfaces", "legacy_unspecified"}
ROLE_BASES = {
    "external_wall_row_length": "internal_wall_axes",
    "external_wall_corner_length": "outer_corner_to_internal_wall_axis",
    "internal_wall_length": ("inner_external_wall_to_internal_wall_axis", "internal_wall_axes"),
    "opening_width": "min_construction_opening",
    "opening_height": "min_construction_opening",
}
ROLE_FIELDS = {
    "external_wall_row_length": {"length"},
    "external_wall_corner_length": {"length"},
    "internal_wall_length": {"length"},
    "wall_height": {"height"},
    "opening_width": {"width"},
    "opening_height": {"height"},
    "opening_count": {"count"},
    "enclosure_area": {"area"},
}


def load_dimension_rules(path=RULES_PATH, schema_path=RULES_SCHEMA_PATH):
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    errors = list(jsonschema.Draft202012Validator(schema).iter_errors(document))
    if errors:
        raise DimensioningError("Ошибка реестра правил обмера: " + "; ".join(error.message for error in errors))
    identifiers = [item["id"] for item in document["rules"]]
    if len(set(identifiers)) != len(identifiers):
        raise DimensioningError("В реестре правил обмера повторяются идентификаторы")
    return document


def round_value(value, precision):
    quantum = Decimal(str(precision))
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP))


def linear_m(value):
    return round_value(value, 0.01)


def area_m2(value):
    return round_value(value, 0.01)


def linear_bridge_m(value):
    return round_value(value, 0.1)


def point_bridge_count(value):
    rounded = round_value(value, 1)
    if not math.isclose(float(value), rounded, rel_tol=0.0, abs_tol=1e-9):
        raise DimensioningError("Количество точечных неоднородностей должно быть целым")
    return int(rounded)


def opening_area(opening):
    width = linear_m(opening["width_m"])
    height = linear_m(opening["height_m"])
    return area_m2(width * height * opening["count"])


def enclosure_areas(enclosure, openings):
    if "area_m2" in enclosure:
        gross = area_m2(enclosure["area_m2"])
    else:
        gross = area_m2(linear_m(enclosure["length_m"]) * linear_m(enclosure["height_m"]))
    opening_total = area_m2(sum(opening_area(item) for item in openings))
    return gross, opening_total, area_m2(gross - opening_total)


def geometry_profile(item):
    return item.get("geometry_profile", "legacy_unspecified")


def geometry_basis(item, opening=False):
    default = "min_construction_opening" if opening and geometry_profile(item) == "A2_axes" else "legacy_unspecified"
    return item.get("measurement_basis", default)


def geometry_errors(item, opening=False):
    label = "Проём" if opening else "Ограждение"
    profile = geometry_profile(item)
    basis = geometry_basis(item, opening)
    errors = []
    if profile not in SUPPORTED_PROFILES:
        errors.append("{} {}: неизвестный geometry_profile {}".format(label, item["id"], profile))
        return errors
    if profile == "A3_internal_surfaces":
        errors.append("{} {}: профиль A3_internal_surfaces только объявлен; расчёт А.3 в текущем релизе не поддерживается".format(label, item["id"]))
    if profile == "A2_axes" and basis == "internal_surface":
        errors.append("{} {}: internal_surface относится к А.3 и не смешивается с A2_axes".format(label, item["id"]))
    if opening and profile == "A2_axes" and basis != "min_construction_opening":
        errors.append("Проём {}: для A2_axes требуется measurement_basis=min_construction_opening".format(item["id"]))
    return errors


def parse_dimension_text(value):
    if value is None:
        return None
    text = str(value).strip().replace("\xa0", " ").replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"[-+]?\d+(?:\.\d+)?", text):
        return None
    return float(text)


def normalize_dimensions(dimensions, config, factor, units):
    assignments = config.get("dimension_assignments", {})
    units_confirmed = bool(config.get("units_confirmed", False))
    normalized = []
    warnings = []
    questions = []
    identifiers = set()
    for index, dimension in enumerate(dimensions, 1):
        dimension_id = str(dimension.get("id") or dimension.get("handle") or "DIM_{:03d}".format(index))
        if dimension_id in identifiers:
            raise DimensioningError("Повторяется идентификатор размера: {}".format(dimension_id))
        identifiers.add(dimension_id)
        dimension_type = dimension.get("dimension_type", "aligned")
        if dimension_type not in LINEAR_DIMENSION_TYPES:
            warnings.append("Размер {} типа {} не поддерживается для теплового обмера".format(dimension_id, dimension_type))
            continue
        measured = float(dimension["measured_value"])
        text_value = dimension.get("text_value")
        if text_value is None:
            text_value = parse_dimension_text(dimension.get("text"))
        assignment = dict(dimension)
        assignment.update(assignments.get(dimension_id, {}))
        status = assignment.get("status", "candidate")
        if assignment.get("confirmed") is True:
            status = "confirmed" if units_confirmed else "candidate"
            if not units_confirmed:
                warnings.append("Размер {} отмечен как подтверждённый, но единицы чертежа не подтверждены".format(dimension_id))
        if status not in ("candidate", "confirmed", "rejected"):
            raise DimensioningError("Размер {}: недопустимый статус {}".format(dimension_id, status))
        item_warnings = list(dimension.get("warnings", []))
        if measured <= 0:
            item_warnings.append("Измерение должно быть положительным")
        if assignment.get("text_override", False) and text_value is None:
            item_warnings.append("Ручной размерный текст не является числом: {}".format(dimension.get("text", "")))
        if text_value is not None and not math.isclose(measured, text_value, rel_tol=1e-9, abs_tol=1e-6 * max(1.0, abs(measured))):
            item_warnings.append("Размерный текст {} отличается от CAD-измерения {}; требуется подтверждение".format(text_value, measured))
            if status == "confirmed":
                item_warnings.append("Подтверждение относится к размерному числу как проектному значению по ГОСТ 2.307-2011, 4.1")
        defpoints = []
        for point in dimension.get("defpoints", []):
            defpoints.append([float(coordinate) * factor for coordinate in point])
        role = assignment.get("candidate_role", "unassigned")
        result = {
            "id": dimension_id,
            "layer": dimension.get("layer", ""),
            "dimension_type": dimension_type,
            "defpoints": defpoints,
            "measured_value": measured,
            "text_value": text_value,
            "text": dimension.get("text", ""),
            "units": units,
            "measured_value_m": measured * factor,
            "text_value_m": text_value * factor if text_value is not None else None,
            "text_override": bool(assignment.get("text_override", False)),
            "associativity": dimension.get("associativity", "unknown"),
            "candidate_role": role,
            "status": status,
            "warnings": item_warnings,
        }
        for key in ("handle", "source_refs", "target_room_id", "target_enclosure_id", "from_block"):
            if key in assignment:
                result[key] = assignment[key]
        normalized.append(result)
        warnings.extend("Размер {}: {}".format(dimension_id, message) for message in item_warnings)
        if role == "unassigned":
            questions.append({"dimension_id": dimension_id, "field": "candidate_role/target", "context": "Назначьте тип размера и связь с помещением или ограждением"})
    return normalized, warnings, questions


def _issue(issues, severity, code, message, dimension_id=None, target_id=None, rule_id=None):
    item = {"severity": severity, "code": code, "message": message}
    if dimension_id:
        item["dimension_id"] = dimension_id
    if target_id:
        item["target_id"] = target_id
    if rule_id:
        item["rule_id"] = rule_id
    issues.append(item)


def _audit_building_item(item, opening, dimensions_by_id, issues):
    target = "opening" if opening else "enclosure"
    for message in geometry_errors(item, opening):
        _issue(issues, "error", "GEOMETRY_PROFILE", message, target_id=item["id"])
    refs = item.get("geometry_refs", [])
    if not refs:
        _issue(issues, "warning", "GEOMETRY_REFS_MISSING", "{} {}: машинные ссылки на исходные размеры не заданы; значения остаются ручным вводом".format(target, item["id"]), target_id=item["id"])
        return False
    allowed_roles = {"width", "height", "count"} if opening else {"length", "height", "area"}
    for reference in refs:
        dimension_id = reference["dimension_id"]
        role = reference["role"]
        if role not in allowed_roles:
            _issue(issues, "error", "GEOMETRY_REF_ROLE", "{} {}: недопустимая роль ссылки {}".format(target, item["id"], role), dimension_id, item["id"])
            continue
        dimension = dimensions_by_id.get(dimension_id)
        if dimension is None:
            _issue(issues, "error", "DIMENSION_NOT_FOUND", "{} {}: размер {} отсутствует в CAD-импорте".format(target, item["id"], dimension_id), dimension_id, item["id"])
            continue
        candidate_role = dimension["candidate_role"]
        expected_basis = ROLE_BASES.get(candidate_role)
        allowed_bases = (expected_basis,) if isinstance(expected_basis, str) else expected_basis
        if allowed_bases and geometry_basis(item, opening) not in allowed_bases:
            _issue(issues, "error", "MEASUREMENT_BASIS_MISMATCH", "{} {}: размер {} требует measurement_basis={}, получено {}".format(target, item["id"], dimension_id, " или ".join(allowed_bases), geometry_basis(item, opening)), dimension_id, item["id"])
        if candidate_role == "unassigned":
            _issue(issues, "error", "DIMENSION_UNASSIGNED", "{} {}: размер {} не имеет расчётной роли".format(target, item["id"], dimension_id), dimension_id, item["id"])
        elif role not in ROLE_FIELDS.get(candidate_role, {role}):
            _issue(issues, "error", "DIMENSION_ROLE_MISMATCH", "{} {}: размер {} с ролью {} несовместим с полем {}".format(target, item["id"], dimension_id, candidate_role, role), dimension_id, item["id"])
        if dimension["status"] != "confirmed":
            _issue(issues, "error", "DIMENSION_NOT_CONFIRMED", "{} {}: размер {} не подтверждён".format(target, item["id"], dimension_id), dimension_id, item["id"])
            continue
        if role == "count":
            expected = item["count"]
            actual = dimension["measured_value_m"]
            matches = math.isclose(expected, actual, rel_tol=0.0, abs_tol=1e-9)
        elif role == "area":
            expected = item.get("area_m2")
            if expected is None:
                _issue(issues, "error", "GEOMETRY_REF_AREA", "{} {}: роль area требует area_m2 в исходных данных".format(target, item["id"]), dimension_id, item["id"])
                continue
            actual = dimension["measured_value_m"]
            matches = math.isclose(area_m2(expected), area_m2(actual), rel_tol=0.0, abs_tol=1e-9)
        else:
            expected = item["{}_m".format(role)]
            actual = dimension["measured_value_m"]
            matches = math.isclose(linear_m(expected), linear_m(actual), rel_tol=0.0, abs_tol=1e-9)
        if not matches:
            _issue(issues, "error", "DIMENSION_VALUE_MISMATCH", "{} {}: подтверждённое значение {} отличается от размера {} ({})".format(target, item["id"], expected, dimension_id, actual), dimension_id, item["id"])
    return True


def audit_dimensions(cad_report, building=None, building_file=None):
    dimensions = cad_report.get("dimensions", [])
    issues = []
    if not cad_report.get("units_confirmed", False):
        _issue(issues, "error", "UNITS_NOT_CONFIRMED", "Единицы CAD-документа не подтверждены")
    profile = cad_report.get("geometry_profile", "legacy_unspecified")
    if profile == "A3_internal_surfaces":
        _issue(issues, "error", "A3_NOT_SUPPORTED", "Профиль A3_internal_surfaces объявлен, но расчёт А.3 в текущем релизе не поддерживается")
    if not dimensions:
        _issue(issues, "warning", "DIMENSIONS_MISSING", "В CAD-импорте нет поддерживаемых линейных размеров")
    seen = set()
    for dimension in dimensions:
        for message in dimension.get("warnings", []):
            _issue(issues, "warning", "DIMENSION_IMPORT", message, dimension["id"], rule_id="GOST2307_DIMENSION_VALUE" if "отличается" in message else None)
        if dimension["candidate_role"] == "unassigned":
            _issue(issues, "warning", "DIMENSION_UNASSIGNED", "Размер {} не привязан к расчётному объекту".format(dimension["id"]), dimension["id"])
        target = dimension.get("target_enclosure_id")
        if target:
            signature = (target, dimension["candidate_role"], round(dimension["measured_value_m"], 6))
            if signature in seen:
                _issue(issues, "warning", "DIMENSION_DUPLICATE", "Обнаружен повторяющийся размер {} для {}".format(dimension["id"], target), dimension["id"], target)
            seen.add(signature)
    linked = False
    if building is not None:
        dimensions_by_id = {item["id"]: item for item in dimensions}
        for enclosure in building.get("enclosures", []):
            linked = _audit_building_item(enclosure, False, dimensions_by_id, issues) or linked
        for opening in building.get("openings", []):
            linked = _audit_building_item(opening, True, dimensions_by_id, issues) or linked
    error_count = sum(item["severity"] == "error" for item in issues)
    warning_count = sum(item["severity"] == "warning" for item in issues)
    candidate_count = sum(item["status"] == "candidate" for item in dimensions)
    if error_count:
        status = "failed"
    elif candidate_count or warning_count or not linked:
        status = "requires_user_confirmation"
    else:
        status = "passed"
    result = {
        "schema_version": "1.0",
        "source_file": cad_report.get("source_file", ""),
        "geometry_profile": profile,
        "summary": {
            "dimensions": len(dimensions),
            "confirmed": sum(item["status"] == "confirmed" for item in dimensions),
            "candidates": candidate_count,
            "errors": error_count,
            "warnings": warning_count,
        },
        "dimensions": dimensions,
        "issues": issues,
        "status": status,
    }
    if building_file:
        result["building_file"] = str(building_file)
    schema = json.loads(AUDIT_SCHEMA_PATH.read_text(encoding="utf-8"))
    errors = list(jsonschema.Draft202012Validator(schema).iter_errors(result))
    if errors:
        raise DimensioningError("Ошибка результата аудита размеров: " + "; ".join(error.message for error in errors))
    return result
