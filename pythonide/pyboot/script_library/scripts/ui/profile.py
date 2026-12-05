# -*- coding: utf-8 -*-
"""个人主页 - 社交媒体风格个人资料页"""
import ui
import math
import random

PROFILE = {
    'name': 'Alex Chen',
    'username': '@alexchen',
    'bio': 'iOS Developer & Python Enthusiast 🐍\nBuilding beautiful apps one pixel at a time.\n📍 Shanghai, China',
    'posts': 128, 'followers': 4523, 'following': 312,
    'is_following': False,
}

POST_COLORS = [
    '#FF2D55', '#FF9500', '#FFCC00', '#34C759', '#5AC8FA',
    '#007AFF', '#5856D6', '#AF52DE', '#FF3B30', '#FF6482',
    '#30D158', '#64D2FF', '#BF5AF2', '#FFD60A', '#AC8E68',
    '#0A84FF', '#32D74B', '#FF375F', '#DA8FFF', '#7D7AFF',
    '#FF6961', '#77DD77', '#AEC6CF', '#FDFD96', '#CB99C9',
    '#836953', '#C23B22', '#89CFF0', '#F49AC2', '#FFB347',
]

TAB_NAMES = ['帖子', '点赞', '收藏']
TAB_ICONS = ['▦', '♡', '⚑']


def _is_dark():
    return ui.get_ui_style() == 'dark'


def _colors():
    dark = _is_dark()
    return {
        'bg': '#000000' if dark else 'white',
        'text': 'white' if dark else '#1C1C1E',
        'sub': '#8E8E93',
        'accent': '#007AFF',
        'card': '#1C1C1E' if dark else '#F2F2F7',
        'sep': '#38383A' if dark else '#E5E5EA',
        'follow': '#007AFF',
        'following_bg': '#2C2C2E' if dark else '#E5E5EA',
    }


