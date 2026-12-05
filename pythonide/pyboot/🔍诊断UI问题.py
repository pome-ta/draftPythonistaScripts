#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
UI问题诊断脚本 - 帮助定位问题根源
"""

import ui
import sys

print("=" * 60)
print("🔍 UI模块诊断工具")
print("=" * 60)

# 测试1: 导入模块
print("\n✅ 测试1: 模块导入")
print(f"   ui模块路径: {ui.__file__ if hasattr(ui, '__file__') else '内置模块'}")

# 测试2: 检查库初始化
print("\n✅ 测试2: ctypes库初始化")
try:
    lib = ui._init_lib()
    print(f"   库对象: {lib}")
    print(f"   ui_create_view函数: {hasattr(lib, 'ui_create_view')}")
    print(f"   ui_set_background_color函数: {hasattr(lib, 'ui_set_background_color')}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    sys.exit(1)

# 测试3: 创建视图
print("\n✅ 测试3: 创建基本视图")
try:
    v = ui.View()
    print(f"   视图ID: {v._view_id}")
    print(f"   视图对象: {v}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

# 测试4: 设置frame
print("\n✅ 测试4: 设置frame")
try:
    v.frame = (0, 0, 400, 600)
    frame = v.frame
    print(f"   设置的frame: (0, 0, 400, 600)")
    print(f"   读取的frame: {frame}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试5: 设置背景颜色
print("\n✅ 测试5: 设置背景颜色")
try:
    print("   尝试设置 'white'...")
    v.background_color = 'white'
    print(f"   ✅ 'white' 设置成功")
    
    print("   尝试设置 'blue'...")
    v.background_color = 'blue'
    print(f"   ✅ 'blue' 设置成功")
    
    print("   尝试设置 'red'...")
    v.background_color = 'red'
    print(f"   ✅ 'red' 设置成功")
    
    print("   尝试设置 '#FF5500'...")
    v.background_color = '#FF5500'
    print(f"   ✅ '#FF5500' 设置成功")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试6: 颜色解析
print("\n✅ 测试6: 颜色解析测试")
test_colors = ['white', 'black', 'red', 'green', 'blue', 'yellow', '#FF0000', '#00FF00']
for color_name in test_colors:
    rgba = ui.parse_color(color_name)
    print(f"   {color_name:12s} → RGBA{rgba}")

# 测试7: 创建子组件
print("\n✅ 测试7: 创建子组件")
try:
    btn = ui.Button()
    print(f"   Button ID: {btn._view_id}")
    
    label = ui.Label()
    print(f"   Label ID: {label._view_id}")
    
    field = ui.TextField()
    print(f"   TextField ID: {field._view_id}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试8: 设置子组件属性
print("\n✅ 测试8: 设置组件属性")
try:
    btn.frame = (50, 100, 200, 50)
    btn.title = "测试按钮"
    btn.background_color = 'blue'
    print(f"   ✅ Button属性设置成功")
    print(f"      title: {btn.title}")
    
    label.frame = (50, 200, 200, 50)
    label.text = "测试文字"
    label.text_color = 'red'
    print(f"   ✅ Label属性设置成功")
    print(f"      text: {label.text}")
    
    field.frame = (50, 300, 200, 40)
    field.placeholder = "输入框"
    print(f"   ✅ TextField属性设置成功")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试9: 添加子视图
print("\n✅ 测试9: 添加子视图")
try:
    v.add_subview(btn)
    print(f"   ✅ 添加Button成功")
    
    v.add_subview(label)
    print(f"   ✅ 添加Label成功")
    
    v.add_subview(field)
    print(f"   ✅ 添加TextField成功")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试10: 屏幕尺寸
print("\n✅ 测试10: 获取屏幕尺寸")
try:
    w, h = ui.get_screen_size()
    print(f"   屏幕: {w:.0f} x {h:.0f}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)
print("🎯 诊断完成！现在尝试显示界面...")
print("=" * 60)

# 测试11: 显示界面
print("\n✅ 测试11: 显示界面")
try:
    # 重新设置颜色，确保可见
    v.background_color = 'white'
    btn.background_color = 'blue'
    label.text_color = 'red'
    
    # 添加更明显的标记
    title = ui.Label()
    title.frame = (50, 50, 300, 50)
    title.text = "诊断测试界面"
    title.font = ('System-Bold', 28)
    title.text_color = 'black'
    title.alignment = ui.ALIGN_CENTER
    v.add_subview(title)
    
    info = ui.Label()
    info.frame = (50, 400, 300, 100)
    info.text = "如果你能看到这个界面\n说明UI模块基本正常\n\n但颜色可能还有问题"
    info.number_of_lines = 0
    info.alignment = ui.ALIGN_CENTER
    info.text_color = 'black'
    v.add_subview(info)
    
    print("   正在显示界面...")
    v.present('fullscreen')
    print("   ✅ present()调用成功")
    print("\n💡 请检查屏幕:")
    print("   1. 界面是否全屏显示？（不是半屏）")
    print("   2. 背景颜色是否是白色？")
    print("   3. 按钮是否是蓝色？")
    print("   4. 文字是否是红色？")
    print("   5. 有没有崩溃？")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)
print("✅ 诊断脚本执行完成")
print("=" * 60)

# -*- coding: utf-8 -*-
"""
UI问题诊断脚本 - 帮助定位问题根源
"""

import ui
import sys

print("=" * 60)
print("🔍 UI模块诊断工具")
print("=" * 60)

# 测试1: 导入模块
print("\n✅ 测试1: 模块导入")
print(f"   ui模块路径: {ui.__file__ if hasattr(ui, '__file__') else '内置模块'}")

# 测试2: 检查库初始化
print("\n✅ 测试2: ctypes库初始化")
try:
    lib = ui._init_lib()
    print(f"   库对象: {lib}")
    print(f"   ui_create_view函数: {hasattr(lib, 'ui_create_view')}")
    print(f"   ui_set_background_color函数: {hasattr(lib, 'ui_set_background_color')}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    sys.exit(1)

# 测试3: 创建视图
print("\n✅ 测试3: 创建基本视图")
try:
    v = ui.View()
    print(f"   视图ID: {v._view_id}")
    print(f"   视图对象: {v}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

# 测试4: 设置frame
print("\n✅ 测试4: 设置frame")
try:
    v.frame = (0, 0, 400, 600)
    frame = v.frame
    print(f"   设置的frame: (0, 0, 400, 600)")
    print(f"   读取的frame: {frame}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试5: 设置背景颜色
print("\n✅ 测试5: 设置背景颜色")
try:
    print("   尝试设置 'white'...")
    v.background_color = 'white'
    print(f"   ✅ 'white' 设置成功")
    
    print("   尝试设置 'blue'...")
    v.background_color = 'blue'
    print(f"   ✅ 'blue' 设置成功")
    
    print("   尝试设置 'red'...")
    v.background_color = 'red'
    print(f"   ✅ 'red' 设置成功")
    
    print("   尝试设置 '#FF5500'...")
    v.background_color = '#FF5500'
    print(f"   ✅ '#FF5500' 设置成功")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试6: 颜色解析
print("\n✅ 测试6: 颜色解析测试")
test_colors = ['white', 'black', 'red', 'green', 'blue', 'yellow', '#FF0000', '#00FF00']
for color_name in test_colors:
    rgba = ui.parse_color(color_name)
    print(f"   {color_name:12s} → RGBA{rgba}")

# 测试7: 创建子组件
print("\n✅ 测试7: 创建子组件")
try:
    btn = ui.Button()
    print(f"   Button ID: {btn._view_id}")
    
    label = ui.Label()
    print(f"   Label ID: {label._view_id}")
    
    field = ui.TextField()
    print(f"   TextField ID: {field._view_id}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试8: 设置子组件属性
print("\n✅ 测试8: 设置组件属性")
try:
    btn.frame = (50, 100, 200, 50)
    btn.title = "测试按钮"
    btn.background_color = 'blue'
    print(f"   ✅ Button属性设置成功")
    print(f"      title: {btn.title}")
    
    label.frame = (50, 200, 200, 50)
    label.text = "测试文字"
    label.text_color = 'red'
    print(f"   ✅ Label属性设置成功")
    print(f"      text: {label.text}")
    
    field.frame = (50, 300, 200, 40)
    field.placeholder = "输入框"
    print(f"   ✅ TextField属性设置成功")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试9: 添加子视图
print("\n✅ 测试9: 添加子视图")
try:
    v.add_subview(btn)
    print(f"   ✅ 添加Button成功")
    
    v.add_subview(label)
    print(f"   ✅ 添加Label成功")
    
    v.add_subview(field)
    print(f"   ✅ 添加TextField成功")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试10: 屏幕尺寸
print("\n✅ 测试10: 获取屏幕尺寸")
try:
    w, h = ui.get_screen_size()
    print(f"   屏幕: {w:.0f} x {h:.0f}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)
print("🎯 诊断完成！现在尝试显示界面...")
print("=" * 60)

# 测试11: 显示界面
print("\n✅ 测试11: 显示界面")
try:
    # 重新设置颜色，确保可见
    v.background_color = 'white'
    btn.background_color = 'blue'
    label.text_color = 'red'
    
    # 添加更明显的标记
    title = ui.Label()
    title.frame = (50, 50, 300, 50)
    title.text = "诊断测试界面"
    title.font = ('System-Bold', 28)
    title.text_color = 'black'
    title.alignment = ui.ALIGN_CENTER
    v.add_subview(title)
    
    info = ui.Label()
    info.frame = (50, 400, 300, 100)
    info.text = "如果你能看到这个界面\n说明UI模块基本正常\n\n但颜色可能还有问题"
    info.number_of_lines = 0
    info.alignment = ui.ALIGN_CENTER
    info.text_color = 'black'
    v.add_subview(info)
    
    print("   正在显示界面...")
    v.present('fullscreen')
    print("   ✅ present()调用成功")
    print("\n💡 请检查屏幕:")
    print("   1. 界面是否全屏显示？（不是半屏）")
    print("   2. 背景颜色是否是白色？")
    print("   3. 按钮是否是蓝色？")
    print("   4. 文字是否是红色？")
    print("   5. 有没有崩溃？")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)
print("✅ 诊断脚本执行完成")
print("=" * 60)

# -*- coding: utf-8 -*-
"""
UI问题诊断脚本 - 帮助定位问题根源
"""

import ui
import sys

print("=" * 60)
print("🔍 UI模块诊断工具")
print("=" * 60)

# 测试1: 导入模块
print("\n✅ 测试1: 模块导入")
print(f"   ui模块路径: {ui.__file__ if hasattr(ui, '__file__') else '内置模块'}")

# 测试2: 检查库初始化
print("\n✅ 测试2: ctypes库初始化")
try:
    lib = ui._init_lib()
    print(f"   库对象: {lib}")
    print(f"   ui_create_view函数: {hasattr(lib, 'ui_create_view')}")
    print(f"   ui_set_background_color函数: {hasattr(lib, 'ui_set_background_color')}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    sys.exit(1)

# 测试3: 创建视图
print("\n✅ 测试3: 创建基本视图")
try:
    v = ui.View()
    print(f"   视图ID: {v._view_id}")
    print(f"   视图对象: {v}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)

# 测试4: 设置frame
print("\n✅ 测试4: 设置frame")
try:
    v.frame = (0, 0, 400, 600)
    frame = v.frame
    print(f"   设置的frame: (0, 0, 400, 600)")
    print(f"   读取的frame: {frame}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试5: 设置背景颜色
print("\n✅ 测试5: 设置背景颜色")
try:
    print("   尝试设置 'white'...")
    v.background_color = 'white'
    print(f"   ✅ 'white' 设置成功")
    
    print("   尝试设置 'blue'...")
    v.background_color = 'blue'
    print(f"   ✅ 'blue' 设置成功")
    
    print("   尝试设置 'red'...")
    v.background_color = 'red'
    print(f"   ✅ 'red' 设置成功")
    
    print("   尝试设置 '#FF5500'...")
    v.background_color = '#FF5500'
    print(f"   ✅ '#FF5500' 设置成功")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试6: 颜色解析
print("\n✅ 测试6: 颜色解析测试")
test_colors = ['white', 'black', 'red', 'green', 'blue', 'yellow', '#FF0000', '#00FF00']
for color_name in test_colors:
    rgba = ui.parse_color(color_name)
    print(f"   {color_name:12s} → RGBA{rgba}")

# 测试7: 创建子组件
print("\n✅ 测试7: 创建子组件")
try:
    btn = ui.Button()
    print(f"   Button ID: {btn._view_id}")
    
    label = ui.Label()
    print(f"   Label ID: {label._view_id}")
    
    field = ui.TextField()
    print(f"   TextField ID: {field._view_id}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试8: 设置子组件属性
print("\n✅ 测试8: 设置组件属性")
try:
    btn.frame = (50, 100, 200, 50)
    btn.title = "测试按钮"
    btn.background_color = 'blue'
    print(f"   ✅ Button属性设置成功")
    print(f"      title: {btn.title}")
    
    label.frame = (50, 200, 200, 50)
    label.text = "测试文字"
    label.text_color = 'red'
    print(f"   ✅ Label属性设置成功")
    print(f"      text: {label.text}")
    
    field.frame = (50, 300, 200, 40)
    field.placeholder = "输入框"
    print(f"   ✅ TextField属性设置成功")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试9: 添加子视图
print("\n✅ 测试9: 添加子视图")
try:
    v.add_subview(btn)
    print(f"   ✅ 添加Button成功")
    
    v.add_subview(label)
    print(f"   ✅ 添加Label成功")
    
    v.add_subview(field)
    print(f"   ✅ 添加TextField成功")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

# 测试10: 屏幕尺寸
print("\n✅ 测试10: 获取屏幕尺寸")
try:
    w, h = ui.get_screen_size()
    print(f"   屏幕: {w:.0f} x {h:.0f}")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)
print("🎯 诊断完成！现在尝试显示界面...")
print("=" * 60)

# 测试11: 显示界面
print("\n✅ 测试11: 显示界面")
try:
    # 重新设置颜色，确保可见
    v.background_color = 'white'
    btn.background_color = 'blue'
    label.text_color = 'red'
    
    # 添加更明显的标记
    title = ui.Label()
    title.frame = (50, 50, 300, 50)
    title.text = "诊断测试界面"
    title.font = ('System-Bold', 28)
    title.text_color = 'black'
    title.alignment = ui.ALIGN_CENTER
    v.add_subview(title)
    
    info = ui.Label()
    info.frame = (50, 400, 300, 100)
    info.text = "如果你能看到这个界面\n说明UI模块基本正常\n\n但颜色可能还有问题"
    info.number_of_lines = 0
    info.alignment = ui.ALIGN_CENTER
    info.text_color = 'black'
    v.add_subview(info)
    
    print("   正在显示界面...")
    v.present('fullscreen')
    print("   ✅ present()调用成功")
    print("\n💡 请检查屏幕:")
    print("   1. 界面是否全屏显示？（不是半屏）")
    print("   2. 背景颜色是否是白色？")
    print("   3. 按钮是否是蓝色？")
    print("   4. 文字是否是红色？")
    print("   5. 有没有崩溃？")
except Exception as e:
    print(f"   ❌ 错误: {e}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)
print("✅ 诊断脚本执行完成")
print("=" * 60)






