# -*- coding: utf-8 -*-
"""天气卡片 - 精美天气卡片展示，支持城市详情"""
import ui
import math
import time

CITIES = [
    {'name': '北京', 'emoji': '☀️', 'temp': 28, 'cond': '晴朗', 'hi': 31, 'lo': 19, 'hum': 35,
     'grad': ('#FF9500', '#FF5E3A'), 'wind': '东南风 3级',
     'hourly': [(25, '☀️'), (27, '☀️'), (28, '🌤'), (26, '🌤'), (23, '🌙'), (20, '🌙')]},
    {'name': '上海', 'emoji': '🌦', 'temp': 24, 'cond': '阵雨', 'hi': 26, 'lo': 20, 'hum': 78,
     'grad': ('#5AC8FA', '#007AFF'), 'wind': '东风 4级',
     'hourly': [(22, '🌧'), (23, '🌦'), (24, '🌤'), (25, '☀️'), (22, '🌙'), (20, '🌙')]},
    {'name': '广州', 'emoji': '⛅', 'temp': 32, 'cond': '多云', 'hi': 34, 'lo': 26, 'hum': 65,
     'grad': ('#34AADC', '#5856D6'), 'wind': '南风 2级',
     'hourly': [(30, '⛅'), (31, '⛅'), (32, '☀️'), (33, '☀️'), (29, '🌙'), (27, '🌙')]},
    {'name': '成都', 'emoji': '🌧', 'temp': 18, 'cond': '小雨', 'hi': 20, 'lo': 15, 'hum': 88,
     'grad': ('#8E8E93', '#636366'), 'wind': '北风 1级',
     'hourly': [(17, '🌧'), (18, '🌧'), (18, '🌦'), (19, '⛅'), (17, '🌙'), (16, '🌙')]},
    {'name': '哈尔滨', 'emoji': '❄️', 'temp': -5, 'cond': '小雪', 'hi': -2, 'lo': -12, 'hum': 70,
     'grad': ('#B4D8E7', '#5AC8FA'), 'wind': '西北风 5级',
     'hourly': [(-6, '❄️'), (-5, '❄️'), (-4, '🌨'), (-3, '⛅'), (-7, '🌙'), (-9, '🌙')]},
    {'name': '三亚', 'emoji': '🌴', 'temp': 33, 'cond': '热带晴', 'hi': 35, 'lo': 27, 'hum': 60,
     'grad': ('#FF2D55', '#FF9500'), 'wind': '海风 3级',
     'hourly': [(31, '☀️'), (33, '☀️'), (34, '☀️'), (32, '🌤'), (29, '🌙'), (28, '🌙')]},
]


def _is_dark():
    return ui.get_ui_style() == 'dark'


def _colors():
    dark = _is_dark()
    return {
        'bg': '#1C1C1E' if dark else '#F2F2F7',
        'text': 'white' if dark else '#1C1C1E',
        'sub': '#8E8E93',
        'card': '#2C2C2E' if dark else 'white',
        'bar': '#1C1C1E' if dark else '#F9F9F9',
    }


