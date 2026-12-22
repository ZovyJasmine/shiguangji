"""
幻灯片模式渲染引擎
==================
把「有序的日记块（文字 / 图片）」渲染成竖屏 mp4。

核心思路（性能关键）：
    绝不逐帧绘制。文字屏只画 K 张静态 PNG（K = 该屏行数，逐行多一版），
    动效交给 ffmpeg 的 zoompan 与 xfade。20 屏约 20-40 张 PNG，
    整体渲染 20-40 秒，与片长几乎无关。

输出规格：1080x1920 / 30fps / H.264 / yuv420p（手机与微信都能播）
"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- 基础常量
W, H, FPS = 1080, 1920, 30

BG = (250, 243, 231)        # 奶油纸面
INK = (45, 42, 38)          # 深棕黑
MUTED = (154, 142, 119)     # 次级文字
FAINT = (192, 179, 154)     # 更弱的文字

# 与前端 MOOD_COLORS 保持一致
MOOD_COLORS = {
    "治愈": "#9ECB8B", "开心": "#F2A65E", "兴奋": "#F5C842", "平静": "#7FC4E0",
    "疲惫": "#D9D2C4", "难过": "#B4A7D6", "燃": "#FF7A59", "心累": "#B8A894",
    "生气": "#E85D4A", "烦躁": "#8B8FC7", "心动": "#F58FB1", "伤心": "#8FC3E8",
}

# ---------------------------------------------------------------- 字体
_FONT_CANDIDATES = [
    ("C:/Windows/Fonts/SIMYOU.TTF", 0),   # 幼圆，最贴合界面的圆润感
    ("C:/Windows/Fonts/msyh.ttc", 0),     # 微软雅黑
    ("C:/Windows/Fonts/simhei.ttf", 0),   # 黑体
    ("C:/Windows/Fonts/simsun.ttc", 0),   # 宋体兜底
]
_font_cache: dict[int, ImageFont.FreeTypeFont] = {}


def _font_path() -> tuple[str, int]:
    for path, idx in _FONT_CANDIDATES:
        if os.path.exists(path):
            return path, idx
    raise RuntimeError("找不到可用中文字体（尝试过幼圆/雅黑/黑体/宋体）")


def font(size: int) -> ImageFont.FreeTypeFont:
    if size not in _font_cache:
        path, idx = _font_path()
        _font_cache[size] = ImageFont.truetype(path, size, index=idx)
    return _font_cache[size]


def _hex(c: str) -> tuple[int, int, int]:
    c = (c or "").lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


# ---------------------------------------------------------------- 文本排版
# 句子切分：在这些标点之后断开（断行时优先用标点位置，不硬切词）
_SENT_SPLIT = re.compile(r"(?<=[，。！？；：、…—～])")

MAX_LINES_PER_SCREEN = 4
SIDE_PAD = 110                 # 左右边距
LINE_GAP = 1.78                # 行高倍率

# 字号按「这一段一共有多少字」自适应，字少给大字，字多给小平
_SIZE_TIERS = [(26, 68), (56, 58), (100, 50), (10 ** 6, 44)]


def pick_font_size(char_count: int) -> int:
    for limit, size in _SIZE_TIERS:
        if char_count <= limit:
            return size
    return 44


def wrap_text(text: str, fnt: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    """
    断行策略：先按标点切句，再贪心合并到接近行宽；只有单句本身超宽时才按字硬切。
    这样能避免「看完了一整场 / 日落」这种把词拆开的断法。
    """
    lines: list[str] = []

    for para in str(text).split("\n"):
        para = para.strip()
        if not para:
            continue

        pieces: list[str] = []
        for seg in _SENT_SPLIT.split(para):
            if not seg:
                continue
            if fnt.getlength(seg) <= max_width:
                pieces.append(seg)
            else:                       # 长句无标点，只能按字切
                cur = ""
                for ch in seg:
                    if not cur or fnt.getlength(cur + ch) <= max_width:
                        cur += ch
                    else:
                        pieces.append(cur)
                        cur = ch
                if cur:
                    pieces.append(cur)

        cur = ""
        for p in pieces:
            if not cur:
                cur = p
            elif fnt.getlength(cur + p) <= max_width:
                cur += p
            else:
                lines.append(cur)
                cur = p
        if cur:
            lines.append(cur)

    return [ln for ln in lines if ln.strip()]


# ---------------------------------------------------------------- 句子接续
# 照片可以插在句子正中间（编辑体验需要），但成片必须按句子断屏。
# 所以切屏前先把被图片切断的那句话补回来，让照片落到整句之后。
_SENT_END = "。！？!?…；;"
_SENT_CLOSERS = "”』」）)】》〉\"'"


def _is_open(text: str) -> bool:
    """这段文字还没说完（结尾不是句末标点），说明是被图片切断了。"""
    if not text:
        return False
    if text.endswith("\n"):
        return False                     # 用户自己换了行，算段落边界
    t = text.rstrip()
    if not t:
        return False
    return t[-1] not in _SENT_END and t[-1] not in _SENT_CLOSERS


def _sentence_cut(text: str) -> int:
    """从开头取到第一个句子结束处（含标点与紧跟的引号）；找不到句末标点就整段取走。"""
    for i, ch in enumerate(text):
        if ch in _SENT_END:
            j = i + 1
            while j < len(text) and (text[j] in _SENT_CLOSERS or text[j] in _SENT_END):
                j += 1
            return j
    return len(text)


def merge_split_sentences(blocks) -> list[dict]:
    """
    把图片断口两侧的文字接回去：

        "去了湖" / img / "边，风很大。我们坐了很久。"
            → "去了湖边，风很大。" / img / "我们坐了很久。"

    这样用户在图前随便插，成片仍然是「文字屏 → 照片屏 → 文字屏」，
    不会出现半句话单独占一屏。
    """
    out = [dict(b) for b in (blocks or []) if isinstance(b, dict)]

    for i, b in enumerate(out):
        if b.get("type") != "img":
            continue

        prev = next((out[k] for k in range(i - 1, -1, -1)
                     if out[k].get("type") == "text"), None)
        if prev is None or not _is_open(prev.get("value") or ""):
            continue

        nxt = next((out[k] for k in range(i + 1, len(out))
                    if out[k].get("type") == "text"), None)
        if nxt is None:
            continue

        raw = nxt.get("value") or ""
        cut = _sentence_cut(raw)
        if cut <= 0:
            continue

        prev["value"] = (prev.get("value") or "").rstrip() + raw[:cut]
        nxt["value"] = raw[cut:]

    return [b for b in out
            if not (b.get("type") == "text" and not (b.get("value") or "").strip())]


# ---------------------------------------------------------------- 块的切屏
def _spans(blocks: Iterable[dict]) -> list[dict]:
    """
    把 block 序列切成「屏」：
      连续 text 块合并后按行数拆屏；单个 img 块独立成照片屏。
    返回 [{type:'text', text:...}, {type:'photo', src:...}, ...]
    """
    screens: list[dict] = []
    buffer = ""

    def flush_text():
        nonlocal buffer
        raw = buffer.strip()
        buffer = ""
        if not raw:
            return

        size = pick_font_size(len(raw))
        # 字号还要服从「最长的一个完整句子必须能放下一行」，
        # 否则就会出现「看完了一整场日 / 落」这种把词拆开的断法。
        segs = [s for s in _SENT_SPLIT.split(raw) if s.strip()]
        if segs:
            longest = max(len(s) for s in segs)
            limit = int((W - SIDE_PAD * 2) * 0.96 / max(1, longest))
            if limit >= 44:                 # 太小的字号不如让长句硬切
                size = min(size, limit)

        lines = wrap_text(raw, font(size), W - SIDE_PAD * 2)
        for i in range(0, len(lines), MAX_LINES_PER_SCREEN):
            chunk = lines[i:i + MAX_LINES_PER_SCREEN]
            screens.append({"type": "text", "lines": chunk, "size": size})

    for b in merge_split_sentences(blocks):
        kind = (b or {}).get("type")
        if kind == "img" and b.get("src"):
            flush_text()
            screens.append({"type": "photo", "src": b["src"], "caption": b.get("caption", "")})
        elif kind == "video" and b.get("src"):
            # 用户自己拍的视频：整段按它在日记里的位置拼进去，不裁不重排（2026-12-02 用户拍板）
            flush_text()
            screens.append({"type": "video", "src": b["src"],
                            "dur": float(b.get("dur") or 0), "name": b.get("name", ""),
                            # 实时字幕跟着视频块走：[{text,start,end}]（秒）
                            "caps": b.get("caps") or []})
        elif kind == "text":
            buffer += str(b.get("value") or "")
        # 其它类型忽略，保证向前兼容
    flush_text()
    return screens


def estimate_duration(blocks: Iterable[dict], photo_sec: float = 3.0) -> int:
    """预估成片秒数，供前端在生成前展示。"""
    total = 0.0
    for s in _spans(blocks):
        if s["type"] == "photo":
            total += photo_sec
        elif s["type"] == "video":
            # 视频整段用，时长就是它自己的（拿不到就按 3 秒兜底）
            total += float(s.get("dur") or 0) or 3.0
        else:
            total += max(3.0, min(6.0, len(s["lines"]) * 1.2))
    return max(3, int(round(total)))


# ---------------------------------------------------------------- 画面绘制
def _base_canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    # 顶部一条极细的心情色，作为全片的视觉线索
    d.rectangle([0, 0, W, 6], fill=(237, 225, 203))
    return img, d


def _draw_header(d: ImageDraw.ImageDraw, date_label: str, mood: str, mood_rgb):
    d.text((SIDE_PAD, 132), date_label, font=font(30), fill=MUTED)
    if mood:
        cy = 200
        d.ellipse([SIDE_PAD, cy - 8, SIDE_PAD + 16, cy + 8], fill=mood_rgb)
        d.text((SIDE_PAD + 26, cy - 18), mood, font=font(27), fill=MUTED)


def _draw_footer(d: ImageDraw.ImageDraw, mood_rgb):
    y = H - 190
    d.rectangle([SIDE_PAD, y, SIDE_PAD + 26, y + 26], fill=mood_rgb)
    d.text((SIDE_PAD + 42, y - 2), "拾 光 机", font=font(28), fill=FAINT)


def render_text_variants(screen: dict, out_dir: Path, idx: int,
                         date_label: str, mood: str, mood_rgb) -> list[Path]:
    """一屏文字 → K 张 PNG（第 1 行、前 2 行、…… 逐行多一版）。"""
    lines = screen["lines"]
    size = screen.get("size") or 56
    fnt = font(size)
    paths: list[Path] = []
    line_h = int(size * LINE_GAP)
    block_h = len(lines) * line_h
    # 整块垂直居中，再上移 5%，让视觉重心略高于几何中心（短视频的常规做法）
    start_y = int((H - block_h) / 2 - H * 0.05)

    for shown in range(1, len(lines) + 1):
        img, d = _base_canvas()
        _draw_header(d, date_label, mood, mood_rgb)
        # 心情色竖线，与首行对齐
        d.rectangle([SIDE_PAD, start_y + 8, SIDE_PAD + 4, start_y + line_h - 12], fill=mood_rgb)
        y = start_y
        for ln in lines[:shown]:
            d.text((SIDE_PAD + 28, y), ln, font=fnt, fill=INK)
            y += line_h
        _draw_footer(d, mood_rgb)
        p = out_dir / f"s{idx:02d}_{shown}.png"
        img.save(p, "PNG")
        paths.append(p)
    return paths


# ---------------------------------------------------------------- ffmpeg
def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        exe = shutil.which("ffmpeg")
        if not exe:
            raise RuntimeError("找不到 ffmpeg（imageio-ffmpeg 未安装且系统无 ffmpeg）")
        return exe


def _run(args: list[str]):
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = (proc.stderr or "")[-1200:]
        raise RuntimeError(f"ffmpeg 失败（退出码 {proc.returncode}）：{tail}")
    return proc


def _photo_clip(src: Path, dur: float, out: Path):
    """照片屏：cover 裁成 9:16，再做 1.0→1.05 的缓慢推拉。"""
    frames = max(1, int(round(dur * FPS)))
    vf = (
        f"scale={W}:{H}:force_original_aspect_ratio=increase,"
        f"crop={W}:{H},"
        f"zoompan=z='min(1.0+0.05*on/{frames},1.05)':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
        f"format=yuv420p"
    )
    _run([ffmpeg_exe(), "-y", "-loop", "1", "-i", str(src),
          "-t", f"{dur:.3f}", "-vf", vf, "-r", str(FPS),
          "-c:v", "libx264", "-preset", "medium", "-crf", "20", str(out)])


def _text_clip(variants: list[Path], dur: float, out: Path):
    """文字屏：把逐行出现的几张 PNG 按时间轴硬切，各帧停留时长按行均分。"""
    n = len(variants)
    per = dur / n
    lst = out.with_suffix(".txt")
    lines = []
    for p in variants:
        lines.append(f"file '{p.as_posix()}'")
        lines.append(f"duration {per:.4f}")
    lines.append(f"file '{variants[-1].as_posix()}'")   # concat 需要最后重复一次
    lst.write_text("\n".join(lines), encoding="utf-8")

    vf = f"scale={W}:{H},format=yuv420p"
    _run([ffmpeg_exe(), "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
          "-vf", vf, "-r", str(FPS), "-fps_mode", "cfr",
          "-c:v", "libx264", "-preset", "medium", "-crf", "20", str(out)])
    lst.unlink(missing_ok=True)


def _concat_xfade(clips: list[tuple[Path, float]], out: Path, fade: float = 0.35,
                  crf: int = 20, preset: str = "medium"):
    """用 xfade 把所有片段淡接起来（比硬切自然，且不会每屏黑一下）。"""
    if len(clips) == 1:
        shutil.copy(clips[0][0], out)
        return

    args = [ffmpeg_exe(), "-y"]
    for p, _ in clips:
        args += ["-i", str(p)]

    parts = []
    prev = "[0:v]"
    offset = 0.0
    for i in range(1, len(clips)):
        dur_prev = clips[i - 1][1]
        offset += dur_prev - fade
        label = f"[v{i}]"
        parts.append(
            f"{prev}[{i}:v]xfade=transition=fade:duration={fade}:offset={max(0.0, offset):.4f}{label}"
        )
        prev = label

    filter_complex = ";".join(parts)
    total = sum(d for _, d in clips) - fade * (len(clips) - 1)
    _run(args + ["-filter_complex", filter_complex, "-map", prev,
                 "-t", f"{total:.3f}", "-r", str(FPS),
                 "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                 "-pix_fmt", "yuv420p", str(out)])


# ---------------------------------------------------------------- 成片拼装
# 「动起来」的新链路：每段是万相生成的一段 5 秒片子（漫画段 / 照片段），
# 这里负责把它们统一规格、套上边框与字幕、淡接成**一条**成片，再混入 BGM。
#
# 为什么边框和字幕在本地画、而不是写进 prompt：
#   ① 生成模型画中文必糊，字幕只能后期叠；
#   ② 边框是「漫画感」的主要来源，交给模型等于每段画得都不一样，接起来就散了；
#   ③ 本地画 = 零成本、可复现、改文案不用重新生成视频。

FRAME_INSET = 34          # 漫画格外框离画面边缘
FRAME_W = 9               # 外框线宽
PAPER_MARGIN = 58         # 相纸白边（左右/上）
PAPER_BOTTOM = 208        # 相纸下沿留白（写字的地方）


def _rgba(c: tuple[int, int, int], a: int = 255) -> tuple[int, int, int, int]:
    return (c[0], c[1], c[2], a)


def _caption_bubble(d: ImageDraw.ImageDraw, text: str, bottom: int,
                    ink: tuple[int, int, int]) -> None:
    """底部对白框：白底 + 墨线 + 左下小尖角。

    两条规矩：
    ① **放不下就缩字号，绝不丢字**。以前是 `wrap_text(...)[:3]`，30 字以上的字幕
       直接少了半句 —— 字被吃掉比字号小得多难看得多。
    ② **底边锚定**（参数是气泡底边而不是顶边）：一段里换字幕时气泡向上长，
       底边不动，画面才不会一跳一跳。
    前端把一条字幕限在 14 字（一行），正常路径根本不会折行；这里的缩字号
    只兜老数据（那时没有字数限制）和用户手写的超长句。
    """
    text = (text or "").strip()
    if not text:
        return
    max_w = W - 2 * 150
    fnt = font(42)
    line_h = 62
    lines = wrap_text(text, fnt, max_w)
    if len(lines) > 3:
        for size, gap in ((38, 56), (34, 50), (30, 46), (27, 42), (24, 38)):
            f2 = font(size)
            ls = wrap_text(text, f2, max_w)
            if len(ls) <= 4:
                fnt, line_h, lines = f2, gap, ls
                break
    if not lines:
        return
    tw = max(fnt.getlength(ln) for ln in lines)
    bw = int(min(W - 120, max(260, tw + 72)))
    bh = line_h * len(lines) + 44
    x0 = (W - bw) // 2
    y0 = bottom - bh
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=18,
                        fill=(255, 253, 246, 235), outline=_rgba(ink), width=4)
    # 小尖角：让对白框像从画面里"说"出来的
    ax = x0 + 46
    d.polygon([(ax, y0 + bh - 2), (ax + 26, y0 + bh - 2), (ax + 10, y0 + bh + 22)],
              fill=(255, 253, 246, 235), outline=_rgba(ink))
    d.line([(ax, y0 + bh - 2), (ax + 26, y0 + bh - 2)], fill=(255, 253, 246, 235), width=5)
    y = y0 + 22
    for ln in lines:
        d.text(((W - fnt.getlength(ln)) / 2, y), ln, font=fnt, fill=_rgba(ink))
        y += line_h


def comic_overlay(caption: str, no_label: str, mood_rgb, out: Path) -> Path:
    """漫画格：外框 + 内衬细线 + 左上序号 + 底部对白框。透明底，叠在视频上。"""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    box = [FRAME_INSET, FRAME_INSET, W - FRAME_INSET, H - FRAME_INSET]
    d.rounded_rectangle(box, radius=26, outline=_rgba(INK), width=FRAME_W)
    inner = [FRAME_INSET + 16, FRAME_INSET + 16, W - FRAME_INSET - 16, H - FRAME_INSET - 16]
    d.rounded_rectangle(inner, radius=16, outline=(255, 255, 255, 96), width=2)

    # 左上序号牌：漫画分格的习惯，读者一眼知道这是第几格
    if no_label:
        fnt = font(34)
        tw = fnt.getlength(no_label)
        pad = 16
        bx = FRAME_INSET + 30
        by = FRAME_INSET + 30
        d.rounded_rectangle([bx, by, bx + tw + pad * 2, by + 54], radius=10, fill=_rgba(INK))
        d.text((bx + pad, by + 8), no_label, font=fnt, fill=(250, 243, 231, 255))

    # 心情色小点：跟幻灯片模式一脉相承的视觉线索，放在右上角，别在画面里挡东西
    d.ellipse([W - FRAME_INSET - 62, FRAME_INSET + 36,
               W - FRAME_INSET - 44, FRAME_INSET + 54], fill=_rgba(mood_rgb))

    _caption_bubble(d, caption, H - FRAME_INSET - 130, INK)

    fnt = font(26)
    d.text((FRAME_INSET + 56, H - FRAME_INSET - 62), "拾 光 机", font=fnt,
           fill=(120, 110, 96, 190))
    img.save(out, "PNG")
    return out


def photo_overlay(caption: str, out: Path) -> Path:
    """相纸：四周白边 + 内沿细线 + 下沿写字。照片本身一格不动（保真优先）。"""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    paper = (255, 252, 244, 255)
    inner = [PAPER_MARGIN, PAPER_MARGIN, W - PAPER_MARGIN, H - PAPER_BOTTOM]

    d.rectangle([0, 0, W, PAPER_MARGIN], fill=paper)
    d.rectangle([0, H - PAPER_BOTTOM, W, H], fill=paper)
    d.rectangle([0, 0, PAPER_MARGIN, H], fill=paper)
    d.rectangle([W - PAPER_MARGIN, 0, W, H], fill=paper)
    d.rectangle(inner, outline=(214, 205, 188, 255), width=2)

    text = (caption or "").strip()
    if text:
        max_w = W - 2 * (PAPER_MARGIN + 24)
        fnt, gap = font(36), 54
        lines = wrap_text(text, fnt, max_w)
        if len(lines) > 2:                    # 放不下就缩字号，不丢字
            for size, g in ((32, 46), (28, 40), (25, 36)):
                f2 = font(size)
                ls = wrap_text(text, f2, max_w)
                if len(ls) <= 3:
                    fnt, gap, lines = f2, g, ls
                    break
        y = H - PAPER_BOTTOM + 52
        for ln in lines[:3]:
            d.text(((W - fnt.getlength(ln)) / 2, y), ln, font=fnt, fill=_rgba(MUTED))
            y += gap

    fnt = font(24)
    d.text((PAPER_MARGIN + 4, H - 52), "拾 光 机", font=fnt, fill=_rgba(FAINT))
    img.save(out, "PNG")
    return out


SUB_BOTTOM = 300          # 字幕底边距画面底部多少（1080x1920 上是安全区之上一点）
SUB_MAX_LINES = 2


def sub_overlay(text: str, out: Path) -> Path:
    """实时字幕：底部居中、白字黑描边（用户 2026-12-02 拍板的样式）。

    为什么白字黑边而不是漫画格那种米色气泡：视频是用户拍的现场画面，
    气泡框压上去像贴纸；白字黑边是 vlog 的通用写法，不挡人脸也不抢画面。
    透明底 PNG，按时间窗叠在视频上（和漫画格字幕同一套 _bake_overlay）。
    """
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    text = (text or "").strip()
    if not text:
        img.save(out, "PNG")
        return out

    max_w = W - 150
    fnt, gap, lines = font(54), 74, wrap_text(text, font(54), max_w)
    for size, g in ((54, 74), (46, 64), (40, 56), (34, 48), (29, 42)):
        f2 = font(size)
        ls = wrap_text(text, f2, max_w)
        if len(ls) <= SUB_MAX_LINES:
            fnt, gap, lines = f2, g, ls
            break
    lines = lines[:SUB_MAX_LINES]

    y = H - SUB_BOTTOM - (len(lines) - 1) * gap
    for ln in lines:
        d.text(((W - fnt.getlength(ln)) / 2, y), ln, font=fnt,
               fill=(255, 255, 255, 255), stroke_width=8, stroke_fill=(12, 10, 8, 235))
        y += gap
    img.save(out, "PNG")
    return out


def cap_windows_at(caps: list[dict], dur: float) -> list[tuple[str, float, float]]:
    """把「带时间的字幕行」夹进这一段自己的时间轴里，返回 [(文字, 起, 止)]。

    时间是相对这一段视频的（ASR 就是在这一段上识别的），所以不用做全局偏移；
    只夹边界、去重叠 —— 两行贴太近会让画面上的字跳来跳去。
    """
    out: list[tuple[str, float, float]] = []
    for c in caps or []:
        if not isinstance(c, dict):
            continue
        t = str(c.get("text") or "").strip()
        if not t:
            continue
        try:
            a = float(c.get("start") or 0)
            b = float(c.get("end") or 0)
        except (TypeError, ValueError):
            continue
        a = max(0.0, min(a, dur))
        b = max(a + 0.4, min(b, dur))
        if out and a < out[-1][2]:
            # 与上一条重叠：把上一条的结尾收到这一条开始处（留 0.2 秒最低停留）
            ps, _pe = out[-1][1], out[-1][2]
            out[-1] = (out[-1][0], ps, max(ps + 0.2, a))
        out.append((t, a, b))
    return out


def probe_duration(path: Path) -> float:
    """读时长。imageio-ffmpeg 只带 ffmpeg 不带 ffprobe，只能从 -i 的输出里抠。"""
    proc = subprocess.run([ffmpeg_exe(), "-i", str(path)],
                          capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", proc.stderr or "")
    if not m:
        return 0.0
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


def probe_has_audio(path: Path) -> bool:
    """这条片子有没有音轨（用户的视频可能本来就没声音，混音时不能硬取 [k:a]）。"""
    proc = subprocess.run([ffmpeg_exe(), "-i", str(path)],
                          capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    return bool(re.search(r"Stream #\d+:\d+.*: Audio:", proc.stderr or ""))


def _normalize_clip(src: Path, out: Path, dur: float, keep_audio: bool = False) -> None:
    """统一到 1080x1920 / 30fps。生成模型给的分辨率与帧率都不一定听话。

    中间文件用 crf16 + veryfast：后面还要叠边框、再拼一遍，中间这一道不能有损，
    但也不需要慢慢压 —— 交付码率由最后一道决定。

    keep_audio=True 用于「用户自己拍的视频」：保留它的原声（成片里听起来是现场），
    拼片时视频轨单独 concat（无音），原声在后面混音那一步按各自起点贴回去。
    """
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,"
          f"crop={W}:{H},setsar=1,fps={FPS},format=yuv420p")
    aud = ["-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2"] if keep_audio else ["-an"]
    _run([ffmpeg_exe(), "-y", "-i", str(src), "-t", f"{dur:.3f}"] + aud +
         ["-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", str(out)])


CAP_MIN_SEC = 1.4      # 一条字幕至少停多久（低于这个读不完）


def cap_windows(caps: list[str], dur: float) -> list[tuple[str, float, float]]:
    """把一段里的 N 条字幕铺满这一段：按字数比例分时间，每条至少 CAP_MIN 秒。

    为什么按字数而不是均分：14 字的句子读得比 6 字的长一倍，
    均分会让短句停太久、长句还没读完就换了。
    放不下（N × CAP_MIN > 段长）时按比例缩 —— 宁可按比例挤一点，也不重叠、不留空；
    前端会提前提示用户「这一段最多放 N 条」，所以正常走不到这个分支。
    """
    caps = [str(c).strip() for c in (caps or []) if str(c).strip()]
    if not caps or dur <= 0:
        return []
    n = len(caps)
    if dur <= n * CAP_MIN_SEC:                 # 挤：按段长均分
        span = dur / n
        return [(t, round(i * span, 3), round((i + 1) * span, 3)) for i, t in enumerate(caps)]
    spare = dur - n * CAP_MIN_SEC
    weights = [max(1, len(t)) for t in caps]
    total = float(sum(weights))
    out: list[tuple[str, float, float]] = []
    at = 0.0
    for i, t in enumerate(caps):
        d = CAP_MIN_SEC + spare * weights[i] / total
        if i == n - 1:                         # 最后一条补到结尾，吃掉累计误差
            d = dur - at
        out.append((t, round(at, 3), round(at + d, 3)))
        at += d
    return out


def _bake_overlay(norm: Path, overlays, out: Path, dur: float) -> None:
    """把一张或多张透明 PNG 叠到画面上，后几张按时间窗只在各自那一段出现。

    overlays 可以是一个 Path（老调用点：一段一张，整段都显示），
    也可以是 [(path, start, end), ...]。

    时间窗用 `gte(t,a)*lt(t,b)` 而不是 `between`：between 是闭区间，
    相邻两条在交界那一帧会同时出现，画面上就是「两句话叠在一起」。

    这一步不动视频本身，只换叠在上面的字 —— 「改字幕不重出视频」靠的就是它。
    """
    if isinstance(overlays, (str, Path)):
        overlays = [(Path(overlays), 0.0, float(dur))]
    items = [(Path(p), float(a), float(b)) for p, a, b in overlays if Path(p).is_file()]
    if not items:
        shutil.copy(norm, out)
        return
    cmd = [ffmpeg_exe(), "-y", "-i", str(norm)]
    for p, _a, _b in items:
        cmd += ["-loop", "1", "-i", str(p)]
    parts: list[str] = []
    prev = "0:v"
    for k, (_p, a, b) in enumerate(items, start=1):
        tag = f"v{k}"
        parts.append(
            f"[{prev}][{k}:v]overlay=0:0:"
            f"enable='gte(t,{max(0.0, a):.3f})*lt(t,{max(a, b):.3f})'"
            f":format=auto[{tag}]")
        prev = tag
    parts.append(f"[{prev}]format=yuv420p[vout]")
    cmd += ["-filter_complex", ";".join(parts), "-map", "[vout]",
            "-t", f"{dur:.3f}", "-r", str(FPS), "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", str(out)]
    _run(cmd)


def _mux_bgm(silent: Path, bgm: Path, out: Path, total: float) -> None:
    """混入 BGM：首尾各淡一下，音量压到 -11dB 左右，别抢画面。"""
    fade_out = max(0.0, total - 1.4)
    af = f"afade=t=in:st=0:d=1.0,afade=t=out:st={fade_out:.3f}:d=1.4,volume=0.52"
    _run([ffmpeg_exe(), "-y", "-i", str(silent), "-stream_loop", "-1", "-i", str(bgm),
          "-filter_complex", f"[1:a]{af}[a]",
          "-map", "0:v", "-map", "[a]", "-shortest",
          "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-ac", "2",
          "-movflags", "+faststart", str(out)])


def _mix_audio(silent: Path, out: Path, total: float,
               bgm_path=None, ranges=None, audios=None,
               base: float = 0.52, duck: float = 0.16) -> bool:
    """把「配乐」和「用户视频的原声」混进成片：视频那几段，配乐自动压低。

    ranges : [(start, dur)] 用户视频在成片时间轴上的位置 —— 落在这里时配乐降到 duck
    audios : [(path, start)] 真要贴回去的原声（没音轨的片段别传，取 [k:a] 会直接失败）
    没有视频段时走老的 _mux_bgm，老路径一字未改。
    """
    ranges = [(max(0.0, float(a)), max(0.0, float(d))) for a, d in (ranges or [])]
    audios = [(Path(p), max(0.0, float(a))) for p, a in (audios or []) if Path(p).is_file()]
    bp = Path(bgm_path) if bgm_path and Path(bgm_path).is_file() else None
    if not ranges and not audios:
        if bp:
            _mux_bgm(silent, bp, out, total)
            return True
        shutil.copy(silent, out)
        return False
    # 有视频段、但那段本来就没声音、又没配乐：没有可混的音源。
    # （2026-12-02 撞到：静音视频 + 不要配乐 → amix inputs=0，ffmpeg 直接报错）
    if not bp and not audios:
        shutil.copy(silent, out)
        return False

    cmd = [ffmpeg_exe(), "-y", "-i", str(silent)]
    filters: list[str] = []
    mixins: list[str] = []
    idx = 1
    if bp:
        cmd += ["-stream_loop", "-1", "-i", str(bp)]
        conds = "+".join(f"between(t,{a:.3f},{a + d:.3f})" for a, d in ranges) or "0"
        fade_out = max(0.0, total - 1.4)
        af = (f"volume='if(gt({conds},0),{duck},{base})':eval=frame,"
              f"afade=t=in:st=0:d=1.0,afade=t=out:st={fade_out:.3f}:d=1.4")
        filters.append(f"[{idx}:a]{af}[bg]")
        mixins.append("[bg]")
        idx += 1
    for k, (ap, start) in enumerate(audios, start=1):
        cmd += ["-i", str(ap)]
        filters.append(f"[{idx}:a]adelay={int(round(start * 1000))}:all=1[ua{k}]")
        mixins.append(f"[ua{k}]")
        idx += 1
    if len(mixins) == 1:
        # 只有配乐、没有可用原声：直接把它接到视频上
        filters.append(f"{mixins[0]}apad[aout]")
    else:
        filters.append("".join(mixins) + f"amix=inputs={len(mixins)}:normalize=0:duration=longest,apad[aout]")
    # 结尾用 -t 卡成片的长度，不能再用 -shortest：
    # 用户视频只有 3 秒时，唯一那条原声比成片短，-shortest 会把整条片子砍到 3 秒
    # （2026-12-02 实测：视频 3.1 秒 + 照片 3 秒，成片只剩 3.1 秒）。
    # apad 把音轨补到成片长度，-t 保证音视频同样长。
    cmd += ["-filter_complex", ";".join(filters), "-map", "0:v", "-map", "[aout]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ac", "2",
            "-t", f"{max(0.1, float(total)):.3f}", "-movflags", "+faststart", str(out)]
    _run(cmd)
    return bool(bp)


def compose_episode(clips: list[dict], out_path: str | Path,
                    mood: str = "", date_label: str = "",
                    bgm_path: str | Path | None = None,
                    media_root: str | Path | None = None,
                    fade: float = 0.30) -> dict:
    """
    把逐段生成的片子拼成一条成片。

    clips: [{"src": "/media/x.mp4", "kind": "comic"|"photo",
             "caption": "这一格的字幕", "no": "01", "dur": 5.0}]
            src 支持 /media/... 相对地址（配 media_root）或绝对路径。
    返回  {ok, path, duration, segments, size_mb, bgm}
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    mood_rgb = _hex(MOOD_COLORS.get(mood, "#9ECB8B"))

    if not clips:
        raise ValueError("没有可拼接的片段")

    work = Path(tempfile.mkdtemp(prefix="sgj_compose_"))
    try:
        baked: list[tuple[Path, float]] = []
        ranges: list[tuple[float, float]] = []      # 用户视频在成片时间轴上的位置（配乐在这几段压低）
        audios: list[tuple[Path, float]] = []      # 要贴回去的原声
        at = 0.0
        for i, c in enumerate(clips):
            src = Path(str(c.get("src") or ""))
            if not src.is_absolute():
                base = Path(media_root) if media_root else Path.cwd()
                src = base / str(c.get("src")).lstrip("/")
            if not src.is_file():
                raise FileNotFoundError(f"第 {i + 1} 段找不到片子：{src}")
            dur = float(c.get("dur") or 0) or probe_duration(src)
            if dur <= 0:
                continue

            start = max(0.0, at - fade * len(baked))
            at += dur
            norm = work / f"n{i:02d}.mp4"

            # 用户自己拍的视频：整段拼进去、保留原声、不烧漫画字幕（那是他的现场，不是漫画格）
            if c.get("kind") == "video":
                _normalize_clip(src, norm, dur, keep_audio=True)
                ranges.append((start, dur))
                if probe_has_audio(norm):
                    audios.append((norm, start))
                # 实时字幕：按视频里说话的时间窗烧白字黑边（2026-12-02 用户要从音频自动生成）
                wins = cap_windows_at(c.get("caps") or [], dur)
                if wins:
                    ovs: list[tuple[Path, float, float]] = []
                    for k, (txt, a, b) in enumerate(wins):
                        op = work / f"s{i:02d}_{k}.png"
                        sub_overlay(txt, op)
                        ovs.append((op, a, b))
                    subbed = work / f"b{i:02d}.mp4"
                    _bake_overlay(norm, ovs, subbed, dur)   # 只出画面，原声仍在 audios 里
                    baked.append((subbed, dur))
                else:
                    baked.append((norm, dur))
                continue

            _normalize_clip(src, norm, dur)

            # 这一段要说的话：以 captions（一条一行）为准，没有就退回老字段 caption。
            # 一条字幕一张透明图，按时间窗依次出现 —— 位置与气泡大小固定，
            # 换的只是字，所以画面不会一跳一跳。
            caps = [str(x).strip() for x in (c.get("captions") or []) if str(x).strip()]
            if not caps:
                one = str(c.get("caption") or "").strip()
                if one:
                    caps = [one]
            wins = cap_windows(caps, dur) or [("", 0.0, dur)]
            ovs: list[tuple[Path, float, float]] = []
            for k, (txt, a, b) in enumerate(wins):
                op = work / f"o{i:02d}_{k}.png"
                if c.get("kind") == "photo":
                    photo_overlay(txt, op)
                else:
                    comic_overlay(txt, str(c.get("no") or f"{i + 1:02d}"), mood_rgb, op)
                ovs.append((op, a, b))

            baked_p = work / f"b{i:02d}.mp4"
            _bake_overlay(norm, ovs, baked_p, dur)
            baked.append((baked_p, dur))

        if not baked:
            raise ValueError("所有片段都不可用")

        silent = work / "silent.mp4"
        _concat_xfade(baked, silent, fade, crf=22, preset="medium")
        total = sum(d for _, d in baked) - fade * (len(baked) - 1)

        used_bgm = False
        if bp_file := (Path(bgm_path) if bgm_path else None):
            used_bgm = bp_file.is_file()
        if ranges:
            # 有用户视频：配乐 + 原声一起混，视频段配乐自动压低
            used_bgm = _mix_audio(silent, out_path, total,
                                  bgm_path if used_bgm else None, ranges, audios)
        elif used_bgm:
            _mux_bgm(silent, bp_file, out_path, total)
        else:
            shutil.copy(silent, out_path)

        return {
            "ok": True,
            "path": str(out_path),
            "duration": round(total, 2),
            "segments": len(baked),
            "size_mb": round(out_path.stat().st_size / 1024 / 1024, 2),
            "bgm": used_bgm,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------- 主入口
def render_slides(blocks: list[dict], out_path: str | Path,
                  date_label: str = "", mood: str = "",
                  media_root: str | Path | None = None,
                  photo_sec: float = 3.0,
                  bgm_path: str | Path | None = None,
                  on_step=None) -> dict:
    """
    blocks     有序块序列：[{'type':'text','value':...}, {'type':'img','src':'/media/uploads/x.jpg'}]
    out_path   输出 mp4 路径
    media_root 用于解析 /media/... 相对路径（指向 shiguangji-app 目录）
    bgm_path   背景乐文件（None = 无声，老调用行为不变）；36~52 秒的曲子靠
               _mux_bgm 的 -stream_loop -1 循环铺满整条成片
    on_step    on_step(done, total)：每开始一屏前回调一次。给队列页报进度用，
               也允许回调里抛异常来「中途叫停」（队列的取消就是这样进到渲染里的）。
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    mood_rgb = _hex(MOOD_COLORS.get(mood, "#9ECB8B"))

    screens = _spans(blocks)
    if not screens:
        raise ValueError("没有任何可渲染的内容（日记和照片都是空的）")

    work = Path(tempfile.mkdtemp(prefix="sgj_render_"))
    try:
        clips: list[tuple[Path, float]] = []
        ranges: list[tuple[float, float]] = []      # 用户视频在成片里的位置（配乐在这几段压低）
        audios: list[tuple[Path, float]] = []      # 要贴回去的原声
        fade = 0.35
        at = 0.0
        for i, s in enumerate(screens):
            if on_step:
                on_step(i, len(screens))
            start = max(0.0, at - fade * len(clips))
            if s["type"] == "video":
                src = Path(s["src"])
                if not src.is_absolute():
                    base = Path(media_root) if media_root else Path.cwd()
                    src = base / str(s["src"]).lstrip("/")
                if not src.exists():
                    continue
                dur = float(s.get("dur") or 0) or probe_duration(src)
                if dur <= 0:
                    continue
                clip = work / f"c{i:02d}.mp4"
                _normalize_clip(src, clip, dur, keep_audio=True)
                ranges.append((start, dur))
                if probe_has_audio(clip):
                    audios.append((clip, start))
                # 实时字幕：与 AI 路径同一套 —— 按视频里说话的时间窗烧白字黑边，
                # 原声仍从未烧字的那份贴回（_bake_overlay 出的是无音轨画面）。
                wins = cap_windows_at(s.get("caps") or [], dur)
                if wins:
                    used = work / f"vc{i:02d}.mp4"
                    ovs: list[tuple[Path, float, float]] = []
                    for k, (txt, a, b) in enumerate(wins):
                        op = work / f"vs{i:02d}_{k}.png"
                        sub_overlay(txt, op)
                        ovs.append((op, a, b))
                    _bake_overlay(clip, ovs, used, dur)
                    clips.append((used, dur))
                else:
                    clips.append((clip, dur))
                at += dur
                continue
            if s["type"] == "photo":
                src = Path(s["src"])
                if not src.is_absolute():
                    base = Path(media_root) if media_root else Path.cwd()
                    # /media/uploads/x.jpg → <app>/media/uploads/x.jpg
                    src = base / str(s["src"]).lstrip("/")
                if not src.exists():
                    continue          # 源图丢了就跳过这一屏，不中断整片
                clip = work / f"c{i:02d}.mp4"
                _photo_clip(src, photo_sec, clip)
                clips.append((clip, photo_sec))
                at += photo_sec
            else:
                variants = render_text_variants(s, work, i, date_label, mood, mood_rgb)
                dur = max(3.0, min(6.0, len(s["lines"]) * 1.2))
                clip = work / f"c{i:02d}.mp4"
                _text_clip(variants, dur, clip)
                clips.append((clip, dur))
                at += dur

        if not clips:
            raise ValueError("没有可用的照片，也没有文字")

        _concat_xfade(clips, out_path, fade)

        total = sum(d for _, d in clips) - fade * (len(clips) - 1)

        used_bgm = False
        bp = Path(bgm_path) if bgm_path else None
        has_bgm = bool(bp and bp.is_file())
        if ranges:
            # 有用户视频：配乐 + 原声一起混（视频段配乐压低），先出临时片再顶替
            mixed = out_path.with_name(out_path.stem + "_mix.mp4")
            used_bgm = _mix_audio(out_path, mixed, total, bp if has_bgm else None,
                                  ranges, audios)
            mixed.replace(out_path)
        elif has_bgm:
            # 不能原地混音（ffmpeg 读写出同一个文件会截断输入）：先出临时片再顶替
            mixed = out_path.with_name(out_path.stem + "_bgm.mp4")
            _mux_bgm(out_path, bp, mixed, total)
            mixed.replace(out_path)
            used_bgm = True

        return {
            "ok": True,
            "path": str(out_path),
            "duration": round(total, 2),
            "screens": len(clips),
            "size_mb": round(out_path.stat().st_size / 1024 / 1024, 2),
            "bgm": used_bgm,
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
