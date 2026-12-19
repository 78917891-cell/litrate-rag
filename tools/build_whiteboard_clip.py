#!/usr/bin/env python3
"""生成"设计思路白板段"视频片段（30 秒 / 1920x1080 / 24fps / H.264）。

用途：补拍 docs/DEMO_SCRIPT.md §0.5 的白板段。产物是可直接拖进剪辑软件的 MP4：
    demo/Literag_白板段_30s.mp4

画面不是静态图：四个模块框、箭头、权衡文字按顺序逐字浮现，模拟真人边写边讲的节奏。
手写感来自系统楷体 + 笔迹逐字揭示；这是"讲解用白板动画"，不是真人实拍，
口播词见 docs/DEMO_SCRIPT.md §0.5，在剪辑软件里配你的录音即可。

运行（用项目 .venv）：
    .venv/Scripts/python.exe tools/build_whiteboard_clip.py

依赖：Pillow + numpy（venv 已装）+ ffmpeg + edge-tts（TTS 旁白用）。
ffmpeg 按以下顺序自动探测：环境变量 FFMPEG → 常见路径 → PATH。
edge-tts 需要联网连微软语音服务；装不上或断网时加 --no-audio 出无声版。

可选参数：
    --fps 24          帧率
    --duration 30     时长（秒）
    --out 路径        输出 MP4 路径
    --voice 声音      edge-tts 声音名，默认 zh-CN-YunxiNeural（男声）
    --no-audio        不生成旁白（断网兜底）
    --keep-frames     保留中间 PNG 帧目录（默认删）

诚信提示：旁白是 TTS 合成音，不是真人现场讲解。竞赛演示里不要把它说成"我自己讲的"——
项目本身就是反自证的，别在声音上自相矛盾。真人录音信任度更高，见 docs/DEMO_SCRIPT.md §0.5。
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1920, 1080
BG = (250, 250, 247)          # 白板/纸底色
INK = (28, 32, 38)            # 主笔迹
SUB = (92, 100, 110)          # 次要笔迹
BLUE = (37, 99, 235)          # 模块框
GREEN = (22, 130, 90)         # 权衡区
RED = (190, 60, 60)           # 叉号

FONT_KAI = Path("C:/Windows/Fonts/simkai.ttf")
FONT_HEI = Path("C:/Windows/Fonts/simhei.ttf")
FONT_FALLBACK = Path("C:/Windows/Fonts/msyh.ttc")

# ---- 2x2 网格布局：框宽 380，第一行 y=220，第二行 y=530 ----
BOX_W, BOX_H = 380, 170
BOX_X = [130, 760, 130, 760]
BOX_Y = [220, 220, 530, 530]

# 每个模块：标题、副标题、开始时间、完整写完时间
MODULES = [
    ("版面解析", "MinerU",        1.2,  4.5),
    ("VLM 读图", "图注 + 原图",    5.0,  8.5),
    ("混合检索", "BM25 + 向量",    9.5, 13.0),
    ("引用溯源", "[E*] 跳 PDF",   14.0, 17.5),
]
# 箭头：(x1,y1,x2,y2,start,end)
ARROWS = [
    (510, 305, 750, 305, 4.6, 5.2),    # 框1→框2
    (320, 390, 320, 520, 8.6, 9.2),    # 框2→框3（下折）
    (510, 615, 750, 615, 13.1, 13.7),  # 框3→框4
]
MAPPING = (18.0, 19.2)                  # 痛点对应句
# 权衡区三行：文字、颜色、起始、结束（都在 30s 内写完）
TRADEOFF = [
    ("为什么不做 ColPali？",                 GREEN, 19.5, 21.5),
    ("× 重型视觉索引，显存吃不住",            RED,   22.0, 24.5),
    ("√ 文本代理 + VLM 校验：省显存，图表仍能读", GREEN, 25.0, 28.5),
]


def ffmpeg_path() -> str:
    env = os.environ.get("FFMPEG")
    if env and Path(env).exists():
        return env
    candidates = [
        Path("C:/Program Files/EVCapture/ffmpeg.exe"),
        Path("C:/Users/ASUS/AppData/Local/Programs/DuMate/resources/extra-resource/opencode/bin/ffmpeg.exe"),
        Path("C:/Users/ASUS/AppData/Local/Programs/TRAE SOLO CN/resources/app/bin/ffmpeg.exe"),
    ]
    for p in candidates:
        if p.exists():
            return str(p)
    found = shutil.which("ffmpeg")
    if found:
        return found
    raise SystemExit("找不到 ffmpeg：设置环境变量 FFMPEG 指向 ffmpeg.exe，或安装到 PATH。")


def font(size: int, hand: bool = True) -> ImageFont.FreeTypeFont:
    path = FONT_KAI if hand and FONT_KAI.exists() else FONT_HEI if FONT_HEI.exists() else FONT_FALLBACK
    return ImageFont.truetype(str(path), size)


def ease(p: float) -> float:
    p = max(0.0, min(1.0, p))
    return p * p * (3 - 2 * p)


def progress(t: float, start: float, end: float) -> float:
    return ease((t - start) / (end - start))


def reveal_text(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str,
                fnt: ImageFont.FreeTypeFont, color: tuple[int, int, int],
                p: float) -> None:
    """按字符逐个揭示文字，p=0 全隐，1 全显。"""
    if p <= 0:
        return
    n = max(1, int(len(text) * p))
    draw.text(xy, text[:n], font=fnt, fill=color)


def draw_arrow(draw: ImageDraw.ImageDraw, x1: int, y1: int, x2: int, y2: int,
               p: float) -> None:
    """箭头从起点画到终点，p>=1 时画出箭头尖。"""
    if p <= 0:
        return
    ex = int(x1 + (x2 - x1) * p)
    ey = int(y1 + (y2 - y1) * p)
    draw.line([(x1, y1), (ex, ey)], fill=SUB, width=4)
    if p >= 1.0:
        if x2 > x1:
            draw.polygon([(x2, y2), (x2 - 16, y2 - 9), (x2 - 16, y2 + 9)], fill=SUB)
        elif y2 > y1:
            draw.polygon([(x2, y2), (x2 - 9, y2 - 16), (x2 + 9, y2 - 16)], fill=SUB)


def render_frame(t: float) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    reveal_text(d, (130, 70), "Literag · 设计思路", font(46), INK,
                progress(t, 0.2, 1.2))

    # 四个模块框：标题先出，副标题后出；整框完整呈现后才画箭头
    for i, (title, sub, start, end) in enumerate(MODULES):
        p = progress(t, start, end)
        if p <= 0:
            continue
        x, y = BOX_X[i], BOX_Y[i]
        # 框线整体渐显（透明度用颜色插值模拟）
        if p < 0.35:
            k = p / 0.35
            c = tuple(int(BG[j] + (BLUE[j] - BG[j]) * k) for j in range(3))
        else:
            c = BLUE
        d.rounded_rectangle([x, y, x + BOX_W, y + BOX_H], radius=14, outline=c, width=4)
        reveal_text(d, (x + 28, y + 38), title, font(52), INK,
                    progress(t, start + 0.3, end - 0.6))
        reveal_text(d, (x + 28, y + 108), sub, font(38), SUB,
                    progress(t, start + 1.0, end))

    for x1, y1, x2, y2, s, e in ARROWS:
        draw_arrow(d, x1, y1, x2, y2, progress(t, s, e))

    reveal_text(d, (130, 430), "四个痛点 → 四个模块，一一对应", font(40), SUB,
                progress(t, *MAPPING))

    # 权衡区：外框先出现，三行依次写完，最后一行在 28.5s 完成
    tp = progress(t, 19.0, 20.0)
    if tp > 0:
        d.rounded_rectangle([130, 760, 1790, 1035], radius=16, outline=GREEN, width=4)
        for idx, (line, color, s, e) in enumerate(TRADEOFF):
            reveal_text(d, (170, 790 + idx * 72),
                        line, font(44 if line.startswith("为什么") else 38),
                        color, progress(t, s, e))

    return img


def main() -> int:
    ap = argparse.ArgumentParser(description="生成设计思路白板段 MP4")
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--duration", type=float, default=30.0)
    ap.add_argument("--out", type=Path, default=ROOT / "demo" / "Literag_白板段_30s.mp4")
    ap.add_argument("--voice", default="zh-CN-YunxiNeural", help="edge-tts 声音名")
    ap.add_argument("--no-audio", action="store_true", help="不生成 TTS 旁白（断网兜底）")
    ap.add_argument("--keep-frames", action="store_true")
    args = ap.parse_args()

    ffmpeg = ffmpeg_path()
    frames = ROOT / "output" / "whiteboard_frames"
    frames.mkdir(parents=True, exist_ok=True)

    total = int(args.duration * args.fps)
    print(f"渲染 {total} 帧（{args.duration}s @ {args.fps}fps）→ {frames}")
    for i in range(total):
        render_frame(i / args.fps).save(frames / f"f{i:05d}.png")

    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)

    # ---- TTS 旁白（与画面并行，1.5s 后开始，留出起手写字的画面）----
    audio = ROOT / "output" / "whiteboard_narration.mp3"
    audio_ok = False
    if not args.no_audio:
        try:
            import edge_tts
            text = ("读论文难在三件事：版面乱、图表丢、引用假。我的做法是先把版面解析出来，"
                    "图让 VLM 转成图注进文本索引，回答时再把原图送回 VLM 校验——"
                    "这样不用 ColPali 那种重型视觉索引，显存吃得消，图表也能读懂。"
                    "最后每个答案都带引用，能跳回 PDF 原页。")

            async def synth() -> None:
                communicate = edge_tts.Communicate(text, args.voice)
                await communicate.save(str(audio))

            print(f"生成 TTS 旁白（{args.voice}）→ {audio}")
            asyncio.run(synth())
            audio_ok = audio.exists() and audio.stat().st_size > 0
        except Exception as exc:  # 断网 / 未装 edge-tts 时降级为无声版
            print(f"[WARN] TTS 旁白生成失败（{type(exc).__name__}: {exc}），改用无声版。")
            audio_ok = False

    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-framerate", str(args.fps), "-i", str(frames / "f%05d.png"),
    ]
    if audio_ok:
        cmd += ["-i", str(audio),
                "-af", "adelay=1500:all=1,volume=1.0",
                "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-t", str(args.duration),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
            "-movflags", "+faststart", str(out)]
    print("编码 MP4 →", out)
    subprocess.run(cmd, check=True)

    if not args.keep_frames:
        shutil.rmtree(frames, ignore_errors=True)

    size_mb = out.stat().st_size / 1024 / 1024
    print(f"完成：{out}（{size_mb:.2f} MB，{'含 TTS 旁白' if audio_ok else '无声版'}）")
    if audio_ok:
        print("诚信提示：旁白为 TTS 合成音（非真人现场讲解），竞赛演示不要说成'我自己讲的'。")
    else:
        print("提示：本片段无旁白，口播词见 docs/DEMO_SCRIPT.md §0.5，可在剪辑软件里配音。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
