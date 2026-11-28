import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .cad_normalizer import CadNormalizeError, import_live_entities, validate_cad_import
from .calculator import calculate
from .dimensioning import DimensioningError, audit_dimensions
from .dxf_import import DxfImportError, import_dxf
from .integrations import detect_integrations
from .live_verification import LiveVerificationError, verify_live_files
from .normatives import NormativeError, load_normatives
from .paths import ROOT, SCHEMA_PATH
from .reports import chat_summary, render_reports
from .repository import NormativeLookupError, NormativeRepository
from .session_state import IntegrationError, atomic_write_json, select_interaction_mode
from .validation import InputError, load_json, validate_building
from .workbook_map import WorkbookMapError
from .verification import verify_workbook
from .workbook import build_workbook


def _write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
    return path


def _prepare(input_path):
    data = load_json(input_path)
    normatives = load_normatives()
    warnings = validate_building(data, SCHEMA_PATH, normatives)
    return data, normatives, calculate(data, normatives, warnings)


def command_validate(args):
    data, _, result = _prepare(args.input)
    print("Исходные данные прошли схемную и семантическую проверку")
    print("Помещений: {}; предупреждений: {}".format(len(result["rooms"]), len(result["warnings"])))
    for warning in result["warnings"]:
        print("- " + warning)
    return 0


def command_calculate(args):
    formats = {item.strip().lower() for item in args.formats.split(",") if item.strip()}
    allowed = {"xlsx", "html", "pdf", "txt", "text", "chat", "md"}
    unknown = formats - allowed
    if unknown:
        raise InputError("Неизвестные форматы: " + ", ".join(sorted(unknown)))
    if not formats:
        raise InputError("Выберите хотя бы один формат")
    data, normatives, result = _prepare(args.input)
    output_dir = Path(args.out)
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    dxf_report = load_json(args.dxf_report) if args.dxf_report else None
    if dxf_report is not None:
        validate_cad_import(dxf_report, ROOT / "schemas" / "cad-import.schema.json")
        dimension_audit = audit_dimensions(dxf_report, data, args.input)
        if dimension_audit["status"] == "failed":
            messages = [item["message"] for item in dimension_audit["issues"] if item["severity"] == "error"]
            raise InputError("Аудит размеров не пройден:\n- " + "\n- ".join(messages))
        result["dimension_audit"] = {"status": dimension_audit["status"], "summary": dimension_audit["summary"]}
        result["warnings"].extend("Аудит размеров: " + item["message"] for item in dimension_audit["issues"] if item["severity"] == "warning")
    if "xlsx" in formats:
        workbook_path = build_workbook(data, result, normatives, output_dir / "heat_loss_calculation.xlsx", dxf_report, args.xlsx_template)
        paths.append(workbook_path)
        map_path = output_dir / "workbook-map.json"
        if map_path.is_file():
            paths.append(map_path)
        verification = verify_workbook(workbook_path, args.soffice, output_dir / "verification.json")
        result["verification"] = verification
    result["presentation"] = {"report_detail": args.report_detail, "formats": sorted(formats)}
    if (output_dir / "verification.json").exists():
        paths.append(output_dir / "verification.json")
    report_paths = render_reports(data, result, normatives, output_dir, formats - {"xlsx", "pdf"}, args.report_detail, dxf_report)
    paths.extend(report_paths)
    paths.append(_write_json(output_dir / "calculation-result.json", result))
    if output_dir / "chat_summary.md" not in paths:
        paths.append(output_dir / "chat_summary.md")
    (output_dir / "chat_summary.md").write_text(chat_summary(data, result, normatives), encoding="utf-8")
    pdf_error = None
    if "pdf" in formats:
        try:
            paths.extend(render_reports(data, result, normatives, output_dir, {"pdf"}, args.report_detail, dxf_report))
        except RuntimeError as error:
            pdf_error = str(error)
    print(chat_summary(data, result, normatives))
    print("Файлы:")
    for path in paths:
        print("- {}".format(path.resolve()))
    if pdf_error:
        print("Ошибка: " + pdf_error, file=sys.stderr)
        return 2
    return 2 if result["verification"]["status"] == "failed" else 0