class WeatherApp:
    def __init__(self):
        self._build_ui()

    def _build_ui(self):
        W, H = ui.get_screen_size()
        c = _colors()

        self.root = ui.View(frame=(0, 0, W, H))
        self.root.background_color = c['bg']
        self.root.name = '天气'

        # Header
        hdr = ui.Label(frame=(20, 56, W - 40, 40))
        hdr.text = '天气'
        hdr.font = ('<system-bold>', 34)
        hdr.text_color = c['text']
        self.root.add_subview(hdr)

        subtitle = ui.Label(frame=(20, 96, W - 40, 22))
        subtitle.text = '下拉刷新 · 点击查看详情'
        subtitle.font = ('<system>', 14)
        subtitle.text_color = c['sub']
        self.root.add_subview(subtitle)

        # ScrollView for cards
        sv = ui.ScrollView(frame=(0, 128, W, H - 128))
        sv.background_color = c['bg']
        card_h = 180
        gap = 16
        pad = 16
        total_h = len(CITIES) * (card_h + gap) + gap + 40
        sv.content_size = (W, total_h)
        self.root.add_subview(sv)
        self.scroll_view = sv

        for i, city in enumerate(CITIES):
            card = self._make_card(city, i, W, pad, card_h, gap)
            sv.add_subview(card)

        # Refresh indicator
        self.refresh_label = ui.Label(frame=(0, -40, W, 30))
        self.refresh_label.text = '↻ 下拉刷新天气数据...'
        self.refresh_label.font = ('<system>', 13)
        self.refresh_label.text_color = c['sub']
        self.refresh_label.alignment = ui.ALIGN_CENTER
        sv.add_subview(self.refresh_label)

    def _make_card(self, city, index, W, pad, card_h, gap):
        c = _colors()
        card_w = W - pad * 2
        y = gap + index * (card_h + gap)

        card = ui.View(frame=(pad, y, card_w, card_h))
        card.corner_radius = 20
        card.background_color = city['grad'][0]

        # Gradient overlay (second color band at bottom)
        overlay = ui.View(frame=(0, card_h * 0.5, card_w, card_h * 0.5))
        overlay.background_color = city['grad'][1]
        overlay.alpha = 0.6
        overlay.corner_radius = 20
        card.add_subview(overlay)

        # City name
        name_lbl = ui.Label(frame=(20, 16, card_w * 0.6, 28))
        name_lbl.text = city['name']
        name_lbl.font = ('<system-bold>', 24)
        name_lbl.text_color = 'white'
        card.add_subview(name_lbl)

        # Condition
        cond_lbl = ui.Label(frame=(20, 46, card_w * 0.6, 22))
        cond_lbl.text = city['cond']
        cond_lbl.font = ('<system>', 16)
        cond_lbl.text_color = (1, 1, 1, 0.8)
        card.add_subview(cond_lbl)

        # Emoji weather icon
        icon_lbl = ui.Label(frame=(card_w - 90, 10, 80, 70))
        icon_lbl.text = city['emoji']
        icon_lbl.font = ('<system>', 56)
        icon_lbl.alignment = ui.ALIGN_CENTER
        card.add_subview(icon_lbl)

        # Temperature
        temp_lbl = ui.Label(frame=(card_w - 110, 80, 100, 50))
        temp_lbl.text = f"{city['temp']}°"
        temp_lbl.font = ('<system-light>', 48)
        temp_lbl.text_color = 'white'
        temp_lbl.alignment = ui.ALIGN_RIGHT
        card.add_subview(temp_lbl)

        # Bottom info row
        info_y = card_h - 44
        hi_lo = ui.Label(frame=(20, info_y, 120, 20))
        hi_lo.text = f"↑{city['hi']}°  ↓{city['lo']}°"
        hi_lo.font = ('<system>', 14)
        hi_lo.text_color = (1, 1, 1, 0.7)
        card.add_subview(hi_lo)

        hum = ui.Label(frame=(150, info_y, 100, 20))
        hum.text = f"💧 {city['hum']}%"
        hum.font = ('<system>', 14)
        hum.text_color = (1, 1, 1, 0.7)
        card.add_subview(hum)

        wind = ui.Label(frame=(260, info_y, card_w - 280, 20))
        wind.text = city['wind']
        wind.font = ('<system>', 14)
        wind.text_color = (1, 1, 1, 0.7)
        card.add_subview(wind)

        # Tap to show detail
        tap_btn = ui.Button(frame=(0, 0, card_w, card_h))
        tap_btn.background_color = None
        tap_btn.title = ''
        tap_btn.action = lambda s, c=city: self._show_detail(c)
        card.add_subview(tap_btn)

        return card

    def _show_detail(self, city):
        W, H = ui.get_screen_size()
        c = _colors()

        detail = ui.View(frame=(0, 0, W, H))
        detail.background_color = city['grad'][0]
        detail.name = city['name']

        # Back button
        back = ui.Button(frame=(12, 54, 70, 36))
        back.title = '‹ 返回'
        back.font = ('<system>', 17)
        back.title_color = 'white'
        detail.add_subview(back)

        # Large emoji
        big_icon = ui.Label(frame=(W // 2 - 50, 100, 100, 100))
        big_icon.text = city['emoji']
        big_icon.font = ('<system>', 80)
        big_icon.alignment = ui.ALIGN_CENTER
        detail.add_subview(big_icon)

        # City & temp
        city_lbl = ui.Label(frame=(0, 200, W, 40))
        city_lbl.text = city['name']
        city_lbl.font = ('<system-bold>', 34)
        city_lbl.text_color = 'white'
        city_lbl.alignment = ui.ALIGN_CENTER
        detail.add_subview(city_lbl)

        temp_lbl = ui.Label(frame=(0, 240, W, 80))
        temp_lbl.text = f"{city['temp']}°"
        temp_lbl.font = ('<system-light>', 72)
        temp_lbl.text_color = 'white'
        temp_lbl.alignment = ui.ALIGN_CENTER
        detail.add_subview(temp_lbl)

        cond_lbl = ui.Label(frame=(0, 320, W, 28))
        cond_lbl.text = f"{city['cond']}  |  {city['wind']}"
        cond_lbl.font = ('<system>', 18)
        cond_lbl.text_color = (1, 1, 1, 0.8)
        cond_lbl.alignment = ui.ALIGN_CENTER
        detail.add_subview(cond_lbl)

        range_lbl = ui.Label(frame=(0, 350, W, 24))
        range_lbl.text = f"最高 {city['hi']}°   最低 {city['lo']}°   湿度 {city['hum']}%"
        range_lbl.font = ('<system>', 15)
        range_lbl.text_color = (1, 1, 1, 0.65)
        range_lbl.alignment = ui.ALIGN_CENTER
        detail.add_subview(range_lbl)

        # Hourly forecast card
        fc_card = ui.View(frame=(16, 400, W - 32, 140))
        fc_card.background_color = (1, 1, 1, 0.15)
        fc_card.corner_radius = 16
        detail.add_subview(fc_card)

        fc_title = ui.Label(frame=(16, 8, 200, 22))
        fc_title.text = '逐时预报'
        fc_title.font = ('<system-bold>', 14)
        fc_title.text_color = (1, 1, 1, 0.6)
        fc_card.add_subview(fc_title)

        hours = ['现在', '+2h', '+4h', '+6h', '+8h', '+10h']
        col_w = (W - 64) / 6
        for i, (t, icon) in enumerate(city['hourly']):
            x = 8 + i * col_w
            h_lbl = ui.Label(frame=(x, 34, col_w, 18))
            h_lbl.text = hours[i]
            h_lbl.font = ('<system>', 12)
            h_lbl.text_color = (1, 1, 1, 0.6)
            h_lbl.alignment = ui.ALIGN_CENTER
            fc_card.add_subview(h_lbl)

            i_lbl = ui.Label(frame=(x, 56, col_w, 34))
            i_lbl.text = icon
            i_lbl.font = ('<system>', 26)
            i_lbl.alignment = ui.ALIGN_CENTER
            fc_card.add_subview(i_lbl)

            t_lbl = ui.Label(frame=(x, 94, col_w, 22))
            t_lbl.text = f'{t}°'
            t_lbl.font = ('<system-bold>', 16)
            t_lbl.text_color = 'white'
            t_lbl.alignment = ui.ALIGN_CENTER
            fc_card.add_subview(t_lbl)

        nav = ui.NavigationView(detail)
        nav.frame = (0, 0, W, H)
        nav.navigation_bar_hidden = True

        def _go_back(sender):
            nav.pop_view()
            self.root.add_subview(self.scroll_view)

        back.action = _go_back
        self.scroll_view.hidden = True
        self.root.add_subview(nav)

    def present(self):
        self.root.present('fullscreen')


app = WeatherApp()
app.present()
