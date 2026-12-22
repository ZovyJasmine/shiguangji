# -*- coding: utf-8 -*-
"""
拾光机 · 背景乐合成（曲库 4 首）
===================
自作曲，不引用任何外部音频素材 —— 所以没有版权问题，也不依赖网盘链接。

为什么不用现成免版权音乐：
    ① 「免版权」的授权条款经常要署名、禁用商用、禁用二次分发，答辩演示时说不清楚；
    ② 素材文件动辄几十 MB，进不了交接包；
    ③ 这段片子要的是「不抢戏」，正弦叠加的柔性和弦刚好够。

曲库（v2.1 P2，用户拍板 Q8：曲库 4 首、幻灯片默认「温柔」）：
    soft   温柔 · C-G-Am-F · 4.5 秒/和弦 · 铺垫 + 低音 + 稀疏长铃（原有曲子，参数不变）
    bright 轻快 · C-G-Am-F · 2.6 秒/和弦 · 拨弦感（指数衰减）+ 密铃 + 低音重一点
    calm   安静 · Am-F-C-G · 6.5 秒/和弦 · 只留铺垫和低音，起落都慢，音量最低
    memory 怀旧 · Am-F-C-G · 5.2 秒/和弦 · 暖音色（二次谐波偏多）+ 低八度稀铃 + 长回声

每首 30~52 秒，`-stream_loop -1` 循环铺满成片；约 500KB/首，全部无版权。
试听直接用整曲文件，前端播 15 秒即停（不必另出 preview 片段）。

用法：
    python make_bgm.py               # 生成 assets/bgm_{soft,bright,calm,memory}.m4a
"""
from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np

SR = 44100
ASSETS = Path(__file__).resolve().parent / "assets"

TRACKS = {
    # key: (中文名, 每和弦秒, 循环遍数, 和弦进行(铺垫音,低音根音), 铃(偏移,音高)表, 铺垫参数, 低音参数, 铃参数, 延迟)
    "soft": dict(
        label="温柔", chord=4.5, cycles=2,
        prog=[([48, 55, 64], 36), ([43, 50, 59], 31), ([45, 52, 60], 33), ([41, 48, 57], 29)],
        sparkle=[(0.35, 72), (2.60, 76), (0.35, 74), (2.60, 71),
                 (0.35, 72), (2.60, 69), (0.35, 69), (2.60, 72)],
        pad=dict(amp=0.16, attack=1.1, release=1.6,
                 harmonics=((1.0, 1.0), (2.0, 0.18), (3.0, 0.07)), decay=0.0),
        bass=dict(amp=0.19, attack=0.35, release=1.4,
                  harmonics=((1.0, 1.0), (2.0, 0.30)), decay=0.0),
        bell=dict(amp=0.085, attack=0.012, release=0.5,
                  harmonics=((1.0, 1.0), (2.0, 0.35), (3.0, 0.14)), decay=1.6),
        bell_dur=2.2, delay=(0.36, 0.30, 0.26),
    ),
    "bright": dict(
        label="轻快", chord=2.6, cycles=3,
        prog=[([48, 55, 64], 36), ([43, 50, 59], 31), ([45, 52, 60], 33), ([41, 48, 57], 29)],
        sparkle=[(0.20, 79), (1.05, 84), (1.70, 79), (0.20, 81), (1.05, 76),
                 (1.70, 81), (0.20, 76), (1.05, 79), (1.70, 84)],
        pad=dict(amp=0.13, attack=0.05, release=0.7,
                 harmonics=((1.0, 1.0), (2.0, 0.45), (3.0, 0.22), (4.0, 0.09)), decay=1.1),
        bass=dict(amp=0.23, attack=0.02, release=0.5,
                  harmonics=((1.0, 1.0), (2.0, 0.35)), decay=0.9),
        bell=dict(amp=0.075, attack=0.006, release=0.35,
                  harmonics=((1.0, 1.0), (2.0, 0.30), (3.0, 0.18)), decay=2.0),
        bell_dur=1.2, delay=(0.22, 0.24, 0.18),
    ),
    "calm": dict(
        label="安静", chord=6.5, cycles=2,
        prog=[([45, 52, 60], 33), ([41, 48, 57], 29), ([48, 55, 64], 36), ([43, 50, 59], 31)],
        sparkle=[(3.10, 72), (3.10, 69), (3.10, 76), (3.10, 71)],
        pad=dict(amp=0.12, attack=2.0, release=2.6,
                 harmonics=((1.0, 1.0), (2.0, 0.12)), decay=0.0),
        bass=dict(amp=0.13, attack=0.9, release=2.2,
                  harmonics=((1.0, 1.0), (2.0, 0.18)), decay=0.0),
        bell=dict(amp=0.055, attack=0.03, release=1.1,
                  harmonics=((1.0, 1.0), (2.0, 0.25)), decay=1.1),
        bell_dur=3.0, delay=(0.52, 0.32, 0.28),
    ),
    "memory": dict(
        label="怀旧", chord=5.2, cycles=2,
        prog=[([45, 52, 60], 33), ([41, 48, 57], 29), ([48, 55, 64], 36), ([43, 50, 59], 31)],
        sparkle=[(0.60, 60), (3.40, 64), (0.60, 57), (3.40, 60),
                 (0.60, 64), (3.40, 67), (0.60, 60), (3.40, 64)],
        pad=dict(amp=0.15, attack=1.4, release=2.0,
                 harmonics=((1.0, 1.0), (2.0, 0.34), (3.0, 0.10)), decay=0.35),
        bass=dict(amp=0.17, attack=0.5, release=1.8,
                  harmonics=((1.0, 1.0), (2.0, 0.26)), decay=0.0),
        bell=dict(amp=0.07, attack=0.02, release=0.8,
                  harmonics=((1.0, 1.0), (2.0, 0.30)), decay=1.3),
        bell_dur=2.6, delay=(0.55, 0.34, 0.30),
    ),
}


