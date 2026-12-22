/* features/home-editor.js —— 首页编辑器（正文块 / 照片胶囊 / 音视频胶囊）
   ------------------------------------------------------------
   首页正文是一个 contenteditable 区，里面混着三种东西：
     · 文字段（可编辑，带富文本格式）
     · 照片胶囊（行内，悬停看预览，可拖着换位置）
     · 音视频胶囊（点开遮罩播放，能「转字」把话写进正文）

   本文件负责这一整套**界面与交互**，以及「把它序列化进 S.blocks」的触发点：
     renderDiary        块序列 → DOM（空数据也照画）
     makePhotoNode / makeAVNode   两种胶囊长什么样、点了/拖了会怎样
     showPhotoPreview / dropCaret 悬停预览、拖动时的插入光标
     onDiaryChanged     DOM 改完 → serializeDiary → 落库（防抖）
     uploadPhotos / uploadHomeMedia  两条上传入口（照片 / 语音视频）
     接线              正文的 input / paste / Enter / 拖图 / 失焦，以及三个「加素材」按钮

   不在这里的：详情页的「加语音/视频」（addEntryMedia）与口述录音器的装配 ——
   它们属于详情页与 media，留在 legacy 里，因为 recorder 的落点由页面决定。

   依赖方向：core / data / media 直接 import；切页、首页重排、推送、创作页动作
   由 deps 注入（createHomeEditor）。
   ------------------------------------------------------------ */

import { S } from '../core/store.js';
import { escHtml, photoSrc, MOOD_COLORS } from '../core/util.js';
import { noteGlobal, askConfirm } from '../core/dom.js';
import { blocksOf, editBlocks, blocksPlainText, serializeDiary } from '../data/diary.js';
import { renderBlocks, renderMeta } from './diary/render.js';
import { postPhoto, uploadMedia } from './media/upload.js';
import { insertAtCursor } from './media/insert.js';
import { transcribe } from './media/transcribe.js';

