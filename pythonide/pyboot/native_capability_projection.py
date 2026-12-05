"""Project native capability schema v2 into docs, audit, and registry surfaces."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCHEMA_NAME = "pythonide.native_capabilities.v2"

ENTRY_KINDS = frozenset({"module", "appui_bridge", "topic", "reference", "runtime"})
PRESENTATIONS = frozenset({
    "api",
    "blocking_sheet",
    "compose_sheet",
    "system_picker",
    "reference",
    "appui_component",
})

PRESENTATION_BY_MODULE: dict[str, str] = {
    "dialogs": "blocking_sheet",
    "console": "blocking_sheet",
    "font_picker": "blocking_sheet",
    "biometric": "blocking_sheet",
    "mail": "compose_sheet",
    "message": "compose_sheet",
    "contacts": "system_picker",
    "calendar_events": "system_picker",
    "nfc": "system_picker",
    "c_extensions": "reference",
}

KIND_BY_MODULE: dict[str, str] = {
    "c_extensions": "reference",
}

PRESENTATION_LABELS_ZH: dict[str, str] = {
    "api": "Python API",
    "blocking_sheet": "系统表单",
    "compose_sheet": "撰写界面",
    "system_picker": "系统选择器",
    "reference": "参考清单",
    "appui_component": "AppUI 组件",
}

KIND_LABELS_ZH: dict[str, str] = {
    "module": "Python 模块",
    "appui_bridge": "AppUI 原生组件",
    "topic": "专题页",
    "reference": "参考",
    "runtime": "运行时",
}


def schema_path(root: Path | None = None) -> Path:
    base = root or Path(__file__).resolve().parents[1]
    return base / "pyboot" / "native_capabilities_schema.json"


def load_schema(path: Path | None = None) -> dict[str, Any]:
    target = path or schema_path()
    return json.loads(target.read_text(encoding="utf-8"))


def default_kind(module_name: str) -> str:
    return KIND_BY_MODULE.get(module_name, "module")


def default_presentation(module_name: str) -> str:
    return PRESENTATION_BY_MODULE.get(module_name, "api")


def modules(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    value = schema.get("modules", {})
    return value if isinstance(value, dict) else {}


def appui_bridges(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    value = schema.get("appuiBridges", {})
    return value if isinstance(value, dict) else {}


def topics(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    value = schema.get("topics", {})
    return value if isinstance(value, dict) else {}


def runtimes(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    value = schema.get("runtimes", {})
    return value if isinstance(value, dict) else {}


def navigation(schema: dict[str, Any]) -> dict[str, Any]:
    value = schema.get("navigation", {})
    return value if isinstance(value, dict) else {}


def doc_aliases(schema: dict[str, Any]) -> dict[str, str]:
    value = schema.get("docAliases", {})
    if not isinstance(value, dict):
        return {}
    return {
        key: target
        for key, target in value.items()
        if isinstance(key, str) and isinstance(target, str) and key and target
    }


def module_kind(spec: dict[str, Any], module_name: str) -> str:
    kind = spec.get("kind")
    return kind if isinstance(kind, str) and kind in ENTRY_KINDS else default_kind(module_name)


def module_presentation(spec: dict[str, Any], module_name: str) -> str:
    presentation = spec.get("presentation")
    return (
        presentation
        if isinstance(presentation, str) and presentation in PRESENTATIONS
        else default_presentation(module_name)
    )


def iter_navigation_doc_ids(schema: dict[str, Any], collection_key: str) -> list[str]:
    collection = navigation(schema).get(collection_key, {})
    if not isinstance(collection, dict):
        return []
    doc_ids: list[str] = []
    groups = collection.get("groups", [])
    if not isinstance(groups, list):
        return doc_ids
    for group in groups:
        if not isinstance(group, dict):
            continue
        items = group.get("items", [])
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, str) and item:
                doc_ids.append(item)
        subsections = group.get("subsections", [])
        if isinstance(subsections, list):
            for subsection in subsections:
                if not isinstance(subsection, dict):
                    continue
                sub_items = subsection.get("items", [])
                if isinstance(sub_items, list):
                    for item in sub_items:
                        if isinstance(item, str) and item:
                            doc_ids.append(item)
    return doc_ids


def manifest_group_doc_ids(group: dict[str, Any]) -> list[str]:
    doc_ids: list[str] = []
    items = group.get("items", [])
    if isinstance(items, list):
        doc_ids.extend(item for item in items if isinstance(item, str) and item)
    subsections = group.get("subsections", [])
    if isinstance(subsections, list):
        for subsection in subsections:
            if not isinstance(subsection, dict):
                continue
            sub_items = subsection.get("items", [])
            if isinstance(sub_items, list):
                doc_ids.extend(item for item in sub_items if isinstance(item, str) and item)
    return doc_ids


def bridge_doc_link(spec: dict[str, Any]) -> str:
    doc_id = spec.get("docId", "")
    anchor = spec.get("anchor")
    if isinstance(anchor, str) and anchor:
        return f"{doc_id}#{anchor}"
    return str(doc_id)


def topic_primary_entry(spec: dict[str, Any]) -> str:
    primary = spec.get("primaryEntry")
    if isinstance(primary, str) and primary:
        return primary
    import_name = spec.get("importName")
    if isinstance(import_name, str) and import_name:
        return f"`import {import_name}`"
    bridge_id = spec.get("appuiBridge")
    if isinstance(bridge_id, str) and bridge_id:
        return f"AppUI `{bridge_id}`"
    return "见专题页"


def sorted_module_items(schema: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return sorted(
        (
            (name, spec)
            for name, spec in modules(schema).items()
            if isinstance(name, str) and isinstance(spec, dict)
        ),
        key=lambda item: item[0],
    )


def sorted_bridge_items(schema: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return sorted(
        (
            (bridge_id, spec)
            for bridge_id, spec in appui_bridges(schema).items()
            if isinstance(bridge_id, str) and isinstance(spec, dict)
        ),
        key=lambda item: item[0],
    )


def sorted_topic_items(schema: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return sorted(
        (
            (topic_id, spec)
            for topic_id, spec in topics(schema).items()
            if isinstance(topic_id, str) and isinstance(spec, dict)
        ),
        key=lambda item: item[0],
    )


def ensure_module_metadata(schema: dict[str, Any]) -> None:
    for module_name, spec in modules(schema).items():
        if not isinstance(spec, dict):
            continue
        spec.setdefault("kind", default_kind(module_name))
        spec.setdefault("presentation", default_presentation(module_name))
