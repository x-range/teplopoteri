import hashlib
import json

import FreeCAD as App
import FreeCADGui as Gui


HELPER_VERSION = "0.2.0"
PROTOCOL_VERSION = 2


def _document(payload):
    name = payload.get("document_name")
    if not name:
        raise ValueError("document_name обязателен")
    document = App.getDocument(name)
    if document is None:
        raise ValueError("FreeCAD-документ не найден: {}".format(name))
    return document


def _object(document, name):
    value = document.getObject(name)
    if value is None:
        raise ValueError("FreeCAD-объект не найден: {}".format(name))
    return value


def _layer(value):
    layer = getattr(value, "Layer", None)
    if layer is None:
        return ""
    if isinstance(layer, str):
        return layer
    return getattr(layer, "Label", None) or getattr(layer, "Name", None) or str(layer)


def _shape_signature(value):
    shape = getattr(value, "Shape", None)
    if shape is None:
        return None
    points = []
    for vertex in shape.Vertexes:
        point = vertex.Point
        points.append((point.x, point.y, point.z))
    payload = {
        "type_id": value.TypeId,
        "points": points,
        "length": getattr(shape, "Length", None),
        "area": getattr(shape, "Area", None),
    }
    serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def _object_info(value, include_shape=False):
    result = {
        "name": value.Name,
        "label": value.Label,
        "type_id": value.TypeId,
        "layer": _layer(value),
        "shape_signature": _shape_signature(value),
    }
    if include_shape:
        shape = getattr(value, "Shape", None)
        if shape is not None:
            result["shape"] = {
                "length_mm": shape.Length,
                "area_mm2": shape.Area,
                "vertices": [(vertex.Point.x, vertex.Point.y, vertex.Point.z) for vertex in shape.Vertexes],
                "closed_wires": [wire.isClosed() for wire in shape.Wires],
            }
    return result


def inspect_document(payload):
    document = _document(payload)
    return {
        "mutation_outcome": "not_started",
        "document": {
            "name": document.Name,
            "label": document.Label,
            "file_name": document.FileName,
            "objects": [_object_info(value) for value in document.Objects],
        },
        "helper_version": HELPER_VERSION,
        "protocol_version": PROTOCOL_VERSION,
    }


def measure_objects(payload):
    document = _document(payload)
    names = payload.get("object_names")
    if not isinstance(names, list) or not names:
        raise ValueError("object_names должен быть непустым списком")
    return {
        "mutation_outcome": "not_started",
        "document_name": document.Name,
        "objects": [_object_info(_object(document, name), include_shape=True) for name in names],
        "internal_length_unit": "mm",
    }


def select_objects(payload):
    document = _document(payload)
    names = payload.get("object_names")
    if not isinstance(names, list) or not names:
        raise ValueError("object_names должен быть непустым списком")
    objects = [_object(document, name) for name in names]
    Gui.Selection.clearSelection()
    for value in objects:
        Gui.Selection.addSelection(document.Name, value.Name)
    view = Gui.getDocument(document.Name).activeView()
    if hasattr(view, "viewTop"):
        view.viewTop()
    if hasattr(view, "fitAll"):
        view.fitAll()
    return {
        "mutation_outcome": "completed",
        "document_name": document.Name,
        "selected_objects": [value.Name for value in objects],
        "selection_only": True,
    }


def _wire_points(wire, tolerance_mm):
    points = []
    edges = getattr(wire, "OrderedEdges", None) or wire.Edges
    for edge in edges:
        edge_points = edge.discretize(Deflection=tolerance_mm)
        for point in edge_points:
            coordinate = (point.x, point.y, point.z)
            if not points or coordinate != points[-1]:
                points.append(coordinate)
    if len(points) >= 2 and points[0] == points[-1]:
        points.pop()
    return points


def _text(value):
    content = getattr(value, "Text", None)
    if content is None:
        return None
    if isinstance(content, (list, tuple)):
        content = "\n".join(str(item) for item in content)
    content = str(content).strip()
    if not content:
        return None
    placement = getattr(value, "Placement", None)
    base = getattr(placement, "Base", None)
    if base is None:
        return None
    return {
        "text": content,
        "insert": [base.x, base.y, base.z],
        "layer": _layer(value),
        "from_block": False,
        "source_refs": [{"kind": "freecad_object", "name": value.Name, "type_id": value.TypeId}],
    }


