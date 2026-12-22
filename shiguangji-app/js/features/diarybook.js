/* features/diarybook.js —— 日记本：按日期列卡片 + 搜索 + 批量删除
   ------------------------------------------------------------
   一屏把「写过的日子」摊开：每张卡显示日期、心情、正文开头、字数、照片数。
   搜索是纯前端的（数据全在内存里），能搜正文 / 照片名 / 心情 / 日期 /
   音视频名与转录文字 —— 上千篇再考虑 SQLite FTS5，现在不做。

   状态（搜索词 `q`、是否在选择模式、勾了哪几篇）都由 createBook 自己持有 ——
   它们是这个页面的私事，别的页面不该碰。

   依赖方向：features → data + core。打开详情页 / 切换视图通过 deps 回调，
   不 import legacy（否则两个 features 会互相绕成环）。
   ------------------------------------------------------------ */

import { S } from '../core/store.js';
import {
  TODAY_KEY, keyToDate, pad2, mdLabelY, escHtml, diaryWordCount
} from '../core/util.js';
import { textOf, readBlocks, persistLocal, hasEntry } from '../data/diary.js';

/* 转义后再高亮：不能先拼 <mark> 再转义，命中词里带 < & 就花了 */
function markHits(raw, q) {
  raw = String(raw || '');
  if (!q) return escHtml(raw);
  const lower = raw.toLowerCase(), needle = q.toLowerCase();
  if (lower.indexOf(needle) < 0) return escHtml(raw);
  let out = '', i = 0;
  while (i < raw.length) {
    const p = lower.indexOf(needle, i);
    if (p < 0) { out += escHtml(raw.slice(i)); break; }
    out += escHtml(raw.slice(i, p)) + '<mark>' + escHtml(raw.slice(p, p + needle.length)) + '</mark>';
    i = p + needle.length;
  }
  return out;
}

/* 命中处前后各留一段：不整段铺出来，结果卡会高得吓人 */
function snippetOf(text, q) {
  text = String(text || '').replace(/\s+/g, ' ').trim();
  const p = text.toLowerCase().indexOf(q.toLowerCase());
  if (p < 0) return text.slice(0, 60);
  const from = Math.max(0, p - 22), to = Math.min(text.length, p + q.length + 30);
  return (from > 0 ? '…' : '') + text.slice(from, to) + (to < text.length ? '…' : '');
}

/* 块上没存名字的（旧数据照片只有 src）从路径里抠文件名兜底 */
function fileNameOf(src) {
  return String(src || '').split('?')[0].split('/').pop();
}

/* 日期词匹配：2026-11-30 / 2026-11 / 2026年 / 11月30日 / 11-30 / 11.30 / 11月 都认。
   返回命中的展示文案（如「11月30日」），不匹配返回 ''（q 不是日期词就不走日期这条线）。 */
function dateQueryMatch(q, key) {
  const s = q.trim();
  if (!s) return '';
  const d = keyToDate(key);
  if (!d) return '';
  const y = d.getFullYear(), m = d.getMonth() + 1, dd = d.getDate();
  let mm;
  if ((mm = s.match(/^(\d{4})[年\-/.](\d{1,2})?(?:[月\-/.](\d{1,2})日?)?$/))) {
    if (+mm[1] !== y) return '';
    if (mm[2] && +mm[2] !== m) return '';
    if (mm[3] && +mm[3] !== dd) return '';
    return (mm[2] ? `${+mm[2]}月` : `${mm[1]}年`) + (mm[3] ? `${+mm[3]}日` : '');
  }
  if ((mm = s.match(/^(\d{1,2})月(\d{1,2})日?$/)) || (mm = s.match(/^(\d{1,2})[-/.](\d{1,2})$/))) {
    if (+mm[1] !== m || (mm[2] && +mm[2] !== dd)) return '';
    return `${+mm[1]}月${mm[2] ? +mm[2] + '日' : ''}`;
  }
  if ((mm = s.match(/^(\d{1,2})月$/))) {
    if (+mm[1] !== m) return '';
    return `${+mm[1]}月`;
  }
  if (/^\d{4}$/.test(s) && +s === y) return `${s}年`;
  return '';
}

