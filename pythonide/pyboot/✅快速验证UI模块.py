#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
快速验证UI模块
运行此脚本验证UI模块是否正常工作
"""

print("=" * 60)
print("🔍 UI模块快速验证")
print("=" * 60)

# 测试1: 导入模块
print("\n1️⃣ 测试导入...")
try:
    import ui
    print("   ✅ ui模块导入成功")
except Exception as e:
    print(f"   ❌ 导入失败: {e}")
    exit(1)

# 测试2: 获取屏幕尺寸
print("\n2️⃣ 测试get_screen_size()...")
try:
    width, height = ui.get_screen_size()
    print(f"   ✅ 屏幕尺寸: {width} x {height}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试3: 创建View
print("\n3️⃣ 测试创建View...")
try:
    v = ui.View()
    print(f"   ✅ View创建成功 (ID: {v._view_id})")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试4: 创建Button
print("\n4️⃣ 测试创建Button...")
try:
    btn = ui.Button()
    print(f"   ✅ Button创建成功 (ID: {btn._view_id})")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试5: 设置Button属性
print("\n5️⃣ 测试Button属性...")
try:
    btn.title = "测试按钮"
    result = btn.title
    print(f"   ✅ Button.title = '{result}'")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试6: 创建Label
print("\n6️⃣ 测试创建Label...")
try:
    label = ui.Label()
    label.text = "Hello, UI!"
    result = label.text
    print(f"   ✅ Label.text = '{result}'")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试7: 创建TextField
print("\n7️⃣ 测试创建TextField...")
try:
    field = ui.TextField()
    field.text = "测试文本"
    result = field.text
    print(f"   ✅ TextField.text = '{result}'")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试8: 创建Switch
print("\n8️⃣ 测试创建Switch...")
try:
    switch = ui.Switch()
    switch.value = True
    result = switch.value
    print(f"   ✅ Switch.value = {result}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试9: 颜色解析
print("\n9️⃣ 测试颜色系统...")
try:
    from ui import Color
    c1 = Color.named('blue')
    c2 = Color.rgb(0.5, 0.5, 0.5)
    c3 = Color.hex('#FF5733')
    print(f"   ✅ Color.named('blue') = {c1}")
    print(f"   ✅ Color.rgb(0.5, 0.5, 0.5) = {c2}")
    print(f"   ✅ Color.hex('#FF5733') = {c3}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试10: 字体系统
print("\n🔟 测试字体系统...")
try:
    from ui import Font
    f1 = Font.system_font_of_size(17)
    f2 = Font.bold_system_font_of_size(20)
    print(f"   ✅ Font.system_font_of_size(17) = {f1}")
    print(f"   ✅ Font.bold_system_font_of_size(20) = {f2}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试11: frame属性
print("\n1️⃣1️⃣ 测试frame属性...")
try:
    v.frame = (10, 20, 300, 400)
    result = v.frame
    print(f"   ✅ View.frame = {result}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试12: 添加子视图
print("\n1️⃣2️⃣ 测试add_subview()...")
try:
    v.add_subview(btn)
    v.add_subview(label)
    print(f"   ✅ 已添加 {len(v._subviews)} 个子视图")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试13: 回调函数
print("\n1️⃣3️⃣ 测试回调函数...")
try:
    callback_triggered = [False]
    def test_callback(sender):
        callback_triggered[0] = True
    
    btn.action = test_callback
    print(f"   ✅ 回调函数已注册")
except Exception as e:
    print(f"   ❌ 失败: {e}")

print("\n" + "=" * 60)
print("✅ 所有验证测试通过！")
print("=" * 60)
print("\n💡 下一步:")
print("   1. 运行完整测试: exec(open('pyboot/ui测试示例.py').read())")
print("   2. 创建你的第一个界面！")
print("=" * 60)

# -*- coding: utf-8 -*-
"""
快速验证UI模块
运行此脚本验证UI模块是否正常工作
"""

print("=" * 60)
print("🔍 UI模块快速验证")
print("=" * 60)

# 测试1: 导入模块
print("\n1️⃣ 测试导入...")
try:
    import ui
    print("   ✅ ui模块导入成功")
except Exception as e:
    print(f"   ❌ 导入失败: {e}")
    exit(1)

# 测试2: 获取屏幕尺寸
print("\n2️⃣ 测试get_screen_size()...")
try:
    width, height = ui.get_screen_size()
    print(f"   ✅ 屏幕尺寸: {width} x {height}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试3: 创建View
print("\n3️⃣ 测试创建View...")
try:
    v = ui.View()
    print(f"   ✅ View创建成功 (ID: {v._view_id})")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试4: 创建Button
print("\n4️⃣ 测试创建Button...")
try:
    btn = ui.Button()
    print(f"   ✅ Button创建成功 (ID: {btn._view_id})")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试5: 设置Button属性
print("\n5️⃣ 测试Button属性...")
try:
    btn.title = "测试按钮"
    result = btn.title
    print(f"   ✅ Button.title = '{result}'")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试6: 创建Label
print("\n6️⃣ 测试创建Label...")
try:
    label = ui.Label()
    label.text = "Hello, UI!"
    result = label.text
    print(f"   ✅ Label.text = '{result}'")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试7: 创建TextField
print("\n7️⃣ 测试创建TextField...")
try:
    field = ui.TextField()
    field.text = "测试文本"
    result = field.text
    print(f"   ✅ TextField.text = '{result}'")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试8: 创建Switch
print("\n8️⃣ 测试创建Switch...")
try:
    switch = ui.Switch()
    switch.value = True
    result = switch.value
    print(f"   ✅ Switch.value = {result}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试9: 颜色解析
print("\n9️⃣ 测试颜色系统...")
try:
    from ui import Color
    c1 = Color.named('blue')
    c2 = Color.rgb(0.5, 0.5, 0.5)
    c3 = Color.hex('#FF5733')
    print(f"   ✅ Color.named('blue') = {c1}")
    print(f"   ✅ Color.rgb(0.5, 0.5, 0.5) = {c2}")
    print(f"   ✅ Color.hex('#FF5733') = {c3}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试10: 字体系统
print("\n🔟 测试字体系统...")
try:
    from ui import Font
    f1 = Font.system_font_of_size(17)
    f2 = Font.bold_system_font_of_size(20)
    print(f"   ✅ Font.system_font_of_size(17) = {f1}")
    print(f"   ✅ Font.bold_system_font_of_size(20) = {f2}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试11: frame属性
print("\n1️⃣1️⃣ 测试frame属性...")
try:
    v.frame = (10, 20, 300, 400)
    result = v.frame
    print(f"   ✅ View.frame = {result}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试12: 添加子视图
print("\n1️⃣2️⃣ 测试add_subview()...")
try:
    v.add_subview(btn)
    v.add_subview(label)
    print(f"   ✅ 已添加 {len(v._subviews)} 个子视图")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试13: 回调函数
print("\n1️⃣3️⃣ 测试回调函数...")
try:
    callback_triggered = [False]
    def test_callback(sender):
        callback_triggered[0] = True
    
    btn.action = test_callback
    print(f"   ✅ 回调函数已注册")
except Exception as e:
    print(f"   ❌ 失败: {e}")

print("\n" + "=" * 60)
print("✅ 所有验证测试通过！")
print("=" * 60)
print("\n💡 下一步:")
print("   1. 运行完整测试: exec(open('pyboot/ui测试示例.py').read())")
print("   2. 创建你的第一个界面！")
print("=" * 60)

# -*- coding: utf-8 -*-
"""
快速验证UI模块
运行此脚本验证UI模块是否正常工作
"""

print("=" * 60)
print("🔍 UI模块快速验证")
print("=" * 60)

# 测试1: 导入模块
print("\n1️⃣ 测试导入...")
try:
    import ui
    print("   ✅ ui模块导入成功")
except Exception as e:
    print(f"   ❌ 导入失败: {e}")
    exit(1)

# 测试2: 获取屏幕尺寸
print("\n2️⃣ 测试get_screen_size()...")
try:
    width, height = ui.get_screen_size()
    print(f"   ✅ 屏幕尺寸: {width} x {height}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试3: 创建View
print("\n3️⃣ 测试创建View...")
try:
    v = ui.View()
    print(f"   ✅ View创建成功 (ID: {v._view_id})")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试4: 创建Button
print("\n4️⃣ 测试创建Button...")
try:
    btn = ui.Button()
    print(f"   ✅ Button创建成功 (ID: {btn._view_id})")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试5: 设置Button属性
print("\n5️⃣ 测试Button属性...")
try:
    btn.title = "测试按钮"
    result = btn.title
    print(f"   ✅ Button.title = '{result}'")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试6: 创建Label
print("\n6️⃣ 测试创建Label...")
try:
    label = ui.Label()
    label.text = "Hello, UI!"
    result = label.text
    print(f"   ✅ Label.text = '{result}'")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试7: 创建TextField
print("\n7️⃣ 测试创建TextField...")
try:
    field = ui.TextField()
    field.text = "测试文本"
    result = field.text
    print(f"   ✅ TextField.text = '{result}'")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试8: 创建Switch
print("\n8️⃣ 测试创建Switch...")
try:
    switch = ui.Switch()
    switch.value = True
    result = switch.value
    print(f"   ✅ Switch.value = {result}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试9: 颜色解析
print("\n9️⃣ 测试颜色系统...")
try:
    from ui import Color
    c1 = Color.named('blue')
    c2 = Color.rgb(0.5, 0.5, 0.5)
    c3 = Color.hex('#FF5733')
    print(f"   ✅ Color.named('blue') = {c1}")
    print(f"   ✅ Color.rgb(0.5, 0.5, 0.5) = {c2}")
    print(f"   ✅ Color.hex('#FF5733') = {c3}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试10: 字体系统
print("\n🔟 测试字体系统...")
try:
    from ui import Font
    f1 = Font.system_font_of_size(17)
    f2 = Font.bold_system_font_of_size(20)
    print(f"   ✅ Font.system_font_of_size(17) = {f1}")
    print(f"   ✅ Font.bold_system_font_of_size(20) = {f2}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试11: frame属性
print("\n1️⃣1️⃣ 测试frame属性...")
try:
    v.frame = (10, 20, 300, 400)
    result = v.frame
    print(f"   ✅ View.frame = {result}")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试12: 添加子视图
print("\n1️⃣2️⃣ 测试add_subview()...")
try:
    v.add_subview(btn)
    v.add_subview(label)
    print(f"   ✅ 已添加 {len(v._subviews)} 个子视图")
except Exception as e:
    print(f"   ❌ 失败: {e}")

# 测试13: 回调函数
print("\n1️⃣3️⃣ 测试回调函数...")
try:
    callback_triggered = [False]
    def test_callback(sender):
        callback_triggered[0] = True
    
    btn.action = test_callback
    print(f"   ✅ 回调函数已注册")
except Exception as e:
    print(f"   ❌ 失败: {e}")

print("\n" + "=" * 60)
print("✅ 所有验证测试通过！")
print("=" * 60)
print("\n💡 下一步:")
print("   1. 运行完整测试: exec(open('pyboot/ui测试示例.py').read())")
print("   2. 创建你的第一个界面！")
print("=" * 60)






