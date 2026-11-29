# -*- coding: utf-8 -*-
"""生成应用图标 assets/app.ico"""
import os
import sys

from PIL import Image, ImageDraw

# 同 build.py：Windows 管道输出时强制 UTF-8，避免 print 中文报错
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

SIZE = 256
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico")


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def make(size: int = SIZE) -> Image.Image:
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    # 渐变底
    grad = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    top, bottom = (0x3B, 0x6F, 0xE0), (0x6B, 0x47, 0xD6)
    d = ImageDraw.Draw(grad)
    for y in range(s):
        d.line([(0, y), (s, y)], fill=lerp(top, bottom, y / max(1, s - 1)) + (255,))
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=255)
    img.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(img)
    w = s * 0.52
    h = s * 0.30
    x = (s - w) / 2
    y = s * 0.38
    # 纸张
    pw = w * 0.72
    px = (s - pw) / 2
    d.rounded_rectangle([px, s * 0.22, px + pw, s * 0.46], radius=s * 0.03, fill=(255, 255, 255, 255))
    # 机身
    d.rounded_rectangle([x, y, x + w, y + h], radius=s * 0.05, fill=(255, 255, 255, 255))
    # 出纸口
    d.rounded_rectangle([x + w * 0.10, y + h * 0.60, x + w * 0.90, y + h * 1.60],
                        radius=s * 0.03, fill=(70, 90, 220, 255))
    # 文字线
    for i in range(3):
        ly = y + h * 0.78 + i * s * 0.045
        d.rounded_rectangle([x + w * 0.20, ly, x + w * 0.80, ly + max(2, s * 0.016)],
                            radius=2, fill=(255, 255, 255, 255))
    # 指示灯
    d.ellipse([x + w * 0.82, y + h * 0.18, x + w * 0.90, y + h * 0.36],
              fill=(126, 240, 176, 255))
    return img


if __name__ == "__main__":
    img = make(256)
    img.save(OUT, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("已生成", OUT, os.path.getsize(OUT), "字节")

    # macOS / Linux 打包用的 PNG（1024，供 iconutil / .desktop 使用）
    png = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.png")
    make(1024).save(png, format="PNG")
    print("已生成", png, os.path.getsize(png), "字节")
