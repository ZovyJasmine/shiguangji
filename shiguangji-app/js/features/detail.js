/* features/detail.js —— 日记详情页（E-1 / D-14）
   ------------------------------------------------------------
   这一页从「只读全文」变成了「读 + 改合一」：
     · 正文一段段都是 contenteditable，改完 400ms 自动落库
     · 照片就地换一张 / 删掉 / 点开看大图
     · 顶部一排排版按钮（和首页同一套）
     · 照片与音视频行可以用「⠿」拖着换位置（指针事件 + 插入线），
       手柄聚焦后按 ↑ ↓ 也能换（键盘/触屏都有路走）

   **为什么整块一起搬**：行的渲染（entryRow）在画出来的时候就绑了拖动、
   换图、删行、转文字五种交互。只搬「渲染」等于把交互劈成两半，
   比不搬更乱 —— 这正是 S6 收尾时把 detail 留到这一轮的原因。

   依赖方向：本文件只 import core / data / 同层 media；页面切换、首页重画、
   上传落地、推送这些「别的模块的活」一律由 deps 注入（createDetail）。
   ------------------------------------------------------------ */

import { S } from '../core/store.js';
import {
  TODAY_KEY, WEEK_CN, mdLabelY, escHtml, keyToDate, isDateKey, diaryWordCount
} from '../core/util.js';
import { noteGlobal, askConfirm } from '../core/dom.js';
import {
  blocksOf, readBlocks, editBlocks, persistLocal, dayHasContent, hasEntry
} from '../data/diary.js';
import { normalizeText, cleanRichHtml, richHtmlOf, hasRichMarkup, setBlockRich } from '../data/rich.js';
import { postPhoto } from './media/upload.js';

