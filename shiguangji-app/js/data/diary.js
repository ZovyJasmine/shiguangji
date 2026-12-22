/* data/diary.js —— 日记块模型：判定、读写、序列化
   ------------------------------------------------------------
   一篇日记是一串块：{type:'text'|'img'|'audio'|'video'}。

   上层两块：
     · 纯规则（blockHasContent / blocksPlainText / blocksSig）—— 给数组就能算
     · 读写与序列化（readBlocks / editBlocks / serializeDiary / persistLocal）——
       直接操作 store 里的 S.blocks / S.diaries / S.photos / S.saved
   「保存 + 推服务端」的编排仍在 legacy（saveBlocks / saveDiaryNow），
   因为它们要触发 UI 状态与网络；这里只管数据本身。

   依赖方向：data → core（store/util）+ data/rich。不许反向。
   ------------------------------------------------------------ */

import { S } from '../core/store.js';
import { cleanRichHtml, normalizeText, hasRichMarkup } from './rich.js';

/** 这个块算不算「有内容」。文字看有没有字，图/音/视频看有没有地址。 */
export function blockHasContent(b) {
  if (!b) return false;
  if (b.type === 'text') return !!String(b.value || '').trim();
  return !!b.src;                       /* img / audio / video：有地址就有内容 */
}

/** 块数组里有没有任何一个有内容的块 */
export function blocksHasContent(blocks) {
  return Array.isArray(blocks) && blocks.some(blockHasContent);
}

/** 把文字块按顺序拼成纯文本（图片/音视频不参与） */
export function blocksPlainText(blocks) {
  return (Array.isArray(blocks) ? blocks : [])
    .filter(b => b.type === 'text')
    .map(b => b.value)
    .join('\n');
}

/**
 * 块序列的指纹（FNV-1a 32 位 → base36）。
 * 用来判断「分镜是不是过期了」：内容一变指纹就变，分镜要重排。
 * ⚠️ 算法与格式不能改 —— 已有的 boardKey 里存着旧指纹。
 */
export function blocksSig(blocks) {
  const s = (Array.isArray(blocks) ? blocks : [])
    .map(b => {
      if (b.type === 'img') return 'i' + (b.src || '') + (b.name || '');
      if (b.type === 'audio' || b.type === 'video')
        return b.type[0] + (b.src || '') + (b.name || '') + (b.dur || '');
      return 't' + (b.value || '').trim();
    })
    .join('¦');
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0).toString(36);
}

/* ============================================================
   读写
   ============================================================ */

/* 取当天块序列（只读）：新结构优先，没有就由「旧纯文本 + 独立照片数组」临时派生。
   这里**绝不往 S.blocks 里写**——以前会 `S.blocks[day] = out`，于是任何一次
   「看一眼」（点作品播放页、算素材、渲染日历）都会在存储里给那天留下一笔，
   等某个保存动作路过，就凭空多出一篇空日记（V2-38）。 */
export function readBlocks(day) {
  if (Array.isArray(S.blocks[day])) return S.blocks[day];
  const out = [];
  const t = (S.diaries[day] || '').trim();
  if (t) out.push({ type: 'text', value: t });
  (S.photos[day] || []).forEach((src, i) => out.push({ type: 'img', id: 'p' + i + '_' + day, src }));
  return out;
}

/* 要改内容时才拿这份：保证拿到的是能 push / 能赋值的真数组 */
export function editBlocks(day) {
  if (!Array.isArray(S.blocks[day])) S.blocks[day] = readBlocks(day).slice();
  return S.blocks[day];
}

/* 老名字，语义等同 readBlocks（只读） */
export function blocksOf(day) { return readBlocks(day); }

export function plainTextOf(day) {
  return blocksPlainText(readBlocks(day));
}

/* 这一天的文字：优先块序列，没块就退回纯文本视图。
   启动瞬间 S.blocks 已就绪但 S.diaries 还没推导出来（那是 renderDiary 干的活），
   只读其中一个就会把「有记录」的日子当成空的 —— 日历绿点、最近列表都会漏。 */