/**
 * @param {object} deps
 *   entryKeys   () => string[]        有日记的日子（倒序）
 *   faceSvg     mood => svg           心情表情
 *   openEntry   (key) => void         打开详情页
 *   switchView  (v) => void           切视图（回首页 / 去日记本）
 *   openDay     (key) => void         「写一篇」：送到今天并聚焦正文
 *   selectKey   (key) => void         回首页并选中某天
 *   confirm     (o) => void           确认框
 *   toast       (msg) => void         轻提示
 *   syncRemove  (key) => void         告诉后端删掉这篇
 *   onRemoved   () => void            删完之后刷新首页那几块
 */
export function createBook(deps) {
  const {
    entryKeys, faceSvg, openEntry, switchView, openDay, selectKey,
    confirm, toast, syncRemove, onRemoved
  } = deps;

  let q = '';                       /* 搜索词 */
  let picking = false;              /* 批量选择模式 */
  const picked = new Set();         /* 勾了哪几篇 */

  const diaryKeys = () => entryKeys();

  function paintPick() {
    const n = picked.size;
    const txt = document.getElementById('pickCountText');
    if (txt) txt.innerHTML = `已选 <b>${n}</b> 篇`;
    const del = document.getElementById('pickDelete');
    if (del) {
      del.disabled = n === 0;
      del.textContent = n ? `删除这 ${n} 篇` : '删除选中';
    }
  }

  function renderDiaryBook() {
    const grid = document.getElementById('diaryGrid');
    const keys = diaryKeys();
    document.getElementById('diaryCount').textContent = keys.length;

    /* 搜索态：批量选择先退出（结果卡不可勾选，留着勾选状态只会让人困惑） */
    const query = q.trim();
    if (query) { picking = false; picked.clear(); }

    /* 勾选集合里可能留着已经被删掉的日子，先清掉再算按钮状态 */
    [...picked].forEach(k => { if (keys.indexOf(k) < 0) picked.delete(k); });

    const toggle = document.getElementById('pickToggle');
    toggle.classList.toggle('on', picking);
    toggle.textContent = picking ? '完成' : '选择';
    /* 注意 id 不能叫 pickBar：日历那块「本月已拾起」的进度条已经用了这个 id，
       getElementById 只会返回先出现的那个，批量条会永远藏着（本次踩过） */
    document.getElementById('pickBarBox').classList.toggle('hidden', !picking);
    paintPick();

    grid.innerHTML = '';
    if (query) { paintDiarySearch(grid, query); return; }
    keys.forEach(k => {
      const d = keyToDate(k);
      const txt = textOf(k).trim();
      const mood = S.moods[k];
      const imgs = (S.blocks[k] || []).filter(b => b.type === 'img').length;
      const on = picked.has(k);
      const card = document.createElement('div');
      card.className = 'd-card' + (on ? ' selected' : '');
      card.innerHTML = `
        <div class="d-head">
          ${picking ? `<span class="d-pick">✓</span>` : ''}
          <span class="d-day">${pad2(d.getMonth() + 1)}.${pad2(d.getDate())}</span>
          ${mood
            ? `<span class="d-mood"><span class="mf"><svg viewBox="0 0 52 44">${faceSvg(mood)}</svg></span>${mood}</span>`
            : `<span class="d-mood" style="border-style:dashed;color:#7E7668">未标心情</span>`}
        </div>
        <p class="d-excerpt">${escHtml(txt || `（${imgs} 张照片，没有配字）`)}</p>
        <div class="d-foot">
          <span>${d.getFullYear()} 年 · ${diaryWordCount(txt)} 字</span>
          ${imgs ? `<span>${imgs} 张照片</span>` : ''}
          <span class="d-go">${picking ? '勾上' : '看全文 ›'}</span>
        </div>`;
      card.onclick = () => {
        if (picking) {
          if (picked.has(k)) picked.delete(k); else picked.add(k);
          renderDiaryBook();
          return;
        }
        openEntry(k);
      };
      grid.appendChild(card);
    });

    /* 选择模式下不摆「去挑一天」那张卡：正在挑要删的，别塞一个会跳走的按钮 */
    if (!picking) {
      const add = document.createElement('div');
      add.className = 'd-card empty';
      add.innerHTML = '<b>+</b>还有没记的日子？<br>点我回日历挑一天';
      add.onclick = () => { switchView('home'); };
      grid.appendChild(add);
    }
  }

  /* 一天的命中清单：日期 / 心情 / 正文 / 照片名 / 录音视频名 / 转录文字。
     注意用 readBlocks()：它会把旧数据 S.photos 合进来，老照片也能按文件名搜到。 */
  function searchDiaryBook(query) {
    const nq = query.trim().toLowerCase();
    if (!nq) return [];
    const results = [];
    diaryKeys().forEach(k => {
      const hits = [];
      const dateHit = dateQueryMatch(query, k);
      if (dateHit) hits.push({ label: '日期', text: mdLabelY(k) || k });
      const mood = S.moods[k];
      if (mood && mood.toLowerCase().indexOf(nq) >= 0) hits.push({ label: '心情', text: mood });
      const txt = textOf(k);
      if (txt && txt.toLowerCase().indexOf(nq) >= 0) hits.push({ label: '正文', text: snippetOf(txt, nq) });
      readBlocks(k).forEach(b => {
        if (b.type === 'img') {
          const nm = b.name || fileNameOf(b.src);
          if (nm && nm.toLowerCase().indexOf(nq) >= 0) hits.push({ label: '照片', text: nm });
        } else if (b.type === 'audio' || b.type === 'video') {
          const nm = b.name || fileNameOf(b.src);
          if (nm && nm.toLowerCase().indexOf(nq) >= 0)
            hits.push({ label: b.type === 'audio' ? '录音' : '视频', text: nm });
          if (b.text && b.text.toLowerCase().indexOf(nq) >= 0)
            hits.push({ label: '转录', text: snippetOf(b.text, nq) });
        }
      });
      /* 一天最多露 4 条命中，多的用计数收口，卡片不无限长 */
      if (hits.length) results.push({ key: k, hits: hits.slice(0, 4), more: Math.max(0, hits.length - 4) });
    });
    return results;
  }

  function paintDiarySearch(grid, query) {
    const hint = document.getElementById('bookSearchHint');
    const results = searchDiaryBook(query);
    if (hint) hint.textContent = results.length ? `找到 ${results.length} 篇` : '';
    if (!results.length) {
      const empty = document.createElement('div');
      empty.className = 'search-empty';
      empty.innerHTML = `没有找到含「${escHtml(query)}」的日记<br>`
        + `<span class="se-sub">换个词试试，日期可以搜「11月25日」「2026-11」这样写</span>`;
      grid.appendChild(empty);
      return;
    }
    results.forEach(r => {
      const d = keyToDate(r.key);
      const mood = S.moods[r.key];
      const card = document.createElement('div');
      card.className = 'd-card search-hit';
      card.innerHTML = `
        <div class="d-head">
          <span class="d-day">${pad2(d.getMonth() + 1)}.${pad2(d.getDate())}</span>
          ${mood ? `<span class="d-mood">${escHtml(mood)}</span>` : ''}
        </div>
        ${r.hits.map(h =>
          `<p class="s-hit"><span class="s-tag">${h.label}</span>${markHits(h.text, query)}</p>`).join('')}
        ${r.more ? `<p class="s-hit s-more">还有 ${r.more} 处命中…</p>` : ''}
        <div class="d-foot"><span>${d.getFullYear()} 年</span><span class="d-go">看全文 ›</span></div>`;
      card.onclick = () => openEntry(r.key);   /* 深链由 switchView 的 hash 同步带上 */
      grid.appendChild(card);
    });
  }

  /* 删一篇（E-1 的单篇删除也走这里）：块序列、纯文本视图、心情三处一起清，
     再告诉后端删掉那行 —— 少清一处就会留下「看不见但还在」的残影。 */
  function removeEntry(key) {
    delete S.blocks[key];
    delete S.diaries[key];
    delete S.moods[key];
    S.saved.delete(key);              /* 从「已保存名单」里划掉，才算真的没有这篇 */
    persistLocal();
    if (syncRemove) syncRemove(key);
    if (S.selKey === key) S.selKey = TODAY_KEY;      /* 删的正好是选中的那天：回到今天 */
  }

  /* ---------- 事件接线（原来散在 legacy 顶层，跟着这块一起搬） ---------- */
  function bootEvents() {
    const newEntry = document.getElementById('newEntry');
    if (newEntry) newEntry.onclick = () => {
      picking = false;
      picked.clear();
      if (hasEntry(TODAY_KEY)) {
        switchView('home');
        selectKey(TODAY_KEY);
        toast('今天已经有一篇了 · 想记别的日子，点左边日历挑一天');
        return;
      }
      openDay(TODAY_KEY);
    };

    const toggle = document.getElementById('pickToggle');
    if (toggle) toggle.onclick = () => {
      picking = !picking;
      if (!picking) picked.clear();
      renderDiaryBook();
    };
    const cancel = document.getElementById('pickCancel');
    if (cancel) cancel.onclick = () => {
      picking = false;
      picked.clear();
      renderDiaryBook();
    };
    const all = document.getElementById('pickAll');
    if (all) all.onclick = () => {
      const keys = diaryKeys();
      /* 已经全选了再点就是「全不选」——一个按钮两种用处，不用记两个按钮 */
      if (picked.size === keys.length) picked.clear();
      else keys.forEach(k => picked.add(k));
      renderDiaryBook();
    };
    const del = document.getElementById('pickDelete');
    if (del) del.onclick = () => {
      const list = [...picked].sort();
      if (!list.length) return;
      confirm({
        title: `删掉这 ${list.length} 篇？`,
        text: `${list.map(k => mdLabelY(k)).join('、')}。删掉之后日记和心情一起没，没有撤销；`
          + `用这几天做过的作品不受影响（作品里的素材是出片那一刻的快照）。`,
        ok: '删除',
        danger: true,
        onOk: () => {
          list.forEach(k => removeEntry(k));
          picked.clear();
          picking = false;
          renderDiaryBook();
          if (onRemoved) onRemoved();
          toast(`已删除 ${list.length} 篇`);
        }
      });
    };
  }

  /* 搜索框：输入即筛、Esc 清空、⌘/Ctrl+K 直达。
     `switchView` 由 deps 给：快捷键不在日记本时要先切过去。 */
  function bootSearch() {
    const el = document.getElementById('bookSearch');
    const clear = document.getElementById('bookSearchClear');
    if (!el) return;
    el.addEventListener('input', () => {
      q = el.value;
      if (clear) clear.classList.toggle('hidden', !q.trim());
      renderDiaryBook();
    });
    el.addEventListener('keydown', e => {
      if (e.key === 'Escape') {
        e.preventDefault();
        el.value = '';
        q = '';
        if (clear) clear.classList.add('hidden');
        const hint = document.getElementById('bookSearchHint');
        if (hint) hint.textContent = '';
        renderDiaryBook();
      }
    });
    if (clear) clear.onclick = () => {
      el.value = '';
      q = '';
      clear.classList.add('hidden');
      const hint = document.getElementById('bookSearchHint');
      if (hint) hint.textContent = '';
      renderDiaryBook();
      el.focus();
    };
    /* Ctrl/⌘ + K：不在日记本就先切过去，再聚焦搜索框 */
    document.addEventListener('keydown', e => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.key === 'k' || e.key === 'K')) {
        e.preventDefault();
        switchView('diary');
        el.focus();
        el.select();
      }
    });
  }

  bootEvents();
  bootSearch();

  return { renderDiaryBook, removeEntry, diaryKeys, paintPick, searchDiaryBook };
}
