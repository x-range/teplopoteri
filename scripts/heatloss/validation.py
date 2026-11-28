import json
from collections import Counter

import jsonschema

from .dimensioning import enclosure_areas, geometry_errors, opening_area


class InputError(ValueError):
    pass


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def _unique(items, label, errors):
    counts = Counter(item["id"] for item in items)
    for item_id, count in counts.items():
        if count > 1:
            errors.append("{}: идентификатор {!r} повторяется {} раз".format(label, item_id, count))


def validate_building(data, schema_path, normatives):
    with open(schema_path, encoding="utf-8") as handle:
        schema = json.load(handle)
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    schema_errors = sorted(validator.iter_errors(data), key=lambda error: list(error.absolute_path))
    if schema_errors:
        messages = []
        for error in schema_errors:
            path = ".".join(str(part) for part in error.absolute_path) or "корень"
            messages.append("{}: {}".format(path, error.message))
        raise InputError("Ошибки схемы исходных данных:\n- " + "\n- ".join(messages))

    errors = []
    warnings = []
    _unique(data["materials"], "Материалы", errors)
    _unique(data["constructions"], "Конструкции", errors)
    _unique(data["rooms"], "Помещения", errors)
    _unique(data["enclosures"], "Ограждения", errors)
    _unique(data["openings"], "Проёмы", errors)

    materials = {item["id"]: item for item in data["materials"]}
    constructions = {item["id"]: item for item in data["constructions"]}
    rooms = {item["id"]: item for item in data["rooms"]}
    enclosures = {item["id"]: item for item in data["enclosures"]}

    for construction in data["constructions"]:
        if construction["mode"] == "layered":
            if construction["alpha_internal_id"] not in normatives["internal"]:
                errors.append("Конструкция {}: неизвестный alpha_internal_id".format(construction["id"]))
            if construction["alpha_external_id"] not in normatives["external"]:
                errors.append("Конструкция {}: неизвестный alpha_external_id; добавьте проверенное значение в нормативный JSON".format(construction["id"]))
            for layer in construction["layers"]:
                if layer["material_id"] not in materials:
                    errors.append("Конструкция {}: неизвестный материал {}".format(construction["id"], layer["material_id"]))

    for enclosure in data["enclosures"]:
        errors.extend(geometry_errors(enclosure))
        if enclosure["room_id"] not in rooms:
            errors.append("Ограждение {}: неизвестное помещение".format(enclosure["id"]))
        if enclosure["construction_id"] not in constructions:
            errors.append("Ограждение {}: неизвестная конструкция".format(enclosure["id"]))
        if enclosure["adjacency"] != "outdoor" and "adjacent_temp_c" not in enclosure:
            errors.append("Ограждение {}: требуется adjacent_temp_c и его источник".format(enclosure["id"]))
        if enclosure["adjacency"] != "outdoor" and "adjacent_temp_source" not in enclosure:
            errors.append("Ограждение {}: требуется adjacent_temp_source".format(enclosure["id"]))
        if enclosure["room_id"] in rooms and enclosure["adjacency"] == "heated":
            delta = rooms[enclosure["room_id"]]["indoor_temp_c"] - enclosure.get("adjacent_temp_c", 0)
            if abs(delta) <= 4:
                warnings.append("Ограждение {}: |Δt| <= 4 °C, потери через внутреннее ограждение исключены по примечанию 1 к А.2".format(enclosure["id"]))
            else:
                warnings.append("Ограждение {}: проверьте обратную передачу тепла в смежном помещении; автоматически она не создаётся".format(enclosure["id"]))

    opening_areas = Counter()
    for opening in data["openings"]:
        errors.extend(geometry_errors(opening, opening=True))
        if opening["enclosure_id"] not in enclosures:
            errors.append("Проём {}: неизвестное ограждение".format(opening["id"]))
            continue
        if opening["construction_id"] not in constructions:
            errors.append("Проём {}: неизвестная конструкция".format(opening["id"]))
        opening_areas[opening["enclosure_id"]] += opening_area(opening)

    for enclosure in data["enclosures"]:
        gross, _, _ = enclosure_areas(enclosure, [])
        if opening_areas[enclosure["id"]] > gross + 1e-9:
            errors.append("Ограждение {}: площадь проёмов превышает площадь ограждения".format(enclosure["id"]))

    for room in data["rooms"]:
        if room["ventilation"]["volume_flow_m3_h"] > 0 and room["ventilation"]["supply_temp_c"] <= -273:
            errors.append("Помещение {}: невозможная температура приточного воздуха".format(room["id"]))
        if not any(item["room_id"] == room["id"] for item in data["enclosures"]):
            warnings.append("Помещение {}: не задано ни одного ограждения".format(room["id"]))

    if errors:
        raise InputError("Ошибки связей и исходных данных:\n- " + "\n- ".join(errors))
    return warnings
