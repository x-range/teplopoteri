import json
import uuid
from pathlib import Path

import xlsxwriter
from openpyxl import load_workbook

from .calculator import source_text
from .custom_workbook import append_standard_sheets
from .paths import ROOT, TEMPLATES_DIR
from .workbook_map import WorkbookMapBuilder, remap_standard_sheets, write_workbook_map


class WorkbookBuilder:
    def __init__(self, data, result, normatives, output_path, dxf_report=None):
        self.data = data
        self.result = result
        self.normatives = normatives
        self.output_path = Path(output_path)
        self.dxf_report = dxf_report
        self.workbook = xlsxwriter.Workbook(str(output_path))
        self.workbook.set_properties({
            "title": "Расчёт тепловых потерь — {}".format(data["project"]["name"]),
            "subject": "Расчётная нагрузка по приложению А СП 60.13330.2020",
            "author": "teplopoteri skill",
            "comments": "Формулы Excel; контрольные значения рассчитаны Python",
        })
        self.workbook.set_calc_mode("auto")
        with (TEMPLATES_DIR / "workbook_theme.json").open(encoding="utf-8") as handle:
            self.theme = json.load(handle)
        self.formats = self._make_formats()
        self.map = WorkbookMapBuilder(result)
        self.workbook_map = None
        self.sheets = {}
        for name in ("Сводка", "Помещения", "Ограждения", "Проёмы", "Конструкции", "Слои", "Расчёт", "Агрегаты", "Материалы", "Справочники", "Нормативы", "Допущения", "Контроль"):
            self.sheets[name] = self.workbook.add_worksheet(name)
        if dxf_report is not None:
            self.sheets["Импорт DXF"] = self.workbook.add_worksheet("Импорт DXF")
        self.rows = {}

    def _make_formats(self):
        c = self.theme["colors"]
        font = self.theme["font"]
        base = {"font_name": font, "font_size": 10, "font_color": c["text"], "valign": "vcenter"}
        return {
            "title": self.workbook.add_format(dict(base, font_size=20, bold=True, font_color=c["navy"])),
            "subtitle": self.workbook.add_format(dict(base, font_size=10, font_color=c["muted"], italic=True)),
            "section": self.workbook.add_format(dict(base, font_size=12, bold=True, font_color=c["white"], bg_color=c["blue"], align="left")),
            "header": self.workbook.add_format(dict(base, bold=True, font_color=c["white"], bg_color=c["navy"], border=1, border_color=c["white"], text_wrap=True, align="center")),
            "text": self.workbook.add_format(dict(base, border=1, border_color="#D8E0E6", text_wrap=True)),
            "integer": self.workbook.add_format(dict(base, border=1, border_color="#D8E0E6", num_format="0", align="center")),
            "number": self.workbook.add_format(dict(base, border=1, border_color="#D8E0E6", num_format="0.000")),
            "area": self.workbook.add_format(dict(base, border=1, border_color="#D8E0E6", num_format="0.00")),
            "power": self.workbook.add_format(dict(base, border=1, border_color="#D8E0E6", num_format="#,##0.0")),
            "input": self.workbook.add_format(dict(base, border=1, border_color="#D8C989", bg_color=c["input"], num_format="0.000", locked=False)),
            "input_text": self.workbook.add_format(dict(base, border=1, border_color="#D8C989", bg_color=c["input"], text_wrap=True, locked=False)),
            "formula": self.workbook.add_format(dict(base, border=1, border_color="#BCD4DF", bg_color=c["light_blue"], num_format="0.000")),
            "formula_power": self.workbook.add_format(dict(base, border=1, border_color="#BCD4DF", bg_color=c["light_blue"], num_format="#,##0.0")),
            "norm": self.workbook.add_format(dict(base, border=1, border_color="#D8E0E6", bg_color=c["normative"], num_format="0.000")),
            "source": self.workbook.add_format(dict(base, border=1, border_color="#D8E0E6", font_size=9, font_color=c["muted"], text_wrap=True)),
            "total": self.workbook.add_format(dict(base, bold=True, border=1, border_color=c["teal"], bg_color=c["light_teal"], num_format="#,##0.0")),
            "total_kw": self.workbook.add_format(dict(base, bold=True, border=1, border_color=c["teal"], bg_color=c["light_teal"], num_format="#,##0.000")),
            "total_text": self.workbook.add_format(dict(base, bold=True, border=1, border_color=c["teal"], bg_color=c["light_teal"])),
            "warning": self.workbook.add_format(dict(base, border=1, border_color="#E4BD82", bg_color=c["warning"], text_wrap=True)),
            "error": self.workbook.add_format(dict(base, border=1, border_color="#DFA3A0", bg_color=c["error"], text_wrap=True)),
            "link": self.workbook.add_format(dict(base, font_color=c["blue"], underline=True, text_wrap=True)),
            "note": self.workbook.add_format(dict(base, font_color=c["muted"], italic=True, text_wrap=True)),
        }

    def _title(self, name, title, subtitle, last_col):
        sheet = self.sheets[name]
        sheet.hide_gridlines(2)
        sheet.set_zoom(90)
        sheet.set_landscape()
        sheet.set_paper(9)
        sheet.fit_to_pages(1, 0)
        sheet.set_margins(0.3, 0.3, 0.5, 0.5)
        sheet.set_header("&LРасчёт теплопотерь&R" + self.data["project"]["name"])
        sheet.set_footer("&Lteplopoteri&CСтраница &P из &N&R" + name)
        sheet.merge_range(0, 0, 0, last_col, title, self.formats["title"])
        sheet.merge_range(1, 0, 1, last_col, subtitle, self.formats["subtitle"])
        sheet.set_row(0, 30)
        sheet.set_row(1, 26)

    def _headers(self, name, headers, widths=None):
        sheet = self.sheets[name]
        for column, header in enumerate(headers):
            sheet.write(3, column, header, self.formats["header"])
            if widths:
                sheet.set_column(column, column, widths[column])
        sheet.set_row(3, 34)
        sheet.freeze_panes(4, 1)
        return 4

    def _filter(self, name, last_row, last_col):
        if last_row >= 4:
            self.sheets[name].autofilter(3, 0, last_row, last_col)
            self.sheets[name].print_area(0, 0, last_row, last_col)
            self.sheets[name].repeat_rows(0, 3)

    def _formula(self, sheet_name, row, col, formula, value, fmt="formula", result_pointer=None):
        if result_pointer is None:
            raise ValueError("Для формулы {}!{} не задан result_pointer".format(sheet_name, (row + 1, col + 1)))
        self.map.register_formula(result_pointer, sheet_name, row, col, formula)
        self.sheets[sheet_name].write_formula(row, col, formula, self.formats[fmt], value)

    @staticmethod
    def _value_type(value):
        if isinstance(value, bool):
            return "string"
        if isinstance(value, int):
            return "integer"
        if isinstance(value, float):
            return "number"
        return "string"

    def _map_input(self, pointer, sheet_name, row, col, value, entity_id=None):
        self.map.register_input(pointer, sheet_name, row, col, self._value_type(value), entity_id)

    def _register_map_inputs(self):
        self._map_input("/project/outdoor_temp_c", "Сводка", 5, 1, self.data["project"]["outdoor_temp_c"])
        start, _ = self.rows["materials"]
        for index, item in enumerate(self.data["materials"]):
            row = start + index
            for col, key in ((0, "id"), (1, "name"), (2, "lambda_w_mk"), (3, "operating_conditions")):
                if key in item:
                    self._map_input("/materials/{}/{}".format(index, key), "Материалы", row, col, item[key], item["id"])
        start, _ = self.rows["layers"]
        row = start
        for construction_index, construction in enumerate(self.data["constructions"]):
            for layer_index, layer in enumerate(construction.get("layers", [])):
                for col, key in ((3, "material_id"), (4, "thickness_m")):
                    self._map_input("/constructions/{}/layers/{}/{}".format(construction_index, layer_index, key), "Слои", row, col, layer[key], construction["id"])
                row += 1
        start, _ = self.rows["constructions"]
        for index, item in enumerate(self.data["constructions"]):
            key = "thermal_uniformity" if item["mode"] == "layered" else "r_reduced"
            col = 5 if item["mode"] == "layered" else 8
            self._map_input("/constructions/{}/{}".format(index, key), "Конструкции", start + index, col, item[key], item["id"])
        start, _ = self.rows["rooms"]
        room_columns = ((0, "id"), (1, "name"), (2, "category"), (3, "section"), (4, "floor"), (5, "area_m2"), (6, "height_m"), (8, "indoor_temp_c"))
        nested_room_columns = ((10, "ventilation", "volume_flow_m3_h"), (11, "ventilation", "supply_temp_c"), (14, "infiltration", "mass_flow_kg_h"), (16, "material_heating", "value_w"), (17, "internal_gains", "value_w"))
        for index, item in enumerate(self.data["rooms"]):
            row = start + index
            for col, key in room_columns:
                self._map_input("/rooms/{}/{}".format(index, key), "Помещения", row, col, item[key], item["id"])
            for col, group, key in nested_room_columns:
                self._map_input("/rooms/{}/{}/{}".format(index, group, key), "Помещения", row, col, item[group][key], item["id"])
        start, _ = self.rows["enclosures"]
        enclosure_columns = ((0, "id"), (1, "room_id"), (2, "name"), (3, "construction_id"), (4, "adjacency"), (5, "length_m"), (6, "height_m"), (7, "area_m2"), (13, "adjacent_temp_c"), (14, "n"), (18, "geometry_profile"), (19, "measurement_basis"))
        for index, item in enumerate(self.data["enclosures"]):
            row = start + index
            for col, key in enclosure_columns:
                if key in item:
                    self._map_input("/enclosures/{}/{}".format(index, key), "Ограждения", row, col, item[key], item["id"])
        start, _ = self.rows["openings"]
        opening_columns = ((0, "id"), (1, "enclosure_id"), (3, "name"), (4, "construction_id"), (5, "width_m"), (6, "height_m"), (7, "count"), (16, "geometry_profile"), (17, "measurement_basis"))
        for index, item in enumerate(self.data["openings"]):
            row = start + index
            for col, key in opening_columns:
                if key in item:
                    self._map_input("/openings/{}/{}".format(index, key), "Проёмы", row, col, item[key], item["id"])

    def _summary(self):
        sheet = self.sheets["Сводка"]
        self._title("Сводка", "Тепловые потери здания", "Расчётная нагрузка по помещениям • СП 60.13330.2020, приложение А", 10)
        sheet.set_column("A:A", 30)
        sheet.set_column("B:B", 32)
        sheet.set_column("C:C", 3)
        sheet.set_column("D:D", 36)
        sheet.set_column("E:E", 18)
        sheet.set_column("F:K", 15)
        project = self.data["project"]
        sheet.write("A4", "Объект", self.formats["section"])
        sheet.write("B4", project["name"], self.formats["text"])
        sheet.write("A5", "Адрес / примечание", self.formats["text"])
        sheet.write("B5", project.get("address", ""), self.formats["text"])
        sheet.write("A6", "Расчётная t наружного воздуха, °C", self.formats["text"])
        sheet.write_number("B6", project["outdoor_temp_c"], self.formats["input"])
        sheet.write("D4", "Статус расчёта", self.formats["section"])
        sheet.write("E4", "Расчёт выполнен; см. лист «Контроль»", self.formats["total_text"])
        sheet.write("D5", "Источник наружной температуры", self.formats["text"])
        sheet.merge_range("E5:K5", source_text(project["outdoor_temp_source"]), self.formats["source"])
        sheet.merge_range("A8:K8", "Сводная тепловая нагрузка", self.formats["section"])
        summary = self.result["summary"]
        rows = (
            ("Трансмиссионные потери, Вт", "transmission_heat_w"),
            ("Вентиляция, Вт", "ventilation_heat_w"),
            ("Инфильтрация, Вт", "infiltration_heat_w"),
            ("Нагрев вносимых материалов, Вт", "material_heating_w"),
            ("Бытовые теплопоступления, вычитаются, Вт", "internal_gains_w"),
            ("Итоговая нагрузка, Вт", "total_heat_w"),
            ("Итоговая нагрузка, кВт", "total_heat_kw"),
        )
        calc_start = 5
        calc_end = calc_start + len(self.result["rooms"]) - 1
        for index, (label, key) in enumerate(rows, 9):
            sheet.write(index, 0, label, self.formats["total_text"] if key == "total_heat_kw" else self.formats["text"])
            column = {"transmission_heat_w": "F", "ventilation_heat_w": "G", "infiltration_heat_w": "H", "material_heating_w": "I", "internal_gains_w": "J", "total_heat_w": "K"}.get(key)
            if key == "total_heat_kw":
                formula = "=B{}/1000".format(index)
            else:
                formula = "=SUM('Расчёт'!{}{}:{}{})".format(column, calc_start, column, calc_end)
            self._formula("Сводка", index, 1, formula, summary[key], "total_kw" if key == "total_heat_kw" else "formula_power", "/summary/{}".format(key))
        sheet.merge_range("D9:K9", "Нагрузки по функциональным группам", self.formats["section"])
        group_headers = ("Группа", "Помещений", "Площадь, м²", "Трансмиссия, Вт", "Вентиляция, Вт", "Инфильтрация, Вт", "Итого, Вт")
        for col, header in enumerate(group_headers, 3):
            sheet.write(10, col, header, self.formats["header"])
        category_col = "C"
        for offset, group in enumerate(self.result["by_category"], 11):
            calc_row = offset + 1
            sheet.write(offset, 3, group["name"], self.formats["text"])
            source_group = next(room["category"] for room in self.result["rooms"] if room["category_name"] == group["name"])
            formulas = (
                "=COUNTIF('Расчёт'!${}${}:${}${},\"{}\")".format(category_col, calc_start, category_col, calc_end, source_group),
                "=SUMIF('Расчёт'!${}${}:${}${},\"{}\",'Помещения'!$F${}:$F${})".format(category_col, calc_start, category_col, calc_end, source_group, calc_start, calc_end),
                "=SUMIF('Расчёт'!${}${}:${}${},\"{}\",'Расчёт'!$F${}:$F${})".format(category_col, calc_start, category_col, calc_end, source_group, calc_start, calc_end),
                "=SUMIF('Расчёт'!${}${}:${}${},\"{}\",'Расчёт'!$G${}:$G${})".format(category_col, calc_start, category_col, calc_end, source_group, calc_start, calc_end),
                "=SUMIF('Расчёт'!${}${}:${}${},\"{}\",'Расчёт'!$H${}:$H${})".format(category_col, calc_start, category_col, calc_end, source_group, calc_start, calc_end),
                "=SUMIF('Расчёт'!${}${}:${}${},\"{}\",'Расчёт'!$K${}:$K${})".format(category_col, calc_start, category_col, calc_end, source_group, calc_start, calc_end),
            )
            value_keys = ("room_count", "area_m2", "transmission_heat_w", "ventilation_heat_w", "infiltration_heat_w", "total_heat_w")
            values = tuple(group[key] for key in value_keys)
            for col, formula, value, key in zip(range(4, 10), formulas, values, value_keys):
                pointer = "/by_category/{}/{}".format(offset - 11, key)
                self._formula("Сводка", offset, col, formula, value, "formula_power", pointer)
        note_row = max(18, 13 + len(self.result["by_category"]))
        sheet.merge_range(note_row, 0, note_row + 2, 10, "Жёлтые ячейки — исходные данные. Голубые — формулы Excel. Серые — нормативные справочники. Все допущения и источники приведены на отдельных листах. Изменение исходных данных в Excel требует новой сверки с Python перед использованием отчёта.", self.formats["note"])
        sheet.freeze_panes(3, 0)
        sheet.print_area(0, 0, note_row + 2, 10)

    def _materials(self):
        headers = ("ID материала", "Наименование", "λ, Вт/(м·°C)", "Условия", "Источник")
        start = self._headers("Материалы", headers, (22, 34, 18, 14, 64))
        self._title("Материалы", "Материалы", "Теплопроводность вводится с источником; значения не подбираются LLM", 4)
        for row, item in enumerate(self.data["materials"], start):
            self.sheets["Материалы"].write(row, 0, item["id"], self.formats["input_text"])
            self.sheets["Материалы"].write(row, 1, item["name"], self.formats["input_text"])
            self.sheets["Материалы"].write_number(row, 2, item["lambda_w_mk"], self.formats["input"])
            self.sheets["Материалы"].write(row, 3, item.get("operating_conditions", "not_applicable"), self.formats["input_text"])
            self.sheets["Материалы"].write(row, 4, source_text(item["source"]), self.formats["source"])
        self.rows["materials"] = (start, start + len(self.data["materials"]) - 1)
        self._filter("Материалы", self.rows["materials"][1], 4)

    def _normatives(self):
        sheet = self.sheets["Справочники"]
        self._title("Справочники", "Нормативные справочники", "Значения загружены из JSON с контрольными суммами", 9)
        sheet.set_column("A:A", 30)
        sheet.set_column("B:B", 54)
        sheet.set_column("C:C", 18)
        sheet.set_column("D:D", 24)
        sheet.set_column("E:E", 3)
        sheet.set_column("F:F", 28)
        sheet.set_column("G:G", 50)
        sheet.set_column("H:H", 18)
        sheet.set_column("I:I", 28)
        for col, value in enumerate(("ID", "Внутренняя поверхность", "αв", "Таблица")):
            sheet.write(3, col, value, self.formats["header"])
        for col, value in enumerate(("ID", "Наружная поверхность", "αн", "Таблица"), 5):
            sheet.write(3, col, value, self.formats["header"])
        for row, item in enumerate(self.normatives["surface"]["internal"], 4):
            for col, key in enumerate(("id", "name", "alpha_w_m2k", "table")):
                if key == "alpha_w_m2k":
                    sheet.write_number(row, col, item[key], self.formats["norm"])
                else:
                    sheet.write(row, col, item[key], self.formats["norm"])
        for row, item in enumerate(self.normatives["surface"]["external"], 4):
            for col, key in enumerate(("id", "name", "alpha_w_m2k", "table"), 5):
                if key == "alpha_w_m2k":
                    sheet.write_number(row, col, item[key], self.formats["norm"])
                else:
                    sheet.write(row, col, item[key], self.formats["norm"])
        air_row = max(6 + len(self.normatives["surface"]["internal"]), 9)
        sheet.merge_range(air_row, 0, air_row, 3, "Свойства воздуха — СП 60.13330.2020, приложение А", self.formats["section"])
        air = self.normatives["air"]
        for offset, (label, key) in enumerate((("c, кДж/(кг·°C)", "specific_heat_kj_kgk"), ("Переводной коэффициент", "hour_conversion_w"), ("Числитель формулы плотности", "density_numerator"), ("Смещение температуры", "density_temperature_offset_c")), 1):
            sheet.write(air_row + offset, 0, label, self.formats["text"])
            sheet.write_number(air_row + offset, 1, air[key], self.formats["norm"])
        self.rows["internal"] = (4, 3 + len(self.normatives["surface"]["internal"]))
        self.rows["external"] = (4, 3 + len(self.normatives["surface"]["external"]))
        sheet.print_area(0, 0, air_row + 4, 8)

    def _layers(self):
        headers = ("ID конструкции", "Конструкция", "Слой", "ID материала", "δ, м", "λ, Вт/(м·°C)", "R слоя", "Источник λ")
        start = self._headers("Слои", headers, (20, 32, 9, 22, 12, 18, 14, 64))
        self._title("Слои", "Слои конструкций", "R слоя = δ / λ — формулы Excel", 7)
        material_first, material_last = self.rows["materials"]
        material_range = "'Материалы'!$A${}:$E${}".format(material_first + 1, material_last + 1)
        layer_rows = []
        for construction_index, construction in enumerate(self.result["constructions"]):
            for layer_index, layer in enumerate(construction["layers"]):
                layer_rows.append((construction_index, layer_index, construction, layer))
        for row, (construction_index, layer_index, construction, layer) in enumerate(layer_rows, start):
            sheet = self.sheets["Слои"]
            sheet.write(row, 0, construction["id"], self.formats["text"])
            sheet.write(row, 1, construction["name"], self.formats["text"])
            sheet.write_number(row, 2, layer["number"], self.formats["integer"])
            sheet.write(row, 3, layer["material_id"], self.formats["input_text"])
            sheet.write_number(row, 4, layer["thickness_m"], self.formats["input"])
            formula = "=IFERROR(VLOOKUP(D{},{},3,FALSE),\"НЕТ ДАННЫХ\")".format(row + 1, material_range)
            self._formula("Слои", row, 5, formula, layer["lambda_w_mk"], result_pointer="/constructions/{}/layers/{}/lambda_w_mk".format(construction_index, layer_index))
            formula = "=IFERROR(E{}/F{},\"НЕТ ДАННЫХ\")".format(row + 1, row + 1)
            self._formula("Слои", row, 6, formula, layer["resistance"], result_pointer="/constructions/{}/layers/{}/resistance".format(construction_index, layer_index))
            sheet.write(row, 7, layer["source"], self.formats["source"])
        self.rows["layers"] = (start, start + len(layer_rows) - 1)
        self._filter("Слои", self.rows["layers"][1], 7)

    def _constructions(self):
        headers = ("ID", "Наименование", "Режим", "αв", "αн", "r", "ΣR слоёв", "R усл.", "R пр.", "U", "Источник r / Rпр")
        start = self._headers("Конструкции", headers, (20, 32, 13, 11, 11, 11, 14, 14, 14, 14, 62))
        self._title("Конструкции", "Конструкции ограждений", "Многослойные конструкции и готовое приведённое сопротивление", 10)
        layer_first, layer_last = self.rows["layers"]
        int_first, int_last = self.rows["internal"]
        ext_first, ext_last = self.rows["external"]
        int_range = "'Справочники'!$A${}:$D${}".format(int_first + 1, int_last + 1)
        ext_range = "'Справочники'!$F${}:$I${}".format(ext_first + 1, ext_last + 1)
        for row, item in enumerate(self.result["constructions"], start):
            source = self.data["constructions"][row - start]
            pointer = "/constructions/{}".format(row - start)
            sheet = self.sheets["Конструкции"]
            sheet.write(row, 0, item["id"], self.formats["text"])
            sheet.write(row, 1, item["name"], self.formats["text"])
            sheet.write(row, 2, item["mode"], self.formats["text"])
            if item["mode"] == "layered":
                self._formula("Конструкции", row, 3, "=VLOOKUP(\"{}\",{},3,FALSE)".format(source["alpha_internal_id"], int_range), item["alpha_internal"], "norm", pointer + "/alpha_internal")
                self._formula("Конструкции", row, 4, "=VLOOKUP(\"{}\",{},3,FALSE)".format(source["alpha_external_id"], ext_range), item["alpha_external"], "norm", pointer + "/alpha_external")
                sheet.write_number(row, 5, item["thermal_uniformity"], self.formats["input"])
                if layer_last >= layer_first:
                    formula = "=SUMIFS('Слои'!$G${}:$G${},'Слои'!$A${}:$A${},A{})".format(layer_first + 1, layer_last + 1, layer_first + 1, layer_last + 1, row + 1)
                else:
                    formula = "=0"
                self._formula("Конструкции", row, 6, formula, item["r_layers"], result_pointer=pointer + "/r_layers")
                self._formula("Конструкции", row, 7, "=1/D{0}+G{0}+1/E{0}".format(row + 1), item["r_conditional"], result_pointer=pointer + "/r_conditional")
                self._formula("Конструкции", row, 8, "=F{0}*H{0}".format(row + 1), item["r_reduced"], result_pointer=pointer + "/r_reduced")
            else:
                for col in (3, 4, 5, 6, 7):
                    sheet.write_blank(row, col, None, self.formats["text"])
                sheet.write_number(row, 8, item["r_reduced"], self.formats["input"])
            self._formula("Конструкции", row, 9, "=1/I{}".format(row + 1), item["u"], result_pointer=pointer + "/u")
            sheet.write(row, 10, item["source"], self.formats["source"])
        self.rows["constructions"] = (start, start + len(self.result["constructions"]) - 1)
        self._filter("Конструкции", self.rows["constructions"][1], 10)

    def _rooms(self):
        headers = ("ID", "Наименование", "Категория", "Секция", "Этаж", "Площадь, м²", "Высота, м", "Объём, м³", "t внутр., °C", "Источник t", "L вент., м³/ч", "t прит., °C", "ρ, кг/м³", "Q вент., Вт", "G инф., кг/ч", "Q инф., Вт", "Q мат., Вт", "Q быт., Вт", "Источники воздуха и нагрузок")
        start = self._headers("Помещения", headers, (13, 30, 20, 13, 10, 15, 13, 15, 14, 45, 17, 14, 14, 16, 16, 16, 14, 14, 70))
        self._title("Помещения", "Помещения и воздух", "Расчётные режимы жилых, коммерческих, парковочных и прочих помещений", 18)
        outdoor = self.data["project"]["outdoor_temp_c"]
        air = self.normatives["air"]
        for row, (source, item) in enumerate(zip(self.data["rooms"], self.result["rooms"]), start):
            pointer = "/rooms/{}".format(row - start)
            sheet = self.sheets["Помещения"]
            values = (item["id"], item["name"], item["category"], item["section"], item["floor"])
            for col, value in enumerate(values):
                sheet.write(row, col, value, self.formats["input_text"])
            sheet.write_number(row, 5, item["area_m2"], self.formats["input"])
            sheet.write_number(row, 6, item["height_m"], self.formats["input"])
            self._formula("Помещения", row, 7, "=F{0}*G{0}".format(row + 1), item["volume_m3"], result_pointer=pointer + "/volume_m3")
            sheet.write_number(row, 8, item["indoor_temp_c"], self.formats["input"])
            sheet.write(row, 9, item["sources"]["indoor_temp"], self.formats["source"])
            sheet.write_number(row, 10, item["ventilation_flow_m3_h"], self.formats["input"])
            sheet.write_number(row, 11, item["supply_temp_c"], self.formats["input"])
            self._formula("Помещения", row, 12, "={}/({}+L{})".format(air["density_numerator"], air["density_temperature_offset_c"], row + 1), item["air_density_kg_m3"], result_pointer=pointer + "/air_density_kg_m3")
            self._formula("Помещения", row, 13, "={factor}*K{row}*M{row}*{cp}*(I{row}-L{row})".format(factor=air["hour_conversion_w"], row=row + 1, cp=air["specific_heat_kj_kgk"]), item["ventilation_heat_w"], "formula_power", pointer + "/ventilation_heat_w")
            sheet.write_number(row, 14, item["infiltration_mass_kg_h"], self.formats["input"])
            self._formula("Помещения", row, 15, "={factor}*O{row}*{cp}*(I{row}-{outdoor})".format(factor=air["hour_conversion_w"], row=row + 1, cp=air["specific_heat_kj_kgk"], outdoor=outdoor), item["infiltration_heat_w"], "formula_power", pointer + "/infiltration_heat_w")
            sheet.write_number(row, 16, item["material_heating_w"], self.formats["input"])
            sheet.write_number(row, 17, item["internal_gains_w"], self.formats["input"])
            sources = "\n".join((item["sources"]["ventilation"], item["sources"]["infiltration"], item["sources"]["material_heating"], item["sources"]["internal_gains"]))
            sheet.write(row, 18, sources, self.formats["source"])
        self.rows["rooms"] = (start, start + len(self.result["rooms"]) - 1)
        self._filter("Помещения", self.rows["rooms"][1], 18)

    def _enclosures(self):
        headers = ("ID", "ID помещения", "Наименование", "ID конструкции", "Среда", "Длина, м", "Высота, м", "Площадь ввод, м²", "Площадь брутто, м²", "Проёмы, м²", "Площадь нетто, м²", "R пр.", "U", "t смеж., °C", "n", "Δt, °C", "Q, Вт", "Источник n / геометрии", "Профиль обмера", "База измерения", "Ссылки на размеры")
        start = self._headers("Ограждения", headers, (13, 14, 30, 20, 14, 12, 12, 17, 18, 14, 18, 13, 13, 14, 10, 13, 16, 58, 24, 38, 42))
        self._title("Ограждения", "Ограждения", "Площадь нетто = площадь брутто − проёмы; размеры 0,01 м; площади 0,01 м²", 20)
        cons_first, cons_last = self.rows["constructions"]
        cons_range = "'Конструкции'!$A${}:$K${}".format(cons_first + 1, cons_last + 1)
        room_first, room_last = self.rows["rooms"]
        room_range = "'Помещения'!$A${}:$S${}".format(room_first + 1, room_last + 1)
        openings_count = len(self.result["openings"])
        for row, (source, item) in enumerate(zip(self.data["enclosures"], self.result["enclosures"]), start):
            pointer = "/enclosures/{}".format(row - start)
            sheet = self.sheets["Ограждения"]
            for col, value in enumerate((item["id"], item["room_id"], item["name"], item["construction_id"], item["adjacency"])):
                sheet.write(row, col, value, self.formats["input_text"])
            if "length_m" in source:
                sheet.write_number(row, 5, source["length_m"], self.formats["input"])
                sheet.write_number(row, 6, source["height_m"], self.formats["input"])
            else:
                sheet.write_blank(row, 5, None, self.formats["input"])
                sheet.write_blank(row, 6, None, self.formats["input"])
            if "area_m2" in source:
                sheet.write_number(row, 7, source["area_m2"], self.formats["input"])
            else:
                sheet.write_blank(row, 7, None, self.formats["input"])
            self._formula("Ограждения", row, 8, "=ROUND(IF(H{0}<>\"\",H{0},ROUND(F{0},2)*ROUND(G{0},2)),2)".format(row + 1), item["gross_area_m2"], "area", pointer + "/gross_area_m2")
            if openings_count:
                formula = "=ROUND(SUMIFS('Проёмы'!$I$5:$I${},'Проёмы'!$B$5:$B${},A{}),2)".format(4 + openings_count, 4 + openings_count, row + 1)
            else:
                formula = "=0"
            self._formula("Ограждения", row, 9, formula, item["openings_area_m2"], "formula", pointer + "/openings_area_m2")
            self._formula("Ограждения", row, 10, "=ROUND(I{0}-J{0},2)".format(row + 1), item["net_area_m2"], "area", pointer + "/net_area_m2")
            self._formula("Ограждения", row, 11, "=VLOOKUP(D{0},{1},9,FALSE)".format(row + 1, cons_range), item["r_reduced"], result_pointer=pointer + "/r_reduced")
            self._formula("Ограждения", row, 12, "=1/L{}".format(row + 1), item["u"], result_pointer=pointer + "/u")
            if source["adjacency"] == "outdoor":
                self._formula("Ограждения", row, 13, "='Сводка'!$B$6", item["adjacent_temp_c"], "formula", pointer + "/adjacent_temp_c")
            else:
                sheet.write_number(row, 13, item["adjacent_temp_c"], self.formats["input"])
            sheet.write_number(row, 14, item["n"], self.formats["input"])
            self._formula("Ограждения", row, 15, "=(VLOOKUP(B{0},{1},9,FALSE)-N{0})*O{0}".format(row + 1, room_range), item["delta_t"], result_pointer=pointer + "/delta_t")
            formula = "=IF(AND(E{0}=\"heated\",ABS(VLOOKUP(B{0},{1},9,FALSE)-N{0})<=4),0,K{0}*M{0}*P{0})".format(row + 1, room_range)
            self._formula("Ограждения", row, 16, formula, item["heat_loss_w"], "formula_power", pointer + "/heat_loss_w")
            geometry = source_text(source["geometry_source"]) if "geometry_source" in source else "Не указан"
            sheet.write(row, 17, source_text(source["n_source"]) + "\n" + geometry, self.formats["source"])
            sheet.write(row, 18, item["geometry_profile"], self.formats["input_text"])
            sheet.write(row, 19, item["measurement_basis"], self.formats["input_text"])
            references = "; ".join("{}:{}".format(ref["dimension_id"], ref["role"]) for ref in source.get("geometry_refs", []))
            sheet.write(row, 20, references, self.formats["source"])
        self.rows["enclosures"] = (start, start + len(self.result["enclosures"]) - 1)
        self._filter("Ограждения", self.rows["enclosures"][1], 20)

    def _openings(self):
        headers = ("ID", "ID ограждения", "ID помещения", "Наименование", "ID конструкции", "Ширина, м", "Высота, м", "Количество", "Площадь, м²", "R пр.", "U", "t смеж., °C", "n", "Δt, °C", "Q, Вт", "Источник геометрии", "Профиль обмера", "База измерения", "Ссылки на размеры")
        start = self._headers("Проёмы", headers, (13, 16, 14, 28, 20, 13, 13, 13, 15, 13, 13, 14, 10, 13, 16, 54, 24, 38, 42))
        self._title("Проёмы", "Окна, двери и витражи", "Размеры по наименьшему строительному проёму; теплопотери рассчитываются отдельно", 18)
        cons_first, cons_last = self.rows["constructions"]
        cons_range = "'Конструкции'!$A${}:$K${}".format(cons_first + 1, cons_last + 1)
        enc_first, enc_last = self.rows["enclosures"]
        enc_range = "'Ограждения'!$A${}:$R${}".format(enc_first + 1, enc_last + 1)
        room_first, room_last = self.rows["rooms"]
        room_range = "'Помещения'!$A${}:$S${}".format(room_first + 1, room_last + 1)
        for row, (source, item) in enumerate(zip(self.data["openings"], self.result["openings"]), start):
            pointer = "/openings/{}".format(row - start)
            sheet = self.sheets["Проёмы"]
            sheet.write(row, 0, item["id"], self.formats["input_text"])
            sheet.write(row, 1, item["enclosure_id"], self.formats["input_text"])
            self._formula("Проёмы", row, 2, "=VLOOKUP(B{0},{1},2,FALSE)".format(row + 1, enc_range), item["room_id"], "formula", pointer + "/room_id")
            sheet.write(row, 3, item["name"], self.formats["input_text"])
            sheet.write(row, 4, item["construction_id"], self.formats["input_text"])
            sheet.write_number(row, 5, item["width_m"], self.formats["input"])
            sheet.write_number(row, 6, item["height_m"], self.formats["input"])
            sheet.write_number(row, 7, item["count"], self.formats["integer"])
            self._formula("Проёмы", row, 8, "=ROUND(ROUND(F{0},2)*ROUND(G{0},2)*H{0},2)".format(row + 1), item["area_m2"], "area", pointer + "/area_m2")
            self._formula("Проёмы", row, 9, "=VLOOKUP(E{0},{1},9,FALSE)".format(row + 1, cons_range), item["r_reduced"], result_pointer=pointer + "/r_reduced")
            self._formula("Проёмы", row, 10, "=1/J{}".format(row + 1), item["u"], result_pointer=pointer + "/u")
            self._formula("Проёмы", row, 11, "=VLOOKUP(B{0},{1},14,FALSE)".format(row + 1, enc_range), item["adjacent_temp_c"], result_pointer=pointer + "/adjacent_temp_c")
            self._formula("Проёмы", row, 12, "=VLOOKUP(B{0},{1},15,FALSE)".format(row + 1, enc_range), item["n"], result_pointer=pointer + "/n")
            self._formula("Проёмы", row, 13, "=(VLOOKUP(C{0},{1},9,FALSE)-L{0})*M{0}".format(row + 1, room_range), item["delta_t"], result_pointer=pointer + "/delta_t")
            formula = "=IF(AND(VLOOKUP(B{0},{1},5,FALSE)=\"heated\",ABS(VLOOKUP(C{0},{2},9,FALSE)-L{0})<=4),0,I{0}*K{0}*N{0})".format(row + 1, enc_range, room_range)
            self._formula("Проёмы", row, 14, formula, item["heat_loss_w"], "formula_power", pointer + "/heat_loss_w")
            sheet.write(row, 15, source_text(source["geometry_source"]) if "geometry_source" in source else "Не указан", self.formats["source"])
            sheet.write(row, 16, item["geometry_profile"], self.formats["input_text"])
            sheet.write(row, 17, item["measurement_basis"], self.formats["input_text"])
            references = "; ".join("{}:{}".format(ref["dimension_id"], ref["role"]) for ref in source.get("geometry_refs", []))
            sheet.write(row, 18, references, self.formats["source"])
        self.rows["openings"] = (start, start + len(self.result["openings"]) - 1)
        self._filter("Проёмы", self.rows["openings"][1], 18)

    def _calculation(self):
        headers = ("ID", "Помещение", "Категория", "Секция", "Этаж", "Q трансм., Вт", "Q вент., Вт", "Q инф., Вт", "Q мат., Вт", "Q быт., Вт", "Q итого, Вт", "Q итого, кВт")
        start = self._headers("Расчёт", headers, (13, 30, 20, 13, 10, 18, 17, 17, 15, 16, 18, 18))
        self._title("Расчёт", "Расчётная ведомость", "Q = Qтр + Qвент + Qинф + Qмат − Qбыт", 11)
        enc_first, enc_last = self.rows["enclosures"]
        op_first, op_last = self.rows["openings"]
        for row, item in enumerate(self.result["rooms"], start):
            pointer = "/rooms/{}".format(row - start)
            sheet = self.sheets["Расчёт"]
            for col, value in enumerate((item["id"], item["name"], item["category"], item["section"], item["floor"])):
                sheet.write(row, col, value, self.formats["text"])
            formula = "=SUMIFS('Ограждения'!$Q${}:$Q${},'Ограждения'!$B${}:$B${},A{})".format(enc_first + 1, enc_last + 1, enc_first + 1, enc_last + 1, row + 1)
            if op_last >= op_first:
                formula += "+SUMIFS('Проёмы'!$O${}:$O${},'Проёмы'!$C${}:$C${},A{})".format(op_first + 1, op_last + 1, op_first + 1, op_last + 1, row + 1)
            self._formula("Расчёт", row, 5, formula, item["transmission_heat_w"], "formula_power", pointer + "/transmission_heat_w")
            for col, source_col, key in ((6, "N", "ventilation_heat_w"), (7, "P", "infiltration_heat_w"), (8, "Q", "material_heating_w"), (9, "R", "internal_gains_w")):
                self._formula("Расчёт", row, col, "='Помещения'!{}{}".format(source_col, row + 1), item[key], "formula_power", pointer + "/" + key)
            self._formula("Расчёт", row, 10, "=F{0}+G{0}+H{0}+I{0}-J{0}".format(row + 1), item["total_heat_w"], "total", pointer + "/total_heat_w")
            self._formula("Расчёт", row, 11, "=K{}/1000".format(row + 1), item["total_heat_kw"], "total_kw", pointer + "/total_heat_kw")
        total_row = start + len(self.result["rooms"])
        sheet.write(total_row, 0, "ИТОГО", self.formats["total_text"])
        for col, key in ((5, "transmission_heat_w"), (6, "ventilation_heat_w"), (7, "infiltration_heat_w"), (8, "material_heating_w"), (9, "internal_gains_w"), (10, "total_heat_w"), (11, "total_heat_kw")):
            letter = chr(ord("A") + col)
            self._formula("Расчёт", total_row, col, "=SUM({}{}:{}{})".format(letter, start + 1, letter, total_row), self.result["summary"][key], "total", "/summary/{}".format(key))
        self._filter("Расчёт", total_row, 11)

    def _aggregates(self):
        headers = ("Группировка", "Группа", "Помещений", "Площадь, м²", "Q трансм., Вт", "Q вент., Вт", "Q инф., Вт", "Q мат., Вт", "Q быт., Вт", "Q итого, Вт")
        start = self._headers("Агрегаты", headers, (20, 28, 14, 17, 18, 18, 18, 17, 17, 18))
        self._title("Агрегаты", "Нагрузки по секциям и этажам", "SUMIF по расчётной ведомости; итоги согласованы с помещениями", 9)
        calc_first, calc_last = self.rows["rooms"]
        row = start
        for label, result_key, criteria_col in (("Секция", "by_section", "D"), ("Этаж", "by_floor", "E")):
            for group_index, group in enumerate(self.result[result_key]):
                sheet = self.sheets["Агрегаты"]
                sheet.write(row, 0, label, self.formats["text"])
                sheet.write(row, 1, group["name"], self.formats["input_text"])
                criteria = "'Расчёт'!${}${}:${}${}".format(criteria_col, calc_first + 1, criteria_col, calc_last + 1)
                pointer = "/{}/{}".format(result_key, group_index)
                self._formula("Агрегаты", row, 2, "=COUNTIF({},$B{})".format(criteria, row + 1), group["room_count"], "formula", pointer + "/room_count")
                area_range = "'Помещения'!$F${}:$F${}".format(calc_first + 1, calc_last + 1)
                self._formula("Агрегаты", row, 3, "=SUMIF({},$B{}, {})".format(criteria, row + 1, area_range), group["area_m2"], "formula", pointer + "/area_m2")
                for col, source_col, key in ((4, "F", "transmission_heat_w"), (5, "G", "ventilation_heat_w"), (6, "H", "infiltration_heat_w"), (7, "I", "material_heating_w"), (8, "J", "internal_gains_w"), (9, "K", "total_heat_w")):
                    sum_range = "'Расчёт'!${}${}:${}${}".format(source_col, calc_first + 1, source_col, calc_last + 1)
                    self._formula("Агрегаты", row, col, "=SUMIF({},$B{}, {})".format(criteria, row + 1, sum_range), group[key], "formula_power", pointer + "/" + key)
                row += 1
        self.rows["aggregates"] = (start, row - 1)
        self._filter("Агрегаты", row - 1, 9)

    def _documents(self):
        headers = ("ID", "Документ", "Наименование / применение", "Ссылка")
        start = self._headers("Нормативы", headers, (20, 28, 70, 90))
        self._title("Нормативы", "Нормативные документы", "Перед проектным применением проверить действующие редакции и изменения", 3)
        for row, item in enumerate(self.normatives["manifest"]["documents"], start):
            sheet = self.sheets["Нормативы"]
            sheet.write(row, 0, item["id"], self.formats["text"])
            sheet.write(row, 1, item["designation"], self.formats["text"])
            sheet.write(row, 2, item["title"], self.formats["text"])
            if item.get("url"):
                sheet.write_url(row, 3, item["url"], self.formats["link"], item["url"])
            else:
                sheet.write(row, 3, "См. отдельный MD-файл; таблицы не включены", self.formats["source"])
        method_row = start + len(self.normatives["manifest"]["documents"]) + 2
        self.sheets["Нормативы"].merge_range(method_row, 0, method_row, 3, "Использованные формулы", self.formats["section"])
        for offset, (key, formula) in enumerate(self.result["method"].items(), 1):
            if key in ("document_id", "name"):
                continue
            self.sheets["Нормативы"].write(method_row + offset, 0, key, self.formats["text"])
            self.sheets["Нормативы"].merge_range(method_row + offset, 1, method_row + offset, 3, formula, self.formats["text"])
        rules_start = method_row + len(self.result["method"]) + 2
        self.sheets["Нормативы"].merge_range(rules_start, 0, rules_start, 3, "Правила обмера и оформления размеров", self.formats["section"])
        for offset, rule in enumerate(self.normatives["dimensioning_rules"]["rules"], 1):
            row = rules_start + offset
            self.sheets["Нормативы"].write(row, 0, rule["id"], self.formats["text"])
            self.sheets["Нормативы"].write(row, 1, rule["source_document"], self.formats["text"])
            self.sheets["Нормативы"].write(row, 2, rule["source_clause"], self.formats["text"])
            self.sheets["Нормативы"].write(row, 3, rule["message_ru"], self.formats["text"])
        self._filter("Нормативы", rules_start + len(self.normatives["dimensioning_rules"]["rules"]), 3)

    def _assumptions(self):
        headers = ("Путь", "Тип", "Источник / допущение")
        start = self._headers("Допущения", headers, (70, 18, 100))
        self._title("Допущения", "Допущения и происхождение данных", "Каждое допущение должно быть подтверждено пользователем перед проектным применением", 2)
        found = []

        def walk(value, path):
            if isinstance(value, dict):
                if "type" in value and "reference" in value and value.get("type") == "assumption":
                    found.append((path, value["type"], value["reference"]))
                for key, child in value.items():
                    walk(child, "{}.{}".format(path, key) if path else key)
            elif isinstance(value, list):
                for index, child in enumerate(value):
                    walk(child, "{}[{}]".format(path, index))

        walk(self.data, "")
        if not found:
            found.append(("", "info", "Явные допущения в исходных данных отсутствуют"))
        for row, values in enumerate(found, start):
            for col, value in enumerate(values):
                self.sheets["Допущения"].write(row, col, value, self.formats["warning"] if values[1] == "assumption" else self.formats["text"])
        self._filter("Допущения", start + len(found) - 1, 2)

    def _control(self):
        headers = ("Уровень", "Проверка", "Результат")
        start = self._headers("Контроль", headers, (18, 90, 90))
        self._title("Контроль", "Контроль и ограничения", "Отсутствие ошибок не заменяет проверку действующих редакций и исходных данных специалистом", 2)
        rows = []
        for warning in self.result["warnings"]:
            rows.append(("Предупреждение", "Семантическая проверка", warning))
        for item in self.result["enclosures"]:
            rows.append(("Формула", "Ограждение " + item["id"], "Площадь нетто >= 0; Q рассчитано формулой"))
        if "dimension_audit" in self.result:
            audit = self.result["dimension_audit"]
            rows.append(("Проверка", "Аудит размеров", "{}; {}".format(audit["status"], audit["summary"])))
        verification = self.result["verification"]
        rows.append(("Проверка", "Пересчёт Excel / LibreOffice", verification.get("message", verification["status"])))
        rows.append(("Ограничение", "Воздухообмен", "Требуемый расход воздуха не выводится из категории помещения; используется заданное проектное значение"))
        rows.append(("Ограничение", "Инфильтрация", "Массовый расход по А.8 не вычисляется; используется заданное проектное значение"))
        rows.append(("Ограничение", "Теплотехнические неоднородности", "r или Rпр должны иметь проектный источник; автоматический расчёт температурных полей не выполняется"))
        for row, values in enumerate(rows, start):
            for col, value in enumerate(values):
                self.sheets["Контроль"].write(row, col, value, self.formats["warning"] if values[0] != "Формула" else self.formats["text"])
        self._filter("Контроль", start + len(rows) - 1, 2)

    def _dxf(self):
        if self.dxf_report is None:
            return
        headers = ("ID", "Слой", "Подпись", "Площадь, м²", "Периметр, м", "Статус")
        start = self._headers("Импорт DXF", headers, (20, 28, 50, 18, 18, 70))
        self._title("Импорт DXF", "Импорт DXF", "Геометрия является предварительной до подтверждения пользователем", 5)
        for row, item in enumerate(self.dxf_report.get("rooms", []), start):
            values = (item["id"], item["layer"], item.get("label", ""), item["area_m2"], item["perimeter_m"], "Требует подтверждения")
            for col, value in enumerate(values):
                self.sheets["Импорт DXF"].write(row, col, value, self.formats["warning"])
        last = start + len(self.dxf_report.get("rooms", [])) - 1
        dimensions = self.dxf_report.get("dimensions", [])
        if dimensions:
            last += 2
            self.sheets["Импорт DXF"].merge_range(last, 0, last, 5, "Размеры и подтверждение", self.formats["section"])
            last += 1
            for col, value in enumerate(("ID", "Слой", "Роль", "Измерение, м", "Статус", "Предупреждения")):
                self.sheets["Импорт DXF"].write(last, col, value, self.formats["header"])
            for item in dimensions:
                last += 1
                values = (item["id"], item["layer"], item["candidate_role"], item["measured_value_m"], item["status"], "; ".join(item["warnings"]))
                for col, value in enumerate(values):
                    self.sheets["Импорт DXF"].write(last, col, value, self.formats["warning"] if item["status"] != "confirmed" or item["warnings"] else self.formats["text"])
        for warning in self.dxf_report.get("warnings", []):
            last += 1
            self.sheets["Импорт DXF"].write(last, 0, "Предупреждение", self.formats["warning"])
            self.sheets["Импорт DXF"].merge_range(last, 1, last, 5, warning, self.formats["warning"])
        self._filter("Импорт DXF", last, 5)

    def build(self):
        self._materials()
        self._normatives()
        self._layers()
        self._constructions()
        self._rooms()
        self._enclosures()
        self._openings()
        self._calculation()
        self._aggregates()
        self._summary()
        self._documents()
        self._assumptions()
        self._control()
        self._dxf()
        self._register_map_inputs()
        self.workbook_map = self.map.document()
        self.sheets["Сводка"].activate()
        self.workbook.close()
        return self.output_path


def build_workbook(data, result, normatives, output_path, dxf_report=None, template_path=None):
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    map_path = output_path.with_name("workbook-map.json")
    map_schema = ROOT / "schemas" / "workbook-map.schema.json"
    if template_path:
        standard_path = output_path.with_name(".standard-{}.xlsx".format(uuid.uuid4().hex))
        try:
            builder = WorkbookBuilder(data, result, normatives, standard_path, dxf_report)
            builder.build()
            template = load_workbook(template_path, read_only=True)
            template_sheet_names = set(template.sheetnames)
            template.close()
            map_document = remap_standard_sheets(builder.workbook_map, template_sheet_names)
            result_path = append_standard_sheets(template_path, standard_path, output_path)
            write_workbook_map(map_document, map_path, map_schema)
            return result_path
        finally:
            standard_path.unlink(missing_ok=True)
    builder = WorkbookBuilder(data, result, normatives, output_path, dxf_report)
    result_path = builder.build()
    write_workbook_map(builder.workbook_map, map_path, map_schema)
    return result_path
