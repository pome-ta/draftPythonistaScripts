"""
Vision框架修复模块
用于修复脚本中Vision框架的导入和使用问题
"""

__all__ = [
    'setup_vision_framework',
    'is_vision_available',
    'recognize_text_from_image_data',
    'recognize_text_result',
]


def setup_vision_framework():
    """
    设置Vision框架 - 支持多种导入方式
    返回Vision框架的类和方法，如果不可用则返回None
    """
    from vision_helper import setup_vision_framework as native_setup
    return native_setup()


def is_vision_available():
    """Check whether the native bridge is linked."""
    return setup_vision_framework() is not None


def recognize_text_from_image_data(image_data):
    """
    从图片数据中识别文字（OCR）
    
    Args:
        image_data: bytes类型的图片数据
        
    Returns:
        str: 识别出的文字，如果失败返回None
    """
    result = recognize_text_result(image_data)
    return str(result.get('text') or '') if result.get('success') else None


def recognize_text_result(image_data):
    """Return an OCR receipt with success, text or an error reason."""
    if not isinstance(image_data, (bytes, bytearray, memoryview)):
        raise TypeError('image_data must be bytes-like')
    import base64
    from vision_helper import _MAX_IMAGE_BYTES, recognize_text
    size = memoryview(image_data).nbytes
    if not size:
        return {"success": False, "error": "empty_image"}
    if size > _MAX_IMAGE_BYTES:
        return {"success": False, "error": "invalid_or_oversized_image"}
    payload = base64.b64encode(bytes(image_data)).decode('ascii')
    return recognize_text(payload)




