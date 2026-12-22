/* data/rich.js —— 富文本的清洗与转换
   ------------------------------------------------------------
   日记的每个文字块有两个字段：
     { type:'text', value:'纯文本', rich:'<b>洗过的 HTML</b>' }
   · value 永远是 rich 去标签后的样子 —— 字数、分镜、AI 提示词、作品快照全只读 value，
     所以老代码一行都不用改，也不会把 <b> 当成三个字。
   · rich 只在真带格式时才存；纯文字块没有 rich，老数据天然兼容。
   · 只允许一小撮标签和样式（白名单）：从 Word/网页粘一段进来，粘不进外链和怪样式。

   这里只做转换，不碰选区、不碰编辑器（那些在 legacy 的排版菜单里）。
   依赖方向：data → core（util 的 escHtml）。
   ------------------------------------------------------------ */

import { escHtml } from '../core/util.js';

const RICH_TAGS = { B: 1, STRONG: 1, I: 1, EM: 1, U: 1, S: 1, STRIKE: 1, DEL: 1, BR: 1, SPAN: 1 };
const RICH_BLOCKISH = {
  DIV: 1, P: 1, LI: 1, UL: 1, OL: 1, H1: 1, H2: 1, H3: 1, H4: 1, H5: 1, H6: 1,
  BLOCKQUOTE: 1, PRE: 1, SECTION: 1, ARTICLE: 1, TABLE: 1, TR: 1, TD: 1
};
const RICH_STYLE = ['font-family', 'font-size', 'color', 'background-color',
  'font-weight', 'font-style', 'text-decoration', 'text-decoration-line'];

/* 只留白名单里的样式声明；url() / expression() 这种能带外链的一律砍掉 */
export function richStyleOnly(str) {
  return String(str || '').split(';').map(s => s.trim()).filter(Boolean).filter(decl => {
    const at = decl.indexOf(':');
    if (at < 0) return false;
    const k = decl.slice(0, at).trim().toLowerCase();
    if (RICH_STYLE.indexOf(k) < 0) return false;
    return !/url\s*\(|expression|javascript:/i.test(decl);
  }).join('; ');
}

export function copyRichChildren(src, dst) {
  Array.from(src.childNodes).forEach(n => {
    if (n.nodeType === 3) { dst.appendChild(document.createTextNode(n.nodeValue)); return; }
    if (n.nodeType !== 1) return;                       /* 注释、脚本、文本碎片以外的全丢 */
    const tag = n.nodeName.toUpperCase();
    if (tag === 'BR') { dst.appendChild(document.createElement('br')); return; }
    /* 块级标签（回车、粘进来的段落）压成 <br>：块序列里一段就是一段，
       换行一律用 <br>，value 与 rich 的对应关系才唯一 */
    if (RICH_BLOCKISH[tag]) {
      dst.appendChild(document.createElement('br'));
      copyRichChildren(n, dst);
      dst.appendChild(document.createElement('br'));
      return;
    }
    if (!RICH_TAGS[tag]) { copyRichChildren(n, dst); return; }   /* 不认识的标签拆壳留内容 */
    const el = document.createElement(tag.toLowerCase());
    const keep = richStyleOnly(n.getAttribute('style'));
    if (keep) el.setAttribute('style', keep);
    copyRichChildren(n, el);
    if (!el.textContent && !el.querySelector('br')) return;     /* 空壳不留 */
    dst.appendChild(el);
  });
}

export function cleanRichHtml(html) {
  const box = document.createElement('div');
  box.innerHTML = String(html == null ? '' : html);
  const out = document.createElement('div');
  copyRichChildren(box, out);
  return out.innerHTML;
}

/* HTML → 纯文本：<br> 与块级标签的边界算换行，其余标签直接剥掉 */
export function htmlToText(html) {
  const box = document.createElement('div');
  box.innerHTML = String(html == null ? '' : html)
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(div|p|li|h[1-6]|blockquote|pre|tr)\s*>/gi, '\n');
  return String(box.textContent || '').replace(/\u00a0/g, ' ');
}

/* 统一的纯文本口径：去行尾空格、去空行尾，避免同一句话两种写法 */
export function normalizeText(html) {
  return htmlToText(html).replace(/[ \t]+\n/g, '\n').replace(/\s+$/, '');
}

export function hasRichMarkup(html) {
  return /<(b|strong|i|em|u|s|strike|del|span)\b/i.test(String(html || ''));
}

/* 一个文字块该怎么渲染：有 rich 用 rich（再洗一遍，防手改存储），否则按纯文本转义 */
export function richHtmlOf(b) {
  const rich = b && b.rich ? cleanRichHtml(b.rich) : '';
  if (rich && hasRichMarkup(rich)) return rich;
  return escHtml(String((b && b.value) || '')).replace(/\n/g, '<br>');
}

/* 写回一个文字块：value 与 rich 一起算，保证两者永远对得上 */
export function setBlockRich(b, html) {
  const clean = cleanRichHtml(html);
  b.value = normalizeText(clean);
  if (hasRichMarkup(clean)) b.rich = clean;
  else delete b.rich;
  return b;
}
