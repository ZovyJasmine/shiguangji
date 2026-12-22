/* create/style.js —— 风格库：3 档画风 + 日系动画下的两个光影包
   ------------------------------------------------------------
   这一块分两层：

   · **表与纯函数**（可直接 import）：STYLES / STYLE_HINTS / STYLE_ALIAS /
     LIGHT_ALIAS / styleCanon / lightCanon / lightsOf / recommendStyle / styleColor。
     全是「给个名字就能算出结果」，不碰 DOM、不碰状态，谁都能用 ——
     作品卡要配色、编辑态要还原老风格，都走这一层。

   · **界面**（createStyleUI(deps)）：风格格、光影行、推荐说明、折叠摘要。
     它要动「分镜要不要重排」「状态栏说什么」，那些是分镜与出片那边的事，
     所以用 deps 注入，本模块不反向依赖它们（与 features/* 的装配方式一致）。

   两条别名表必须和 backend 的 STYLE_ALIAS / LIGHT_ALIAS 同步：
   老作品存着已下线的风格名，不同步就会「一打开风格格一个都不亮」，
   用户一编辑被判成换了风格，整条重出 —— 白烧一遍钱。
   ------------------------------------------------------------ */

import { S } from '../core/store.js';
import { escHtml } from '../core/util.js';
import { plainTextOf } from '../data/diary.js';
import { C } from './state.js';

/* ===== 风格库（3 种，一行 3 格） =====
   从 10 种砍到 3 种，是实测结论不是拍脑袋：
   ① 吉卜力 / 新海诚 / 治愈淡彩 进 i2v 之后会塌成同一种日式动画（水彩质感和镜头光斑被丢掉），
      用户选了不同风格却看到一样的片子 —— 所以合成一档。
   ② 像素 / 黑白 / 蜡笔 这类脸不可辨，多镜头里「同一个人」直接崩。
   ③ 少女漫画自带碎花贴纸会进 i2v 乱动；美漫、国风淡彩、油画、胶片试过也出了样片，但没入选。
   现在这 3 档是「视频阶段还能分辨、且好看」的组合 ——
   每档除了笔触，还带一组该风格专属的场景要素，笔触被抹平时靠它拉开差异。
   推荐只负责「建议」，不负责「替你选」：进页面时一格都不选中，
   用户点了才算数，选完才解锁「生成分镜脚本」。 */
export const STYLES = [
  /* 日系动画底下的两个「光影包」：画风一样，差的是光。
     为什么不做成两个独立风格档 —— 实测这两者进 i2v 之后笔触会被抹成同一个东西，
     只有光线留得住。做成两档等于给用户一个兑现不了的承诺；
     做成同档内的光影选项，既区分得开，又不会让人误会「选了两种画风」。 */
  {name:'日系动画', color:'#9ECB8B', feat:'细线水彩·自然光', fit:'日常·治愈·家',
   lights:[
     {name:'暖光日常', feat:'室内暖光·午后静物', fit:'日常·平静·家'},
     {name:'逆光青春', feat:'门缝逆光·光斑浮尘', fit:'青春·想念·告别'}
   ]},
  {name:'3D卡通', color:'#E8A44C', feat:'立体圆润·暖边光', fit:'家庭·童年·温暖'},
  {name:'绘本手绘', color:'#F7A8B8', feat:'彩铅纸纹·绘本感', fit:'日记·独处·絮语'}
];

/* 关键词表只用来算「最配哪个」，不参与出片。
   命中一个词记 1 分（同一个词最多记 3 分），心情对上加 2 分，分最高的是推荐。
   日系动画合并了原来三档，词表最长，所以它天然会被推荐得更多 ——
   这符合产品定位（它是通用底子），其它两档靠专属场景词争取。 */
export const STYLE_HINTS = {
  '日系动画': {words:['回家','妈妈','奶奶','外婆','乡下','田野','散步','草地','做饭','午睡','猫','夏天','蝉','院子','雨','下雨','想念','思念','喜欢','青春','毕业','黄昏','天空','云','电车','恋爱','告白','异地','错过','失眠','累','疲惫','难过','哭','发呆','一个人','慢慢'], mood:['治愈','平静','心动','伤心','疲惫','心累']},
  '3D卡通': {words:['孩子','小孩','宝宝','童年','小时候','玩具','爸妈','爸爸','全家','生日','过年','团圆','抱','牵','第一次','长大'], mood:['治愈','兴奋']},
  '绘本手绘': {words:['日记','写','笔记','本子','信','信封','窗','清晨','读书','画','笔','翻开','页','安静'], mood:['平静','心累']}
};

