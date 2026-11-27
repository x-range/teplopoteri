import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

import uno
import unohelper
from com.sun.star.task import XJobExecutor


BRIDGE_VERSION = "0.1.0"
PROTOCOL_VERSION = 1
HOST = "127.0.0.1"
PORT = 8766

_context = None
_server = None
_server_thread = None
_documents = {}
_attached_id = None
_last_write = None


def _desktop(ctx):
    try:
        return XSCRIPTCONTEXT.getDesktop()  # noqa: F821
    except NameError:
        return ctx.ServiceManager.createInstanceWithContext("com.sun.star.frame.Desktop", ctx)


def _same_document(left, right):
    try:
        return left == right
    except Exception:
        return left is right


def refresh_documents(ctx):
    global _documents
    desktop = _desktop(ctx)
    current = desktop.getCurrentComponent()
    found = []
    enumeration = desktop.getComponents().createEnumeration()
    while enumeration.hasMoreElements():
        document = enumeration.nextElement()
        try:
            if not document.supportsService("com.sun.star.sheet.SpreadsheetDocument"):
                continue
        except Exception:
            continue
        runtime_id = None
        for known_id, known in _documents.items():
            if _same_document(known, document):
                runtime_id = known_id
                break
        if runtime_id is None:
            runtime_id = uuid.uuid4().hex
        found.append((runtime_id, document))
    _documents = dict(found)
    result = []
    for runtime_id, document in found:
        result.append({
            "document_id": runtime_id,
            "url": document.getURL(),
            "title": document.getTitle(),
            "modified": bool(document.isModified()),
            "read_only": bool(document.isReadonly()),
            "current": _same_document(document, current),
        })
    return result


def list_documents(ctx, payload):
    return {"documents": refresh_documents(ctx), "attached_document_id": _attached_id}


def attach_document(ctx, payload):
    global _attached_id
    document_id = payload.get("document_id")
    refresh_documents(ctx)
    if document_id not in _documents:
        raise ValueError("Calc-документ не найден или был закрыт: {}".format(document_id))
    _attached_id = document_id
    return {"attached_document_id": document_id, "mutation_outcome": "not_started"}


def attached_document(ctx):
    if not _attached_id:
        raise ValueError("Сначала выполните attach_document для явно выбранной книги")
    refresh_documents(ctx)
    document = _documents.get(_attached_id)
    if document is None:
        raise ValueError("Привязанная книга была закрыта; требуется новый attach")
    return document


def _sheet(document, name):
    if not name:
        raise ValueError("sheet обязателен")
    return document.getSheets().getByName(name)


def _numeric_text(value):
    try:
        float(value.replace(",", "."))
        return True
    except (ValueError, AttributeError):
        return False


def _cell_data(cell):
    formula = cell.getFormula()
    error = int(cell.getError())
    text = cell.getString()
    numeric = cell.getValue()
    if error:
        value = None
    elif text and not _numeric_text(text):
        value = text
    else:
        value = numeric
    return {
        "formula": formula,
        "is_formula": formula.startswith("="),
        "value": value,
        "text": text,
        "error": str(error) if error else "",
    }


def _cells(sheet, range_name):
    cell_range = sheet.getCellRangeByName(range_name)
    address = cell_range.getRangeAddress()
    rows = []
    addresses = []
    for row in range(address.StartRow, address.EndRow + 1):
        row_cells = []
        row_addresses = []
        for column in range(address.StartColumn, address.EndColumn + 1):
            row_cells.append(sheet.getCellByPosition(column, row))
            row_addresses.append((column, row))
        rows.append(row_cells)
        addresses.append(row_addresses)
    return rows, addresses


def read_range(ctx, payload):
    document = attached_document(ctx)
    sheet = _sheet(document, payload.get("sheet"))
    rows, _ = _cells(sheet, payload.get("range"))
    return {"document_id": _attached_id, "sheet": sheet.getName(), "range": payload.get("range"), "rows": [[_cell_data(cell) for cell in row] for row in rows]}


