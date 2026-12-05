"""
快速验证base64函数是否可用
"""

print("🔍 验证base64便捷函数")
print("=" * 50)

# 导入photos
import photos

print("✅ photos模块导入成功")

# 检查函数是否存在
functions = [
    'pick_image_base64',
    'capture_image_base64',
    'image_to_base64',
    'base64_to_image'
]

all_ok = True
for func_name in functions:
    if hasattr(photos, func_name):
        print(f"✅ photos.{func_name}() 存在")
    else:
        print(f"❌ photos.{func_name}() 不存在")
        all_ok = False

print("\n" + "=" * 50)

if all_ok:
    print("🎉 所有base64函数都已添加！")
    print("\n现在可以使用：")
    print("  b64 = photos.pick_image_base64()")
    print("  img = photos.base64_to_image(b64)")
else:
    print("⚠️ 有些函数缺失")

print("\n运行完整测试：")
print("  exec(open('pyboot/测试base64功能.py').read())")

快速验证base64函数是否可用
"""

print("🔍 验证base64便捷函数")
print("=" * 50)

# 导入photos
import photos

print("✅ photos模块导入成功")

# 检查函数是否存在
functions = [
    'pick_image_base64',
    'capture_image_base64',
    'image_to_base64',
    'base64_to_image'
]

all_ok = True
for func_name in functions:
    if hasattr(photos, func_name):
        print(f"✅ photos.{func_name}() 存在")
    else:
        print(f"❌ photos.{func_name}() 不存在")
        all_ok = False

print("\n" + "=" * 50)

if all_ok:
    print("🎉 所有base64函数都已添加！")
    print("\n现在可以使用：")
    print("  b64 = photos.pick_image_base64()")
    print("  img = photos.base64_to_image(b64)")
else:
    print("⚠️ 有些函数缺失")

print("\n运行完整测试：")
print("  exec(open('pyboot/测试base64功能.py').read())")

快速验证base64函数是否可用
"""

print("🔍 验证base64便捷函数")
print("=" * 50)

# 导入photos
import photos

print("✅ photos模块导入成功")

# 检查函数是否存在
functions = [
    'pick_image_base64',
    'capture_image_base64',
    'image_to_base64',
    'base64_to_image'
]

all_ok = True
for func_name in functions:
    if hasattr(photos, func_name):
        print(f"✅ photos.{func_name}() 存在")
    else:
        print(f"❌ photos.{func_name}() 不存在")
        all_ok = False

print("\n" + "=" * 50)

if all_ok:
    print("🎉 所有base64函数都已添加！")
    print("\n现在可以使用：")
    print("  b64 = photos.pick_image_base64()")
    print("  img = photos.base64_to_image(b64)")
else:
    print("⚠️ 有些函数缺失")

print("\n运行完整测试：")
print("  exec(open('pyboot/测试base64功能.py').read())")






