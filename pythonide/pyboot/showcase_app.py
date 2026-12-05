"""
Aurora Showcase — 极光引擎旗舰展示
===================================
A polished 5-tab promotional MiniApp demonstrating the full capability
of the Aurora Engine: real-time data, interactive tools, persistent
notes, rich media, and native iOS integration.
"""
import appui
import math
import time
import json
import os
import random
import threading

# ─── Persistent Notes Storage ───────────────────────────────────
NOTES_DIR = os.path.join(os.path.dirname(__file__), '.showcase_notes')
os.makedirs(NOTES_DIR, exist_ok=True)
NOTES_FILE = os.path.join(NOTES_DIR, 'notes.json')

def _load_notes():
    try:
        with open(NOTES_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return [
            {'id': 1, 'title': '欢迎使用 Aurora', 'body': '这是一个用 Python 构建的原生 iOS 应用。\n\n试试滑动删除这条笔记 →', 'ts': time.time(), 'pinned': True},
            {'id': 2, 'title': '快速入门', 'body': '• 首页查看引擎状态\n• 工具箱包含实用工具\n• 展厅展示交互能力\n• 关于页了解架构', 'ts': time.time() - 3600, 'pinned': False},
        ]

def _save_notes(notes):
    try:
        with open(NOTES_FILE, 'w', encoding='utf-8') as f:
            json.dump(notes, f, ensure_ascii=False, indent=2)
    except OSError:
        pass

# ─── Global State ───────────────────────────────────────────────
state = appui.State(
    # Dashboard
    clock_text=time.strftime('%H:%M:%S'),
    date_text=time.strftime('%Y年%m月%d日'),
    anim_phase=0.0,
    engine_stats={'components': 74, 'modifiers': 95, 'opcodes': 8, 'fps': 60},
    sparkline=[random.randint(30, 95) for _ in range(24)],
    # Toolbox
    color_r=0.35, color_g=0.55, color_b=0.92,
    color_hex='#5A8CEB',
    json_input='{"name":"Aurora","version":1.0,"features":["SwiftUI","Binary Protocol","Canvas"]}',
    json_output='',
    json_error='',
    converter_input='255',
    converter_base='dec',
    # Notes
    notes=_load_notes(),
    note_search='',
    editing_note_id=-1,
    edit_title='',
    edit_body='',
    show_editor=False,
    show_delete_confirm=False,
    delete_target_id=-1,
    # Gallery
    gallery_wave_offset=0.0,
    chart_data=[{'x': f'{i}h', 'y': random.randint(20, 90)} for i in range(12)],
    gesture_log='等待手势...',
    gesture_count=0,
    show_map=False,
    anim_scale=1.0,
    anim_rotating=False,
    bounce_y=0.0,
    # About
    show_share_alert=False,
    show_tech_detail=False,
)

nav = appui.NavigationPath()

# ─── Background Threads ────────────────────────────────────────
_running = True

def _clock_thread():
    tick = 0
    while _running:
        time.sleep(0.5)
        tick += 1
        state.clock_text = time.strftime('%H:%M:%S')
        state.date_text = time.strftime('%Y年%m月%d日')
        state.anim_phase = tick * 0.15
        state.gallery_wave_offset = tick * 0.12
        state.bounce_y = math.sin(tick * 0.3) * 8
        if tick % 4 == 0:
            sl = list(state.sparkline)
            sl.append(random.randint(30, 95))
            if len(sl) > 24:
                sl = sl[-24:]
            state.sparkline = sl

threading.Thread(target=_clock_thread, daemon=True).start()


# ═══════════════════════════════════════════════════════════════
#  Helpers
# ═══════════════════════════════════════════════════════════════
def _haptic(style='medium'):
    appui.call_native('haptic', style=style)

def _base_convert(val_str, base):
    try:
        n = {'dec': int, 'hex': lambda s: int(s, 16),
             'bin': lambda s: int(s, 2), 'oct': lambda s: int(s, 8)}[base](val_str)
        return {'DEC': str(n), 'HEX': hex(n), 'BIN': bin(n), 'OCT': oct(n)}
    except (ValueError, OverflowError, KeyError):
        return {'DEC': '—', 'HEX': '—', 'BIN': '—', 'OCT': '—'}

def _format_json():
    try:
        obj = json.loads(state.json_input)
        state.json_output = json.dumps(obj, indent=2, ensure_ascii=False)
        state.json_error = ''
    except json.JSONDecodeError as e:
        state.json_output = ''
        state.json_error = f'解析错误: {e}'

def _update_color_hex():
    r, g, b = int(state.color_r * 255), int(state.color_g * 255), int(state.color_b * 255)
    state.color_hex = f'#{r:02X}{g:02X}{b:02X}'

def _time_ago(ts):
    d = int(time.time() - ts)
    if d < 60: return '刚刚'
    if d < 3600: return f'{d // 60}分钟前'
    if d < 86400: return f'{d // 3600}小时前'
    return f'{d // 86400}天前'


# ═══════════════════════════════════════════════════════════════
#  TAB 1 — 首页 Dashboard
# ═══════════════════════════════════════════════════════════════
def _card(icon, title, value, color, desc=''):
    return (
        appui.VStack([
            appui.HStack([
                appui.Image(system_name=icon).font("title3").foreground_color(color),
                appui.Spacer(),
                appui.Text(value).font(size=24, weight='bold', design='rounded').foreground_color(color),
            ]),
            appui.Text(title).font(size=13, weight='medium'),
            appui.Text(desc).font(size=10).foreground_color('secondaryLabel') if desc else appui.Spacer().frame(height=1),
        ], spacing=6, alignment='leading')
        .padding(14)
        .frame(max_width='.infinity')
        .background(color='secondarySystemBackground', corner_radius=16)
    )

def _dashboard_tab():
    stats = state.engine_stats
    ctx = appui.DrawingContext()
    W, H = 300, 50
    sl = state.sparkline
    if sl:
        mx = max(sl) or 1
        bw = W / len(sl)
        for i, v in enumerate(sl):
            h = (v / mx) * (H - 4)
            ctx.fill_rect(i * bw + 1, H - h, bw - 2, h, color='#007AFF')

    return appui.ScrollView([
        appui.VStack([
            # Hero banner
            appui.ZStack([
                appui.RoundedRectangle(corner_radius=20)
                    .fill('#007AFF')
                    .frame(height=140),
                appui.VStack([
                    appui.Image(system_name='bolt.heart.fill')
                        .font(size=36)
                        .foreground_color('white'),
                    appui.Text('Aurora Engine')
                        .font(size=26, weight='bold', design='rounded')
                        .foreground_color('white'),
                    appui.Text('Python → 原生 SwiftUI · 二进制引擎')
                        .font(size=12)
                        .foreground_color('white')
                        .opacity(0.85),
                ], spacing=4),
            ]),

            # Clock strip
            appui.HStack([
                appui.Image(system_name='clock.fill').foreground_color('#FF9F0A'),
                appui.Text(state.clock_text)
                    .font(size=28, weight='semibold', design='monospaced')
                    .foreground_color('label'),
                appui.Spacer(),
                appui.Text(state.date_text)
                    .font(size=13).foreground_color('secondaryLabel'),
            ], spacing=8)
            .padding(12)
            .background(color='secondarySystemBackground', corner_radius=14),

            # Engine stats cards
            appui.HStack([
                _card('square.stack.3d.up.fill', '组件', f'{stats["components"]}+', '#007AFF', '原生 SwiftUI 控件'),
                _card('slider.horizontal.3', '修饰符', f'{stats["modifiers"]}%', '#30D158', '覆盖率'),
            ], spacing=10),
            appui.HStack([
                _card('bolt.fill', '指令', str(stats['opcodes']), '#FF9F0A', 'Aurora OpCode'),
                _card('gauge.open.with.lines.needle.33percent', '性能', f'{stats["fps"]}fps', '#BF5AF2', '目标帧率'),
            ], spacing=10),

            # Activity sparkline
            appui.VStack([
                appui.HStack([
                    appui.Label('引擎活跃度', system_image='chart.bar.fill'),
                    appui.Spacer(),
                    appui.Text('实时').font(size=11)
                        .foreground_color('secondaryLabel')
                        .padding(3).padding(horizontal=8)
                        .background(color='tertiarySystemFill', corner_radius=8),
                ]),
                appui.Canvas(width=W, height=H, context=ctx)
                    .clip_shape('rounded_rectangle', radius=8),
            ], spacing=8)
            .padding(14)
            .background(color='secondarySystemBackground', corner_radius=16),

            # Architecture highlights
            appui.VStack([
                appui.Label('核心架构', system_image='cpu').font(size=15, weight='semibold'),
                appui.Divider(),
                _arch_row('C99 Lock-free Buffer', '零拷贝双缓冲，无锁写入', 'memorychip'),
                _arch_row('Binary OpCode Protocol', '8 种指令，增量补丁更新', 'arrow.left.arrow.right'),
                _arch_row('声明式 Python DSL', 'SwiftUI 风格，with 语法糖', 'chevron.left.forwardslash.chevron.right'),
                _arch_row('MPSC Callback Queue', '高频回调不丢帧', 'arrow.triangle.2.circlepath'),
            ], spacing=8, alignment='leading')
            .padding(14)
            .background(color='secondarySystemBackground', corner_radius=16),

            appui.Spacer().frame(height=20),
        ], spacing=12)
        .padding(16),
    ])

def _arch_row(title, desc, icon):
    return appui.HStack([
        appui.Image(system_name=icon)
            .font(size=14).foreground_color('#007AFF')
            .frame(width=28),
        appui.VStack([
            appui.Text(title).font(size=13, weight='semibold'),
            appui.Text(desc).font(size=11).foreground_color('secondaryLabel'),
        ], spacing=1, alignment='leading'),
    ], spacing=10)


# ═══════════════════════════════════════════════════════════════
#  TAB 2 — 工具箱
# ═══════════════════════════════════════════════════════════════
def _toolbox_tab():
    hex_str = state.color_hex
    r, g, b = state.color_r, state.color_g, state.color_b
    conv = _base_convert(state.converter_input, state.converter_base)

    return appui.ScrollView([
        appui.VStack([
            appui.Text('工具箱').font(size=26, weight='bold', design='rounded'),

            # ── Color Palette ──
            appui.VStack([
                appui.HStack([
                    appui.Label('调色板', system_image='paintpalette.fill')
                        .font(size=16, weight='semibold'),
                    appui.Spacer(),
                    appui.Text(hex_str).font(size=14, design='monospaced')
                        .foreground_color('secondaryLabel'),
                ]),
                appui.HStack([
                    appui.RoundedRectangle(corner_radius=14)
                        .fill(hex_str).frame(width=70, height=70)
                        .shadow(radius=6, color=hex_str),
                    appui.VStack([
                        appui.Slider(value=r, label='R', on_change=lambda v: (setattr(state, 'color_r', v), _update_color_hex())).tint('#FF3B30'),
                        appui.Slider(value=g, label='G', on_change=lambda v: (setattr(state, 'color_g', v), _update_color_hex())).tint('#34C759'),
                        appui.Slider(value=b, label='B', on_change=lambda v: (setattr(state, 'color_b', v), _update_color_hex())).tint('#007AFF'),
                    ], spacing=4),
                ], spacing=14),
            ], spacing=10)
            .padding(14).background(color='secondarySystemBackground', corner_radius=16),

            # ── JSON Formatter ──
            appui.VStack([
                appui.Label('JSON 格式化', system_image='curlybraces')
                    .font(size=16, weight='semibold'),
                appui.TextEditor(text=state.json_input,
                    on_change=lambda v: setattr(state, 'json_input', v))
                    .frame(height=100)
                    .font(size=12, design='monospaced')
                    .background(color='tertiarySystemBackground', corner_radius=8),
                appui.Button('格式化', action=_format_json)
                    .button_style('bordered_prominent')
                    .frame(max_width='.infinity'),
                appui.Text(state.json_error).font(size=12).foreground_color('#FF3B30') if state.json_error else appui.Spacer().frame(height=1),
                appui.Text(state.json_output).font(size=12, design='monospaced')
                    .foreground_color('#30D158')
                    .line_limit(15) if state.json_output else appui.Spacer().frame(height=1),
            ], spacing=8)
            .padding(14).background(color='secondarySystemBackground', corner_radius=16),

            # ── Base Converter ──
            appui.VStack([
                appui.Label('进制转换', system_image='number.circle.fill')
                    .font(size=16, weight='semibold'),
                appui.TextField('输入数值...', text=state.converter_input,
                    on_change=lambda v: setattr(state, 'converter_input', v),
                    keyboard_type='ascii'),
                appui.Picker(label='', selection=state.converter_base,
                    options=['dec', 'hex', 'bin', 'oct'],
                    on_change=lambda v: setattr(state, 'converter_base', v))
                    .picker_style('segmented'),
                appui.Divider(),
                _conv_row('DEC', conv['DEC'], '#007AFF'),
                _conv_row('HEX', conv['HEX'], '#FF9F0A'),
                _conv_row('BIN', conv['BIN'], '#30D158'),
                _conv_row('OCT', conv['OCT'], '#BF5AF2'),
            ], spacing=8)
            .padding(14).background(color='secondarySystemBackground', corner_radius=16),

            appui.Spacer().frame(height=20),
        ], spacing=14)
        .padding(16),
    ])

def _conv_row(label, value, color):
    return appui.HStack([
        appui.Text(label).font(size=12, weight='bold', design='monospaced')
            .foreground_color(color).frame(width=36),
        appui.Text(str(value)).font(size=13, design='monospaced').line_limit(1),
        appui.Spacer(),
    ], spacing=8)


# ═══════════════════════════════════════════════════════════════
#  TAB 3 — 记事本
# ═══════════════════════════════════════════════════════════════
def _new_note():
    _haptic('impact')
    nid = max((n['id'] for n in state.notes), default=0) + 1
    state.editing_note_id = nid
    state.edit_title = ''
    state.edit_body = ''
    state.show_editor = True

def _edit_note(note):
    def _do():
        state.editing_note_id = note['id']
        state.edit_title = note['title']
        state.edit_body = note['body']
        state.show_editor = True
    return _do

def _save_note():
    nid = state.editing_note_id
    title = state.edit_title.strip() or '未命名笔记'
    body = state.edit_body
    notes = list(state.notes)
    found = False
    for n in notes:
        if n['id'] == nid:
            n['title'] = title
            n['body'] = body
            n['ts'] = time.time()
            found = True
            break
    if not found:
        notes.insert(0, {'id': nid, 'title': title, 'body': body, 'ts': time.time(), 'pinned': False})
    state.notes = notes
    state.show_editor = False
    _save_notes(notes)
    _haptic('success')

def _request_delete_note(nid):
    def _do():
        state.delete_target_id = nid
        state.show_delete_confirm = True
    return _do

def _confirm_delete_note():
    notes = [n for n in state.notes if n['id'] != state.delete_target_id]
    state.notes = notes
    state.show_delete_confirm = False
    _save_notes(notes)
    _haptic('warning')

def _toggle_pin(nid):
    def _do():
        notes = list(state.notes)
        for n in notes:
            if n['id'] == nid:
                n['pinned'] = not n['pinned']
                break
        state.notes = notes
        _save_notes(notes)
    return _do

def _notes_tab():
    search = state.note_search.lower()
    all_notes = state.notes
    if search:
        filtered = [n for n in all_notes if search in n.get('title', '').lower() or search in n.get('body', '').lower()]
    else:
        filtered = list(all_notes)
    pinned = [n for n in filtered if n.get('pinned')]
    unpinned = [n for n in filtered if not n.get('pinned')]

    editor_content = appui.NavigationStack(content=
        appui.VStack([
            appui.TextField('标题', text=state.edit_title,
                on_change=lambda v: setattr(state, 'edit_title', v))
                .font(size=18, weight='semibold'),
            appui.TextEditor(text=state.edit_body,
                on_change=lambda v: setattr(state, 'edit_body', v))
                .frame(min_height=200)
                .font(size=15),
            appui.Spacer(),
        ], spacing=12)
        .padding(20)
        .navigation_title('编辑笔记')
        .toolbar([
            appui.ToolbarItem(placement='navigation_bar_trailing',
                content=appui.Button('保存', action=_save_note)
                    .font(weight='semibold')),
        ])
    )

    sections = []
    if pinned:
        sections.append(
            appui.VStack([
                appui.HStack([
                    appui.Image(system_name='pin.fill').font(size=11).foreground_color('#FF9F0A'),
                    appui.Text('已置顶').font(size=12, weight='semibold').foreground_color('secondaryLabel'),
                ], spacing=4),
            ] + [_note_row(n) for n in pinned], spacing=8, alignment='leading')
        )
    if unpinned:
        sections.append(
            appui.VStack([_note_row(n) for n in unpinned], spacing=8)
        )

    empty = appui.VStack([
        appui.Image(system_name='note.text').font(size=44).foreground_color('tertiaryLabel'),
        appui.Text('暂无笔记' if not search else '未找到匹配笔记').font('subheadline').foreground_color('tertiaryLabel'),
        appui.Button('创建第一条笔记', action=_new_note).button_style('bordered') if not search else appui.Spacer().frame(height=1),
    ], spacing=12).frame(max_width='.infinity').padding(top=60)

    return (
        appui.VStack([
            appui.HStack([
                appui.Text('记事本').font(size=26, weight='bold', design='rounded'),
                appui.Spacer(),
                appui.Button(action=_new_note,
                    content=appui.Image(system_name='square.and.pencil')
                        .font('title3').foreground_color('#007AFF'))
                    .button_style('plain'),
            ]).padding(horizontal=16).padding(top=8),
            appui.SearchField(text=state.note_search, placeholder='搜索笔记...',
                on_change=lambda v: setattr(state, 'note_search', v))
                .padding(horizontal=16),
            appui.ScrollView(
                sections if sections else [empty]
            ).padding(horizontal=16),
        ], spacing=10)
        .sheet(is_presented=state.show_editor, content=editor_content,
               on_dismiss=lambda: setattr(state, 'show_editor', False))
        .confirmation_dialog(
            '删除笔记',
            is_presented=state.show_delete_confirm,
            message='删除后不可恢复',
            actions=[
                {'title': '删除', 'role': 'destructive', 'action': _confirm_delete_note},
                {'title': '取消', 'role': 'cancel', 'action': lambda: setattr(state, 'show_delete_confirm', False)},
            ],
        )
    )

def _note_row(note):
    body_preview = (note.get('body', '') or '')[:60].replace('\n', ' ')
    return (
        appui.Button(action=_edit_note(note), content=
            appui.VStack([
                appui.HStack([
                    appui.Text(note['title']).font(size=15, weight='semibold')
                        .foreground_color('label').line_limit(1),
                    appui.Spacer(),
                    appui.Text(_time_ago(note.get('ts', 0))).font(size=11)
                        .foreground_color('tertiaryLabel'),
                ]),
                appui.Text(body_preview).font(size=13)
                    .foreground_color('secondaryLabel').line_limit(2),
            ], spacing=4, alignment='leading')
            .padding(12)
            .frame(max_width='.infinity', alignment='leading')
            .background(color='secondarySystemBackground', corner_radius=12)
        ).button_style('plain')
        .context_menu(content=[
            appui.Button('📌 置顶' if not note.get('pinned') else '取消置顶',
                action=_toggle_pin(note['id'])),
            appui.Button('删除', action=_request_delete_note(note['id']),
                role='destructive'),
        ])
    )


# ═══════════════════════════════════════════════════════════════
#  TAB 4 — 互动展厅
# ═══════════════════════════════════════════════════════════════
def _on_tap_gesture():
    state.gesture_count += 1
    state.gesture_log = f'点击 ×{state.gesture_count}'
    _haptic('impact')

def _on_long_press():
    state.gesture_log = '长按触发! 🎉'
    _haptic('success')

def _gallery_tab():
    # Wave canvas
    ctx = appui.DrawingContext()
    W, H = 320, 80
    off = state.gallery_wave_offset
    for i in range(80):
        x = i * (W / 80)
        y1 = H / 2 + math.sin(off + i * 0.12) * 25
        y2 = H / 2 + math.cos(off * 0.7 + i * 0.08) * 18
        top = min(y1, y2)
        h = abs(y1 - y2) + 3
        t = i / 80
        r_val = int(90 + 165 * t)
        g_val = int(160 - 80 * t)
        b_val = int(235 - 100 * t)
        ctx.fill_rect(x, top, W / 80 + 1, h, color=f'#{r_val:02X}{g_val:02X}{b_val:02X}')

    return appui.ScrollView([
        appui.VStack([
            appui.Text('互动展厅').font(size=26, weight='bold', design='rounded'),

            # ── Live Wave Animation ──
            appui.VStack([
                appui.Label('实时波形动画', system_image='waveform.path.ecg')
                    .font(size=15, weight='semibold'),
                appui.Canvas(width=W, height=H, context=ctx)
                    .clip_shape('rounded_rectangle', radius=12)
                    .background(color='black', corner_radius=12),
                appui.Text('Canvas 渲染 · 80列实时计算').font(size=11).foreground_color('secondaryLabel'),
            ], spacing=8)
            .padding(14).background(color='secondarySystemBackground', corner_radius=16),

            # ── Chart ──
            appui.VStack([
                appui.Label('性能趋势图表', system_image='chart.xyaxis.line')
                    .font(size=15, weight='semibold'),
                appui.Chart(state.chart_data, x='x', y='y', type='bar', color='#007AFF')
                    .frame(height=160),
                appui.HStack([
                    appui.Text('Aurora Chart · SwiftUI Charts').font(size=11).foreground_color('secondaryLabel'),
                    appui.Spacer(),
                    appui.Button('刷新数据', action=lambda: setattr(state, 'chart_data',
                        [{'x': f'{i}h', 'y': random.randint(20, 90)} for i in range(12)]))
                        .font(size=12).button_style('bordered'),
                ]),
            ], spacing=8)
            .padding(14).background(color='secondarySystemBackground', corner_radius=16),

            # ── Gesture Playground ──
            appui.VStack([
                appui.Label('手势识别区', system_image='hand.tap.fill')
                    .font(size=15, weight='semibold'),
                appui.ZStack([
                    appui.RoundedRectangle(corner_radius=16)
                        .fill('#007AFF')
                        .opacity(0.08)
                        .frame(height=100),
                    appui.VStack([
                        appui.Image(system_name='hand.point.up.fill')
                            .font(size=28).foreground_color('#007AFF')
                            .offset(y=state.bounce_y),
                        appui.Text(state.gesture_log)
                            .font(size=15, weight='medium')
                            .foreground_color('#007AFF'),
                    ], spacing=8),
                ])
                .on_tap(action=_on_tap_gesture)
                .on_long_press(action=_on_long_press),
                appui.Text('点击或长按上方区域').font(size=11).foreground_color('secondaryLabel'),
            ], spacing=8)
            .padding(14).background(color='secondarySystemBackground', corner_radius=16),

            # ── Map ──
            appui.VStack([
                appui.Label('地图组件', system_image='map.fill')
                    .font(size=15, weight='semibold'),
                appui.MapView(latitude=31.2304, longitude=121.4737, span=0.05)
                    .frame(height=180)
                    .clip_shape('rounded_rectangle', radius=12),
                appui.Text('MapKit · 上海外滩').font(size=11).foreground_color('secondaryLabel'),
            ], spacing=8)
            .padding(14).background(color='secondarySystemBackground', corner_radius=16),

            # ── Native Integration ──
            appui.VStack([
                appui.Label('原生能力', system_image='iphone.radiowaves.left.and.right')
                    .font(size=15, weight='semibold'),
                appui.HStack([
                    _native_btn('轻触', 'hand.tap', lambda: _haptic('impact')),
                    _native_btn('成功', 'checkmark.circle', lambda: _haptic('success')),
                    _native_btn('警告', 'exclamationmark.triangle', lambda: _haptic('warning')),
                    _native_btn('错误', 'xmark.octagon', lambda: _haptic('error')),
                ], spacing=10),
                appui.Text('call_native("haptic") · iOS 触觉引擎').font(size=11).foreground_color('secondaryLabel'),
            ], spacing=10)
            .padding(14).background(color='secondarySystemBackground', corner_radius=16),

            appui.Spacer().frame(height=20),
        ], spacing=14)
        .padding(16),
    ])

def _native_btn(label, icon, action):
    return (
        appui.Button(action=action, content=
            appui.VStack([
                appui.Image(system_name=icon).font('title3').foreground_color('#BF5AF2'),
                appui.Text(label).font(size=11),
            ], spacing=4)
            .frame(max_width='.infinity')
            .padding(10)
            .background(color='secondarySystemBackground', corner_radius=12)
        ).button_style('plain')
    )


# ═══════════════════════════════════════════════════════════════
#  TAB 5 — 关于
# ═══════════════════════════════════════════════════════════════
def _about_tab():
    return appui.ScrollView([
        appui.VStack([
            # Logo section
            appui.VStack([
                appui.ZStack([
                    appui.Circle().fill('#007AFF').frame(width=80, height=80),
                    appui.Image(system_name='bolt.heart.fill')
                        .font(size=38).foreground_color('white'),
                ]),
                appui.Text('Aurora Engine')
                    .font(size=24, weight='bold', design='rounded'),
                appui.Text('v1.0 · Python-to-SwiftUI Bridge')
                    .font(size=13).foreground_color('secondaryLabel'),
            ], spacing=6)
            .frame(max_width='.infinity')
            .padding(vertical=24),

            # Architecture breakdown
            appui.VStack([
                appui.Text('技术架构').font(size=17, weight='bold'),
                appui.Divider(),
                _about_item('协议层', 'C99 Lock-free Double Buffer (64KB × 2)', 'cpu'),
                _about_item('指令集', '8 OpCode: INSERT / REMOVE / MOVE / UPDATE / SET / RELEASE / CALLBACK / BATCH', 'list.bullet.rectangle'),
                _about_item('通信方式', 'Binary 快链 (Prop) + JSON 补丁 (Tree Diff)', 'arrow.left.arrow.right.circle'),
                _about_item('状态管理', 'State / ReactiveState / Prop / ObservableList', 'cylinder.split.1x2'),
                _about_item('渲染模型', '声明式重建 + 增量 Diff + 自适应节流', 'paintbrush.pointed'),
                _about_item('回调机制', 'MPSC Ring Buffer + Conflict Sequence', 'arrow.triangle.2.circlepath'),
            ], spacing=8, alignment='leading')
            .padding(14).background(color='secondarySystemBackground', corner_radius=16),

            # Stats
            appui.VStack([
                appui.Text('引擎指标').font(size=17, weight='bold'),
                appui.Divider(),
                appui.HStack([
                    _stat_box('74+', '组件', '#007AFF'),
                    _stat_box('95%', '修饰符', '#30D158'),
                    _stat_box('8', '指令', '#FF9F0A'),
                ], spacing=10),
                appui.HStack([
                    _stat_box('60', 'FPS 目标', '#BF5AF2'),
                    _stat_box('0', '拷贝', '#FF375F'),
                    _stat_box('2', '缓冲区', '#64D2FF'),
                ], spacing=10),
            ], spacing=10)
            .padding(14).background(color='secondarySystemBackground', corner_radius=16),

            # Comparison
            appui.VStack([
                appui.Text('行业对比').font(size=17, weight='bold'),
                appui.Divider(),
                _compare_row('React Native', 'JS → Bridge (JSON)', '#61DAFB'),
                _compare_row('Flutter', 'Dart → Skia 自绘', '#027DFD'),
                _compare_row('微信小程序', 'JS → setData', '#07C160'),
                _compare_row('Aurora', 'Python → C Buffer → SwiftUI', '#FF9F0A'),
            ], spacing=8, alignment='leading')
            .padding(14).background(color='secondarySystemBackground', corner_radius=16),

            # Actions
            appui.VStack([
                appui.Button(action=lambda: appui.call_native('open_url', url='https://github.com'), content=
                    appui.HStack([
                        appui.Image(system_name='chevron.left.forwardslash.chevron.right')
                            .foreground_color('#007AFF'),
                        appui.Text('查看源码').foreground_color('#007AFF'),
                        appui.Spacer(),
                        appui.Image(system_name='arrow.up.right').font(size=12)
                            .foreground_color('tertiaryLabel'),
                    ]).padding(12)
                    .background(color='secondarySystemBackground', corner_radius=12)
                ).button_style('plain'),

                appui.Button(action=lambda: setattr(state, 'show_share_alert', True), content=
                    appui.HStack([
                        appui.Image(system_name='square.and.arrow.up')
                            .foreground_color('#30D158'),
                        appui.Text('分享 Aurora').foreground_color('#30D158'),
                        appui.Spacer(),
                        appui.Image(system_name='arrow.up.right').font(size=12)
                            .foreground_color('tertiaryLabel'),
                    ]).padding(12)
                    .background(color='secondarySystemBackground', corner_radius=12)
                ).button_style('plain'),
            ], spacing=8)
            .alert('分享', is_presented=state.show_share_alert,
                message='Aurora Engine — 用 Python 构建原生 iOS 应用',
                buttons=[{'title': '好的', 'action': lambda: setattr(state, 'show_share_alert', False)}]),

            # Footer
            appui.VStack([
                appui.Text('Made with ❤️ & Python')
                    .font(size=12).foreground_color('tertiaryLabel'),
                appui.Text('Powered by Aurora Binary Protocol')
                    .font(size=10).foreground_color('quaternaryLabel'),
            ], spacing=4)
            .frame(max_width='.infinity')
            .padding(vertical=20),

            appui.Spacer().frame(height=20),
        ], spacing=14)
        .padding(16),
    ])

def _about_item(title, desc, icon):
    return appui.HStack([
        appui.Image(system_name=icon).font(size=13).foreground_color('#007AFF')
            .frame(width=26),
        appui.VStack([
            appui.Text(title).font(size=13, weight='semibold'),
            appui.Text(desc).font(size=11).foreground_color('secondaryLabel'),
        ], spacing=1, alignment='leading'),
    ], spacing=8)

def _stat_box(value, label, color):
    return (
        appui.VStack([
            appui.Text(value).font(size=22, weight='bold', design='rounded').foreground_color(color),
            appui.Text(label).font(size=10).foreground_color('secondaryLabel'),
        ], spacing=2)
        .frame(max_width='.infinity')
        .padding(10)
        .background(color='secondarySystemBackground', corner_radius=12)
    )

def _compare_row(name, desc, color):
    return appui.HStack([
        appui.Circle().fill(color).frame(width=8, height=8),
        appui.Text(name).font(size=13, weight='semibold').frame(width=90, alignment='leading'),
        appui.Text(desc).font(size=11).foreground_color('secondaryLabel').line_limit(1),
    ], spacing=8)


# ═══════════════════════════════════════════════════════════════
#  ROOT — TabView
# ═══════════════════════════════════════════════════════════════
def body():
    return appui.TabView(tabs=[
        appui.Tab(title='首页', system_image='house.fill', content=_dashboard_tab()),
        appui.Tab(title='工具', system_image='wrench.and.screwdriver.fill', content=_toolbox_tab()),
        appui.Tab(title='笔记', system_image='note.text', content=_notes_tab(),
                  badge=len(state.notes)),
        appui.Tab(title='展厅', system_image='sparkles', content=_gallery_tab()),
        appui.Tab(title='关于', system_image='info.circle.fill', content=_about_tab()),
    ])


appui.run(body, state=state, presentation='fullscreen')
