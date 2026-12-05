# -*- coding: utf-8 -*-
"""待办清单 - 分类待办、进度追踪、完成动画"""
import ui
import dialogs
import time
import math

CATEGORIES = [
    {'name': '全部', 'color': '#007AFF', 'icon': '📋'},
    {'name': '工作', 'color': '#FF9500', 'icon': '💼'},
    {'name': '个人', 'color': '#34C759', 'icon': '🏠'},
    {'name': '购物', 'color': '#AF52DE', 'icon': '🛒'},
]

SAMPLE_TODOS = [
    {'text': '完成项目提案书', 'cat': '工作', 'done': False, 'ts': time.time()},
    {'text': '回复客户邮件', 'cat': '工作', 'done': True, 'ts': time.time() - 600},
    {'text': '预约牙医', 'cat': '个人', 'done': False, 'ts': time.time() - 1200},
    {'text': '购买牛奶和面包', 'cat': '购物', 'done': False, 'ts': time.time() - 1800},
    {'text': '健身 30 分钟', 'cat': '个人', 'done': True, 'ts': time.time() - 3600},
    {'text': '阅读技术文档', 'cat': '工作', 'done': False, 'ts': time.time() - 5400},
    {'text': '买新耳机', 'cat': '购物', 'done': False, 'ts': time.time() - 7200},
    {'text': '整理桌面', 'cat': '个人', 'done': True, 'ts': time.time() - 9000},
]


def _is_dark():
    return ui.get_ui_style() == 'dark'


def _colors():
    dark = _is_dark()
    return {
        'bg': '#1C1C1E' if dark else '#F2F2F7',
        'card': '#2C2C2E' if dark else 'white',
        'text': 'white' if dark else '#1C1C1E',
        'sub': '#8E8E93',
        'accent': '#007AFF',
        'done_text': '#636366' if dark else '#AEAEB2',
        'sep': '#38383A' if dark else '#E5E5EA',
        'bar': '#1C1C1E' if dark else '#F9F9F9',
        'progress_bg': '#3A3A3C' if dark else '#E5E5EA',
    }


def _cat_color(cat_name):
    for c in CATEGORIES:
        if c['name'] == cat_name:
            return c['color']
    return '#8E8E93'