def _reference_points(value):
    points = []
    for reference in getattr(value, "References2D", []):
        source = reference[0]
        subelements = reference[1] if len(reference) > 1 else []
        if isinstance(subelements, str):
            subelements = [subelements]
        for subelement in subelements:
            shape = getattr(source, "Shape", None)
            if shape is None:
                continue
            if subelement.startswith("Vertex"):
                index = int(subelement[6:]) - 1
                point = shape.Vertexes[index].Point
                points.append([point.x, point.y, point.z])
            elif subelement.startswith("Edge"):
                index = int(subelement[4:]) - 1
                vertices = shape.Edges[index].Vertexes
                for vertex in vertices[:2]:
                    point = vertex.Point
                    points.append([point.x, point.y, point.z])
    return points


def _dimension(value):
    is_dimension = "DrawViewDimension" in value.TypeId or (hasattr(value, "References2D") and hasattr(value, "MeasureType"))
    if not is_dimension:
        return None
    dimension_kind = str(getattr(value, "Type", "Distance"))
    if dimension_kind in ("Distance", "DistanceX", "DistanceY"):
        dimension_type = "aligned" if dimension_kind == "Distance" else "rotated"
    else:
        raise ValueError("Тип размера {} не поддерживается".format(dimension_kind))
    arbitrary = bool(getattr(value, "Arbitrary", False))
    return {
        "id": value.Name,
        "layer": _layer(value),
        "source_refs": [{"kind": "freecad_object", "name": value.Name, "type_id": value.TypeId}],
        "dimension_type": dimension_type,
        "defpoints": _reference_points(value),
        "measured_value": float(getattr(value, "Value")),
        "text": str(getattr(value, "FormatSpec", "")) if arbitrary else "",
        "text_override": arbitrary,
        "associativity": "freecad_references2d",
        "warnings": [],
    }


def export_entities(payload):
    document = _document(payload)
    if payload.get("units_confirmed") is not True:
        raise ValueError("units_confirmed=true требуется после подтверждения единиц пользователем")
    tolerance = float(payload.get("flattening_tolerance_mm", 0.01))
    if tolerance <= 0:
        raise ValueError("flattening_tolerance_mm должен быть больше нуля")
    polygons = []
    texts = []
    dimensions = []
    warnings = []
    for value in document.Objects:
        try:
            dimension = _dimension(value)
        except Exception as error:
            warnings.append("FreeCAD dimension {} не распознан: {}".format(value.Name, error))
            continue
        if dimension is not None:
            dimensions.append(dimension)
            continue
        text = _text(value)
        if text is not None:
            texts.append(text)
        shape = getattr(value, "Shape", None)
        if shape is None:
            continue
        for wire_index, wire in enumerate(shape.Wires):
            if not wire.isClosed():
                continue
            try:
                points = _wire_points(wire, tolerance)
                polygons.append({
                    "layer": _layer(value),
                    "source_refs": [{"kind": "freecad_object", "name": value.Name, "type_id": value.TypeId, "wire_index": wire_index}],
                    "coordinates": points,
                    "closed": True,
                    "from_block": False,
                })
            except Exception as error:
                warnings.append("FreeCAD object {} wire {} не распознан: {}".format(value.Name, wire_index, error))
    if document.Objects:
        warnings.append("FreeCAD не гарантирует сохранение исходных DXF handles и block provenance; используются object Name и TypeId")
    return {
        "schema_version": "1.0",
        "source": {
            "kind": "freecad",
            "interaction": "live",
            "application": "FreeCAD",
            "version": ".".join(App.Version()[:3]),
            "document_id": document.Name,
            "addon_version": payload.get("addon_version", "unknown"),
            "helper_version": HELPER_VERSION,
            "protocol_version": PROTOCOL_VERSION,
        },
        "source_file": document.FileName,
        "units": "mm",
        "units_confirmed": True,
        "polygons": polygons,
        "texts": texts,
        "dimensions": dimensions,
        "warnings": warnings,
        "mutation_outcome": "not_started",
    }


def recompute(payload):
    document = _document(payload)
    document.recompute()
    return {"mutation_outcome": "completed", "document_name": document.Name, "saved": False}


def save_current(payload):
    if payload.get("approved") is not True:
        raise ValueError("save_current требует approved=true после отдельной команды пользователя")
    document = _document(payload)
    if not document.FileName:
        raise ValueError("Несохранённый документ нельзя сохранить без явно выбранного пути; saveAs запрещён")
    document.save()
    return {"mutation_outcome": "completed", "document_name": document.Name, "file_name": document.FileName, "saved": True}


ACTIONS = {
    "inspect_document": inspect_document,
    "measure_objects": measure_objects,
    "select_objects": select_objects,
    "export_entities": export_entities,
    "recompute": recompute,
    "save_current": save_current,
}


def dispatch(action, payload):
    if action not in ACTIONS:
        raise ValueError("Неизвестный teplopoteri FreeCAD action: {}".format(action))
    if not isinstance(payload, dict):
        raise ValueError("payload должен быть объектом")
    return ACTIONS[action](payload)
