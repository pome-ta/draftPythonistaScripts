"""Canonical AppUI contract registry.

R1 makes this module and ``appui_public_contract.pyi`` the only authored
AppUI contract inputs.  The public stub, JSON projections, Swift registry,
documentation/Agent indexes, and contract fixtures are generated from that
schema family.  Runtime wrappers still live in ``appui_impl_views`` during
the migration, but they must validate against this registry.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping
import zlib

import aurora as _aurora


SCHEMA_VERSION = 5


def _stable_id(namespace: str, key: str) -> int:
    """Return a stable positive 31-bit id for generated runtime contracts."""
    body = f"appui:{namespace}:{key}".encode("utf-8")
    return zlib.crc32(body) & 0x7FFFFFFF


@dataclass(frozen=True)
class SlotSpec:
    """A typed Aurora/C property slot exposed by a view or modifier."""

    name: str
    prop_id: int
    value_type: str
    attr: str | None = None
    python_descriptor: bool = True


@dataclass(frozen=True)
class ContractAuthoritySpec:
    """Authored inputs and generated outputs for the R1 schema family."""

    registry_source: str
    public_signature_source: str
    generated_stub: str
    supporting_inputs: tuple[str, ...]
    generated_outputs: tuple[str, ...]


CONTRACT_AUTHORITY = ContractAuthoritySpec(
    registry_source="pyboot/appui_schema.py",
    public_signature_source="pyboot/appui_public_contract.pyi",
    generated_stub="pyboot/appui.pyi",
    supporting_inputs=(
        "pyboot/swiftui_sdk_catalog.json",
        "pyboot/appui_native_semantics.json",
        "pyboot/miniapp_capability_contract.json",
    ),
    generated_outputs=(
        "pyboot/appui.pyi",
        "pyboot/appui_native_contract.json",
        "pyboot/appui_schema_contract.json",
        "pyboot/appui_api_schema.json",
        "pyboot/appui_contract_fixtures.json",
        "pyboot/appui_agent_index.json",
        "docs/schemas/appui_api_schema.json",
        "pythonide/Integrations/AppUIRenderer/AppUISchemaRegistry.generated.swift",
        "pyboot/appui_contract_bundle.json",
    ),
)
PUBLIC_CONTRACT_SOURCE = CONTRACT_AUTHORITY.public_signature_source
PUBLIC_STUB_OUTPUT = CONTRACT_AUTHORITY.generated_stub


@dataclass(frozen=True)
class BudgetSpec:
    """Resource ceilings declared by the contract, even when unspecified."""

    max_items: int | None = None
    max_bytes: int | None = None
    timeout_seconds: float | None = None
    status: str = "unspecified"


@dataclass(frozen=True)
class ResourceSpec:
    """Capability, lease, ownership, and cancellation requirements."""

    capabilities_all: tuple[str, ...] = ()
    capabilities_any: tuple[str, ...] = ()
    file_access: tuple[str, ...] = ()
    network_schemes: tuple[str, ...] = ()
    owner_scope: str = "none"
    cancellation: str = "not_applicable"
    budget: BudgetSpec = BudgetSpec()
    authority_rules: tuple[Mapping[str, object], ...] = ()


@dataclass(frozen=True)
class DocumentationSpec:
    """Schema-owned user and Agent discovery metadata."""

    summary: str
    example: str
    agent_hints: tuple[str, ...] = ()


@dataclass(frozen=True)
class BehaviorSpec:
    """Behavioral contract layered on top of the canonical Python signature."""

    validations: Mapping[str, Mapping[str, object]]
    events: Mapping[str, Mapping[str, object]]
    resources: ResourceSpec
    errors: tuple[str, ...]
    docs: DocumentationSpec
    fixtures: tuple[str, ...]


@dataclass(frozen=True)
class ViewSpec:
    """Schema entry for a public AppUI view class."""

    public_name: str
    bridge_type: str
    domain: str
    semantic_domain: str = "generic"
    aurora_slots: tuple[SlotSpec, ...] = ()
    auto_register: bool = False

    @property
    def type_id(self) -> int:
        return _stable_id("view", self.bridge_type)


@dataclass(frozen=True)
class ModifierSpec:
    """Schema entry for every public AppUI modifier route.

    ``aurora_slots`` is intentionally empty for structural, semantic-operation
    and static modifiers.  A stable ``modifier_id`` still gives every route a
    typed identity instead of falling back to an untyped string-only bucket.
    """

    name: str
    modifier_id: int
    domain: str
    aurora_slots: tuple[SlotSpec, ...] = ()
    affects_layout: bool = False


# Swift route expressions are contract data, not generator implementation
# details.  Moving them here means a view cannot be added to the public schema
# without also declaring exactly how the generated registry dispatches it.
SWIFT_RENDERERS_BY_BRIDGE_TYPE: Mapping[str, str] = {
    "text": "AnyView(renderText())",
    "label": "AnyView(renderLabel())",
    "image": "renderImage()",
    "async_image": "AnyView(renderAsyncImage())",
    "button": "AnyView(renderButton())",
    "close_button": "AnyView(renderCloseButton())",
    "text_field": "AnyView(BindableTextField(node: node))",
    "secure_field": "AnyView(BindableSecureField(node: node))",
    "text_editor": "AnyView(BindableTextEditor(node: node))",
    "toggle": "AnyView(BindableToggle(node: node))",
    "slider": "AnyView(BindableSlider(node: node))",
    "stepper": "AnyView(BindableStepper(node: node))",
    "picker": "AnyView(BindablePicker(node: node))",
    "date_picker": "AnyView(BindableDatePicker(node: node))",
    "color_picker": "AnyView(BindableColorPicker(node: node))",
    "search_field": "AnyView(BindableSearchField(node: node))",
    "menu": "AnyView(renderMenu())",
    "vstack": "AnyView(renderVStack())",
    "hstack": "AnyView(renderHStack())",
    "zstack": "AnyView(renderZStack())",
    "lazy_vstack": "AnyView(renderLazyVStack())",
    "lazy_hstack": "AnyView(renderLazyHStack())",
    "scroll_view": "AnyView(renderScrollView())",
    "scroll_view_reader": "AnyView(renderScrollViewReader())",
    "spacer": "AnyView(renderSpacer())",
    "divider": "AnyView(SwiftUI.Divider())",
    "lazy_vgrid": "AnyView(renderLazyVGrid())",
    "lazy_hgrid": "AnyView(renderLazyHGrid())",
    "navigation_stack": "AnyView(BindableNavigationStack(node: node))",
    "navigation_link": "AnyView(renderNavigationLink())",
    "tab_view": "AnyView(BindableTabView(node: node))",
    "tab": "AnyView(renderTab())",
    "list": "AnyView(renderList())",
    "for_each": "AnyView(renderForEach())",
    "form": "AnyView(renderForm())",
    "section": "AnyView(renderSection())",
    "group_box": "AnyView(renderGroupBox())",
    "disclosure_group": "AnyView(BindableDisclosureGroup(node: node))",
    "progress_view": "AnyView(renderProgressView())",
    "link": "AnyView(renderLink())",
    "map_view": "AnyView(BindableMap(node: node))",
    "gauge": "AnyView(renderGauge())",
    "share_link": "AnyView(renderShareLink())",
    "toolbar_item": "AnyView(renderToolbarItemContent())",
    "toolbar_spacer": "AnyView(EmptyView())",
    "geometry_reader": "AnyView(renderGeometryReader())",
    "environment_reader": "AnyView(AppUIEnvironmentReader(node: node, depth: depth))",
    "chart": "renderChart()",
    "canvas": "AnyView(renderCanvas())",
    "web_view": "AnyView(renderWebView())",
    "rectangle": "renderShape(Rectangle())",
    "rounded_rectangle": "renderShape(RoundedRectangle(cornerRadius: node.num(.cornerRadius) ?? 10))",
    "circle": "renderShape(Circle())",
    "capsule": "renderShape(Capsule())",
    "ellipse": "renderShape(SwiftUI.Ellipse())",
    "color": "AnyView(renderColor())",
    "grid": "renderGrid()",
    "grid_row": "renderGridRow()",
    "labeled_content": "renderLabeledContent()",
    "view_that_fits": "renderViewThatFits()",
    "timeline_view": "renderTimelineView()",
    "photo_picker": "AnyView(BindablePhotoPicker(node: node))",
    "camera_picker": "AnyView(BindableCameraPicker(node: node))",
    "file_importer": "AnyView(BindableFileImporter(node: node))",
    "segmented_control": "AnyView(BindableSegmentedControl(node: node))",
    "content_unavailable_view": "AnyView(renderContentUnavailableView())",
    "video_player": "AnyView(renderVideoPlayer())",
    "inline_picker": "AnyView(BindableInlinePicker(node: node))",
    "wheel_picker": "AnyView(BindableWheelPicker(node: node))",
    "control_group": "AnyView(renderControlGroup())",
    "text_field_link": "AnyView(renderTextFieldLink())",
    "rename_button": "AnyView(renderRenameButton())",
    "edit_button": "AnyView(EditButton())",
    "sign_in_with_apple": "AnyView(renderSignInWithApple())",
    "table": "AnyView(renderTable())",
    "group": "AnyView(renderGroup())",
    "path": "AnyView(renderPath())",
    "attributed_text": "AnyView(renderAttributedText())",
    "refreshable": "renderRefreshableView()",
    "swipe_actions": "renderSwipeActionsView()",
    "popover": "renderStandaloneModifierNode()",
    "alert": "renderStandaloneModifierNode()",
    "confirmation_dialog": "renderStandaloneModifierNode()",
    "badge": "renderStandaloneModifierNode()",
    "overlay": "renderStandaloneModifierNode()",
    "safe_area_inset": "renderStandaloneModifierNode()",
}

SWIFT_RENDERERS_REQUIRING_IOS: Mapping[str, tuple[str, str]] = {
    "multi_date_picker": ("16.0", "AnyView(BindableMultiDatePicker(node: node))"),
    "paste_button": ("16.0", "AnyView(renderPasteButton())"),
    "navigation_split_view": ("16.0", "AnyView(renderNavigationSplitView())"),
}


def _docs(summary: str, example: str, *hints: str) -> DocumentationSpec:
    return DocumentationSpec(summary=summary, example=example, agent_hints=tuple(hints))


def _binding_view_behavior(
    summary: str,
    example: str,
    validations: Mapping[str, Mapping[str, object]],
    events: Mapping[str, Mapping[str, object]],
    *hints: str,
) -> BehaviorSpec:
    """Build the shared revisioned two-way input contract."""
    return BehaviorSpec(
        validations=validations,
        events=events,
        resources=ResourceSpec(owner_scope="view"),
        errors=(
            "binding_rejected",
            "binding_stale_revision",
            "binding_codec_failed",
        ),
        docs=_docs(
            summary,
            example,
            "Binding proposals are revision checked and return a canonical receipt.",
            "The legacy scalar plus on_change form remains supported.",
            *hints,
        ),
        fixtures=(example,),
    )


# Explicit contracts for representative simple, binding, media, semantic, and
# protected-resource APIs.  The generator supplies conservative typed defaults
# for every remaining public view/modifier and records unspecified budgets as
# such instead of silently inventing guarantees.
VIEW_BEHAVIOR_OVERRIDES: Mapping[str, BehaviorSpec] = {
    "Text": BehaviorSpec(
        validations={"content": {"kind": "string_or_dynamic"}},
        events={},
        resources=ResourceSpec(owner_scope="view"),
        errors=(),
        docs=_docs("Render text from a static or state-backed value.", 'Text("Hello")', "Prefer for short labels and status text."),
        fixtures=('Text("Hello")',),
    ),
    "AttributedText": BehaviorSpec(
        validations={
            "spans": {
                "kind": "sequence",
                "items": "AttributedSpan_or_legacy_mapping",
                "max_items": 4096,
            },
        },
        events={},
        resources=ResourceSpec(
            owner_scope="view",
            budget=BudgetSpec(max_items=4096, max_bytes=4 * 1024 * 1024),
        ),
        errors=("invalid_sequence", "invalid_span", "budget_exceeded"),
        docs=_docs(
            "Render validated rich-text spans.",
            "AttributedText([AttributedSpan('Hello', bold=True)])",
            "Legacy span dictionaries remain accepted.",
        ),
        fixtures=("AttributedText([AttributedSpan('Hello', bold=True)])",),
    ),
    "TextField": _binding_view_behavior(
        "Edit a single-line string through a revisioned Binding or callback.",
        "TextField('Name', text=State(name='').bind.name)",
        {"text": {"kind": "string_or_binding"}},
        {
            "on_change": {"payload": "str", "delivery": "coalescible"},
            "on_submit": {"payload": "str", "delivery": "discrete"},
        },
        "IME marked text is never overwritten by an external rebuild.",
    ),
    "SecureField": _binding_view_behavior(
        "Edit a protected single-line string through a Binding or callback.",
        "SecureField('Password', text=State(password='').bind.password)",
        {"text": {"kind": "string_or_binding"}},
        {
            "on_change": {"payload": "str", "delivery": "coalescible"},
            "on_submit": {"payload": "str", "delivery": "discrete"},
        },
        "IME marked text is never overwritten by an external rebuild.",
    ),
    "TextEditor": _binding_view_behavior(
        "Edit text, selection, and find presentation with independent bindings.",
        "TextEditor(State(text='').bind.text)",
        {
            "text": {"kind": "string_or_binding"},
            "selection": {"kind": "utf16_selection_or_binding"},
            "find_presented": {"kind": "bool_or_binding"},
        },
        {
            "on_change": {"payload": "str", "delivery": "coalescible"},
            "on_selection_change": {"payload": "utf16_range", "delivery": "coalescible"},
            "on_find_presented_change": {"payload": "bool", "delivery": "discrete"},
        },
        "Selection start/end values are UTF-16 offsets, matching NSRange.",
    ),
    "SearchField": _binding_view_behavior(
        "Edit standalone search text through a Binding or callback.",
        "SearchField(text=State(query='').bind.query)",
        {"text": {"kind": "string_or_binding"}},
        {
            "on_change": {"payload": "str", "delivery": "coalescible"},
            "on_submit": {"payload": "str", "delivery": "discrete"},
        },
    ),
    "Toggle": _binding_view_behavior(
        "Edit a Boolean value through a revisioned Binding or callback.",
        "Toggle('Enabled', is_on=State(enabled=False).bind.enabled)",
        {"is_on": {"kind": "bool_or_binding"}},
        {"on_change": {"payload": "bool", "delivery": "discrete"}},
    ),
    "Slider": BehaviorSpec(
        validations={
            "value": {"kind": "finite_number_or_binding"},
            "minimum": {"kind": "finite_number"},
            "maximum": {"kind": "finite_number"},
            "step": {"kind": "optional_positive_finite_number"},
            "$relations": {"ordered": ["minimum", "maximum"]},
        },
        events={"on_change": {"payload": "float", "delivery": "coalescible"}},
        resources=ResourceSpec(owner_scope="view"),
        errors=(
            "invalid_range", "invalid_step", "binding_rejected",
            "binding_stale_revision", "binding_codec_failed",
        ),
        docs=_docs("Bind or report a finite value inside an ordered range.", "Slider(value=0.5, minimum=0, maximum=1)", "Use Binding for two-way state when available."),
        fixtures=("Slider(value=0.5, minimum=0, maximum=1)",),
    ),
    "Stepper": _binding_view_behavior(
        "Increment or decrement an integer Binding inside a bounded range.",
        "Stepper('Count', value=State(count=0).bind.count)",
        {
            "value": {"kind": "integer_or_binding"},
            "minimum": {"kind": "integer"},
            "maximum": {"kind": "integer"},
            "step": {"kind": "positive_integer"},
        },
        {"on_change": {"payload": "int", "delivery": "discrete"}},
    ),
    "Picker": _binding_view_behavior(
        "Select one option through a Binding or callback.",
        "Picker('Color', selection=State(color='red').bind.color, options=[Option('red', 'red', 'Red')])",
        {
            "selection": {"kind": "json_value_or_binding"},
            "options": {"kind": "sequence", "items": "Option_or_legacy_scalar"},
        },
        {"on_change": {"payload": "json_value", "delivery": "discrete"}},
        "Option identity, callback value, and displayed label are independent.",
    ),
    "SegmentedControl": _binding_view_behavior(
        "Select one segment through a Binding or callback.",
        "SegmentedControl(['A', 'B'], selection=State(tab='A').bind.tab)",
        {
            "selection": {"kind": "json_value_or_binding"},
            "options": {"kind": "sequence", "items": "Option_or_legacy_scalar"},
        },
        {"on_change": {"payload": "json_value", "delivery": "discrete"}},
    ),
    "InlinePickerStyle": _binding_view_behavior(
        "Select one inline option through a Binding or callback.",
        "InlinePickerStyle(['A'], selection=State(choice='A').bind.choice)",
        {
            "selection": {"kind": "json_value_or_binding"},
            "options": {"kind": "sequence", "items": "Option_or_legacy_scalar"},
        },
        {"on_change": {"payload": "json_value", "delivery": "discrete"}},
    ),
    "WheelPicker": _binding_view_behavior(
        "Select one wheel option through a Binding or callback.",
        "WheelPicker(['A'], selection=State(choice='A').bind.choice)",
        {
            "selection": {"kind": "json_value_or_binding"},
            "options": {"kind": "sequence", "items": "Option_or_legacy_scalar"},
        },
        {"on_change": {"payload": "json_value", "delivery": "discrete"}},
    ),
    "ScrollView": BehaviorSpec(
        validations={
            "axes": {
                "kind": "enum",
                "values": ["vertical", "horizontal", "both"],
            },
            "shows_indicators": {"kind": "bool"},
        },
        events={},
        resources=ResourceSpec(owner_scope="view"),
        errors=("invalid_scroll_axes",),
        docs=_docs(
            "Render a scroll container with a validated axis set.",
            "ScrollView(content=rows, axes='vertical')",
            "Keyboard dismissal is opt-in through scroll_dismisses_keyboard().",
        ),
        fixtures=("ScrollView(content=[], axes='vertical')",),
    ),
    "ScrollViewReader": BehaviorSpec(
        validations={
            "axes": {
                "kind": "enum",
                "values": ["vertical", "horizontal", "both"],
            },
            "scroll_to": {"kind": "optional_stable_id"},
            "anchor": {"kind": "scroll_anchor"},
        },
        events={},
        resources=ResourceSpec(owner_scope="view"),
        errors=("invalid_scroll_axes", "invalid_scroll_anchor"),
        docs=_docs(
            "Scroll to a stable child identity with a validated anchor.",
            "ScrollViewReader(rows, scroll_to='row-42', anchor='center')",
            "A declarative scroll_to value is consumed once per changed target.",
        ),
        fixtures=("ScrollViewReader(content=[], anchor='top')",),
    ),
    "NavigationStack": BehaviorSpec(
        validations={
            "path": {"kind": "optional_navigation_path"},
            "destinations": {"kind": "tagged_destination_mapping"},
        },
        events={
            "on_pop": {
                "payload": "{count: int, remaining_route_ids: list[str], revision: int}",
                "delivery": "discrete",
            },
        },
        resources=ResourceSpec(owner_scope="view"),
        errors=("invalid_route", "stale_native_pop", "unknown_destination"),
        docs=_docs(
            "Render a route-identity-based navigation stack with restorable paths.",
            "NavigationStack(root=home, path=NavigationPath())",
            "Interactive pops are accepted only against the route revision that initiated them.",
            "Use NavigationPath.snapshot()/restore() for bounded JSON-safe restoration.",
        ),
        fixtures=("NavigationStack(content=Text('Home'), path=NavigationPath())",),
    ),
    "Menu": BehaviorSpec(
        validations={
            "content": {
                "kind": "action_node_sequence",
                "max_items": 64,
            },
        },
        events={
            "action": {"payload": "None", "delivery": "discrete"},
            "on_dismiss": {"payload": "None", "delivery": "terminal"},
        },
        resources=ResourceSpec(owner_scope="callback_generation"),
        errors=("invalid_action", "stale_callback"),
        docs=_docs(
            "Render complete action nodes without discarding their modifiers.",
            "Menu('More', [Button('Rename', action=rename)])",
        ),
        fixtures=("Menu('More', content=[Button('Open')])",),
    ),
    "LazyVGrid": BehaviorSpec(
        validations={
            "columns": {
                "kind": "sequence",
                "items": "GridItem_or_legacy_mapping",
                "max_items_after_expansion": 256,
            },
            "spacing": {"kind": "optional_non_negative_finite_number"},
        },
        events={},
        resources=ResourceSpec(
            owner_scope="view", budget=BudgetSpec(max_items=256)
        ),
        errors=("invalid_grid_item", "budget_exceeded"),
        docs=_docs(
            "Render a lazy vertical grid from typed or legacy grid items.",
            "LazyVGrid(columns=[GridItem.adaptive(120)], content=items)",
            "Legacy grid_item(), flexible(), fixed(), and adaptive() dictionaries remain accepted.",
        ),
        fixtures=("LazyVGrid(columns=[GridItem.adaptive(120)], content=[])",),
    ),
    "LazyHGrid": BehaviorSpec(
        validations={
            "rows": {
                "kind": "sequence",
                "items": "GridItem_or_legacy_mapping",
                "max_items_after_expansion": 256,
            },
            "spacing": {"kind": "optional_non_negative_finite_number"},
        },
        events={},
        resources=ResourceSpec(
            owner_scope="view", budget=BudgetSpec(max_items=256)
        ),
        errors=("invalid_grid_item", "budget_exceeded"),
        docs=_docs(
            "Render a lazy horizontal grid from typed or legacy grid items.",
            "LazyHGrid(rows=[GridItem.fixed(44)], content=items)",
        ),
        fixtures=("LazyHGrid(rows=[GridItem.fixed(44)], content=[])",),
    ),
    "Table": BehaviorSpec(
        validations={
            "data": {"kind": "sequence", "max_items": 5000},
            "columns": {
                "kind": "sequence",
                "items": "TableColumn_or_legacy_mapping",
                "unique_by": "id",
                "max_items": 256,
            },
        },
        events={"on_select": {"payload": "json_object", "delivery": "discrete"}},
        resources=ResourceSpec(
            owner_scope="view",
            budget=BudgetSpec(max_items=5000, max_bytes=12 * 1024 * 1024),
        ),
        errors=("invalid_sequence", "duplicate_column_id", "budget_exceeded"),
        docs=_docs(
            "Render a table with stable column identity and scalar cell formatting.",
            "Table(data=rows, columns=[TableColumn('name', 'Name')])",
            "Legacy column dictionaries remain accepted.",
        ),
        fixtures=("Table(data=[], columns=[TableColumn('name', 'Name')])",),
    ),
    "DatePicker": _binding_view_behavior(
        "Select an ISO-8601 date through a Binding or callback.",
        "DatePicker(selection=State(date='2026-08-04').bind.date)",
        {"selection": {"kind": "iso8601_string_or_binding"}},
        {"on_change": {"payload": "str", "delivery": "discrete"}},
    ),
    "MultiDatePicker": _binding_view_behavior(
        "Select multiple ISO date strings through a Binding or callback.",
        "MultiDatePicker(selection=State(dates=[]).bind.dates)",
        {"selection": {"kind": "date_sequence_or_binding"}},
        {"on_change": {"payload": "Sequence[str]", "delivery": "discrete"}},
    ),
    "ColorPicker": _binding_view_behavior(
        "Select a color string through a Binding or callback.",
        "ColorPicker(selection=State(color='#FF0000').bind.color)",
        {"selection": {"kind": "color_or_binding"}},
        {"on_change": {"payload": "str", "delivery": "discrete"}},
    ),
    "TabView": BehaviorSpec(
        validations={
            "tabs": {
                "kind": "bounded_sequence",
                "items": "Tab_or_legacy_tab",
                "max_items": 64,
                "unique_by": "tag",
            },
            "selection": {
                "kind": "string_or_integer_or_binding",
                "member_of": "tab_tags",
            },
        },
        events={
            "on_change": {
                "payload": "Union[int, str]",
                "delivery": "discrete",
            }
        },
        resources=ResourceSpec(owner_scope="view"),
        errors=(
            "duplicate_tab_tag", "invalid_tab", "selection_not_found",
            "binding_rejected", "binding_stale_revision", "binding_codec_failed",
        ),
        docs=_docs(
            "Coordinate native tab selection using stable, unique string or integer tags.",
            "TabView(tabs=[Tab('Home', tag=0)], selection=State(tab=0).bind.tab)",
            "Tabs without an explicit tag receive a stable compatibility tag by position.",
        ),
        fixtures=("TabView(tabs=[Tab('Home', tag=0)])",),
    ),
    "Tab": BehaviorSpec(
        validations={
            "tag": {"kind": "optional_string_or_integer"},
            "badge": {"kind": "optional_integer_or_string"},
            "role": {"kind": "optional_enum", "values": ["search"]},
            "key": {"kind": "optional_stable_id"},
        },
        events={},
        resources=ResourceSpec(owner_scope="view"),
        errors=("invalid_tab_tag", "invalid_tab_badge", "invalid_tab_role"),
        docs=_docs(
            "Declare a stable tab identity, native label, and integer or text badge.",
            "Tab('Inbox', system_image='tray', badge='New', tag=0)",
        ),
        fixtures=("Tab('Home', tag=0)",),
    ),
    "NavigationSplitView": _binding_view_behavior(
        "Coordinate system-driven split-view visibility with a Binding.",
        "NavigationSplitView(column_visibility=State(column='all').bind.column)",
        {"column_visibility": {"kind": "split_visibility_or_binding"}},
        {"on_change": {"payload": "str", "delivery": "discrete"}},
    ),
    "List": BehaviorSpec(
        validations={
            "selection": {"kind": "list_selection_or_binding"},
            "edit_mode": {
                "kind": "optional_enum_or_bool",
                "values": ["automatic", "active", "inactive"],
            },
        },
        events={"on_change": {"payload": "str_or_sequence", "delivery": "discrete"}},
        resources=ResourceSpec(owner_scope="view"),
        errors=(
            "invalid_edit_mode", "binding_rejected",
            "binding_stale_revision", "binding_codec_failed",
        ),
        docs=_docs(
            "Coordinate native list selection and explicit edit mode.",
            "List([], selection=State(selected=[]).bind.selected, edit_mode='active')",
            "ForEach rows provide their own delete and move operations.",
        ),
        fixtures=("List([], edit_mode='automatic')",),
    ),
    "ForEach": BehaviorSpec(
        validations={
            "data": {"kind": "snapshot_iterable", "max_items": 10000},
            "row_builder": {"kind": "optional_view_builder"},
            "key": {"kind": "optional_identity_resolver"},
            "edit_actions": {
                "kind": "enum_sequence",
                "values": ["delete", "move", "insert"],
                "max_items": 8,
            },
        },
        events={
            "on_delete": {
                "payload": "{indexes: list[int], keys: list[str]}",
                "delivery": "discrete",
            },
            "on_move": {
                "payload": "{from: list[int], to: int}",
                "delivery": "discrete",
            },
        },
        resources=ResourceSpec(
            owner_scope="view",
            budget=BudgetSpec(max_items=10000, status="enforced"),
        ),
        errors=(
            "invalid_sequence", "invalid_row_builder", "missing_identity",
            "duplicate_identity", "budget_exceeded",
        ),
        docs=_docs(
            "Build bounded rows whose identity survives insertion, deletion, and movement.",
            "ForEach(items, row_builder=row, key=lambda item: item['id'])",
            "One-shot iterators are snapshotted once; key is strongly recommended for mutable collections.",
            "on_delete receives both source indexes and the corresponding stable keys.",
        ),
        fixtures=("ForEach([], row_builder=lambda item: Text(str(item)))",),
    ),
    "SwipeActions": BehaviorSpec(
        validations={
            "content": {"kind": "view", "required": True},
            "leading": {"kind": "action_node_sequence", "max_items": 64},
            "trailing": {"kind": "action_node_sequence", "max_items": 64},
        },
        events={"action": {"payload": "None", "delivery": "discrete"}},
        resources=ResourceSpec(owner_scope="callback_generation"),
        errors=("missing_content", "invalid_action", "stale_callback"),
        docs=_docs(
            "Attach complete, modifier-preserving swipe action nodes to a row.",
            "SwipeActions(content=row, trailing=[Action('Delete', remove)])",
            "Compatibility mode renders a visible diagnostic placeholder when content is missing; strict mode rejects it.",
        ),
        fixtures=("SwipeActions(content=Text('Row'), trailing=[Action('Delete')])",),
    ),
    "Alert": BehaviorSpec(
        validations={
            "is_presented": {"kind": "bool_or_binding"},
            "actions": {"kind": "action_node_sequence", "max_items": 64},
        },
        events={
            "action": {"payload": "None", "delivery": "discrete"},
            "on_dismiss": {"payload": "None", "delivery": "terminal"},
        },
        resources=ResourceSpec(owner_scope="presentation_generation"),
        errors=("invalid_action", "presentation_rejected"),
        docs=_docs(
            "Render a standalone native alert with complete action nodes.",
            "Alert('Info', is_presented=True, actions=[Action('OK')])",
        ),
        fixtures=("Alert('Info', actions=[Action('OK')])",),
    ),
    "ConfirmationDialog": BehaviorSpec(
        validations={
            "is_presented": {"kind": "bool_or_binding"},
            "actions": {"kind": "action_node_sequence", "max_items": 64},
        },
        events={
            "action": {"payload": "None", "delivery": "discrete"},
            "on_dismiss": {"payload": "None", "delivery": "terminal"},
        },
        resources=ResourceSpec(owner_scope="presentation_generation"),
        errors=("invalid_action", "presentation_rejected"),
        docs=_docs(
            "Render a standalone confirmation dialog with complete action nodes.",
            "ConfirmationDialog('Choose', actions=[Action('Cancel', role='cancel')])",
        ),
        fixtures=("ConfirmationDialog('Choose', actions=[Action('Cancel')])",),
    ),
    "Popover": BehaviorSpec(
        validations={
            "is_presented": {"kind": "bool_or_binding"},
            "content": {
                "kind": "view_or_lazy_view_builder",
                "sequence": True,
                "max_items": 64,
            },
            "trigger": {"kind": "optional_view"},
        },
        events={"on_dismiss": {"payload": "None", "delivery": "terminal"}},
        resources=ResourceSpec(
            owner_scope="presentation_generation",
            cancellation="on_dismiss_or_run_teardown",
        ),
        errors=("missing_content", "presentation_rejected", "binding_rejected"),
        docs=_docs(
            "Render an adaptive standalone popover with generation-owned lazy content.",
            "Popover(is_presented=False, content=lambda: Text('Details'))",
        ),
        fixtures=("Popover(is_presented=False, content=Text('Details'))",),
    ),
    "DisclosureGroup": _binding_view_behavior(
        "Coordinate disclosure expansion with a Boolean Binding.",
        "DisclosureGroup('Details', is_expanded=State(open=False).bind.open)",
        {"is_expanded": {"kind": "bool_or_binding"}},
        {"on_change": {"payload": "bool", "delivery": "discrete"}},
    ),
    "MapView": _binding_view_behavior(
        "Coordinate map camera region and marker selection with bindings.",
        "MapView(region=State(region={}).bind.region)",
        {
            "region": {"kind": "map_region_or_binding"},
            "selection": {"kind": "optional_string_or_binding"},
        },
        {
            "on_region_change": {"payload": "map_region", "delivery": "coalescible"},
            "on_selection_change": {"payload": "Optional[str]", "delivery": "discrete"},
        },
    ),
    "Chart": BehaviorSpec(
        validations={
            "data": {
                "kind": "typed_mapping_sequence",
                "max_items": 10000,
            },
            "marks": {"kind": "optional_typed_chart_marks", "max_items": 32},
            "selection": {"kind": "chart_coordinate_or_binding"},
        },
        events={
            "on_selection_change": {"payload": "Any", "delivery": "coalescible"},
            "on_select": {"payload": "json_object", "delivery": "discrete"},
        },
        resources=ResourceSpec(
            owner_scope="view",
            budget=BudgetSpec(max_items=10000, status="enforced"),
        ),
        errors=(
            "invalid_chart_model", "budget_exceeded", "binding_rejected",
            "binding_stale_revision", "binding_codec_failed",
        ),
        docs=_docs(
            "Render a bounded typed chart model with optional native selection.",
            "Chart(data=[], selection=State(selection=None).bind.selection)",
        ),
        fixtures=("Chart(data=[])",),
    ),
    "Canvas": BehaviorSpec(
        validations={
            "width": {"kind": "finite_number", "minimum": 0, "maximum": 16384},
            "height": {"kind": "finite_number", "minimum": 0, "maximum": 16384},
            "commands": {"kind": "typed_canvas_commands", "max_items": 10000},
        },
        events={},
        resources=ResourceSpec(
            owner_scope="view",
            budget=BudgetSpec(max_items=10000, status="enforced"),
        ),
        errors=("invalid_canvas_command", "budget_exceeded"),
        docs=_docs(
            "Render bounded validated Canvas commands.",
            "Canvas(width=200, height=200, commands=[])",
            "Non-finite geometry and unknown operations are rejected before transport.",
        ),
        fixtures=("Canvas(commands=[])",),
    ),
    "Path": BehaviorSpec(
        validations={
            "commands": {"kind": "typed_path_commands", "max_items": 10000},
            "line_width": {
                "kind": "optional_finite_number",
                "minimum": 0,
                "maximum": 4096,
            },
        },
        events={},
        resources=ResourceSpec(
            owner_scope="view",
            budget=BudgetSpec(max_items=10000, status="enforced"),
        ),
        errors=("invalid_path_command", "budget_exceeded"),
        docs=_docs(
            "Render a bounded typed vector path while preserving legacy command arrays.",
            "Path(commands=[{'move': [0, 0]}, {'line': [10, 10]}])",
        ),
        fixtures=("Path(commands=[{'move': [0, 0]}])",),
    ),
    "AsyncImage": BehaviorSpec(
        validations={
            "url": {"kind": "legacy_authorized_media_source"},
            "source": {"kind": "typed_media_source"},
            "cache_key": {"kind": "optional_bounded_string", "max_utf8_bytes": 512},
            "cache_version": {"kind": "optional_bounded_string", "max_utf8_bytes": 256},
            "cache_policy": {"kind": "typed_cache_policy"},
            "reload_token": {"kind": "optional_bounded_string", "max_utf8_bytes": 256},
            "request_headers": {"kind": "bounded_http_headers"},
            "target_size": {"kind": "bounded_image_target_size", "max_pixels": 40000000},
            "budget": {"kind": "tightening_resource_budget"},
        },
        events={
            "on_success": {"payload": "None", "delivery": "terminal"},
            "on_failure": {"payload": "None", "delivery": "terminal"},
            "on_progress": {"payload": "Mapping[str, object]", "delivery": "coalescible"},
            "on_error_detail": {"payload": "AppUIError", "delivery": "terminal"},
            "on_result": {"payload": "OperationResult", "delivery": "terminal"},
        },
        resources=ResourceSpec(
            file_access=("read",),
            network_schemes=("https",),
            owner_scope="miniapp_run",
            cancellation="on_view_or_run_teardown",
            budget=BudgetSpec(
                max_items=8,
                max_bytes=32 * 1024 * 1024,
                timeout_seconds=60,
                status="enforced",
            ),
            authority_rules=(
                {"source_kind": "remote", "capabilities_all": ("network",)},
                {"source_kind": "file", "capabilities_all": ("file_system",), "file_access": ("read",)},
                {"source_kind": "asset", "capabilities_all": ()},
                {"source_kind": "data", "capabilities_all": ()},
            ),
        ),
        errors=(
            "unauthorized_source", "invalid_source", "network_failed",
            "http_status", "decode_failed", "cancelled", "timed_out",
            "budget_exceeded", "cache_miss",
        ),
        docs=_docs(
            "Load an authorized image with HTTP-correct, owner-scoped caching.",
            'AsyncImage(source=MediaSource.remote("https://example.com/image.png"), cache_key="avatar", cache_version="v2")',
            "Use MediaSource.file(FileResource(path)) for local files.",
            "cache_key is stable business identity; cache_version replaces older content.",
            "The default HTTP policy revalidates stale responses and can use bounded stale-if-error.",
        ),
        fixtures=('AsyncImage(url="https://example.com/image.png")',),
    ),
    "VideoPlayer": BehaviorSpec(
        validations={
            "url": {"kind": "legacy_authorized_media_source"},
            "source": {"kind": "typed_media_source"},
        },
        events={},
        resources=ResourceSpec(
            capabilities_all=("media",),
            file_access=("read",),
            network_schemes=("https", "http"),
            owner_scope="miniapp_run",
            cancellation="on_view_or_run_teardown",
            budget=BudgetSpec(status="implementation_defined"),
            authority_rules=(
                {"source_kind": "remote", "capabilities_all": ("network",)},
                {"source_kind": "file", "capabilities_all": ("file_system",), "file_access": ("read",)},
                {"source_kind": "asset", "capabilities_all": ()},
                {"source_kind": "data", "capabilities_all": ()},
            ),
        ),
        errors=("unauthorized_source", "playback_failed"),
        docs=_docs("Play an owner-scoped typed or legacy media source.", 'VideoPlayer(source=MediaSource.remote("https://example.com/video.mp4"))'),
        fixtures=('VideoPlayer(url="https://example.com/video.mp4")',),
    ),
    "ShareLink": BehaviorSpec(
        validations={
            "item": {"kind": "legacy_share_text_or_file"},
            "items": {"kind": "normalized_share_item_sequence"},
            "label": {"kind": "optional_view"},
        },
        events={},
        resources=ResourceSpec(
            capabilities_all=("external_navigation",),
            file_access=("read",),
            owner_scope="miniapp_run",
            cancellation="on_share_dismiss_or_run_teardown",
            authority_rules=(
                {"share_kind": "text", "capabilities_all": ()},
                {"share_kind": "url", "capabilities_all": ()},
                {"share_kind": "file", "capabilities_all": ("file_system",), "file_access": ("read",)},
            ),
        ),
        errors=("invalid_share_item", "unauthorized_file", "presentation_rejected"),
        docs=_docs("Share typed text, URL, or session-authorized files.", "ShareLink(items=[ShareItem.file(FileResource(path))])", "Plain item strings keep their compatibility behavior."),
        fixtures=("ShareLink(item='Hello')",),
    ),
    "PhotoPicker": BehaviorSpec(
        validations={"selection_limit": {"kind": "nonnegative_integer"}},
        events={"on_picked": {"payload": "Sequence[str]", "delivery": "terminal"}},
        resources=ResourceSpec(capabilities_all=("photos",), owner_scope="miniapp_run", cancellation="on_view_or_run_teardown"),
        errors=("permission_denied", "cancelled", "selection_failed"),
        docs=_docs("Present the system photo picker under Photos authority.", "PhotoPicker(on_picked=handle_images)"),
        fixtures=("PhotoPicker()",),
    ),
    "CameraPicker": BehaviorSpec(
        validations={"source": {"kind": "enum", "values": ["camera", "front"]}},
        events={"on_captured": {"payload": "str", "delivery": "terminal"}},
        resources=ResourceSpec(capabilities_all=("camera",), owner_scope="miniapp_run", cancellation="on_view_or_run_teardown"),
        errors=("permission_denied", "cancelled", "capture_failed"),
        docs=_docs("Capture media from an authorized camera source.", "CameraPicker(on_captured=handle_capture)"),
        fixtures=("CameraPicker()",),
    ),
    "FileImporter": BehaviorSpec(
        validations={"allowed_types": {"kind": "normalized_sequence"}},
        events={"on_picked": {"payload": "Sequence[str]", "delivery": "terminal"}},
        resources=ResourceSpec(capabilities_all=("file_system",), file_access=("import", "read"), owner_scope="miniapp_run", cancellation="on_view_or_run_teardown"),
        errors=("cancelled", "import_failed"),
        docs=_docs("Import user-selected files through the system picker.", "FileImporter(on_picked=handle_files)"),
        fixtures=("FileImporter()",),
    ),
    "WebView": BehaviorSpec(
        validations={
            "url": {"kind": "authorized_web_source"},
            "html": {"kind": "optional_bounded_html"},
            "allowed_hosts": {"kind": "bounded_network_host_policy"},
            "navigation_state": {"kind": "mapping_or_binding"},
            "command": {"kind": "typed_idempotent_web_command"},
            "budget": {"kind": "tightening_resource_budget"},
        },
        events={
            "on_navigation_change": {
                "payload": "Mapping[str, object]",
                "delivery": "coalescible",
            },
            "on_message": {"payload": "json_object", "delivery": "discrete"},
            "on_error": {"payload": "AppUIError", "delivery": "discrete"},
            "on_command_result": {"payload": "json_object", "delivery": "discrete"},
            "on_download": {"payload": "str", "delivery": "terminal"},
            "on_download_error": {"payload": "AppUIError", "delivery": "terminal"},
        },
        resources=ResourceSpec(
            capabilities_all=("network",),
            network_schemes=("https", "http"),
            owner_scope="miniapp_run",
            cancellation="on_view_or_run_teardown",
            budget=BudgetSpec(
                max_items=8,
                max_bytes=32 * 1024 * 1024,
                timeout_seconds=60,
                status="enforced",
            ),
        ),
        errors=(
            "navigation_denied", "load_failed", "download_failed",
            "cancelled", "timed_out", "budget_exceeded",
            "binding_rejected", "binding_stale_revision", "binding_codec_failed",
        ),
        docs=_docs(
            "Render authorized web or local HTML with policy, JS messages, and bounded downloads.",
            'WebView(url="https://example.com", budget=ResourceBudget(max_bytes=8_000_000))',
            "Download operations are cancelled with the view/run lease and never escape the declared host policy.",
        ),
        fixtures=('WebView(url="https://example.com")',),
    ),
}


RUNTIME_TYPE_CONTRACTS: Mapping[str, Mapping[str, object]] = {
    "BinaryField": {
        "schema": "pythonide.appui.binary-field.v1",
        "kinds": ("aurora_binary_field",),
        "fields": ("value", "prop_id"),
        "authority": "python_reactive_state_declaration",
        "identity": "reactive_state_field",
    },
    "StateValue": {
        "schema": "pythonide.appui.state-value.v1",
        "kinds": ("json_state_value",),
        "fields": ("value",),
        "authority": "python_reactive_state_declaration",
        "identity": "reactive_state_field",
    },
    "Option": {
        "schema": "pythonide.appui.option.v1",
        "kinds": ("selection_option",),
        "fields": ("id", "value", "label", "disabled"),
        "authority": "python_contract_value",
        "identity": "stable_option_id_separate_from_value_and_label",
    },
    "GridItem": {
        "schema": "pythonide.appui.grid-item.v1",
        "kinds": ("flexible", "fixed", "adaptive"),
        "fields": ("type", "minimum", "maximum", "count", "spacing", "alignment"),
        "authority": "python_contract_value",
        "identity": "ordered_grid_position",
    },
    "PresentationDetent": {
        "schema": "pythonide.appui.presentation-detent.v1",
        "kinds": ("medium", "large", "fraction", "height"),
        "fields": ("kind", "value"),
        "authority": "python_contract_value",
        "identity": "value",
    },
    "TableColumn": {
        "schema": "pythonide.appui.table-column.v1",
        "kinds": ("table_column",),
        "fields": ("id", "key", "title", "alignment", "width"),
        "authority": "python_contract_value",
        "identity": "stable_column_id_separate_from_title",
    },
    "AttributedSpan": {
        "schema": "pythonide.appui.attributed-span.v1",
        "kinds": ("text_span",),
        "fields": (
            "text", "font_size", "weight", "color", "italic", "bold",
            "strikethrough", "underline", "kern", "baseline_offset", "link",
        ),
        "authority": "python_contract_value",
        "identity": "ordered_span_position",
    },
    "Action": {
        "schema": "pythonide.appui.action.v1",
        "kinds": ("standard", "cancel", "destructive"),
        "fields": ("id", "title", "callback_id", "role", "system_image", "disabled"),
        "authority": "current_callback_generation",
        "identity": "explicit_id_or_structural_path",
    },
    "NavigationPath": {
        "schema": "pythonide.appui.navigation-path.v1",
        "kinds": ("route_snapshot",),
        "fields": ("schema", "revision", "routes"),
        "authority": "navigation_path_instance",
        "identity": "opaque_route_id_independent_from_serialized_index",
    },
    "ShapeStyle": {
        "schema": "pythonide.appui.shape-style.v1",
        "kinds": (
            "color", "linear_gradient", "radial_gradient", "angular_gradient",
            "material", "hierarchical",
        ),
        "fields": ("kind", "value", "colors", "geometry"),
        "authority": "python_contract_value",
        "identity": "value",
    },
    "Animation": {
        "schema": "pythonide.appui.animation.v1",
        "kinds": ("native_animation",),
        "fields": (
            "kind", "parameters", "delay", "speed", "repeat_count",
            "repeat_forever", "autoreverses", "respects_reduce_motion",
        ),
        "authority": "swiftui_animation_engine",
        "identity": "value",
    },
    "Transition": {
        "schema": "pythonide.appui.transition.v1",
        "kinds": ("native_transition",),
        "fields": ("kind", "parameters", "animation", "respects_reduce_motion"),
        "authority": "swiftui_transition_engine",
        "identity": "value",
    },
    "Gesture": {
        "schema": "pythonide.appui.gesture.v1",
        "kinds": ("tap", "long_press", "drag", "magnify", "rotate", "composed"),
        "fields": ("kind", "parameters", "callbacks", "children", "including"),
        "authority": "swiftui_gesture_engine_plus_current_callback_generation",
        "identity": "structural_path",
    },
    "TextSelection": {
        "schema": "pythonide.text-selection.v1",
        "kinds": ("utf16_range",),
        "fields": ("start", "end", "length", "unit"),
        "authority": "python_value_validated_against_native_nsrange",
        "identity": "value",
    },
    "ValueCodec": {
        "schema": "pythonide.value-codec.v1",
        "kinds": ("bidirectional_value_codec",),
        "fields": ("name", "decode", "encode", "validate"),
        "authority": "python_binding_contract",
        "identity": "declaration_owned",
    },
    "BindingResult": {
        "schema": "pythonide.binding-result.v1",
        "kinds": ("binding_acknowledgement",),
        "fields": (
            "status", "value", "canonical_value", "revision",
            "mutation_id", "error",
        ),
        "status_values": (
            "accepted", "canonicalized", "rejected", "stale", "error",
        ),
        "authority": "current_revisioned_binding_owner",
        "identity": "owner_scoped_binding_plus_mutation_id",
    },
    "PersistentState": {
        "schema": "pythonide.appui.state.v1",
        "kinds": ("versioned_persistent_state",),
        "fields": ("values", "state_schema_version"),
        "authority": "owner_scoped_state_storage",
        "identity": "stable_persist_key",
    },
    "SecureState": {
        "schema": "pythonide.appui.secure-state.v1",
        "kinds": ("keychain_backed_reactive_value",),
        "fields": ("key", "value"),
        "authority": "owner_namespaced_device_bound_keychain",
        "identity": "miniapp_owner_plus_key",
    },
    "AppUIError": {
        "schema": "pythonide.error.v1",
        "kinds": ("structured_error",),
        "fields": ("domain", "code", "message", "recoverable", "details"),
        "authority": "native_or_python_operation_boundary",
        "identity": "not_applicable",
    },
    "OperationResult": {
        "schema": "pythonide.operation.v1",
        "kinds": ("operation_result",),
        "fields": ("status", "value", "error", "partial"),
        "status_values": (
            "pending", "running", "succeeded", "failed", "cancelled",
            "timed_out", "budget_exceeded",
        ),
        "authority": "current_owner_operation_registry",
        "identity": "opaque_owner_scoped_operation_id",
    },
    "OperationHandle": {
        "schema": "pythonide.operation.v1",
        "kinds": ("operation_handle",),
        "fields": ("id", "status", "result", "cancel"),
        "authority": "current_owner_operation_registry",
        "identity": "opaque_owner_scoped_operation_id",
    },
    "CachePolicy": {
        "schema": "pythonide.cache-policy.v1",
        "kinds": ("http", "reload", "no_store", "cache_only", "immutable"),
        "fields": ("mode", "ttl", "stale_if_error"),
        "authority": "request_policy_clamped_by_native_budget",
        "identity": "separate_from_resource_and_business_identity",
    },
    "ResourceBudget": {
        "schema": "pythonide.resource-budget.v1",
        "kinds": ("operation_budget",),
        "fields": ("max_bytes", "timeout_seconds", "max_concurrent"),
        "authority": "caller_may_only_tighten_native_limits",
        "identity": "not_applicable",
    },
}


RESOURCE_TYPE_CONTRACTS: Mapping[str, Mapping[str, object]] = {
    "FileResource": {
        "schema": "pythonide.resource.v1",
        "kinds": ("file",),
        "fields": ("path", "access", "scope", "identity"),
        "access_values": ("read", "write", "read_write"),
        "scope_values": ("session",),
        "authority": "current_native_lease",
        "identity": "owner_qualified_sha256",
    },
    "MediaSource": {
        "schema": "pythonide.resource.v1",
        "kinds": ("remote", "file", "asset", "data"),
        "fields": ("kind", "scope", "identity"),
        "scope_values": ("session",),
        "authority": "per_kind_current_native_lease",
        "identity": "owner_qualified_sha256",
    },
    "ShareItem": {
        "schema": "pythonide.resource.v1",
        "kinds": ("text", "url", "file"),
        "fields": ("kind", "scope", "identity"),
        "scope_values": ("session",),
        "authority": "external_navigation_plus_per_kind_current_native_lease",
        "identity": "owner_qualified_sha256",
    },
}

VIEW_PARAMETER_ALIASES: Mapping[str, Mapping[str, str]] = {
    "TextField": {
        "autoCapitalization": "autocapitalization",
        "autocorrectionDisabled": "autocorrection_disabled",
        "onChange": "on_change",
        "onSubmit": "on_submit",
    },
    "Slider": {
        "min_value": "minimum",
        "max_value": "maximum",
        "minValue": "minimum",
        "maxValue": "maximum",
        "onChange": "on_change",
    },
    "PhotoPicker": {
        "selectionLimit": "selection_limit",
        "onPicked": "on_picked",
        "onError": "on_error",
    },
    "FileImporter": {
        "allowedTypes": "allowed_types",
        "allowsMultiple": "allows_multiple",
        "onPicked": "on_picked",
    },
}

MODIFIER_BEHAVIOR_OVERRIDES: Mapping[str, BehaviorSpec] = {
    "sheet": BehaviorSpec(
        validations={
            "is_presented": {"kind": "bool_or_binding"},
            "content": {"kind": "view_or_lazy_view_builder"},
            "detents": {
                "kind": "sequence_or_scalar",
                "items": "PresentationDetent_or_legacy_value",
                "max_items": 16,
            },
            "selected_detent": {"kind": "detent_or_binding"},
        },
        events={
            "on_dismiss": {"payload": "None", "delivery": "terminal"},
            "on_selected_detent_change": {
                "payload": "str",
                "delivery": "discrete",
            },
        },
        resources=ResourceSpec(owner_scope="presentation_generation", cancellation="on_dismiss_or_run_teardown"),
        errors=(
            "missing_content", "presentation_rejected", "binding_rejected",
        ),
        docs=_docs(
            "Present generation-owned modal content.",
            ".sheet(is_presented=state.bind.show, content=lambda: details())",
            "Callable content stays dormant while closed; its generation remains stable while open and its view may rebuild with current state.",
            "Dismissal closes the generation before on_dismiss is delivered.",
        ),
        fixtures=("Text('Open').sheet(is_presented=False, content=Text('Details'))",),
    ),
    "full_screen_cover": BehaviorSpec(
        validations={
            "is_presented": {"kind": "bool_or_binding"},
            "content": {"kind": "view_or_lazy_view_builder"},
        },
        events={"on_dismiss": {"payload": "None", "delivery": "terminal"}},
        resources=ResourceSpec(
            owner_scope="presentation_generation",
            cancellation="on_dismiss_or_run_teardown",
        ),
        errors=("missing_content", "presentation_rejected", "binding_rejected"),
        docs=_docs(
            "Present generation-owned full-screen content.",
            ".full_screen_cover(is_presented=state.bind.show, content=lambda: details())",
            "Callable content remains dormant while the cover is closed.",
        ),
        fixtures=(
            "Text('Open').full_screen_cover(is_presented=False, content=Text('Details'))",
        ),
    ),
    "popover": BehaviorSpec(
        validations={
            "is_presented": {"kind": "bool_or_binding"},
            "content": {"kind": "view_or_lazy_view_builder"},
        },
        events={"on_dismiss": {"payload": "None", "delivery": "terminal"}},
        resources=ResourceSpec(
            owner_scope="presentation_generation",
            cancellation="on_dismiss_or_run_teardown",
        ),
        errors=("missing_content", "presentation_rejected", "binding_rejected"),
        docs=_docs(
            "Present generation-owned popover content, adapting natively on compact devices.",
            ".popover(is_presented=state.bind.show, content=lambda: details())",
            "Callable content remains dormant while the popover is closed.",
        ),
        fixtures=("Text('Open').popover(is_presented=False, content=Text('Details'))",),
    ),
    "navigation_destination": BehaviorSpec(
        validations={
            "is_presented": {"kind": "bool_or_binding"},
            "content": {"kind": "view_or_lazy_view_builder"},
        },
        events={"on_dismiss": {"payload": "None", "delivery": "terminal"}},
        resources=ResourceSpec(
            owner_scope="presentation_generation",
            cancellation="on_pop_or_run_teardown",
        ),
        errors=("missing_content", "presentation_rejected", "binding_rejected"),
        docs=_docs(
            "Push generation-owned programmatic destination content.",
            ".navigation_destination(is_presented=state.bind.show, content=lambda: details())",
        ),
        fixtures=(
            "Text('Open').navigation_destination(is_presented=False, content=Text('Details'))",
        ),
    ),
    "alert": BehaviorSpec(
        validations={
            "is_presented": {"kind": "bool_or_binding"},
            "actions": {
                "kind": "sequence_or_scalar",
                "items": "Action_or_legacy_Button",
                "max_items": 64,
            },
        },
        events={"on_dismiss": {"payload": "None", "delivery": "terminal"}},
        resources=ResourceSpec(owner_scope="presentation_generation"),
        errors=("invalid_action", "presentation_rejected"),
        docs=_docs(
            "Present an alert with typed or legacy button actions.",
            ".alert('Delete?', actions=[Action('Delete', remove, role='destructive')])",
        ),
        fixtures=("Text('Open').alert('Info', actions=[Action('OK')])",),
    ),
    "confirmation_dialog": BehaviorSpec(
        validations={
            "is_presented": {"kind": "bool_or_binding"},
            "actions": {
                "kind": "sequence_or_scalar",
                "items": "Action_or_legacy_Button",
                "max_items": 64,
            },
        },
        events={"on_dismiss": {"payload": "None", "delivery": "terminal"}},
        resources=ResourceSpec(owner_scope="presentation_generation"),
        errors=("invalid_action", "presentation_rejected"),
        docs=_docs(
            "Present a confirmation dialog with stable typed actions.",
            ".confirmation_dialog('Choose', actions=[Action('Cancel', role='cancel')])",
        ),
        fixtures=("Text('Open').confirmation_dialog('Choose', actions=[Action('Cancel')])",),
    ),
    "context_menu": BehaviorSpec(
        validations={
            "content": {"kind": "action_node_sequence", "max_items": 64},
        },
        events={"action": {"payload": "None", "delivery": "discrete"}},
        resources=ResourceSpec(owner_scope="callback_generation"),
        errors=("invalid_action", "stale_callback"),
        docs=_docs(
            "Render complete context-menu action nodes with modifiers intact.",
            ".context_menu([Button('Copy', action=copy)])",
        ),
        fixtures=("Text('Row').context_menu([Button('Copy')])",),
    ),
    "swipe_actions": BehaviorSpec(
        validations={
            "edge": {"kind": "enum", "values": ["leading", "trailing"]},
            "content": {"kind": "action_node_sequence", "max_items": 64},
        },
        events={"action": {"payload": "None", "delivery": "discrete"}},
        resources=ResourceSpec(owner_scope="callback_generation"),
        errors=("invalid_action", "stale_callback"),
        docs=_docs(
            "Render complete swipe-action nodes with callbacks and modifiers intact.",
            ".swipe_actions(actions=[Action('Delete', remove)])",
        ),
        fixtures=("Text('Row').swipe_actions(actions=[Action('Delete')])",),
    ),
    "foreground_style": BehaviorSpec(
        validations={
            "style": {"kind": "ShapeStyle_or_legacy_color_or_mapping"},
        },
        events={},
        resources=ResourceSpec(owner_scope="view"),
        errors=("invalid_shape_style",),
        docs=_docs(
            "Apply a typed color, gradient, material, or hierarchy style.",
            ".foreground_style(ShapeStyle.linear_gradient(['red', 'blue']))",
        ),
        fixtures=("Text('Gradient').foreground_style(ShapeStyle.linear_gradient(['red', 'blue']))",),
    ),
    "searchable": BehaviorSpec(
        validations={"text": {"kind": "string_or_binding"}},
        events={"on_change": {"payload": "str", "delivery": "coalescible"}, "on_submit": {"payload": "str", "delivery": "discrete"}},
        resources=ResourceSpec(owner_scope="view"),
        errors=(
            "binding_rejected", "binding_stale_revision",
            "binding_codec_failed",
        ),
        docs=_docs("Attach native search state and callbacks.", ".searchable(text=state.bind.query)"),
        fixtures=("Text('Results').searchable(text='')",),
    ),
    "focused": BehaviorSpec(
        validations={
            "field_id": {"kind": "focus_value_or_binding"},
            "equals": {"kind": "optional_string_or_binding"},
        },
        events={},
        resources=ResourceSpec(owner_scope="view"),
        errors=(
            "binding_rejected", "binding_stale_revision",
            "binding_codec_failed",
        ),
        docs=_docs(
            "Coordinate native focus with a Boolean or keyed Binding.",
            ".focused(state.bind.is_focused)",
        ),
        fixtures=("TextField().focused(False)",),
    ),
    "scroll_position": BehaviorSpec(
        validations={
            "id": {"kind": "optional_string_or_binding"},
            "anchor": {"kind": "optional_scroll_anchor"},
        },
        events={},
        resources=ResourceSpec(owner_scope="view"),
        errors=(
            "binding_rejected", "binding_stale_revision",
            "binding_codec_failed",
        ),
        docs=_docs(
            "Coordinate the visible scroll anchor with a Binding.",
            ".scroll_position(id=state.bind.anchor)",
        ),
        fixtures=("Text('Row').scroll_position(id='row')",),
    ),
}

MODIFIER_PARAMETER_ALIASES: Mapping[str, Mapping[str, str]] = {
    "sheet": {
        "isPresented": "is_presented",
        "onDismiss": "on_dismiss",
        "dragIndicator": "drag_indicator",
        "interactiveDismissDisabled": "interactive_dismiss_disabled",
    },
    "searchable": {
        "onChange": "on_change",
        "onSubmit": "on_submit",
    },
}


# Wire-only fields have no public Python parameter to derive from.  Every
# other generated Swift prop key is collected from the canonical public
# signature schema and fast-path slots.
INTERNAL_TRANSPORT_PROP_KEYS = frozenset({
    "animation_type",
    "animation_value",
    "binding_field",
    "binding_id",
    "binding_revision",
    "button_type",
    "callback_id",
    "find_binding_field",
    "find_binding_id",
    "find_binding_revision",
    "focused_field",
    "footer_view",
    "gesture_spec",
    "header_view",
    "including",
    "is_focused",
    "max",
    "min",
    "offset",
    "on_captured_id",
    "on_change_id",
    "on_changed_id",
    "on_complete_id",
    "on_dismiss_id",
    "on_ended_id",
    "on_error_id",
    "on_error_detail_id",
    "on_failure_id",
    "on_find_presented_change_id",
    "on_finished_id",
    "on_move_id",
    "on_delete_id",
    "on_paste_id",
    "on_picked_id",
    "on_pip_change_id",
    "on_pop_id",
    "on_pressing_id",
    "on_progress_id",
    "on_refresh_id",
    "on_region_change_id",
    "on_result_id",
    "on_select_id",
    "on_selected_detent_change_id",
    "on_selection_change_id",
    "on_status_change_id",
    "on_submit_id",
    "on_success_id",
    "path_count",
    "path_ids",
    "path_revision",
    "lazy_content",
    "content_materialized",
    "content_missing",
    "presentation_generation",
    "presentation_slot_id",
    "progress_interval",
    "rate",
    "resource_budget",
    "selected_detent_binding_field",
    "selected_detent_binding_id",
    "selected_detent_binding_revision",
    "selection_binding_field",
    "selection_binding_id",
    "selection_binding_revision",
    "region_binding_field",
    "region_binding_id",
    "region_binding_revision",
    "navigation_binding_field",
    "navigation_binding_id",
    "navigation_binding_revision",
    "selection_mode",
    "share_items",
    "transition_type",
    "volume",
})


VIEW_SPECS: tuple[ViewSpec, ...] = (
    ViewSpec("Text", "text", "text", aurora_slots=(
        SlotSpec("content", _aurora.PROP_TEXT_CONTENT, "string", "_content"),
    ), auto_register=True),
    ViewSpec("Label", "label", "text", aurora_slots=(
        SlotSpec("title", _aurora.PROP_LABEL_TITLE, "string", "_title"),
    ), auto_register=True),
    ViewSpec("Image", "image", "media", aurora_slots=(
        SlotSpec("system_name", _aurora.PROP_IMAGE_SYSNAME, "string", "_system_name"),
    ), auto_register=True),
    ViewSpec("AttributedText", "attributed_text", "text"),
    ViewSpec("Button", "button", "control", semantic_domain="control", aurora_slots=(
        SlotSpec("title", _aurora.PROP_TITLE, "string", python_descriptor=False),
        SlotSpec("system_image", _aurora.PROP_SYSTEM_IMAGE, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("CloseButton", "close_button", "control", semantic_domain="control", aurora_slots=(
        SlotSpec("title", _aurora.PROP_TITLE, "string", python_descriptor=False),
        SlotSpec("system_image", _aurora.PROP_SYSTEM_IMAGE, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("TextField", "text_field", "control", semantic_domain="text_input", aurora_slots=(
        SlotSpec("text", _aurora.PROP_TF_TEXT, "string", "_text"),
    ), auto_register=True),
    ViewSpec("SecureField", "secure_field", "control", semantic_domain="text_input", aurora_slots=(
        SlotSpec("text", _aurora.PROP_TF_TEXT, "string", "_text"),
    ), auto_register=True),
    ViewSpec("TextEditor", "text_editor", "control", semantic_domain="text_input", aurora_slots=(
        SlotSpec("text", _aurora.PROP_TF_TEXT, "string", "_text"),
    ), auto_register=True),
    ViewSpec("TextFieldLink", "text_field_link", "control", semantic_domain="text_input"),
    ViewSpec("SearchField", "search_field", "control", semantic_domain="text_input", aurora_slots=(
        SlotSpec("text", _aurora.PROP_TF_TEXT, "string", "_text"),
    ), auto_register=True),
    ViewSpec("Toggle", "toggle", "control", semantic_domain="control", aurora_slots=(
        SlotSpec("is_on", _aurora.PROP_TOGGLE_IS_ON, "bool", "_is_on"),
    ), auto_register=True),
    ViewSpec("Slider", "slider", "control", semantic_domain="control", aurora_slots=(
        SlotSpec("value", _aurora.PROP_SLIDER_VALUE, "double", "_value"),
    ), auto_register=True),
    ViewSpec("Stepper", "stepper", "control", semantic_domain="control", aurora_slots=(
        SlotSpec("value", _aurora.PROP_STEPPER_VALUE, "int", "_value"),
    ), auto_register=True),
    ViewSpec("Picker", "picker", "control", semantic_domain="selection", aurora_slots=(
        SlotSpec("selection", _aurora.PROP_SELECTION, "json", "_selection"),
    ), auto_register=True),
    ViewSpec("SegmentedControl", "segmented_control", "control", semantic_domain="selection", aurora_slots=(
        SlotSpec("selection", _aurora.PROP_SELECTION, "json", "_selection"),
    ), auto_register=True),
    ViewSpec("InlinePickerStyle", "inline_picker", "control", semantic_domain="selection", aurora_slots=(
        SlotSpec("selection", _aurora.PROP_SELECTION, "json", "_selection"),
    ), auto_register=True),
    ViewSpec("WheelPicker", "wheel_picker", "control", semantic_domain="selection", aurora_slots=(
        SlotSpec("selection", _aurora.PROP_SELECTION, "json", "_selection"),
    ), auto_register=True),
    ViewSpec("DatePicker", "date_picker", "control", semantic_domain="date_input", aurora_slots=(
        SlotSpec("selection", _aurora.PROP_SELECTION, "string", "_selection"),
    ), auto_register=True),
    ViewSpec("MultiDatePicker", "multi_date_picker", "control", semantic_domain="date_input", aurora_slots=(
        SlotSpec("selection", _aurora.PROP_SELECTION, "string", python_descriptor=False),
        SlotSpec("title", _aurora.PROP_TITLE, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("ColorPicker", "color_picker", "control", semantic_domain="color_input", aurora_slots=(
        SlotSpec("selection", _aurora.PROP_SELECTION, "string", "_selection"),
    ), auto_register=True),
    ViewSpec("Menu", "menu", "control"),
    ViewSpec("PasteButton", "paste_button", "control"),
    ViewSpec("RenameButton", "rename_button", "control"),
    ViewSpec("EditButton", "edit_button", "control"),
    ViewSpec("SignInWithAppleButton", "sign_in_with_apple", "control"),
    ViewSpec("PhotoPicker", "photo_picker", "media", semantic_domain="media_picker"),
    ViewSpec("CameraPicker", "camera_picker", "media", semantic_domain="media_picker"),
    ViewSpec("FileImporter", "file_importer", "media", semantic_domain="file_importer"),
    ViewSpec("VStack", "vstack", "layout", semantic_domain="stack", aurora_slots=(
        SlotSpec("spacing", _aurora.PROP_SPACING, "double", python_descriptor=False),
        SlotSpec("alignment", _aurora.PROP_ALIGNMENT, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("HStack", "hstack", "layout", semantic_domain="stack", aurora_slots=(
        SlotSpec("spacing", _aurora.PROP_SPACING, "double", python_descriptor=False),
        SlotSpec("alignment", _aurora.PROP_ALIGNMENT, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("ZStack", "zstack", "layout", semantic_domain="stack", aurora_slots=(
        SlotSpec("alignment", _aurora.PROP_ALIGNMENT, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("LazyVStack", "lazy_vstack", "layout", semantic_domain="stack", aurora_slots=(
        SlotSpec("spacing", _aurora.PROP_SPACING, "double", python_descriptor=False),
        SlotSpec("alignment", _aurora.PROP_ALIGNMENT, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("LazyHStack", "lazy_hstack", "layout", semantic_domain="stack", aurora_slots=(
        SlotSpec("spacing", _aurora.PROP_SPACING, "double", python_descriptor=False),
        SlotSpec("alignment", _aurora.PROP_ALIGNMENT, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("ScrollView", "scroll_view", "layout", semantic_domain="scroll", aurora_slots=(
        SlotSpec("axes", _aurora.PROP_AXES, "string", python_descriptor=False),
        SlotSpec("shows_indicators", _aurora.PROP_SHOWS_INDICATORS, "bool", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("ScrollViewReader", "scroll_view_reader", "layout", semantic_domain="scroll"),
    ViewSpec("Spacer", "spacer", "layout"),
    ViewSpec("Divider", "divider", "layout"),
    ViewSpec("LazyVGrid", "lazy_vgrid", "layout", semantic_domain="grid"),
    ViewSpec("LazyHGrid", "lazy_hgrid", "layout", semantic_domain="grid"),
    ViewSpec("Grid", "grid", "layout", semantic_domain="grid"),
    ViewSpec("GridRow", "grid_row", "layout", semantic_domain="grid"),
    ViewSpec("GeometryReader", "geometry_reader", "layout", semantic_domain="geometry"),
    ViewSpec("EnvironmentReader", "environment_reader", "layout", semantic_domain="environment"),
    ViewSpec("ViewThatFits", "view_that_fits", "layout"),
    ViewSpec("Group", "group", "layout"),
    ViewSpec("Overlay", "overlay", "layout"),
    ViewSpec("SafeAreaInset", "safe_area_inset", "layout"),
    ViewSpec("NavigationStack", "navigation_stack", "navigation", semantic_domain="navigation", aurora_slots=(
        SlotSpec("path_count", _aurora.PROP_PATH_COUNT, "int", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("NavigationLink", "navigation_link", "navigation", semantic_domain="navigation", aurora_slots=(
        SlotSpec("title", _aurora.PROP_TITLE, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("NavigationSplitView", "navigation_split_view", "navigation", semantic_domain="navigation"),
    ViewSpec("TabView", "tab_view", "navigation", semantic_domain="tab", aurora_slots=(
        SlotSpec("selection", _aurora.PROP_SELECTION, "json", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("Tab", "tab", "navigation", semantic_domain="tab", aurora_slots=(
        SlotSpec("title", _aurora.PROP_TITLE, "string", python_descriptor=False),
        SlotSpec("system_image", _aurora.PROP_SYSTEM_IMAGE, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("List", "list", "collection", semantic_domain="list"),
    ViewSpec("ForEach", "for_each", "collection", semantic_domain="list"),
    ViewSpec("Form", "form", "collection", semantic_domain="form"),
    ViewSpec("Section", "section", "collection", semantic_domain="section"),
    ViewSpec("GroupBox", "group_box", "collection"),
    ViewSpec("DisclosureGroup", "disclosure_group", "collection", aurora_slots=(
        SlotSpec("is_expanded", _aurora.PROP_IS_EXPANDED, "bool", python_descriptor=False),
        SlotSpec("label", _aurora.PROP_LABEL, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("LabeledContent", "labeled_content", "collection", aurora_slots=(
        SlotSpec("label", _aurora.PROP_LABEL, "string", python_descriptor=False),
        SlotSpec("value", _aurora.PROP_GENERIC_VALUE, "json", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("Table", "table", "collection", semantic_domain="table"),
    ViewSpec("ControlGroup", "control_group", "control"),
    ViewSpec("ContentUnavailableView", "content_unavailable_view", "presentation", aurora_slots=(
        SlotSpec("title", _aurora.PROP_TITLE, "string", python_descriptor=False),
        SlotSpec("system_image", _aurora.PROP_SYSTEM_IMAGE, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("ProgressView", "progress_view", "feedback", aurora_slots=(
        SlotSpec("value", _aurora.PROP_PROGRESS_VALUE, "double", "_value"),
    ), auto_register=True),
    ViewSpec("Link", "link", "control", aurora_slots=(
        SlotSpec("title", _aurora.PROP_TITLE, "string", python_descriptor=False),
        SlotSpec("url", _aurora.PROP_URL, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("AsyncImage", "async_image", "media", aurora_slots=(
        SlotSpec("url", _aurora.PROP_URL, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("Gauge", "gauge", "feedback", aurora_slots=(
        SlotSpec("value", _aurora.PROP_GENERIC_VALUE, "double", python_descriptor=False),
        SlotSpec("min", _aurora.PROP_GENERIC_MIN, "double", python_descriptor=False),
        SlotSpec("max", _aurora.PROP_GENERIC_MAX, "double", python_descriptor=False),
        SlotSpec("label", _aurora.PROP_LABEL, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("ShareLink", "share_link", "control"),
    ViewSpec("Badge", "badge", "presentation", aurora_slots=(
        SlotSpec("value", _aurora.PROP_GENERIC_VALUE, "json", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("TimelineView", "timeline_view", "feedback"),
    ViewSpec("Alert", "alert", "presentation", semantic_domain="presentation"),
    ViewSpec("ConfirmationDialog", "confirmation_dialog", "presentation", semantic_domain="presentation"),
    ViewSpec("Popover", "popover", "presentation", semantic_domain="presentation"),
    ViewSpec("Refreshable", "refreshable", "collection"),
    ViewSpec("SwipeActions", "swipe_actions", "collection"),
    ViewSpec("MapView", "map_view", "media", semantic_domain="map", aurora_slots=(
        SlotSpec("center", _aurora.PROP_MAP_LATLON, "latlon", "_center", False),
        SlotSpec("span", _aurora.PROP_MAP_SPAN, "double", "_span", False),
    ), auto_register=True),
    ViewSpec("WebView", "web_view", "media", semantic_domain="web", aurora_slots=(
        SlotSpec("url", _aurora.PROP_URL, "string", python_descriptor=False),
        SlotSpec("html", _aurora.PROP_HTML, "string", python_descriptor=False),
    ), auto_register=True),
    ViewSpec("VideoPlayer", "video_player", "media"),
    ViewSpec("Chart", "chart", "media", semantic_domain="chart", aurora_slots=(
        SlotSpec("data", _aurora.PROP_CHART_DATA, "json", "_data", False),
    ), auto_register=True),
    ViewSpec("Canvas", "canvas", "drawing", semantic_domain="drawing", aurora_slots=(
        SlotSpec("commands", _aurora.PROP_CANVAS_CMDS, "json", "_commands", False),
    ), auto_register=True),
    ViewSpec("Path", "path", "drawing", semantic_domain="drawing", aurora_slots=(
        SlotSpec("commands", _aurora.PROP_PATH_CMDS, "json", "_commands", False),
    ), auto_register=True),
    ViewSpec("Rectangle", "rectangle", "shape"),
    ViewSpec("RoundedRectangle", "rounded_rectangle", "shape"),
    ViewSpec("Circle", "circle", "shape"),
    ViewSpec("Capsule", "capsule", "shape"),
    ViewSpec("Ellipse", "ellipse", "shape"),
    ViewSpec("Color", "color", "shape"),
    ViewSpec("ToolbarItem", "toolbar_item", "presentation"),
    ViewSpec("ToolbarSpacer", "toolbar_spacer", "presentation"),
)


_TYPED_MODIFIER_SPECS: tuple[ModifierSpec, ...] = (
    ModifierSpec("font", 0x3000, "text", (
        SlotSpec("name", _aurora.PROP_MOD_FONT_NAME, "string"),
        SlotSpec("size", _aurora.PROP_MOD_FONT_SIZE, "double"),
        SlotSpec("weight", _aurora.PROP_MOD_FONT_WEIGHT, "string"),
        SlotSpec("design", _aurora.PROP_MOD_FONT_DESIGN, "string"),
    )),
    ModifierSpec("line_limit", 0x3001, "text", (
        SlotSpec("value", _aurora.PROP_MOD_LINE_LIMIT, "int"),
    )),
    ModifierSpec("multiline_text_alignment", 0x3002, "text", (
        SlotSpec("alignment", _aurora.PROP_MOD_TEXT_ALIGNMENT, "string"),
    )),
    ModifierSpec("truncation_mode", 0x3003, "text", (
        SlotSpec("mode", _aurora.PROP_MOD_TRUNCATION_MODE, "string"),
    )),
    ModifierSpec("minimum_scale_factor", 0x3004, "text", (
        SlotSpec("factor", _aurora.PROP_MOD_MIN_SCALE, "double"),
    )),
    ModifierSpec("foreground_color", 0x3005, "appearance", (
        SlotSpec("color", _aurora.PROP_MOD_FOREGROUND_COLOR, "string"),
    )),
    ModifierSpec("background", 0x3006, "appearance", (
        SlotSpec("color", _aurora.PROP_MOD_BACKGROUND_COLOR, "string"),
        SlotSpec("corner_radius", _aurora.PROP_MOD_BACKGROUND_CORNER_RADIUS, "double"),
        SlotSpec("opacity", _aurora.PROP_MOD_BACKGROUND_OPACITY, "double"),
        SlotSpec("gradient", _aurora.PROP_MOD_BACKGROUND_GRADIENT, "json"),
        SlotSpec("gradient_type", _aurora.PROP_MOD_BACKGROUND_GRADIENT_TYPE, "string"),
    )),
    ModifierSpec("opacity", 0x0800, "appearance", (
        SlotSpec("value", _aurora.PROP_VIEW_OPACITY, "double"),
    )),
    ModifierSpec("corner_radius", 0x3007, "appearance", (
        SlotSpec("value", _aurora.PROP_MOD_CORNER_RADIUS, "double"),
    )),
    ModifierSpec("tint", 0x3008, "appearance", (
        SlotSpec("color", _aurora.PROP_MOD_TINT, "string"),
    )),
    ModifierSpec("shadow", 0x3009, "appearance", (
        SlotSpec("color", _aurora.PROP_MOD_SHADOW_COLOR, "string"),
        SlotSpec("radius", _aurora.PROP_MOD_SHADOW_RADIUS, "double"),
        SlotSpec("x", _aurora.PROP_MOD_SHADOW_X, "double"),
        SlotSpec("y", _aurora.PROP_MOD_SHADOW_Y, "double"),
    )),
    ModifierSpec("border", 0x300A, "appearance", (
        SlotSpec("color", _aurora.PROP_MOD_BORDER_COLOR, "string"),
        SlotSpec("width", _aurora.PROP_MOD_BORDER_WIDTH, "double"),
    )),
    ModifierSpec("blur", 0x300B, "appearance", (
        SlotSpec("radius", _aurora.PROP_MOD_BLUR_RADIUS, "double"),
    )),
    ModifierSpec("brightness", 0x300C, "appearance", (
        SlotSpec("amount", _aurora.PROP_MOD_BRIGHTNESS, "double"),
    )),
    ModifierSpec("contrast", 0x300D, "appearance", (
        SlotSpec("amount", _aurora.PROP_MOD_CONTRAST, "double"),
    )),
    ModifierSpec("saturation", 0x300E, "appearance", (
        SlotSpec("amount", _aurora.PROP_MOD_SATURATION, "double"),
    )),
    ModifierSpec("grayscale", 0x300F, "appearance", (
        SlotSpec("amount", _aurora.PROP_MOD_GRAYSCALE, "double"),
    )),
    ModifierSpec("padding", 0x3010, "layout", (
        SlotSpec("value", _aurora.PROP_MOD_PADDING_VALUE, "double"),
        SlotSpec("edges", _aurora.PROP_MOD_PADDING_EDGES, "string"),
    ), affects_layout=True),
    ModifierSpec("frame", 0x3011, "layout", (
        SlotSpec("width", _aurora.PROP_MOD_FRAME_WIDTH, "auto"),
        SlotSpec("height", _aurora.PROP_MOD_FRAME_HEIGHT, "auto"),
        SlotSpec("min_width", _aurora.PROP_MOD_FRAME_MIN_WIDTH, "auto"),
        SlotSpec("max_width", _aurora.PROP_MOD_FRAME_MAX_WIDTH, "auto"),
        SlotSpec("min_height", _aurora.PROP_MOD_FRAME_MIN_HEIGHT, "auto"),
        SlotSpec("max_height", _aurora.PROP_MOD_FRAME_MAX_HEIGHT, "auto"),
        SlotSpec("alignment", _aurora.PROP_MOD_FRAME_ALIGNMENT, "string"),
    ), affects_layout=True),
    ModifierSpec("offset", 0x0801, "layout", (
        SlotSpec("x", _aurora.PROP_VIEW_OFFSET_X, "double"),
        SlotSpec("y", _aurora.PROP_VIEW_OFFSET_Y, "double"),
    ), affects_layout=True),
    ModifierSpec("position", 0x3012, "layout", (
        SlotSpec("x", _aurora.PROP_MOD_POSITION_X, "double"),
        SlotSpec("y", _aurora.PROP_MOD_POSITION_Y, "double"),
    ), affects_layout=True),
    ModifierSpec("z_index", 0x3013, "layout", (
        SlotSpec("value", _aurora.PROP_MOD_Z_INDEX, "double"),
    )),
    ModifierSpec("layout_priority", 0x3014, "layout", (
        SlotSpec("value", _aurora.PROP_MOD_LAYOUT_PRIORITY, "double"),
    ), affects_layout=True),
    ModifierSpec("fixed_size", 0x3015, "layout", (
        SlotSpec("horizontal", _aurora.PROP_MOD_FIXED_HORIZONTAL, "bool"),
        SlotSpec("vertical", _aurora.PROP_MOD_FIXED_VERTICAL, "bool"),
    ), affects_layout=True),
    ModifierSpec("aspect_ratio", 0x3016, "layout", (
        SlotSpec("ratio", _aurora.PROP_MOD_ASPECT_RATIO, "double"),
        SlotSpec("content_mode", _aurora.PROP_MOD_CONTENT_MODE, "string"),
    ), affects_layout=True),
    ModifierSpec("disabled", 0x3017, "interaction", (
        SlotSpec("value", _aurora.PROP_MOD_DISABLED, "bool"),
    )),
    ModifierSpec("accessibility_label", 0x3018, "environment", (
        SlotSpec("label", _aurora.PROP_MOD_ACCESSIBILITY_LABEL, "string"),
    )),
    ModifierSpec("accessibility_hidden", 0x3019, "environment", (
        SlotSpec("value", _aurora.PROP_MOD_ACCESSIBILITY_HIDDEN, "bool"),
    )),
    ModifierSpec("navigation_title", 0x301A, "navigation", (
        SlotSpec("title", _aurora.PROP_MOD_NAVIGATION_TITLE, "string"),
    )),
    ModifierSpec("badge", 0x301B, "list_and_scroll", (
        SlotSpec("value", _aurora.PROP_MOD_BADGE_VALUE, "json"),
    )),
    ModifierSpec("animation", 0x301C, "animation", (
        SlotSpec("animation_type", _aurora.PROP_MOD_ANIMATION_TYPE, "string"),
        SlotSpec("animation_value", _aurora.PROP_MOD_ANIMATION_VALUE, "json"),
    )),
    ModifierSpec("transition", 0x301D, "animation", (
        SlotSpec("transition_type", _aurora.PROP_MOD_TRANSITION_TYPE, "string"),
    )),
    ModifierSpec("scale_effect", 0x0803, "transform", (
        SlotSpec("scale", _aurora.PROP_VIEW_SCALE, "double"),
    )),
    ModifierSpec("rotation_effect", 0x0804, "transform", (
        SlotSpec("degrees", _aurora.PROP_VIEW_ROTATION, "double"),
    )),
    ModifierSpec("content_transition", 0x301E, "animation", (
        SlotSpec("transition_type", _aurora.PROP_MOD_CONTENT_TRANSITION, "string"),
    )),
    ModifierSpec("glass_effect", 0x301F, "appearance", (
        SlotSpec("tint", _aurora.PROP_MOD_GLASS_TINT, "string"),
        SlotSpec("interactive", _aurora.PROP_MOD_GLASS_INTERACTIVE, "bool"),
        SlotSpec("shape", _aurora.PROP_MOD_GLASS_SHAPE, "string"),
        SlotSpec("corner_radius", _aurora.PROP_MOD_GLASS_CORNER_RADIUS, "double"),
    )),
    ModifierSpec("focused", 0x3020, "interaction", (
        SlotSpec("field_id", _aurora.PROP_MOD_FOCUS_FIELD_ID, "string"),
        SlotSpec("focused_field", _aurora.PROP_MOD_FOCUS_VALUE, "string"),
    )),
    ModifierSpec("symbol_effect", 0x3021, "animation", (
        SlotSpec("effect", _aurora.PROP_MOD_SYMBOL_EFFECT, "string"),
        SlotSpec("is_active", _aurora.PROP_MOD_SYMBOL_ACTIVE, "bool"),
        SlotSpec("value", _aurora.PROP_MOD_SYMBOL_VALUE, "json"),
    )),
    ModifierSpec("keyframe_animator", 0x3022, "animation", (
        SlotSpec("keyframes", _aurora.PROP_MOD_KEYFRAMES, "json"),
        SlotSpec("effect", _aurora.PROP_MOD_KEYFRAME_EFFECT, "string"),
        SlotSpec("initial_value", _aurora.PROP_MOD_KEYFRAME_INITIAL, "double"),
        SlotSpec("repeating", _aurora.PROP_MOD_KEYFRAME_REPEATING, "bool"),
        SlotSpec("curve", _aurora.PROP_MOD_KEYFRAME_CURVE, "string"),
        SlotSpec("scale_range", _aurora.PROP_MOD_KEYFRAME_SCALE_RANGE, "double"),
        SlotSpec("opacity_range", _aurora.PROP_MOD_KEYFRAME_OPACITY_RANGE, "double"),
        SlotSpec("rotation_range", _aurora.PROP_MOD_KEYFRAME_ROTATION_RANGE, "double"),
        SlotSpec("offset_range", _aurora.PROP_MOD_KEYFRAME_OFFSET_RANGE, "double"),
        SlotSpec("trigger", _aurora.PROP_MOD_KEYFRAME_TRIGGER, "json"),
    )),
)

MODIFIER_RENDER_DOMAINS: Mapping[str, tuple[str, ...]] = {
    "text": (
        "font",
        "bold",
        "italic",
        "line_limit",
        "multiline_text_alignment",
        "truncation_mode",
        "minimum_scale_factor",
        "strikethrough",
        "underline",
    ),
    "appearance": (
        "foreground_color",
        "foreground_style",
        "background",
        "opacity",
        "tint",
        "corner_radius",
        "clip_shape",
        "shadow",
        "border",
        "overlay",
        "mask",
        "fill",
        "stroke",
        "resizable",
        "blur",
        "brightness",
        "contrast",
        "saturation",
        "grayscale",
        "glass_effect",
        "background_extension_effect",
    ),
    "layout": (
        "aspect_ratio",
        "padding",
        "frame",
        "offset",
        "position",
        "ignores_safe_area",
        "z_index",
        "layout_priority",
        "id",
        "fixed_size",
        "drawing_group",
        "clipped",
        "alignment_guide",
    ),
    "navigation": (
        "navigation_title",
        "navigation_bar_title_display_mode",
        "navigation_destination",
        "toolbar",
        "navigation_bar_back_button_hidden",
        "safe_area_inset",
        "toolbar_background",
        "toolbar_color_scheme",
        "safe_area_bar",
        "tab_view_bottom_accessory",
        "tab_bar_minimize_behavior",
        "tab_view_search_activation",
    ),
    "style": (
        "button_style",
        "list_style",
        "text_field_style",
        "picker_style",
        "toggle_style",
        "tab_view_style",
        "gauge_style",
        "progress_view_style",
        "date_picker_style",
        "image_scale",
        "symbol_rendering_mode",
    ),
    "interaction": (
        "on_tap_gesture",
        "on_appear",
        "on_disappear",
        "on_long_press_gesture",
        "on_drag_gesture",
        "on_magnification_gesture",
        "on_rotation_gesture",
        "gesture_tree",
        "on_drop",
        "on_geometry",
        "task",
        "disabled",
        "hidden",
        "content_shape",
        "focused",
        "submit_label",
        "on_submit",
        "keyboard_dismiss",
        "simultaneous_gesture",
        "high_priority_gesture",
    ),
    "presentation": (
        "alert",
        "sheet",
        "confirmation_dialog",
        "context_menu",
        "full_screen_cover",
        "popover",
        "inspector",
    ),
    "list_and_scroll": (
        "searchable",
        "list_row_background",
        "list_row_separator",
        "list_section_separator",
        "list_row_insets",
        "swipe_actions",
        "refreshable",
        "badge",
        "scroll_content_background",
        "scroll_position",
        "container_relative_frame",
        "scroll_target_layout",
        "scroll_target_behavior",
        "default_scroll_anchor",
        "scroll_clip_disabled",
        "content_margins",
        "scroll_transition",
        "scroll_edge_effect_style",
        "scroll_edge_effect_hidden",
        "search_toolbar_behavior",
        "on_scroll_geometry_change",
        "on_scroll_phase_change",
        "on_scroll_visibility_change",
    ),
    "animation": (
        "animation",
        "transition",
        "scale_effect",
        "rotation_effect",
        "rotation_3d_effect",
        "matched_geometry_effect",
        "matched_transition_source",
        "navigation_transition",
        "content_transition",
        "sensory_feedback",
        "symbol_effect",
        "phase_animator",
        "keyframe_animator",
        "glass_effect_id",
        "glass_effect_transition",
        "glass_effect_union",
    ),
    "environment": (
        "environment",
        "accessibility_label",
        "accessibility_hidden",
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
    ),
}


def _modifier_render_domain_by_name() -> dict[str, str]:
    routes: dict[str, str] = {}
    duplicates: list[str] = []
    for domain, names in MODIFIER_RENDER_DOMAINS.items():
        for name in names:
            if name in routes:
                duplicates.append(name)
            routes[name] = domain
    if duplicates:
        raise RuntimeError(
            "duplicate AppUI modifier render routes: " + ", ".join(sorted(duplicates))
        )
    return routes


MODIFIER_RENDER_DOMAIN_BY_NAME: Mapping[str, str] = _modifier_render_domain_by_name()


def _complete_modifier_specs() -> tuple[ModifierSpec, ...]:
    """Attach a stable typed identity to all 128 renderer modifier routes."""
    result = list(_TYPED_MODIFIER_SPECS)
    names = {spec.name for spec in result}
    ids = {spec.modifier_id: spec.name for spec in result}
    for name, domain in MODIFIER_RENDER_DOMAIN_BY_NAME.items():
        if name in names:
            continue
        modifier_id = 0x8000 | (
            zlib.crc32(f"appui:modifier-route:{name}".encode("utf-8")) & 0x7FFF
        )
        collision = ids.get(modifier_id)
        if collision is not None:
            raise RuntimeError(
                f"stable AppUI modifier id collision: {name} and {collision} "
                f"use {modifier_id:#06x}; assign an explicit id"
            )
        result.append(ModifierSpec(
            name=name,
            modifier_id=modifier_id,
            domain=domain,
            affects_layout=(domain == "layout"),
        ))
        names.add(name)
        ids[modifier_id] = name
    return tuple(result)


MODIFIER_SPECS: tuple[ModifierSpec, ...] = _complete_modifier_specs()
TYPED_MODIFIER_SPECS: tuple[ModifierSpec, ...] = tuple(
    spec for spec in MODIFIER_SPECS if spec.aurora_slots
)


VIEW_SPEC_BY_NAME: Mapping[str, ViewSpec] = {
    spec.public_name: spec for spec in VIEW_SPECS
}
VIEW_SPEC_BY_TYPE: Mapping[str, ViewSpec] = {
    spec.bridge_type: spec for spec in VIEW_SPECS
}
MODIFIER_SPEC_BY_NAME: Mapping[str, ModifierSpec] = {
    spec.name: spec for spec in MODIFIER_SPECS
}
VIEW_TYPE_ID_BY_NAME: Mapping[str, int] = {
    spec.public_name: spec.type_id for spec in VIEW_SPECS
}
VIEW_TYPE_ID_BY_TYPE: Mapping[str, int] = {
    spec.bridge_type: spec.type_id for spec in VIEW_SPECS
}
VIEW_SPEC_BY_TYPE_ID: Mapping[int, ViewSpec] = {
    spec.type_id: spec for spec in VIEW_SPECS
}

VIEW_MODULE_EXPORTS: tuple[str, ...] = (
    "View",
    "DrawingContext",
    "ViewChild",
    "ChartField",
    "ChartValue",
    "ChartCoordinate",
    "ChartMark",
    "BarMark",
    "LineMark",
    "AreaMark",
    "PointMark",
    "RuleMark",
    "RectangleMark",
    "SectorMark",
    *(spec.public_name for spec in VIEW_SPECS),
    "grid_item",
    "flexible",
    "fixed",
    "adaptive",
    "custom_font",
)

APPUI_IMPL_EXPORTS: tuple[str, ...] = (
    "View",
    "AppUIError",
    "TextSelection",
    "ValueCodec",
    "BindingResult",
    "OperationResult",
    "OperationHandle",
    "CachePolicy",
    "ResourceBudget",
    "image_cache",
    "resource_budget",
    "FileResource",
    "MediaSource",
    "ShareItem",
    "State",
    "PersistentState",
    "SecureState",
    "ReactiveState",
    "BinaryField",
    "StateValue",
    "Binding",
    "Animation",
    "Transition",
    "Gesture",
    "Namespace",
    "Action",
    "AttributedSpan",
    "ColorLike",
    "GridItem",
    "Option",
    "PresentationDetent",
    "ShapeStyle",
    "TableColumn",
    "Prop",
    "ObservableList",
    "ObservableDict",
    "Ref",
    "computed",
    "effect",
    "dynamic",
    "run",
    "dismiss",
    "animate",
    "transaction",
    "runtime_features",
    "supports",
    "auto_refresh",
    "preload",
    "bind",
    "set_custom_prop",
    "call_native",
    "Timer",
    "NavigationPath",
    "DrawingContext",
    *(name for name in VIEW_MODULE_EXPORTS if name not in {"View", "DrawingContext"}),
    "NavigationView",
    "infinity",
)

AURORA_BINDABLE_TYPES = frozenset(
    spec.bridge_type for spec in VIEW_SPECS if spec.auto_register
)


def view_spec(name: str) -> ViewSpec:
    return VIEW_SPEC_BY_NAME[name]


def view_spec_for_type(bridge_type: str) -> ViewSpec:
    return VIEW_SPEC_BY_TYPE[bridge_type]


def view_type_id(public_name: str) -> int:
    return VIEW_TYPE_ID_BY_NAME[public_name]


def aurora_slot_id(view_name: str, slot_name: str) -> int:
    for slot in view_spec(view_name).aurora_slots:
        if slot.name == slot_name:
            return slot.prop_id
    raise KeyError(f"{view_name}.{slot_name}")


__all__ = [
    "SCHEMA_VERSION",
    "PUBLIC_CONTRACT_SOURCE",
    "PUBLIC_STUB_OUTPUT",
    "CONTRACT_AUTHORITY",
    "SlotSpec",
    "ContractAuthoritySpec",
    "BudgetSpec",
    "ResourceSpec",
    "DocumentationSpec",
    "BehaviorSpec",
    "ViewSpec",
    "ModifierSpec",
    "SWIFT_RENDERERS_BY_BRIDGE_TYPE",
    "SWIFT_RENDERERS_REQUIRING_IOS",
    "VIEW_BEHAVIOR_OVERRIDES",
    "RESOURCE_TYPE_CONTRACTS",
    "RUNTIME_TYPE_CONTRACTS",
    "VIEW_PARAMETER_ALIASES",
    "MODIFIER_BEHAVIOR_OVERRIDES",
    "MODIFIER_PARAMETER_ALIASES",
    "INTERNAL_TRANSPORT_PROP_KEYS",
    "VIEW_SPECS",
    "MODIFIER_SPECS",
    "TYPED_MODIFIER_SPECS",
    "VIEW_SPEC_BY_NAME",
    "VIEW_SPEC_BY_TYPE",
    "VIEW_TYPE_ID_BY_NAME",
    "VIEW_TYPE_ID_BY_TYPE",
    "VIEW_SPEC_BY_TYPE_ID",
    "MODIFIER_SPEC_BY_NAME",
    "VIEW_MODULE_EXPORTS",
    "APPUI_IMPL_EXPORTS",
    "AURORA_BINDABLE_TYPES",
    "view_spec",
    "view_spec_for_type",
    "view_type_id",
    "aurora_slot_id",
]
