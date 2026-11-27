import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .calculator import calculate
from .dxf_import import DxfImportError, import_dxf
from .normatives import NormativeError, load_normatives
from .paths import ROOT, SCHEMA_PATH
from .reports import chat_summary, render_reports
from .repository import NormativeLookupError, NormativeRepository
from .validation import InputError, load_json, validate_building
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
    if "xlsx" in formats:
        workbook_path = build_workbook(data, result, normatives, output_dir / "heat_loss_calculation.xlsx", dxf_report, args.xlsx_template)
        paths.append(workbook_path)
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


def command_import_dxf(args):
    config = load_json(args.config)
    result = import_dxf(args.dxf, config, ROOT / "schemas" / "dxf-import.schema.json")
    output_dir = Path(args.out)
    report_path = _write_json(output_dir / "dxf-import.json", result)
    questions_path = _write_json(output_dir / "questions.json", {"questions": result["questions"], "status": "requires_user_confirmation"})
    print("DXF обработан предварительно: {}".format(report_path.resolve()))
    print("Помещений: {}; вопросов: {}; предупреждений: {}".format(len(result["rooms"]), len(result["questions"]), len(result["warnings"])))
    print("Не запускайте тепловой расчёт до заполнения и подтверждения исходных данных: {}".format(questions_path.resolve()))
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

    dxf = subparsers.add_parser("import-dxf", help="Извлечь предварительные контуры помещений")
    dxf.add_argument("dxf")
    dxf.add_argument("--config", required=True)
    dxf.add_argument("--out", default="dxf-output")
    dxf.set_defaults(func=command_import_dxf)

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
    except (InputError, NormativeError, DxfImportError, NormativeLookupError, RuntimeError, FileNotFoundError) as error:
        print("Ошибка: {}".format(error), file=sys.stderr)
        return 2
