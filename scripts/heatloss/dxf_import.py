import json
from pathlib import Path

import jsonschema

from .cad_normalizer import normalize_polygons, validate_cad_import
from .paths import ROOT


CAD_IMPORT_SCHEMA = ROOT / "schemas" / "cad-import.schema.json"
INSUNITS = {4: "mm", 5: "cm", 6: "m"}


class DxfImportError(ValueError):
    pass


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
                coordinates = [(point.x, point.y) for point in points]
                polygons.append({"layer": layer, "handle": entity.dxf.handle, "coordinates": coordinates, "closed": True, "from_block": from_block})
            except Exception as error:
                unsupported.append("Контур {} не распознан: {}".format(entity.dxf.handle, error))
        elif entity_type in ("TEXT", "MTEXT") and (not text_layers or layer in text_layers):
            content, insert = _text(entity)
            if content:
                texts.append({"text": content, "insert": (insert[0], insert[1]), "layer": layer, "from_block": from_block})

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
    warnings.extend(unsupported)
    normalizer_config = dict(config)
    normalizer_config["units"] = units
    normalizer_config["units_confirmed"] = config.get("units_confirmed", config["units"] != "auto")
    result = normalize_polygons(
        polygons,
        texts,
        normalizer_config,
        {"kind": "dxf", "interaction": "file", "application": "ezdxf", "version": ezdxf.__version__},
        str(Path(dxf_path).resolve()),
        warnings,
        [
            "Импортированы только замкнутые LWPOLYLINE/POLYLINE на заданных слоях",
            "Тепловые характеристики, назначение, высоты и ограждения из геометрии не выводятся",
            "Площадь и подписи помещений должны быть подтверждены пользователем",
        ],
    )
    validate_cad_import(result, CAD_IMPORT_SCHEMA)
    return result
