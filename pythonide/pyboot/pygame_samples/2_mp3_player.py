# PythonIDE Pygame 示例：MP3 播放器
#
# 展示能力：
#   - pygame.mixer 音频播放
#   - 首次运行自动下载一首公开 MP3 到当前文件夹
#   - 不创建游戏窗口，适合做音乐播放器、音效测试、播客脚本
#
# 说明：
#   如果设备当前没有网络，脚本会保留清楚的错误信息；再次运行会复用已下载文件。

from __future__ import annotations

from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import pygame


APP_TITLE = "PythonIDE MP3 播放器"
MP3_URL = "https://www.learningcontainer.com/wp-content/uploads/2020/02/Kalimba.mp3"
MP3_NAME = "pythonide_demo_kalimba.mp3"
REQUEST_TIMEOUT = 20


def ensure_mp3_here() -> Path:
    target = Path(__file__).resolve().with_name(MP3_NAME)
    if target.exists() and target.stat().st_size > 0:
        print(f"使用本地音频: {target}")
        return target

    print(f"正在下载示例音频: {MP3_URL}")
    request = Request(
        MP3_URL,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) "
                "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 "
                "Mobile/15E148 Safari/604.1"
            ),
            "Accept": "audio/mpeg,audio/*;q=0.9,*/*;q=0.8",
            "Referer": "https://www.learningcontainer.com/",
        },
    )

    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
            data = response.read()
    except HTTPError as exc:
        raise RuntimeError(f"下载失败: HTTP {exc.code}") from exc
    except URLError as exc:
        raise RuntimeError(f"下载失败: {exc.reason}") from exc

    target.write_bytes(data)
    print(f"已保存: {target.name} ({len(data)} bytes)")
    return target


def main() -> None:
    print("=" * 54)
    print(APP_TITLE)
    print("=" * 54)

    mp3_path = ensure_mp3_here()
    pygame.init()

    try:
        pygame.mixer.init()
        pygame.mixer.music.load(str(mp3_path))
        pygame.mixer.music.play()
        print("播放中，不需要创建 pygame 窗口。")

        while pygame.mixer.music.get_busy():
            pygame.time.wait(120)

        print("播放结束。")
    finally:
        if pygame.mixer.get_init():
            pygame.mixer.music.stop()
            pygame.mixer.quit()
        pygame.quit()


if __name__ == "__main__":
    main()