def command_template(args):
    input_path = args.input or ROOT / "examples" / "building.example.json"
    data, normatives, result = _prepare(input_path)
    output = args.output or ROOT / "templates" / "heat_loss_template.xlsx"
    path = build_workbook(data, result, normatives, output)
    verification = verify_workbook(path, args.soffice, Path(output).with_suffix(".verification.json"))
    print("Шаблон создан: {}".format(path.resolve()))
    print(verification["message"])
    return 2 if verification["status"] == "failed" else 0


def command_verify(args):
    result = verify_workbook(args.workbook, args.soffice, args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result["status"] == "failed" else 0


def command_audit_dimensions(args):
    load_normatives()
    cad_report = load_json(args.input)
    validate_cad_import(cad_report, ROOT / "schemas" / "cad-import.schema.json")
    building = load_json(args.building) if args.building else None
    result = audit_dimensions(cad_report, building, args.building)
    output = _write_json(args.out, result)
    print("Аудит размеров: {}".format(output.resolve()))
    print("Статус: {}; размеров: {}; подтверждено: {}; ошибок: {}; предупреждений: {}".format(
        result["status"],
        result["summary"]["dimensions"],
        result["summary"]["confirmed"],
        result["summary"]["errors"],
        result["summary"]["warnings"],
    ))
    for issue in result["issues"]:
        print("- {}: {}".format(issue["severity"], issue["message"]))
    return 2 if result["status"] == "failed" else 0


def command_import_dxf(args):
    config = load_json(args.config)
    result = import_dxf(args.dxf, config, ROOT / "schemas" / "dxf-import.schema.json")
    output_dir = Path(args.out)
    report_path = _write_json(output_dir / "dxf-import.json", result)
    questions_path = _write_json(output_dir / "questions.json", {"questions": result["questions"], "status": "requires_user_confirmation"})
    print("DXF обработан предварительно: {}".format(report_path.resolve()))
    print("Помещений: {}; размеров: {}; вопросов: {}; предупреждений: {}".format(len(result["rooms"]), len(result["dimensions"]), len(result["questions"]), len(result["warnings"])))
    print("Не запускайте тепловой расчёт до заполнения и подтверждения исходных данных: {}".format(questions_path.resolve()))
    return 0


def command_import_cad(args):
    config = load_json(args.config)
    result = import_live_entities(
        args.input,
        config,
        ROOT / "schemas" / "dxf-import.schema.json",
        ROOT / "schemas" / "cad-entities.schema.json",
        ROOT / "schemas" / "cad-import.schema.json",
    )
    output_dir = Path(args.out)
    report_path = atomic_write_json(output_dir / "dxf-import.json", result)
    atomic_write_json(output_dir / "questions.json", {"questions": result["questions"], "status": "requires_user_confirmation"})
    print("Live CAD-сущности нормализованы: {}".format(report_path.resolve()))
    print("Источник: {}; помещений: {}; размеров: {}; предупреждений: {}".format(result["source"]["kind"], len(result["rooms"]), len(result["dimensions"]), len(result["warnings"])))
    print("Не запускайте тепловой расчёт до заполнения и подтверждения исходных данных")
    return 0


def command_verify_live(args):
    result = verify_live_files(
        args.readback,
        args.map,
        args.result,
        args.output,
        ROOT / "schemas" / "live-readback.schema.json",
        ROOT / "schemas" / "workbook-map.schema.json",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 2 if result["status"] == "failed" else 0


def command_integrations(args):
    result = detect_integrations()
    result["selection"] = select_interaction_mode(
        args.mode,
        args.live_available,
        "MCP tools не подтверждены; передайте --live-available только после фактической проверки tools/list и read-only attach",
    )
    if args.output:
        atomic_write_json(args.output, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def command_normatives(args):
    repository = NormativeRepository()
    if args.action == "validate":
        result = repository.validate()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if result["errors"] else 0
    if args.action == "get":
        if not all((args.document, args.table, args.row, args.column)):
            raise InputError("Для get укажите документ, --table, --row и --column")
        result = repository.get_value(args.document, args.table, args.row, args.column)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.action == "climate":
        if not all((args.document, args.parameter)):
            raise InputError("Для climate укажите город и --parameter")
        result = repository.climate(args.document, args.parameter)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.action == "tables":
        if not args.document:
            raise InputError("Для tables укажите документ")
        document = repository.document(args.document)
        references = document["tables"]
        if args.clause:
            allowed = {item["table_id"] for item in repository.tables_for_clause(args.document, args.clause)}
            references = [item for item in references if item["table_id"] in allowed]
        print(json.dumps(references, ensure_ascii=False, indent=2))
        return 0
    raise InputError("Неизвестная команда нормативов")


def build_parser():
    parser = argparse.ArgumentParser(description="Детерминированный расчёт теплопотерь МКД и смешанных помещений")
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate", help="Проверить исходные JSON-данные")
    validate.add_argument("input")
    validate.set_defaults(func=command_validate)

    calculate_parser = subparsers.add_parser("calculate", help="Рассчитать и сформировать отчёты")
    calculate_parser.add_argument("input")
    calculate_parser.add_argument("--out", default="output")
    calculate_parser.add_argument("--formats", default="xlsx,chat", help="xlsx,html,pdf,txt,chat; по умолчанию xlsx,chat")
    calculate_parser.add_argument("--report-detail", choices=("summary", "standard", "full"), default="standard", help="Подробность HTML/PDF/TXT")
    calculate_parser.add_argument("--soffice", help="Путь к LibreOffice для независимого пересчёта")
    calculate_parser.add_argument("--dxf-report", help="Подтверждённый отчёт импорта DXF для листа книги")
    calculate_parser.add_argument("--xlsx-template", help="Пользовательский XLSX-шаблон; исходные листы и стили сохраняются")
    calculate_parser.set_defaults(func=command_calculate)

    template = subparsers.add_parser("template", help="Создать XLSX-шаблон")
    template.add_argument("--input", help="Исходные данные; по умолчанию учебный пример")
    template.add_argument("--output")
    template.add_argument("--soffice")
    template.set_defaults(func=command_template)

    verify = subparsers.add_parser("verify", help="Пересчитать XLSX и сверить формулы")
    verify.add_argument("workbook")
    verify.add_argument("--soffice")
    verify.add_argument("--output")
    verify.set_defaults(func=command_verify)

    audit = subparsers.add_parser("audit-dimensions", help="Проверить CAD-размеры и связь с расчётной геометрией")
    audit.add_argument("input", help="Нормализованный dxf-import.json")
    audit.add_argument("--building", help="Проектный building.json для проверки geometry_refs")
    audit.add_argument("--out", required=True, help="Путь к dimension-audit.json")
    audit.set_defaults(func=command_audit_dimensions)

    dxf = subparsers.add_parser("import-dxf", help="Извлечь предварительные контуры помещений")
    dxf.add_argument("dxf")
    dxf.add_argument("--config", required=True)
    dxf.add_argument("--out", default="dxf-output")
    dxf.set_defaults(func=command_import_dxf)

    cad = subparsers.add_parser("import-cad", help="Нормализовать типизированные сущности из FreeCAD/AutoCAD MCP")
    cad.add_argument("input", help="JSON по schemas/cad-entities.schema.json")
    cad.add_argument("--config", required=True)
    cad.add_argument("--out", default="work/cad-live")
    cad.set_defaults(func=command_import_cad)

    live = subparsers.add_parser("verify-live", help="Проверить readback формул из открытой Calc/Excel книги")
    live.add_argument("readback")
    live.add_argument("--map", required=True)
    live.add_argument("--result", required=True)
    live.add_argument("--output", required=True)
    live.set_defaults(func=command_verify_live)

    integrations = subparsers.add_parser("integrations", help="Диагностика приложений и fallback")
    integrations.add_argument("action", choices=("doctor",))
    integrations.add_argument("--mode", choices=("auto", "live", "file"), default="auto")
    integrations.add_argument("--live-available", action="store_true", help="Подтверждает фактическую проверку MCP tools и read-only attach")
    integrations.add_argument("--output")
    integrations.set_defaults(func=command_integrations)

    normatives = subparsers.add_parser("normatives", help="Запросы к машиночитаемой нормативной базе")
    normatives.add_argument("action", choices=("validate", "get", "climate", "tables"))
    normatives.add_argument("document", nargs="?", help="ID документа или город для climate")
    normatives.add_argument("--table")
    normatives.add_argument("--row")
    normatives.add_argument("--column")
    normatives.add_argument("--parameter")
    normatives.add_argument("--clause")
    normatives.set_defaults(func=command_normatives)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (InputError, NormativeError, DxfImportError, CadNormalizeError, DimensioningError, LiveVerificationError, WorkbookMapError, IntegrationError, NormativeLookupError, RuntimeError, FileNotFoundError) as error:
        print("Ошибка: {}".format(error), file=sys.stderr)
        return 2
