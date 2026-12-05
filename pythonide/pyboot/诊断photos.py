"""
Photos模块诊断脚本
自动检测问题并给出解决方案
"""

import sys
import os

print("🔍 Photos模块诊断工具")
print("=" * 60)

# 检查1: sys.path
print("\n✓ 检查1: Python路径配置")
print("-" * 60)
print("sys.path:")
for i, path in enumerate(sys.path, 1):
    print(f"  {i}. {path}")
    if 'pyboot' in path:
        print(f"     ✅ 找到pyboot路径")

# 检查2: photos.py是否存在
print("\n✓ 检查2: photos.py文件")
print("-" * 60)
found_photos = False
for path in sys.path:
    photos_file = os.path.join(path, 'photos.py')
    if os.path.exists(photos_file):
        print(f"✅ 找到: {photos_file}")
        found_photos = True
        break

if not found_photos:
    print("❌ 未找到photos.py文件")
    print("   解决方案：")
    print("   1. 确保photos.py在pyboot目录下")
    print("   2. 检查Xcode项目是否包含pyboot目录")
    print("   3. 重新编译应用")

# 检查3: 导入photos模块
print("\n✓ 检查3: 导入photos模块")
print("-" * 60)
try:
    import photos
    print("✅ photos模块导入成功")
except ImportError as e:
    print(f"❌ 导入失败: {e}")
    print("\n可能原因：")
    print("  1. photos.py不在sys.path中")
    print("  2. photos.py有语法错误")
    print("  3. 依赖的库缺失")
    sys.exit(1)

# 检查4: ctypes库
print("\n✓ 检查4: ctypes库")
print("-" * 60)
try:
    import ctypes
    print("✅ ctypes库可用")
except ImportError:
    print("❌ ctypes库不可用")
    print("   这不应该发生，ctypes是Python标准库")
    sys.exit(1)

# 检查5: C函数桥接
print("\n✓ 检查5: C函数桥接")
print("-" * 60)
try:
    lib = ctypes.CDLL(None)
    print("✅ 成功加载主程序符号表")
    
    # 尝试查找导出的函数
    try:
        func = lib.photos_pick_image_data
        print("✅ 找到photos_pick_image_data函数")
    except AttributeError:
        print("❌ 未找到photos_pick_image_data函数")
        print("\n可能原因：")
        print("  1. PhotosBridge.swift未被编译")
        print("  2. C函数未正确导出(@_cdecl)")
        print("  3. 需要在Xcode Build Settings中添加:")
        print("     Other Linker Flags: -Xlinker -export_dynamic")
        print("\n解决方案：")
        print("  1. 打开Xcode项目")
        print("  2. 确认PhotosBridge.swift在Compile Sources中")
        print("  3. Clean Build Folder (Cmd+Shift+K)")
        print("  4. 重新编译 (Cmd+B)")
        sys.exit(1)
        
except Exception as e:
    print(f"❌ 加载失败: {e}")
    sys.exit(1)

# 检查6: photos模块可用性
print("\n✓ 检查6: photos模块可用性")
print("-" * 60)
if hasattr(photos, 'is_available'):
    if photos.is_available():
        print("✅ photos模块完全可用")
    else:
        print("❌ photos模块不可用")
        print("\n可能原因：")
        print("  1. C桥接函数未正确导出")
        print("  2. PhotosBridge.swift编译失败")
else:
    print("⚠️ photos模块没有is_available方法")

# 检查7: PIL库
print("\n✓ 检查7: PIL/Pillow库")
print("-" * 60)
try:
    from PIL import Image
    print("✅ PIL库可用")
    print(f"   PIL版本: {Image.__version__ if hasattr(Image, '__version__') else '未知'}")
except ImportError:
    print("⚠️ PIL库不可用")
    print("   某些功能会受限（raw_data模式仍可用）")

# 检查8: 权限配置
print("\n✓ 检查8: Info.plist权限配置")
print("-" * 60)
print("需要检查的权限：")
print("  1. NSPhotoLibraryUsageDescription - 照片库读取")
print("  2. NSPhotoLibraryAddUsageDescription - 照片库保存")
print("  3. NSCameraUsageDescription - 相机访问")
print("\n⚠️ 需要手动在Xcode中检查Info.plist")

# 检查9: 测试基本功能
print("\n✓ 检查9: API可用性测试")
print("-" * 60)
api_list = [
    'pick_image',
    'capture_image',
    'save_image',
    'get_assets',
    'pick_asset',
    'Asset',
]

