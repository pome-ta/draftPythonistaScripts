#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
背景色调试 - 找出为什么背景是黑色
"""

import ui

print("=" * 60)
print("🔍 背景色调试")
print("=" * 60)
print()

# 获取屏幕尺寸
w, h = ui.get_screen_size()
print(f"屏幕: {w:.0f} x {h:.0f}")
print()

# 测试颜色解析
print("测试颜色解析:")
colors = ['white', 'red', 'blue', 'green', '#FFFFFF']
for c in colors:
    rgba = ui.parse_color(c)
    print(f"  '{c}' → {rgba}")
print()

# 创建视图
print("创建视图...")
v = ui.View()
print(f"  viewID: {v._view_id}")
print()

# 设置frame
print("设置frame...")
v.frame = (0, 0, w, h)
print(f"  已设置frame: (0, 0, {w:.0f}, {h:.0f})")
print()

# ⚠️ 关键测试：设置多种颜色，看哪个生效
print("测试1: 设置红色背景...")
v.background_color = 'red'
print()

print("测试2: 改为白色背景...")
v.background_color = 'white'
print()

print("测试3: 改为蓝色背景...")
v.background_color = 'blue'
print()

print("测试4: 最后设置为白色...")
v.background_color = 'white'
print()

# 添加一个超大的绿色标签作为参照
print("添加绿色标签作为对比...")
label = ui.Label()
label.frame = (50, 200, w-100, 400)
label.text = "这是绿色背景的标签\n用来对比\n\n如果能看到绿色\n说明UI能显示颜色\n\n但View背景还是黑色\n说明View的背景色有问题"
label.text_color = 'white'
label.font = ('System-Bold', 24)
label.number_of_lines = 0
label.alignment = ui.ALIGN_CENTER
label.background_color = 'green'  # 绿色背景
label.corner_radius = 20
v.add_subview(label)
print()

print("=" * 60)
print("显示界面...")
print("⚠️ 请查看Xcode控制台的backgroundColor输出！")
print("=" * 60)
v.present('fullscreen')

print()
print("💡 检查:")
print("1. 能看到绿色标签吗？")
print("   - 如果能看到 → UI颜色功能正常")
print("   - 如果看不到 → UI颜色功能有问题")
print()
print("2. View背景是什么颜色？")
print("   - 白色 → 修复成功！✅")
print("   - 黑色 → View的background_color没生效❌")
print()
print("3. Xcode控制台显示的backgroundColor是什么？")
print("   - 查找'rootView最终backgroundColor'")
print("   - 应该是 Optional(...1 1 1 1) 表示白色")
print()

# -*- coding: utf-8 -*-
"""
背景色调试 - 找出为什么背景是黑色
"""

import ui

print("=" * 60)
print("🔍 背景色调试")
print("=" * 60)
print()

# 获取屏幕尺寸
w, h = ui.get_screen_size()
print(f"屏幕: {w:.0f} x {h:.0f}")
print()

# 测试颜色解析
print("测试颜色解析:")
colors = ['white', 'red', 'blue', 'green', '#FFFFFF']
for c in colors:
    rgba = ui.parse_color(c)
    print(f"  '{c}' → {rgba}")
print()

# 创建视图
print("创建视图...")
v = ui.View()
print(f"  viewID: {v._view_id}")
print()

# 设置frame
print("设置frame...")
v.frame = (0, 0, w, h)
print(f"  已设置frame: (0, 0, {w:.0f}, {h:.0f})")
print()

# ⚠️ 关键测试：设置多种颜色，看哪个生效
print("测试1: 设置红色背景...")
v.background_color = 'red'
print()

print("测试2: 改为白色背景...")
v.background_color = 'white'
print()

print("测试3: 改为蓝色背景...")
v.background_color = 'blue'
print()

print("测试4: 最后设置为白色...")
v.background_color = 'white'
print()

# 添加一个超大的绿色标签作为参照
print("添加绿色标签作为对比...")
label = ui.Label()
label.frame = (50, 200, w-100, 400)
label.text = "这是绿色背景的标签\n用来对比\n\n如果能看到绿色\n说明UI能显示颜色\n\n但View背景还是黑色\n说明View的背景色有问题"
label.text_color = 'white'
label.font = ('System-Bold', 24)
label.number_of_lines = 0
label.alignment = ui.ALIGN_CENTER
label.background_color = 'green'  # 绿色背景
label.corner_radius = 20
v.add_subview(label)
print()

print("=" * 60)
print("显示界面...")
print("⚠️ 请查看Xcode控制台的backgroundColor输出！")
print("=" * 60)
v.present('fullscreen')

print()
print("💡 检查:")
print("1. 能看到绿色标签吗？")
print("   - 如果能看到 → UI颜色功能正常")
print("   - 如果看不到 → UI颜色功能有问题")
print()
print("2. View背景是什么颜色？")
print("   - 白色 → 修复成功！✅")
print("   - 黑色 → View的background_color没生效❌")
print()
print("3. Xcode控制台显示的backgroundColor是什么？")
print("   - 查找'rootView最终backgroundColor'")
print("   - 应该是 Optional(...1 1 1 1) 表示白色")
print()

# -*- coding: utf-8 -*-
"""
背景色调试 - 找出为什么背景是黑色
"""

import ui

print("=" * 60)
print("🔍 背景色调试")
print("=" * 60)
print()

# 获取屏幕尺寸
w, h = ui.get_screen_size()
print(f"屏幕: {w:.0f} x {h:.0f}")
print()

# 测试颜色解析
print("测试颜色解析:")
colors = ['white', 'red', 'blue', 'green', '#FFFFFF']
for c in colors:
    rgba = ui.parse_color(c)
    print(f"  '{c}' → {rgba}")
print()

# 创建视图
print("创建视图...")
v = ui.View()
print(f"  viewID: {v._view_id}")
print()

# 设置frame
print("设置frame...")
v.frame = (0, 0, w, h)
print(f"  已设置frame: (0, 0, {w:.0f}, {h:.0f})")
print()

# ⚠️ 关键测试：设置多种颜色，看哪个生效
print("测试1: 设置红色背景...")
v.background_color = 'red'
print()

print("测试2: 改为白色背景...")
v.background_color = 'white'
print()

print("测试3: 改为蓝色背景...")
v.background_color = 'blue'
print()

print("测试4: 最后设置为白色...")
v.background_color = 'white'
print()

# 添加一个超大的绿色标签作为参照
print("添加绿色标签作为对比...")
label = ui.Label()
label.frame = (50, 200, w-100, 400)
label.text = "这是绿色背景的标签\n用来对比\n\n如果能看到绿色\n说明UI能显示颜色\n\n但View背景还是黑色\n说明View的背景色有问题"
label.text_color = 'white'
label.font = ('System-Bold', 24)
label.number_of_lines = 0
label.alignment = ui.ALIGN_CENTER
label.background_color = 'green'  # 绿色背景
label.corner_radius = 20
v.add_subview(label)
print()

print("=" * 60)
print("显示界面...")
print("⚠️ 请查看Xcode控制台的backgroundColor输出！")
print("=" * 60)
v.present('fullscreen')

print()
print("💡 检查:")
print("1. 能看到绿色标签吗？")
print("   - 如果能看到 → UI颜色功能正常")
print("   - 如果看不到 → UI颜色功能有问题")
print()
print("2. View背景是什么颜色？")
print("   - 白色 → 修复成功！✅")
print("   - 黑色 → View的background_color没生效❌")
print()
print("3. Xcode控制台显示的backgroundColor是什么？")
print("   - 查找'rootView最终backgroundColor'")
print("   - 应该是 Optional(...1 1 1 1) 表示白色")
print()






