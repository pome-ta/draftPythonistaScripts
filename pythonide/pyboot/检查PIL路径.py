"""
检查PIL为什么没有被识别
"""

import sys
import os

print("🔍 检查PIL路径问题")
print("=" * 60)

print("\n1. sys.path:")
print("-" * 60)
for i, path in enumerate(sys.path, 1):
    if 'PythonSitePackages' in path:
        print(f"  {i}. ✅ {path}")
        
        # 检查PIL是否存在
        pil_path = os.path.join(path, 'PIL')
        if os.path.exists(pil_path):
            print(f"      → PIL文件夹存在: {pil_path}")
            print(f"      → 文件数: {len(os.listdir(pil_path))}")
        else:
            print(f"      → ❌ PIL文件夹不存在")
    else:
        print(f"  {i}. {path[:80]}...")

print("\n2. 尝试导入PIL:")
print("-" * 60)
try:
    from PIL import Image
    print("✅ PIL导入成功！")
    print(f"   PIL路径: {Image.__file__}")
    
    # 检查版本
    try:
        import PIL
        print(f"   版本: {PIL.__version__}")
    except:
        print("   版本: 未知")
        
except ImportError as e:
    print(f"❌ PIL导入失败: {e}")
    
    # 详细诊断
    print("\n详细诊断:")
    for path in sys.path:
        if 'PythonSitePackages' in path:
            pil_path = os.path.join(path, 'PIL')
            if os.path.exists(pil_path):
                print(f"\nPIL文件夹存在: {pil_path}")
                
                # 检查__init__.py
                init_file = os.path.join(pil_path, '__init__.py')
                if os.path.exists(init_file):
                    print(f"  ✅ __init__.py 存在")
                    print(f"  大小: {os.path.getsize(init_file)} 字节")
                else:
                    print(f"  ❌ __init__.py 不存在")
                
                # 检查Image.py
                image_file = os.path.join(pil_path, 'Image.py')
                if os.path.exists(image_file):
                    print(f"  ✅ Image.py 存在")
                    print(f"  大小: {os.path.getsize(image_file)} 字节")
                else:
                    print(f"  ❌ Image.py 不存在")
                
                # 列出部分文件
                files = os.listdir(pil_path)[:10]
                print(f"  前10个文件: {files}")

print("\n3. photos模块状态:")
print("-" * 60)
try:
    import photos
    print("✅ photos模块导入成功")
    
    if photos.is_available():
        print("✅ photos模块C桥接可用")
    else:
        print("❌ photos模块C桥接不可用")
        
except ImportError as e:
    print(f"❌ photos模块导入失败: {e}")

print("\n" + "=" * 60)
print("💡 解决方案:")
print("=" * 60)
print("""
如果PIL导入失败：
1. 检查Xcode中PythonSitePackages是否在Copy Bundle Resources
2. 确保使用"Create folder references"（蓝色文件夹）
3. Clean Build + 重新编译
4. 重启应用

如果PIL存在但photos提示缺失：
这是photos.py中的检查代码太严格了，需要修改。
""")