def _expected_value(cell):
    data = _cell_data(cell)
    return data["formula"] if data["is_formula"] else data["value"]


def _write_cell(cell, value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        cell.setValue(float(value))
    elif isinstance(value, str) and value.startswith("="):
        cell.setFormula(value)
    elif value is None:
        cell.setString("")
    else:
        cell.setString(str(value))


def write_range(ctx, payload):
    global _last_write
    if payload.get("approved") is not True:
        raise ValueError("write_range требует approved=true после показа diff пользователю")
    request_id = payload.get("request_id")
    if not request_id:
        raise ValueError("request_id обязателен")
    document = attached_document(ctx)
    if document.isReadonly():
        raise ValueError("Книга открыта read-only")
    sheet = _sheet(document, payload.get("sheet"))
    range_name = payload.get("range")
    values = payload.get("values")
    expected = payload.get("expected")
    rows, addresses = _cells(sheet, range_name)
    if not isinstance(values, list) or len(values) != len(rows):
        raise ValueError("values не соответствует размеру range")
    if not isinstance(expected, list) or len(expected) != len(rows):
        raise ValueError("expected не соответствует размеру range")
    old_values = []
    conflicts = []
    for row_index, row in enumerate(rows):
        if len(values[row_index]) != len(row) or len(expected[row_index]) != len(row):
            raise ValueError("values/expected не соответствуют ширине range")
        old_row = []
        for column_index, cell in enumerate(row):
            actual = _expected_value(cell)
            old_row.append(actual)
            wanted = expected[row_index][column_index]
            if actual != wanted:
                conflicts.append({"row": row_index, "column": column_index, "expected": wanted, "actual": actual})
        old_values.append(old_row)
    if conflicts:
        return {"status": "conflict", "mutation_outcome": "not_started", "conflicts": conflicts}
    applied = []
    try:
        for row_index, row in enumerate(rows):
            for column_index, cell in enumerate(row):
                _write_cell(cell, values[row_index][column_index])
                applied.append((cell, old_values[row_index][column_index], values[row_index][column_index]))
    except Exception:
        rollback_ok = True
        for cell, old, new in reversed(applied):
            try:
                if _expected_value(cell) == new:
                    _write_cell(cell, old)
                else:
                    rollback_ok = False
            except Exception:
                rollback_ok = False
        return {"status": "failed", "mutation_outcome": "rolled_back" if rollback_ok else "partial_or_unknown"}
    _last_write = {
        "document_id": _attached_id,
        "request_id": request_id,
        "sheet": sheet.getName(),
        "range": range_name,
        "old_values": old_values,
        "new_values": values,
    }
    return {
        "status": "applied",
        "mutation_outcome": "completed",
        "request_id": request_id,
        "document_id": _attached_id,
        "readback": [[_expected_value(cell) for cell in row] for row in rows],
        "saved": False,
    }


def undo(ctx, payload):
    global _last_write
    if payload.get("approved") is not True:
        raise ValueError("undo требует approved=true")
    request_id = payload.get("request_id")
    if not _last_write or _last_write["request_id"] != request_id:
        raise ValueError("Нет последней подтверждённой записи с этим request_id")
    document = attached_document(ctx)
    if _last_write["document_id"] != _attached_id:
        raise ValueError("Последняя запись относится к другой книге")
    sheet = _sheet(document, _last_write["sheet"])
    rows, _ = _cells(sheet, _last_write["range"])
    for row_index, row in enumerate(rows):
        for column_index, cell in enumerate(row):
            expected_new = _last_write["new_values"][row_index][column_index]
            if _expected_value(cell) != expected_new:
                return {"status": "conflict", "mutation_outcome": "not_started", "message": "Ячейки изменились после записи; compensating undo не выполнен"}
    for row_index, row in enumerate(rows):
        for column_index, cell in enumerate(row):
            _write_cell(cell, _last_write["old_values"][row_index][column_index])
    _last_write = None
    return {"status": "undone", "mutation_outcome": "completed", "request_id": request_id, "saved": False}


def select_range(ctx, payload):
    document = attached_document(ctx)
    sheet = _sheet(document, payload.get("sheet"))
    cell_range = sheet.getCellRangeByName(payload.get("range"))
    controller = document.getCurrentController()
    controller.setActiveSheet(sheet)
    controller.select(cell_range)
    return {"document_id": _attached_id, "sheet": sheet.getName(), "range": payload.get("range"), "selection_only": True}


def calculate_all(ctx, payload):
    document = attached_document(ctx)
    document.calculateAll()
    return {"document_id": _attached_id, "calculated": True, "saved": False}


def save(ctx, payload):
    if payload.get("approved") is not True:
        raise ValueError("save требует approved=true после отдельной команды пользователя")
    document = attached_document(ctx)
    if document.isReadonly():
        raise ValueError("Книга read-only")
    if not document.getURL():
        raise ValueError("Несохранённая книга требует явного выбора пути пользователем; storeAs не поддерживается")
    document.store()
    return {"document_id": _attached_id, "url": document.getURL(), "saved": True}


def status(ctx, payload):
    return {
        "bridge_version": BRIDGE_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "host": HOST,
        "port": PORT,
        "attached_document_id": _attached_id,
        "documents_open": len(refresh_documents(ctx)),
    }


ACTIONS = {
    "status": status,
    "list_documents": list_documents,
    "attach_document": attach_document,
    "read_range": read_range,
    "write_range": write_range,
    "undo": undo,
    "select_range": select_range,
    "calculate_all": calculate_all,
    "save": save,
}


def list_sheets(ctx, payload):
    document = attached_document(ctx)
    sheets = document.getSheets()
    result = []
    for index in range(sheets.getCount()):
        sheet = sheets.getByIndex(index)
        address = sheet.getUsedRange().getRangeAddress()
        result.append({
            "name": sheet.getName(),
            "used_range": {"start_row": address.StartRow, "start_column": address.StartColumn, "end_row": address.EndRow, "end_column": address.EndColumn},
        })
    return {"document_id": _attached_id, "sheets": result}


ACTIONS["list_sheets"] = list_sheets


class Handler(BaseHTTPRequestHandler):
    def _reply(self, status_code, value):
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._reply(200, {"status": "ok", "bridge_version": BRIDGE_VERSION, "protocol_version": PROTOCOL_VERSION})
        else:
            self._reply(404, {"error": "not_found"})

    def do_POST(self):
        if self.path != "/":
            self._reply(404, {"error": "not_found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            request = json.loads(self.rfile.read(length).decode("utf-8"))
            action = request.get("action")
            payload = request.get("payload") or {}
            if action not in ACTIONS:
                raise ValueError("Неизвестный action: {}".format(action))
            if not isinstance(payload, dict):
                raise ValueError("payload должен быть объектом")
            result = ACTIONS[action](_context, payload)
            self._reply(200, {"success": True, "result": result})
        except Exception as error:
            self._reply(200, {"success": False, "error": str(error)})

    def log_message(self, format_string, *args):
        return


def start_bridge(ctx):
    global _context, _server, _server_thread
    _context = ctx
    if _server_thread is not None and _server_thread.is_alive():
        return
    _server = HTTPServer((HOST, PORT), Handler)
    _server_thread = threading.Thread(target=_server.serve_forever, daemon=True)
    _server_thread.start()


def stop_bridge():
    global _server, _server_thread
    if _server is not None:
        _server.shutdown()
        _server.server_close()
    _server = None
    _server_thread = None


class StartupJob(unohelper.Base, XJobExecutor):
    def __init__(self, ctx):
        self.ctx = ctx

    def trigger(self, args):
        command = (args or "").strip()
        if command in ("", "onStartup", "StartTeplopoteriBridge"):
            start_bridge(self.ctx)
            return 0
        if command == "StopTeplopoteriBridge":
            stop_bridge()
            return 0
        return 0


g_ImplementationHelper = unohelper.ImplementationHelper()
g_ImplementationHelper.addImplementation(
    StartupJob,
    "com.teplopoteri.libreoffice.bridge.StartupJob",
    ("com.sun.star.task.Job",),
)
