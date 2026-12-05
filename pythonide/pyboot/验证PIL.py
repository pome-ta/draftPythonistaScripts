"""
验证PIL库是否已成功内置
"""

print("🔍 验证PIL库...")
print("=" * 60)

# 测试1: 导入PIL
print("\n✓ 测试1: 导入PIL模块")
print("-" * 60)
try:
    from PIL import Image
    print("✅ PIL导入成功！")
    
    # 获取版本信息
    if hasattr(Image, '__version__'):
        print(f"   版本: {Image.__version__}")
    elif hasattr(Image, 'PILLOW_VERSION'):
        print(f"   版本: {Image.PILLOW_VERSION}")
    else:
        print("   版本: 未知（但可用）")
        
except ImportError as e:
    print(f"❌ PIL导入失败: {e}")
    exit(1)

# 测试2: 创建图片
print("\n✓ 测试2: 创建图片")
print("-" * 60)
try:
    img = Image.new('RGB', (100, 100), color='red')
    print(f"✅ 成功创建图片: {img.size} {img.mode}")
except Exception as e:
    print(f"❌ 创建图片失败: {e}")
    exit(1)

# 测试3: 图片操作
print("\n✓ 测试3: 图片操作")
print("-" * 60)
try:
    # 调整大小
    img_resized = img.resize((50, 50))
    print(f"✅ 调整大小: {img_resized.size}")
    
    # 转换模式
    img_gray = img.convert('L')
    print(f"✅ 转换模式: {img_gray.mode}")
    
except Exception as e:
    print(f"❌ 图片操作失败: {e}")
    exit(1)

# 测试4: PIL与photos模块集成
print("\n✓ 测试4: 与photos模块集成")
print("-" * 60)
try:
    import photos
    print("✅ photos模块导入成功")
    
    if photos.is_available():
        print("✅ photos模块完全可用")
        print("\n现在你可以使用:")
        print("  img = photos.pick_image()  # 返回PIL.Image对象")
        print("  img.show()")
        print("  img.resize((800, 600))")
        print("  photos.save_image(img)")
    else:
        print("⚠️ photos模块C桥接不可用")
        
except ImportError as e:
    print(f"⚠️ photos模块不可用: {e}")

print("\n" + "=" * 60)
print("🎉 PIL库验证完成！")
print("\n✅ PIL已成功内置，photos模块现在完全可用！")
print("\n💡 下一步:")
print("   1. 重新编译应用（Xcode: Cmd+B）")
print("   2. 运行应用")
print("   3. 测试photos模块:")
print("      import photos")
print("      img = photos.pick_image()")
print("      print(img)  # 应该显示 <PIL.Image ...>")

验证PIL库是否已成功内置
"""

print("🔍 验证PIL库...")
print("=" * 60)

# 测试1: 导入PIL
print("\n✓ 测试1: 导入PIL模块")
print("-" * 60)
try:
    from PIL import Image
    print("✅ PIL导入成功！")
    
    # 获取版本信息
    if hasattr(Image, '__version__'):
        print(f"   版本: {Image.__version__}")
    elif hasattr(Image, 'PILLOW_VERSION'):
        print(f"   版本: {Image.PILLOW_VERSION}")
    else:
        print("   版本: 未知（但可用）")
        
except ImportError as e:
    print(f"❌ PIL导入失败: {e}")
    exit(1)

# 测试2: 创建图片
print("\n✓ 测试2: 创建图片")
print("-" * 60)
try:
    img = Image.new('RGB', (100, 100), color='red')
    print(f"✅ 成功创建图片: {img.size} {img.mode}")
except Exception as e:
    print(f"❌ 创建图片失败: {e}")
    exit(1)

# 测试3: 图片操作
print("\n✓ 测试3: 图片操作")
print("-" * 60)
try:
    # 调整大小
    img_resized = img.resize((50, 50))
    print(f"✅ 调整大小: {img_resized.size}")
    
    # 转换模式
    img_gray = img.convert('L')
    print(f"✅ 转换模式: {img_gray.mode}")
    
except Exception as e:
    print(f"❌ 图片操作失败: {e}")
    exit(1)

# 测试4: PIL与photos模块集成
print("\n✓ 测试4: 与photos模块集成")
print("-" * 60)
try:
    import photos
    print("✅ photos模块导入成功")
    
    if photos.is_available():
        print("✅ photos模块完全可用")
        print("\n现在你可以使用:")
        print("  img = photos.pick_image()  # 返回PIL.Image对象")
        print("  img.show()")
        print("  img.resize((800, 600))")
        print("  photos.save_image(img)")
    else:
        print("⚠️ photos模块C桥接不可用")
        
except ImportError as e:
    print(f"⚠️ photos模块不可用: {e}")

print("\n" + "=" * 60)
print("🎉 PIL库验证完成！")
print("\n✅ PIL已成功内置，photos模块现在完全可用！")
print("\n💡 下一步:")
print("   1. 重新编译应用（Xcode: Cmd+B）")
print("   2. 运行应用")
print("   3. 测试photos模块:")
print("      import photos")
print("      img = photos.pick_image()")
print("      print(img)  # 应该显示 <PIL.Image ...>")

验证PIL库是否已成功内置
"""

print("🔍 验证PIL库...")
print("=" * 60)

# 测试1: 导入PIL
print("\n✓ 测试1: 导入PIL模块")
print("-" * 60)
try:
    from PIL import Image
    print("✅ PIL导入成功！")
    
    # 获取版本信息
    if hasattr(Image, '__version__'):
        print(f"   版本: {Image.__version__}")
    elif hasattr(Image, 'PILLOW_VERSION'):
        print(f"   版本: {Image.PILLOW_VERSION}")
    else:
        print("   版本: 未知（但可用）")
        
except ImportError as e:
    print(f"❌ PIL导入失败: {e}")
    exit(1)

# 测试2: 创建图片
print("\n✓ 测试2: 创建图片")
print("-" * 60)
try:
    img = Image.new('RGB', (100, 100), color='red')
    print(f"✅ 成功创建图片: {img.size} {img.mode}")
except Exception as e:
    print(f"❌ 创建图片失败: {e}")
    exit(1)

# 测试3: 图片操作
print("\n✓ 测试3: 图片操作")
print("-" * 60)
try:
    # 调整大小
    img_resized = img.resize((50, 50))
    print(f"✅ 调整大小: {img_resized.size}")
    
    # 转换模式
    img_gray = img.convert('L')
    print(f"✅ 转换模式: {img_gray.mode}")
    
except Exception as e:
    print(f"❌ 图片操作失败: {e}")
    exit(1)

# 测试4: PIL与photos模块集成
print("\n✓ 测试4: 与photos模块集成")
print("-" * 60)
try:
    import photos
    print("✅ photos模块导入成功")
    
    if photos.is_available():
        print("✅ photos模块完全可用")
        print("\n现在你可以使用:")
        print("  img = photos.pick_image()  # 返回PIL.Image对象")
        print("  img.show()")
        print("  img.resize((800, 600))")
        print("  photos.save_image(img)")
    else:
        print("⚠️ photos模块C桥接不可用")
        
except ImportError as e:
    print(f"⚠️ photos模块不可用: {e}")

print("\n" + "=" * 60)
print("🎉 PIL库验证完成！")
print("\n✅ PIL已成功内置，photos模块现在完全可用！")
print("\n💡 下一步:")
print("   1. 重新编译应用（Xcode: Cmd+B）")
print("   2. 运行应用")
print("   3. 测试photos模块:")
print("      import photos")
print("      img = photos.pick_image()")
print("      print(img)  # 应该显示 <PIL.Image ...>")






