import os
import platform
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from .paths import TEMPLATES_DIR


def collect_assumptions(data):
    found = []

    def walk(value, path):
        if isinstance(value, dict):
            if value.get("type") == "assumption" and "reference" in value:
                found.append({"path": path, "reference": value["reference"]})
            for key, child in value.items():
                walk(child, "{}.{}".format(path, key) if path else key)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, "{}[{}]".format(path, index))

    walk(data, "")
    return found


def render_reports(data, result, normatives, output_dir, formats, report_detail="standard", dxf_report=None):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    environment = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        undefined=StrictUndefined,
        autoescape=False,
        keep_trailing_newline=True,
    )
    context = {
        "data": data,
        "result": result,
        "documents": normatives["manifest"]["documents"],
        "assumptions": collect_assumptions(data),
        "styles": (TEMPLATES_DIR / "report_print.css").read_text(encoding="utf-8"),
        "report_detail": report_detail,
        "dxf_report": dxf_report,
    }
    paths = []
    if "html" in formats or "pdf" in formats:
        html = environment.get_template("report.html.j2").render(**context)
        html_path = output_dir / "heat_loss_report.html"
        html_path.write_text(html, encoding="utf-8")
        if "html" in formats:
            paths.append(html_path)
    if "txt" in formats or "text" in formats:
        text = environment.get_template("report.txt.j2").render(**context)
        path = output_dir / "heat_loss_report.txt"
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    if "pdf" in formats:
        if platform.system() == "Darwin":
            for library_dir in (Path("/opt/homebrew/lib"), Path("/usr/local/lib")):
                if (library_dir / "libgobject-2.0.0.dylib").exists():
                    current = os.environ.get("DYLD_FALLBACK_LIBRARY_PATH")
                    paths = current.split(os.pathsep) if current else []
                    if str(library_dir) not in paths:
                        os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = os.pathsep.join([str(library_dir)] + paths)
                    break
        try:
            from weasyprint import HTML
        except (ImportError, OSError) as error:
            raise RuntimeError("PDF не создан: WeasyPrint требует Python-зависимости из requirements-pdf.txt и системные библиотеки Pango/GObject. Установите их по официальной инструкции WeasyPrint для вашей ОС. Исходная ошибка: {}".format(error)) from error
        pdf_path = output_dir / "heat_loss_report.pdf"
        HTML(string=html, base_url=str(TEMPLATES_DIR)).write_pdf(str(pdf_path))
        paths.append(pdf_path)
    if "chat" in formats or "md" in formats:
        path = output_dir / "chat_summary.md"
        path.write_text(environment.get_template("chat_summary.md.j2").render(**context), encoding="utf-8")
        paths.append(path)
    return paths


def chat_summary(data, result, normatives):
    environment = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), undefined=StrictUndefined, keep_trailing_newline=True)
    return environment.get_template("chat_summary.md.j2").render(
        data=data,
        result=result,
        documents=normatives["manifest"]["documents"],
        assumptions=collect_assumptions(data),
    )
