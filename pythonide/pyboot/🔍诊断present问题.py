#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
诊断present问题 - 检查为什么不是全屏和背景黑色
"""

import ui

print("=" * 60)
print("🔍 诊断present问题")
print("=" * 60)
print()

# 获取屏幕尺寸
w, h = ui.get_screen_size()
print(f"1. 屏幕尺寸: {w:.0f} x {h:.0f}")
print()

# 创建视图
print("2. 创建视图...")
v = ui.View()
print(f"   视图ID: {v._view_id}")
print()

# 设置frame
print("3. 设置frame...")
v.frame = (0, 0, w, h)
print(f"   设置的frame: (0, 0, {w:.0f}, {h:.0f})")
frame = v.frame
print(f"   读取的frame: {frame}")
print()

# 设置背景色
print("4. 设置背景色...")
v.background_color = 'white'
print(f"   设置的颜色: 'white'")
print()

# 添加一个大红色标签用于测试
print("5. 添加测试标签...")
label = ui.Label()
label.frame = (50, 100, w-100, 200)
label.text = "如果你能看到这个\n说明界面显示了\n\n检查:\n1.背景是白色?\n2.占满全屏?"
label.text_color = 'red'
label.font = ('System-Bold', 28)
label.number_of_lines = 0
label.alignment = ui.ALIGN_CENTER
label.background_color = 'yellow'  # 黄色背景更明显
v.add_subview(label)
print("   标签已添加")
print()

# 调用present
print("6. 调用present('fullscreen')...")
print("   ⚠️ 请查看Xcode控制台的调试输出！")
print()
v.present('fullscreen')

print()
print("=" * 60)
print("✅ present调用完成")
print("=" * 60)
print()
print("💡 请检查:")
print("   1. Xcode控制台是否有'🚀 [UIModule] present() 调用'")
print("   2. modalPresentationStyle是否为0（.fullScreen）")
print("   3. 界面背景是白色还是黑色？")
print("   4. 界面是全屏还是半屏？")
print("   5. 能看到红色文字的黄色标签吗？")
print()

# -*- coding: utf-8 -*-
"""
诊断present问题 - 检查为什么不是全屏和背景黑色
"""

import ui

print("=" * 60)
print("🔍 诊断present问题")
print("=" * 60)
print()

# 获取屏幕尺寸
w, h = ui.get_screen_size()
print(f"1. 屏幕尺寸: {w:.0f} x {h:.0f}")
print()

# 创建视图
print("2. 创建视图...")
v = ui.View()
print(f"   视图ID: {v._view_id}")
print()

# 设置frame
print("3. 设置frame...")
v.frame = (0, 0, w, h)
print(f"   设置的frame: (0, 0, {w:.0f}, {h:.0f})")
frame = v.frame
print(f"   读取的frame: {frame}")
print()

# 设置背景色
print("4. 设置背景色...")
v.background_color = 'white'
print(f"   设置的颜色: 'white'")
print()

# 添加一个大红色标签用于测试
print("5. 添加测试标签...")
label = ui.Label()
label.frame = (50, 100, w-100, 200)
label.text = "如果你能看到这个\n说明界面显示了\n\n检查:\n1.背景是白色?\n2.占满全屏?"
label.text_color = 'red'
label.font = ('System-Bold', 28)
label.number_of_lines = 0
label.alignment = ui.ALIGN_CENTER
label.background_color = 'yellow'  # 黄色背景更明显
v.add_subview(label)
print("   标签已添加")
print()

# 调用present
print("6. 调用present('fullscreen')...")
print("   ⚠️ 请查看Xcode控制台的调试输出！")
print()
v.present('fullscreen')

print()
print("=" * 60)
print("✅ present调用完成")
print("=" * 60)
print()
print("💡 请检查:")
print("   1. Xcode控制台是否有'🚀 [UIModule] present() 调用'")
print("   2. modalPresentationStyle是否为0（.fullScreen）")
print("   3. 界面背景是白色还是黑色？")
print("   4. 界面是全屏还是半屏？")
print("   5. 能看到红色文字的黄色标签吗？")
print()

# -*- coding: utf-8 -*-
"""
诊断present问题 - 检查为什么不是全屏和背景黑色
"""

import ui

print("=" * 60)
print("🔍 诊断present问题")
print("=" * 60)
print()

# 获取屏幕尺寸
w, h = ui.get_screen_size()
print(f"1. 屏幕尺寸: {w:.0f} x {h:.0f}")
print()

# 创建视图
print("2. 创建视图...")
v = ui.View()
print(f"   视图ID: {v._view_id}")
print()

# 设置frame
print("3. 设置frame...")
v.frame = (0, 0, w, h)
print(f"   设置的frame: (0, 0, {w:.0f}, {h:.0f})")
frame = v.frame
print(f"   读取的frame: {frame}")
print()

# 设置背景色
print("4. 设置背景色...")
v.background_color = 'white'
print(f"   设置的颜色: 'white'")
print()

# 添加一个大红色标签用于测试
print("5. 添加测试标签...")
label = ui.Label()
label.frame = (50, 100, w-100, 200)
label.text = "如果你能看到这个\n说明界面显示了\n\n检查:\n1.背景是白色?\n2.占满全屏?"
label.text_color = 'red'
label.font = ('System-Bold', 28)
label.number_of_lines = 0
label.alignment = ui.ALIGN_CENTER
label.background_color = 'yellow'  # 黄色背景更明显
v.add_subview(label)
print("   标签已添加")
print()

# 调用present
print("6. 调用present('fullscreen')...")
print("   ⚠️ 请查看Xcode控制台的调试输出！")
print()
v.present('fullscreen')

print()
print("=" * 60)
print("✅ present调用完成")
print("=" * 60)
print()
print("💡 请检查:")
print("   1. Xcode控制台是否有'🚀 [UIModule] present() 调用'")
print("   2. modalPresentationStyle是否为0（.fullScreen）")
print("   3. 界面背景是白色还是黑色？")
print("   4. 界面是全屏还是半屏？")
print("   5. 能看到红色文字的黄色标签吗？")
print()






