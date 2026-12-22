/* features/calendar.js —— 左栏日历 + 「最近」+ 去年今天 + 顶部日期条
   ------------------------------------------------------------
   这一整块是「按日期看日记」的入口。五样东西必须同时对齐，否则会出现
   「顶部写着 11 月 5 日、正文却是 12 月」这种错位：

     顶部日期条（renderTopDate）· 月历格子（renderDays）· 本月进度（renderMonthProgress）
     最近几条（renderRecents）· 去年今天（renderLastYear）

   所以换天只有一个入口 `selectKey(k)`：改 S.selKey / S.calYM，然后把这五样一起重画。
   正文（首页日记区）不属于这里 —— 通过 `onSelect` 回调交给调用方（那是编辑器的事）。

   依赖方向：features → data（hasEntry/textOf）+ core（store/util/dom）。不 import legacy。
   ------------------------------------------------------------ */

import { S } from '../core/store.js';
import { TODAY, TODAY_KEY, dateKey, isDateKey, pad2, keyToDate, monthDays, mdLabel, mdLabelY, escHtml } from '../core/util.js';
import { hasEntry, dayHasContent, textOf } from '../data/diary.js';

const MONTH_CN = ['一月', '二月', '三月', '四月', '五月', '六月',
  '七月', '八月', '九月', '十月', '十一月', '十二月'];

/**
 * @param {object} deps
 *   daysEl       月历容器（#days）
 *   weekCn       ['周日','周一',…]
 *   moodColors   心情 → 颜色
 *   faceSvg      mood → 手绘表情 SVG（空心情也有默认脸）
 *   openMood     打开心情面板（双击格子）
 *   toast        轻提示
 *   onSelect     选中某天之后要做的事（调用方去重画正文）
 */
