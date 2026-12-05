#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
简单计算器 - 修复版
修复了按钮回调、颜色显示和布局问题
"""

import ui
import re

# 只允许安全的计算表达式
_allowed_pattern = re.compile(r'^[0-9+\-*/().\s]+$')

def safe_eval(expr: str):
    expr = expr.strip()
    if not expr:
        return ''
    if not _allowed_pattern.match(expr):
        return 'Error'
    try:
        result = eval(expr, {"__builtins__": None}, {})
        if isinstance(result, float):
            return str(int(result)) if result.is_integer() else str(result)
        return str(result)
    except Exception:
        return 'Error'

class SimpleCalculator(ui.View):
    def __init__(self, *args, **kwargs):
        # 获取屏幕尺寸
        screen_w, screen_h = ui.get_screen_size()
        
        # 计算器宽度：取屏幕宽度的90%，最大400
        calc_width = min(screen_w * 0.9, 400)
        calc_height = 600
        
        super().__init__(frame=(0, 0, calc_width, calc_height), *args, **kwargs)
        self.background_color = '#000000'  # 黑色背景
        self.name = '计算器'
        
        self.expr = '0'
        
        # 顶部显示区域
        self.display = ui.Label()
        # 显示区域占据上方更多空间
        self.display.frame = (10, 60, self.width - 20, 80)
        self.display.alignment = ui.ALIGN_RIGHT
        self.display.font = ('System', 48)
        self.display.text = '0'
        self.display.text_color = 'white'
        self.display.background_color = None
        self.add_subview(self.display)
        
        # 按钮布局
        buttons = [
            ['C', '+/-', '%', '/'],
            ['7', '8', '9', '*'],
            ['4', '5', '6', '-'],
            ['1', '2', '3', '+'],
            ['0', '',   '.', '='],
        ]
        
        margin = 10
        # 按钮宽度
        btn_w = (self.width - margin * 5) / 4.0
        btn_h = 65
        
        # 按钮起始Y位置（显示区域下方）
        start_y = 170
        
        for row_index, row in enumerate(buttons):
            for col_index, title in enumerate(row):
                if title == '':
                    continue
                
                x = margin + col_index * (btn_w + margin)
                y = start_y + row_index * (btn_h + margin)
                
                # 0键双倍宽度
                if title == '0' and row_index == 4 and col_index == 0:
                    width = btn_w * 2 + margin
                else:
                    width = btn_w
                
                btn = ui.Button(title=title)
                btn.frame = (x, y, width, btn_h)
                btn.font = ('System', 28)
                btn.corner_radius = width / 2  # 圆角
                
                # ✅ 修复：使用 title_color 而不是 tint_color
                if title in ['C', '+/-', '%']:
                    # 浅灰色按钮
                    btn.background_color = '#A5A5A5'
                    btn.title_color = '#000000'  # 黑色文字
                elif title in ['/', '*', '-', '+', '=']:
                    # 橙色按钮
                    btn.background_color = '#FF9F0A'
                    btn.title_color = '#FFFFFF'  # 白色文字
                else:
                    # 深灰色按钮（数字）
                    btn.background_color = '#333333'
                    btn.title_color = '#FFFFFF'  # 白色文字
                
                btn.action = self.button_tapped
                self.add_subview(btn)
        
        print("✅ 计算器初始化完成")
        print(f"   显示区域: {self.display.frame}")
        print(f"   计算器尺寸: {self.width} x {self.height}")
    
    def update_display(self):
        """更新显示区域"""
        print(f"🔄 [更新显示] expr = '{self.expr}'")
        self.display.text = self.expr
    
    def button_tapped(self, sender):
        """按钮点击回调"""
        text = sender.title
        print(f"🔘 [按钮点击] '{text}'")
        
        if text == 'C':
            self.expr = '0'
            self.update_display()
            return
        
        if text == '+/-':
            if self.expr.startswith('-'):
                self.expr = self.expr[1:]
            else:
                if self.expr != '0':
                    self.expr = '-' + self.expr
            self.update_display()
            return
        
        if text == '%':
            val = safe_eval(self.expr)
            if val not in ('Error', ''):
                try:
                    num = float(val) / 100.0
                    self.expr = str(int(num)) if num.is_integer() else str(num)
                except Exception:
                    self.expr = 'Error'
            else:
                self.expr = 'Error'
            self.update_display()
            return
        
        if text == '=':
            result = safe_eval(self.expr)
            self.expr = result if result != '' else '0'
            self.update_display()
            return
        
        # 普通数字/符号输入
        if self.expr == '0' and text in '0123456789':
            self.expr = text
        else:
            self.expr += text
        
        self.update_display()

def main():
    print("=" * 70)
    print("🔢 简单计算器 - 修复版")
    print("=" * 70)
    
    v = SimpleCalculator()
    v.present('fullscreen')
    
    print("""
✅ 计算器已启动！

📱 功能说明:
   • 点击数字按钮输入数字
   • 点击运算符进行计算
   • 点击 = 查看结果
   • 点击 C 清除
   • 点击 +/- 切换正负
   • 点击 % 转为百分比

🐛 修复内容:
   1. ✅ 使用 title_color 替代 tint_color
   2. ✅ 按钮文字颜色正确显示
   3. ✅ 布局居中优化
   4. ✅ 添加调试日志

💡 调试提示:
   • 查看控制台的 [按钮点击] 和 [更新显示] 日志
   • 如果点击无反应，查看是否有错误信息
    
""")
    print("=" * 70)

if __name__ == '__main__':
    main()






