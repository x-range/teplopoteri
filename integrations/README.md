# Live CAD/Office интеграции

Все интеграции работают в интерактивном Windows desktop. MCP используется только для чтения и согласованного изменения документов; тепловой расчёт остаётся в `scripts/heatloss`.

Общие правила:

- агент присоединяется к явно выбранному открытому документу;
- перед записью показывает diff и ожидает подтверждения;
- после записи выполняет readback;
- не создаёт Save As, не закрывает документы и не сохраняет их автоматически;
- не повторяет запись после неизвестного результата или таймаута;
- при недоступном MCP используется DXF/file fallback, о чём прямо сообщается пользователю;
- после возможной записи сначала проверяется фактическое состояние документа, а не выполняется скрытый fallback.

## Проверка окружения

```powershell
python scripts/run.py integrations doctor --mode auto
```

Команда не может сама доказать доступность MCP. MCP client должен получить `tools/list` и выполнить read-only attach. Только после этого допускается:

```powershell
python scripts/run.py integrations doctor --mode auto --live-available
```

При `--mode live` отсутствие подтверждённого MCP является ошибкой. При `--mode file` используется существующий DXF/XLSX-процесс.

## FreeCAD 1.1.4

1. Установить `freecad-mcp` 0.1.32 по инструкции проекта: <https://github.com/neka-nat/freecad-mcp>.
2. Скопировать `integrations/freecad/teplopoteri_freecad_helper.py` в каталог addon `FreeCADMCP`.
3. Перезапустить FreeCAD, открыть DXF и запустить RPC Server в workbench `MCP Addon`.
4. Подключить MCP по `examples/mcp-freecad.example.json`.
5. Проверить `get_rpc_status`, `list_documents` и `get_view`.

Addon и server должны быть совместимы. Внешний MCP требует Python 3.12+, но основной Python проекта обновлять не требуется.

Для специализированных операций через `execute_code` разрешён только фиксированный вызов:

```python
import teplopoteri_freecad_helper as helper
helper.dispatch(action, payload)
```

`action` должен быть одним из `integrations/freecad/protocol.json`. Произвольный Python, `reload_document`, `execute_code_headless` и `saveAs` запрещены. FreeCAD live MVP работает только с DXF; DWG предварительно экспортируется пользователем.

Полученные `export_entities` данные сохраняются как один технический JSON и нормализуются:

```powershell
python scripts/run.py import-cad work/cad/entities.json --config work/cad/import-config.json --out work/cad
```

Единицы должны быть подтверждены до вызова `export_entities`.

Helper 0.2.0 / protocol 2 дополнительно экспортирует линейные TechDraw-размеры через `References2D`. Такая поддержка требует квалификации на реальном FreeCAD-стенде: если значение или ссылки размера не читаются, объект выводится в `warnings`, а не преобразуется догадкой. AutoCAD-адаптер передаёт линейные размеры в том же `dimensions[]` формате.

После нормализации выполни аудит и укажи `geometry_profile`, `measurement_basis`, `geometry_refs` в проектном JSON:

```powershell
python scripts/run.py audit-dimensions work/cad/dxf-import.json --building work/building.json --out work/cad/dimension-audit.json
```

`calculate --dxf-report` повторяет аудит автоматически и останавливается при ошибках связанных размеров. Запись размеров в CAD в текущем релизе не выполняется.

## AutoCAD / AutoCAD LT 2027

1. Установить зафиксированную сборку <https://github.com/puran-water/autocad-mcp> в отдельное Windows Python 3.10+ окружение.
2. Выполнить handoff уже открытого чертежа по документации сервера.
3. Проверить `system.runtime`, `DWGNAME`, `DWGPREFIX`, `DBMOD` и screenshot.
4. До проектных изменений квалифицировать точную Python/LISP-сборку на одноразовом DWG.

`drawing.create`, автоматическое переключение документов, произвольный `execute_lisp` и повтор mutation после неопределённого таймаута запрещены.

AutoCAD-адаптер должен вернуть JSON по `schemas/cad-entities.schema.json`; далее используется тот же `import-cad`.

## LibreOffice Calc 26.8.x

Собрать OXT:

```powershell
python integrations/libreoffice/build_extension.py --output work/libreoffice/teplopoteri-bridge.oxt
```

Установить OXT через `Tools → Extension Manager`, перезапустить LibreOffice и открыть нужную книгу. Bridge слушает только `127.0.0.1:8766`.

Подключить MCP по `examples/mcp-libreoffice.example.json` и вызвать последовательно:

1. `status`;
2. `list_documents`;
3. `attach_document` с выбранным `document_id`;
4. `list_sheets`/`read_range`.

`write_range` требует `approved=true`, `request_id`, `expected` и `values`. `undo` — компенсирующее восстановление только последней записи, если ячейки не изменились. `calculate_all` пересчитывает текущую книгу. `save` требует отдельного `approved=true` и вызывает только `store()`.

UNO/GUI-вызовы, поведение OXT auto-start, группировка операций и восстановление после сбоев должны пройти Windows-стенд до проектного применения.

## Microsoft Excel

Используется Microsoft 365 Apps или Office LTSC 2024 и pinned standalone ExcelMcp 2.6.3: <https://github.com/sbroenne/mcp-server-excel>.

Подключение задаётся в `examples/mcp-excel.example.json`. Не использовать `@latest`.

Агент должен:

- выполнить discover и attach по выбранному `workbookId`;
- использовать возвращённый `workbook_session_id`;
- проверить read-only, Protected View, модальные диалоги и AutoSave;
- показать Excel и нужный range;
- вызвать Calculate и прочитать значения/ошибки;
- не использовать VBA, Power Query, Python in Excel и внешние подключения;
- не закрывать attached workbook.

При включённом AutoSave AI-запись блокируется до явного решения пользователя.

## Live verification

MCP-адаптер формирует `readback.json` по `schemas/live-readback.schema.json`. Проверка не создаёт новую книгу:

```powershell
python scripts/run.py verify-live work/live/readback.json `
  --map output/project/workbook-map.json `
  --result output/project/calculation-result.json `
  --output output/project/verification.json
```

`passed` выставляется только при совпадении всех формульных значений из карты с текущим контрольным результатом Python. Ошибки, отсутствие формулы, пустые значения и расхождения дают `failed`.

## Fallback

Без MCP используется существующий сценарий:

```powershell
python scripts/run.py import-dxf plan.dxf --config examples/dxf-import.example.json --out work/dxf
python scripts/run.py calculate work/building.json --out output/project --formats xlsx,chat
```

Если установлен LibreOffice, `verify_workbook` использует прежний headless-пересчёт. Если его нет, статус остаётся `not_run`. Файловый режим не заявляется как визуально контролируемый.
