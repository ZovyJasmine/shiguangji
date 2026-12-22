/* create/slide-board.js —— 幻灯片模式的分屏列表
   ------------------------------------------------------------
   这一块管三件事：

   1. **分屏是日记的另一处视图**，不是另一份数据。改一句话 = 改当天的日记块，
      首页正文立刻跟着变；顺序、增删也一样落回 `S.blocks`。所以每次结构变化都要
      `commitSlide()`：滤空段 → 同步正文 → 落库 → 重画 → 重算「分镜待重排」。
   2. **排版规则与后端 `render.py` 必须一致**：15 字一行、每屏 4 行、每屏至少 3 秒
      （`unitSec` / `countScreens`）。前端只是预览这个数，真出片在本地 ffmpeg。
   3. **结构改动给一次撤销**：增 / 删 / 移 之前存一份快照，够用就好，不做撤销栈。
      「撤销」只服务结构改动 —— 改文字有输入框自己的 Ctrl+Z，别互相抢。

   拖拽是自绘的（pointer 事件 + 占位框 + FLIP 补间），不用 HTML5 DnD：
   拖的是页面里的卡片，不是从桌面拖文件进来。
   ------------------------------------------------------------ */

import { S } from '../core/store.js';
import { escHtml, pad2, photoSrc } from '../core/util.js';
import { apiPost } from '../core/api.js';
import { blocksOf, editBlocks } from '../data/diary.js';
import { richHtmlOf, cleanRichHtml, normalizeText, hasRichMarkup, setBlockRich } from '../data/rich.js';
import { estimateSlideSec, mergeSplitSentences } from './estimate.js';
import { C } from './state.js';

/** 屏幕上真正会出现的段：照片、有字的文字段，以及「刚点加一段」的空白草稿。 */
export function slideUnits(){
  return blocksOf(S.selKey)
    .map((b, i) => ({b, i}))
    /* draft = 刚点「＋ 加一段」还没写字的空白段；要显示出来才有地方输入，
       但它只在内存里，commitSlide 一过滤就没了，不会写进数据库 */
    .filter(({b}) => b.type === 'img' || b.type === 'video' || b.type === 'audio'
      || (b.value || '').trim() || b.draft);
    /* 录音也进这个列表：它不是一「屏」，但它是这一天素材的一部分，
       在幻灯片页完全隐身的话，用户加完录音会以为没加上（2026-12-03 用户需求）。
       它的卡片按「素材」画（虚线、标「不进成片」），数量不进顶部摘要与时长预估。 */
}

/** 与后端 render.py 同一套排版规则：15 字一行、每屏 4 行、每屏至少 3 秒 */
export function unitSec(b){
  if(b.type === 'img') return 3;
  /* 视频整段用，不裁：这一段多长，成片里就多长 */
  if(b.type === 'video') return Math.max(1, Math.round((Number(b.dur) || 3) * 10) / 10);
  /* 录音不进成片，但它有自己的长度（卡片上显示「约 N 秒」用） */
  if(b.type === 'audio') return Math.max(0, Math.round((Number(b.dur) || 0) * 10) / 10);
  const chars = (b.value || '').replace(/\s/g, '').length;
  let left = Math.ceil(chars / 15), sec = 0;
  while(left > 0){
    const n = Math.min(4, left);
    sec += Math.max(3, n * 1.2);
    left -= n;
  }
  return Math.round(sec * 10) / 10;
}

/** 全片一共几屏（照片一屏、文字按 15 字 × 4 行折算）。出片载荷与顶部摘要都用它。 */
export function countScreens(blocks){
  let n = 0;
  mergeSplitSentences(blocks).forEach(b => {
    if(b.type === 'img' || b.type === 'video'){ n++; return; }
    n += Math.ceil(Math.ceil((b.value || '').replace(/\s/g, '').length / 15) / 4);
  });
  return n;
}

