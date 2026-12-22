/* create/cast.js —— 这一片里的人、地方，和定妆图
   ------------------------------------------------------------
   人物是全片级设定，所以从分镜卡里提出来单独一块：放在某一格下面会被
   读成「只有这一格是他」。每格的「出场」只是对这些人的引用（id），
   所以改一次名字，全片一起改 —— 不会出现「第 2 格叫妈妈、第 5 格叫妈」。

   定妆图是「长相」的唯一来源：有它，每一格都从同一张脸派生；
   没有它，模型每格现编一张，连不成一个人。

   场景同理：每一格只记一个 place id，锚（英文那句）是本片共享的，
   改锚 = 这一处地方的画法变了 → 只把用到它的格子标脏。

   模块边界：
     · 纯查询（castById / placeById / castUseCount / placeUseCount）与
       性别改写规则（genderCode / regenderLook / lookContradicts）直接导出；
     · 界面与生图走 createCastScene(deps) —— 它要「重画分镜」「写状态栏」
       「标脏某一段」，那些是分镜与出片那边的事，用 deps 注入。
   ------------------------------------------------------------ */

import { escHtml } from '../core/util.js';
import { apiPost } from '../core/api.js';
import { C } from './state.js';
import { styleCanon } from './style.js';

export function castById(id){ return C.cast.find(c => c.id === id) || null; }
export function placeById(id){ return C.places.find(p => p.id === id) || null; }

export function castUseCount(id){
  return C.shots.filter(s => s.kind !== 'photo' && (s.cast || []).includes(id)).length;
}
export function placeUseCount(id){
  return C.shots.filter(s => s.kind !== 'photo' && s.scene === id).length;
}

/* ---------------- 性别 ↔ 英文外形对齐 ----------------
   用户的「女 → 男」只改了界面上那个字，英文外形里还写着
   "a young woman … shoulder-length hair"，定妆图和每一格的锚都照旧画成女相。
   所以改性别必须同时改写这句英文（模型改写最好，会连发型一起换；
   拿不到模型就本地换词，绝不能画反）。 */
const GENDER_F2M = {
  woman: 'man', women: 'men', girl: 'boy', girls: 'boys',
  female: 'male', lady: 'gentleman', ladies: 'gentlemen',
  mother: 'father', mom: 'dad', mum: 'dad',
  daughter: 'son', sister: 'brother', wife: 'husband',
  aunt: 'uncle', she: 'he', her: 'his', hers: 'his',
  herself: 'himself', feminine: 'masculine'
};
const GENDER_M2F = {man: 'woman', men: 'women', boy: 'girl', boys: 'girls',
  male: 'female', gentleman: 'lady', gentlemen: 'ladies',
  father: 'mother', dad: 'mom', son: 'daughter', brother: 'sister',
  husband: 'wife', uncle: 'aunt', he: 'she', his: 'her', him: 'her',
  himself: 'herself', masculine: 'feminine'};

export function genderCode(g){
  const s = String(g || '').trim().toLowerCase();
  if(!s) return '';
  if(['男', '男性', '男生', '男孩', 'm', 'male', 'man', 'boy'].includes(s)) return 'm';
  if(['女', '女性', '女生', '女孩', 'f', 'female', 'woman', 'girl'].includes(s)) return 'f';
  if(s.includes('男') || s.includes('male')) return 'm';
  if(s.includes('女') || s.includes('female')) return 'f';
  return '';
}

export function regenderLook(look, gender){
  const code = genderCode(gender);
  const src = String(look || '');
  if(!code || !src) return src;
  const table = code === 'm' ? GENDER_F2M : GENDER_M2F;
  /* 长的词先匹配（gentlemen 在 man 之前），一次扫完，避免 woman→man 之后又被换回去 */
  const keys = Object.keys(table).sort((a, b) => b.length - a.length);
  let out = src.replace(new RegExp(`\\b(${keys.join('|')})\\b`, 'gi'), w => {
    const rep = table[w.toLowerCase()];
    if(!rep) return w;
    if(w === w.toUpperCase()) return rep.toUpperCase();
    if(w[0] === w[0].toUpperCase()) return rep[0].toUpperCase() + rep.slice(1);
    return rep;
  });
  /* 换成男的时候，最明显的残留是发型和裙装：不改就成了「长发的男人」 */
  if(code === 'm'){
    out = out.replace(/\b(shoulder[- ]length|long|waist[- ]length)\s+(black |brown |dark |blonde |red )?hair\b/gi,
      (m, len, color) => 'short ' + (color || '') + 'hair');
    out = out.replace(/\b(ponytail|pigtails?|bob cut|hair bun|bun)\b/gi, 'short hair');
    out = out.replace(/\b(skirt|dress)\b/gi, 'trousers').replace(/\bhigh heels\b/gi, 'sneakers');
  }
  return out;
}

