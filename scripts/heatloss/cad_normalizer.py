import json
import math
from pathlib import Path

import jsonschema

from .dimensioning import normalize_dimensions


UNIT_FACTORS = {"mm": 0.001, "cm": 0.01, "m": 1.0}
QUESTION_FIELDS = ("назначение и категория", "внутренняя температура", "высота", "вентиляция и инфильтрация", "наружные и внутренние ограждения")


class CadNormalizeError(ValueError):
    pass


def polygon_metrics(points, factor=1.0):
    coordinates = []
    for point in points:
        if hasattr(point, "x"):
            x, y = point.x, point.y
        else:
            x, y = point[0], point[1]
        coordinates.append((x * factor, y * factor))
    if len(coordinates) >= 2 and coordinates[0] == coordinates[-1]:
        coordinates.pop()
    if len(coordinates) < 3:
        raise CadNormalizeError("Замкнутый контур содержит менее трёх вершин")
    area = 0.0
    perimeter = 0.0
    for index, (x1, y1) in enumerate(coordinates):
        x2, y2 = coordinates[(index + 1) % len(coordinates)]
        area += x1 * y2 - x2 * y1
        perimeter += math.hypot(x2 - x1, y2 - y1)
    area = abs(area) / 2.0
    if area <= 0:
        raise CadNormalizeError("Нулевая площадь")
    return area, perimeter, coordinates


def inside(point, polygon):
    x, y = point
    inside_polygon = False
    previous = polygon[-1]
    for current in polygon:
        x1, y1 = previous
        x2, y2 = current
        if (y1 > y) != (y2 > y):
            crossing_x = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < crossing_x:
                inside_polygon = not inside_polygon
        previous = current
    return inside_polygon


def normalize_polygons(polygons, texts, config, source, source_file, warnings=None, limitations=None, dimensions=None):
    units = config["units"]
    if units not in UNIT_FACTORS:
        raise CadNormalizeError("Live CAD-адаптер должен передать подтверждённые единицы mm, cm или m")
    factor = UNIT_FACTORS[units]
    room_layers = {layer.upper() for layer in config["room_layers"]}
    text_layers = {layer.upper() for layer in config.get("text_layers", [])}
    normalized_polygons = []
    normalized_texts = []
    warnings = list(warnings or [])
    for polygon in polygons:
        layer = polygon["layer"].upper()
        if layer not in room_layers:
            continue
        try:
            area, perimeter, coordinates = polygon_metrics(polygon["coordinates"], factor)
            normalized = dict(polygon)
            normalized.update({"layer": layer, "area_m2": area, "perimeter_m": perimeter, "coordinates": coordinates})
            normalized_polygons.append(normalized)
        except Exception as error:
            warnings.append("Контур {} не распознан: {}".format(polygon.get("handle") or polygon.get("source_refs") or "без ID", error))
    for text in texts:
        layer = text["layer"].upper()
        if text_layers and layer not in text_layers:
            continue
        content = text["text"].strip()
        if content:
            normalized_texts.append({
                "text": content,
                "insert": (text["insert"][0] * factor, text["insert"][1] * factor),
                "layer": layer,
                "from_block": text.get("from_block", False),
            })
    prefix = config.get("id_prefix", "DXF")
    rooms = []
    questions = []
    for index, polygon in enumerate(normalized_polygons, 1):
        room_id = "{}_{:03d}".format(prefix, index)
        labels = [text["text"] for text in normalized_texts if inside(text["insert"], polygon["coordinates"])]
        label = " / ".join(sorted(labels))
        room = {
            "id": room_id,
            "layer": polygon["layer"],
            "label": label,
            "name": label or room_id,
            "area_m2": polygon["area_m2"],
            "perimeter_m": polygon["perimeter_m"],
            "section": config["section"],
            "floor": config["floor"],
            "from_block": polygon.get("from_block", False),
            "confirmed": False,
        }
        if polygon.get("handle") is not None:
            room["handle"] = polygon["handle"]
        if polygon.get("source_refs"):
            room["source_refs"] = polygon["source_refs"]
        rooms.append(room)
        for field in QUESTION_FIELDS:
            questions.append({"room_id": room_id, "field": field, "context": "Площадь {:.2f} м², подпись: {}".format(polygon["area_m2"], label or "отсутствует")})
    if not rooms:
        warnings.append("Не найдено замкнутых контуров помещений на заданных слоях")
    normalized_dimensions, dimension_warnings, dimension_questions = normalize_dimensions(dimensions or [], config, factor, units)
    warnings.extend(dimension_warnings)
    questions.extend(dimension_questions)
    result = {
        "schema_version": "1.2",
        "geometry_profile": config.get("geometry_profile", "legacy_unspecified"),
        "dimensions": normalized_dimensions,
        "source_file": str(source_file or ""),
        "source": source,
        "units": units,
        "units_confirmed": bool(config.get("units_confirmed", False)),
        "rooms": rooms,
        "questions": questions,
        "warnings": warnings,
        "status": "requires_user_confirmation",
        "limitations": limitations or [
            "Импортированы только поддерживаемые замкнутые контуры на заданных слоях",
            "Тепловые характеристики, назначение, высоты и ограждения из геометрии не выводятся",
            "Размеры читаются без изменения CAD; привязка и подтверждение выполняются пользователем",
            "Площадь и подписи помещений должны быть подтверждены пользователем",
        ],
    }
    return result


def import_live_entities(input_path, config, config_schema_path, entities_schema_path, output_schema_path):
    config_errors = list(jsonschema.Draft202012Validator(json.loads(Path(config_schema_path).read_text(encoding="utf-8"))).iter_errors(config))
    if config_errors:
        raise CadNormalizeError("Ошибка настроек CAD: " + "; ".join(error.message for error in config_errors))
    with Path(input_path).open(encoding="utf-8") as handle:
        entities = json.load(handle)
    errors = list(jsonschema.Draft202012Validator(json.loads(Path(entities_schema_path).read_text(encoding="utf-8"))).iter_errors(entities))
    if errors:
        raise CadNormalizeError("Ошибка сущностей CAD: " + "; ".join(error.message for error in errors))
    config = dict(config)
    config["units"] = entities["units"]
    config["units_confirmed"] = entities.get("units_confirmed", False)
    if not config["units_confirmed"]:
        raise CadNormalizeError("Единицы live CAD должны быть подтверждены пользователем до нормализации")
    result = normalize_polygons(
        entities["polygons"],
        entities["texts"],
        config,
        entities["source"],
        entities.get("source_file", ""),
        entities.get("warnings"),
        dimensions=entities.get("dimensions"),
    )
    validate_cad_import(result, output_schema_path)
    return result


def validate_cad_import(value, schema_path):
    schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    errors = list(jsonschema.Draft202012Validator(schema).iter_errors(value))
    if errors:
        raise CadNormalizeError("Ошибка нормализованного CAD-импорта: " + "; ".join(error.message for error in errors))