export function textOf(day) {
  const t = plainTextOf(day).trim();
  return t || (S.diaries[day] || '');
}

/* 这一天有没有内容（字 / 图 / 录音 / 视频）。注意：有内容 ≠ 有日记，还要保存过 */
export function dayHasContent(day) {
  return !!textOf(day).trim() || blocksHasContent(readBlocks(day));
}

/* 这天算不算「一篇日记」：保存过，且字 / 图 / 心情至少有一个 */
export function hasEntry(day) {
  return S.saved.has(day) && (dayHasContent(day) || !!S.moods[day]);
}

/* 没文字、没照片、也没心情的日子不该占一行 —— 否则服务端会攒出一堆空记录。
   （以前 blocksOf() 会给「看过的日子」写一个空数组，现在它只读了，这里仍然要扫。） */
export function pruneEmptyDays() {
  Object.keys(S.blocks).forEach(k => {
    const bs = S.blocks[k] || [];
    const keep = bs.some(blockHasContent);
    if (!keep && !S.moods[k]) delete S.blocks[k];
  });
}

/* 写本地缓存：内容（可能只是草稿）+ 已保存名单 + 心情。
   注意这里**不推后端**，也不改 S.saved —— 它只负责「刷新不丢」。 */
export function persistLocal() {
  pruneEmptyDays();
  try {
    localStorage.setItem('sgj_blocks', JSON.stringify(S.blocks));
    localStorage.setItem('sgj_diaries', JSON.stringify(S.diaries));
    localStorage.setItem('sgj_moods', JSON.stringify(S.moods));
    localStorage.setItem('sgj_saved', JSON.stringify([...S.saved]));
  } catch (e) { /* 隐私模式/配额满：内存态仍然可用 */ }
}

/* ============================================================
   序列化：可编辑区（DOM）→ 块序列
   ------------------------------------------------------------
   图片落在哪两个字符之间，就在那里切出一个文字块。
   文字段按 HTML 读（粗细/字号/字体要留住），再用 cleanRichHtml 洗一遍，
   value 由同一份 HTML 推出来 —— 所以「有格式」不会影响字数和分镜。

   注意：这里必须 cloneNode。若把真节点搬进临时容器，编辑器里的内容就被摘走了。
   ============================================================ */
export function serializeDiary(el = document.getElementById('diaryText')) {
  const out = [];
  if (!el) return out;
  let seg = [];
  const flush = () => {
    if (!seg.length) return;
    const holder = document.createElement('div');
    seg.forEach(n => holder.appendChild(n));
    seg = [];
    const html = cleanRichHtml(holder.innerHTML);
    const plain = normalizeText(html);
    if (!plain.trim()) return;
    const b = { type: 'text', value: plain };
    if (hasRichMarkup(html)) b.rich = html;
    out.push(b);
  };
  const isChip = n => n.nodeType === 1 && n.classList
    && (n.classList.contains('ph-wrap') || n.classList.contains('av-wrap'));
  const walk = parent => {
    Array.from(parent.childNodes).forEach(c => {
      if (isChip(c)) {
        flush();
        if (c.classList.contains('av-wrap')) {
          /* 音频/视频块：位置就是它落在正文的位置（用户拍板） */
          out.push({
            type: c.dataset.avtype || 'audio', id: c.dataset.avId || undefined,
            src: c.dataset.src, dur: parseFloat(c.dataset.dur) || 0,
            cover: c.dataset.cover || '', name: c.dataset.name || ''
          });
        } else {
          out.push({ type: 'img', id: c.dataset.imgId, src: c.dataset.src, name: c.dataset.name || '' });
        }
        return;
      }
      /* 照片/音视频被格式包住了（全选之后点加粗就会这样）：往里走一步摘出来。
         外层那层格式不要了 —— 一个媒体块本来就把这一段切成两块，
         留着半截 <b> 会把文件名当文字存进去（V2-41） */
      if (c.nodeType === 1 && c.querySelector && c.querySelector('.ph-wrap, .av-wrap')) { walk(c); return; }
      seg.push(c.cloneNode(true));
    });
  };
  walk(el);
  flush();
  return out;
}
