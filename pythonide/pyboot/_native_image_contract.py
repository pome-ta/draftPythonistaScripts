"""Generated native_image runtime contract. Do not edit by hand."""

ERROR_CODES = ('busy',
 'cancelled',
 'decode_failed',
 'empty_image',
 'encode_failed',
 'file_denied',
 'filter_failed',
 'filter_limit',
 'input_too_large',
 'invalid_crop',
 'invalid_destination',
 'invalid_dimensions',
 'invalid_filter',
 'invalid_frame',
 'invalid_quality',
 'invalid_resize',
 'invalid_rotation',
 'invalid_source',
 'io_error',
 'pixel_limit',
 'render_failed',
 'session_expired',
 'unsupported_format',
 'unknown_command')
FILTERS = {'exposure': {'ev': (-10, 10)},
 'gaussian_blur': {'radius': (0, 100)},
 'monochrome': {'intensity': (0, 1)},
 'sepia': {'intensity': (0, 1)},
 'sharpen': {'sharpness': (0, 2)},
 'vibrance': {'amount': (-1, 1)}}
GEOMETRY_SPACE = 'exif_normalized_visual_top_left'
MAX_FILTER_COUNT = 16
OUTPUT_FORMATS = ('heic', 'heif', 'jpeg', 'jpg', 'png', 'tif', 'tiff')
PIPELINE = ('normalize_orientation',
 'crop',
 'resize',
 'rotate',
 'flip_horizontal',
 'flip_vertical',
 'filters',
 'encode_without_metadata')
RESIZE_MODES = ('fill', 'fit', 'stretch')
