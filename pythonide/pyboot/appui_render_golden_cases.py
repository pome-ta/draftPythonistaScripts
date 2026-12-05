#!/usr/bin/env python3
"""Build fixed AppUI API render-golden fixtures.

These fixtures are intentionally produced through the public Python AppUI API.
The Swift test renders the resulting ViewNode trees offscreen and fails if an
API route becomes blank, unregistered, or falls back to an unavailable renderer.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from typing import Any

import appui
import appui_impl_core as _core
from appui_schema import MODIFIER_RENDER_DOMAIN_BY_NAME, VIEW_SPECS


SCHEMA = "pythonide.appui.api_render_golden_fixtures.v1"
SOURCE_SCHEMA = "pythonide.appui.schema_contract.v1"
FIXTURE_PATH = (
    Path(__file__).resolve().parents[1]
    / "pythonideTests"
    / "AppUIAPIRenderGoldenFixtures.json"
)


def _noop(*_args: Any, **_kwargs: Any) -> None:
    return None


def _build_tree(view: appui.View) -> dict[str, Any]:
    tree = view._build()
    _core._sanitize_tree_for_json(tree)
    return tree


def _walk(node: dict[str, Any]):
    yield node
    for child in node.get("children", ()) or ():
        if isinstance(child, dict):
            yield from _walk(child)


def _summary(tree: dict[str, Any]) -> dict[str, Any]:
    nodes = list(_walk(tree))
    type_counts = Counter(str(node.get("type", "")) for node in nodes)
    modifiers: list[str] = []
    callback_props: list[str] = []
    for node in nodes:
        for key in (node.get("props") or {}):
            if key == "callback_id" or key.endswith("_id"):
                callback_props.append(f"{node.get('type')}:{key}")
        for modifier in node.get("modifiers", ()) or ():
            if isinstance(modifier, dict) and "type" in modifier:
                modifiers.append(str(modifier["type"]))
    return {
        "node_count": len(nodes),
        "types": sorted(type_counts),
        "type_counts": dict(sorted(type_counts.items())),
        "callback_props": sorted(callback_props),
        "modifiers": sorted(set(modifiers)),
    }


def _case(
    name: str,
    category: str,
    view: appui.View,
    *,
    required_types: list[str],
    expected_props: list[dict[str, Any]],
    required_modifiers: list[str] | None = None,
    notes: str,
    forbid_renderer_fallback: bool = True,
    viewport: dict[str, int] | None = None,
    minimum_non_white_ratio: float | None = None,
    minimum_blue_ratio: float | None = None,
    minimum_green_ratio: float | None = None,
    minimum_luma_range: float | None = None,
    pixel_regions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    tree = _build_tree(view)
    summary = _summary(tree)
    render_expectation: dict[str, Any] = {
        "minimum_node_count": summary["node_count"],
        "forbid_renderer_fallback": forbid_renderer_fallback,
    }
    if minimum_non_white_ratio is not None:
        render_expectation["minimum_non_white_ratio"] = minimum_non_white_ratio
    if minimum_blue_ratio is not None:
        render_expectation["minimum_blue_ratio"] = minimum_blue_ratio
    if minimum_green_ratio is not None:
        render_expectation["minimum_green_ratio"] = minimum_green_ratio
    if minimum_luma_range is not None:
        render_expectation["minimum_luma_range"] = minimum_luma_range
    if pixel_regions:
        render_expectation["pixel_regions"] = pixel_regions

    return {
        "name": name,
        "category": category,
        "notes": notes,
        "viewport": viewport or {"width": 390, "height": 844},
        "required_types": required_types,
        "required_modifiers": required_modifiers or [],
        "expected_props": expected_props,
        "render_expectation": render_expectation,
        "summary": summary,
        "tree": tree,
    }


def _text_media_case() -> dict[str, Any]:
    view = appui.HStack(
        [
            appui.Image(system_name="bolt.fill"),
            appui.Label("Ready", system_image="checkmark.circle"),
            appui.Text("Golden Text").font("headline"),
        ],
        spacing=10,
    ).padding(16)
    return _case(
        "text_media_primitives",
        "basic",
        view,
        required_types=["hstack", "image", "label", "text"],
        required_modifiers=["font", "padding"],
        expected_props=[
            {"type": "image", "prop": "system_name", "equals_string": "bolt.fill"},
            {"type": "label", "prop": "title", "equals_string": "Ready"},
            {"type": "text", "prop": "content", "equals_string": "Golden Text"},
        ],
        notes="Covers Text, Label, Image, SF Symbol names, and basic styling modifiers.",
    )


def _rich_text_case() -> dict[str, Any]:
    view = appui.VStack(
        [
            appui.AttributedText(
                [
                    {"text": "Rich ", "font_size": 20, "weight": "bold"},
                    {"text": "Text", "color": "#ff3b30", "italic": True},
                ]
            ),
            appui.CloseButton(title="Close", system_image="xmark.circle.fill"),
            appui.Link("Docs", "https://example.com/appui"),
            appui.ShareLink(
                "https://example.com/appui/share",
                subject="AppUI",
                message="Golden share",
            ),
            appui.ContentUnavailableView(
                "No Items",
                system_image="tray",
                description="Golden empty state",
            ),
        ],
        spacing=12,
    ).padding(16)
    return _case(
        "rich_text_and_system_content",
        "basic",
        view,
        required_types=[
            "vstack",
            "attributed_text",
            "close_button",
            "link",
            "share_link",
            "content_unavailable_view",
        ],
        required_modifiers=["padding"],
        expected_props=[
            {"type": "attributed_text", "prop": "spans", "array_count": 2},
            {"type": "close_button", "prop": "title", "equals_string": "Close"},
            {"type": "link", "prop": "url", "contains_string": "example.com/appui"},
            {"type": "share_link", "prop": "item", "contains_string": "appui/share"},
            {"type": "content_unavailable_view", "prop": "title", "equals_string": "No Items"},
        ],
        notes="Covers attributed text, close affordance, link, and empty-state content route.",
    )


def _button_case() -> dict[str, Any]:
    view = (
        appui.Button("Run Check", action=_noop)
        .button_style("borderedProminent")
        .padding(12)
    )
    return _case(
        "button_action",
        "control",
        view,
        required_types=["button"],
        required_modifiers=["button_style", "padding"],
        expected_props=[
            {"type": "button", "prop": "title", "equals_string": "Run Check"},
            {"type": "button", "prop": "callback_id", "equals_string": "0.act"},
        ],
        notes="Locks Button title serialization, callback id generation, and Swift button route.",
    )


def _text_field_case() -> dict[str, Any]:
    view = (
        appui.TextField(
            "Project name",
            text="Aurora",
            keyboard_type="default",
            autocorrection_disabled=True,
            submit_label="done",
        )
        .padding(12)
        .frame(height=54)
    )
    return _case(
        "text_field_input",
        "control",
        view,
        required_types=["text_field"],
        required_modifiers=["frame", "padding"],
        expected_props=[
            {"type": "text_field", "prop": "placeholder", "equals_string": "Project name"},
            {"type": "text_field", "prop": "text", "equals_string": "Aurora"},
            {"type": "text_field", "prop": "autocorrection_disabled", "equals_bool": True},
            {"type": "text_field", "prop": "submit_label", "equals_string": "done"},
        ],
        notes="Covers TextField text, placeholder, keyboard-related props, and renderer binding path.",
    )


def _text_input_family_case() -> dict[str, Any]:
    view = appui.VStack(
        [
            appui.SecureField("Password", text="secret", on_change=_noop),
            appui.TextEditor("Line 1\nLine 2", on_change=_noop)
                .frame(height=72),
            appui.SearchField(
                text="miniapp",
                placeholder="Search APIs",
                on_change=_noop,
                on_submit=_noop,
            ),
            appui.TextFieldLink("Rename", prompt="New name", on_submit=_noop),
        ],
        spacing=12,
    ).padding(16)
    return _case(
        "text_input_family",
        "control",
        view,
        required_types=[
            "vstack",
            "secure_field",
            "text_editor",
            "search_field",
            "text_field_link",
        ],
        required_modifiers=["frame", "padding"],
        expected_props=[
            {"type": "secure_field", "prop": "placeholder", "equals_string": "Password"},
            {"type": "text_editor", "prop": "text", "contains_string": "Line 2"},
            {"type": "search_field", "prop": "placeholder", "equals_string": "Search APIs"},
            {"type": "text_field_link", "prop": "prompt", "equals_string": "New name"},
        ],
        notes="Covers all text-entry variants beyond the plain TextField.",
    )


def _selection_case() -> dict[str, Any]:
    view = appui.SegmentedControl(
        ["Day", "Week", "Month"],
        selection="Week",
        on_change=_noop,
    ).padding(12)
    return _case(
        "segmented_control_selection",
        "control",
        view,
        required_types=["segmented_control"],
        required_modifiers=["padding"],
        expected_props=[
            {"type": "segmented_control", "prop": "selection", "equals_string": "Week"},
            {"type": "segmented_control", "prop": "options", "array_count": 3},
            {"type": "segmented_control", "prop": "on_change_id", "equals_string": "0.chg"},
        ],
        notes="Covers segmented selection, option array serialization, callback id, and Swift Picker route.",
    )


def _core_controls_case() -> dict[str, Any]:
    view = appui.VStack(
        [
            appui.Toggle("Enabled", is_on=True, on_change=_noop),
            appui.Slider(value=0.35, minimum=0.0, maximum=1.0, step=0.05),
            appui.ProgressView("Loading", value=0.65, total=1.0),
        ],
        spacing=18,
    ).padding(16)
    return _case(
        "toggle_slider_progress",
        "control",
        view,
        required_types=["vstack", "toggle", "slider", "progress_view"],
        required_modifiers=["padding"],
        expected_props=[
            {"type": "toggle", "prop": "is_on", "equals_bool": True},
            {"type": "toggle", "prop": "on_change_id", "equals_string": "0.0.chg"},
            {"type": "slider", "prop": "value", "equals_number": 0.35},
            {"type": "slider", "prop": "step", "equals_number": 0.05},
            {"type": "progress_view", "prop": "value", "equals_number": 0.65},
        ],
        notes="Covers bindable boolean and numeric controls plus ProgressView.",
    )


def _picker_family_case() -> dict[str, Any]:
    view = appui.VStack(
        [
            appui.Stepper("Count", value=3, minimum=0, maximum=8, step=1, on_change=_noop),
            appui.Picker("Mode", selection="Auto", options=["Auto", "Manual"], on_change=_noop),
            appui.InlinePickerStyle(["Small", "Large"], selection="Large", on_change=_noop),
            appui.WheelPicker(["One", "Two", "Three"], selection="Two", on_change=_noop)
                .frame(height=96),
            appui.DatePicker("Start", selection="2026-06-06", components="date", on_change=_noop),
            appui.MultiDatePicker("Days", on_change=_noop),
            appui.ColorPicker("Accent", selection="#ff9500", on_change=_noop),
        ],
        spacing=10,
    ).padding(12)
    return _case(
        "picker_date_color_family",
        "control",
        view,
        required_types=[
            "vstack",
            "stepper",
            "picker",
            "inline_picker",
            "wheel_picker",
            "date_picker",
            "multi_date_picker",
            "color_picker",
        ],
        required_modifiers=["frame", "padding"],
        expected_props=[
            {"type": "stepper", "prop": "value", "equals_number": 3},
            {"type": "picker", "prop": "selection", "equals_string": "Auto"},
            {"type": "inline_picker", "prop": "selection", "equals_string": "Large"},
            {"type": "wheel_picker", "prop": "options", "array_count": 3},
            {"type": "date_picker", "prop": "selection", "equals_string": "2026-06-06"},
            {"type": "multi_date_picker", "prop": "title", "equals_string": "Days"},
            {"type": "color_picker", "prop": "selection", "equals_string": "#ff9500"},
        ],
        notes="Covers stepper plus picker/date/color control variants.",
    )


def _system_controls_case() -> dict[str, Any]:
    view = appui.VStack(
        [
            appui.Menu(
                "Actions",
                [
                    appui.Button("Open", action=_noop),
                    appui.Button("Delete", role="destructive", action=_noop),
                ],
            ),
            appui.ControlGroup(
                "Edit",
                [
                    appui.PasteButton(on_paste=_noop),
                    appui.RenameButton(action=_noop),
                    appui.EditButton(),
                ],
            ),
            appui.SignInWithAppleButton(on_complete=_noop),
            appui.PhotoPicker(
                selection_limit=2,
                filter="images",
                on_picked=_noop,
                on_error=_noop,
                label=appui.Label("Photos", system_image="photo"),
            ),
            appui.CameraPicker(
                source="front",
                media_type="photo",
                on_captured=_noop,
                on_cancel=_noop,
                on_error=_noop,
                quality=0.85,
                allows_editing=True,
                label=appui.Text("Camera"),
            ),
            appui.FileImporter(
                allowed_types=["public.text"],
                allows_multiple=True,
                on_picked=_noop,
                on_error=_noop,
                label=appui.Text("Files"),
            ),
        ],
        spacing=12,
    ).padding(16)
    return _case(
        "system_control_buttons_and_pickers",
        "control",
        view,
        required_types=[
            "vstack",
            "menu",
            "button",
            "control_group",
            "paste_button",
            "rename_button",
            "edit_button",
            "sign_in_with_apple",
            "photo_picker",
            "camera_picker",
            "file_importer",
            "label",
            "text",
        ],
        required_modifiers=["padding"],
        expected_props=[
            {"type": "menu", "prop": "title", "equals_string": "Actions"},
            {"type": "control_group", "prop": "label", "equals_string": "Edit"},
            {"type": "sign_in_with_apple", "prop": "button_type", "equals_string": "signIn"},
            {"type": "photo_picker", "prop": "selection_limit", "equals_number": 2},
            {"type": "photo_picker", "prop": "on_error_id", "exists": True},
            {"type": "camera_picker", "prop": "source", "equals_string": "front"},
            {"type": "camera_picker", "prop": "quality", "equals_number": 0.85},
            {"type": "camera_picker", "prop": "allows_editing", "equals_bool": True},
            {"type": "file_importer", "prop": "allowed_types", "array_count": 1},
            {"type": "file_importer", "prop": "on_error_id", "exists": True},
        ],
        notes="Covers native system controls, picker buttons, and import/capture APIs.",
    )


def _layout_case() -> dict[str, Any]:
    scroll_content = appui.LazyVStack(
        [
            appui.HStack([appui.Text("Left"), appui.Spacer(min_length=12), appui.Text("Right")]),
            appui.ZStack(
                [
                    appui.Color("#e5f2ff").frame(width=120, height=44),
                    appui.Text("ZStack"),
                ]
            ),
            appui.Divider(),
            appui.LazyHStack([appui.Text("A"), appui.Text("B")], spacing=8),
            appui.LazyVGrid(
                columns=[appui.flexible(), appui.flexible()],
                content=[appui.Text("G1"), appui.Text("G2")],
                spacing=6,
            ),
            appui.LazyHGrid(
                rows=[appui.fixed(34)],
                content=[appui.Text("H1"), appui.Text("H2")],
                spacing=6,
            ).frame(height=44),
            appui.Grid(
                [
                    appui.GridRow([appui.Text("R1C1"), appui.Text("R1C2")]),
                    appui.GridRow([appui.Text("R2C1"), appui.Text("R2C2")]),
                ],
                horizontal_spacing=6,
                vertical_spacing=4,
            ),
            appui.GeometryReader(appui.Text("Geometry"), on_change=_noop)
            .frame(height=44),
            appui.EnvironmentReader(
                appui.Text("Environment"),
                on_change=_noop,
                keys=["color_scheme", "dynamic_type_size"],
            ),
            appui.ViewThatFits([appui.HStack([appui.Text("Fits")]), appui.Text("Fallback")]),
            appui.Group([appui.Text("Group")]),
            appui.Overlay(
                content=appui.Text("Overlay base"),
                overlay=appui.Badge(text="New"),
                alignment="topTrailing",
            ),
            appui.SafeAreaInset(edge="bottom", content=appui.Text("Inset")),
        ],
        spacing=10,
    )
    view = appui.VStack(
        [
            appui.Text("Layout Golden").font("headline"),
            appui.Color("#007aff").frame(width=240, height=24),
            appui.ScrollView(
                [scroll_content],
                axes="vertical",
                shows_indicators=False,
            ).frame(height=320),
        ],
        spacing=10,
    ).padding(12)
    return _case(
        "layout_grid_scroll_family",
        "layout",
        view,
        required_types=[
            "vstack",
            "text",
            "scroll_view",
            "lazy_vstack",
            "hstack",
            "spacer",
            "zstack",
            "color",
            "divider",
            "lazy_hstack",
            "lazy_vgrid",
            "lazy_hgrid",
            "grid",
            "grid_row",
            "geometry_reader",
            "environment_reader",
            "view_that_fits",
            "group",
            "overlay",
            "badge",
            "safe_area_inset",
        ],
        required_modifiers=["frame", "padding"],
        expected_props=[
            {"type": "scroll_view", "prop": "shows_indicators", "equals_bool": False},
            {"type": "spacer", "prop": "min_length", "equals_number": 12},
            {"type": "grid", "prop": "horizontal_spacing", "equals_number": 6},
            {"type": "geometry_reader", "prop": "on_change_id", "contains_string": "geo"},
            {"type": "environment_reader", "prop": "keys", "array_count": 2},
            {"type": "safe_area_inset", "prop": "edge", "equals_string": "bottom"},
        ],
        notes="Covers stack, scroll, grid, geometry, group, overlay, badge, and safe-area layout APIs.",
        minimum_non_white_ratio=0.004,
        minimum_blue_ratio=0.003,
        minimum_luma_range=0.02,
    )


def _scroll_reader_case() -> dict[str, Any]:
    reader = appui.ScrollViewReader(
        [
            appui.VStack(
                [
                    appui.Text("Top").id("top"),
                    appui.Text("Middle"),
                    appui.Text("Bottom").id("bottom"),
                ],
                spacing=8,
            )
        ],
        scroll_to="bottom",
        anchor="bottom",
    ).frame(height=120)
    view = appui.VStack(
        [
            appui.Color("#007aff").frame(width=220, height=24),
            reader,
        ],
        spacing=10,
    ).padding(12)
    return _case(
        "scroll_view_reader_programmatic",
        "layout",
        view,
        required_types=["vstack", "color", "scroll_view_reader", "text"],
        required_modifiers=["frame", "id", "padding"],
        expected_props=[
            {"type": "scroll_view_reader", "prop": "scroll_to", "equals_string": "bottom"},
            {"type": "scroll_view_reader", "prop": "anchor", "equals_string": "bottom"},
        ],
        notes="Covers ScrollViewReader and stable id modifier used for programmatic scrolling.",
        minimum_non_white_ratio=0.004,
        minimum_blue_ratio=0.003,
        minimum_luma_range=0.02,
    )


def _navigation_list_case() -> dict[str, Any]:
    view = appui.NavigationStack(
        appui.List(
            [
                appui.Text("Inbox"),
                appui.Text("Archive"),
                appui.Text("Settings"),
            ]
        ).navigation_title("Golden Inbox")
    )
    return _case(
        "navigation_stack_list",
        "navigation",
        view,
        required_types=["navigation_stack", "list", "text"],
        required_modifiers=["navigation_title"],
        expected_props=[
            {"type": "text", "prop": "content", "equals_string": "Inbox"},
        ],
        notes="Covers NavigationStack with List rows and navigation_title modifier.",
    )


def _navigation_tabs_case() -> dict[str, Any]:
    view = appui.VStack(
        [
            appui.NavigationStack(
                appui.VStack(
                    [
                        appui.NavigationLink(
                            "Open Detail",
                            destination=appui.Text("Detail"),
                        ),
                        appui.NavigationSplitView(
                            sidebar=appui.List([appui.Text("Sidebar")]),
                            detail=appui.Text("Detail Pane"),
                        ).frame(height=120),
                    ],
                    spacing=8,
                )
            ),
            appui.TabView(
                [
                    appui.Tab("Home", system_image="house", content=appui.Text("Home"), tag=0),
                    appui.Tab("Search", system_image="magnifyingglass", content=appui.Text("Search"), tag=1, role="search"),
                ],
                selection=0,
                on_change=_noop,
            ).frame(height=160),
        ],
        spacing=12,
    ).padding(12)
    return _case(
        "navigation_split_tabs_family",
        "navigation",
        view,
        required_types=[
            "vstack",
            "navigation_stack",
            "navigation_link",
            "navigation_split_view",
            "list",
            "tab_view",
            "tab",
            "text",
        ],
        required_modifiers=["frame", "padding"],
        expected_props=[
            {"type": "navigation_link", "prop": "title", "equals_string": "Open Detail"},
            {"type": "navigation_split_view", "prop": "column_visibility", "equals_string": "all"},
            {"type": "tab_view", "prop": "selection", "equals_number": 0},
            {"type": "tab", "prop": "title", "equals_string": "Home"},
        ],
        notes="Covers NavigationLink, NavigationSplitView, TabView, and Tab variants.",
    )


def _collections_case() -> dict[str, Any]:
    rows = [
        {"id": "alpha", "name": "Alpha"},
        {"id": "beta", "name": "Beta"},
    ]
    view = appui.VStack(
        [
            appui.List(
                [
                    appui.ForEach(
                        rows,
                        row_builder=lambda item: appui.Text(item["name"]),
                        key="id",
                        edit_actions="move",
                        on_move=_noop,
                    ),
                    appui.SwipeActions(
                        content=appui.Text("Swipe row"),
                        trailing=[appui.Button("Delete", role="destructive", action=_noop)],
                    ),
                ],
                selection=["alpha"],
                on_change=_noop,
                edit_mode=True,
            ).frame(height=150),
            appui.Form(
                [
                    appui.Section(
                        [appui.TextField("Name", text="Aurora")],
                        header="Profile",
                        footer="Footer",
                    ),
                    appui.LabeledContent("Status", value="Ready"),
                ]
            ).frame(height=180),
            appui.GroupBox("Details", [appui.Text("Inside group")]),
            appui.DisclosureGroup("More", is_expanded=True, content=[appui.Text("Expanded")]),
            appui.Table(
                data=rows,
                columns=[
                    {"title": "ID", "key": "id"},
                    {"title": "Name", "key": "name"},
                ],
                on_select=_noop,
            ).frame(height=120),
            appui.Refreshable(on_refresh=_noop, content=[appui.Text("Refreshable")]),
        ],
        spacing=8,
    ).padding(12)
    return _case(
        "collections_forms_table_family",
        "collection",
        view,
        required_types=[
            "vstack",
            "list",
            "for_each",
            "swipe_actions",
            "form",
            "section",
            "text_field",
            "labeled_content",
            "group_box",
            "disclosure_group",
            "table",
            "refreshable",
            "text",
        ],
        required_modifiers=["frame", "padding"],
        expected_props=[
            {"type": "list", "prop": "selection", "array_count": 1},
            {"type": "list", "prop": "selection_mode", "equals_string": "multiple"},
            {"type": "list", "prop": "edit_mode", "equals_string": "active"},
            {"type": "for_each", "prop": "edit_actions", "array_count": 1},
            {"type": "for_each", "prop": "on_move_id", "contains_string": "move"},
            {"type": "section", "prop": "header", "equals_string": "Profile"},
            {"type": "labeled_content", "prop": "value", "equals_string": "Ready"},
            {"type": "disclosure_group", "prop": "is_expanded", "equals_bool": True},
            {"type": "table", "prop": "columns", "array_count": 2},
            {"type": "refreshable", "prop": "on_refresh_id", "contains_string": "refresh"},
        ],
        notes=(
            "Covers keyed native selection/reorder, data collections, forms, "
            "sections, table, refresh, and row swipe APIs."
        ),
    )


def _presentation_case() -> dict[str, Any]:
    view = appui.VStack(
        [
            appui.Alert("Warning", message="Golden alert", is_presented=False),
            appui.ConfirmationDialog(
                "Confirm",
                message="Golden confirmation",
                is_presented=False,
                actions=[appui.Button("OK", action=_noop)],
            ),
            appui.Popover(
                is_presented=False,
                content=[appui.Text("Popover content")],
                trigger=appui.Button("Info", action=_noop),
            ),
            appui.TimelineView(interval=1.5, content=[appui.Text("Timeline")]),
            appui.Badge(count=7),
        ],
        spacing=12,
    ).padding(16)
    return _case(
        "presentation_feedback_family",
        "presentation",
        view,
        required_types=[
            "vstack",
            "alert",
            "confirmation_dialog",
            "popover",
            "timeline_view",
            "badge",
            "button",
            "text",
        ],
        required_modifiers=["padding"],
        expected_props=[
            {"type": "alert", "prop": "title", "equals_string": "Warning"},
            {"type": "confirmation_dialog", "prop": "actions", "array_count": 1},
            {"type": "popover", "prop": "is_presented", "equals_bool": False},
            {"type": "timeline_view", "prop": "interval", "equals_number": 1.5},
            {"type": "badge", "prop": "count", "equals_number": 7},
        ],
        notes="Covers standalone presentation and feedback wrappers.",
    )


def _map_case() -> dict[str, Any]:
    view = appui.MapView(
        latitude=35.68,
        longitude=139.76,
        span=0.08,
        markers=[
            {"id": "tokyo", "latitude": 35.68, "longitude": 139.76,
             "title": "Tokyo", "subtitle": "Station", "tint": "red"},
            {"id": "shinjuku", "latitude": 35.69, "longitude": 139.70,
             "title": "Shinjuku", "system_image": "tram.fill", "tint": "blue"},
        ],
        overlays=[{
            "id": "rail",
            "type": "polyline",
            "coordinates": [(35.68, 139.76), (35.69, 139.70)],
            "stroke_color": "blue",
            "line_width": 4,
        }],
        controls=["compass", "scale"],
        on_region_change=_noop,
        on_marker_tap=_noop,
    ).frame(height=180)
    return _case(
        "map_view_markers",
        "media",
        view,
        required_types=["map_view"],
        required_modifiers=["frame"],
        expected_props=[
            {"type": "map_view", "prop": "latitude", "equals_number": 35.68},
            {"type": "map_view", "prop": "longitude", "equals_number": 139.76},
            {"type": "map_view", "prop": "span", "equals_number": 0.08},
            {"type": "map_view", "prop": "markers", "array_count": 2},
            {"type": "map_view", "prop": "overlays", "array_count": 1},
            {"type": "map_view", "prop": "controls", "array_count": 2},
        ],
        minimum_non_white_ratio=0.01,
        minimum_luma_range=0.02,
        notes="Covers MapView coordinates, span, marker array, and native Map route.",
    )


def _web_async_image_case() -> dict[str, Any]:
    view = appui.VStack(
        [
            appui.AsyncImage(
                "https://example.com/appui-golden.png",
                placeholder=appui.ProgressView("Loading"),
                error_view=appui.Image(system_name="exclamationmark.triangle"),
                content_mode="fit",
                on_success=_noop,
                on_failure=_noop,
            ).frame(height=92),
            appui.WebView(
                html="<h1>AppUI Golden</h1><p>WebView route</p>",
                data_store="non_persistent",
                on_navigation_change=_noop,
                on_message=_noop,
                on_error=_noop,
            )
            .frame(height=96),
        ],
        spacing=12,
    ).padding(12)
    return _case(
        "web_async_image_family",
        "media",
        view,
        required_types=["vstack", "async_image", "progress_view", "image", "web_view"],
        required_modifiers=["frame", "padding"],
        expected_props=[
            {"type": "async_image", "prop": "url", "contains_string": "appui-golden.png"},
            {"type": "async_image", "prop": "content_mode", "equals_string": "fit"},
            {"type": "web_view", "prop": "html", "contains_string": "AppUI Golden"},
            {"type": "web_view", "prop": "data_store", "equals_string": "non_persistent"},
            {"type": "web_view", "prop": "on_message_id", "exists": True},
        ],
        minimum_non_white_ratio=0.005,
        notes="Covers AsyncImage phases and WebView HTML route.",
    )


def _video_case() -> dict[str, Any]:
    view = appui.VideoPlayer(
        url="https://example.com/appui-golden.mp4",
        player_id="api-golden-player",
        show_controls=True,
        allows_pip=True,
        pause_on_disappear=True,
    ).frame(height=190)
    return _case(
        "video_player_inline",
        "media",
        view,
        required_types=["video_player"],
        required_modifiers=["frame"],
        expected_props=[
            {"type": "video_player", "prop": "url", "contains_string": "appui-golden.mp4"},
            {"type": "video_player", "prop": "player_id", "equals_string": "api-golden-player"},
            {"type": "video_player", "prop": "show_controls", "equals_bool": True},
            {"type": "video_player", "prop": "pause_on_disappear", "equals_bool": True},
        ],
        minimum_non_white_ratio=0.005,
        minimum_luma_range=0.01,
        notes="Covers VideoPlayer URL/player identity and inline native AVKit renderer route.",
    )


def _chart_case() -> dict[str, Any]:
    view = appui.Chart(
        [
            {"id": "mon", "x": 1, "y": 8, "note": "Mon"},
            {"id": "tue", "x": 2, "y": 13, "note": "Tue"},
            {"id": "wed", "x": 3, "y": 6, "note": "Wed"},
        ],
        x="x",
        y="y",
        type="line",
        color="#0a84ff",
        x_type="number",
        interpolation="monotone",
        symbol="circle",
        y_domain=[0, 16],
        selection=2,
        on_select=_noop,
        scrollable_axes="horizontal",
        visible_domain=2,
        annotation_key="note",
    ).frame(height=180)
    return _case(
        "chart_native_interactive",
        "data",
        view,
        required_types=["chart"],
        required_modifiers=["frame"],
        expected_props=[
            {"type": "chart", "prop": "data", "array_count": 3},
            {"type": "chart", "prop": "x_key", "equals_string": "x"},
            {"type": "chart", "prop": "y_key", "equals_string": "y"},
            {"type": "chart", "prop": "chart_type", "equals_string": "line"},
            {"type": "chart", "prop": "color", "equals_string": "#0a84ff"},
            {"type": "chart", "prop": "x_type", "equals_string": "number"},
            {"type": "chart", "prop": "interpolation", "equals_string": "monotone"},
            {"type": "chart", "prop": "y_domain", "array_count": 2},
        ],
        # The chart occupies only the first 180 points of an 844-point
        # validation viewport. Keep a whole-snapshot blank guard, then assert
        # the actual chart surface at a materially stronger density.
        minimum_non_white_ratio=0.003,
        minimum_luma_range=0.02,
        pixel_regions=[
            {
                "name": "chart_surface",
                "x": 0,
                "y": 0,
                "width": 390,
                "height": 190,
                "minimum_non_white_ratio": 0.01,
                "minimum_blue_ratio": 0.003,
            }
        ],
        notes="Covers typed Swift Charts axes, native interpolation, selection, scrolling, annotations, scale, and color.",
    )


def _canvas_case() -> dict[str, Any]:
    context = appui.DrawingContext()
    context.fill_rect(12, 10, 70, 38, color="#34c759")
    context.line(12, 62, 155, 62, color="#ff9500", line_width=4)
    context.fill_text("OK", 96, 20, color="#1d1d1f", font_size=20)
    view = appui.Canvas(width=180, height=96, context=context)
    return _case(
        "canvas_commands",
        "drawing",
        view,
        required_types=["canvas"],
        required_modifiers=[],
        expected_props=[
            {"type": "canvas", "prop": "width", "equals_number": 180},
            {"type": "canvas", "prop": "height", "equals_number": 96},
            {"type": "canvas", "prop": "commands", "array_count": 3},
        ],
        minimum_non_white_ratio=0.01,
        minimum_green_ratio=0.002,
        pixel_regions=[
            {
                "name": "canvas_green_rect",
                "x": 110,
                "y": 12,
                "width": 58,
                "height": 30,
                "minimum_green_ratio": 0.35,
                "minimum_non_white_ratio": 0.35,
            }
        ],
        notes="Covers DrawingContext lowering into Canvas commands and verifies the green rect region.",
    )


def _drawing_shapes_case() -> dict[str, Any]:
    path_commands = [
        {"move": [8, 64]},
        {"line": [56, 8]},
        {"line": [104, 64]},
        {"close": True},
    ]
    view = appui.VStack(
        [
            appui.HStack(
                [
                    appui.Path(path_commands, fill="#ffcc00", stroke="#ff9500", line_width=2)
                    .frame(width=112, height=72),
                    appui.Rectangle().fill("#34c759").frame(width=48, height=48),
                    appui.RoundedRectangle(12).stroke("#0a84ff", line_width=3).frame(width=56, height=48),
                ],
                spacing=12,
            ),
            appui.HStack(
                [
                    appui.Circle().fill("#ff3b30").frame(width=42, height=42),
                    appui.Capsule().fill("#af52de").frame(width=64, height=34),
                    appui.Ellipse().stroke("#5ac8fa", line_width=3).frame(width=64, height=34),
                    appui.Color("#f2f2f7").frame(width=42, height=34),
                ],
                spacing=10,
            ),
        ],
        spacing=14,
    ).padding(16)
    return _case(
        "drawing_path_shapes_family",
        "drawing",
        view,
        required_types=[
            "vstack",
            "hstack",
            "path",
            "rectangle",
            "rounded_rectangle",
            "circle",
            "capsule",
            "ellipse",
            "color",
        ],
        required_modifiers=["fill", "frame", "padding", "stroke"],
        expected_props=[
            {"type": "path", "prop": "commands", "array_count": 4},
            {"type": "path", "prop": "fill", "equals_string": "#ffcc00"},
            {"type": "rounded_rectangle", "prop": "corner_radius", "equals_number": 12},
            {"type": "color", "prop": "color", "equals_string": "#f2f2f7"},
        ],
        minimum_non_white_ratio=0.01,
        minimum_green_ratio=0.001,
        notes="Covers Path and all built-in shape/color views with fill and stroke modifiers.",
    )


def _toolbar_case() -> dict[str, Any]:
    view = appui.HStack(
        [
            appui.ToolbarItem("top_bar_trailing", appui.Button("Done", action=_noop)),
            appui.ToolbarSpacer(),
            appui.Text("Toolbar sample"),
        ],
        spacing=12,
    ).padding(12)
    return _case(
        "toolbar_item_family",
        "presentation",
        view,
        required_types=["hstack", "toolbar_item", "toolbar_spacer", "button", "text"],
        required_modifiers=["padding"],
        expected_props=[
            {"type": "toolbar_item", "prop": "placement", "equals_string": "top_bar_trailing"},
            {"type": "toolbar_spacer", "prop": "sizing", "equals_string": "fixed"},
        ],
        notes="Covers ToolbarItem and ToolbarSpacer as schema-backed view nodes.",
    )


def _modifier_text_appearance_case() -> dict[str, Any]:
    styled_text = (
        appui.Text("Modifier text appearance")
        .font("system", size=18, weight="bold", design="rounded")
        .bold()
        .italic()
        .foreground_color("#1d1d1f")
        .foreground_style("secondary")
        .background("#f2f2f7", corner_radius=8)
        .opacity(0.98)
        .tint("#0a84ff")
        .corner_radius(8)
        .clip_shape("rounded_rectangle")
        .shadow("#000000", radius=1, x=0, y=1)
        .border("#0a84ff", width=1)
        .overlay(appui.Circle().fill("#ff3b30").frame(width=8, height=8))
        .mask(appui.Rectangle().fill("#000000"))
        .blur(0)
        .brightness(0)
        .contrast(1)
        .saturation(1)
        .grayscale(0)
        .glass_effect(tint="#ffffff", interactive=False, shape="rounded_rectangle", corner_radius=8)
        .background_extension_effect(False)
        .line_limit(2)
        .multiline_text_alignment("center")
        .truncation_mode("tail")
        .minimum_scale_factor(0.75)
        .strikethrough(True, "#ff3b30")
        .underline(True, "#34c759")
        .accessibility_label("Modifier text appearance")
        .accessibility_hidden(False)
        .accessibility_value("Ready")
        .accessibility_hint("Opens details")
        .accessibility_identifier("golden.modifier.text")
        .accessibility_sort_priority(2)
        .accessibility_heading("h2")
        .accessibility_add_traits("header", "button")
        .accessibility_remove_traits("image")
        .accessibility_input_labels(["Modifier", "Golden text"])
        .accessibility_responds_to_user_interaction(True)
        .accessibility_element("combine")
        .accessibility_action(_noop, name="Open")
        .accessibility_adjustable_action(_noop)
    )
    styled_image = (
        appui.Image(system_name="star.fill")
        .resizable()
        .aspect_ratio(1, content_mode="fit")
        .image_scale("large")
        .symbol_rendering_mode("hierarchical")
        .symbol_effect("bounce", is_active=True, value="star")
        .frame(width=40, height=40)
    )
    view = appui.VStack([styled_text, styled_image], spacing=16).padding(16)
    return _case(
        "modifier_text_appearance_contract",
        "modifier",
        view,
        required_types=["vstack", "text", "image"],
        required_modifiers=[
            "accessibility_hidden",
            "accessibility_label",
            "accessibility_value",
            "accessibility_hint",
            "accessibility_identifier",
            "accessibility_sort_priority",
            "accessibility_heading",
            "accessibility_add_traits",
            "accessibility_remove_traits",
            "accessibility_input_labels",
            "accessibility_responds_to_user_interaction",
            "accessibility_element",
            "accessibility_action",
            "accessibility_adjustable_action",
            "aspect_ratio",
            "background",
            "background_extension_effect",
            "blur",
            "bold",
            "border",
            "brightness",
            "clip_shape",
            "contrast",
            "corner_radius",
            "font",
            "foreground_color",
            "foreground_style",
            "glass_effect",
            "grayscale",
            "image_scale",
            "italic",
            "line_limit",
            "mask",
            "minimum_scale_factor",
            "multiline_text_alignment",
            "opacity",
            "overlay",
            "resizable",
            "saturation",
            "shadow",
            "strikethrough",
            "symbol_effect",
            "symbol_rendering_mode",
            "tint",
            "truncation_mode",
            "underline",
        ],
        expected_props=[
            {"type": "text", "prop": "content", "equals_string": "Modifier text appearance"},
            {"type": "image", "prop": "system_name", "equals_string": "star.fill"},
        ],
        forbid_renderer_fallback=False,
        notes="Contract-locks text, symbol, and appearance modifier serialization.",
    )


def _modifier_layout_animation_case() -> dict[str, Any]:
    positioned = (
        appui.Text("Position")
        .frame(width=96, height=32)
        .position(54, 18)
        .z_index(1)
        .layout_priority(1)
        .fixed_size(horizontal=True, vertical=True)
        .drawing_group()
        .clipped()
        .alignment_guide("leading", compute_value=0)
    )
    animated = (
        appui.Text("Animation")
        .offset(0, 0)
        .scale_effect(1)
        .rotation_effect(0)
        .rotation_3d_effect(0, x=0, y=1, z=0)
        .matched_geometry_effect(ns_id="golden", namespace="api", is_source=True)
        .matched_transition_source(id="golden-zoom", namespace="api")
        .navigation_transition(
            "zoom", source_id="golden-zoom", namespace="api"
        )
        .content_transition("opacity")
        .glass_effect_id("golden-glass")
        .glass_effect_transition("identity")
        .glass_effect_union("golden-union")
        .phase_animator(phases=[0, 1], effect="opacity", duration=0.1)
        .keyframe_animator(
            keyframes=[
                {"value": 0, "duration": 0.05},
                {"value": 1, "duration": 0.1},
            ],
            effect="scale",
            repeating=False,
        )
        .animation("ease_in_out", value="stable")
        .transition("opacity")
    )
    view = (
        appui.VStack([positioned, animated], spacing=8)
        .padding(12)
        .frame(width=260, height=130, alignment="center")
        .ignore_safe_area(edges="bottom", regions="container")
    )
    return _case(
        "modifier_layout_animation_contract",
        "modifier",
        view,
        required_types=["vstack", "text"],
        required_modifiers=[
            "alignment_guide",
            "animation",
            "clipped",
            "content_transition",
            "drawing_group",
            "fixed_size",
            "frame",
            "glass_effect_id",
            "glass_effect_transition",
            "glass_effect_union",
            "ignores_safe_area",
            "layout_priority",
            "keyframe_animator",
            "matched_geometry_effect",
            "matched_transition_source",
            "navigation_transition",
            "offset",
            "phase_animator",
            "padding",
            "position",
            "rotation_3d_effect",
            "rotation_effect",
            "scale_effect",
            "transition",
            "z_index",
        ],
        expected_props=[
            {"type": "text", "prop": "content", "equals_string": "Position"},
        ],
        forbid_renderer_fallback=False,
        notes="Contract-locks layout, transform, and animation modifier serialization.",
    )


def _modifier_interaction_keyboard_case() -> dict[str, Any]:
    field = (
        appui.TextField("Email", text="hello@example.com")
        .focused("email", equals="email")
        .submit_label("done")
        .on_submit(_noop)
        .text_field_style("rounded_border")
    )
    button = (
        appui.Button("Gestures", action=_noop)
        .on_tap(_noop)
        .on_appear(_noop)
        .on_disappear(_noop)
        .on_long_press(_noop, on_pressing=_noop)
        .on_drag(on_changed=_noop, on_ended=_noop)
        .on_magnification(on_changed=_noop, on_ended=_noop)
        .on_rotation(on_changed=_noop, on_ended=_noop)
        .on_drop(_noop)
        .on_geometry(_noop)
        .task(_noop)
        .disabled(False)
        .content_shape("rect")
        .gesture(
            appui.Gesture.drag(minimum_distance=1)
            .on_changed(_noop)
            .simultaneously(
                appui.Gesture.magnify().on_ended(_noop)
            )
        )
        .simultaneous_gesture("tap", callback=_noop)
        .high_priority_gesture("tap", callback=_noop)
        .sensory_feedback("impact", trigger="gestures")
    )
    hidden = appui.Text("Hidden").hidden()
    scroll = appui.ScrollView([appui.VStack([field, button, hidden], spacing=10)]).keyboard_dismiss("interactive")
    view = appui.VStack(
        [
            appui.Color("#007aff").frame(width=220, height=24),
            scroll,
        ],
        spacing=10,
    ).padding(12)
    return _case(
        "modifier_interaction_keyboard_contract",
        "modifier",
        view,
        required_types=["vstack", "color", "scroll_view", "text_field", "button", "text"],
        required_modifiers=[
            "content_shape",
            "disabled",
            "frame",
            "focused",
            "gesture_tree",
            "hidden",
            "keyboard_dismiss",
            "on_appear",
            "on_disappear",
            "on_drag_gesture",
            "on_drop",
            "on_geometry",
            "on_long_press_gesture",
            "on_magnification_gesture",
            "on_rotation_gesture",
            "on_submit",
            "on_tap_gesture",
            "padding",
            "sensory_feedback",
            "submit_label",
            "task",
            "text_field_style",
        ],
        expected_props=[
            {"type": "text_field", "prop": "text", "equals_string": "hello@example.com"},
            {"type": "button", "prop": "title", "equals_string": "Gestures"},
        ],
        forbid_renderer_fallback=False,
        notes="Contract-locks interaction, gesture, focus, and keyboard modifier serialization.",
        minimum_non_white_ratio=0.004,
        minimum_blue_ratio=0.003,
        minimum_luma_range=0.02,
    )


def _modifier_navigation_presentation_case() -> dict[str, Any]:
    tab_view = (
        appui.TabView(
            [
                appui.Tab("Home", system_image="house", content=appui.Text("Home"), tag=0),
                appui.Tab("Search", system_image="magnifyingglass", content=appui.Text("Find"), tag=1, role="search"),
            ],
            selection=0,
        )
        .searchable(text="", prompt="Search")
        .search_toolbar_behavior("minimize")
        .tab_view_bottom_accessory(appui.Text("Accessory"), enabled=False)
        .tab_bar_minimize_behavior("automatic")
        .tab_view_search_activation("search_tab_selection")
        .tab_view_style("page")
        .frame(height=160)
    )
    root = appui.NavigationStack(appui.VStack([appui.Text("Navigation"), tab_view], spacing=12))
    view = (
        root.navigation_title("Golden Nav")
        .navigation_bar_title_display_mode("inline")
        .navigation_destination(False, content=appui.Text("Destination"))
        .toolbar(
            [
                appui.ToolbarItem("top_bar_trailing", appui.Button("Done", action=_noop)),
                appui.ToolbarSpacer(),
            ]
        )
        .navigation_bar_back_button_hidden(False)
        .safe_area_inset(edge="bottom", content=appui.Text("Bottom inset"), spacing=0)
        .toolbar_background("visible", bars="navigation_bar")
        .toolbar_color_scheme("light", bars="navigation_bar")
        .safe_area_bar(edge="top", content=appui.Text("Safe bar"))
        .alert("Alert", message="Message", is_presented=False)
        .sheet(
            False,
            content=appui.Text("Sheet"),
            detents=["medium", {"fraction": 0.8}],
            selected_detent="medium",
            on_selected_detent_change=_noop,
            corner_radius=28,
            presentation_background="regular_material",
            background_interaction="enabled",
            background_interaction_up_through="medium",
            content_interaction="scrolls",
            compact_adaptation="sheet",
            sizing="form",
        )
        .confirmation_dialog("Confirm", is_presented=False, actions=[appui.Button("OK", action=_noop)])
        .context_menu([appui.Button("Copy", action=_noop)])
        .full_screen_cover(False, content=appui.Text("Cover"))
        .popover(False, content=appui.Text("Popover"))
        .inspector(False, content=appui.Text("Inspector"))
        .environment_value("color_scheme", "light")
    )
    return _case(
        "modifier_navigation_presentation_contract",
        "modifier",
        view,
        required_types=["navigation_stack", "vstack", "tab_view", "tab", "text"],
        required_modifiers=[
            "alert",
            "confirmation_dialog",
            "context_menu",
            "environment",
            "full_screen_cover",
            "inspector",
            "navigation_bar_back_button_hidden",
            "navigation_bar_title_display_mode",
            "navigation_destination",
            "navigation_title",
            "popover",
            "safe_area_bar",
            "safe_area_inset",
            "search_toolbar_behavior",
            "searchable",
            "sheet",
            "tab_bar_minimize_behavior",
            "tab_view_bottom_accessory",
            "tab_view_search_activation",
            "tab_view_style",
            "toolbar",
            "toolbar_background",
            "toolbar_color_scheme",
        ],
        expected_props=[
            {"type": "navigation_stack", "prop": "path_count", "exists": False},
            {"type": "tab_view", "prop": "selection", "equals_number": 0},
        ],
        forbid_renderer_fallback=False,
        notes="Contract-locks navigation, toolbar, search, and presentation modifiers.",
    )


def _modifier_list_scroll_style_case() -> dict[str, Any]:
    row = (
        appui.Text("Styled row")
        .list_row_background("#f2f2f7")
        .list_row_separator("visible")
        .list_row_insets(top=2, leading=4, bottom=2, trailing=4)
        .swipe_actions(actions=[appui.Button("Delete", role="destructive", action=_noop)])
        .badge(3)
    )
    list_view = (
        appui.List([
            appui.Section([row]).list_section_separator("hidden")
        ])
        .list_style("plain")
        .refreshable(_noop)
        .scroll_content_background("hidden")
        .frame(height=110)
    )
    scroll = (
        appui.ScrollView(
            [
                appui.VStack(
                    [appui.Text("Card").container_relative_frame(axis="vertical", count=1, span=1)]
                )
                .scroll_target_layout(True)
            ]
        )
        .scroll_position("card")
        .scroll_target_behavior("view_aligned")
        .default_scroll_anchor("top")
        .scroll_clip_disabled(True)
        .content_margins("horizontal", length=8)
        .scroll_transition(axis="vertical", transition="identity")
        .scroll_edge_effect_style("automatic")
        .scroll_edge_effect_hidden(False)
        .on_scroll_geometry_change(_noop)
        .on_scroll_phase_change(_noop)
        .on_scroll_visibility_change(_noop)
        .frame(height=110)
    )
    styles = appui.VStack(
        [
            appui.Button("Styled", action=_noop).button_style("bordered"),
            appui.Toggle("Switch", is_on=True).toggle_style("switch"),
            appui.Picker("Choice", selection="A", options=["A", "B"]).picker_style("menu"),
            appui.Gauge(0.4, label="Gauge").gauge_style("accessoryLinear"),
            appui.ProgressView("Progress", value=0.4).progress_view_style("linear"),
            appui.DatePicker("Date", selection="2026-06-06").date_picker_style("compact"),
        ],
        spacing=8,
    )
    view = appui.VStack([list_view, scroll, styles], spacing=12).padding(12)
    return _case(
        "modifier_list_scroll_style_contract",
        "modifier",
        view,
        required_types=[
            "vstack",
            "list",
            "scroll_view",
            "button",
            "toggle",
            "picker",
            "gauge",
            "progress_view",
            "date_picker",
            "text",
        ],
        required_modifiers=[
            "badge",
            "button_style",
            "container_relative_frame",
            "content_margins",
            "date_picker_style",
            "default_scroll_anchor",
            "frame",
            "gauge_style",
            "list_row_background",
            "list_row_insets",
            "list_row_separator",
            "list_section_separator",
            "list_style",
            "picker_style",
            "progress_view_style",
            "refreshable",
            "scroll_clip_disabled",
            "scroll_content_background",
            "scroll_edge_effect_hidden",
            "scroll_edge_effect_style",
            "scroll_position",
            "on_scroll_geometry_change",
            "on_scroll_phase_change",
            "on_scroll_visibility_change",
            "scroll_target_behavior",
            "scroll_target_layout",
            "scroll_transition",
            "swipe_actions",
            "toggle_style",
        ],
        expected_props=[
            {"type": "text", "prop": "content", "equals_string": "Styled row"},
            {"type": "gauge", "prop": "value", "equals_number": 0.4},
        ],
        forbid_renderer_fallback=False,
        notes="Contract-locks list, scroll, style, and row action modifiers.",
    )


CASE_BUILDERS = (
    _text_media_case,
    _rich_text_case,
    _button_case,
    _text_field_case,
    _text_input_family_case,
    _selection_case,
    _core_controls_case,
    _picker_family_case,
    _system_controls_case,
    _layout_case,
    _scroll_reader_case,
    _navigation_list_case,
    _navigation_tabs_case,
    _collections_case,
    _presentation_case,
    _map_case,
    _web_async_image_case,
    _video_case,
    _chart_case,
    _canvas_case,
    _drawing_shapes_case,
    _toolbar_case,
    _modifier_text_appearance_case,
    _modifier_layout_animation_case,
    _modifier_interaction_keyboard_case,
    _modifier_navigation_presentation_case,
    _modifier_list_scroll_style_case,
)


def _coverage(cases: list[dict[str, Any]]) -> dict[str, Any]:
    all_view_types = [spec.bridge_type for spec in VIEW_SPECS]
    all_modifier_types = sorted(MODIFIER_RENDER_DOMAIN_BY_NAME)
    covered_view_types = sorted(
        {view_type for case in cases for view_type in case["summary"]["types"]}
    )
    covered_modifier_types = sorted(
        {modifier for case in cases for modifier in case["summary"]["modifiers"]}
    )
    return {
        "all_view_type_count": len(all_view_types),
        "all_view_types": all_view_types,
        "covered_view_type_count": len(covered_view_types),
        "covered_view_types": covered_view_types,
        "missing_view_types": sorted(set(all_view_types) - set(covered_view_types)),
        "all_modifier_type_count": len(all_modifier_types),
        "all_modifier_types": all_modifier_types,
        "covered_modifier_type_count": len(covered_modifier_types),
        "covered_modifier_types": covered_modifier_types,
        "missing_modifier_types": sorted(set(all_modifier_types) - set(covered_modifier_types)),
    }


def build_payload() -> dict[str, Any]:
    cases = [builder() for builder in CASE_BUILDERS]
    coverage = _coverage(cases)
    return {
        "schema": SCHEMA,
        "source_schema": SOURCE_SCHEMA,
        "case_count": len(cases),
        "cases": cases,
        "coverage": coverage,
        "failures": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write",
        action="store_true",
        help="write the generated payload to the checked-in Swift fixture",
    )
    args = parser.parse_args()
    rendered = json.dumps(build_payload(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.write:
        FIXTURE_PATH.write_text(rendered, encoding="utf-8")
        print(f"wrote {FIXTURE_PATH}")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
