# -*- coding: utf-8 -*-
"""
走查：视频进成片（render.py）
=============================
2026-12-02 起「视频地位和照片、文字一样」：整段按日记顺序拼进去，保留原声，
视频那几段配乐自动压低。这个脚本全部本地合成、¥0、不连任何模型，守住四件事：

  1. 幻灯片：视频段落在时间轴的正确位置（抽帧看颜色，不是看日志）；
  2. 视频段整段用、不裁 —— 成片总时长 = 各段之和 - 转场重叠；
  3. 成片有音轨（配乐 + 原声都进去了）；
  4. 视频那一段配乐被压低（同一条片子上量两段 RMS 比值）；
  5. AI 用的 compose_episode 走同一套（clips 里 kind=video），也照样成立；
  6. 没有视频段时老路径不变（只铺配乐、不混音）。

跑法：./.venv/Scripts/python.exe tests/qa_render_video.py
"""

import sys as _sys
from pathlib import Path as _Path
_root = _Path(__file__).resolve().parent
while not (_root / "server.py").exists() and _root != _root.parent:
    _root = _root.parent
_sys.path.insert(0, str(_root))

import array
import math
import subprocess
import tempfile
import wave
from pathlib import Path

import imageio_ffmpeg

import render
from tests.harness import ok, report

EXE = imageio_ffmpeg.get_ffmpeg_exe()
BGM = Path(_root) / "assets" / "bgm_soft.m4a"


def _mk_video(path: Path, dur: float, color: str, tone: bool) -> None:
    """造一段测试视频：纯色 + 可选 440Hz 正弦（有音轨 / 无音轨两种都要）。"""
    args = [EXE, "-y", "-f", "lavfi", "-i", f"color=c={color}:s=720x1280:r=30:d={dur}"]
    if tone:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={dur}", "-shortest",
                 "-c:a", "aac"]
    args += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
    subprocess.run(args, check=True, capture_output=True)