/* 老作品里存着已下线的风格名（吉卜力 / 新海诚 / 像素风 …）。
   不做这层映射，历史作品一打开风格格一个都不亮，用户一编辑就会被判成
   「换了风格」而整条重出 —— 白烧一遍钱。必须和 backend 的 STYLE_ALIAS 同步。 */
export const STYLE_ALIAS = {
  '吉卜力':'日系动画', '新海诚':'日系动画', '治愈淡彩':'日系动画',
  '少女漫画':'日系动画', '蜡笔小新':'日系动画', '像素风':'日系动画',
  '黑白漫画':'日系动画', '美漫硬朗':'日系动画', '国风水墨':'日系动画',
  '大鱼海棠':'日系动画', '国风淡彩':'日系动画',
  /* 这两档试过、也出了样片但没进最终菜单，留着映射免得老数据打不开 */
  '油画厚涂':'日系动画', '胶片电影感':'日系动画'
};

/** 任何风格名 → 菜单里真实存在的三档之一（认不出来的一律落回日系动画）。 */
export function styleCanon(name){
  const k = String(name || '').trim();
  const mapped = STYLE_ALIAS[k] || k;
  return STYLES.some(s => s.name === mapped) ? mapped : '日系动画';
}

/* 老名字顺带记着它原来的光：「吉卜力」是暖光，「新海诚」是逆光。
   老作品重出时光能对上原来那部的调子，不用用户再选一次。
   必须和 backend 的 LIGHT_ALIAS 同步。 */
export const LIGHT_ALIAS = {
  '吉卜力':'暖光日常', '治愈淡彩':'暖光日常', '大鱼海棠':'暖光日常',
  '新海诚':'逆光青春', '少女漫画':'逆光青春', '油画厚涂':'逆光青春'
};

/** 任何光名（含老风格名）→ 两个光影包之一；认不出来返回 ''（= 不指定）。 */
export function lightCanon(name){
  const k = String(name || '').trim();
  const mapped = LIGHT_ALIAS[k] || k;
  return (mapped === '逆光青春') ? '逆光青春' : (mapped === '暖光日常' ? '暖光日常' : '');
}

/** 当前风格可用的光影包；没有就是空数组（3D卡通 / 绘本手绘 不走这套） */
export function lightsOf(style){
  const st = STYLES.find(x => x.name === styleCanon(style));
  return (st && st.lights) || [];
}

/** 作品卡封面用的主色（配色只跟画风走，老名字按别名归一）。 */
export function styleColor(name){
  const st = STYLES.find(x => x.name === styleCanon(name));
  return st ? st.color : '#9ECB8B';
}

/** 按日记正文 + 心情算「最配哪档」。只给建议：返回 {name, hits}，没提到就不硬推。 */
export function recommendStyle(text, mood){
  const t = String(text || '');
  let best = '', bestScore = 0, bestHit = [];
  STYLES.forEach(s => {
    const h = STYLE_HINTS[s.name] || {words: [], mood: []};
    let score = 0;
    const hit = [];
    h.words.forEach(w => {
      if(!w) return;
      let from = 0, c = 0;
      while(true){ const p = t.indexOf(w, from); if(p < 0) break; c++; from = p + w.length; }
      if(c){ score += Math.min(3, c); hit.push(w); }
    });
    if(h.mood && h.mood.indexOf(mood) >= 0) score += 2;
    if(score > bestScore){ bestScore = score; best = s.name; bestHit = hit.slice(0, 2); }
  });
  if(!best || bestScore < 1) return {name: '', hits: []};   /* 什么都没提就别硬推 */
  return {name: best, hits: bestHit};
}