def midi_freq(n: float) -> float:
    return 440.0 * (2.0 ** ((n - 69) / 12.0))


def adsr(n: int, attack: float, release: float) -> np.ndarray:
    """起音渐强、尾音渐弱；中间保持 1。避免点击声（爆音）的关键。"""
    env = np.ones(n, dtype=np.float64)
    a = min(n, int(attack * SR))
    r = min(n, int(release * SR))
    if a > 1:
        env[:a] = np.linspace(0.0, 1.0, a) ** 1.5
    if r > 1:
        env[-r:] *= np.linspace(1.0, 0.0, r) ** 1.2
    return env


def tone(freq: float, dur: float, amp: float, attack: float, release: float,
         harmonics: tuple[tuple[float, float], ...] = ((1.0, 1.0), (2.0, 0.22)),
         decay: float = 0.0) -> np.ndarray:
    """一个音：基频 + 少量高次谐波。decay>0 时整体呈指数衰减（铃/拨弦感）。"""
    n = int(dur * SR)
    t = np.arange(n) / SR
    wave_ = np.zeros(n, dtype=np.float64)
    for mult, gain in harmonics:
        wave_ += gain * np.sin(2 * np.pi * freq * mult * t)
    env = adsr(n, attack, release)
    if decay > 0:
        env *= np.exp(-decay * t)
    return wave_ * env * amp


def build_channel(cfg: dict, detune: float) -> np.ndarray:
    chord, cycles, prog = cfg["chord"], cfg["cycles"], cfg["prog"]
    total = int(chord * len(prog) * cycles * SR)
    buf = np.zeros(total, dtype=np.float64)

    for cycle in range(cycles):
        for ci, (pad, bass) in enumerate(prog):
            start = int((cycle * len(prog) + ci) * chord * SR)

            for note in pad:
                f = midi_freq(note) * (1.0 + detune)
                p = cfg["pad"]
                seg = tone(f, chord, p["amp"], p["attack"], p["release"],
                           harmonics=p["harmonics"], decay=p["decay"])
                buf[start:start + len(seg)] += seg

            b = cfg["bass"]
            seg = tone(midi_freq(bass) * (1.0 + detune), chord,
                       b["amp"], b["attack"], b["release"],
                       harmonics=b["harmonics"], decay=b["decay"])
            buf[start:start + len(seg)] += seg

        # 上方点缀铃：按曲目自己的位置表落
        for ci in range(len(prog)):
            base = (cycle * len(prog) + ci)
            for offset, note in _sparkle_for(cfg, ci):
                start = int((base * chord + offset) * SR)
                bl = cfg["bell"]
                seg = tone(midi_freq(note) * (1.0 + detune), cfg["bell_dur"],
                           bl["amp"], bl["attack"], bl["release"],
                           harmonics=bl["harmonics"], decay=bl["decay"])
                end = min(total, start + len(seg))
                buf[start:end] += seg[:end - start]

    return buf


def _sparkle_for(cfg: dict, ci: int):
    """铃表按和弦数分组：一首曲子的表平铺给每个和弦取两个。"""
    n = len(cfg["prog"])
    per = max(1, len(cfg["sparkle"]) // n)
    return cfg["sparkle"][ci * per:(ci + 1) * per] or cfg["sparkle"][:2]


def feedback_delay(x: np.ndarray, delay_s: float, feedback: float, wet: float) -> np.ndarray:
    """反馈延迟：让声音有房间感，又不会糊成一团。"""
    d = int(delay_s * SR)
    out = x.copy()
    for k in (1, 2, 3):
        if k * d >= len(x):
            break
        out[k * d:] += x[:len(x) - k * d] * (feedback ** k) * wet
    return out


def _ffmpeg_exe() -> str | None:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        import shutil
        return shutil.which("ffmpeg")


def synth_track(key: str, cfg: dict) -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)

    left = build_channel(cfg, +0.0012)
    right = build_channel(cfg, -0.0012)
    d, fb, wet = cfg["delay"]
    left = feedback_delay(left, d, fb, wet)
    right = feedback_delay(right, d * 1.15, fb * 0.94, wet * 0.92)

    stereo = np.stack([left, right], axis=1)
    peak = float(np.max(np.abs(stereo))) or 1.0
    stereo = stereo / peak * 0.72                     # 留出余量，别削波
    stereo = np.tanh(stereo * 1.06) * 0.94            # 极轻的软削，压掉尖锐感

    pcm = (stereo * 32767).astype("<i2")
    wav_path = ASSETS / f"bgm_{key}.wav"
    with wave.open(str(wav_path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(pcm.tobytes())

    m4a = ASSETS / f"bgm_{key}.m4a"
    exe = _ffmpeg_exe()
    if exe:
        subprocess.run([exe, "-y", "-i", str(wav_path), "-c:a", "aac",
                        "-b:a", "112k", "-ac", "2", str(m4a)],
                       check=True, capture_output=True)
        print(f"bgm_{key} ({cfg['label']})  m4a  {m4a.stat().st_size / 1024:.0f} KB")
        wav_path.unlink(missing_ok=True)             # 只留压缩版，交接包小一半
    else:
        print(f"bgm_{key}: 没找到 ffmpeg，保留 wav")


def main() -> None:
    for key, cfg in TRACKS.items():
        synth_track(key, cfg)


if __name__ == "__main__":
    main()