/* deps（装配处注入，本模块不认识首页、状态栏、分镜）：
     onStatus(kind, text)   —— 写状态栏
     renderDiary()          —— 首页正文重画（改字/增删后要同步）
     renderDays() / renderRecents() —— 日期条与「最近」上的标记
     saveBlocks()           —— 落库（本地 + 推送）
     renderDiaryEdit()      —— AI 模式下「日记与照片」那一块的重画（两个视图互斥）
     renderCreateMeta() / createSubText() / updatePreviewCaption()
     refreshStaleChip()     —— 日记内容变了，分镜就过期了
     photoName(b)           —— 照片文件名（没有名字时的兜底在首页编辑器那边）
     playAV(b)              —— 播放一段录音/视频（遮罩播放器在首页编辑器那边）
     transcribeAV(b)        —— 录音/视频「提取文字」（走 /api/transcribe，插到块后面） */
export function createSlideBoard(deps){
  const D = deps || {};
  const list = () => document.getElementById('screenList');

  /* 只重画、不落库：刚加出一个空段落时用（空段落不该进数据库） */
  function syncSlideViews(){
    /* 两个视图是互斥的，只画当前模式那一个。
       以前无条件画分屏、AI 模式再画日记区，结果同一段草稿被渲染两份，
       两份的 setTimeout 各自去 focus，后一个把前一个顶掉 → 草稿被当成「没写字」收起。 */
    if(C.mode === 'ai'){ if(D.renderDiaryEdit) D.renderDiaryEdit(); }
    else renderScreenList();
    if(D.renderCreateMeta) D.renderCreateMeta();
    const sub = document.getElementById('createSub');
    if(sub && D.createSubText) sub.textContent = D.createSubText();
    if(D.updatePreviewCaption) D.updatePreviewCaption();
  }

  /* 结构真的变了：滤掉空段 → 首页正文同步 → 落库 → 重画 */
  function commitSlide(msg, kind){
    /* 视频、录音都必须留下：它们没有 value，只按文字过滤会把这些素材悄悄删掉。
       以前只写了 img / video —— 录音在任何一次结构改动（加照片、撤销、挪段）时被删掉
       并落库，用户看到的就是「录音回首页再进创作就没了」（2026-12-02 用户报）。 */
    const arr = blocksOf(S.selKey).filter(b => b.type === 'img' || b.type === 'video'
      || b.type === 'audio' || (b.value || '').trim());
    S.blocks[S.selKey] = arr;
    S.diaries[S.selKey] = arr.filter(b => b.type === 'text').map(b => b.value).join('\n');
    if(D.saveBlocks) D.saveBlocks();
    if(D.renderDiary) D.renderDiary();
    if(D.renderDays) D.renderDays();
    if(D.renderRecents) D.renderRecents();   /* 日期条上的照片/已写标记要跟着变 */
    syncSlideViews();
    /* 改字/加删照片都会走到这里，分镜的「待重排」判断必须跟着重算：
       以前只有换风格、改时长才刷新，改了日记按钮还写着「重新生成」，会让人以为分镜还是新的 */
    if(D.refreshStaleChip) D.refreshStaleChip();
    if(msg && D.onStatus) D.onStatus(kind || 'idle', msg);
  }

  /* 单步撤销：增 / 删 / 移 之前存一份快照。够用就好，不做完整撤销栈。
     「撤销」只服务于结构改动——改文字有输入框自己的 Ctrl+Z，别互相抢。 */
  let slideUndo = null;
  function pushSlideUndo(label){
    slideUndo = {label, json: JSON.stringify(blocksOf(S.selKey))};
    const b = document.getElementById('undoBtn');
    if(b){
      b.classList.remove('hidden');
      b.title = `撤销「${label}」`;
    }
  }
  function hideUndo(){
    slideUndo = null;
    const b = document.getElementById('undoBtn');
    if(b) b.classList.add('hidden');
  }
  function doSlideUndo(){
    if(!slideUndo) return;
    const label = slideUndo.label, json = slideUndo.json;
    hideUndo();
    try{ S.blocks[S.selKey] = JSON.parse(json); }catch(e){ return; }
    commitSlide(`已撤销「${label}」`);
  }
  /** 现在有没有可撤销的结构改动（Ctrl+Z 要先问一句，没有就别拦浏览器）。 */
  function hasUndo(){ return !!slideUndo; }

  function gripSvg(){
    return '<svg width="10" height="16" viewBox="0 0 10 16" aria-hidden="true"><g fill="currentColor">'
      + '<circle cx="2.5" cy="3" r="1.5"/><circle cx="7.5" cy="3" r="1.5"/>'
      + '<circle cx="2.5" cy="8" r="1.5"/><circle cx="7.5" cy="8" r="1.5"/>'
      + '<circle cx="2.5" cy="13" r="1.5"/><circle cx="7.5" cy="13" r="1.5"/></g></svg>';
  }

  function renderScreenList(){
    const box = list();
    if(!box) return;
    box.innerHTML = '';
    const units = slideUnits();
    if(!units.length){
      box.innerHTML = '<div class="sc-empty">这一天还没写东西。<br>'
        + '可以回首页写两句，也可以直接点下面的「＋ 加一段文字」开始。</div>';
      return;
    }
    units.forEach(({b, i}, k) => {
      const card = document.createElement('div');
      card.className = 'screen-card';
      card.dataset.bi = String(i);
      const isImg = b.type === 'img';
      const isVid = b.type === 'video';
      const isAud = b.type === 'audio';
      const isEmpty = !isImg && !isVid && !isAud && !(b.value || '').trim();
      const kindTxt = isImg ? '照片 · 缓慢推近'
        : isVid ? '视频 · 原声'
        : isAud ? '录音 · 不进成片'
        : isEmpty ? '文字 · 还没写'
        : `文字 · ${(b.value || '').replace(/\s/g, '').length} 字`;
      /* 空段落按 0 秒算会显示「约 0 秒」，看着像出错了 */
      const secTxt = isImg ? '约 3 秒'
        : isVid ? `约 ${Math.round(Number(b.dur) || 3)} 秒`
        : isAud ? (Number(b.dur) ? `约 ${Math.round(Number(b.dur))} 秒` : '录音')
        : isEmpty ? '待填写' : `约 ${unitSec(b)} 秒`;
      card.innerHTML = `
        <div class="sc-head">
          <button class="sc-grip" type="button" title="按住可以拖动换顺序（也可以用 Tab 选中后按 ↑ ↓）"
            aria-label="拖动调整第 ${k + 1} 段的顺序">${gripSvg()}</button>
          <span class="sc-no">${pad2(k + 1)}</span>
          <span class="sc-kind">${kindTxt}</span>
          <span class="sc-sec">${secTxt}</span>
          <span class="sc-tools">
            <button class="sc-ico" type="button" data-act="up" title="往上挪一段" ${k === 0 ? 'disabled' : ''}>↑</button>
            <button class="sc-ico" type="button" data-act="down" title="往下挪一段" ${k === units.length - 1 ? 'disabled' : ''}>↓</button>
            <button class="sc-ico del" type="button" data-act="del" title="删掉这一段">✕</button>
          </span>
        </div>
        ${isImg
          ? `<div class="sc-photo"><img src="${photoSrc(b.src)}" alt="">
               <span class="sc-fn">${escHtml(D.photoName ? D.photoName(b) : '')}</span></div>`
          : isVid
          ? `<div class="sc-photo sc-video"><img src="${photoSrc(b.cover || '')}" alt="">
               <span class="sc-fn">${escHtml(b.name || '视频')}</span>
               <span class="sc-badge">▶ ${Math.round(Number(b.dur) || 3)} 秒 · 原声</span></div>
             ${videoSubHtml(b, i)}`
          : isAud
          ? `<div class="sc-audio">
               <span class="sc-audio-glyph" aria-hidden="true">♪</span>
               <span class="sc-fn">${escHtml(b.name || '录音')}</span>
               <span class="sc-badge sc-audio-badge">不进成片 · 只作素材</span>
               <button type="button" class="sc-aud-btn" data-act="play">播放</button>
               <button type="button" class="sc-aud-btn" data-act="trans">提取文字</button>
             </div>`
          : `<div class="sc-text edit-inline" contenteditable="true" spellcheck="false">${richHtmlOf(b)}</div>`}`;

      const grip = card.querySelector('.sc-grip');
      grip.addEventListener('pointerdown', ev => beginScreenDrag(ev, card));
      grip.addEventListener('keydown', ev => {
        if(ev.key === 'ArrowUp'){ ev.preventDefault(); moveUnit(i, -1); }
        if(ev.key === 'ArrowDown'){ ev.preventDefault(); moveUnit(i, 1); }
      });
      card.querySelectorAll('.sc-ico').forEach(btn => {
        btn.addEventListener('click', () => {
          const act = btn.dataset.act;
          if(act === 'up') moveUnit(i, -1);
          else if(act === 'down') moveUnit(i, 1);
          else deleteUnit(i);
        });
      });

      if(!isImg && !isVid && !isAud) bindEditable(card.querySelector('.sc-text'), b, i, card);
      if(isVid) bindVideoSubs(card, b);
      if(isAud){
        const play = card.querySelector('[data-act="play"]');
        const trans = card.querySelector('[data-act="trans"]');
        if(play) play.onclick = () => { if(D.playAV) D.playAV(b); };
        if(trans) trans.onclick = () => { if(D.transcribeAV) D.transcribeAV(b); };
      }
      box.appendChild(card);
    });
  }

  /* 一段可编辑文字的行为：回车提交、Esc 放弃、失焦写回、空白草稿自动收起。
     幻灯片分屏和 AI 日记区共用这一套，别写两遍（写两遍就会有一边忘了判空）。 */
  function bindEditable(ed, b, i, host){
    if(!ed) return;
    if(b.draft){
      /* 新加的段落直接把光标放进去，别让人再点一次 */
      setTimeout(() => {
        if(!ed.isConnected) return;
        ed.focus();
        try{
          const r = document.createRange();
          r.selectNodeContents(ed); r.collapse(true);
          const sel = window.getSelection();
          sel.removeAllRanges(); sel.addRange(r);
        }catch(e){}
        if(host && typeof host.scrollIntoView === 'function'){
          host.scrollIntoView({block: 'nearest', behavior: 'smooth'});
        }
      }, 30);
    }
    ed.addEventListener('keydown', ev => {
      if(ev.key === 'Enter' && !ev.shiftKey){ ev.preventDefault(); ed.blur(); }
      if(ev.key === 'Escape') ed.blur();
    });
    ed.addEventListener('blur', () => {
      const html = cleanRichHtml(ed.innerHTML);
      const v = normalizeText(html);
      /* 先判空段落：它的 value 本来就是 ''，v 也是 ''，
         若先走「值没变就 return」这条路，空白段会永远留在列表里（V2-28） */
      if(!v.trim() && b.draft){
        const arr = blocksOf(S.selKey);
        const p = arr.indexOf(b);
        if(p >= 0) arr.splice(p, 1);
        syncSlideViews();
        if(D.onStatus) D.onStatus('idle', '这一段没写内容，已经收起来了');
        return;
      }
      /* 原来带格式、这次被抹平了也要写回（否则详情页还显示旧的粗体） */
      if(v === (b.value || '') && !hasRichMarkup(html) && !b.rich) return;
      updateBlockText(i, v, html);
    });
  }

  /* ---------- 视频段的实时字幕（2026-12-02，与 AI 模式同一套接口与渲染） ----------
     字幕存在视频块自己的 caps 上（[{text,start,end}]，秒），跟着日记一起落库；
     出片载荷原样带给 render_slides，按说话的时间窗烧白字黑边，原声不动。 */
  function videoSubHtml(b, i){
    const ls = (Array.isArray(b.caps) ? b.caps : []).filter(c => c && (c.text || '').trim());
    const rows = ls.map((c, k) => `<div class="cap-row">
        <span class="cap-idx sub-idx" title="这句话在视频里的时间">${escHtml(subTime(c.start))}</span>
        <input class="cap-line" type="text" maxlength="40" value="${escHtml(c.text)}"
               data-sub-row="${k}" autocomplete="off">
        <button type="button" class="cap-del" data-sub-del="${k}" title="删掉这一句">×</button>
      </div>`).join('');
    return `<div class="shot-cap sub-cap" data-sub-vid="${i}">
        <div class="cap-head">实时字幕 <span class="cap-tip">${ls.length
          ? ls.length + ' 句 · 按视频里说话的时间出现'
          : '还没有 · 可以按视频的原声自动加'}</span>
          <button type="button" class="sub-auto" data-sub-auto>${ls.length ? '重新识别' : '自动加字幕'}</button>
        </div>
        ${rows || `<div class="cap-empty">点「自动加字幕」，识别这段视频说了什么；改字只重拼，不用重出视频。</div>`}
      </div>`;
  }

  function subTime(t){
    const n = Math.max(0, Number(t) || 0);
    const m = Math.floor(n / 60), sec = n % 60;
    const ss = (Math.round(sec * 10) / 10).toFixed(1).replace(/\.0$/, '');
    return m ? `${m}:${String(Math.round(sec)).padStart(2, '0')}` : `${ss}s`;
  }

  function subLinesOf(b){
    return (Array.isArray(b.caps) ? b.caps : []).filter(c => c && (c.text || '').trim());
  }

  /* 字幕改字：不碰段结构，写回块 → 直接落库，不重画（重画会把正在打的输入框拆掉） */
  function commitSubs(b, vals){
    const ls = subLinesOf(b);
    const next = ls.map((c, k) => ({text: String(vals[k] === undefined ? c.text : vals[k]).trim(),
                                    start: c.start, end: c.end})).filter(c => c.text);
    if(next.length) b.caps = next; else delete b.caps;
    D.saveBlocks(true);
    if(D.renderDiary) D.renderDiary();
  }

  function bindVideoSubs(card, b){
    const wrap = card.querySelector('[data-sub-vid]');
    if(!wrap) return;
    let timer = null;
    const rowsEl = () => Array.from(wrap.querySelectorAll('.cap-line'));
    const queueCommit = () => {
      clearTimeout(timer);
      timer = setTimeout(() => commitSubs(b, rowsEl().map(x => x.value)), 400);
    };
    rowsEl().forEach(inp => {
      inp.addEventListener('input', queueCommit);
      inp.addEventListener('blur', () => { clearTimeout(timer); commitSubs(b, rowsEl().map(x => x.value)); });
      inp.addEventListener('keydown', ev => { if(ev.key === 'Enter'){ ev.preventDefault(); inp.blur(); } });
    });
    wrap.querySelectorAll('[data-sub-del]').forEach(btn => {
      btn.onclick = () => {
        const k = Number(btn.dataset.subDel);
        const vals = rowsEl().map(x => x.value);
        b.caps = subLinesOf(b).map((c, n) => ({text: String(vals[n] === undefined ? c.text : vals[n]).trim(),
                                               start: c.start, end: c.end}))
          .filter((c, n) => n !== k && c.text);
        if(!b.caps.length) delete b.caps;
        D.saveBlocks(true);
        renderScreenList();
        if(D.onStatus) D.onStatus('idle', '删了一句字幕 · 拼接时才生效，不用重出视频');
      };
    });
    const auto = wrap.querySelector('[data-sub-auto]');
    if(auto) auto.onclick = () => autoSubsBlock(b, auto);
  }

  /* 调 /api/subtitle/auto（与 AI 模式同一段后端）：抽音轨 → 带时间戳识别 → 每句一行。
     识别结果按「路径 + 大小 + mtime」缓存在后端，同一段视频只花一次钱。 */
  async function autoSubsBlock(b, btn){
    if(!b.src){
      if(D.onStatus) D.onStatus('bad', '这段还没有视频，先出片再加字幕');
      return;
    }
    btn.disabled = true;
    btn.textContent = '识别中…';
    if(D.onStatus) D.onStatus('idle', '正在听这段视频说了什么（几秒）…');
    try{
      const r = await apiPost('/api/subtitle/auto', {src: b.src});
      const lines = (r && r.lines) || [];
      if(!lines.length){
        if(D.onStatus) D.onStatus('bad', '这段里没听出说话 —— 环境太吵，或者本来没人声');
        return;
      }
      b.caps = lines.map(c => ({
        text: String((c && c.text) || '').trim(),
        start: Number(c && c.start) || 0,
        end: Number(c && c.end) || 0
      })).filter(c => c.text);
      if(!b.caps.length) delete b.caps;
      D.saveBlocks(true);
      renderScreenList();
      if(D.onStatus) D.onStatus('ok',
        `加好了 ${b.caps.length} 句字幕 · 点「创 作」就烧进成片（不用重出视频）`);
    }catch(e){
      if(D.onStatus) D.onStatus('bad', '识别没成功：' + String((e && e.message) || e).slice(0, 90));
      btn.disabled = false;
      btn.textContent = subLinesOf(b).length ? '重新识别' : '自动加字幕';
    }
  }

  /* 上移 / 下移（按钮和手柄上的 ↑↓ 共用）
     AI 日记区不显示录音，所以那边只在「看得见的段」之间换 ——
     跟一条隐形的录音换位置，用户会以为按钮坏了。 */
  function moveUnit(bi, dir){
    const arr = blocksOf(S.selKey);
    const units = C.mode === 'ai'
      ? slideUnits().filter(u => u.b.type !== 'audio')
      : slideUnits();
    const at = units.findIndex(u => u.i === bi);
    const to = at + dir;
    if(at < 0 || to < 0 || to >= units.length) return;
    pushSlideUndo('调整顺序');
    const ia = units[at].i, ib = units[to].i;
    if(!arr[ia] || !arr[ib]) return;
    const t = arr[ia]; arr[ia] = arr[ib]; arr[ib] = t;
    commitSlide(orderMsg(`第 ${pad2(at + 1)} 段和第 ${pad2(to + 1)} 段换了位置`));
  }

  /* 换顺序之后那句提示：两个模式的下一步不是一回事（AI 要重排分镜，幻灯片直接出片） */
  function orderMsg(head){
    return C.mode === 'ai'
      ? `${head} · 分镜还是旧顺序，要按新的重排一次`
      : `${head} · 点「创 作」按新顺序出片`;
  }

  /* 删一段：先向右淡出，再真正移除；给一次「撤销」机会，比弹框确认轻 */
  function deleteUnit(bi){
    const arr = blocksOf(S.selKey);
    if(!arr[bi]) return;
    const target = arr[bi];
    pushSlideUndo(target.type === 'img' ? '删掉一张照片'
      : target.type === 'video' ? '删掉一段视频'
      : target.type === 'audio' ? '删掉一段录音' : '删掉一段文字');
    /* 两个视图各有一套卡片：AI 模式看日记区，幻灯片模式看分屏列表 */
    const host = C.mode === 'ai' ? document.getElementById('diaryEdit') : list();
    const card = host ? host.querySelector(`[data-bi="${bi}"]`) : null;
    const finish = () => {
      const now = blocksOf(S.selKey);
      const p = now.indexOf(target);
      if(p >= 0) now.splice(p, 1);
      commitSlide(C.mode === 'ai'
        ? (C.shots.length ? '已经删掉一段 · 想反悔点「撤销」，分镜要重排' : '已经删掉一段 · 想反悔点右边的「撤销」')
        : '已经删掉一段 · 想反悔点右边的「撤销」');
    };
    if(card){ card.classList.add('sc-out'); setTimeout(finish, 185); }
    else finish();
  }

  /* 加一段空文字：光标直接落在里面，写不写都行 */
  function addTextBlock(){
    pushSlideUndo('加一段');
    editBlocks(S.selKey).push({type: 'text', value: '', draft: true});
    syncSlideViews();
    if(D.onStatus) D.onStatus('idle', '新加了一段 · 直接打字，写完点旁边空白处');
  }

  /* ---------- 拖拽排序 ----------
     两块列表共用这一套：幻灯片看 #screenList 里的 .screen-card，
     AI 日记区看 #diaryEdit 里的 .db-p。区别只是「装它的盒子」和「条目选择器」，
     所以做成参数，不复制第二份（复制出来的那份总会先坏）。 */
  let scDrag = null, scScrollRaf = null;

  function rowBox(){ return document.getElementById('diaryEdit'); }

  /** AI 日记区那一行的拖动手柄：按住它开始拖（盒子与选择器跟分屏不同）。 */
  function beginRowDrag(ev, row){
    const box = rowBox();
    if(!box || !row) return;
    beginDrag(ev, row, box, '.db-p');
  }

  function beginDrag(ev, card, box, sel){
    if(scDrag) return;
    if(ev.pointerType === 'mouse' && ev.button !== 0) return;
    ev.preventDefault();
    const rect = card.getBoundingClientRect();
    const ghost = document.createElement('div');
    ghost.className = 'sc-ghost';
    ghost.style.height = rect.height + 'px';
    box.insertBefore(ghost, card);

    card.classList.add('sc-lifted');
    card.style.width = rect.width + 'px';
    card.style.height = rect.height + 'px';
    card.style.left = rect.left + 'px';
    card.style.top = rect.top + 'px';

    scDrag = {
      card, ghost, box, sel,
      order0: [...box.querySelectorAll(sel)].map(c => Number(c.dataset.bi)),
      grabY: ev.clientY - rect.top, lastY: ev.clientY
    };
    document.body.classList.add('sc-dragging');
    try{ ev.currentTarget.setPointerCapture(ev.pointerId); }catch(e){}
    window.addEventListener('pointermove', onScreenDragMove, {passive: false});
    window.addEventListener('pointerup', endScreenDrag);
    window.addEventListener('pointercancel', endScreenDrag);
    window.addEventListener('scroll', onScreenDragScroll, true);
    window.addEventListener('keydown', onScreenDragKey);
    startAutoScroll();
  }

  function beginScreenDrag(ev, card){
    const box = list();
    if(!box) return;
    beginDrag(ev, card, box, '.screen-card');
  }

  /* Esc 取消：拖到一半发现拖错了，不用硬着头皮放下 */
  function onScreenDragKey(ev){
    if(ev.key !== 'Escape' || !scDrag) return;
    ev.preventDefault();
    const d = scDrag;
    scDrag = null;
    stopAutoScroll();
    detachDragListeners();
    document.body.classList.remove('sc-dragging');
    d.card.classList.remove('sc-lifted');
    d.card.style.cssText = '';
    if(d.ghost.parentNode) d.ghost.remove();
    syncSlideViews();                  /* 两块列表各自的画法由它分流 */
    if(D.onStatus) D.onStatus('idle', '已取消拖动 · 顺序没变');
  }

  function detachDragListeners(){
    window.removeEventListener('pointermove', onScreenDragMove);
    window.removeEventListener('pointerup', endScreenDrag);
    window.removeEventListener('pointercancel', endScreenDrag);
    window.removeEventListener('scroll', onScreenDragScroll, true);
    window.removeEventListener('keydown', onScreenDragKey);
  }

  function onScreenDragMove(ev){
    const d = scDrag;
    if(!d) return;
    if(ev.preventDefault) ev.preventDefault();
    d.lastY = ev.clientY;
    d.card.style.top = (ev.clientY - d.grabY) + 'px';
    updateGhost();
  }

  /* 指针越过哪张卡的中线，占位框就挪到哪张前面 */
  function updateGhost(){
    const d = scDrag;
    if(!d || !d.box) return;
    const box = d.box;
    const others = [...box.querySelectorAll(d.sel)].filter(c => c !== d.card);
    const next = others.find(c => {
      const r = c.getBoundingClientRect();
      return d.lastY < r.top + r.height / 2;
    });
    if(next){
      if(d.ghost.nextElementSibling === next) return;
    }else if(d.ghost === box.lastElementChild){
      return;
    }
    /* FLIP：先记下每张卡原来的位置，插完立刻补一个反向位移再过渡回 0，
       否则相邻卡片会「瞬移」一下，看起来像闪了 */
    const snaps = others.map(c => [c, c.getBoundingClientRect().top]);
    if(next) box.insertBefore(d.ghost, next);
    else box.appendChild(d.ghost);
    snaps.forEach(([c, top]) => {
      const dy = top - c.getBoundingClientRect().top;
      if(!dy) return;
      c.style.transition = 'none';
      c.style.transform = `translateY(${dy}px)`;
      c.getBoundingClientRect();          /* 强制 reflow，让下面这行有起点 */
      c.style.transition = 'transform .16s ease';
      c.style.transform = '';
    });
  }

  /* 拖到列表上下边缘时自动滚页面，不然长列表拖不到头 */
  function startAutoScroll(){
    const step = () => {
      if(!scDrag){ scScrollRaf = null; return; }
      const y = scDrag.lastY, edge = 80;
      let dy = 0;
      if(y < edge) dy = -Math.ceil((edge - y) / 5);
      else if(y > window.innerHeight - edge) dy = Math.ceil((y - (window.innerHeight - edge)) / 5);
      if(dy) window.scrollBy(0, dy);
      scScrollRaf = requestAnimationFrame(step);
    };
    scScrollRaf = requestAnimationFrame(step);
  }
  function stopAutoScroll(){
    if(scScrollRaf){ cancelAnimationFrame(scScrollRaf); scScrollRaf = null; }
  }
  function onScreenDragScroll(){ if(scDrag) updateGhost(); }

  function endScreenDrag(){
    const d = scDrag;
    if(!d || !d.box) return;
    const {card, ghost, box, sel, order0} = d;
    scDrag = null;
    stopAutoScroll();
    detachDragListeners();
    document.body.classList.remove('sc-dragging');

    const fromRect = card.getBoundingClientRect();
    card.classList.remove('sc-lifted');
    card.style.cssText = '';
    /* 卡片落到占位框的位置，然后按 DOM 顺序读出新排列 */
    if(ghost.parentNode) box.insertBefore(card, ghost);
    ghost.remove();

    const landedCards = [...box.querySelectorAll(sel)];
    const order = landedCards.map(c => Number(c.dataset.bi));
    /* 和起手时的顺序比，不是和 0..n 比：
       AI 日记区里的段号是块下标（跳过录音），拿「序号=位置」去比会误判成「动过」 */
    if(order.length === order0.length && order.every((v, i) => v === order0[i])){
      syncSlideViews();          /* 拖回原位，什么也没发生 */
      return;
    }
    if(!applyOrder(order)){ syncSlideViews(); return; }

    /* 落位：从手指松开的那个位置滑到新位置 */
    const movedBi = order.findIndex(bi => bi === Number(card.dataset.bi));
    const landed = landedCards[movedBi];
    if(landed){
      const to = landed.getBoundingClientRect();
      landed.style.transition = 'none';
      landed.style.transform = `translate(${fromRect.left - to.left}px, ${fromRect.top - to.top}px) scale(1.012)`;
      landed.style.zIndex = '20';
      landed.getBoundingClientRect();
      landed.style.transition = 'transform .24s cubic-bezier(.34,1.3,.64,1)';
      landed.style.transform = '';
      setTimeout(() => { landed.style.zIndex = ''; }, 260);
    }
  }

  /* 按拖出来的顺序重排块：只动「参与拖动的这几格」，其余（比如 AI 日记区不显示的录音）
     留在它们原来的位置上，绝不被挤掉或吞掉。 */
  function applyOrder(order){
    const arr = blocksOf(S.selKey);
    const objs = order.map(i => arr[i]);
    if(objs.some(o => !o)) return false;
    /* 参与的槽位 = 这些块原来的下标集合。顺序变了，集合没变，
       所以「排一下序」就是原来那些位置。 */
    const slots = order.slice().sort((a, b) => a - b);
    pushSlideUndo('调整顺序');
    slots.forEach((p, k) => { arr[p] = objs[k]; });
    commitSlide(orderMsg('顺序已调整'));
    return true;
  }

  /* 分屏里改一句话 = 改当天的日记块，首页正文跟着变，两边永远是同一份数据 */
  function updateBlockText(i, v, html){
    /* editBlocks 而不是 blocksOf：老数据（纯文本 + 照片数组派生出来的块序列）
       写到临时数组上会丢，必须保证拿的是 S.blocks 里那个真数组 */
    const blocks = editBlocks(S.selKey);
    if(!blocks[i]) return;
    if(typeof html === 'string'){
      /* 创作页里改的这一段也带着格式回来（可能被洗成纯文本，可能带粗体） */
      setBlockRich(blocks[i], html);
    }else{
      blocks[i].value = v;
      delete blocks[i].rich;
    }
    delete blocks[i].draft;
    hideUndo();          /* 文字改过之后，再点「撤销」回退到哪一步会让人困惑 */
    commitSlide(C.mode === 'ai'
      ? (C.shots.length ? '日记改了 · 分镜还是改之前那版，要重排一次' : '日记已更新 · 选好风格就能生成分镜')
      : '已改好一句 · 点「创 作」按新内容出片');
  }

  return {
    slideUnits, unitSec, countScreens,
    syncSlideViews, commitSlide,
    pushSlideUndo, hideUndo, doSlideUndo, hasUndo,
    renderScreenList, bindEditable, beginRowDrag, gripSvg,
    moveUnit, deleteUnit, addTextBlock, updateBlockText
  };
}