/* ===== 界面层 =====
   deps（由装配处注入，本模块不 import 分镜/出片）：
     onStatus(kind, text)   —— 写状态栏
     renderShots()          —— 编辑态换了风格/光，要让每段挂上「待重出」
     createSubText()        —— 副标题文案（风格名会出现在里面）
     renderCreateMeta()     —— 顶部摘要（风格 · 光 · 秒数）
     refreshStaleChip()     —— 分镜标题「待重排」与生成按钮文案
     refreshScriptBtn()     —— 「生成分镜脚本」按钮两行字
   ------------------------------------------------------------ */
export function createStyleUI(deps){
  const D = deps || {};

  /* 推荐结果：只显示，永不写进 C.style */
  let recStyle = '';
  /* 折叠：null = 自动（有分镜就收起）；true/false = 用户手动点过，记住别翻回去 */
  let styleFoldUser = null;

  /* ---------- 折叠摘要 ----------
     排好分镜之后，这一块（三个风格格 + 光影 + 时长 + 生成按钮）就很少再用，
     却一直把分镜往下压四百像素。收成一行摘要：现在什么风格、几秒，点一下展开。 */
  function styleBriefHtml(){
    return `<span class="sb-main">${escHtml(C.style || '还没选风格')}</span>`
      + (C.light ? `<span class="sb-tag">${escHtml(C.light)}</span>` : '')
      + `<span class="sb-tag">${C.dur} 秒</span>`
      + `<span class="sb-hint">要换风格 / 改时长，点这里展开</span>`
      + `<button type="button" class="sb-open">换风格 ▾</button>`;
  }

  function syncStyleFold(){
    const box = document.getElementById('stylesBlock');
    if(!box) return;
    const folded = styleFoldUser === null ? (C.shots.length > 0) : !!styleFoldUser;
    box.classList.toggle('folded', folded);
    const brief = document.getElementById('styleBrief');
    if(brief) brief.innerHTML = styleBriefHtml();
    const btn = document.getElementById('styleFoldBtn');
    if(btn) btn.classList.toggle('hidden', folded);
  }

  /** 用户手动展开(true) / 收起(false)：记住这一次，之后自动折叠不再覆盖。 */
  function setFold(v){ styleFoldUser = v; }

  function renderStyleGrid(){
    const grid = document.getElementById('styleGrid');
    if(!grid) return;
    const r = recommendStyle(plainTextOf(S.selKey) || '', S.moods[S.selKey] || '');
    recStyle = r.name;
    grid.innerHTML = '';
    STYLES.forEach(s => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'style-cell' + (s.name === C.style ? ' on' : '');
      b.dataset.name = s.name;
      b.title = `${s.name} · ${s.feat} · 最配 ${s.fit}`;
      b.innerHTML = `<i class="st-dot" style="background:${s.color}"></i>`
        + `<span class="st-name">${s.name}</span>`
        + (s.name === recStyle ? '<em class="st-rec">荐</em>' : '');
      b.onclick = () => selectStyle(s.name);
      grid.appendChild(b);
    });
    renderLightRow();
    renderStyleRec(r);
    syncStyleFold();
  }

  /* 光影包一行：只在当前风格有 lights 时才出现。
     没选风格 / 选了 3D卡通、绘本手绘时整行隐藏 —— 这两档有自己的打光，不叠加。 */
  function renderLightRow(){
    const box = document.getElementById('lightRow');
    if(!box) return;
    const lights = lightsOf(C.style);
    if(!lights.length){ box.innerHTML = ''; box.style.display = 'none'; return; }
    box.style.display = 'flex';
    box.innerHTML = '<span class="light-lb">光线</span>';
    lights.forEach(l => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'light-chip' + (l.name === C.light ? ' on' : '');
      b.dataset.light = l.name;
      b.title = `${l.name} · ${l.feat} · 最配 ${l.fit}`;
      b.innerHTML = `<b>${l.name}</b><span>${l.feat}</span>`;
      b.onclick = () => selectLight(l.name);
      box.appendChild(b);
    });
  }

  function selectLight(name){
    C.light = name;
    document.querySelectorAll('.light-chip').forEach(el => {
      el.classList.toggle('on', el.dataset.light === name);
    });
    if(D.refreshStaleChip) D.refreshStaleChip();
    /* 光和画风是同一类事：画面变了，已经出好的段就对不上。
       口径和换风格一致，不然用户会以为「只改了光，应该不用重出」。 */
    if(C.editFrom){
      if(name && name !== C.light0){
        C.shots.forEach(s => { s.dirty = true; });
        if(D.renderShots) D.renderShots();
        if(D.onStatus) D.onStatus('warn', `光线换成「${name}」· 画面全变，${C.shots.length} 段都得重出`);
      }else if(name === C.light0){
        if(D.onStatus) D.onStatus('idle', '光线没变 · 改哪段就只重出哪段');
      }
      return;
    }
    if(D.onStatus) D.onStatus('idle', `光线选好了：${name} · 这一版全片都按这个光照来`);
  }

  function renderStyleRec(r){
    const box = document.getElementById('styleRec');
    if(!box) return;
    r = r || recommendStyle(plainTextOf(S.selKey) || '', S.moods[S.selKey] || '');
    const st = STYLES.find(x => x.name === recStyle);
    const mood = S.moods[S.selKey] || '未标记';
    const why = r.hits.length ? `日记里写到「${r.hits.join('」「')}」` : `今天心情是「${mood}」`;
    if(C.style){
      box.innerHTML = `已选 <b>${escHtml(C.style)}</b>。`
        + (recStyle && recStyle !== C.style ? `${why}，本来最配 <b>${recStyle}</b> —— 不合适就换回去。` : '风格只影响画面调子，分镜还是按你的日记排。');
    }else if(recStyle){
      box.innerHTML = `${why}，最配 <b>${recStyle}</b>`
        + (st ? ` · ${st.fit}` : '') + ` —— <span class="rec-new">点它选中</span>，也可以自己挑。`;
    }else{
      box.innerHTML = '日记里没提到明显的场景，按感觉挑一个吧 —— 风格只影响画面调子，不改变你写的事。';
    }
    if(D.refreshScriptBtn) D.refreshScriptBtn();
  }

  function selectStyle(name){
    C.style = name;
    document.querySelectorAll('.style-cell').forEach(el => {
      el.classList.toggle('on', el.dataset.name === name);
    });
    /* 换风格时把光一起处理掉：
       - 切到有光影包的档（日系动画）：没选过就默认暖光日常
       - 切到没有光影包的档（3D卡通 / 绘本手绘）：清空，不给假选项 */
    const ls = lightsOf(name);
    if(ls.length){
      if(!ls.some(l => l.name === C.light)) C.light = ls[0].name;
    }else{
      C.light = '';
    }
    renderLightRow();
    renderStyleRec();
    if(D.refreshStaleChip) D.refreshStaleChip();
    const sub = document.getElementById('createSub');
    if(sub && D.createSubText) sub.textContent = D.createSubText();
    if(D.renderCreateMeta) D.renderCreateMeta();
    /* 编辑态：换风格 = 画风变了，旧段全都对不上，得整条重出。
       这一步必须显式告诉用户，否则他会以为只重出改过的那一段。 */
    if(C.editFrom){
      const styleChanged = name !== C.style0;
      const lightChanged = C.light !== C.light0;
      if(styleChanged || lightChanged){
        C.shots.forEach(s => { s.dirty = true; });
        if(D.renderShots) D.renderShots();
        const what = styleChanged ? `风格换成「${name}」` : `光线换成「${C.light}」`;
        if(D.onStatus) D.onStatus('warn', `${what} · 画面变了，${C.shots.length} 段都得重出`);
      }else{
        if(D.onStatus) D.onStatus('idle', '风格没变 · 改哪段就只重出哪段');
      }
      return;
    }
    if(D.onStatus) D.onStatus('idle', C.shots.length
      ? `风格换成「${name}」· 分镜要按新风格重排，点「按新风格重新生成 ↺」`
      : `风格选好了：${name} · 接着选时长，点「生成分镜脚本」`);
  }

  return {
    renderStyleGrid, renderLightRow, renderStyleRec,
    selectStyle, selectLight, syncStyleFold, setFold,
    /** 当前推荐（只读，给别处想引用一下「荐」的场合） */
    get recommended(){ return recStyle; }
  };
}