class ProfilePage:
    def __init__(self):
        self.profile = dict(PROFILE)
        self.current_tab = 0
        self._build_ui()

    def _build_ui(self):
        W, H = ui.get_screen_size()
        c = _colors()

        self.root = ui.View(frame=(0, 0, W, H))
        self.root.background_color = c['bg']
        self.root.name = '个人主页'

        sv = ui.ScrollView(frame=(0, 0, W, H))
        sv.background_color = c['bg']
        sv.content_size = (W, 900)
        self.root.add_subview(sv)
        self.scroll_view = sv
        self.W = W

        # --- Header banner ---
        banner = ui.View(frame=(0, 0, W, 120))
        banner.background_color = '#007AFF'
        sv.add_subview(banner)

        # Gradient-like second layer
        band2 = ui.View(frame=(0, 60, W, 60))
        band2.background_color = '#5856D6'
        band2.alpha = 0.5
        banner.add_subview(band2)

        # --- Avatar (drawn with CanvasView) ---
        avatar_size = 96
        avatar_x = W // 2 - avatar_size // 2
        avatar_y = 72

        avatar_bg = ui.View(frame=(avatar_x - 4, avatar_y - 4, avatar_size + 8, avatar_size + 8))
        avatar_bg.background_color = c['bg']
        avatar_bg.corner_radius = (avatar_size + 8) / 2
        sv.add_subview(avatar_bg)

        cv = ui.CanvasView(frame=(avatar_x, avatar_y, avatar_size, avatar_size))
        cv.corner_radius = avatar_size / 2

        def draw_avatar():
            ui.set_color('#007AFF')
            ui.Path.oval(0, 0, avatar_size, avatar_size).fill()
            ui.draw_string('A', rect=(0, avatar_size * 0.15, avatar_size, avatar_size * 0.7),
                           font=('<system-bold>', 44), color='white',
                           alignment=ui.ALIGN_CENTER)
        cv.render(draw_avatar)
        sv.add_subview(cv)

        # --- Name & bio ---
        name_y = avatar_y + avatar_size + 12
        name_lbl = ui.Label(frame=(20, name_y, W - 40, 30))
        name_lbl.text = self.profile['name']
        name_lbl.font = ('<system-bold>', 24)
        name_lbl.text_color = c['text']
        name_lbl.alignment = ui.ALIGN_CENTER
        sv.add_subview(name_lbl)

        user_lbl = ui.Label(frame=(20, name_y + 32, W - 40, 22))
        user_lbl.text = self.profile['username']
        user_lbl.font = ('<system>', 15)
        user_lbl.text_color = c['sub']
        user_lbl.alignment = ui.ALIGN_CENTER
        sv.add_subview(user_lbl)

        bio_lbl = ui.Label(frame=(30, name_y + 60, W - 60, 60))
        bio_lbl.text = self.profile['bio']
        bio_lbl.font = ('<system>', 14)
        bio_lbl.text_color = c['text']
        bio_lbl.number_of_lines = 3
        bio_lbl.alignment = ui.ALIGN_CENTER
        sv.add_subview(bio_lbl)

        # --- Follow button ---
        btn_y = name_y + 128
        self.follow_btn = ui.Button(frame=(W // 2 - 70, btn_y, 140, 38))
        self._update_follow_btn()
        self.follow_btn.corner_radius = 19
        self.follow_btn.font = ('<system-bold>', 15)
        self.follow_btn.action = self._toggle_follow
        sv.add_subview(self.follow_btn)

        # --- Stats row ---
        stats_y = btn_y + 56
        stat_w = W / 3
        stats_data = [
            (str(self.profile['posts']), '帖子'),
            (self._format_count(self.profile['followers']), '粉丝'),
            (str(self.profile['following']), '关注'),
        ]
        self.stats_labels = []
        for i, (val, label) in enumerate(stats_data):
            x = i * stat_w

            v_lbl = ui.Label(frame=(x, stats_y, stat_w, 26))
            v_lbl.text = val
            v_lbl.font = ('<system-bold>', 20)
            v_lbl.text_color = c['text']
            v_lbl.alignment = ui.ALIGN_CENTER
            sv.add_subview(v_lbl)
            self.stats_labels.append(v_lbl)

            l_lbl = ui.Label(frame=(x, stats_y + 26, stat_w, 20))
            l_lbl.text = label
            l_lbl.font = ('<system>', 13)
            l_lbl.text_color = c['sub']
            l_lbl.alignment = ui.ALIGN_CENTER
            sv.add_subview(l_lbl)

        # --- Separator ---
        sep_y = stats_y + 58
        sep = ui.View(frame=(0, sep_y, W, 0.5))
        sep.background_color = c['sep']
        sv.add_subview(sep)

        # --- Tab bar ---
        tab_y = sep_y + 1
        self.tab_buttons = []
        self.tab_indicator = ui.View(frame=(0, tab_y + 42, W / 3, 2.5))
        self.tab_indicator.background_color = c['accent']
        sv.add_subview(self.tab_indicator)

        for i in range(3):
            tb = ui.Button(frame=(i * W / 3, tab_y, W / 3, 44))
            tb.title = f'{TAB_ICONS[i]} {TAB_NAMES[i]}'
            tb.font = ('<system-bold>', 14) if i == 0 else ('<system>', 14)
            tb.title_color = c['text'] if i == 0 else c['sub']
            tb.action = self._make_tab_action(i)
            sv.add_subview(tb)
            self.tab_buttons.append(tb)

        sep2 = ui.View(frame=(0, tab_y + 44, W, 0.5))
        sep2.background_color = c['sep']
        sv.add_subview(sep2)

        # --- Post grid ---
        self.grid_y = tab_y + 50
        self.grid_container = ui.View(frame=(0, self.grid_y, W, 500))
        self.grid_container.background_color = c['bg']
        sv.add_subview(self.grid_container)
        self._draw_grid()

    def _format_count(self, n):
        if n >= 10000:
            return f'{n / 10000:.1f}万'
        if n >= 1000:
            return f'{n / 1000:.1f}k'
        return str(n)

    def _update_follow_btn(self):
        c = _colors()
        if self.profile['is_following']:
            self.follow_btn.title = '✓ 已关注'
            self.follow_btn.background_color = c['following_bg']
            self.follow_btn.title_color = c['sub']
        else:
            self.follow_btn.title = '关注'
            self.follow_btn.background_color = c['follow']
            self.follow_btn.title_color = 'white'

    def _toggle_follow(self, sender):
        self.profile['is_following'] = not self.profile['is_following']
        if self.profile['is_following']:
            self.profile['followers'] += 1
        else:
            self.profile['followers'] -= 1
        self._update_follow_btn()
        self.stats_labels[1].text = self._format_count(self.profile['followers'])

        sender.alpha = 0.5
        ui.delay(0.15, lambda: setattr(sender, 'alpha', 1.0))

    def _make_tab_action(self, idx):
        def action(sender):
            c = _colors()
            self.current_tab = idx
            for i, tb in enumerate(self.tab_buttons):
                tb.font = ('<system-bold>', 14) if i == idx else ('<system>', 14)
                tb.title_color = c['text'] if i == idx else c['sub']
            self.tab_indicator.frame = (idx * self.W / 3, self.tab_indicator.frame[1], self.W / 3, 2.5)
            self._draw_grid()
        return action

    def _draw_grid(self):
        c = _colors()
        for sv in list(self.grid_container._subviews):
            self.grid_container.remove_subview(sv)

        gap = 2
        cols = 3
        cell_w = (self.W - gap * (cols - 1)) / cols
        cell_h = cell_w

        count = self.profile['posts'] if self.current_tab == 0 else (24 if self.current_tab == 1 else 9)
        count = min(count, 30)

        random.seed(self.current_tab * 100)
        for i in range(count):
            row = i // cols
            col = i % cols
            x = col * (cell_w + gap)
            y = row * (cell_h + gap)

            cell = ui.View(frame=(x, y, cell_w, cell_h))
            color_idx = (i + self.current_tab * 7) % len(POST_COLORS)
            cell.background_color = POST_COLORS[color_idx]
            self.grid_container.add_subview(cell)

        total_rows = math.ceil(count / cols)
        grid_h = total_rows * (cell_h + gap)
        self.grid_container.frame = (0, self.grid_y, self.W, grid_h)
        self.scroll_view.content_size = (self.W, self.grid_y + grid_h + 30)

    def present(self):
        self.root.present('fullscreen')


app = ProfilePage()
app.present()
