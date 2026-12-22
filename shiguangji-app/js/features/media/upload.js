/* features/media/upload.js —— 照片 / 语音 / 视频的上传，全站只有这一份
   ------------------------------------------------------------
   改之前这里有**两套**音视频上传：详情页 `addEntryMedia` 和首页 `uploadHomeMedia`，
   各自抄了一遍「建 FormData → POST → 判 ok → 造块」。照片那边也有三处调用点，
   靠一个 `postPhoto` 硬撑着没有分叉。

   这次把「建表单 + 发请求 + 造块」收成一份。**不负责**：把块插到哪儿（首页插光标、
   详情页推数组、创作页排末尾）—— 那是各视图自己的事，写在调用点。

   依赖方向：features → core（api），不 import legacy。
   ------------------------------------------------------------ */

import { http } from '../../core/api.js';

/* 手机原图动辄 5MB+，且万相不接受带透明通道的 PNG：先在前端压成 JPEG。
   最长边 1600，白底铺一层（透明 PNG 压完不会变黑块），质量 0.88。 */
export function compressPhoto(file) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    const objUrl = URL.createObjectURL(file);
    img.onload = () => {
      const max = 1600;
      const scale = Math.min(1, max / Math.max(img.width, img.height));
      const w = Math.round(img.width * scale), h = Math.round(img.height * scale);
      const c = document.createElement('canvas');
      c.width = w; c.height = h;
      const ctx = c.getContext('2d');
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, 0, w, h);
      ctx.drawImage(img, 0, 0, w, h);
      URL.revokeObjectURL(objUrl);
      c.toBlob(b => b ? resolve(b) : reject(new Error('图片压缩失败')), 'image/jpeg', 0.88);
    };
    img.onerror = () => { URL.revokeObjectURL(objUrl); reject(new Error('这张图读不出来')); };
    img.src = objUrl;
  });
}

/* 上传一张照片 → {src, name}。首页、创作页、日记详情页三处共用这一个口子：
   压缩规则、字段名、失败文案只有一份，改起来不会漏。 */
export async function postPhoto(file, fallbackName) {
  const blob = await compressPhoto(file);
  const base = (file.name || 'photo').replace(/\.[^.]+$/, '');
  const fd = new FormData();
  fd.append('file', blob, base + '.jpg');
  const r = await http('/api/photo', { method: 'POST', body: fd }).then(x => x.json());
  if (!r.ok) throw new Error(r.detail || r.error || '上传失败');
  /* 剪贴板来的图没有真文件名（叫 image.png / blob），给个能认的名字 */
  const raw = (file.name || '').trim();
  const generic = !raw || /^blob/i.test(raw) || /^image\.(png|jpe?g|webp|gif)$/i.test(raw);
  return { src: r.url, name: generic ? (fallbackName || '照片.jpg') : raw };
}

/* 上传一段语音/视频 → 块字段 {type, src, dur, cover, name}（**不含 id**，由调用方补：
   两个入口的 id 前缀本来就不一样，硬统一会改掉已有块 id）。 */
export async function uploadMedia(file, kind, name) {
  const label = name || file.name || (kind === 'video' ? 'video.mp4' : 'audio.mp3');
  const fd = new FormData();
  fd.append('file', file, file.name || label);
  const r = await http(kind === 'video' ? '/api/upload/video' : '/api/upload/audio',
    { method: 'POST', body: fd }).then(x => x.json());
  if (!r.ok) throw new Error(r.detail || r.error || '上传失败');
  return {
    type: kind,
    src: r.url,
    dur: r.dur || 0,
    cover: r.cover || '',
    name: name || file.name || (kind === 'video' ? '视频' : '语音')
  };
}
