# -*- coding: utf-8 -*-
"""记事本 - 简洁优雅的笔记应用"""
import ui
import dialogs
import time

_NOTES = [
    {'title': '欢迎使用记事本', 'body': '这是一个简洁优雅的笔记应用。\n\n点击右上角 + 创建新笔记，左滑删除。', 'ts': time.time()},
    {'title': '快捷提示', 'body': '• 点击笔记查看或编辑\n• 使用搜索栏快速查找\n• 所有笔记保存在内存中', 'ts': time.time() - 3600},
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
        'sep': '#38383A' if dark else '#C6C6C8',
        'search_bg': '#3A3A3C' if dark else '#E5E5EA',
        'bar': '#1C1C1E' if dark else '#F9F9F9',
    }


def _ts_str(ts):
    lt = time.localtime(ts)
    return f'{lt.tm_mon}/{lt.tm_mday} {lt.tm_hour:02d}:{lt.tm_min:02d}'


class NotepadApp:
    def __init__(self):
        self.notes = list(_NOTES)
        self.filtered = list(self.notes)
        self.search_query = ''
        self._build_ui()

    def _build_ui(self):
        W, H = ui.get_screen_size()
        c = _colors()

        self.root = ui.View(frame=(0, 0, W, H))
        self.root.background_color = c['bg']
        self.root.name = '记事本'

        # --- Header ---
        hdr = ui.View(frame=(0, 0, W, 100))
        hdr.background_color = c['bar']
        self.root.add_subview(hdr)

        title = ui.Label(frame=(20, 50, W - 80, 40))
        title.text = '记事本'
        title.font = ('<system-bold>', 32)
        title.text_color = c['text']
        hdr.add_subview(title)

        add_btn = ui.Button(frame=(W - 60, 52, 44, 36))
        add_btn.title = '＋'
        add_btn.font = ('<system-bold>', 28)
        add_btn.title_color = c['accent']
        add_btn.action = self._add_note
        hdr.add_subview(add_btn)

        # --- Search bar ---
        sb = ui.TextField(frame=(16, 108, W - 32, 38))
        sb.background_color = c['search_bg']
        sb.corner_radius = 10
        sb.placeholder = '  🔍 搜索笔记...'
        sb.text_color = c['text']
        sb.font = ('<system>', 15)
        self.search_field = sb
        self.root.add_subview(sb)

        # --- Notes list (TableView) ---
        tv = ui.TableView(frame=(0, 156, W, H - 156))
        tv.background_color = c['bg']
        tv.action = self._select_note
        self.table = tv
        self.root.add_subview(tv)

        self._reload_list()

        # Poll search field periodically
        self._last_query = ''
        self._poll_search()

    def _poll_search(self):
        q = self.search_field.text.strip().lower() if self.search_field.text else ''
        if q != self._last_query:
            self._last_query = q
            self.search_query = q
            self._reload_list()
        ui.delay(0.5, self._poll_search)

    def _reload_list(self):
        c = _colors()
        q = self.search_query
        if q:
            self.filtered = [n for n in self.notes if q in n['title'].lower() or q in n['body'].lower()]
        else:
            self.filtered = list(self.notes)
        self.filtered.sort(key=lambda n: n['ts'], reverse=True)

        rows = []
        for n in self.filtered:
            preview = n['body'].replace('\n', ' ')[:60]
            rows.append({
                'title': n['title'],
                'subtitle': f'{_ts_str(n["ts"])}   {preview}'
            })
        self.table.data_source = rows
        self.table.reload_data()

    def _select_note(self, sender, section, row):
        if row < 0 or row >= len(self.filtered):
            return
        note = self.filtered[row]
        self._show_editor(note)

    def _add_note(self, sender):
        result = dialogs.input_alert('新建笔记', '请输入笔记标题：', '', '创建')
        if result and result.strip():
            note = {'title': result.strip(), 'body': '', 'ts': time.time()}
            self.notes.insert(0, note)
            self._reload_list()
            self._show_editor(note)

    def _show_editor(self, note):
        W, H = ui.get_screen_size()
        c = _colors()

        editor = ui.View(frame=(0, 0, W, H))
        editor.background_color = c['bg']
        editor.name = note['title']

        # Back button
        back_btn = ui.Button(frame=(8, 54, 70, 36))
        back_btn.title = '‹ 返回'
        back_btn.font = ('<system>', 17)
        back_btn.title_color = c['accent']
        editor.add_subview(back_btn)

        # Delete button
        del_btn = ui.Button(frame=(W - 70, 54, 60, 36))
        del_btn.title = '删除'
        del_btn.font = ('<system>', 16)
        del_btn.title_color = '#FF3B30'
        editor.add_subview(del_btn)

        # Title label
        t_label = ui.Label(frame=(20, 96, W - 40, 36))
        t_label.text = note['title']
        t_label.font = ('<system-bold>', 24)
        t_label.text_color = c['text']
        editor.add_subview(t_label)

        ts_label = ui.Label(frame=(20, 134, W - 40, 20))
        ts_label.text = _ts_str(note['ts'])
        ts_label.font = ('<system>', 13)
        ts_label.text_color = c['sub']
        editor.add_subview(ts_label)

        # Text editor
        tv = ui.TextView(frame=(16, 164, W - 32, H - 180))
        tv.background_color = c['card']
        tv.corner_radius = 12
        tv.text = note['body']
        tv.text_color = c['text']
        tv.font = ('<system>', 16)
        editor.add_subview(tv)
        self._editor_tv = tv

        nav = ui.NavigationView(editor)
        nav.frame = (0, 0, W, H)
        nav.navigation_bar_hidden = True

        def _go_back(sender):
            note['body'] = tv.text
            note['ts'] = time.time()
            if not note['body'] and not note['title']:
                if note in self.notes:
                    self.notes.remove(note)
            self._reload_list()
            nav.pop_view()

        def _delete(sender):
            if note in self.notes:
                self.notes.remove(note)
            self._reload_list()
            nav.pop_view()

        back_btn.action = _go_back
        del_btn.action = _delete

        self._nav = nav
        self.root.add_subview(nav)

    def present(self):
        self.root.present('fullscreen')


app = NotepadApp()
app.present()