export function createDetail(deps) {
  const {
    switchView, refreshHomeAfterChange, removeEntry, openMood, openDay, openRecorder,
    addEntryMedia, transcribeAVBlock, noteUndo, mediaUrl, photoName, avLabel,
    mountRichBar, insertSoftBreak, deleteDiaryRemote, pushDiaryNow, scheduleDiaryPush,
    renderDays, renderRecents, syncHash
  } = deps;

  /* 只属于这一页的状态：最后点过的正文段（排版按钮作用在它身上）、
     落库防抖、换图模式与第几张。日期 S.entryKey 在 core/store.js —— 它要跨模块读。 */
  let entryFocusEd = null;
  let entrySaveTimer = null;
  let entryPhotoMode = 'add';     /* add = 追加到末尾；swap = 替换某一张 */
  let entrySwapAt = -1;

  /* ===== 日记详情页（E-1 / D-14） =====
     这一页从「只读全文」改成了「读 + 改合一」：
       · 正文一段段都是 contenteditable，点进去就能改，改完 400ms 自动落库
       · 照片就地换一张 / 删掉 / 点开看大图
       · 顶部一排排版按钮（和首页同一套）：粗体、字号、字体、颜色、表情
       · 底部第一个按钮「去首页出片」转回首页那一篇 —— 那边才有分镜和成片

     和首页并存的担心（V2-29：两处同时开着抢光标）在这里不成立：
     两个编辑器不同时可见，切页时整页重画；共用的是 S.blocks 这一份数据。 */

  function openEntry(key){
    if(!key) return;
    S.entryKey = key;
    switchView('entry');
  }

  function entryBlocks(){ return editBlocks(S.entryKey); }

  /* 页头那行字随改随变：字数、照片数、心情 */
  function paintEntryHead(){
    const k = S.entryKey;
    const d = keyToDate(k);
    if(!d) return;
    const blocks = blocksOf(k);
    const txt = blocks.filter(b => b.type === 'text').map(b => b.value || '').join('\n');
    const imgs = blocks.filter(b => b.type === 'img').length;
    const sub = document.getElementById('entrySub');
    if(sub) sub.textContent = `${d.getFullYear()} 年 · ${WEEK_CN[d.getDay()]} · ${diaryWordCount(txt)} 字`
      + (imgs ? ` · ${imgs} 张照片` : '');
    const moodEl = document.getElementById('entryMood');
    if(moodEl){
      const mood = S.moods[k];
      /* 心情在这一页也能改（D-15）：徽章本身就是按钮，点开同一个心情面板 */
      moodEl.textContent = mood ? `心情 · ${mood} ✎` : '＋ 标个心情';
      moodEl.className = 'page-sub entry-mood' + (mood ? '' : ' none');
      moodEl.title = mood ? `点一下改掉「${mood}」` : '点一下给这天标个心情';
      moodEl.setAttribute('aria-label', moodEl.title);
    }
  }

  /* 这一页看到的一定是「已经进日记本」的那篇，所以改动不用再点保存：
     写完直接同步（和首页对已保存日记的处理一致） */
  function entryTouched(msg){
    const k = S.entryKey;
    if(!k) return;
    /* S.diaries 是块序列的影子。不同步它，pruneEmptyDays 把 S.blocks 清掉之后，
       readBlocks 会拿这份旧纯文本把内容「复活」——这篇就永远删不掉了 */
    S.diaries[k] = blocksOf(k).filter(b => b.type === 'text').map(b => b.value).join('\n');
    persistLocal();
    if(dayHasContent(k) || S.moods[k]) scheduleDiaryPush(k);
    paintEntryHead();
    renderDays();               /* 日历绿点、本月进度跟着变（首页藏着，不费什么） */
    renderRecents();
    const tip = document.getElementById('entrySaved');
    if(tip){
      tip.textContent = msg || '改动已存';
      tip.classList.add('ok');
      clearTimeout(entryTouched._t);
      entryTouched._t = setTimeout(() => {
        tip.textContent = '改动会自动保存';
        tip.classList.remove('ok');
      }, 1800);
    }
  }

  /* 离开这一页之前收尾：清空了的篇不再占着日记本，首页正文也要按新内容重画 */
  function flushEntryEdit(){
    const k = S.entryKey;
    clearTimeout(entrySaveTimer);
    if(k && S.view === 'entry'){
      /* 空段落只在这一刻清：编辑途中就删，用户刚点出来的那一行会当场消失 */
      const blocks = S.blocks[k];
      if(Array.isArray(blocks)){
        S.blocks[k] = blocks.filter(b => b.type !== 'text' || String(b.value || '').trim() || b.rich);
      }
      if(!dayHasContent(k) && !S.moods[k]){
        removeEntry(k);
        S.entryKey = '';
        refreshHomeAfterChange();
        noteGlobal('这篇已经清空，就不留在日记本里了');
        return;
      }
      persistLocal();
    }
    refreshHomeAfterChange();
  }

  function renderEntryPage(){
    const k = S.entryKey;
    if(!k || !hasEntry(k)){ switchView('diary'); return; }
    document.getElementById('entryDate').textContent = mdLabelY(k);
    paintEntryHead();

    /* 正文按块序列排：照片留在它当初被插进去的位置，而不是全堆到文末。
       空文字块也照画（带占位提示），否则用户清空一段之后就没地方再写。 */
    const body = document.getElementById('entryBody');
    body.innerHTML = '';
    entryFocusEd = null;
    const blocks = blocksOf(k);
    if(!blocks.length){
      body.innerHTML = '<div class="en-none">这天只有心情，还没有写字也没有照片。下面随便补一句就行。</div>';
    }else{
      blocks.forEach((b, i) => body.appendChild(entryRow(b, i)));
    }
    const firstEd = body.querySelector('.en-p');
    if(firstEd) entryFocusEd = firstEd;
  }

  /* 一行的渲染：文字段可编辑，照片段带换/删/看三个动作。
     两种行都套一层 .en-row —— 段落右上角的删除、照片的拖动手柄都要一个
     「不是 contenteditable 也不随图点击」的容器落脚（详见 V2-44）。 */
  function entryRow(b, i){
    const row = document.createElement('div');
    row.className = 'en-row';
    row.dataset.bi = String(i);

    /* 音频 / 视频行：能直接播，能提取文字，能删。
       录音不参与成片；视频会按位置原样拼进去（2026-12-02 改口径）—— 文案要分开写。 */
    if(b.type === 'audio' || b.type === 'video'){
      const box = document.createElement('div');
      box.className = 'en-av' + (b.type === 'video' ? ' is-video' : '');
      const player = b.type === 'video'
        ? `<video src="${mediaUrl(b.src)}"${b.cover ? ` poster="${mediaUrl(b.cover)}"` : ''} controls playsinline preload="metadata"></video>`
        : `<audio src="${mediaUrl(b.src)}" controls preload="metadata"></audio>`;
      box.innerHTML = `
        <span class="en-drag" role="button" tabindex="0"
          title="按住拖动，换到别的位置" aria-label="拖动换位置">⠿</span>
        <div class="en-av-player">${player}</div>
        <div class="en-av-meta">
          <b>${escHtml(avLabel(b))}</b>
          <small>${b.type === 'video'
            ? '这段视频会按位置原样拼进成片（保留原声）；点「提取文字」还能拿到字幕'
            : '录音不参与做视频 —— 点「提取文字」，转出来的文字才参与'}</small>
        </div>
        <div class="en-av-acts">
          <button class="en-ph-btn" type="button" data-act="trans">提取文字</button>
          <button class="en-ph-btn del" type="button" data-act="del">删掉</button>
        </div>`;
      box.querySelector('[data-act=trans]').onclick = () => transcribeAVBlock(b);
      box.querySelector('[data-act=del]').onclick = () => dropEntryBlock(i);
      const handle = box.querySelector('.en-drag');
      handle.addEventListener('pointerdown', ev => startRowDrag(ev, row, i));
      handle.addEventListener('keydown', ev => {
        const step = ev.key === 'ArrowUp' ? -1 : ev.key === 'ArrowDown' ? 1 : 0;
        if(!step) return;
        ev.preventDefault();
        nudgeBlock(i, step);
      });
      row.classList.add(b.type === 'video' ? 'row-video' : 'row-audio');
      row.appendChild(box);
      return row;
    }

    if(b.type === 'img'){
      const box = document.createElement('div');
      box.className = 'en-photo';
      box.dataset.bi = String(i);
      box.innerHTML = `
        <span class="en-drag" role="button" tabindex="0"
          title="按住拖动，换到别的位置" aria-label="拖动照片换位置">⠿</span>
        <img src="${mediaUrl(b.src)}" alt="${escHtml(photoName(b))}" loading="lazy" draggable="false">
        <div class="en-ph-meta">
          <span class="en-ph-name" title="${escHtml(photoName(b))}">${escHtml(photoName(b))}</span>
          <small>点图看大图 · 按住图上「⠿」能拖到别的位置（键盘 ↑ ↓ 也行）</small>
        </div>
        <div class="en-ph-acts">
          <button class="en-ph-btn" type="button" data-act="view">看大图</button>
          <button class="en-ph-btn" type="button" data-act="swap">换一张</button>
          <button class="en-ph-btn del" type="button" data-act="del">删掉</button>
        </div>`;
      box.querySelector('img').onclick = () => window.open(mediaUrl(b.src), '_blank');
      box.querySelectorAll('.en-ph-btn').forEach(btn => {
        btn.onclick = () => {
          const act = btn.dataset.act;
          if(act === 'view') window.open(mediaUrl(b.src), '_blank');
          else if(act === 'swap') askSwapPhoto(i);
          else dropEntryBlock(i);
        };
      });
      const handle = box.querySelector('.en-drag');
      handle.addEventListener('pointerdown', ev => startRowDrag(ev, row, i));
      /* 键盘也能挪：手柄聚焦后按 ↑ / ↓ 换一行，触屏和纯键盘用户都有路走 */
      handle.addEventListener('keydown', ev => {
        const step = ev.key === 'ArrowUp' ? -1 : ev.key === 'ArrowDown' ? 1 : 0;
        if(!step) return;
        ev.preventDefault();
        nudgeBlock(i, step);
      });
      row.classList.add('row-photo');
      row.appendChild(box);
      return row;
    }

    const ed = document.createElement('div');
    ed.className = 'en-p';
    /* 用属性而不是 .contentEditable：属性写在 DOM 上，测试和「可编辑」检查都读得到 */
    ed.setAttribute('contenteditable', 'true');
    ed.spellcheck = false;
    ed.dataset.bi = String(i);
    ed.innerHTML = richHtmlOf(b);
    if(!normalizeText(ed.innerHTML).trim()) ed.classList.add('empty');

    const commit = () => {
      const cur = entryBlocks()[i];
      if(!cur) return;
      const html = cleanRichHtml(ed.innerHTML);
      const v = normalizeText(html);
      const richChanged = hasRichMarkup(html)
        ? html !== (cur.rich || '')
        : !!cur.rich;
      if(!richChanged && v === (cur.value || '')) return;
      setBlockRich(cur, html);
      entryTouched();
    };

    ed.addEventListener('focus', () => { entryFocusEd = ed; });
    ed.addEventListener('input', () => {
      ed.classList.toggle('empty', !normalizeText(cleanRichHtml(ed.innerHTML)).trim());
      clearTimeout(entrySaveTimer);
      entrySaveTimer = setTimeout(commit, 400);
    });
    ed.addEventListener('blur', () => { clearTimeout(entrySaveTimer); commit(); });
    /* Enter 只在这一段里换一行：光标落到下一行，还是同一个文字块（D-15） */
    ed.addEventListener('keydown', ev => {
      if(ev.key !== 'Enter' || ev.isComposing) return;
      ev.preventDefault();
      insertSoftBreak(ed);
      /* 换行本身也要落库：不然按完回车就离开，这一行白按了 */
      clearTimeout(entrySaveTimer);
      entrySaveTimer = setTimeout(commit, 400);
    });
    /* 粘贴一律按纯文本落：从网页粘一段带样式的进来最容易把整页带歪 */
    ed.addEventListener('paste', ev => {
      const dt = ev.clipboardData || window.clipboardData;
      if(!dt) return;
      ev.preventDefault();
      const txt = dt.getData('text/plain');
      if(txt) document.execCommand('insertText', false, txt);
    });

    /* 段落右边的删除：加完一段可以再撤掉。不弹确认，靠 6 秒的「撤销」兜底 */
    const del = document.createElement('button');
    del.type = 'button';
    del.className = 'en-row-del';
    del.textContent = '✕';
    del.title = '删掉这一段';
    del.setAttribute('aria-label', '删掉这一段');
    del.onclick = ev => { ev.preventDefault(); dropEntryBlock(i); };

    row.classList.add('row-text');
    row.appendChild(ed);
    row.appendChild(del);
    return row;
  }

  /* 删掉一行（文字或照片）：删完重画，索引不会错位。
     删掉最后一次内容就成了空篇 → 和「手动清空」同一套规则：不留在日记本里。 */
  function dropEntryBlock(i){
    const blocks = entryBlocks();
    const gone = blocks[i];
    if(!gone) return;
    const k = S.entryKey;
    /* 先存一份快照：撤销时原样放回去，连 rich 都不丢 */
    const snapshot = JSON.parse(JSON.stringify(gone));
    blocks.splice(i, 1);
    /* 先把影子副本同步掉，再判「还有没有内容」：
       S.diaries 是纯文本旧稿，不同步的话 textOf 会拿它把刚删的内容「复活」（V2-42） */
    S.diaries[k] = blocksOf(k).filter(b => b.type === 'text').map(b => b.value).join('\n');
    if(!dayHasContent(k) && !S.moods[k]){
      removeEntry(k);
      S.entryKey = '';
      switchView('diary');
      refreshHomeAfterChange();
      noteGlobal('最后一行删掉了 · 这天没内容了，就不留在日记本里');
      return;
    }
    const label = gone.type === 'img' ? '照片删掉了' : '这一段删掉了';
    renderEntryPage();
    entryTouched(label);
    noteUndo(label, () => {
      if(S.entryKey !== k) return;
      const arr = entryBlocks();
      arr.splice(Math.min(i, arr.length), 0, snapshot);
      renderEntryPage();
      entryTouched('已经放回去了');
    });
  }

  /* ===== 照片拖动换位置（D-15） =====
     不用 HTML5 原生 drag：它不认触屏，而且 HTML5 拖拽在页面里会顺手把图拖成
     「链接 / 文件」，落到别处浏览器还会自己打开。改成指针事件 + 一条插入线：
     按住手柄 → 这一行半透明 → 线跟着指针在行间移动 → 松手落位。 */
  let rowDrag = null;

  function unbindRowDrag(){
    document.removeEventListener('pointermove', onRowDragMove);
    document.removeEventListener('pointerup', onRowDragEnd);
    document.removeEventListener('pointercancel', onRowDragCancel);
    if(!rowDrag) return;
    rowDrag.line.remove();
    rowDrag.row.classList.remove('dragging');
    const body = document.getElementById('entryBody');
    if(body) body.classList.remove('reordering');
    rowDrag = null;
  }

  function startRowDrag(ev, row, i){
    if(ev.pointerType === 'mouse' && ev.button !== 0) return;
    const body = document.getElementById('entryBody');
    if(!body) return;
    const rows = [...body.querySelectorAll('.en-row')];
    if(rows.length < 2){
      noteGlobal('只此一行，不用挪 · 再写一段或加张照片就能换位置了');
      return;
    }
    ev.preventDefault();
    const line = document.createElement('div');
    line.className = 'en-drop';
    rowDrag = { from: i, to: i, row, rows, line };
    row.classList.add('dragging');
    body.classList.add('reordering');
    const next = rows[i + 1];
    if(next) body.insertBefore(line, next); else body.appendChild(line);
    document.addEventListener('pointermove', onRowDragMove);
    document.addEventListener('pointerup', onRowDragEnd);
    document.addEventListener('pointercancel', onRowDragCancel);
  }

  function onRowDragMove(ev){
    if(!rowDrag) return;
    ev.preventDefault();
    const body = document.getElementById('entryBody');
    if(!body) return;
    /* 落点 = 有几行（不含自己）的中线在指针上方，和「拖走自己之后插在第几位」是同一个数 */
    const others = rowDrag.rows.filter(r => r !== rowDrag.row);
    let to = 0;
    others.forEach(r => {
      const rc = r.getBoundingClientRect();
      if(ev.clientY > rc.top + rc.height / 2) to++;
    });
    rowDrag.to = to;
    const ref = others[to];
    if(ref) body.insertBefore(rowDrag.line, ref);
    else body.appendChild(rowDrag.line);
  }

  function onRowDragEnd(){
    if(!rowDrag) return;
    const { from, to, row } = rowDrag;
    unbindRowDrag();
    if(to === from) return;
    const arr = entryBlocks();
    const [mv] = arr.splice(from, 1);
    arr.splice(to, 0, mv);
    renderEntryPage();
    entryTouched('照片换到新位置了');
    const moved = document.querySelector(`#entryBody .en-row[data-bi="${to}"]`);
    if(moved){
      moved.classList.add('flash');
      setTimeout(() => moved.classList.remove('flash'), 900);
    }
  }

  function onRowDragCancel(){ unbindRowDrag(); }

  /* 手柄聚焦后按 ↑ / ↓ 换一行：拖不动（触屏、纯键盘）也有路走 */
  function nudgeBlock(i, step){
    const arr = entryBlocks();
    const j = i + step;
    if(j < 0 || j >= arr.length){
      noteGlobal(step < 0 ? '已经在最上面了' : '已经在最下面了');
      return;
    }
    const t = arr[i]; arr[i] = arr[j]; arr[j] = t;
    renderEntryPage();
    entryTouched('照片换到新位置了');
    const h = document.querySelector(`#entryBody .en-row[data-bi="${j}"] .en-drag`);
    if(h) h.focus();
  }

  /* 「写一段」：插在末尾并直接把光标放进去，不用再点一次 */
  function addEntryText(){
    const blocks = entryBlocks();
    blocks.push({type:'text', value:'', draft:true});
    renderEntryPage();
    const ed = document.querySelector(`#entryBody .en-p[data-bi="${blocks.length - 1}"]`);
    if(ed){
      ed.focus();
      try{
        const r = document.createRange();
        r.selectNodeContents(ed); r.collapse(false);
        const s = window.getSelection();
        if(s){ s.removeAllRanges(); s.addRange(r); }
      }catch(e){}
    }
    noteGlobal('新加了一段 · 直接写');
  }

  function askAddPhoto(){
    entryPhotoMode = 'add';
    entrySwapAt = -1;
    document.getElementById('entryPhotoInput').click();
  }

  function askSwapPhoto(i){
    entryPhotoMode = 'swap';
    entrySwapAt = i;
    document.getElementById('entryPhotoInput').click();
  }

  /* 上传完追加：文件选择与拖拽共用这一个入口 */
  async function addEntryPhotos(files){
    const list = (files || []).filter(f => f && /^image\//.test(f.type || '')).slice(0, 6);
    if(!list.length) return;
    const k = S.entryKey;
    const tip = document.getElementById('entryAddTip');
    if(tip) tip.textContent = '上传中…';
    try{
      for(let n = 0; n < list.length; n++){
        const up = await postPhoto(list[n], `照片${n + 1}.jpg`);
        if(S.entryKey !== k) return;             /* 上传途中切走了，别往别的篇里塞 */
        entryBlocks().push({type:'img', id:'img_' + Date.now() + '_' + n, src: up.src, name: up.name});
      }
      renderEntryPage();
      entryTouched('照片加好了');
    }catch(e){
      alert('照片上传失败：' + String(e.message || e));
    }finally{
      if(tip) tip.textContent = '照片可以直接拖到这块区域里';
      entryPhotoMode = 'add';
      entrySwapAt = -1;
    }
  }

  async function swapEntryPhoto(file, i){
    const k = S.entryKey;
    const cur = entryBlocks()[i];
    if(!cur || cur.type !== 'img' || !file) return;
    const tip = document.getElementById('entryAddTip');
    if(tip) tip.textContent = '替换中…';
    try{
      const up = await postPhoto(file, '照片.jpg');
      if(S.entryKey !== k) return;
      const again = entryBlocks()[i];
      if(!again) return;
      again.src = up.src;
      again.name = up.name;
      renderEntryPage();
      entryTouched('照片换好了');
    }catch(e){
      alert('照片替换失败：' + String(e.message || e));
    }finally{
      if(tip) tip.textContent = '照片可以直接拖到这块区域里';
    }
  }

  document.getElementById('entryBack').onclick = () => switchView('diary');
  /* 心情徽章就是按钮：点和首页同一个面板，改完这一页立刻回显 */
  document.getElementById('entryMood').onclick = () => { if(S.entryKey) openMood(S.entryKey); };
  document.getElementById('entryEdit').onclick = () => openDay(S.entryKey);
  document.getElementById('entryAddText').onclick = () => addEntryText();
  document.getElementById('entryAddPhoto').onclick = () => askAddPhoto();
  /* 语音 / 视频 / 口述（v2.1 P1）：入口都在详情页 —— 这里是主编辑区 */
  document.getElementById('entryAddAudio').onclick = () => {
    const inp = document.getElementById('entryAudioInput');
    if(inp) inp.click();
  };
  document.getElementById('entryAddVideo').onclick = () => {
    const inp = document.getElementById('entryVideoInput');
    if(inp) inp.click();
  };
  document.getElementById('entryAddRec').onclick = () => openRecorder('entry');
  document.getElementById('entryAudioInput').addEventListener('change', async e => {
    const f = e.target.files && e.target.files[0];
    e.target.value = '';
    if(f) await addEntryMedia(f, 'audio', f.name || '语音');
  });
  document.getElementById('entryVideoInput').addEventListener('change', async e => {
    const f = e.target.files && e.target.files[0];
    e.target.value = '';
    if(f) await addEntryMedia(f, 'video', f.name || '视频');
  });
  document.getElementById('entryPhotoInput').addEventListener('change', async e => {
    const files = [...e.target.files];
    e.target.value = '';
    if(!files.length) return;
    if(entryPhotoMode === 'swap' && entrySwapAt >= 0) await swapEntryPhoto(files[0], entrySwapAt);
    else await addEntryPhotos(files);
  });
  /* 照片也能直接拖到「加一张」那块区域里 */
  (function bindEntryDrop(){
    const zone = document.getElementById('entryAdd');
    if(!zone) return;
    zone.addEventListener('dragover', e => {
      if(!e.dataTransfer || ![...e.dataTransfer.types].includes('Files')) return;
      e.preventDefault();
      zone.classList.add('drag');
    });
    zone.addEventListener('dragleave', () => zone.classList.remove('drag'));
    zone.addEventListener('drop', e => {
      zone.classList.remove('drag');
      if(!e.dataTransfer || !e.dataTransfer.files.length) return;
      e.preventDefault();
      addEntryPhotos([...e.dataTransfer.files]);
    });
  })();

  /* 排版菜单挂到这一页：作用对象 = 最后点过的那段正文 */
  mountRichBar(document.getElementById('entryTools'), () => entryFocusEd);

  document.getElementById('entryDel').onclick = () => {
    const k = S.entryKey;
    if(!k) return;
    askConfirm({
      title: `删掉 ${mdLabelY(k)} 这篇？`,
      text: '日记和心情一起删，没有撤销；用这天做过的作品不受影响（作品里的素材是出片那一刻的快照）。',
      ok: '删除',
      danger: true,
      onOk: () => {
        removeEntry(k);
        S.entryKey = '';
        switchView('diary');
        refreshHomeAfterChange();
        noteGlobal(`已删除 ${mdLabelY(k)}`);
      }
    });
  };
  document.getElementById('entryMove').onclick = () => openMoveDialog();

  /* 改日期：把整篇（文字+照片+心情）搬到另一天。
     唯一的硬约束是「一天只有一篇」——目标那天已经有内容就不让搬，说清楚为什么。 */
  function openMoveDialog(){
    const from = S.entryKey;
    if(!from || document.getElementById('enMoveMask')) return;
    const mask = document.createElement('div');
    mask.className = 'en-mask';
    mask.id = 'enMoveMask';
    mask.innerHTML = `<div class="en-dialog">
        <h4>把 ${escHtml(mdLabelY(from))} 的这篇挪到哪天？</h4>
        <p>文字、照片、心情一起搬过去。目标那天不能已经有日记 —— 一天只留一篇。</p>
        <input type="date" id="enMoveDate" max="${TODAY_KEY}" value="${from}">
        <div class="en-msg" id="enMoveMsg"></div>
        <div class="en-acts">
          <button class="ghost" type="button" data-act="cancel">算了</button>
          <button class="ok" type="button" data-act="ok">挪过去</button>
        </div>
      </div>`;
    document.body.appendChild(mask);

    const input = mask.querySelector('#enMoveDate');
    const msg = mask.querySelector('#enMoveMsg');
    const say = (t, cls) => { msg.textContent = t || ''; msg.className = 'en-msg' + (cls ? ' ' + cls : ''); };
    input.onchange = () => {
      const v = input.value;
      if(!v) return say('');
      if(!isDateKey(v)) return say('这个日期看不懂，换一个', 'bad');
      if(v === from) return say('还是原来那天', '');
      if(v > TODAY_KEY) return say('还没到的日子不能放日记', 'bad');
      if(hasEntry(v)) return say(`${mdLabelY(v)} 已经有日记了，先换一天或把那天删掉`, 'bad');
      return say(`会挪到 ${mdLabelY(v)}（${WEEK_CN[keyToDate(v).getDay()]}）`, 'ok');
    };
    input.onchange();

    mask.addEventListener('click', e => {
      const act = e.target.dataset ? e.target.dataset.act : '';
      if(e.target === mask || act === 'cancel'){ mask.remove(); return; }
      if(act !== 'ok') return;
      const to = input.value;
      if(!isDateKey(to)) return say('先选一个日期', 'bad');
      if(to === from){ mask.remove(); return; }
      if(to > TODAY_KEY) return say('还没到的日子不能放日记', 'bad');
      if(hasEntry(to)) return say(`${mdLabelY(to)} 已经有日记了，换一天试试`, 'bad');
      moveEntry(from, to);
      mask.remove();
      noteGlobal(`已挪到 ${mdLabelY(to)}`);
    });
  }

  function moveEntry(from, to){
    /* readBlocks() 会把「旧纯文本 + 独立照片数组」派生成块序列，搬家前一定拿得到真内容 */
    S.blocks[to] = readBlocks(from).slice();
    delete S.blocks[from];
    /* 纯文本视图只清不搬：它只是块序列的影子，留着旧的会在块序列为空时把内容读回来 */
    delete S.diaries[from];
    if(S.moods[from]){
      S.moods[to] = S.moods[from];
      delete S.moods[from];
    }
    /* 保存名单跟着一起搬，否则挪完新那天不在名单里，日记本里就消失了 */
    S.saved.delete(from);
    S.saved.add(to);
    persistLocal();
    /* 后端是「按日期整行替换」，搬家用旧行删掉 + 新行写入两步 */
    deleteDiaryRemote(from);
    pushDiaryNow(to);             /* 搬家是明确动作：立刻写新行，别等防抖 */
    S.entryKey = to;
    refreshHomeAfterChange();
    renderEntryPage();
    /* 换了日期就是另一篇了：地址栏要跟着换，否则刷新会回到搬走前的那天（空页） */
    syncHash('entry');
  }

  return {
    open: (key) => openEntry(key),          /* 从日记本点进来 */
    render: () => renderEntryPage(),        /* 数据变了重画这一页 */
    flush: () => flushEntryEdit(),          /* 切走前收尾：空段落清掉、空的篇不留在本子里 */
    blocks: () => entryBlocks(),            /* 别的入口（加语音/视频）要往里塞块 */
    touched: (msg) => entryTouched(msg),    /* 外部改完内容，报一声「改动已存」 */
    paintHead: () => paintEntryHead(),
    addText: () => addEntryText(),
    addPhotos: (files) => addEntryPhotos(files)
  };
}