all_ok = True
for api in api_list:
    if hasattr(photos, api):
        print(f"  ✅ photos.{api}")
    else:
        print(f"  ❌ photos.{api} - 缺失！")
        all_ok = False

# 最终报告
print("\n" + "=" * 60)
print("📋 诊断总结")
print("=" * 60)

if not found_photos:
    print("❌ 严重问题：photos.py文件未找到")
    print("\n立即修复：")
    print("  1. 确保photos.py在 App.app/pyboot/ 目录")
    print("  2. 在Xcode中添加pyboot文件夹到项目")
    print("  3. 确保pyboot文件夹在Copy Bundle Resources中")
    
elif not all_ok:
    print("❌ photos模块不完整")
    print("\n立即修复：")
    print("  1. 检查photos.py是否完整")
    print("  2. 重新复制photos.py文件")
    
else:
    print("✅ photos模块基础检查通过")
    print("\n如果仍然无法使用，请尝试：")
    print("  1. 运行简单测试:")
    print("     img = photos.pick_image()")
    print("     print(img)")
    print()
    print("  2. 查看具体错误信息")
    print("  3. 检查iOS权限设置:")
    print("     设置 → 隐私 → 照片 → Py编程IDE")

print("\n" + "=" * 60)
print("💡 获取详细错误信息的方法:")
print("=" * 60)
print("""
try:
    import photos
    img = photos.pick_image()
    print(f"结果: {img}")
except Exception as e:
    print(f"错误: {e}")
    import traceback
    traceback.print_exc()
""")

print("\n如果看到具体错误信息，请告诉我，我会帮你解决！")

Photos模块诊断脚本
自动检测问题并给出解决方案
"""

import sys
import os

print("🔍 Photos模块诊断工具")
print("=" * 60)

# 检查1: sys.path
print("\n✓ 检查1: Python路径配置")
print("-" * 60)
print("sys.path:")
for i, path in enumerate(sys.path, 1):
    print(f"  {i}. {path}")
    if 'pyboot' in path:
        print(f"     ✅ 找到pyboot路径")

# 检查2: photos.py是否存在
print("\n✓ 检查2: photos.py文件")
print("-" * 60)
found_photos = False
for path in sys.path:
    photos_file = os.path.join(path, 'photos.py')
    if os.path.exists(photos_file):
        print(f"✅ 找到: {photos_file}")
        found_photos = True
        break

if not found_photos:
    print("❌ 未找到photos.py文件")
    print("   解决方案：")
    print("   1. 确保photos.py在pyboot目录下")
    print("   2. 检查Xcode项目是否包含pyboot目录")
    print("   3. 重新编译应用")

# 检查3: 导入photos模块
print("\n✓ 检查3: 导入photos模块")
print("-" * 60)
try:
    import photos
    print("✅ photos模块导入成功")
except ImportError as e:
    print(f"❌ 导入失败: {e}")
    print("\n可能原因：")
    print("  1. photos.py不在sys.path中")
    print("  2. photos.py有语法错误")
    print("  3. 依赖的库缺失")
    sys.exit(1)

# 检查4: ctypes库
print("\n✓ 检查4: ctypes库")
print("-" * 60)
try:
    import ctypes
    print("✅ ctypes库可用")
except ImportError:
    print("❌ ctypes库不可用")
    print("   这不应该发生，ctypes是Python标准库")
    sys.exit(1)

# 检查5: C函数桥接
print("\n✓ 检查5: C函数桥接")
print("-" * 60)
try:
    lib = ctypes.CDLL(None)
    print("✅ 成功加载主程序符号表")
    
    # 尝试查找导出的函数
    try:
        func = lib.photos_pick_image_data
        print("✅ 找到photos_pick_image_data函数")
    except AttributeError:
        print("❌ 未找到photos_pick_image_data函数")
        print("\n可能原因：")
        print("  1. PhotosBridge.swift未被编译")
        print("  2. C函数未正确导出(@_cdecl)")
        print("  3. 需要在Xcode Build Settings中添加:")
        print("     Other Linker Flags: -Xlinker -export_dynamic")
        print("\n解决方案：")
        print("  1. 打开Xcode项目")
        print("  2. 确认PhotosBridge.swift在Compile Sources中")
        print("  3. Clean Build Folder (Cmd+Shift+K)")
        print("  4. 重新编译 (Cmd+B)")
        sys.exit(1)
        
except Exception as e:
    print(f"❌ 加载失败: {e}")
    sys.exit(1)

# 检查6: photos模块可用性
print("\n✓ 检查6: photos模块可用性")
print("-" * 60)
if hasattr(photos, 'is_available'):
    if photos.is_available():
        print("✅ photos模块完全可用")
    else:
        print("❌ photos模块不可用")
        print("\n可能原因：")
        print("  1. C桥接函数未正确导出")
        print("  2. PhotosBridge.swift编译失败")
else:
    print("⚠️ photos模块没有is_available方法")

# 检查7: PIL库
print("\n✓ 检查7: PIL/Pillow库")
print("-" * 60)
try:
    from PIL import Image
    print("✅ PIL库可用")
    print(f"   PIL版本: {Image.__version__ if hasattr(Image, '__version__') else '未知'}")
except ImportError:
    print("⚠️ PIL库不可用")
    print("   某些功能会受限（raw_data模式仍可用）")

# 检查8: 权限配置
print("\n✓ 检查8: Info.plist权限配置")
print("-" * 60)
print("需要检查的权限：")
print("  1. NSPhotoLibraryUsageDescription - 照片库读取")
print("  2. NSPhotoLibraryAddUsageDescription - 照片库保存")
print("  3. NSCameraUsageDescription - 相机访问")
print("\n⚠️ 需要手动在Xcode中检查Info.plist")

# 检查9: 测试基本功能
print("\n✓ 检查9: API可用性测试")
print("-" * 60)
api_list = [
    'pick_image',
    'capture_image',
    'save_image',
    'get_assets',
    'pick_asset',
    'Asset',
]

all_ok = True
for api in api_list:
    if hasattr(photos, api):
        print(f"  ✅ photos.{api}")
    else:
        print(f"  ❌ photos.{api} - 缺失！")
        all_ok = False

# 最终报告
print("\n" + "=" * 60)
print("📋 诊断总结")
print("=" * 60)

if not found_photos:
    print("❌ 严重问题：photos.py文件未找到")
    print("\n立即修复：")
    print("  1. 确保photos.py在 App.app/pyboot/ 目录")
    print("  2. 在Xcode中添加pyboot文件夹到项目")
    print("  3. 确保pyboot文件夹在Copy Bundle Resources中")
    
elif not all_ok:
    print("❌ photos模块不完整")
    print("\n立即修复：")
    print("  1. 检查photos.py是否完整")
    print("  2. 重新复制photos.py文件")
    
else:
    print("✅ photos模块基础检查通过")
    print("\n如果仍然无法使用，请尝试：")
    print("  1. 运行简单测试:")
    print("     img = photos.pick_image()")
    print("     print(img)")
    print()
    print("  2. 查看具体错误信息")
    print("  3. 检查iOS权限设置:")
    print("     设置 → 隐私 → 照片 → Py编程IDE")

print("\n" + "=" * 60)
print("💡 获取详细错误信息的方法:")
print("=" * 60)
print("""
try:
    import photos
    img = photos.pick_image()
    print(f"结果: {img}")
