# -*- coding: utf-8 -*-
"""计算器 - iOS 风格计算器，暗色主题 + 橙色强调"""
import ui
import math

CLR_BG = '#000000'
CLR_DISPLAY = '#000000'
CLR_NUM = '#333333'
CLR_NUM_HL = '#505050'
CLR_OP = '#FF9500'
CLR_OP_HL = '#FFB143'
CLR_FUNC = '#A5A5A5'
CLR_FUNC_HL = '#D4D4D2'
CLR_TEXT = 'white'
CLR_OP_TEXT = 'white'


class Calculator:
    def __init__(self):
        self.current = '0'
        self.previous = ''
        self.operation = None
        self.should_reset = False
        self._build_ui()

    def _build_ui(self):
        W, H = ui.get_screen_size()
        self.root = ui.View(frame=(0, 0, W, H))
        self.root.background_color = CLR_BG
        self.root.name = '计算器'

        pad = 12
        btn_gap = 12
        cols = 4
        avail_w = W - pad * 2 - btn_gap * (cols - 1)
        btn_size = avail_w / cols
        rows_data = [
            [('C', 'func'), ('±', 'func'), ('%', 'func'), ('÷', 'op')],
            [('7', 'num'), ('8', 'num'), ('9', 'num'), ('×', 'op')],
            [('4', 'num'), ('5', 'num'), ('6', 'num'), ('−', 'op')],
            [('1', 'num'), ('2', 'num'), ('3', 'num'), ('+', 'op')],
            [('0', 'num_wide'), ('.', 'num'), ('=', 'op')],
        ]

        total_rows = len(rows_data)
        grid_h = total_rows * btn_size + (total_rows - 1) * btn_gap
        display_h = H - grid_h - pad * 3 - 40
        start_y = display_h + pad + 20

        # Display
        self.display_label = ui.Label(frame=(pad, 50, W - pad * 2, display_h - 30))
        self.display_label.text = '0'
        self.display_label.text_color = CLR_TEXT
        self.display_label.font = ('<system-light>', 80)
        self.display_label.alignment = ui.ALIGN_RIGHT
        self.display_label.number_of_lines = 1
        self.display_label.scales_font = True
        self.display_label.min_font_scale = 0.35
        self.root.add_subview(self.display_label)

        self.expr_label = ui.Label(frame=(pad, 40, W - pad * 2, 30))
        self.expr_label.text = ''
        self.expr_label.text_color = '#8E8E93'
        self.expr_label.font = ('<system>', 18)
        self.expr_label.alignment = ui.ALIGN_RIGHT
        self.root.add_subview(self.expr_label)

        # Buttons
        self.buttons = []
        self.active_op_btn = None

        for r_idx, row in enumerate(rows_data):
            x = pad
            y = start_y + r_idx * (btn_size + btn_gap)
            col_offset = 0
            for label_text, kind in row:
                if kind == 'num_wide':
                    bw = btn_size * 2 + btn_gap
                else:
                    bw = btn_size

                btn = ui.Button(frame=(x, y, bw, btn_size))
                btn.corner_radius = btn_size / 2
                btn.title = label_text
                btn.font = ('<system>', 30) if kind == 'func' else ('<system-light>', 34)

                if kind == 'num' or kind == 'num_wide':
                    btn.background_color = CLR_NUM
                    btn.title_color = CLR_TEXT
                elif kind == 'op':
                    btn.background_color = CLR_OP
                    btn.title_color = CLR_OP_TEXT
                else:
                    btn.background_color = CLR_FUNC
                    btn.title_color = '#000000'

                btn.action = self._make_action(label_text, kind, btn)
                self.root.add_subview(btn)
                self.buttons.append((btn, kind))

                x += bw + btn_gap
                col_offset += 1

    def _make_action(self, label_text, kind, btn):
        def action(sender):
            self._flash(btn, kind)
            if label_text == 'C':
                self._clear()
            elif label_text == '±':
                self._negate()
            elif label_text == '%':
                self._percent()
            elif label_text == '=':
                self._equals()
            elif kind == 'op':
                self._set_operation(label_text, btn)
            else:
                self._input_digit(label_text)
        return action

    def _flash(self, btn, kind):
        if kind == 'num' or kind == 'num_wide':
            orig, hl = CLR_NUM, CLR_NUM_HL
        elif kind == 'op':
            orig, hl = CLR_OP, CLR_OP_HL
        else:
            orig, hl = CLR_FUNC, CLR_FUNC_HL
        btn.background_color = hl
        ui.delay(0.12, lambda: setattr(btn, 'background_color', orig))

    def _update_display(self):
        text = self.current
        if '.' not in text and text.replace('-', '').isdigit() and len(text.replace('-', '')) > 3:
            negative = text.startswith('-')
            digits = text.lstrip('-')
            formatted = ''
            for i, ch in enumerate(reversed(digits)):
                if i > 0 and i % 3 == 0:
                    formatted = ',' + formatted
                formatted = ch + formatted
            text = '-' + formatted if negative else formatted
        self.display_label.text = text

        if self.operation and self.previous:
            self.expr_label.text = f'{self.previous} {self.operation}'
        else:
            self.expr_label.text = ''

    def _input_digit(self, d):
        if self.active_op_btn:
            self.active_op_btn.background_color = CLR_OP
            self.active_op_btn = None

        if self.should_reset:
            self.current = '0'
            self.should_reset = False

        if d == '.':
            if '.' not in self.current:
                self.current += '.'
        else:
            if self.current == '0':
                self.current = d
            elif self.current == '-0':
                self.current = '-' + d
            else:
                if len(self.current.replace('-', '').replace('.', '')) < 12:
                    self.current += d
        self._update_display()

    def _clear(self):
        self.current = '0'
        self.previous = ''
        self.operation = None
        self.should_reset = False
        if self.active_op_btn:
            self.active_op_btn.background_color = CLR_OP
            self.active_op_btn = None
        self._update_display()

    def _negate(self):
        if self.current == '0':
            return
        if self.current.startswith('-'):
            self.current = self.current[1:]
        else:
            self.current = '-' + self.current
        self._update_display()

    def _percent(self):
        try:
            val = float(self.current) / 100.0
            self.current = self._format_result(val)
        except ValueError:
            pass
        self._update_display()

    def _set_operation(self, op, btn):
        if self.operation and not self.should_reset:
            self._compute()
        self.previous = self.current
        self.operation = op
        self.should_reset = True

        if self.active_op_btn:
            self.active_op_btn.background_color = CLR_OP
        btn.background_color = 'white'
        btn.title_color = CLR_OP
        self.active_op_btn = btn
        ui.delay(0.01, lambda: setattr(btn, 'title_color', CLR_OP))
        self._update_display()

    def _equals(self):
        if self.operation:
            self._compute()
        self.operation = None
        self.previous = ''
        self.should_reset = True
        if self.active_op_btn:
            self.active_op_btn.background_color = CLR_OP
            self.active_op_btn.title_color = 'white'
            self.active_op_btn = None
        self._update_display()

    def _compute(self):
        try:
            a = float(self.previous) if self.previous else 0
            b = float(self.current)
            if self.operation == '+':
                result = a + b
            elif self.operation == '−':
                result = a - b
            elif self.operation == '×':
                result = a * b
            elif self.operation == '÷':
                if b == 0:
                    self.current = '错误'
                    return
                result = a / b
            else:
                return
            self.current = self._format_result(result)
        except (ValueError, OverflowError):
            self.current = '错误'

    def _format_result(self, val):
        if val == int(val) and abs(val) < 1e15:
            return str(int(val))
        s = f'{val:.10g}'
        return s

    def present(self):
        self.root.present('fullscreen')


calc = Calculator()
calc.present()