export function createCalendar(deps) {
  const { daysEl, weekCn: WEEK_CN, moodColors: MOOD_COLORS, faceSvg, openMood, toast, onSelect } = deps;

  function renderCalHead() {
    const t = document.getElementById('calTitle');
    if (t) t.textContent = `${MONTH_CN[S.calYM.m]} ${S.calYM.y}`;
    /* 未来没有日记可写，就不给看下个月 —— 按钮直接变灰，比点了没反应清楚 */
    const atNow = S.calYM.y === TODAY.getFullYear() && S.calYM.m === TODAY.getMonth();
    const next = document.getElementById('calNext');
    if (next) {
      next.disabled = atNow;
      next.title = atNow ? '已经是最新的一个月' : '看下一个月';
    }
    const prev = document.getElementById('calPrev');
    if (prev) prev.title = '看上一个月';
  }

  /* 本月写完几天：按当前显示的月份算，不是按今天所在月 */
  function monthPicked(y, m) {
    let n = 0;
    for (let i = 1; i <= monthDays(y, m); i++) {
      if (hasEntry(`${y}-${pad2(m + 1)}-${pad2(i)}`)) n++;
    }
    return n;
  }

  function renderMonthProgress() {
    const total = monthDays(S.calYM.y, S.calYM.m);
    const n = monthPicked(S.calYM.y, S.calYM.m);
    const pc = document.getElementById('pickCount'), pb = document.getElementById('pickBar');
    if (pc) pc.textContent = `${n} / ${total} 天`;
    if (pb) pb.style.width = Math.max(4, Math.min(100, n / total * 100)) + '%';
  }

  function renderDays() {
    daysEl.innerHTML = '';
    const total = monthDays(S.calYM.y, S.calYM.m);
    /* 1 号不一定是周日：前面补空格子，否则整月的星期都错位 */
    const lead = new Date(S.calYM.y, S.calYM.m, 1).getDay();
    for (let i = 0; i < lead; i++) {
      const pad = document.createElement('div');
      pad.className = 'day blank';
      daysEl.appendChild(pad);
    }
    for (let i = 1; i <= total; i++) {
      const date = new Date(S.calYM.y, S.calYM.m, i);
      const key = dateKey(date);
      const mood = S.moods[key];
      const locked = date > TODAY;
      const wrote = hasEntry(key);
      const d = document.createElement('div');
      d.className = 'day'
        + (key === S.selKey ? ' selected' : '')
        + (mood ? ' has-mood' : '')
        + (locked ? ' locked' : '')
        + (key === TODAY_KEY ? ' today' : '')
        + (wrote ? ' wrote' : '');
      d.dataset.key = key;
      d.innerHTML = mood
        ? `<span class="bub"><span class="face"><svg viewBox="0 0 52 44">${faceSvg(mood)}</svg></span></span><span class="num">${i}</span>`
        : `<span class="bub"><span class="num inbub">${i}</span></span>`;
      if (mood) {
        const bub = d.querySelector('.bub');
        if (bub) bub.style.background = MOOD_COLORS[mood] || '#FF7A59';
      }
      d.title = locked ? `${mdLabel(key)} · 还没到，先过好今天`
        : mood ? `${mdLabel(key)} · ${mood}（双击改心情）` : `${mdLabel(key)} · 双击标记心情`;
      if (locked) {
        d.onclick = () => warnFuture(date);
      } else {
        d.onclick = () => selectKey(key);
        /* 双击标心情：先把这天选中，面板里改的就是它 —— 免得标完一刷新，脸上的表情挂到了别的日子 */
        d.ondblclick = () => { selectKey(key); openMood(key); };
      }
      daysEl.appendChild(d);
    }
    renderCalHead();
    renderMonthProgress();
  }

  function warnFuture(date) {
    const warn = document.getElementById('pickWarn');
    if (!warn) return;
    warn.textContent = `${date.getMonth() + 1} 月 ${date.getDate()} 日还没到 —— 日子要一天一天过，先写今天的吧`;
    warn.classList.add('show');
    setTimeout(() => warn.classList.remove('show'), 2600);
  }

  /* 选中某一天。日期一变，日历月份、顶部日期、正文、进度、最近、去年今天全跟着走。
     只有一个入口，就不会出现「顶部写着 11 月 5 日、正文却是 12 月」这种错位。 */
  function selectKey(k) {
    const d = keyToDate(k);
    if (!d) return;
    if (d > TODAY) { warnFuture(d); return; }
    const prev = S.selKey;
    S.selKey = k;
    S.calYM = { y: d.getFullYear(), m: d.getMonth() };
    renderTopDate();
    renderDays();
    renderRecents();
    if (onSelect) onSelect();          /* 正文由调用方重画（编辑器在 legacy） */
    renderLastYear();
    /* 离开刚写的那天时提醒一句：内容没丢（点回去还在），但还没进日记本 */
    if (prev && prev !== k && !S.saved.has(prev) && (dayHasContent(prev) || S.moods[prev])) {
      toast(`${mdLabel(prev)} 那篇还没保存 · 点回去还能接着写`);
    }
  }

  /* 顶部那一条：日期 + 星期。只有真·今天才挂红标签 */
  function renderTopDate() {
    const d = keyToDate(S.selKey) || TODAY;
    const main = document.getElementById('dateMain');
    /* 跨年时必须带上年份：翻「去年今天」的时候只写 11月5日 会看不出去的是哪一年 */
    if (main) {
      main.textContent = (d.getFullYear() !== TODAY.getFullYear() ? `${d.getFullYear()}年` : '')
        + `${d.getMonth() + 1}月${d.getDate()}日`;
    }
    const isToday = S.selKey === TODAY_KEY;
    const tag = document.getElementById('todayTag');
    if (tag) {
      tag.textContent = isToday ? `${WEEK_CN[d.getDay()]} · 今天` : WEEK_CN[d.getDay()];
      tag.classList.toggle('off', !isToday);
    }
    const back = document.getElementById('todayBack');
    if (back) back.classList.toggle('hidden', isToday);
  }

  function renderLastYear() {
    const d = keyToDate(S.selKey) || TODAY;
    const last = new Date(d.getFullYear() - 1, d.getMonth(), d.getDate());
    const k = dateKey(last);
    const has = hasEntry(k);
    const lab = document.getElementById('lastYearDate');
    if (lab) lab.textContent = `${last.getFullYear()}.${pad2(last.getMonth() + 1)}.${pad2(last.getDate())}`;
    const box = document.getElementById('lastYear');
    if (box) {
      box.classList.toggle('empty', !has);
      box.onclick = has ? () => selectKey(k) : null;
    }
    const go = document.getElementById('lastYearGo');
    if (go) go.textContent = has ? '›' : '那天没写';
  }

  /* 有日记的日子。键要三处合并：正文在 S.blocks、只有心情的那天在 S.moods、
     还有「保存名单」本身（万一内容被清空，名单里那篇也不该凭空冒出来，
     所以仍然要过 hasEntry）。只遍历 S.blocks 会漏掉「只标了心情」的日子。 */
  function entryKeys() {
    const set = new Set([...Object.keys(S.blocks), ...Object.keys(S.moods), ...S.saved]);
    return [...set]
      .filter(isDateKey)
      .filter(hasEntry)
      .sort((a, b) => (a < b ? 1 : a > b ? -1 : 0));    /* ISO 日期串直接比大小就是倒序 */
  }

  /* 「最近」＝ 真的写过的日子，不再有示例条目 */
  function recentKeys(limit) {
    return entryKeys().slice(0, limit);
  }

  function renderRecents() {
    const list = document.getElementById('recentList');
    if (!list) return;
    list.innerHTML = '';
    const keys = recentKeys(4);
    if (!keys.length) {
      list.innerHTML = '<div class="recent-empty">还没有记录。<br>在今天那格里写两句，这里就会多一条。</div>';
      return;
    }
    keys.forEach(k => {
      const mood = S.moods[k];
      const txt = textOf(k).replace(/\s+/g, ' ').trim();
      const imgs = (S.blocks[k] || []).filter(b => b.type === 'img').length;
      const head = txt.split(/[。！？!?…；;]/)[0].trim();
      const title = head ? (head.length > 12 ? head.slice(0, 12) + '…' : head) : `照片 ${imgs} 张`;
      const el = document.createElement('div');
      el.className = 'recent-item' + (k === S.selKey ? ' current' : '');
      el.innerHTML = `<div class="recent-icon" style="background:${mood ? (MOOD_COLORS[mood] || '#D9D2C4') : '#EFE7D6'}"></div>
        <div><b>${escHtml(title)}</b><small>${mdLabelY(k)} · ${mood ? escHtml(mood) : '未标心情'}${txt && imgs ? ` · ${imgs} 张照片` : ''}</small></div>
        <span class="mood-dot" style="background:${mood ? (MOOD_COLORS[mood] || '#FF7A59') : '#EFE7D6'}"></span>`;
      el.onclick = () => selectKey(k);
      list.appendChild(el);
    });
  }

  function shiftMonth(delta) {
    const m = S.calYM.m + delta;
    const t = new Date(S.calYM.y, m, 1);
    if (t > new Date(TODAY.getFullYear(), TODAY.getMonth(), 1)) return;   /* 不进未来月 */
    S.calYM = { y: t.getFullYear(), m: t.getMonth() };
    renderDays();
  }

  return {
    renderCalHead, renderMonthProgress, renderDays, renderTopDate, renderLastYear,
    renderRecents, selectKey, shiftMonth, entryKeys, recentKeys, monthPicked, warnFuture
  };
}