export function createHomeEditor(deps) {
  const {
    mediaUrl, pushDiaryNow, renderDays, renderRecents, saveBlocks,
    paintSaveState, refreshEstimate, renderDiaryEdit, renderEntryPage,
    renderMonthProgress, openRecorder, commitSlide, mountRichBar,
    insertSoftBreak, mode
  } = deps;

  /* 只在首页编辑器内部用的状态：
       dragBlockId 正在拖的那张图 / 那段音视频（dragstart 记、dragend 清）
       diaryTimer 序列化后的落库防抖
       photoBusy / photoTarget / photoHint  上传中的按钮态、这次加图落到哪、加完的回执 */
  let dragBlockId = null;
  let avDraggedAt = 0;     /* 拖完会补一次 click：记时间，别让「拖一下」变成「打开播放器」 */
  let diaryTimer = null;
  /* 这次「加语音 / 加视频」落到哪：'' = 首页正文光标处（默认，老行为）；
     'create' = 幻灯片创作页分屏末尾。幻灯片页那两个按钮点下去先把它拨过去，
     上传回来时按它分流 —— 与 photoTarget 同一套机制。 */
  let avTarget = '';

  function photoName(b){
    if(b.name) return b.name;
    const last = String(b.src || '').split('?')[0].split('/').pop();
    return last || '图片';
  }

  /* 悬停预览浮层：单例，跟着鼠标所在的那张图定位 */
  const phPreview = (() => {
    const box = document.createElement('div');
    box.id = 'phPreview';
    box.innerHTML = '<img alt="">';
    document.body.appendChild(box);
    return box;
  })();

  function hidePhotoPreview(){ phPreview.classList.remove('on'); }

  function positionPreview(wrap){
    const r = wrap.getBoundingClientRect();
    const gap = 8, pad = 10, decor = 14;             /* decor = 浮层 padding + border 的高度 */
    const img = phPreview.querySelector('img');
    const ceil = Math.round(window.innerHeight * 0.36);
    const avail = Math.round(r.top - gap - pad);     /* 胶囊上方还剩多少空间 */

    /* 上方有空间就按空间压一下预览高度，保证整个浮层露在胶囊上方，不压住正文 */
    img.style.maxHeight = (avail >= 100 ? Math.min(avail - decor, ceil) : ceil) + 'px';

    let pw = phPreview.offsetWidth, ph = phPreview.offsetHeight;
    let left = r.left + r.width / 2 - pw / 2;        /* 水平居中于胶囊 */
    left = Math.max(pad, Math.min(left, window.innerWidth - pw - pad));

    let top = r.top - ph - gap;                      /* 默认浮在胶囊正上方 */
    if(top < pad){
      /* 胶囊贴着页面顶部、上面真放不下，才翻到下方 */
      img.style.maxHeight = ceil + 'px';
      ph = phPreview.offsetHeight;
      top = r.bottom + gap;
    }
    top = Math.max(pad, Math.min(top, window.innerHeight - ph - pad));
    phPreview.style.left = left + 'px';
    phPreview.style.top = top + 'px';
  }

  function showPhotoPreview(wrap){
    const src = wrap.dataset.src;
    if(!src) return;
    const img = phPreview.querySelector('img');
    img.onload = () => { if(phPreview.classList.contains('on')) positionPreview(wrap); };
    img.src = photoSrc(src);
    phPreview.classList.add('on');
    positionPreview(wrap);          /* 缓存命中时立即定位，未加载完再由 onload 校正 */
  }
  window.addEventListener('scroll', hidePhotoPreview, true);

  /* ===== 拖动照片时的插入位置光标：告诉用户这张图会落在哪两个字符之间 ===== */
  const dropCaret = (() => {
    const d = document.createElement('div');
    d.id = 'dropCaret';
    document.body.appendChild(d);
    return d;
  })();
  let caretRaf = 0, caretPoint = null;

  function caretRangeAt(x, y){
    const el = document.getElementById('diaryText');
    let range = null;
    if(document.caretRangeFromPoint){
      range = document.caretRangeFromPoint(x, y);
    }else if(document.caretPositionFromPoint){
      const p = document.caretPositionFromPoint(x, y);
      if(p){ range = document.createRange(); range.setStart(p.offsetNode, p.offset); range.collapse(true); }
    }
    if(!range || !el.contains(range.startContainer)) return null;
    return range;
  }

  function paintDropCaret(){
    caretRaf = 0;
    if(!caretPoint){ dropCaret.classList.remove('on'); return; }
    const range = caretRangeAt(caretPoint.x, caretPoint.y);
    if(!range){ dropCaret.classList.remove('on'); return; }
    const rects = range.getClientRects();
    let r = rects && rects.length ? rects[0] : null;
    if(!r || (!r.height && !r.width)) r = range.getBoundingClientRect();
    const h = Math.max((r && r.height) || 0,
      Math.round((parseFloat(getComputedStyle(document.getElementById('diaryText')).lineHeight) || 22) * 0.86));
    const left = (r && (r.left || r.x)) || caretPoint.x;
    const top = (r && (r.top || r.y)) || (caretPoint.y - h / 2);
    dropCaret.style.left = Math.round(left) + 'px';
    dropCaret.style.top = Math.round(top) + 'px';
    dropCaret.style.height = Math.round(h) + 'px';
    dropCaret.classList.add('on');
  }

  function trackDropCaret(x, y){
    caretPoint = {x, y};
    if(!caretRaf) caretRaf = requestAnimationFrame(paintDropCaret);   /* 高频 dragover 节流 */
  }

  function hideDropCaret(){
    caretPoint = null;
    if(caretRaf){ cancelAnimationFrame(caretRaf); caretRaf = 0; }
    if(dropCaret) dropCaret.classList.remove('on');
  }

  /* 正文里的照片节点：不显示原图，只用行内文件胶囊（悬停看预览），可拖动换位置 */
  const PH_ICON = '<svg class="ph-ico" viewBox="0 0 24 24" aria-hidden="true">'
    + '<rect width="24" height="24" rx="5" fill="#4B9BFF"/>'
    + '<circle cx="8" cy="8.6" r="1.7" fill="#fff"/>'
    + '<path d="M4 17.6l4.4-5 3.1 3.4 3.3-4.2L20 17.6z" fill="#fff"/></svg>';

  function makePhotoNode(b){
    const wrap = document.createElement('span');
    wrap.className = 'ph-wrap';
    wrap.contentEditable = 'false';
    wrap.draggable = true;
    wrap.dataset.imgId = b.id;
    wrap.dataset.src = b.src;
    wrap.dataset.name = photoName(b);
    wrap.setAttribute('aria-label', '照片 ' + photoName(b));
    wrap.innerHTML = `<span class="ph-chip">${PH_ICON}<span class="ph-fn" title="${escHtml(photoName(b))}">${escHtml(photoName(b))}</span>`
      + `<button class="ph-x" title="移除这张">×</button></span>`;
    wrap.querySelector('.ph-x').onclick = ev => {
      ev.preventDefault();
      ev.stopPropagation();
      hidePhotoPreview();
      wrap.remove();
      onDiaryChanged();
    };
    wrap.addEventListener('dragstart', ev => {
      hidePhotoPreview();
      hideDropCaret();
      dragBlockId = b.id;
      wrap.classList.add('dragging');
      ev.dataTransfer.effectAllowed = 'move';
      try{ ev.dataTransfer.setData('text/plain', b.id); }catch(e){}
    });
    wrap.addEventListener('dragend', () => {
      wrap.classList.remove('dragging');
      dragBlockId = null;
      hideDropCaret();
    });
    wrap.addEventListener('pointerenter', ev => {
      if(ev.pointerType === 'touch') return;
      showPhotoPreview(wrap);
    });
    wrap.addEventListener('pointerleave', hidePhotoPreview);
    return wrap;
  }

  /* ============================================================
     音频 / 视频块（v2.1 P1）
     ------------------------------------------------------------
     日记块新增 {type:'audio',src,dur,name} / {type:'video',src,dur,cover,name}。
     三条硬规则（用户拍板）：
       ① 提取出的文字 = 普通可编辑段落（text 块），插在块下面，参与制作；
       ② 留着的**录音不参与制作**（不进分镜、不进幻灯片、不进成片）；
          **视频参与**（2026-12-02 用户改口径：视频地位与照片、文字一样），
          按它在日记里的位置整段拼进成片、保留原声；
       ③ 留不留由用户决定，提取完弹一次「留着 / 删掉」，默认留着。
     ============================================================ */
  const AV_GLYPH = {audio: '🎙', video: '🎬'};

  function avLabel(b){
    const n = b.name || (b.type === 'audio' ? '录音' : '视频');
    const d = Number(b.dur) || 0;
    const t = d >= 60
      ? `${Math.floor(d / 60)}′${String(Math.round(d % 60)).padStart(2, '0')}″`
      : (d ? `${Math.round(d)}″` : '');
    return t ? `${n} · ${t}` : n;
  }

  /* 音视频的遮罩播放器：首页正文是行内 chip，点开在这里播。 */
  function openAVPlayer(b){
    const mask = document.createElement('div');
    mask.className = 'en-mask sheet-viewer av-viewer';
    const inner = b.type === 'video'
      ? `<video src="${mediaUrl(b.src)}" controls autoplay playsinline></video>`
      : `<audio src="${mediaUrl(b.src)}" controls autoplay></audio>`;
    mask.innerHTML = `<figure class="sv-body av-body">
      ${inner}
      <figcaption>${escHtml(avLabel(b))} · 点任意处关闭</figcaption>
    </figure>`;
    const onKey = e => { if(e.key === 'Escape') close(); };
    const close = () => { mask.remove(); document.removeEventListener('keydown', onKey); };
    mask.onclick = close;
    document.addEventListener('keydown', onKey);
    document.body.appendChild(mask);
  }

  /* 首页正文里的音视频 chip：和照片同一套交互（行内胶囊、× 移除），
     但点主体是开遮罩播放器，不是行内塞播放器 —— 正文不会被拖变形。 */
  function makeAVNode(b){
    const wrap = document.createElement('span');
    wrap.className = 'av-wrap av-' + b.type;
    wrap.contentEditable = 'false';
    wrap.dataset.avId = b.id || '';
    wrap.dataset.src = b.src || '';
    wrap.dataset.avtype = b.type;
    wrap.dataset.dur = String(b.dur || '');
    wrap.dataset.name = b.name || '';
    wrap.dataset.cover = b.cover || '';
    wrap.setAttribute('aria-label', avLabel(b));
    /* 和照片一样可拖动换位：同一套 DnD 与落点插入线。
       没有 id 的老块不给拖 —— 拖了也没法在 drop 时认回来（照片也是这个前提）。 */
    wrap.draggable = !!b.id;
    wrap.addEventListener('dragstart', ev => {
      if(!b.id) return;
      dragBlockId = b.id;
      avDraggedAt = Date.now();
      wrap.classList.add('dragging');
      ev.dataTransfer.effectAllowed = 'move';
      try{ ev.dataTransfer.setData('text/plain', b.id); }catch(e){}
    });
    wrap.addEventListener('dragend', () => {
      wrap.classList.remove('dragging');
      dragBlockId = null;
      avDraggedAt = Date.now();
      hideDropCaret();
    });
    wrap.innerHTML = `<span class="ph-chip av-chip" title="点开播放">${AV_GLYPH[b.type] || '▶'}`
      + `<span class="ph-fn">${escHtml(avLabel(b))}</span>`
      + `<button class="av-tt" title="把这段${b.type === 'audio' ? '录音' : '视频'}里说的话转成文字，写在胶囊后面">转字</button>`
      + `<button class="ph-x" title="移除这段${b.type === 'audio' ? '录音' : '视频'}">×</button></span>`;
    wrap.querySelector('.ph-x').onclick = ev => {
      ev.preventDefault();
      ev.stopPropagation();
      wrap.remove();
      onDiaryChanged();
    };
    wrap.querySelector('.av-chip').onclick = () => {
      if(Date.now() - avDraggedAt < 400) return;   /* 刚拖完松手：这不是「点开」 */
      openAVPlayer(b);
    };
    const tt = wrap.querySelector('.av-tt');
    tt.onclick = ev => {
      ev.preventDefault();
      ev.stopPropagation();
      if(tt.disabled) return;
      transcribeChipAfter(wrap, tt);
    };
    return wrap;
  }

  /* 识别一段音频/视频，把听到的字直接写进首页正文——落在那个胶囊后面。
     录音胶囊不动（用户随时可以点 × 移除）；上传的语音、视频、「说一段」
     录完的口述，都走这一条路。 */
  async function transcribeChipAfter(node, btn){
    const src = node.dataset.src;
    if(!src) return;
    if(btn){ btn.disabled = true; btn.textContent = '识别中…'; }
    noteGlobal(`正在识别这段${node.dataset.avtype === 'audio' ? '录音' : '视频'}（音频会上传阿里云）…`);
    try{
      /* 调接口 + 取文字只有一份（features/media/transcribe.js）；
         这里只管「写在哪」和「没听出来时说什么」。 */
      const text = await transcribe(src);
      if(!text){
        noteGlobal('没听出内容来 —— 试着离麦克风近一点，再点一次「转字」');
        return;
      }
      /* chip 后面跟一个空格再接文字：胶囊和文字不黏在一起 */
      node.insertAdjacentText('afterend', ' ' + text + ' ');
      onDiaryChanged();          /* DOM → S.blocks，转出来的字才算日记内容 */
      pushDiaryNow(S.selKey);
      renderDays(); renderRecents();
      noteGlobal('文字已经写进日记了 · 胶囊还留着可以回听，不需要就点 × 移除');
    }catch(e){
      noteGlobal('识别没成功：' + String(e.message || e).slice(0, 80));
    }finally{
      if(btn){ btn.disabled = false; btn.textContent = '转字'; }
    }
  }

  /* 从数据里找块并渲染所有视图（详情页 / 首页 / 创作页素材区）。
     音视频块一变，这三处都得刷 —— 各视图读的是同一份 S.blocks。 */
  function refreshAVViews(){
    renderDiary();
    if(S.entryKey) renderEntryPage();
    renderDiaryEdit();
    renderAVMaterials();
    updateDiaryMeta();
  }

  /* 「提取文字」：调 /api/transcribe → 文字插到块下面当普通段落 →
     弹一次「留着 / 删掉」（默认留着；录音只进素材区，视频会拼进成片）。
     参数直接传块对象：详情页（S.entryKey）和创作页（S.selKey）不是同一天，
     按下标找会插错日子 —— 块对象在哪个列表里就操作哪个列表。 */
  async function transcribeAVBlock(b){
    if(!b || (b.type !== 'audio' && b.type !== 'video')) return;
    const day = dayKeyOfBlock(b);
    if(!day) return;
    noteGlobal(`正在识别这段${b.type === 'audio' ? '录音' : '视频'}（音频会上传阿里云）…`);
    try{
      const text = await transcribe(b.src);
      if(!text){ noteGlobal('没听出内容来 —— 试着离麦克风近一点再录一段'); return; }
      const arr = editBlocks(day);
      const at = arr.indexOf(b);
      arr.splice(at + 1, 0, {type: 'text', value: text});
      refreshAVViews();
      try{ localStorage.setItem('sgj_blocks', JSON.stringify(S.blocks)); }catch(e){}
      pushDiaryNow(day);
      /* 幻灯片分屏里点的「提取文字」：新插的文字段要立刻出现在分屏里 ——
         分屏列表只由 commitSlide 重画，refreshAVViews 刷的是首页/详情页那几处。
         只在「正看着创作页 + 就是这一天」时才刷，详情页提取不动创作页的分屏。 */
      const createView = document.getElementById('view-create');
      if(mode() === 'slide' && commitSlide && day === S.selKey
         && createView && !createView.classList.contains('hidden')){
        commitSlide('文字已经插进分屏了 · 它会按排版拆成几屏出现');
      }
      const what = b.type === 'audio' ? '录音' : '视频';
      askConfirm({
        title: '文字已经插到下面了',
        text: b.type === 'video'
          ? `这段视频还留着吗？留着会原样拼进成片（保留原声）；删掉就只留文字。`
          : `这段${what}还留着吗？留着只作记录、可以回听，但不参与做视频；删掉就只留文字。`,
        ok: '留着（默认）',
        cancel: '删掉（只留文字）',
        onOk: () => {
          noteGlobal(b.type === 'video'
            ? '已保留 · 它会按日记里的位置原样拼进成片'
            : '已保留 · 它会在创作页的素材区露面，不参与成片');
          refreshAVViews();
        }
      });
      /* 「删掉（只留文字）」（取消）= 移除块、只留文字 */
      const mask = document.getElementById('enAskMask');
      if(mask){
        const cancelBtn = mask.querySelector('[data-act=cancel]');
        const del = () => {
          const list = blocksOf(day);
          const p = list.indexOf(b);
          if(p >= 0) list.splice(p, 1);
          refreshAVViews();
          try{ localStorage.setItem('sgj_blocks', JSON.stringify(S.blocks)); }catch(e){}
          pushDiaryNow(day);
          /* 同上：幻灯片分屏里删掉素材，分屏里的素材卡也要跟着消失 */
          const createView2 = document.getElementById('view-create');
          if(mode() === 'slide' && commitSlide && day === S.selKey
             && createView2 && !createView2.classList.contains('hidden')){
            commitSlide('已删掉这段素材 · 分屏里只留转出的文字');
          }
          noteGlobal(`已删掉这段${what} · 只留文字`);
        };
        if(cancelBtn) cancelBtn.addEventListener('click', del, {once: true});
      }
    }catch(e){
      noteGlobal('识别没成功：' + String(e.message || e).slice(0, 80));
    }
  }

  /* 块对象属于哪一天：S.blocks 的值是数组，反查键。 */
  function dayKeyOfBlock(b){
    for(const k of Object.keys(S.blocks)){
      if(Array.isArray(S.blocks[k]) && S.blocks[k].includes(b)) return k;
    }
    return null;
  }

  /* 创作页「日记与照片」下方的素材区：这一天有哪些录音。
     视频不在这里 —— 它已经按原位置出现在日记的段落序列里（能播、能提取文字、能删），
     放两处会看起来像重复。录音不参与成片，所以只能在这里露面。 */
  function renderAVMaterials(){
    const box = document.getElementById('avMaterials');
    if(!box) return;
    const items = (blocksOf(S.selKey) || [])
      .map((b, i) => ({b, i}))
      .filter(({b}) => b.type === 'audio');
    if(!items.length){ box.innerHTML = ''; box.classList.add('hidden'); return; }
    box.classList.remove('hidden');
    box.innerHTML = items.map(({b, i}) => `
      <div class="av-item" data-i="${i}">
        <span class="av-glyph">${AV_GLYPH[b.type] || '▶'}</span>
        <span class="av-name">${escHtml(avLabel(b))}</span>
        <span class="av-tag">${b.type === 'video' ? '会拼进成片' : '不参与成片'}</span>
        <button type="button" data-act="play">播放</button>
        <button type="button" data-act="trans">提取文字</button>
        <button type="button" data-act="del" class="del" title="删掉这一段">✕</button>
      </div>`).join('')
      + `<div class="av-note">录音不进成片；视频在日记里按它原来的位置拼进成片（保留原声）。</div>`;
    box.querySelectorAll('.av-item').forEach(el => {
      const i = Number(el.dataset.i);
      const b = (blocksOf(S.selKey) || [])[i];
      el.querySelector('[data-act=play]').onclick = () => openAVPlayer(b);
      el.querySelector('[data-act=trans]').onclick = () => transcribeAVBlock(b);
      el.querySelector('[data-act=del]').onclick = () => {
        const list = blocksOf(S.selKey);
        const p = list.indexOf(b);
        if(p >= 0) list.splice(p, 1);
        refreshAVViews();
        try{ localStorage.setItem('sgj_blocks', JSON.stringify(S.blocks)); }catch(e){}
        pushDiaryNow(S.selKey);
        noteGlobal('已删掉这段素材');
      };
    });
  }

  /* serializeDiary（可编辑区 DOM → 块序列）已搬到 data/diary.js。 */

  /* 正文上方那行小字：「12月1日 · 日记 · 128 字 · 3 张照片」——文案在 features/diary/render.js */
  function updateDiaryMeta(){
    renderMeta(document.getElementById('diaryMeta'), S.selKey, S.blocks[S.selKey] || []);
  }

  function onDiaryChanged(){
    const blocks = serializeDiary();
    S.blocks[S.selKey] = blocks;
    S.diaries[S.selKey] = blocksPlainText(blocks);
    updateDiaryMeta();
    paintSaveState();                 /* 第一次落笔就把「保存日记」点亮 */
    if(typeof refreshEstimate === 'function') refreshEstimate();
    clearTimeout(diaryTimer);
    diaryTimer = setTimeout(() => {
      /* 这里只保证「刷新不丢」：还没保存的新日记仍是草稿，
         已保存过的那篇改动会顺手同步——改一个字不必再点一次保存 */
      saveBlocks();
    }, 500);
  }

  function renderDiary(){
    Object.keys(S.blocks).forEach(d => {
      S.diaries[d] = blocksPlainText(S.blocks[d]);
    });

    /* 顺序与文本在 features/diary/render.js；节点长什么样（照片 chip / 音视频胶囊）
       仍由这里给 —— 它们的交互（预览/拖动/播放）跟编辑器是一整套，S7 一起搬。 */
    renderBlocks(document.getElementById('diaryText'), blocksOf(S.selKey),
                 { photo: makePhotoNode, av: makeAVNode });

    updateDiaryMeta();
    const mood = S.moods[S.selKey];
    document.getElementById('moodBadge').innerHTML = mood
      ? `<i style="background:${MOOD_COLORS[mood]||'#FF7A59'}"></i>心情：${mood} · 点击修改`
      : `<i style="background:#E4DCCB"></i>还没标记心情 · 点我标记`;
    const am = document.getElementById('aiMood');
    if(am) am.textContent = mood || '未标记';
    renderMonthProgress();          /* 进度条跟着「正在看的那个月」走 */
    renderPhotos();
    if(typeof refreshEstimate === 'function') refreshEstimate();
    paintSaveState();
  }

  /* ===== 照片：上传到后端 → 生成时当图生视频的首帧 ===== */
  let photoBusy = false;
  let photoTarget = '';            /* ''=首页正文；'create'=创作页分屏末尾追加 */
  let photoHint = '';              /* 上传完在这行留一句回执，比弹窗轻 */

  /* 这几个按钮都是普通 div，点下去会让编辑区失焦，浏览器随即把选区挪到 body ——
     等到 click 里再 rememberCursor() 已经晚了（`el.contains(sel.anchorNode)` 为假）。
     所以在 pointerdown（焦点还没走）就先记一次，光标才算真的记住（V2-116）。 */
  function captureCursorOnPress(el){
    el.addEventListener('pointerdown', () => rememberCursor());
  }

  function renderPhotos(){
    const row = document.getElementById('photoRow');
    if(!row) return;
    row.innerHTML = '';
    const add = document.createElement('div');
    add.className = 'photo-add' + (photoBusy ? ' busy' : '');
    add.textContent = photoBusy ? '上传中…' : '+ 加照片';
    add.title = '上传后会插在光标所在位置，之后可以拖动它改变在日记里的位置';
    add.onclick = () => {
      if(photoBusy) return;
      photoTarget = '';              /* 首页加的图落在正文光标处 */
      rememberCursor();              /* 键盘回车触发时没有 pointerdown，这里再兜一次 */
      document.getElementById('photoInput').click();
    };
    captureCursorOnPress(add);
    row.appendChild(add);

    /* 语音 / 视频 / 口述：和照片同一个落点（正文光标处），
       按钮也长在照片旁边 —— 它们都是「往日记里放素材」，不是两个功能。 */
    const mkBtn = (label, title, fn) => {
      const b = document.createElement('div');
      b.className = 'photo-add av-add';
      b.textContent = label;
      b.title = title;
      b.onclick = () => { if(!photoBusy) fn(); };
      captureCursorOnPress(b);       /* 语音 / 视频 / 说一段 与照片同一个落点，同样要先兜住 */
      row.appendChild(b);
    };
    mkBtn('+ 加语音', '上传一段现成的录音（m4a / mp3 / wav），插在光标位置；点胶囊可回听',
      () => { avTarget = ''; rememberCursor(); document.getElementById('homeAudioInput').click(); });
    mkBtn('+ 加视频', '上传一段视频（mp4 / mov，≤200MB / 10 分钟），插在光标位置',
      () => { avTarget = ''; rememberCursor(); document.getElementById('homeVideoInput').click(); });
    mkBtn('🎙 说一段', '对着麦克风说几句，说完自动存成录音，还能转成文字',
      () => { avTarget = ''; openRecorder('home'); });

    const hint = document.createElement('span');
    hint.style.cssText = 'font-size:11.5px;color:var(--faint);line-height:1.4;';
    hint.textContent = photoHint || '照片插在哪句话后面，成片里就在哪一屏出现';
    row.appendChild(hint);
  }

  /* 记住光标，让上传回来的照片落在用户刚才点击的位置 */
  let savedRange = null;
  function rememberCursor(){
    const el = document.getElementById('diaryText');
    const sel = window.getSelection();
    if(sel && sel.rangeCount && el.contains(sel.anchorNode)){
      savedRange = sel.getRangeAt(0).cloneRange();
    }
  }

  function insertPhotoNode(b){
    const el = document.getElementById('diaryText');
    const node = makePhotoNode(b);
    insertAtCursor(el, node, savedRange, r => { savedRange = r; });
    onDiaryChanged();
  }

  /* compressPhoto / postPhoto 已搬到 features/media/upload.js（同名 import，
     postPhoto 的 3 个调用点一处没动）。压缩规则与字段名现在只有一份。 */

  /* ===== 首页正文里的语音 / 视频：与照片同一套交互（上传 → chip 插光标） =====
     chip 是行内胶囊，不塞真播放器 —— 正文不会被音频条撑变形；点 chip 开遮罩播放。 */
  function insertAVNode(b){
    const el = document.getElementById('diaryText');
    const node = makeAVNode(b);
    insertAtCursor(el, node, savedRange, r => { savedRange = r; });
    /* chip 后面跟一个空格，紧接着继续打字不会黏在胶囊上 */
    node.insertAdjacentText('afterend', ' ');
  }

  async function uploadHomeMedia(files, kind, fallbackName){
    if(!files.length) return null;
    /* 落点在开头就消费掉：不管这次成不成，下一次上传都回到按钮自己定的落点，
       不会因为用户开了文件框又取消，把『落分屏』这个状态带到下次首页上传里 */
    const forCreate = avTarget === 'create';
    avTarget = '';
    photoBusy = true;
    renderPhotos();
    let okN = 0, lastErr = '', lastNode = null;
    for(const f of files.slice(0, 3)){
      try{
        /* 上传走合并后的同一份；首页的块 id 是 kind_时间戳_序号（与详情页不同前缀），
           这里补上，不动既有规则。 */
        const up = await uploadMedia(f, kind, fallbackName || f.name || (kind === 'video' ? '视频' : '语音'));
        if(forCreate){
          /* 幻灯片分屏加的：直接排在末尾。首页正文的光标那套（insertAVNode /
             serializeDiary）是首页视图的事，创作页分屏不走它 —— 和照片的
             photoTarget='create' 同一个道理。 */
          editBlocks(S.selKey).push(Object.assign({id: kind + '_' + Date.now() + '_' + okN}, up));
        }else{
          rememberCursor();        /* 每张都钉一次：连续加几段时顺序不反 */
          insertAVNode(Object.assign({id: kind + '_' + Date.now() + '_' + okN}, up));
          /* 记住刚插进 DOM 的那个节点：口述链路要拿着它直接续「自动转文字」，
             不能事后去 DOM 里查 —— 中间任何重画都会让查询落空 */
          lastNode = document.querySelector(`#diaryText .av-wrap[data-src="${CSS.escape(up.src)}"]`)
            || null;
        }
        okN++;
      }catch(e){
        lastErr = String(e.message || e);
        noteGlobal('上传失败：' + lastErr.slice(0, 90));
      }
    }
    photoBusy = false;
    if(okN){
      if(forCreate){
        /* 结构提交交给 commitSlide：滤空段 → 落库 → 重画分屏 → 重算「待重排」一条龙。
           视频会按位置整段拼进成片（保留原声）；录音只作素材、不进成片 ——
           这两句话是 2026-12-02 用户拍板的待遇，幻灯片模式与 AI 模式一致。 */
        commitSlide(kind === 'video'
          ? `已加 ${okN} 段视频 · 排在最后 · 点「创 作」会整段拼进成片（保留原声）`
          : `已加 ${okN} 段录音 · 只作素材不进成片 · 点卡片上的「提取文字」把话变成文字屏`);
      }else{
        /* 先把 chip 序列化进 S.blocks，再刷新周边 —— 顺序反了重画会把刚插的胶囊抹掉 */
        onDiaryChanged();
        pushDiaryNow(S.selKey);      /* 明确动作立即落库，不等防抖（V2-71 同族） */
        noteGlobal(kind === 'video'
          ? `加好了 ${okN} 段视频 · 点胶囊可以播放，点「转字」把里面的话写进日记；它不进成片`
          : `加好了 ${okN} 段语音 · 点胶囊可以回听，点「转字」把里面的话写进日记；它不进成片`);
      }
      renderDays(); renderRecents();
    }
    return lastNode;
  }

  async function uploadPhotos(files){
    const input = document.getElementById('photoInput');
    if(input) input.value = '';
    if(!files.length) return;
    photoBusy = true;
    renderPhotos();
    const addBtn = document.getElementById('addPhotoBlock');
    const addBtnAI = document.getElementById('dAddPhoto');
    const pending = photoTarget === 'create' ? [addBtn, addBtnAI].filter(Boolean) : [];
    pending.forEach(b => { b.disabled = true; b.textContent = '上传中…'; });
    let ok = 0;
    try{
      const list = files.slice(0, 6);
      for(const f of list){
        const up = await postPhoto(f, `粘贴${ok + 1}.jpg`);
        if(photoTarget === 'create'){
          /* 创作页加的图：直接排在分屏末尾，不去动首页的光标位置 */
          editBlocks(S.selKey).push({type:'img', id:'img_' + Date.now() + '_' + ok, src: up.src, name: up.name});
        }else{
          insertPhotoNode({type:'img', id:'img_' + Date.now() + '_' + ok, src: up.src, name: up.name});
        }
        ok++;
      }
      if(photoTarget === 'create'){
        commitSlide(mode() === 'ai'
          ? `已加 ${ok} 张照片 · 分镜要重新生成才用得上`
          : `已加 ${ok} 张照片 · 排在最后 · 按住左边的手柄可以挪到想要的位置`);
        renderDays(); renderRecents();
      }else{
        saveBlocks();
        renderDays(); renderRecents();
        photoHint = `已加 ${ok} 张照片 · 拖动照片可以调整它在日记里的位置`;
      }
    }catch(e){
      alert('照片上传失败：' + String(e.message || e));
    }finally{
      photoBusy = false;
      pending.forEach(b => { b.disabled = false; b.textContent = '＋ 加一张照片'; });
      photoTarget = '';
      renderPhotos();
    }
  }

  document.getElementById('photoInput').addEventListener('change', e => {
    uploadPhotos([...e.target.files]);
  });
  /* 首页的语音 / 视频上传：同一落点（正文光标处） */
  document.getElementById('homeAudioInput').addEventListener('change', e => {
    const fs = [...e.target.files];
    e.target.value = '';
    uploadHomeMedia(fs, 'audio');
  });
  document.getElementById('homeVideoInput').addEventListener('change', e => {
    const fs = [...e.target.files];
    e.target.value = '';
    uploadHomeMedia(fs, 'video');
  });
  /* 也支持直接把照片拖进日记区 */
  const workbench = document.querySelector('.diary-strip');
  if(workbench){
    workbench.addEventListener('dragover', e => { e.preventDefault(); });
    workbench.addEventListener('drop', e => {
      if(!e.dataTransfer || !e.dataTransfer.files.length) return;
      e.preventDefault();
      uploadPhotos([...e.dataTransfer.files].filter(f => f.type.startsWith('image/')));
    });
  }

  const diaryEl = document.getElementById('diaryText');
  /* 排版菜单：首页和日记详情页同一套按钮（粗体 / 字号 / 字体 / 颜色 / 表情） */
  mountRichBar(document.getElementById('homeTools'), () => document.getElementById('diaryText'));
  diaryEl.addEventListener('input', onDiaryChanged);
  diaryEl.addEventListener('paste', e => {
    const dt = e.clipboardData || window.clipboardData;
    if(!dt) return;
    /* 剪贴板里带图（截图、复制来的图片）就直接变成正文里的缩略图，落在光标处 */
    const imgs = [...(dt.items || [])]
      .filter(it => it.kind === 'file' && /^image\//.test(it.type || ''))
      .map(it => { try{ return it.getAsFile(); }catch(err){ return null; } })
      .filter(Boolean);
    if(imgs.length){
      e.preventDefault();
      rememberCursor();      /* 先钉住光标，等上传回来再插到原位 */
      uploadPhotos(imgs);
      return;
    }
    e.preventDefault();
    const txt = dt.getData('text/plain');
    if(txt) document.execCommand('insertText', false, txt);
  });
  /* 回车只插 <br>：浏览器自己回车会包一层 <div>，一个段落就变成了两块（V2-45）。
     中文输入法选词时的回车（isComposing）要放过去，否则候选词打不出来 */
  diaryEl.addEventListener('keydown', e => {
    if(e.key === 'Enter' && !e.isComposing){
      e.preventDefault();
      insertSoftBreak(diaryEl);
      onDiaryChanged();
    }
  });
  /* 拖动正文里的照片换位置：实时显示插入光标，落在哪两个字符之间就插到那里 */
  diaryEl.addEventListener('dragover', e => {
    if(!dragBlockId) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    trackDropCaret(e.clientX, e.clientY);
  });
  /* 拖出日记区时把光标收掉，别让它停在原地误导 */
  document.addEventListener('dragover', e => {
    if(dragBlockId && !diaryEl.contains(e.target)) hideDropCaret();
  });
  diaryEl.addEventListener('drop', e => {
    if(!dragBlockId) return;
    e.preventDefault();
    /* 照片和音视频胶囊走同一套落点：谁在拖，就把谁插到光标处 */
    const wrap = diaryEl.querySelector(
      '.ph-wrap[data-img-id="' + dragBlockId + '"], .av-wrap[data-av-id="' + dragBlockId + '"]');
    if(wrap){
      const range = caretRangeAt(e.clientX, e.clientY);
      if(range && !wrap.contains(range.startContainer)){
        range.deleteContents();
        range.insertNode(wrap);
      }
    }
    dragBlockId = null;
    hideDropCaret();
    onDiaryChanged();
  });
  diaryEl.addEventListener('blur', () => {
    saveBlocks();
    try{ localStorage.setItem('sgj_diaries', JSON.stringify(S.diaries)); }catch(e){}
    /* 写完离开输入框：日历上的绿点、本月进度、「最近」都要跟着变。
       打字过程中不重画（每敲一个字都重排日历太浪费），失焦一次就够。 */
    renderDays();
    renderRecents();
  });


  return {
    /* 渲染 */
    render: () => renderDiary(),
    renderPhotos: () => renderPhotos(),
    refresh: () => refreshAVViews(),
    materials: () => renderAVMaterials(),
    updateMeta: () => updateDiaryMeta(),
    /* 数据变了 */
    changed: () => onDiaryChanged(),
    /* 上传两条路 */
    uploadPhotos: (files) => uploadPhotos(files),
    uploadHome: (files, kind, name) => uploadHomeMedia(files, kind, name),
    /* 编辑器内部能力，给别处复用（口述、详情页、作品页） */
    rememberCursor: () => rememberCursor(),
    transcribeChip: (node, btn) => transcribeChipAfter(node, btn),
    transcribeBlock: (b) => transcribeAVBlock(b),
    openPlayer: (b) => openAVPlayer(b),
    photoName: (b) => photoName(b),
    avLabel: (b) => avLabel(b),
    /* 创作页那几个「加素材」按钮要指定落点，并读「正在上传」：
       照片落 photoTarget，语音/视频落 avTarget，两个一起拨一起清 */
    setTarget: (v) => { photoTarget = v; avTarget = v; },
    busy: () => photoBusy
  };
}
