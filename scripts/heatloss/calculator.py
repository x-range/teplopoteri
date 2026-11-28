from collections import defaultdict

from .dimensioning import enclosure_areas, geometry_basis, geometry_profile, opening_area


CATEGORY_NAMES = {
    "residential": "Жилые помещения",
    "commercial": "Коммерческие помещения",
    "parking_heated": "Отапливаемые парковки",
    "parking_unheated": "Неотапливаемые парковки",
    "circulation": "Общедомовые помещения",
    "technical": "Технические помещения",
    "other": "Прочие помещения",
}


def source_text(source):
    if not source:
        return "Не указан"
    return "{}: {}".format(source["type"], source["reference"])


def geometry_source_text(item, opening=False):
    return "{}\n{} / {}".format(source_text(item.get("geometry_source")), geometry_profile(item), geometry_basis(item, opening))


def calculate(data, normatives, warnings=None):
    air = normatives["air"]
    materials = {item["id"]: item for item in data["materials"]}
    rooms = {item["id"]: item for item in data["rooms"]}
    construction_results = []
    constructions = {}

    for item in data["constructions"]:
        if item["mode"] == "direct":
            result = {
                "id": item["id"],
                "name": item["name"],
                "mode": "direct",
                "layers": [],
                "r_layers": None,
                "r_conditional": None,
                "r_reduced": item["r_reduced"],
                "u": 1.0 / item["r_reduced"],
                "source": source_text(item["r_source"]),
                "formula_id": "SP60-A.4",
            }
        else:
            layers = []
            r_layers = 0.0
            for number, layer in enumerate(item["layers"], 1):
                material = materials[layer["material_id"]]
                resistance = layer["thickness_m"] / material["lambda_w_mk"]
                r_layers += resistance
                layers.append({
                    "number": number,
                    "material_id": material["id"],
                    "material_name": material["name"],
                    "thickness_m": layer["thickness_m"],
                    "lambda_w_mk": material["lambda_w_mk"],
                    "resistance": resistance,
                    "source": source_text(material["source"]),
                    "formula_id": "SP50-layer-R",
                })
            alpha_internal = normatives["internal"][item["alpha_internal_id"]]["alpha_w_m2k"]
            alpha_external = normatives["external"][item["alpha_external_id"]]["alpha_w_m2k"]
            r_conditional = 1.0 / alpha_internal + r_layers + 1.0 / alpha_external
            r_reduced = item["thermal_uniformity"] * r_conditional
            result = {
                "id": item["id"],
                "name": item["name"],
                "mode": "layered",
                "layers": layers,
                "alpha_internal": alpha_internal,
                "alpha_external": alpha_external,
                "thermal_uniformity": item["thermal_uniformity"],
                "r_layers": r_layers,
                "r_conditional": r_conditional,
                "r_reduced": r_reduced,
                "u": 1.0 / r_reduced,
                "source": source_text(item["thermal_uniformity_source"]),
                "formula_id": "SP50-R+SP60-A.4",
            }
        construction_results.append(result)
        constructions[item["id"]] = result

    openings_by_enclosure = defaultdict(list)
    for opening in data["openings"]:
        openings_by_enclosure[opening["enclosure_id"]].append(opening)

    enclosure_results = []
    opening_results = []
    for enclosure in data["enclosures"]:
        room = rooms[enclosure["room_id"]]
        gross, openings_total, net = enclosure_areas(enclosure, openings_by_enclosure[enclosure["id"]])
        adjacent_temp = data["project"]["outdoor_temp_c"] if enclosure["adjacency"] == "outdoor" else enclosure["adjacent_temp_c"]
        delta = (room["indoor_temp_c"] - adjacent_temp) * enclosure["n"]
        excluded = enclosure["adjacency"] == "heated" and abs(room["indoor_temp_c"] - adjacent_temp) <= 4
        construction = constructions[enclosure["construction_id"]]
        heat_loss = 0.0 if excluded else net * construction["u"] * delta
        enclosure_results.append({
            "id": enclosure["id"],
            "room_id": room["id"],
            "name": enclosure["name"],
            "construction_id": construction["id"],
            "construction_name": construction["name"],
            "adjacency": enclosure["adjacency"],
            "gross_area_m2": gross,
            "openings_area_m2": openings_total,
            "net_area_m2": net,
            "geometry_profile": geometry_profile(enclosure),
            "measurement_basis": geometry_basis(enclosure),
            "r_reduced": construction["r_reduced"],
            "u": construction["u"],
            "adjacent_temp_c": adjacent_temp,
            "n": enclosure["n"],
            "delta_t": delta,
            "heat_loss_w": heat_loss,
            "excluded": excluded,
            "sources": {
                "n": source_text(enclosure["n_source"]),
                "adjacent_temp": "СП 131 / проектная наружная температура" if enclosure["adjacency"] == "outdoor" else source_text(enclosure["adjacent_temp_source"]),
                "geometry": geometry_source_text(enclosure),
            },
            "formula_id": "SP60-A.2",
        })
        for opening in openings_by_enclosure[enclosure["id"]]:
            area = opening_area(opening)
            opening_construction = constructions[opening["construction_id"]]
            opening_loss = 0.0 if excluded else area * opening_construction["u"] * delta
            opening_results.append({
                "id": opening["id"],
                "enclosure_id": enclosure["id"],
                "room_id": room["id"],
                "name": opening["name"],
                "construction_id": opening_construction["id"],
                "construction_name": opening_construction["name"],
                "width_m": opening["width_m"],
                "height_m": opening["height_m"],
                "count": opening["count"],
                "area_m2": area,
                "geometry_profile": geometry_profile(opening),
                "measurement_basis": geometry_basis(opening, opening=True),
                "r_reduced": opening_construction["r_reduced"],
                "u": opening_construction["u"],
                "adjacent_temp_c": adjacent_temp,
                "n": enclosure["n"],
                "delta_t": delta,
                "heat_loss_w": opening_loss,
                "excluded": excluded,
                "sources": {
                    "geometry": geometry_source_text(opening, opening=True),
                    "n": source_text(enclosure["n_source"]),
                },
                "formula_id": "SP60-A.2",
            })

    enclosure_by_room = defaultdict(float)
    for item in enclosure_results + opening_results:
        enclosure_by_room[item["room_id"]] += item["heat_loss_w"]

    room_results = []
    for room in data["rooms"]:
        ventilation = room["ventilation"]
        density = air["density_numerator"] / (air["density_temperature_offset_c"] + ventilation["supply_temp_c"])
        ventilation_delta = room["indoor_temp_c"] - ventilation["supply_temp_c"]
        ventilation_heat = (
            air["hour_conversion_w"]
            * ventilation["volume_flow_m3_h"]
            * density
            * air["specific_heat_kj_kgk"]
            * ventilation_delta
        )
        infiltration_delta = room["indoor_temp_c"] - data["project"]["outdoor_temp_c"]
        infiltration_heat = (
            air["hour_conversion_w"]
            * room["infiltration"]["mass_flow_kg_h"]
            * air["specific_heat_kj_kgk"]
            * infiltration_delta
        )
        transmission = enclosure_by_room[room["id"]]
        total = transmission + ventilation_heat + infiltration_heat + room["material_heating"]["value_w"] - room["internal_gains"]["value_w"]
        room_results.append({
            "id": room["id"],
            "name": room["name"],
            "category": room["category"],
            "category_name": CATEGORY_NAMES[room["category"]],
            "section": room["section"],
            "floor": room["floor"],
            "area_m2": room["area_m2"],
            "height_m": room["height_m"],
            "volume_m3": room["area_m2"] * room["height_m"],
            "indoor_temp_c": room["indoor_temp_c"],
            "ventilation_flow_m3_h": ventilation["volume_flow_m3_h"],
            "supply_temp_c": ventilation["supply_temp_c"],
            "air_density_kg_m3": density,
            "ventilation_heat_w": ventilation_heat,
            "infiltration_mass_kg_h": room["infiltration"]["mass_flow_kg_h"],
            "infiltration_heat_w": infiltration_heat,
            "transmission_heat_w": transmission,
            "material_heating_w": room["material_heating"]["value_w"],
            "internal_gains_w": room["internal_gains"]["value_w"],
            "total_heat_w": total,
            "total_heat_kw": total / 1000.0,
            "sources": {
                "indoor_temp": source_text(room["indoor_temp_source"]),
                "ventilation": source_text(ventilation["source"]),
                "infiltration": source_text(room["infiltration"]["source"]),
                "material_heating": source_text(room["material_heating"]["source"]),
                "internal_gains": source_text(room["internal_gains"]["source"]),
            },
            "formula_id": "SP60-A.1",
        })

    def aggregate(key):
        values = {}
        for room in room_results:
            group = str(room[key])
            if group not in values:
                values[group] = {
                    "name": room["category_name"] if key == "category" else group,
                    "room_count": 0,
                    "area_m2": 0.0,
                    "transmission_heat_w": 0.0,
                    "ventilation_heat_w": 0.0,
                    "infiltration_heat_w": 0.0,
                    "material_heating_w": 0.0,
                    "internal_gains_w": 0.0,
                    "total_heat_w": 0.0,
                }
            target = values[group]
            target["room_count"] += 1
            target["area_m2"] += room["area_m2"]
            for field in ("transmission_heat_w", "ventilation_heat_w", "infiltration_heat_w", "material_heating_w", "internal_gains_w", "total_heat_w"):
                target[field] += room[field]
        return list(values.values())

    summary = {
        "room_count": len(room_results),
        "area_m2": sum(room["area_m2"] for room in room_results),
        "transmission_heat_w": sum(room["transmission_heat_w"] for room in room_results),
        "ventilation_heat_w": sum(room["ventilation_heat_w"] for room in room_results),
        "infiltration_heat_w": sum(room["infiltration_heat_w"] for room in room_results),
        "material_heating_w": sum(room["material_heating_w"] for room in room_results),
        "internal_gains_w": sum(room["internal_gains_w"] for room in room_results),
        "total_heat_w": sum(room["total_heat_w"] for room in room_results),
    }
    summary["total_heat_kw"] = summary["total_heat_w"] / 1000.0

    all_warnings = list(warnings or [])
    for room in room_results:
        if room["total_heat_w"] < 0:
            all_warnings.append("Помещение {}: итоговая нагрузка отрицательна; проверьте теплопоступления и режим".format(room["id"]))

    return {
        "schema_version": "1.0",
        "project": data["project"],
        "method": {
            "document_id": "SP60-2020",
            "name": "Расчётная тепловая нагрузка помещений по приложению А СП 60.13330.2020",
            "formula_A1": "Q = Qтр + Qвент + Qинф + Qмат − Qбыт",
            "formula_A2": "Qтр,i = Ai × (1/Rпр,i) × (tв − tсмеж) × n",
            "formula_R_layer": "Rслоя = δ/λ",
            "formula_R_conditional": "Rусл = 1/αв + ΣRслоя + 1/αн",
            "formula_R_reduced": "Rпр = r × Rусл",
            "formula_ventilation": "Qвент = 0,28 × L × ρ × c × (tв − tприт)",
            "formula_infiltration": "Qинф = 0,28 × G × c × (tв − tн)",
            "formula_density": "ρ = 353/(273 + tприт)",
        },
        "summary": summary,
        "by_category": aggregate("category"),
        "by_section": aggregate("section"),
        "by_floor": aggregate("floor"),
        "rooms": room_results,
        "constructions": construction_results,
        "enclosures": enclosure_results,
        "openings": opening_results,
        "warnings": all_warnings,
        "verification": {"status": "not_run", "message": "Пересчёт формул внешним приложением не выполнялся"},
    }
