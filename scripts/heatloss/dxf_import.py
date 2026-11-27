import json
import math
from pathlib import Path

import jsonschema


UNIT_FACTORS = {"mm": 0.001, "cm": 0.01, "m": 1.0}
INSUNITS = {4: "mm", 5: "cm", 6: "m"}


class DxfImportError(ValueError):
    pass


def _polygon_metrics(points, factor):
    coordinates = [(point.x * factor, point.y * factor) for point in points]
    if len(coordinates) < 3:
        raise DxfImportError("Замкнутый контур содержит менее трёх вершин")
    area = 0.0
    perimeter = 0.0
    for index, (x1, y1) in enumerate(coordinates):
        x2, y2 = coordinates[(index + 1) % len(coordinates)]
        area += x1 * y2 - x2 * y1
        perimeter += math.hypot(x2 - x1, y2 - y1)
    return abs(area) / 2.0, perimeter, coordinates


def _inside(point, polygon):
    x, y = point
    inside = False
    previous = polygon[-1]
    for current in polygon:
        x1, y1 = previous
        x2, y2 = current
        if (y1 > y) != (y2 > y):
            crossing_x = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < crossing_x:
                inside = not inside
        previous = current
    return inside


def _text(entity):
    if entity.dxftype() == "TEXT":
        return entity.dxf.text.strip(), (entity.dxf.insert.x, entity.dxf.insert.y)
    return entity.plain_text().strip(), (entity.dxf.insert.x, entity.dxf.insert.y)


def import_dxf(dxf_path, config, schema_path):
    try:
        import ezdxf
        from ezdxf.path import make_path
    except ImportError as error:
        raise DxfImportError("Для DXF установите зависимости: python3 -m pip install -r requirements.txt") from error

    with open(schema_path, encoding="utf-8") as handle:
        schema = json.load(handle)
    errors = list(jsonschema.Draft202012Validator(schema).iter_errors(config))
    if errors:
        raise DxfImportError("Ошибки настроек DXF: " + "; ".join(error.message for error in errors))

    document = ezdxf.readfile(str(dxf_path))
    units = config["units"]
    warnings = []
    if units == "auto":
        header_units = int(document.header.get("$INSUNITS", 0))
        if header_units not in INSUNITS:
            raise DxfImportError("$INSUNITS={} не даёт надёжного масштаба. Задайте units: mm, cm или m после проверки чертежа".format(header_units))
        units = INSUNITS[header_units]
        warnings.append("Масштаб определён по $INSUNITS: {}; подтвердите его по чертежу".format(units))
    factor = UNIT_FACTORS[units]
    room_layers = {layer.upper() for layer in config["room_layers"]}
    text_layers = {layer.upper() for layer in config.get("text_layers", [])}
    polygons = []
    texts = []
    unsupported = []
    insert_count = 0

    def handle_entity(entity, from_block=False):
        entity_type = entity.dxftype()
        layer = entity.dxf.layer.upper()
        if entity_type == "INSERT":
            return
        if entity_type in ("LWPOLYLINE", "POLYLINE") and layer in room_layers:
            if not entity.closed:
                unsupported.append("Открытый контур на слое {} пропущен (handle {})".format(layer, entity.dxf.handle))
                return
            try:
                points = list(make_path(entity).flattening(config.get("flattening_tolerance", 0.01)))
                area, perimeter, coordinates = _polygon_metrics(points, factor)
                if area <= 0:
                    raise DxfImportError("Нулевая площадь")
                polygons.append({"layer": layer, "handle": entity.dxf.handle, "area_m2": area, "perimeter_m": perimeter, "coordinates": coordinates, "from_block": from_block})
            except Exception as error:
                unsupported.append("Контур {} не распознан: {}".format(entity.dxf.handle, error))
        elif entity_type in ("TEXT", "MTEXT") and (not text_layers or layer in text_layers):
            content, insert = _text(entity)
            if content:
                texts.append({"text": content, "insert": (insert[0] * factor, insert[1] * factor), "layer": layer, "from_block": from_block})

    for entity in document.modelspace():
        if entity.dxftype() == "INSERT":
            insert_count += 1
            try:
                for virtual in entity.virtual_entities():
                    handle_entity(virtual, True)
            except Exception as error:
                unsupported.append("Блок {} не разобран: {}".format(entity.dxf.handle, error))
        else:
            handle_entity(entity)

    if insert_count:
        warnings.append("Обнаружены вхождения блоков: {}; виртуальные примитивы обработаны, результат требует проверки".format(insert_count))
    if not polygons:
        warnings.append("Не найдено замкнутых полилиний помещений на заданных слоях")

    prefix = config.get("id_prefix", "DXF")
    rooms = []
    questions = []
    for index, polygon in enumerate(polygons, 1):
        room_id = "{}_{:03d}".format(prefix, index)
        labels = [text["text"] for text in texts if _inside(text["insert"], polygon["coordinates"])]
        label = " / ".join(sorted(labels))
        rooms.append({
            "id": room_id,
            "layer": polygon["layer"],
            "handle": polygon["handle"],
            "label": label,
            "name": label or room_id,
            "area_m2": polygon["area_m2"],
            "perimeter_m": polygon["perimeter_m"],
            "section": config["section"],
            "floor": config["floor"],
            "from_block": polygon["from_block"],
            "confirmed": False,
        })
        for field in ("назначение и категория", "внутренняя температура", "высота", "вентиляция и инфильтрация", "наружные и внутренние ограждения"):
            questions.append({"room_id": room_id, "field": field, "context": "Площадь {:.2f} м², подпись: {}".format(polygon["area_m2"], label or "отсутствует")})

    warnings.extend(unsupported)
    return {
        "schema_version": "1.0",
        "source_file": str(Path(dxf_path).resolve()),
        "units": units,
        "rooms": rooms,
        "questions": questions,
        "warnings": warnings,
        "status": "requires_user_confirmation",
        "limitations": [
            "Импортированы только замкнутые LWPOLYLINE/POLYLINE на заданных слоях",
            "Тепловые характеристики, назначение, высоты и ограждения из геометрии не выводятся",
            "Площадь и подписи помещений должны быть подтверждены пользователем",
        ],
    }