export function lookContradicts(look, gender){
  const code = genderCode(gender);
  const low = String(look || '');
  if(!code || !low.trim()) return false;
  /* 按整词判断：woman 里含 man，用 includes 会同时命中男女，导致该改的时候不改。 */
  const fem = /\b(woman|women|girl|girls|female|lady|ladies|mother|she|her|hers)\b/i.test(low);
  const mal = /\b(man|men|boy|boys|male|gentleman|gentlemen|father|he|his|him)\b/i.test(low);
  return code === 'm' ? (fem && !mal) : (mal && !fem);
}

/* 片内自增 id：p1/p2… 避开已占用的号，别跟老数据撞 */
export function nextCastId(){
  const used = new Set(C.cast.map(c => c.id));
  let n = C.cast.length + 1;
  while(used.has('p' + n)) n++;
  return 'p' + n;
}
export function nextPlaceId(){
  const used = new Set(C.places.map(p => p.id));
  let n = C.places.length + 1;
  while(used.has('loc' + n)) n++;
  return 'loc' + n;
}

/* deps（装配处注入）：
     onStatus(kind, text)   —— 写状态栏
     renderShots()          —— 人物/场景改了要重画分镜（每格的下拉、出场摘要都跟着变）
     refreshEditBar()       —— 编辑条的「待重出 N 段」
     markShotOutdated(i, text, opts) —— 标某一段要重出（口径在分镜那边）
     mediaUrl(u)            —— /media 前缀
     realMode()             —— 有没有真连上后端（定妆图要联网才画得出来） */
