/* features/diary/render.js —— 把块序列画进可编辑区
   ------------------------------------------------------------
   这里只做「顺序与文本」：清空容器 → 按块序放文字 / 富文本 / 图片 / 音视频节点。
   节点的**长相与交互**（照片预览、拖动、胶囊播放、转字按钮）仍由调用方给 ——
   它们和首页编辑器的落点判定、预览浮层是一整套，单独搬走会把同一个交互切成两半。

   所以签名里要 `make`：
     make.photo(b) → 照片节点    make.av(b) → 音视频胶囊节点
   等 S7 把编辑器整体搬过来时，这两个实现会跟着一起过来，这里就不用再传了。

   依赖方向：features → data（rich）/ core。
   ------------------------------------------------------------ */

import { richHtmlOf } from '../../data/rich.js';
import { mdLabel, diaryWordCount } from '../../core/util.js';

/* 把 blocks 顺序画进 el。文字块分两种：带 rich 的走 HTML（已洗干净），否则纯文本转义。 */
export function renderBlocks(el, blocks, make) {
  if (!el) return;
  el.innerHTML = '';
  (blocks || []).forEach(b => {
    if (b.type === 'img') el.appendChild(make.photo(b));
    else if (b.type === 'audio' || b.type === 'video') el.appendChild(make.av(b));
    else if (b.rich) el.insertAdjacentHTML('beforeend', richHtmlOf(b));
    else el.appendChild(document.createTextNode(b.value));
  });
}

/* 正文上方那行小字：「12月1日 · 日记 · 128 字 · 3 张照片」 */
export function renderMeta(el, day, blocks) {
  if (!el) return;
  const list = Array.isArray(blocks) ? blocks : [];
  const text = list.filter(b => b.type === 'text').map(b => b.value).join('');
  const photos = list.filter(b => b.type === 'img').length;
  el.textContent = `${mdLabel(day)} · 日记 · ${diaryWordCount(text)} 字`
    + (photos ? ` · ${photos} 张照片` : ' · 还没有照片');
}
