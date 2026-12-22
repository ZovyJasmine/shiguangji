# -*- coding: utf-8 -*-
"""
视频字幕（按说话时间）
======================
用户希望「视频里说了什么，字幕就跟着说」—— 字幕要按语音时间窗出现，而不是按字数硬摊。

为什么不用现成的 /api/transcribe：它走 `qwen3-asr-flash`，只回一段纯文字，
没有每句话的起止时间；拿字数比例去摊，遇到停顿就会飘（先说 5 秒话、停 3 秒、
再说 3 秒，摊出来第二句已经跑到沉默里去了）。

这里走 `qwen-audio-3.1-asr-flash`：同步调用、吃 base64、**固定返回句级与字级时间戳**
（毫秒）。实测要点：
  · 不开 `speaker_diarization_enabled` 时，`output.sentence` 会把整段合成一句
    （12 秒里说了三遍也只给一句，时间从第一遍扯到最后一遍）—— 字幕没法用；
  · 开了它才有 `output.sentences[]`，逐句、各带 begin_time / end_time。
    我们的音轨本来就是单声道 16k mp3，满足它的前提。

调用链：抽 16k 单声道 mp3 → base64 → 同步识别 → 句子切成一行 ≤14 字的字幕行
（长句在一句之内按字数比例分时间，短句原样）→ 落一份缓存在 media/subs/。
同一段视频（路径 + 大小 + mtime 不变）只识别一次，改字幕、重拼都不再花钱。
"""
import base64
import hashlib
import json
import math
import re
import uuid
from pathlib import Path

from app.clients import dashscope as ds
from app.config import MEDIA_DIR

ASR_TIMED_MODEL = "qwen-audio-3.1-asr-flash"
SUB_DIR = MEDIA_DIR / "subs"

MAX_LINE = 14          # 一行字幕最多几个字（与漫画格字幕同一口径）
MIN_LINE_SEC = 0.6     # 一行至少停这么久，太短看不及
MAX_AUDIO_SEC = 300    # 同步接口上限 5 分钟；超过就明说，别硬塞

_SENT_SPLIT = re.compile(r"[。！？!?…；;\n]+")
_PAUSE_SPLIT = re.compile(r"[，,、：:]+")


def _mp3_of(src: Path, out: Path) -> None:
    """任意音视频 → 16k 单声道 mp3（ASR 认这个、体积也小）。"""
    import render as R
    R._run([R.ffmpeg_exe(), "-y", "-i", str(src),
            "-vn", "-ar", "16000", "-ac", "1", "-b:a", "48k", str(out)])


def _cache_path(src: Path) -> Path:
    st = src.stat()
    raw = f"{src.resolve()}|{st.st_size}|{int(st.st_mtime)}"
    h = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
    return SUB_DIR / f"{h}.json"


def _split_long(text: str, start: float, end: float) -> list[dict]:
    """一句识别结果 → 若干条字幕行，时间按字数比例分。

    为什么还要拆：ASR 给的是「句子」，一句话常常二十几个字，
    缩到 1080 宽里得缩成蚂蚁字。这里按标点 → 再按字数，切成 ≤14 字，
    时间在同句内按字数比例切 —— 同句内语速基本一致，够准。
    """
    text = (text or "").strip()
    if not text:
        return []

    def pieces(s: str) -> list[str]:
        out: list[str] = []
        for chunk in _PAUSE_SPLIT.split(s):
            chunk = chunk.strip()
            while len(chunk) > MAX_LINE:
                # 没有标点可切就硬切，别把一整句塞成一行
                out.append(chunk[:MAX_LINE])
                chunk = chunk[MAX_LINE:]
            if chunk:
                out.append(chunk)
        return out or [s]

    parts: list[str] = []
    for seg in _SENT_SPLIT.split(text):
        seg = seg.strip()
        if seg:
            parts += pieces(seg)
    if not parts:
        return []

    span = max(0.3, float(end) - float(start))
    total = sum(max(1, len(p)) for p in parts)
    out: list[dict] = []
    at = float(start)
    for i, p in enumerate(parts):
        d = span * max(1, len(p)) / total
        if i == len(parts) - 1:
            d = max(0.0, float(end) - at)          # 最后一条补到句尾，吃掉累计误差
        d = max(MIN_LINE_SEC, d)
        out.append({"text": p, "start": round(at, 2), "end": round(at + d, 2)})
        at += d
    return out


def _sentences(out: dict) -> list[dict]:
    """从响应里抠句子。优先 sentences[]（逐句带时间），退回 sentence（整合成一句）。"""
    sents = out.get("sentences")
    if isinstance(sents, list) and sents:
        return [s for s in sents if isinstance(s, dict) and (s.get("text") or "").strip()]
    one = out.get("sentence")
    if isinstance(one, dict) and (one.get("text") or "").strip():
        return [one]
    return []


def transcribe_timed(src: Path, dur: float = 0.0, *, force: bool = False,
                     cache: bool = True):
    """视频 → [{text, start, end}]（秒，相对这段视频开头）。返回 (lines, cached)。"""
    src = Path(src)
    if not src.is_file():
        raise FileNotFoundError("找不到这段视频")
    if dur and dur > MAX_AUDIO_SEC:
        raise ValueError(f"这段 {int(dur)} 秒，超过 {MAX_AUDIO_SEC} 秒上限")

    cp = _cache_path(src)
    if cache and not force and cp.is_file():
        try:
            data = json.loads(cp.read_text(encoding="utf-8"))
            return list(data.get("lines") or []), True
        except Exception:
            pass                                    # 缓存坏了就重识别，不报错

    SUB_DIR.mkdir(parents=True, exist_ok=True)
    mp3 = SUB_DIR / f"_asr_{uuid.uuid4().hex[:8]}.mp3"
    try:
        _mp3_of(src, mp3)
        uri = "data:audio/mpeg;base64," + base64.b64encode(mp3.read_bytes()).decode()
        body = {
            "model": ASR_TIMED_MODEL,
            "input": {"messages": [{"role": "user", "content": [
                {"type": "audio", "audio": uri},
            ]}]},
            "parameters": {
                "format": "mp3",
                "sample_rate": 16000,
                # 必须开：不开的话整段只回一句，时间从第一句扯到最后一句
                "speaker_diarization_enabled": True,
            },
        }
        r = ds.post("/api/v1/services/aigc/multimodal-generation/generation",
                    body, timeout=180, extra={"X-DashScope-SSE": "disable"})
        if r.status_code != 200:
            raise RuntimeError(f"识别失败（HTTP {r.status_code}）：{r.text[:160]}")
        out = ((r.json() or {}).get("output") or {})
        out = out.get("output") or out             # 实测有一层 output.output 包着
    finally:
        mp3.unlink(missing_ok=True)

    lines: list[dict] = []
    for s in _sentences(out):
        b = float(s.get("begin_time") or 0) / 1000.0
        e = float(s.get("end_time") or 0) / 1000.0
        if e <= b:
            e = b + MIN_LINE_SEC
        lines += _split_long(str(s.get("text") or ""), b, e)

    # 夹到视频长度里：ASR 的结尾偶尔比片子晚一点点，烧上去会变成「最后一帧卡字」
    if dur:
        for ln in lines:
            ln["start"] = round(min(max(0.0, ln["start"]), max(0.0, dur - 0.3)), 2)
            ln["end"] = round(min(max(ln["start"] + MIN_LINE_SEC, ln["end"]), float(dur)), 2)
    if cache:
        try:
            cp.write_text(json.dumps({"src": str(src), "dur": dur, "lines": lines},
                                     ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            pass
    return lines, False