export function createCastScene(deps){
  const D = deps || {};
  const status = (k, t) => { if(D.onStatus) D.onStatus(k, t); };
  const redraw = () => { if(D.renderShots) D.renderShots(); };
  const editBar = () => { if(typeof D.refreshEditBar === 'function') D.refreshEditBar(); };
  const outdated = (i, t, o) => { if(D.markShotOutdated) D.markShotOutdated(i, t, o); };
  const media = u => (D.mediaUrl ? D.mediaUrl(u) : u);
  const real = () => (D.realMode ? !!D.realMode() : false);

  function castFaceHtml(c){
    const face = c.sheet
      ? `<img src="${media(c.sheet)}" alt="${escHtml(c.name || '')}" loading="lazy">`
      : '定妆图<br>待生成';
    /* 有定妆图就点开看大图；没图的不给点 */
    return `<div class="cast-face${c.sheet ? ' has clickable' : ''}"
                 ${c.sheet ? 'title="点开看大图"' : ''}>${face}</div>`;
  }

  /* 定妆图大图预览：遮罩 + 居中原图，点任意处 / Esc 关闭。
     只加这一层壳，不动卡片本身 —— 定妆图要放大核对「这张脸对不对」。 */
  function openSheetViewer(src, name){
    const mask = document.createElement('div');
    mask.className = 'en-mask sheet-viewer';
    mask.innerHTML = `<figure class="sv-body">
      <img src="${media(src)}" alt="${escHtml(name || '定妆图')}">
      <figcaption>${escHtml(name || '') ? escHtml(name) + ' 的定妆图 · ' : ''}点任意处关闭</figcaption>
    </figure>`;
    const onKey = e => { if(e.key === 'Escape') close(); };
    const close = () => { mask.remove(); document.removeEventListener('keydown', onKey); };
    mask.onclick = close;
    document.addEventListener('keydown', onKey);
    document.body.appendChild(mask);
  }

  /* 重绘签名：出片期间每 2.5 秒会轮到一次 renderShots，
     人物区没有变化就不该跟着重建 —— 否则图片一闪一闪，正改到一半的输入框也会丢焦点。 */
  let castBoxSig = '';
  /* 人物和场景**永远平铺**，不给折叠。
     这是已经定下来的界面：生成分镜后，人要一眼看全、地方也要一眼看全，
     再加一个「收起」等于把已经认出来的东西藏起来，用户还得点开才知道对不对。 */

  function renderCastBox(){
    const box = document.getElementById('castBox');
    if(!box) return;
    const show = C.mode === 'ai' && C.shots.length > 0;
    box.classList.toggle('hidden', !show);
    if(!show){ box.innerHTML = ''; castBoxSig = ''; return; }

    const sig = JSON.stringify([
      C.cast.map(c => [c.id, c.name, c.gender, c.role, c.note, c.look, c.sheet, c.aka || []]),
      C.places.map(p => [p.id, p.name, p.desc, p.anchor]),
      C.shots.map(s => [s.cast || [], s.scene || ''])
    ]);
    if(sig === castBoxSig) return;
    castBoxSig = sig;

    const head = `<div class="cast-head">
        <span class="dot"></span><b>这一片里的人</b>
        <span class="cast-sum">${C.cast.length
          ? `${C.cast.length} 个 · 编剧按每一格的文字判出来的，不对就改`
          : '还没认出人来 —— 是空镜就让它空着，要人就在右边加'}</span>
        <button class="cast-lib" type="button" data-op="add">＋ 加一个人</button>
      </div>`;

    const people = C.cast.length
      ? `<div class="cast-grid">${C.cast.map(personCard).join('')}</div>`
      : `<div class="cast-empty">人物是<b>逐段</b>判的：哪一格的文字里出现人，才给那一格配人；
          没出现的格子就是空镜。想让哪格有人，点那一格的「＋」加一个。</div>`;

    /* 场景和人物一样，是「先按每段判、再汇总成本片这一份」。
       开头必须把这一份列出来 —— 否则用户只能在每格的下拉里猜到底判出了几处，
       也没法把同一个地方改个统一的名字。 */
    const phead = `<div class="cast-head place-head">
        <span class="dot place"></span><b>这一片里的地方</b>
        <span class="cast-sum">${C.places.length
          ? `${C.places.length} 处 · 同一句场景锚，每格画出来才是同一个地方`
          : '没判出地方 —— 加一处，镜头才知道「在哪」'}</span>
        <button class="cast-lib" type="button" data-op="addplace">＋ 加一个地方</button>
      </div>`;

    const places = C.places.length
      ? `<div class="place-grid">${C.places.map(placeCard).join('')}</div>`
      : `<div class="cast-empty">场景也是<b>逐段</b>判的：这一段写到哪，这一格就在哪。
          一处都没判出来时，点右上角加一个，再去每一格的下拉里选它。</div>`;

    box.innerHTML = head + people + phead + places;
    bindCastBox(box);
  }

  /* 一张人物卡：定妆图 + 名字 / 性别 / 身份 / 出现几格 / 中文简介，全都能就地改。
     英文外形不在明面上 —— 用户该读的是中文简介；那句英文只是出片时认脸用的，
     收进「外形（英文，出片用）」，真要救「这张脸不对」时才展开。 */
  function personCard(c, i){
    const used = castUseCount(c.id);
    const aka = (c.aka || []).length
      ? `<div class="cast-aka">也叫 ${escHtml((c.aka || []).join('、'))}</div>` : '';
    return `<div class="cast-card" data-i="${i}">
      ${castFaceHtml(c)}
      <div class="cast-body">
        <div class="cast-top">
          <span class="cast-name" contenteditable="true" spellcheck="false"
                data-field="name">${escHtml(c.name || '')}</span>
          <span class="cast-kv" title="性别 · 身份，都能改">
            <span class="cast-v${c.gender ? '' : ' empty'}" contenteditable="true" spellcheck="false"
                  data-field="gender" data-ph="性别">${escHtml(c.gender || '性别')}</span>
            <span class="cast-dot">·</span>
            <span class="cast-v${c.role ? '' : ' empty'}" contenteditable="true" spellcheck="false"
                  data-field="role" data-ph="身份">${escHtml(c.role || '身份')}</span>
          </span>
          <span class="cast-count${used ? '' : ' zero'}">${used ? used + ' 格' : '未出场'}</span>
          <button class="cast-drop" type="button" data-op="drop"
                  title="从这一片移除 · 已经做好的片子不受影响">✕</button>
        </div>
        ${aka}
        <div class="cast-note${c.note ? '' : ' empty'}" contenteditable="true" spellcheck="false"
             data-field="note" title="这个人在这部片子里是谁、做了什么（点一下就能改）"
             data-ph="点一下写一句：他是谁、在这片子里做了什么"
             >${escHtml(c.note || '点一下写一句：他是谁、在这片子里做了什么')}</div>
        <details class="cast-adv">
          <summary>外形（英文，出片用）</summary>
          <div class="cast-look" contenteditable="true" spellcheck="false"
               data-field="look" title="改了等于换人：定妆图会作废，出片时重画">${escHtml(c.look || '')}</div>
        </details>
        <div class="cast-ops">
          <button type="button" data-op="sheet"
                  title="${c.look ? '按这句英文外形画一张正面全身像' : '这个人还没有外形描述，点一下会先写一句再画'}">${c.sheet ? '重新出定妆图' : '出定妆图'}</button>
        </div>
      </div>
    </div>`;
  }

  /* 一张场景卡：名字 / 出现几格 / 中文描述（都能改）。
     英文场景锚同样收在「场景锚（英文，出片用）」里 —— 它是真正进 prompt 的那句，
     用户能展开改，就能救回「这个地方不对」。 */
  function placeCard(p, i){
    const used = placeUseCount(p.id);
    return `<div class="place-card" data-p="${i}">
      <div class="place-top">
        <span class="place-name" contenteditable="true" spellcheck="false"
              data-field="name">${escHtml(p.name || '')}</span>
        <span class="cast-count${used ? '' : ' zero'}">${used ? used + ' 格' : '未出场'}</span>
        <button class="cast-drop" type="button" data-op="dropplace"
                title="从这一片移除 · 已经做好的片子不受影响">✕</button>
      </div>
      <div class="place-desc${p.desc ? '' : ' empty'}" contenteditable="true" spellcheck="false"
           data-field="desc" title="中文一句话：这是什么地方、什么时候。在车里就写「坐在大巴里往窗外看」——写清了锚才会是车内视角"
           data-ph="点一下写一句：什么地方、什么时候（在车里就写坐在车里）"
           >${escHtml(p.desc || '点一下写一句：什么地方、什么时候（在车里就写坐在车里）')}</div>
      <details class="place-adv">
        <summary>场景锚（英文，出片用）</summary>
        <div class="place-anchor" contenteditable="true" spellcheck="false"
             data-field="anchor" title="这句进 prompt。改了等于换地方，用到它的格子要重出">${escHtml(p.anchor || '')}</div>
      </details>
    </div>`;
  }

  function bindCastBox(box){
    const addBtn = box.querySelector('[data-op=add]');
    if(addBtn) addBtn.onclick = () => openAddPerson(null);

    /* 定妆图看大图：绑在 castBox 上（事件委托）—— 自动出图用 paintFace 只换
       里面的 <img>，卡上的直接绑定会跟着重建丢掉，委托就永远有效。 */
    box.onclick = ev => {
      const face = ev.target.closest('.cast-face.clickable');
      if(!face) return;
      const card = face.closest('.cast-card');
      const c = card ? C.cast[Number(card.dataset.i)] : null;
      if(c && c.sheet) openSheetViewer(c.sheet, c.name);
    };

    box.querySelectorAll('.cast-card').forEach(card => {
      const i = Number(card.dataset.i);
      const c = C.cast[i];
      if(!c) return;
      card.querySelectorAll('[contenteditable]').forEach(ed => {
        ed.addEventListener('keydown', ev => {
          if(ev.key === 'Enter' && !ev.shiftKey){ ev.preventDefault(); ed.blur(); }
        });
        /* 占位字是真文本（不是 CSS 伪元素），点进去不清掉的话，
           用户一敲字就会接在「…做了什么」后面 */
        ed.addEventListener('focus', () => {
          const ph = ed.dataset.ph || '';
          if(ph && ed.textContent.trim() === ph){
            ed.textContent = '';
            ed.classList.remove('empty');
          }
        });
        ed.addEventListener('blur', () => {
          const field = ed.dataset.field;
          let v = ed.textContent.replace(/\u00a0/g, ' ').trim();
          /* 空字段显示的是占位字（data-ph），别把占位字当成用户输入存进去 */
          const ph = ed.dataset.ph || '';
          if(ph && v === ph){
            if(!c[field]) { redraw(); return; }
            v = '';                      /* 用户只把占位字留着：当作清空 */
          }
          if(v === (c[field] || '')){
            if(ph && !v) redraw();   /* 空着离开：把占位字放回去 */
            return;
          }
          c[field] = v;
          if(field === 'look'){
            /* 外形改了 = 换人。旧定妆图不再代表他，作废，出片时按新描述重画。
               不这么做的话，用户改了描述却看不出任何变化（图还是那张）。 */
            c.sheet = '';
          }
          if(field === 'name'){
            /* 改名可能就是「把并错的人拆开」：改完重新归并一次，
               名字不同了自然就不再是同一个人。这里只提示，不自动拆。 */
            c.aka = [];
          }
          /* 性别不是「显示字段」：它决定画成男还是女。
             改了性别，旧定妆图和英文外形都不再代表这个人 ——
             外形按新性别重写、定妆图作废、全片的脸要重画。 */
          const genderChanged = field === 'gender';
          if(genderChanged){
            c.sheet = '';
            markCastDirty('look');
          }
          markCastDirty(field);
          redraw();
          if(genderChanged){
            status('idle', `「${c.name || '这个人'}」改成${c.gender || '未填'}了 · 正在把外形描述一起改过来…`);
            syncLookGender(c);
          }else{
            status('idle', field === 'look'
              ? `「${c.name || '这个人'}」的外形改了 · 定妆图要重出，出片时自动画`
              : (field === 'note' || field === 'role')
                ? `「${c.name || '这个人'}」的${field === 'note' ? '简介' : '身份'}改好了 · 只影响显示，不用重出`
                : `「${c.name || '这个人'}」改好了 · 全片一起改`);
          }
        });
      });
      const reBtn = card.querySelector('[data-op=sheet]');
      if(reBtn) reBtn.onclick = () => remakeSheet(i, reBtn);
      const dropBtn = card.querySelector('[data-op=drop]');
      if(dropBtn) dropBtn.onclick = () => dropCast(i);
    });

    const addPlaceBtn = box.querySelector('[data-op=addplace]');
    if(addPlaceBtn) addPlaceBtn.onclick = () => openAddPlace(null);

    /* 场景卡：名字/描述/锚 都能改。改锚等于换了这处地方的画法，
       用到它的格子必须重出 —— 但别的格子不受影响。 */
    box.querySelectorAll('.place-card').forEach(card => {
      const i = Number(card.dataset.p);
      const p = C.places[i];
      if(!p) return;
      card.querySelectorAll('[contenteditable]').forEach(ed => {
        ed.addEventListener('keydown', ev => {
          if(ev.key === 'Enter' && !ev.shiftKey){ ev.preventDefault(); ed.blur(); }
        });
        ed.addEventListener('focus', () => {
          const ph = ed.dataset.ph || '';
          if(ph && ed.textContent.trim() === ph){
            ed.textContent = '';
            ed.classList.remove('empty');
          }
        });
        ed.addEventListener('blur', async () => {
          const field = ed.dataset.field;
          let v = ed.textContent.replace(/\u00a0/g, ' ').trim();
          const ph = ed.dataset.ph || '';
          if(ph && v === ph){
            if(!p[field]) { redraw(); return; }   /* 还是占位字：当没改 */
            v = '';
          }
          if(v === (p[field] || '')){
            if(ph && !v) redraw();
            return;
          }
          p[field] = v;
          if(field === 'anchor') p.anchorUser = true;   /* 他自己写的锚，别再自动改 */
          if(field === 'name'){
            /* 名字只影响显示（下拉里的那一项），画面一个字都不变 */
            redraw();
            status('idle', `「${p.name || '这处地方'}」改好了 · 每一格的下拉里一起改`);
            return;
          }
          /* 描述改了，锚还是旧那句 —— 让模型按新描述重写锚。
             不重写就会出现「我把描述改了，画面没动」：进 prompt 的是锚，不是描述。 */
          if(field === 'desc'){
            redraw();
            status('idle', `正在按新描述重写「${p.name || '这处地方'}」的场景锚…`);
            try{
              const r = await apiPost('/api/scene/anchor', {name: p.name, desc: v});
              if(r && r.anchor) p.anchor = r.anchor;
            }catch(e){
              status('warn', '场景锚没重写成功（描述已存下）· 可以在「场景锚」里手动改');
            }
          }
          markPlaceDirty(p.id);
          redraw();
          status('idle',
            `「${p.name || '这处地方'}」的${field === 'desc' ? '描述与场景锚' : '场景锚'}改了 · 用到它的格子要重出`);
        });
      });
      const dropBtn = card.querySelector('[data-op=dropplace]');
      if(dropBtn) dropBtn.onclick = () => dropPlace(i);
    });
  }

  /* 改场景锚 = 这一处地方的画法变了：只把用到它的格子标脏 */
  function markPlaceDirty(id){
    C.shots.forEach((s, i) => {
      if(s.scene === id) outdated(i, `「${(placeById(id) || {}).name || '这处地方'}」改了 · 这一格要重出`, {expand: false});
    });
  }

  /* 移出本片：只把这个人从这一片拿掉，已经做好的片子（快照）不受影响。
     一格不会因此「没人」就报错 —— 空镜本来就是允许的。 */
  function dropCast(i){
    const c = C.cast[i];
    if(!c) return;
    const used = castUseCount(c.id);
    C.cast.splice(i, 1);
    C.shots.forEach((s, k) => {
      if(!Array.isArray(s.cast) || !s.cast.includes(c.id)) return;
      s.cast = s.cast.filter(x => x !== c.id);
      outdated(k, '这一格少了一个人 · 要重出', {expand: false});   /* 人物锚变了，脸就变了 */
    });
    redraw();
    editBar();
    status('warn', `「${c.name || '这个人'}」已移出这一片`
      + (used ? `（${used} 格的出场一起清了，那些格子现在是空镜）` : ''));
  }

  /* 场景同理：移出这一片，用到它的格子退回「没定场景」，
     出片端会拿整片的 world 兜底，不会画崩。 */
  function dropPlace(i){
    const p = C.places[i];
    if(!p) return;
    const used = placeUseCount(p.id);
    C.places.splice(i, 1);
    C.shots.forEach((s, k) => {
      if(s.kind === 'photo' || s.scene !== p.id) return;
      s.scene = '';
      outdated(k, '这一格没有场景了 · 要重出', {expand: false});
    });
    redraw();
    editBar();
    status('warn', `「${p.name || '这处地方'}」已移出这一片`
      + (used ? `（${used} 格变回「没定场景」，出片时会用整片的氛围兜底）` : ''));
  }

  /* 改人物等于改画面，但不等于改全片：
     只有「外形」会进 prompt（脸变了，旧片段就废了）；
     改名字只是显示，画面一个字都不会变，不该骗用户重花一次钱。
     性别是个例外里的例外：它决定「画成男还是女」，
     改了性别却不重写外形，就会画出和界面写着的人对不上的图。 */
  function markCastDirty(field){
    if(field !== 'look') return;
    C.shots.forEach((s, i) => outdated(i, '人物外形改了 · 全片的脸都要重画', {expand: false}));
  }

  /* 按当前性别重写这个人的英文外形。silent=true 时不弹进度（点定妆图时内部用）。 */
  async function syncLookGender(c, opts){
    const o = opts || {};
    if(!c || !c.look) return false;
    if(!genderCode(c.gender)) return false;
    if(!lookContradicts(c.look, c.gender)) return false;   /* 已经不打架，别白花一次调用 */
    const oldLook = c.look;
    if(!o.silent) status('idle', `正在把「${c.name || '这个人'}」的外形改成${c.gender}…`);
    let next = '';
    try{
      const r = await apiPost('/api/character/look', {
        name: c.name || '主角', gender: c.gender || '', role: c.role || '',
        prev: oldLook, hint: (C.shots[0] || {}).desc || ''
      });
      next = (r && r.look) || '';
    }catch(e){ next = ''; }
    if(!next) next = regenderLook(oldLook, c.gender);       /* 模型没给：本地换词顶上 */
    c.look = next;
    if(!o.silent){
      redraw();
      status('warn',
        `「${c.name || '这个人'}」改成${c.gender}了 · 外形已按${c.gender}重写，旧定妆图作废`
        + ' —— 先点「出定妆图」，再重出用到他的段（脸变了，旧片要跟着换）');
    }
    return true;
  }

  /* 分镜一排完，就**自动**把每个人的定妆图画出来 —— 这是原定的流程：
     点一次「生成分镜脚本」，人物、场景、定妆图三样一起交到用户面前，
     而不是让人自己一张张去点「出定妆图」。
     已有定妆图的（重排沿用 / 库里复用）直接跳过，不重复花钱；
     一次最多同时画 3 张，和后端出片时的口径一致。
     sheetEpoch 防「画到一半又重新排分镜」：旧任务的结果绝不能贴到新人物卡上
     （V2-81 的同一类坑：重建之后旧回调必须自己作废）。 */
  let sheetEpoch = 0;

  /** 换了一版分镜：上一版还在后台画定妆图的任务全部作废（旧脸不能贴到新人身上）。 */
  function invalidateSheets(){ sheetEpoch++; }

  function paintFace(i, c){
    const face = document.querySelector(`#castBox .cast-card[data-i="${i}"] .cast-face`);
    if(!face || !c.sheet) return;
    face.classList.add('has', 'clickable');
    face.title = '点开看大图';
    face.innerHTML = `<img src="${media(c.sheet)}" alt="${escHtml(c.name || '')}" loading="lazy">`;
  }

  async function autoSheets(){
    const ep = ++sheetEpoch;
    if(!real()) return;
    /* 只画「有英文外形、还没有定妆图」的人。
       没外形的人画不出脸（后端也不知道画谁），留给用户点「出定妆图」时先补外形。 */
    const todo = C.cast.map((c, i) => ({c, i})).filter(x => x.c.look && !x.c.sheet);
    if(!todo.length) return;

    status('idle', `正在给 ${todo.length} 个人出定妆图（每人一张，全片都按这张脸画）…`);
    let next = 0, done = 0;
    const worker = async () => {
      while(next < todo.length){
        const job = todo[next++];
        try{
          const r = await apiPost('/api/sheet', {
            look: job.c.look || job.c.name || '',
            gender: job.c.gender || '',
            style: styleCanon(C.style)
          });
          if(ep !== sheetEpoch) return;          /* 分镜已经换了一版，这次结果作废 */
          if(r && r.sheet){
            job.c.sheet = r.sheet;
            /* 后端兜底改过词就把改后的收回来：界面和出片用同一句 */
            if(r.look && r.look !== job.c.look) job.c.look = r.look;
            paintFace(job.i, job.c);             /* 只换这一张脸，不整块重绘 */
          }
        }catch(e){
          /* 一个人没画出来不影响别人；出片时后端还会再试一次 */
          console.warn('[拾光机] 定妆图没出来：', job.c.name, e.message || e);
        }
        done++;
        if(ep === sheetEpoch && done < todo.length){
          status('idle', `定妆图 ${done}/${todo.length} 张画好了…`);
        }
      }
    };
    await Promise.all(Array.from({length: Math.min(3, todo.length)}, worker));
    if(ep !== sheetEpoch) return;
    status('idle',
      `人物、场景、定妆图都齐了 · 点句子就能改，改完点「创 作」`);
  }

  async function remakeSheet(i, btn){
    const c = C.cast[i];
    if(!c) return;
    if(!real()){ status('bad', '要连上百炼才能画定妆图'); return; }
    const old = btn.textContent;
    btn.disabled = true;
    btn.textContent = '正在画…';
    try{
      /* 有的角色从编剧那里回来时没有英文外形（模型漏了）。
         以前按钮直接置灰，用户只能干看着 —— 中文用户更没法自己写一句英文。
         现在点一下先补外形，再画。 */
      if(!c.look){
        btn.textContent = '写外形…';
        try{
          const r0 = await apiPost('/api/character/look', {
            name: c.name || '主角', gender: c.gender || '', role: c.role || '',
            hint: (C.shots[0] || {}).desc || ''
          });
          if(r0 && r0.look) c.look = r0.look;
          if(r0 && r0.note && !c.note) c.note = r0.note;
        }catch(e){ /* 补不出来就按名字硬画，总比不给按钮强 */ }
        redraw();
        btn = document.querySelector(`.cast-card[data-i="${i}"] [data-op=sheet]`) || btn;
        btn.textContent = '正在画…';
      }
      /* 点「出定妆图」之前先对齐性别：外形里若还写着 a young woman，
         画出来必然是女的 —— 用户改的性别就白改了（这正是他踩到的坑）。
         对齐一次（很便宜），再画。 */
      if(genderCode(c.gender) && lookContradicts(c.look, c.gender)){
        btn.textContent = '改外形…';
        await syncLookGender(c, {silent: true});
        btn = document.querySelector(`.cast-card[data-i="${i}"] [data-op=sheet]`) || btn;
        btn.textContent = '正在画…';
      }
      const r = await apiPost('/api/sheet', {
        look: c.look || c.name || '', gender: c.gender || '', style: styleCanon(C.style)
      });
      if(r && r.sheet){
        c.sheet = r.sheet;
        /* 后端兜底改过词的话，把改后的那句收回来，界面和出片用同一句 */
        if(r.look && r.look !== c.look) c.look = r.look;
        status('idle', `「${c.name || '这个人'}」的定妆图换好了 · 出片按这张画`);
      }else{
        status('warn', '定妆图没出来，先用文字描述出片');
      }
    }catch(e){
      status('bad', '定妆图没出来：' + String(e.message || e).slice(0, 80));
    }finally{
      btn.disabled = false;
      btn.textContent = old;
      redraw();
    }
  }

  /* 「＋ 加一个人」：编剧没认出来的人，用户自己补。
     外形那句英文交给模型写 —— 让用户写「a woman in her fifties…」不现实，
     没有这句就没有定妆图，脸也就稳不住。
     shotIndex 为 null 时只进片内人物表，不点亮任何格子。 */
  function openAddPerson(shotIndex){
    if(!real()){ status('bad', '要连上后端才能生成外形描述'); return; }
    const hint = shotIndex != null && C.shots[shotIndex] ? (C.shots[shotIndex].desc || '') : '';
    const mask = document.createElement('div');
    mask.className = 'en-mask';
    mask.innerHTML = `<div class="en-dialog ap-dialog">
      <h4>加一个人</h4>
      <p>名字就按日记里怎么称呼写。系统会写一句中文简介（说明这个人在这片子里做什么）和一句外形描述，出片时每一格都照它画 —— 同一张脸。</p>
      <label class="ap-lb">名字<input id="apName" maxlength="12" placeholder="我 / 妈妈 / 阿杰"></label>
      <div class="ap-row">
        <label class="ap-lb">性别<input id="apGender" maxlength="4" placeholder="女 / 男"></label>
        <label class="ap-lb">身份<input id="apRole" maxlength="10" placeholder="主角 / 妈妈 / 同事"></label>
      </div>
      <div class="en-msg" id="apMsg"></div>
      <div class="en-acts">
        <button class="ghost" data-op="close" type="button">取消</button>
        <button class="ok" data-op="ok" type="button">加进来</button>
      </div>
    </div>`;
    document.body.appendChild(mask);
    const q = sel => mask.querySelector(sel);
    const msg = t => { q('#apMsg').textContent = t || ''; };
    const close = () => { if(mask.parentNode) mask.parentNode.removeChild(mask); };
    mask.onclick = e => { if(e.target === mask) close(); };
    q('[data-op=close]').onclick = close;
    q('#apName').focus();
    const ok = q('[data-op=ok]');
    ok.onclick = async () => {
      const name = q('#apName').value.trim();
      const gender = q('#apGender').value.trim();
      const role = q('#apRole').value.trim();
      if(!name){ msg('先给他起个名字 —— 名字是这一片里认人的依据'); return; }
      if(C.cast.some(c => c.name === name)){ msg('这一片里已经有「' + name + '」了'); return; }
      ok.disabled = true; ok.textContent = '正在写外形…';
      msg('');
      try{
        const r = await apiPost('/api/character/look', {name, gender, role, hint});
        const c = {id: nextCastId(), name, gender, role,
                   look: r.look || '', sheet: '', aka: [],
                   note: r.note || [gender, role].filter(Boolean).join(' · ')};
        C.cast.push(c);
        if(shotIndex != null && C.shots[shotIndex]){
          const cur = Array.isArray(C.shots[shotIndex].cast) ? C.shots[shotIndex].cast : [];
          C.shots[shotIndex].cast = cur.concat([c.id]).slice(0, 3);
          /* 这一格多了一个人 = 画面里要多一张脸，必须重出。
             以前这里只在编辑态标脏：创作页出完片再往某格加人，那一段
             永远不会重画，用户看到的还是「没有这个人」的旧片子。 */
          outdated(shotIndex, '这一格新加了一个人 · 要重出');
        }
        close();
        redraw();
        status('idle', `「${name}」加进来了`
          + (shotIndex != null ? ' · 已经放进这一格' : ' · 想在哪个格出现，就点那一格的「＋」旁边那个名字'));
      }catch(e){
        ok.disabled = false; ok.textContent = '加进来';
        msg('外形没写出来：' + String(e.message || e).slice(0, 60));
      }
    };
  }

  /* 「＋ 加一个地点」：换地方不用去求别的片子，这一片里就能加。
     场景锚同样由模型写 —— 锚是 i2v 之后唯一留得住的东西，写虚了整格就散了。 */
  function openAddPlace(shotIndex){
    if(!real()){ status('bad', '要连上后端才能生成场景锚'); return; }
    const mask = document.createElement('div');
    mask.className = 'en-mask';
    mask.innerHTML = `<div class="en-dialog ap-dialog">
      <h4>加一个地方</h4>
      <p>写清楚「这是什么地方、什么时候」。系统会据此写一句场景锚（出片用），
        同一句锚，每一格画出来才是同一个地方。<br>
        在车里（大巴 / 缆车 / 火车）就写「坐在大巴里往窗外看」——
        只写「公路」的话，出片会画成没有人的公路空镜，看着像航拍。</p>
      <label class="ap-lb">名字<input id="apName" maxlength="16" placeholder="外婆家的厨房 / 回城的公交车"></label>
      <label class="ap-lb">描述<input id="apDesc" maxlength="60" placeholder="中午的厨房，灶上炖着汤（可不填）"></label>
      <div class="en-msg" id="apMsg"></div>
      <div class="en-acts">
        <button class="ghost" data-op="close" type="button">取消</button>
        <button class="ok" data-op="ok" type="button">加进来</button>
      </div>
    </div>`;
    document.body.appendChild(mask);
    const q = sel => mask.querySelector(sel);
    const msg = t => { q('#apMsg').textContent = t || ''; };
    const close = () => { if(mask.parentNode) mask.parentNode.removeChild(mask); };
    mask.onclick = e => { if(e.target === mask) close(); };
    q('[data-op=close]').onclick = close;
    q('#apName').focus();
    const ok = q('[data-op=ok]');
    ok.onclick = async () => {
      const name = q('#apName').value.trim();
      const desc = q('#apDesc').value.trim();
      if(!name){ msg('先给这个地方起个名字'); return; }
      if(C.places.some(p => p.name === name)){ msg('这一片里已经有「' + name + '」了'); return; }
      ok.disabled = true; ok.textContent = '正在写场景锚…';
      msg('');
      try{
        const r = await apiPost('/api/scene/anchor', {name, desc});
        const id = nextPlaceId();
        C.places.push({id, name, desc, anchor: r.anchor || desc || name});
        close();
        if(shotIndex == null){
          /* 从开头的「＋ 加一个地方」进来的：只进这份场景表，不绑任何一格 */
          redraw();
          status('idle', `「${name}」加进来了 · 去每一格的场景下拉里选它`);
        }else{
          if(D.setShotScene) D.setShotScene(shotIndex, id);
        }
      }catch(e){
        ok.disabled = false; ok.textContent = '加进来';
        msg('场景锚没写出来：' + String(e.message || e).slice(0, 60));
      }
    };
  }

  /* 走到这一格时，某处地方还没描述：拿这一格的描述补上并重写锚。
     补的是「用户自己写过的那一句」，比让模型凭空编一处地方稳。 */
  async function healPlaces(){
    let fixed = 0;
    for(const p of C.places){
      if(p.anchorUser) continue;
      if(String(p.desc || '').trim()) continue;
      const shot = C.shots.find(x => x.scene === p.id && String(x.desc || '').trim());
      if(!shot) continue;
      p.desc = String(shot.desc).trim();
      status('idle', `「${p.name || '这处地方'}」还没描述 · 正按第 ${C.shots.indexOf(shot) + 1} 格补上并重写场景锚…`);
      try{
        const r = await apiPost('/api/scene/anchor', {name: p.name, desc: p.desc, hint: p.desc});
        if(r && r.anchor){
          p.anchor = r.anchor;
          fixed++;
          /* 锚换了画面就换了：用到它的格子必须重出，否则「补好了」只停在文字上 */
          markPlaceDirty(p.id);
        }
      }catch(e){ /* 写不出来就沿用旧锚，不能让出片卡在这儿 */ }
    }
    if(fixed){
      redraw();
      status('idle', `补好了 ${fixed} 处地方的场景锚 · 用到的格子会按新地方重画`);
    }
    return fixed;
  }

  return {
    renderCastBox, openSheetViewer, invalidateSheets,
    markPlaceDirty, markCastDirty, dropCast, dropPlace,
    syncLookGender, autoSheets, remakeSheet,
    openAddPerson, openAddPlace, healPlaces
  };
}