except Exception as e:
    print(f"错误: {e}")
    import traceback
    traceback.print_exc()
""")

print("\n如果看到具体错误信息，请告诉我，我会帮你解决！")

Photos模块诊断脚本
自动检测问题并给出解决方案
"""

import sys
import os

print("🔍 Photos模块诊断工具")
print("=" * 60)

# 检查1: sys.path
print("\n✓ 检查1: Python路径配置")
print("-" * 60)
print("sys.path:")
for i, path in enumerate(sys.path, 1):
    print(f"  {i}. {path}")
    if 'pyboot' in path:
        print(f"     ✅ 找到pyboot路径")

# 检查2: photos.py是否存在
print("\n✓ 检查2: photos.py文件")
print("-" * 60)
found_photos = False
for path in sys.path:
    photos_file = os.path.join(path, 'photos.py')
    if os.path.exists(photos_file):
        print(f"✅ 找到: {photos_file}")
        found_photos = True
        break

if not found_photos:
    print("❌ 未找到photos.py文件")
    print("   解决方案：")
    print("   1. 确保photos.py在pyboot目录下")
    print("   2. 检查Xcode项目是否包含pyboot目录")
    print("   3. 重新编译应用")

# 检查3: 导入photos模块
print("\n✓ 检查3: 导入photos模块")
print("-" * 60)
try:
    import photos
    print("✅ photos模块导入成功")
except ImportError as e:
    print(f"❌ 导入失败: {e}")
    print("\n可能原因：")
    print("  1. photos.py不在sys.path中")
    print("  2. photos.py有语法错误")
    print("  3. 依赖的库缺失")
    sys.exit(1)

