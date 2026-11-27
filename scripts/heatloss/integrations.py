import platform
import shutil
import sys
from pathlib import Path

from .verification import find_soffice


def _command(*names):
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


def _existing(paths):
    for path in paths:
        value = Path(path)
        if value.is_file():
            return str(value)
    return None


def detect_integrations():
    freecad = _command("FreeCAD", "freecad") or _existing([
        r"C:\Program Files\FreeCAD 1.1\bin\FreeCAD.exe",
        r"C:\Program Files\FreeCAD 1.1\bin\FreeCADCmd.exe",
    ])
    autocad = _command("acad", "acadlt")
    libreoffice = find_soffice()
    return {
        "schema_version": "1.0",
        "platform": {"system": platform.system(), "release": platform.release(), "python": sys.version.split()[0]},
        "interactive_desktop": "requires_client_confirmation",
        "mcp": {
            "discovery": "The MCP client must inspect tools/list; process detection alone does not prove live capability",
            "tools_confirmed": False,
        },
        "cad": {
            "freecad": {
                "application_path": freecad,
                "mcp_command": _command("freecad-mcp"),
                "target_application_version": "1.1.4",
                "target_mcp_version": "0.1.32",
                "live_status": "requires_mcp_client_confirmation",
                "format": "DXF",
            },
            "autocad": {
                "application_path": autocad,
                "mcp_command": _command("autocad-mcp"),
                "target_application_version": "2027",
                "live_status": "requires_mcp_client_and_build_qualification",
                "format": "DWG",
            },
            "dxf": {"available": True, "interaction": "file", "visual_control": False},
        },
        "spreadsheets": {
            "libreoffice": {
                "application_path": libreoffice,
                "live_status": "requires_oxt_and_mcp_client_confirmation",
                "headless_available": bool(libreoffice),
                "target_application_version": "26.8.x",
            },
            "microsoft_excel": {
                "mcp_command": _command("mcp-excel"),
                "target_mcp_version": "2.6.3",
                "live_status": "requires_mcp_client_confirmation",
                "target_office": "Microsoft 365 Apps or Office LTSC 2024",
            },
            "file": {"available": True, "visual_control": False},
        },
        "fallback": {
            "cad": "dxf",
            "spreadsheet": "file",
            "headless_verification": "libreoffice" if libreoffice else "not_run",
        },
    }