class TodoApp:
    def __init__(self):
        self.todos = [dict(t) for t in SAMPLE_TODOS]
        self.current_filter = '全部'
        self._build_ui()

    def _build_ui(self):
        W, H = ui.get_screen_size()
        c = _colors()
        self.W, self.H = W, H

        self.root = ui.View(frame=(0, 0, W, H))
        self.root.background_color = c['bg']
        self.root.name = '待办清单'

        # --- Header ---
        hdr = ui.View(frame=(0, 0, W, 56))
        hdr.background_color = c['bar']
        self.root.add_subview(hdr)

        title_lbl = ui.Label(frame=(20, 50, W - 90, 40))
        title_lbl.text = '待办清单'
        title_lbl.font = ('<system-bold>', 32)
        title_lbl.text_color = c['text']
        self.root.add_subview(title_lbl)

        add_btn = ui.Button(frame=(W - 56, 52, 44, 38))
        add_btn.title = '＋'
        add_btn.font = ('<system-bold>', 28)
        add_btn.title_color = c['accent']
        add_btn.action = self._add_todo
        self.root.add_subview(add_btn)

        # --- Progress bar ---
        prog_y = 100
        self.progress_bg = ui.View(frame=(20, prog_y, W - 40, 8))
        self.progress_bg.background_color = c['progress_bg']
        self.progress_bg.corner_radius = 4
        self.root.add_subview(self.progress_bg)

        self.progress_fill = ui.View(frame=(20, prog_y, 0, 8))
        self.progress_fill.background_color = '#34C759'
        self.progress_fill.corner_radius = 4
        self.root.add_subview(self.progress_fill)

        self.progress_label = ui.Label(frame=(20, prog_y + 12, W - 40, 20))
        self.progress_label.font = ('<system>', 13)
        self.progress_label.text_color = c['sub']
        self.root.add_subview(self.progress_label)

        # --- Category filter pills ---
        pill_y = prog_y + 40
        self.pill_buttons = []
        x = 16
        for cat in CATEGORIES:
            pill_w = 76
            pill = ui.Button(frame=(x, pill_y, pill_w, 34))
            pill.title = f'{cat["icon"]} {cat["name"]}'
            pill.font = ('<system-bold>', 12)
            pill.corner_radius = 17
            pill.action = self._make_filter_action(cat['name'])
            self.pill_buttons.append((pill, cat))
            self.root.add_subview(pill)
            x += pill_w + 8
        self._update_pills()

        # --- Todo list (ScrollView with manual rows) ---
        list_y = pill_y + 48
        self.list_sv = ui.ScrollView(frame=(0, list_y, W, H - list_y))
        self.list_sv.background_color = c['bg']
        self.root.add_subview(self.list_sv)

        self._render_list()

    def _update_progress(self):
        c = _colors()
        total = len(self.todos)
        done = sum(1 for t in self.todos if t['done'])
        pct = done / total if total > 0 else 0
        bar_w = self.W - 40

        self.progress_fill.frame = (20, self.progress_bg.frame[1], bar_w * pct, 8)
        self.progress_label.text = f'{done}/{total} 已完成 ({int(pct * 100)}%)'

        color = '#34C759' if pct < 1.0 else '#FFD60A'
        self.progress_fill.background_color = color

    def _update_pills(self):
        c = _colors()
        for pill, cat in self.pill_buttons:
            active = cat['name'] == self.current_filter
            if active:
                pill.background_color = cat['color']
                pill.title_color = 'white'
            else:
                pill.background_color = c['card']
                pill.title_color = c['sub']

    def _make_filter_action(self, cat_name):
        def action(sender):
            self.current_filter = cat_name
            self._update_pills()
            self._render_list()
        return action

    def _filtered_todos(self):
        if self.current_filter == '全部':
            return self.todos
        return [t for t in self.todos if t['cat'] == self.current_filter]

    def _render_list(self):
        c = _colors()
        W = self.W

        for sv in list(self.list_sv._subviews):
            self.list_sv.remove_subview(sv)

        self._update_progress()

        items = self._filtered_todos()
        undone = [t for t in items if not t['done']]
        done = [t for t in items if t['done']]
        ordered = undone + done

        row_h = 68
        gap = 8
        pad = 16
        y = pad

        for todo in ordered:
            card = self._make_row(todo, pad, y, W - pad * 2, row_h - gap)
            self.list_sv.add_subview(card)
            y += row_h

        if not ordered:
            empty = ui.Label(frame=(0, 60, W, 40))
            empty.text = '没有待办事项 ✨'
            empty.font = ('<system>', 17)
            empty.text_color = c['sub']
            empty.alignment = ui.ALIGN_CENTER
            self.list_sv.add_subview(empty)
            y = 120

        self.list_sv.content_size = (W, y + 20)

    def _make_row(self, todo, x, y, w, h):
        c = _colors()
        cat_clr = _cat_color(todo['cat'])

        card = ui.View(frame=(x, y, w, h))
        card.background_color = c['card']
        card.corner_radius = 14

        # Color tag strip
        tag = ui.View(frame=(0, 0, 5, h))
        tag.background_color = cat_clr
        tag.corner_radius = 2.5
        card.add_subview(tag)

        # Checkbox
        ck_size = 28
        ck_x = 18
        ck_y = (h - ck_size) / 2
        checkbox = ui.Button(frame=(ck_x, ck_y, ck_size, ck_size))
        checkbox.corner_radius = ck_size / 2
        if todo['done']:
            checkbox.background_color = '#34C759'
            checkbox.title = '✓'
            checkbox.title_color = 'white'
            checkbox.font = ('<system-bold>', 14)
        else:
            checkbox.background_color = None
            checkbox.border_width = 2
            checkbox.title = ''
        checkbox.action = self._make_toggle(todo, checkbox)
        card.add_subview(checkbox)

        # Text
        txt_x = ck_x + ck_size + 14
        txt_w = w - txt_x - 80
        txt_lbl = ui.Label(frame=(txt_x, (h - 22) / 2, txt_w, 22))
        txt_lbl.text = todo['text']
        txt_lbl.font = ('<system>', 16)
        txt_lbl.text_color = c['done_text'] if todo['done'] else c['text']
        txt_lbl.number_of_lines = 1
        card.add_subview(txt_lbl)

        # Category badge
        badge = ui.Label(frame=(w - 70, (h - 22) / 2, 58, 22))
        badge.text = todo['cat']
        badge.font = ('<system>', 11)
        badge.text_color = cat_clr
        badge.alignment = ui.ALIGN_CENTER
        badge.corner_radius = 4
        card.add_subview(badge)

        # Strikethrough line for done items
        if todo['done']:
            strike = ui.View(frame=(txt_x, h / 2, txt_w * 0.6, 1))
            strike.background_color = c['done_text']
            card.add_subview(strike)

        return card

    def _make_toggle(self, todo, checkbox):
        def action(sender):
            todo['done'] = not todo['done']

            sender.alpha = 0.4
            ui.delay(0.15, lambda: setattr(sender, 'alpha', 1.0))

            ui.delay(0.25, self._render_list)
        return action

    def _add_todo(self, sender):
        cats = [c['name'] for c in CATEGORIES if c['name'] != '全部']
        cat = dialogs.list_dialog('选择分类', cats)
        if not cat:
            return
        text = dialogs.input_alert('新建待办', '请输入待办内容：', '', '添加')
        if text and text.strip():
            self.todos.insert(0, {
                'text': text.strip(),
                'cat': cat,
                'done': False,
                'ts': time.time(),
            })
            self._render_list()

    def present(self):
        self.root.present('fullscreen')


app = TodoApp()
app.present()