# 检查4: ctypes库
print("\n✓ 检查4: ctypes库")
print("-" * 60)
try:
    import ctypes
    print("✅ ctypes库可用")
except ImportError:
    print("❌ ctypes库不可用")
    print("   这不应该发生，ctypes是Python标准库")
    sys.exit(1)

# 检查5: C函数桥接
print("\n✓ 检查5: C函数桥接")
print("-" * 60)
try:
    lib = ctypes.CDLL(None)
    print("✅ 成功加载主程序符号表")
    
    # 尝试查找导出的函数
    try:
        func = lib.photos_pick_image_data
        print("✅ 找到photos_pick_image_data函数")
    except AttributeError:
        print("❌ 未找到photos_pick_image_data函数")
        print("\n可能原因：")
        print("  1. PhotosBridge.swift未被编译")
        print("  2. C函数未正确导出(@_cdecl)")
        print("  3. 需要在Xcode Build Settings中添加:")
        print("     Other Linker Flags: -Xlinker -export_dynamic")
        print("\n解决方案：")
        print("  1. 打开Xcode项目")
        print("  2. 确认PhotosBridge.swift在Compile Sources中")
        print("  3. Clean Build Folder (Cmd+Shift+K)")
        print("  4. 重新编译 (Cmd+B)")
        sys.exit(1)
        
except Exception as e:
    print(f"❌ 加载失败: {e}")
    sys.exit(1)

# 检查6: photos模块可用性
print("\n✓ 检查6: photos模块可用性")
print("-" * 60)
if hasattr(photos, 'is_available'):
    if photos.is_available():
        print("✅ photos模块完全可用")
    else:
        print("❌ photos模块不可用")
        print("\n可能原因：")
        print("  1. C桥接函数未正确导出")
        print("  2. PhotosBridge.swift编译失败")
else:
    print("⚠️ photos模块没有is_available方法")

# 检查7: PIL库
print("\n✓ 检查7: PIL/Pillow库")
print("-" * 60)
try:
    from PIL import Image
    print("✅ PIL库可用")
    print(f"   PIL版本: {Image.__version__ if hasattr(Image, '__version__') else '未知'}")
except ImportError:
    print("⚠️ PIL库不可用")
    print("   某些功能会受限（raw_data模式仍可用）")

# 检查8: 权限配置
print("\n✓ 检查8: Info.plist权限配置")
print("-" * 60)
print("需要检查的权限：")
print("  1. NSPhotoLibraryUsageDescription - 照片库读取")
print("  2. NSPhotoLibraryAddUsageDescription - 照片库保存")
print("  3. NSCameraUsageDescription - 相机访问")
print("\n⚠️ 需要手动在Xcode中检查Info.plist")

# 检查9: 测试基本功能
print("\n✓ 检查9: API可用性测试")
print("-" * 60)
api_list = [
    'pick_image',
    'capture_image',
    'save_image',
    'get_assets',
    'pick_asset',
    'Asset',
]

all_ok = True
for api in api_list:
    if hasattr(photos, api):
        print(f"  ✅ photos.{api}")
    else:
        print(f"  ❌ photos.{api} - 缺失！")
        all_ok = False

# 最终报告
print("\n" + "=" * 60)
print("📋 诊断总结")
print("=" * 60)

if not found_photos:
    print("❌ 严重问题：photos.py文件未找到")
    print("\n立即修复：")
    print("  1. 确保photos.py在 App.app/pyboot/ 目录")
    print("  2. 在Xcode中添加pyboot文件夹到项目")
    print("  3. 确保pyboot文件夹在Copy Bundle Resources中")
    
elif not all_ok:
    print("❌ photos模块不完整")
    print("\n立即修复：")
    print("  1. 检查photos.py是否完整")
    print("  2. 重新复制photos.py文件")
    
else:
    print("✅ photos模块基础检查通过")
    print("\n如果仍然无法使用，请尝试：")
    print("  1. 运行简单测试:")
    print("     img = photos.pick_image()")
    print("     print(img)")
    print()
    print("  2. 查看具体错误信息")
    print("  3. 检查iOS权限设置:")
    print("     设置 → 隐私 → 照片 → Py编程IDE")

print("\n" + "=" * 60)
print("💡 获取详细错误信息的方法:")
print("=" * 60)
print("""
try:
    import photos
    img = photos.pick_image()
    print(f"结果: {img}")
except Exception as e:
    print(f"错误: {e}")
    import traceback
    traceback.print_exc()
""")

print("\n如果看到具体错误信息，请告诉我，我会帮你解决！")






