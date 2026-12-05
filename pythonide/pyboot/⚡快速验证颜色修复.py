#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
快速验证颜色修复 - 只测试关键颜色
"""

import ui

print("=" * 60)
print("⚡ 快速验证颜色修复")
print("=" * 60)
print()

# 测试关键颜色
test_colors = [
    ('#a5a5a5', '灰色'),
    ('#ff9f0a', '橙色'),
    ('#333333', '深灰色'),
]

print("1. 测试颜色解析:")
for hex_color, name in test_colors:
    rgba = ui.parse_color(hex_color)
    print(f"   {hex_color} ({name}) → RGBA{rgba}")
    # 检查是否正确（不是黑色）
    if rgba == (0, 0, 0, 1):
        print(f"      ❌ 错误！解析成了黑色")
    else:
        print(f"      ✅ 正确！")
print()

# 创建简单视图
w, h = ui.get_screen_size()
v = ui.View()
v.frame = (0, 0, w, h)
v.background_color = 'white'

# 添加3个测试按钮
y = 200
for i, (hex_color, name) in enumerate(test_colors):
    btn = ui.Button()
    btn.frame = (50, y + i * 100, w - 100, 80)
    btn.title = f"{hex_color} - {name}"
    btn.background_color = hex_color
    btn.title_color = 'white'
    btn.corner_radius = 15
    v.add_subview(btn)
    print(f"   ✅ 添加 {hex_color} 按钮")

print()
print("2. 显示界面...")
print("=" * 60)
v.present('fullscreen')

print()
print("✅ 完成！")
print()
print("💡 检查:")
print("   1. 第一个按钮应该是灰色（不是黑色）")
print("   2. 第二个按钮应该是橙色（不是黑色）")
print("   3. 第三个按钮应该是深灰色（不是黑色）")
print()
print("如果所有按钮颜色都正确，说明修复成功！🎉")

# -*- coding: utf-8 -*-
"""
快速验证颜色修复 - 只测试关键颜色
"""

import ui

print("=" * 60)
print("⚡ 快速验证颜色修复")
print("=" * 60)
print()

# 测试关键颜色
test_colors = [
    ('#a5a5a5', '灰色'),
    ('#ff9f0a', '橙色'),
    ('#333333', '深灰色'),
]

print("1. 测试颜色解析:")
for hex_color, name in test_colors:
    rgba = ui.parse_color(hex_color)
    print(f"   {hex_color} ({name}) → RGBA{rgba}")
    # 检查是否正确（不是黑色）
    if rgba == (0, 0, 0, 1):
        print(f"      ❌ 错误！解析成了黑色")
    else:
        print(f"      ✅ 正确！")
print()

# 创建简单视图
w, h = ui.get_screen_size()
v = ui.View()
v.frame = (0, 0, w, h)
v.background_color = 'white'

# 添加3个测试按钮
y = 200
for i, (hex_color, name) in enumerate(test_colors):
    btn = ui.Button()
    btn.frame = (50, y + i * 100, w - 100, 80)
    btn.title = f"{hex_color} - {name}"
    btn.background_color = hex_color
    btn.title_color = 'white'
    btn.corner_radius = 15
    v.add_subview(btn)
    print(f"   ✅ 添加 {hex_color} 按钮")

print()
print("2. 显示界面...")
print("=" * 60)
v.present('fullscreen')

print()
print("✅ 完成！")
print()
print("💡 检查:")
print("   1. 第一个按钮应该是灰色（不是黑色）")
print("   2. 第二个按钮应该是橙色（不是黑色）")
print("   3. 第三个按钮应该是深灰色（不是黑色）")
print()
print("如果所有按钮颜色都正确，说明修复成功！🎉")

# -*- coding: utf-8 -*-
"""
快速验证颜色修复 - 只测试关键颜色
"""

import ui

print("=" * 60)
print("⚡ 快速验证颜色修复")
print("=" * 60)
print()

# 测试关键颜色
test_colors = [
    ('#a5a5a5', '灰色'),
    ('#ff9f0a', '橙色'),
    ('#333333', '深灰色'),
]

print("1. 测试颜色解析:")
for hex_color, name in test_colors:
    rgba = ui.parse_color(hex_color)
    print(f"   {hex_color} ({name}) → RGBA{rgba}")
    # 检查是否正确（不是黑色）
    if rgba == (0, 0, 0, 1):
        print(f"      ❌ 错误！解析成了黑色")
    else:
        print(f"      ✅ 正确！")
print()

# 创建简单视图
w, h = ui.get_screen_size()
v = ui.View()
v.frame = (0, 0, w, h)
v.background_color = 'white'

# 添加3个测试按钮
y = 200
for i, (hex_color, name) in enumerate(test_colors):
    btn = ui.Button()
    btn.frame = (50, y + i * 100, w - 100, 80)
    btn.title = f"{hex_color} - {name}"
    btn.background_color = hex_color
    btn.title_color = 'white'
    btn.corner_radius = 15
    v.add_subview(btn)
    print(f"   ✅ 添加 {hex_color} 按钮")

print()
print("2. 显示界面...")
print("=" * 60)
v.present('fullscreen')

print()
print("✅ 完成！")
print()
print("💡 检查:")
print("   1. 第一个按钮应该是灰色（不是黑色）")
print("   2. 第二个按钮应该是橙色（不是黑色）")
print("   3. 第三个按钮应该是深灰色（不是黑色）")
print()
print("如果所有按钮颜色都正确，说明修复成功！🎉")






