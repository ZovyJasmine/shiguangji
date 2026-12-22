# -*- coding: utf-8 -*-
"""
图片与媒体路径（模型输入的最后一公里）
======================================
两件事，都是「把前端给的东西变成后端能干活的形态」：

  · `image_to_data_url()`：`/media/xxx.jpg` / 公网 URL / `data:image/...` 三种输入
    统一成万相能吃的形式。走 base64 这条路，我们才不必给本地照片搭图床。
  · `local_media()`：只认 `/media/` 下的本地文件。这个校验不是洁癖 ——
    路径会交给 ffmpeg，不拦住 `../` 就等于开了个读任意文件的口子。

**为什么单独成模块**：sheets（定妆图/首帧）和 segments（图生视频）都要这两样，
以前都在 server.py 里，谁想用谁 import server，绕成环。

    from app.infra.images import image_to_data_url, local_media
"""
import base64
from pathlib import Path

from fastapi import HTTPException

from app.config import MEDIA_DIR

IMG_MIME = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".bmp": "image/bmp",
}
MAX_IMG_BYTES = 20 * 1024 * 1024      # 万相 2.5/2.6 单图上限 20MB


def normalize_image(data: bytes, suffix: str = ".jpg"):
    """把照片压成万相能吃的 JPEG：去透明通道、长边限 2000px、压到 20MB 内。

    装了 Pillow 就真实转码；没装则原样返回（由前端保证是 JPEG）。
    """
    try:
        from PIL import Image
    except ImportError:
        return data, IMG_MIME.get(suffix.lower(), "image/jpeg")
    try:
        import io

        img = Image.open(io.BytesIO(data))
        img = img.convert("RGB")                 # 万相不支持带透明通道的 PNG
        if max(img.size) > 2000:
            img.thumbnail((2000, 2000), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=88)
        return buf.getvalue(), "image/jpeg"
    except Exception:
        return data, IMG_MIME.get(suffix.lower(), "image/jpeg")


def image_to_data_url(image: str) -> str:
    """把前端给的「/media/uploads/x.jpg」「公网 URL」统一成 img_url 可用的形式。

    万相的 img_url 三种输入：公网 URL / file:// / data:image/...;base64,。
    base64 这条路让我们不必给本地照片搭图床。
    """
    s = (image or "").strip()
    if not s:
        raise HTTPException(400, "缺少图片：请先上传照片或传 /media/... 地址")
    if s.startswith("data:image/"):
        if len(s) > MAX_IMG_BYTES * 4 // 3 + 4096:
            raise HTTPException(413, "图片太大（超过 20MB），请压缩后再传")
        return s
    if s.startswith(("http://", "https://")):
        return s
    if s.startswith("/media/"):
        local = (MEDIA_DIR / s[len("/media/"):]).resolve()
        if not str(local).startswith(str(MEDIA_DIR.resolve())) or not local.is_file():
            raise HTTPException(404, "图片不存在，请重新上传")
        data, mime = normalize_image(local.read_bytes(), local.suffix)
        if len(data) > MAX_IMG_BYTES:
            raise HTTPException(413, "图片超过 20MB，请压缩后再传")
        return f"data:{mime};base64," + base64.b64encode(data).decode()
    raise HTTPException(400, "图片参数不支持：只接受 /media/... 地址、公网 URL 或 data:image base64")


def local_media(p: str) -> Path:
    """只认 /media/ 下的本地文件。

    这个接口会把路径交给 ffmpeg，如果不拦住 "../"，就等于给人一个读任意文件的口子。
    """
    s = (p or "").strip()
    if not s.startswith("/media/"):
        raise HTTPException(400, f"片段地址必须形如 /media/xxx.mp4：{s[:60]}")
    local = (MEDIA_DIR / s[len("/media/"):]).resolve()
    if not str(local).startswith(str(MEDIA_DIR.resolve())) or not local.is_file():
        raise HTTPException(404, "片段文件不存在")
    return local