def _frame_rgb(video: Path, t: float, out: Path) -> tuple:
    subprocess.run([EXE, "-y", "-ss", str(t), "-i", str(video), "-frames:v", "1", str(out)],
                   check=True, capture_output=True)
    raw = subprocess.run([EXE, "-i", str(out), "-vf", "scale=1:1", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
    return tuple(raw[:3])


def _rms(video: Path, a: float, b: float) -> float:
    w = Path(tempfile.mkdtemp(prefix="sgj_rms_")) / "x.wav"
    subprocess.run([EXE, "-y", "-ss", str(a), "-to", str(b), "-i", str(video),
                    "-vn", "-ac", "1", "-ar", "16000", str(w)], check=True, capture_output=True)
    with wave.open(str(w), "rb") as f:
        data = f.readframes(f.getnframes())
    arr = array.array("h")
    arr.frombytes(data)
    if not arr:
        return 0.0
    return math.sqrt(sum(x * x for x in arr) / len(arr))


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="sgj_qvid_"))
    (root / "media" / "video").mkdir(parents=True)
    vid = root / "media" / "video" / "silent.mp4"     # 无声红底 4 秒：便于单独量配乐
    _mk_video(vid, 4.0, "red", tone=False)
    ring = root / "media" / "video" / "tone.mp4"      # 带 440Hz 的绿底 3 秒：验原声
    _mk_video(ring, 3.0, "green", tone=True)

    print("[1] 幻灯片：文字 + 视频 + 文字，视频段整段拼在中间")
    blocks = [
        {"type": "text", "value": "第一句：出发了。"},
        {"type": "video", "src": "/media/video/silent.mp4", "dur": 4.0, "name": "路上"},
        {"type": "text", "value": "第三句：到山顶了。"},
    ]
    out = root / "slide.mp4"
    res = render.render_slides(blocks, out, date_label="12月2日", mood="开心",
                               media_root=root, bgm_path=BGM)
    ok("幻灯片：三段都算进去了", res["screens"] == 3, res["screens"])
    ok("幻灯片：总时长 = 3 + 4 + 3 - 两处转场", abs(res["duration"] - 9.3) < 0.15, res["duration"])
    text_rgb = _frame_rgb(out, 1.0, root / "f1.png")
    vid_rgb = _frame_rgb(out, 3.6, root / "f2.png")
    ok("幻灯片：第 1 秒是文字屏（米色）", min(text_rgb) > 200, text_rgb)
    ok("幻灯片：第 3.6 秒是用户视频（红）", vid_rgb[0] > 200 and vid_rgb[1] < 60, vid_rgb)
    ok("幻灯片：成片有音轨", render.probe_has_audio(out))
    r_text, r_vid = _rms(out, 0.8, 2.2), _rms(out, 3.2, 5.8)
    ok("幻灯片：视频段配乐被压低（RMS 比值 < 0.5）",
       r_text > 0 and r_vid / r_text < 0.5, "%.0f / %.0f" % (r_vid, r_text))

    print("[2] 视频自带原声：要真的进成片")
    blocks2 = [
        {"type": "video", "src": "/media/video/tone.mp4", "dur": 3.0},
        {"type": "text", "value": "后面一句。"},
    ]
    out2 = root / "with_tone.mp4"
    render.render_slides(blocks2, out2, media_root=root, bgm_path=None)
    ok("原声：无配乐时成片仍有音轨", render.probe_has_audio(out2))
    ok("原声：视频那几秒的声音明显更大（440Hz 进来了）",
       _rms(out2, 0.4, 2.4) > 800, "%.0f" % _rms(out2, 0.4, 2.4))

    print("[3] AI 模式用的 compose_episode：kind=video 走同一套")
    out3 = root / "episode.mp4"
    clips = [
        {"src": "/media/video/tone.mp4", "kind": "video", "dur": 3.0},
        {"src": "/media/video/silent.mp4", "kind": "photo", "dur": 3.0, "caption": "照片那一格"},
    ]
    r3 = render.compose_episode(clips, out3, mood="开心", bgm_path=BGM, media_root=root)
    ok("AI：两段都进成片", r3["segments"] == 2, r3["segments"])
    ok("AI：总时长含视频那 3 秒", abs(r3["duration"] - 5.7) < 0.15, r3["duration"])
    ok("AI：成片有音轨", render.probe_has_audio(out3))
    ok("AI：视频段原声在（RMS > 800）", _rms(out3, 0.4, 2.4) > 800,
       "%.0f" % _rms(out3, 0.4, 2.4))

    print("[4] 没有视频段：老路径不变（只铺配乐）")
    out4 = root / "old.mp4"
    r4 = render.render_slides([{"type": "text", "value": "只有文字。"}], out4,
                              media_root=root, bgm_path=BGM)
    ok("老路径：只有文字也能出片", r4["screens"] == 1 and r4["bgm"] is True, r4)
    ok("老路径：成片有配乐音轨", render.probe_has_audio(out4))

    print("[5] 实时字幕：按视频里说话的时间烧白字黑边（2026-12-02 用户要的）")
    _mk_video(root / "media" / "video" / "blue.mp4", 3.0, "navy", tone=False)
    out5 = root / "subs.mp4"
    clips5 = [{"src": "/media/video/blue.mp4", "kind": "video", "dur": 3.0,
               "caps": [{"text": "今天风挺大", "start": 0.5, "end": 1.5},
                        {"text": "缆车晃得厉害", "start": 1.6, "end": 2.6}]}]
    r5 = render.compose_episode(clips5, out5, media_root=root, bgm_path=None)
    ok("字幕：成片时长没被改", abs(r5["duration"] - 3.0) < 0.15, r5["duration"])

    def band(t: float):
        """字幕带（画面 70%~95% 高度）里的白字像素数：烧了字幕会明显变多。"""
        png = root / f"band{int(t * 10)}.png"
        subprocess.run([EXE, "-y", "-ss", str(t), "-i", str(out5), "-frames:v", "1", str(png)],
                       check=True, capture_output=True)
        from PIL import Image
        im = Image.open(png).convert("RGB")
        w, h = im.size
        crop = im.crop((0, int(h * 0.70), w, int(h * 0.95)))
        px = list(crop.getdata())
        return sum(1 for (r, g, b) in px if r > 200 and g > 200 and b > 200)

    before, inside, inside2, after = band(0.2), band(1.0), band(2.1), band(2.9)
    ok("字幕：第一句出现前（0.2s）底部没有白字", before < 60, before)
    ok("字幕：第一句那 1 秒里底部有白字", inside > 600, inside)
    ok("字幕：第二句那 1 秒里底部也有白字", inside2 > 600, inside2)
    ok("字幕：最后一句结束后不再烧字", after < 60, after)
    ok("字幕：烧字不影响原声", render.probe_has_audio(out5) is False)   # 这段测试片本来无声

    print("[6] 视频没字幕：一个像素都不该动（老路径）")
    out6 = root / "nosub.mp4"
    r6 = render.compose_episode([{"src": "/media/video/blue.mp4", "kind": "video", "dur": 3.0}],
                                out6, media_root=root, bgm_path=None)
    ok("无字幕：照样出片", r6["segments"] == 1, r6["segments"])

    print("[7] 幻灯片的视频段也有实时字幕（2026-12-02 用户拍板补上）")
    out7 = root / "slide_subs.mp4"
    blocks7 = [
        {"type": "video", "src": "/media/video/blue.mp4", "dur": 3.0, "name": "路上",
         "caps": [{"text": "今天风挺大", "start": 0.5, "end": 1.5},
                  {"text": "缆车晃得厉害", "start": 1.6, "end": 2.6}]},
        {"type": "text", "value": "结尾一句。"},
    ]
    r7 = render.render_slides(blocks7, out7, date_label="12月2日", mood="开心",
                              media_root=root, bgm_path=None)
    ok("幻灯片字幕：时长 = 3 + 3 - 一处转场", abs(r7["duration"] - 5.65) < 0.15,
       r7["duration"])

    def sband(t: float) -> int:
        """与 [5] 同款字幕带（画面 78%~90% 高度）里的白字像素数。"""
        png = root / f"sband{int(t * 10)}.png"
        subprocess.run([EXE, "-y", "-ss", str(t), "-i", str(out7), "-frames:v", "1", str(png)],
                       check=True, capture_output=True)
        from PIL import Image
        im = Image.open(png).convert("RGB")
        w, h = im.size
        crop = im.crop((0, int(h * 0.78), w, int(h * 0.90)))
        px = list(crop.getdata())
        return sum(1 for (r, g, b) in px if r > 200 and g > 200 and b > 200)

    gap, w1, w2, tail = sband(1.55), sband(0.8), sband(2.1), sband(2.9)
    ok("幻灯片字幕：第一句那几秒底部有白字", w1 > 600, w1)
    ok("幻灯片字幕：第二句也有", w2 > 600, w2)
    ok("幻灯片字幕：两句话之间的空隙没有字", gap < 60, gap)
    ok("幻灯片字幕：说完之后不再烧字", tail < 60, tail)

    return report()


if __name__ == "__main__":
    raise SystemExit(main())
