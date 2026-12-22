/* 拾光机 · 前端主脚本（legacy）
   从 index.html 内联脚本抽出，2026-11-25；2026-12-01 改名为 legacy.js 并转为 ES module。

   ★ 这是「待拆」的单体文件：230 余个函数、60 多个散落的 let，尽量别在这里加新东西。
     新代码写在 js/core/*（工具/交互/请求/状态）、js/features/*（页面与区块）
     与 js/create/*（创作页）里，需要的旧入口从文件末尾的 window.__SGJ 桥取。

   ★ 因为已转成 module，本文件运行在**严格模式**下：
     · 不能再给未声明的变量赋值（写 `x = 1` 不声明会直接抛错）；
     · 顶层 function 声明不再挂到 window 上 —— 本文件里所有事件都用
       addEventListener / onclick 属性赋值绑定，没有依赖全局函数的内联 onclick，
       所以这条不影响（2026-12-01 已扫描确认）。
     · 本文件不再有「脚本级全局作用域」：顶层 const/let 是模块作用域。 */

  /* 已经从本文件搬走的部分（每搬一块，这里多一行、下面少一段）：
     core/util.js —— 日期换算 / pad2 / 转义 / 字数 / 媒体地址
     core/dom.js  —— 确认框 / 轻提示 / 复制 / 取元素
     core/api.js  —— API_BASE 与全部 HTTP 请求（http / json / send / apiPost）
     core/store.js —— 导航/视图状态（S.view / S.worksTab / S.workId / S.seg …）
     features/media/ —— 上传（照片/语音/视频）· 光标插入 · 转文字（S6 第一刀）
     features/home-editor.js —— 首页「直接写」编辑器（S7）
     create/state.js —— 创作页状态 C；create/bgm.js 配乐行；create/estimate.js 估时长
     create/style.js —— 风格表 / 词表 / 旧名归一 / 光影包 / 风格区界面（S7）
     create/slide-board.js —— 分屏列表 / 改字 / 增删移 / 拖拽 / 单步撤销（S7） */
  import {
    pad2, dateKey, isDateKey, keyToDate, monthDays,
    mdLabel, mdLabelY, TODAY, TODAY_KEY, WEEK_CN, MOOD_COLORS, escHtml, photoSrc, diaryWordCount
  } from './core/util.js';
  import { askConfirm, noteGlobal, copyPlain } from './core/dom.js';
  import { API_BASE, http, send, apiPost } from './core/api.js';
  import { S } from './core/store.js';
  import { openSharePanel, fetchShare } from './features/share.js';
  import { openSettingsPanel } from './features/settings.js';
  import { createCalendar } from './features/calendar.js';
  import { createBook } from './features/diarybook.js';
  import { createDetail } from './features/detail.js';
  import { createHomeEditor } from './features/home-editor.js';
  import { createQueuePage } from './features/queue-page.js';
  import { C } from './create/state.js';
  import {
    styleCanon, lightCanon, lightsOf, styleColor, createStyleUI
  } from './create/style.js';
  import { createSlideBoard } from './create/slide-board.js';
  import { castById, placeById, createCastScene } from './create/cast.js';
  import { bgmNorm, renderBgmRow, stopBgmPreview } from './create/bgm.js';
  import { mergeSplitSentences, estimateSlideSec, updateAiNote, refreshEstimate } from './create/estimate.js';
  import { uploadMedia } from './features/media/upload.js';
  import { transcribe } from './features/media/transcribe.js';
  import { createRecorder } from './features/media/recorder.js';
  import {
    blockHasContent, blocksPlainText, blocksSig,
    readBlocks, editBlocks, blocksOf, plainTextOf, textOf, dayHasContent,
    hasEntry, pruneEmptyDays, persistLocal, serializeDiary
  } from './data/diary.js';
  import { cleanRichHtml, htmlToText, normalizeText, hasRichMarkup, richHtmlOf, setBlockRich } from './data/rich.js';

  /* 制作队列页：独立的「看 / 停 / 重试 / 删记录」视图。
     它只调 /api/queue/*，不碰创作页的分镜与胶囊；这里传进去的都是跨页面的动作。 */
  const QUEUE = createQueuePage({
    switchView: (v) => switchView(v),
    openCreateFor: (day, jobId) => {
      if(day && day !== S.selKey) selectKey(day);
      if(jobId) openCreateWithJob(jobId);
      else switchView('create');
    },
    openWorkById: (id) => {
      if(findWork(id)) openWork(id);
      else switchView('works');
    },
    canCreate: () => dayHasContent(S.selKey)
  });


  /* 兜底：初始化若抛错，顶部显示红条，避免「按钮全都点不动」但无任何提示。
     注意排除「资源加载失败」：<img>/<video> 的 src 打不开也会冒到这里（捕获阶段），
     但这类事件有 target、没有 message。作品页一屏七八张图，缺一张就弹「页面脚本出错」
     会把人吓走 —— 那不是脚本的错。 */
  window.addEventListener('error', ev => {
    try{
      if(ev.target && ev.target !== window && !ev.message) return;
      let bar = document.getElementById('errBar');
      if(!bar){
        bar = document.createElement('div');
        bar.id = 'errBar';
        bar.style.cssText = 'position:fixed;left:0;right:0;top:0;z-index:9999;padding:10px 44px 10px 14px;'
          + 'background:#C0392B;color:#fff;font:12px/1.5 system-ui,sans-serif;word-break:break-all;';
        const x = document.createElement('button');
        x.textContent = '×';
        x.style.cssText = 'position:absolute;right:8px;top:6px;border:0;background:none;color:#fff;font-size:18px;cursor:pointer;';
        x.onclick = () => bar.remove();
        bar.appendChild(document.createElement('span'));
        bar.appendChild(x);
        document.documentElement.appendChild(bar);
      }
      bar.firstChild.textContent = '页面脚本出错（功能会失效）：' + (ev.message || ev.error) + ' @' + (ev.lineno || '') + ':' + (ev.colno || '');
      console.error('[拾光机] 未捕获错误', ev.error || ev.message);
    }catch(e){}
  }, true);

  /* ===== 心情数据（手绘表情） ===== */
  const MOODS = {
    '心累':{color:'#B8A894',face:'<circle cx="15" cy="16" r="3.4" fill="#2D2A26"/><circle cx="37" cy="16" r="3.4" fill="#2D2A26"/><path d="M9 8 q6 -4 12 0" stroke="#2D2A26" stroke-width="2.4" fill="none" stroke-linecap="round"/><path d="M31 8 q6 -4 12 0" stroke="#2D2A26" stroke-width="2.4" fill="none" stroke-linecap="round"/><path d="M16 32 q10 4 20 -2" stroke="#2D2A26" stroke-width="2.6" fill="none" stroke-linecap="round"/><path d="M43 10 q5 7 0 11 q-4 -5 0 -11" fill="#7FC4E0" stroke="#2D2A26" stroke-width="1.6"/>'},
    '生气':{color:'#E85D4A',face:'<path d="M9 11 l10 5" stroke="#2D2A26" stroke-width="2.6" stroke-linecap="round"/><path d="M43 11 l-10 5" stroke="#2D2A26" stroke-width="2.6" stroke-linecap="round"/><circle cx="16" cy="21" r="3.2" fill="#2D2A26"/><circle cx="36" cy="21" r="3.2" fill="#2D2A26"/><path d="M16 34 q8 -6 20 0" stroke="#2D2A26" stroke-width="2.6" fill="none" stroke-linecap="round"/><path d="M45 4 l4 4 m0 -4 l-4 4" stroke="#2D2A26" stroke-width="2.2" stroke-linecap="round"/>'},
    '兴奋':{color:'#F5C842',face:'<path d="M10 18 q5 -7 11 0" stroke="#2D2A26" stroke-width="2.6" fill="none" stroke-linecap="round"/><path d="M31 18 q5 -7 11 0" stroke="#2D2A26" stroke-width="2.6" fill="none" stroke-linecap="round"/><ellipse cx="26" cy="30" rx="8" ry="7" fill="#2D2A26"/><path d="M46 6 l2 5 5 2 -5 2 -2 5 -2 -5 -5 -2 5 -2 z" fill="#F4B942" stroke="#2D2A26" stroke-width="1.5"/>'},
    '烦躁':{color:'#8B8FC7',face:'<path d="M11 16 h9 M32 16 h9" stroke="#2D2A26" stroke-width="2.6" stroke-linecap="round"/><path d="M11 20 h6 M34 20 h6" stroke="#2D2A26" stroke-width="2" stroke-linecap="round"/><path d="M15 32 q5 4 10 0 q5 -4 10 0" stroke="#2D2A26" stroke-width="2.4" fill="none" stroke-linecap="round"/><path d="M6 4 q4 5 1 9 M10 2 q4 5 1 9" stroke="#2D2A26" stroke-width="2" fill="none" stroke-linecap="round"/>'},
    '心动':{color:'#F58FB1',face:'<path d="M16 12 c-3 -5 -11 -2 -8 4 c2 4 8 6 8 6 c0 0 6 -2 8 -6 c3 -6 -5 -9 -8 -4z" fill="#E85D4A" stroke="#2D2A26" stroke-width="1.6"/><path d="M36 12 c-3 -5 -11 -2 -8 4 c2 4 8 6 8 6 c0 0 6 -2 8 -6 c3 -6 -5 -9 -8 -4z" fill="#E85D4A" stroke="#2D2A26" stroke-width="1.6"/><path d="M16 30 q9 8 20 0" stroke="#2D2A26" stroke-width="2.6" fill="none" stroke-linecap="round"/>'},
    '平静':{color:'#93C57C',face:'<path d="M11 17 h9 M32 17 h9" stroke="#2D2A26" stroke-width="2.6" stroke-linecap="round"/><path d="M18 31 h16" stroke="#2D2A26" stroke-width="2.6" stroke-linecap="round"/>'},
    '开心':{color:'#F2A65E',face:'<path d="M10 17 q5 -7 11 0" stroke="#2D2A26" stroke-width="2.6" fill="none" stroke-linecap="round"/><path d="M31 17 q5 -7 11 0" stroke="#2D2A26" stroke-width="2.6" fill="none" stroke-linecap="round"/><path d="M14 28 q11 10 24 0 q-11 4 -24 0" fill="#2D2A26"/><circle cx="9" cy="26" r="3" fill="#F7A8B8" opacity=".9"/><circle cx="43" cy="26" r="3" fill="#F7A8B8" opacity=".9"/>'},
    '伤心':{color:'#8FC3E8',face:'<path d="M10 15 q5 5 11 0" stroke="#2D2A26" stroke-width="2.6" fill="none" stroke-linecap="round"/><path d="M31 15 q5 5 11 0" stroke="#2D2A26" stroke-width="2.6" fill="none" stroke-linecap="round"/><path d="M17 33 q9 -5 18 1" stroke="#2D2A26" stroke-width="2.6" fill="none" stroke-linecap="round"/><path d="M14 20 q4 8 0 12 q-4 -5 0 -12" fill="#7FC4E0" stroke="#2D2A26" stroke-width="1.5"/><path d="M38 20 q4 8 0 12 q-4 -5 0 -12" fill="#7FC4E0" stroke="#2D2A26" stroke-width="1.5"/>'}
  };
  const MOOD_LIST = ['心累','生气','兴奋','烦躁','自定义','心动','平静','开心','伤心'];

  /* ===== 日历 + 心情标记 =====
     这里以前写死了「十一月 2026」「今天 = 5 号」和 11.3 / 11.4 两条示例，
     换台机器、换个月就全对不上。现在只认真实日期，三个量推一切：

       TODAY     今天（Date，取零点，便于比较）
       S.calYM     左栏正在看哪个月 {y, m}（m 从 0 开始，和 Date 一致）
       S.selKey    当前选中哪天，存储键统一 'YYYY-MM-DD'

     用「年月日」当键还有一个好处：跨月不会串。以前只存「几号」，
     10 月的 5 号和 11 月的 5 号在库里是同一条记录。 */
  /* WEEK_CN 在 core/util.js（日历与本页共用一份） */
  /* 月份名只在日历里用，跟着 calendar.js 走了 */
  /* MOOD_COLORS 在 core/util.js（日历 / 最近列表 / 心情徽章共用一份） */

  /* 日期工具 +「今天」已搬到 core/util.js（见文件头的 import）。
     下面只留本文件自己的状态：日历翻到哪个月、选中哪天、每天的心情。 */
  /* 日历月份与选中那天都搬进 core/store.js（S.calYM / S.selKey）：
     features/calendar.js 要读写它们，留在闭包里就只能靠 window 传值。 */
  S.selKey = TODAY_KEY;
  /* 心情标签在 S.moods（core/store.js）：'YYYY-MM-DD' → 心情名 */

  /* ===== 「这篇算不算日记」的唯一开关 =====
     S.saved 里有的日期才是日记本里的一篇；只写了几句没点「保存日记」的，
     只是这一天的草稿，日历不长绿点、日记本里也没有它。

     以前没有这一层，「blocks 里有内容」就等于「有日记」，于是：
     点开某天、看一条作品（会顺手读那天的素材），只要任何一个保存动作路过，
     那天就凭空多出一篇空日记 —— 用户原话是「点一个视频预览都会创建日记」。
     把「有没有内容」和「算不算一篇」拆开，这类副作用就没了。 */
  /* 「已保存名单」在 S.saved（core/store.js）：只有里面的日期才算一篇日记 */

  function faceSvg(mood){
    const alias = {'治愈':'开心','疲惫':'心累','燃':'兴奋','难过':'伤心'};
    const key = MOODS[mood] ? mood : (alias[mood] || '平静');
    return MOODS[key].face;
  }

  /* ---------- 左栏：日历头 / 月历 / 本月进度 / 最近 / 去年今天 ----------
     整块搬进 features/calendar.js（createCalendar）。下面这层同名包装是为了
     让全站 70 多处调用点一行都不用改；包装体只有一行转发，不再有第二份实现。 */
  const CAL = createCalendar({
    daysEl: document.getElementById('days'),
    weekCn: WEEK_CN,
    moodColors: MOOD_COLORS,
    faceSvg: (m) => faceSvg(m),
    openMood: (k) => openMood(k),
    toast: (msg) => noteGlobal(msg),
    onSelect: () => renderDiary()        /* 选中那天之后，正文由首页编辑器重画 */
  });
  function renderCalHead(){ return CAL.renderCalHead(); }
  function renderMonthProgress(){ return CAL.renderMonthProgress(); }
  function renderDays(){ return CAL.renderDays(); }
  function renderTopDate(){ return CAL.renderTopDate(); }
  function renderLastYear(){ return CAL.renderLastYear(); }
  function renderRecents(){ return CAL.renderRecents(); }
  function selectKey(k){ return CAL.selectKey(k); }
  function shiftMonth(delta){ return CAL.shiftMonth(delta); }
  function entryKeys(){ return CAL.entryKeys(); }
  function recentKeys(limit){ return CAL.recentKeys(limit); }
  function monthPicked(y, m){ return CAL.monthPicked(y, m); }
  function warnFuture(date){ return CAL.warnFuture(date); }

  /* ===== 日记本：按日期存档，可编辑 ===== */
  /* 不再预置示例日记。以前这里写死 3 号 / 4 号 / 5 号三段文案，
     首次打开会被当成「你写过的记录」，还会跟着上迁进数据库——
     日历上凭空多出几天，正是要清掉的那种假数据。现在没有就是空的。 */
  /* 纯文本视图 S.diaries · 更老存档的日期→照片数组 S.photos（都在 core/store.js） */
  /* 日记正文 = 有序块序列（文字与照片混排，照片插在哪句话后面，成片里就在哪一屏出现） */
  /* 有序块序列在 S.blocks（core/store.js）：文字与照片混排，运行时唯一状态 */

  /* 旧存档的键是「几号」（3、5），没有年月。现在统一成 2026-11-05：
     数字键只能属于它当时的那个月，就地按当月还原；认不出的键直接丢，别污染数据。 */
  function migrateDayKeys(src){
    const out = {};
    Object.keys(src || {}).forEach(k => {
      if(isDateKey(k)){ out[k] = src[k]; return; }
      const n = Number(k);
      if(!Number.isFinite(n) || n < 1) return;
      if(n > monthDays(TODAY.getFullYear(), TODAY.getMonth())) return;
      out[dateKey(new Date(TODAY.getFullYear(), TODAY.getMonth(), n))] = src[k];
    });
    return out;
  }

  try{
    S.diaries = migrateDayKeys(JSON.parse(localStorage.getItem('sgj_diaries') || '{}'));
    S.photos = migrateDayKeys(JSON.parse(localStorage.getItem('sgj_photos') || '{}'));
    S.blocks = migrateDayKeys(JSON.parse(localStorage.getItem('sgj_blocks') || '{}'));
    Object.assign(S.moods, migrateDayKeys(JSON.parse(localStorage.getItem('sgj_moods') || '{}')));
  }catch(e){}
  /* 未来的存档丢掉：那是改过系统时间留下的，留着会跟「还没到」打架 */
  [S.diaries, S.photos, S.blocks, S.moods].forEach(o => {
    Object.keys(o).forEach(k => { if(!isDateKey(k) || k > TODAY_KEY) delete o[k]; });
  });

  /* blockHasContent 已搬到 data/diary.js（纯规则，import 同名，调用点零改动）。
     它仍然只有一份定义：文字看字数，照片/录音/视频看地址 ——
     五处「这天是不是一篇日记」的判断都指向它，少改一处就是丢数据
     （v2.1 方案 §2.1：纯语音日记被判空、重启被清掉的那张表）。 */

  /* 老存档没有「保存过哪些天」这份名单，把它们一律当成已保存 ——
     否则升级一刷新，用户的日记本会突然空掉。
     新格式（sgj_saved 存在）就只认名单，草稿不会被误封成日记。 */
  (function initSaved(){
    let raw = null;
    try{ raw = localStorage.getItem('sgj_saved'); }catch(e){}
    if(raw !== null){
      try{
        (JSON.parse(raw) || []).forEach(k => { if(isDateKey(k)) S.saved.add(k); });
      }catch(e){}
      return;
    }
    Object.keys(S.blocks).forEach(k => {
      if((S.blocks[k] || []).some(blockHasContent)) S.saved.add(k);
    });
    /* 只有心情没有正文的日子以前也算一篇（日记本里能点开），一并保留 */
    Object.keys(S.moods).forEach(k => { if(isDateKey(k)) S.saved.add(k); });
    Object.keys(S.diaries).forEach(k => { if(String(S.diaries[k] || '').trim()) S.saved.add(k); });
    try{ localStorage.setItem('sgj_saved', JSON.stringify([...S.saved])); }catch(e){}
  })();

  /* 块读写与判定全在 data/diary.js：readBlocks（只读）/ editBlocks（改前取真数组）/
     blocksOf / plainTextOf / textOf / dayHasContent / hasEntry / pruneEmptyDays /
     persistLocal —— 它们直接读写 store 的 S.blocks，import 同名，调用点零改动。

     下面留的是**编排与界面**：saveBlocks 决定「要不要推服务端」，
     paintSaveState 决定按钮长什么样，这两件事不属于数据层。 */

  /* 内容变了（打字、粘图、拖照片、创作页改分屏）都走这里。
     已保存的日记：改动直接跟着同步（改一个字不用再点一次保存）。
     还没保存的：只是草稿，按钮亮起来等用户点「保存日记」。 */
  function saveBlocks(){
    persistLocal();
    if(S.saved.has(S.selKey)){
      if(dayHasContent(S.selKey) || S.moods[S.selKey]) scheduleDiaryPush(S.selKey);
      else deleteDiaryRemote(S.selKey);        /* 清空 = 不留空行 */
    }
    paintSaveState();
  }
  function saveMoods(){
    try{ localStorage.setItem('sgj_moods', JSON.stringify(S.moods)); }catch(e){}
  }

  /* 「保存日记」按钮的状态机。用户该看到的只有三句话之一：
       空着    → 先写点什么
       有草稿  → 还没保存，存下来才会进日记本
       已保存  → 已经在日记本里，之后改动自动跟着存 */
  function paintSaveState(){
    const btn = document.getElementById('btnSaveDiary');
    const st = document.getElementById('saveState');
    if(!btn || !st) return;
    const has = dayHasContent(S.selKey) || !!S.moods[S.selKey];
    const saved = S.saved.has(S.selKey);
    btn.classList.toggle('on', has && !saved);
    btn.disabled = !has || saved;
    if(!has){
      btn.textContent = '保存日记';
      st.textContent = '写点字、加张照片，或标个心情';
      st.className = 'save-state';
    }else if(!saved){
      btn.textContent = '保存日记';
      st.textContent = '还没保存 · 存下来才会进日记本';
      st.className = 'save-state warn';
    }else{
      btn.textContent = '已保存';
      st.textContent = '这篇已经在日记本里 · 改动会自动跟着存';
      st.className = 'save-state ok';
    }
  }

  /* 显式保存 —— 这一刻才是「日记产生」。
     文字、照片、录音、视频、心情都算内容，任一样有就能存；全空就不让存。
     S.diaries 只收文字：音视频不是文本，不进纯文本视图。 */
  function saveDiaryNow(){
    const k = S.selKey;
    const blocks = serializeDiary().filter(blockHasContent);
    S.blocks[k] = blocks;
    S.diaries[k] = blocksPlainText(blocks);      /* 与 readBlocks 的推导同一份规则 */
    if(!blocks.length && !S.moods[k]){
      noteGlobal('这一天还是空的 —— 写两句、加张照片，或标个心情再存');
      paintSaveState();
      return;
    }
    S.saved.add(k);
    persistLocal();
    pushDiaryNow(k);              /* 「已保存」必须当场落到服务端，不能等 700ms 防抖 */
    paintSaveState();
    renderDays(); renderRecents(); renderLastYear(); updateDiaryMeta();
    noteGlobal(`已保存 ${mdLabel(k)} 的日记`);
  }

  /* ============================================================
     与服务端同步（SQLite）
     ------------------------------------------------------------
     数据源已从 localStorage 搬到后端（backend/db.py）。但本文件里的内存对象
     （S.diaries / S.blocks / WORKS / S.moods）仍是运行时唯一状态——所有渲染函数
     都读它们，改它们就等于改界面。所以要同步的只是「内存 → 后端」这一个方向。

     策略三句话：
       ① 启动时 GET /api/data 覆盖内存态（服务端有数据时）
       ② 服务端是空库时，把页面当前内容（含旧 localStorage）一次性上迁
       ③ 后端不可用时静默退回纯本地，演示模式照常能用

     注意：API_BASE 现在由 core/api.js 提供（模块 import 绑定，不会踩 TDZ）。
     但下面这些同步函数仍只应在初始化完成后调用 —— 它们要读 S.blocks/WORKS 等
     内存态，那些 let 在本文件里，过早执行拿到的是空值。
     ============================================================ */
  let dataServerOK = false;        /* 启动探测结果：false 时不再往后端写，避免刷失败请求 */
  let bootSyncSettled = false;     /* 启动同步跑过一次之后才允许 checkAPI 里补同步，避免双重拉取 */
  let diaryPushTimer = null;
  let diaryPushFails = 0;      /* 连续失败几次（推到第 3 次才降级成本地模式） */
  let worksPushTimer = null;

  /* 把某一天的块序列与心情推给后端（防抖 700ms，打字时不至于每键一请求）。
     日期就是键本身（2026-11-05），不用再拼「几号」。
     注意：「保存日记」这种明确动作不能走防抖 —— 见 pushDiaryNow()。 */
  let diaryPushDay = '';
  function scheduleDiaryPush(day){
    if(!dataServerOK) return;
    diaryPushDay = day;
    clearTimeout(diaryPushTimer);
    diaryPushTimer = setTimeout(flushDiaryPush, 700);
  }

  /* 立刻把待推的那一天发出去。
     用户点「保存日记」/标完心情/挪完日期之后，按钮已经写着「已保存」了；
     如果这时刷新或关页面，700ms 那一下永远不会来，服务端就没有这一篇，
     下次启动用服务端数据覆盖本地 = 刚保存的东西凭空消失。
     所以「用户以为已经完成」的动作一律即时推送。 */
  function flushDiaryPush(){
    clearTimeout(diaryPushTimer);
    diaryPushTimer = null;
    const day = diaryPushDay;
    diaryPushDay = '';
    if(!dataServerOK || !isDateKey(day)) return Promise.resolve();
    return send('/api/diary/' + encodeURIComponent(day), {
      method: 'PUT',
      body: {
        blocks: S.blocks[day] || [],
        mood: S.moods[day] || null
      }
    }).then(r => {
        diaryPushFails = 0;            /* 这一次成功了，失败计数归零 */
        return r;
    }).catch(e => {
        /* 一次网络抖动不该让整个会话都停止落库（后端重启、切 Wi-Fi、电脑休眠都算）。
           以前这里直接把 dataServerOK 置 false —— 之后所有保存都只写 localStorage，
           用户一刷新，「刚加的录音/视频」就被服务端数据盖掉，看起来就是「东西不见了」。
           现在先自动重推 2 次；连续 3 次都失败才降级成本地模式，并把话说清楚。 */
        diaryPushFails += 1;
        console.warn(`日记保存到服务端失败（第 ${diaryPushFails} 次）：`, e.message);
        if(diaryPushFails < 3){
          clearTimeout(diaryPushTimer);
          diaryPushTimer = setTimeout(() => pushDiaryNow(day), 2000);
          return;
        }
        diaryPushFails = 0;
        dataServerOK = false;
        noteGlobal('服务端暂时连不上 · 这段改动只存在本机，连上之前别刷新页面');
      });
  }
  function pushDiaryNow(day){
    diaryPushDay = day;
    return flushDiaryPush();
  }

  /* 作品整表推送（数据量小，整表替换比增量 diff 简单也不容易丢）。
     默认防抖 400ms；但「删掉一条」「收到一条新片」这种明确动作必须走 pushWorksNow：
     否则界面已经说「已删除」，用户随手一刷新，启动同步又把那条搬回来 —— 
     和日记的「保存按钮说谎」（V2-71）是同一类坑，只是换了个表。 */
  function scheduleWorksPush(){
    if(!dataServerOK) return;
    clearTimeout(worksPushTimer);
    worksPushTimer = setTimeout(pushWorksNow, 400);
  }
  function pushWorksNow(){
    clearTimeout(worksPushTimer);
    worksPushTimer = null;
    if(!dataServerOK) return Promise.resolve();
    return send('/api/works', {
      method: 'PUT',
      body: {works: WORKS}
    }).catch(e => {
        dataServerOK = false;
        console.warn('作品保存到服务端失败，转回本地模式：', e.message);
      });
  }

  /* 内存态写回本地缓存：服务端才是真身，本地只是它的副本。
     以前服务端数据覆盖内存后不回写 localStorage，缓存里会残留一份旧内容
     （比如早期写死的示例日记），断网时就又冒出来了。 */
  function cacheToLocal(){ persistLocal(); }

  /* 用服务端数据覆盖内存态，然后整体重绘。
     覆盖前要把「还没保存的草稿」捞出来再合回去 —— 服务端不知道它们的存过，
     直接清空就等于用户在首页写了一半的字被后端一刷新吃掉了。 */
  function applyServerData(d){
    const drafts = {};
    Object.keys(S.blocks).forEach(k => {
      if(!S.saved.has(k) && (S.blocks[k] || []).length) drafts[k] = S.blocks[k];
    });
    const draftMoods = {};
    Object.keys(S.moods).forEach(k => { if(!S.saved.has(k)) draftMoods[k] = S.moods[k]; });

    S.blocks = {};
    Object.keys(S.moods).forEach(k => { delete S.moods[k]; });
    const days = d.diaries || {};
    Object.keys(days).forEach(k => {
      if(!isDateKey(k)) return;                       /* 认不出的键不认账 */
      const it = days[k] || {};
      const bs = Array.isArray(it.blocks) ? it.blocks : [];
      const has = bs.some(blockHasContent);
      if(has) S.blocks[k] = bs;
      if(it.mood) S.moods[k] = it.mood;
      /* 服务端有内容（字/图/心情）才算一篇。历史遗留的空行不算，
         否则「点一下某天就多一篇空日记」的旧账会被原样搬回来。 */
      if(has || it.mood) S.saved.add(k);
      else S.saved.delete(k);
    });
    Object.assign(S.blocks, drafts);
    Object.assign(S.moods, draftMoods);
    /* S.diaries 是「纯文本视图」，由 blocks 重新推导，保证两者永不打架 */
    S.diaries = {};
    Object.keys(S.blocks).forEach(k => {
      S.diaries[k] = S.blocks[k].filter(b => b.type === 'text').map(b => b.value).join('\n');
    });
    if(Array.isArray(d.works)){
      /* 服务端作品不能盲目覆盖本地缓存：页面若曾落入「本地模式」（后端比页面晚启动，
         或启动同步那一下正好失败），期间生成的作品只存在于 localStorage ——
         恢复同步时把它们并回来，否则一次刷新就永远丢掉（V2-50）。
         按 id 去重：服务端有的以服务端为准；本地独有的（多半是没推上去的新作品）放最前面。 */
      const serverIds = new Set(d.works.map(w => w && (w.id || w.cid)).filter(Boolean));
      let localOnly = [];
      try{
        const cached = JSON.parse(localStorage.getItem('sgj_works') || '[]');
        if(Array.isArray(cached)) localOnly = cached.filter(w =>
          w && Array.isArray(w.videos) && w.videos.length && !serverIds.has(w.id || w.cid));
      }catch(e){}
      WORKS = localOnly.concat(d.works);
      if(localOnly.length) saveWorks();     /* 补推：把没送上服务端的作品送上去 */
    }
    cacheToLocal();
    renderTopDate(); renderDays(); renderRecents(); renderDiary(); renderLastYear(); renderWorks();
  }

  /* 首次启动、服务端还是空库：把页面上的内容（含旧 localStorage）搬上去 */
  async function importLocalToServer(){
    const diaries = {};
    const dayKeys = new Set([
      ...Object.keys(S.blocks), ...Object.keys(S.diaries), ...Object.keys(S.moods)
    ]);
    dayKeys.forEach(k => {
      if(!isDateKey(k)) return;
      const blocks = blocksOf(k);                     /* 触发懒迁移：旧纯文本 → 块序列 */
      const mood = S.moods[k] || null;
      if(!blocks.length && !mood) return;
      diaries[k] = {blocks, mood};
    });
    const r = await http('/api/import', {
      method: 'POST',
      body: {diaries, works: WORKS}
    });
    const d = await r.json();
    console.log('%c数据上迁 ' + (d.ok ? '完成' : '跳过') + '：' + JSON.stringify(d),
                'color:#4A8FE8');
  }

  /* 启动同步入口：整条链路只在这里发第一个数据请求 */
  async function syncFromServer(){
    try{
      const r = await http('/api/data', {credentials: 'same-origin'});
      if(!r.ok) throw new Error('HTTP ' + r.status);
      const d = await r.json();
      if(!d.ok) throw new Error('返回异常');
      dataServerOK = true;
      const st = d.stats || {};
      if((st.diaries || 0) === 0 && (st.works || 0) === 0){
        await importLocalToServer();                 /* 空库 → 上迁 */
      }else{
        applyServerData(d);                          /* 有数据 → 覆盖内存态 */
      }
    }catch(e){
      dataServerOK = false;
      console.warn('数据同步失败，使用本地存储：', e.message);
    }finally{
      bootSyncSettled = true;      /* 无论成败，启动同步已经跑过一轮 */
    }
  }


  /* photoSrc / diaryWordCount / escHtml 已搬到 core/util.js —— 它们是纯函数，
     搬走之后初始化路径上「函数声明 vs const 死区」的隐患一并消失（V2-01）。 */

  /* ============================================================
     富文本：粗体 / 斜体 / 下划线 / 字号 / 字体 / 颜色 / 表情
     ------------------------------------------------------------
     数据约定 —— 文字块仍然只有两个必要字段：

       {type:'text', value:'纯文本', rich:'<b>已经洗过的 HTML</b>'}

     · value 永远是 rich 去掉标签后的样子，写入时一次算好，不靠渲染时反推。
       于是字数统计、分镜脚本、AI 提示词、作品快照这些「只读 value」的老代码
       一行都不用改，也不会把 <b> 当成三个字。
     · rich 只在真的带格式时才存。纯文字块不带 rich，老数据天然兼容。
     · 只允许一小撮标签和样式（白名单），粘贴进来的字体、颜色、外链一律洗掉，
       否则从 Word/网页粘一段进来就能把整页样式带歪。
     · 这个字段是纯展示信息：视频字幕、幻灯片仍然按 value 出，屏幕上的粗体
       不会跟着进成片（渲染端没有字体资源，硬塞只会字体错乱）。
     ============================================================ */
  /* 富文本的清洗与转换（RICH_* 白名单 / cleanRichHtml / htmlToText /
     normalizeText / hasRichMarkup / richHtmlOf）已搬到 data/rich.js。
     这里只留**编辑器行为**：软换行、排版菜单按钮、字号/字体/颜色表 ——
     它们要操作选区和 execCommand，属于界面，不属于数据。 */

  /* 软换行：Enter 只在**这一段里**换一行，光标落到下一行，不新起一段。
     为什么不用 insertHTML('<br>')：它把光标留在 <br> 前面，接着打的字又回到上一行，
     看起来就像「回车没反应」（V2-45）。insertLineBreak 是浏览器自带的软回车，
     光标位置由排版引擎放好，末尾回车也稳。 */
  function insertSoftBreak(host){
    const sel = window.getSelection();
    if(!sel || !sel.rangeCount) return false;
    const range = sel.getRangeAt(0);
    if(host && !host.contains(range.startContainer)) return false;
    if(typeof document.execCommand === 'function'){
      try{ if(document.execCommand('insertLineBreak')) return true; }catch(e){}
    }
    /* 退路（测试环境 / 没有 execCommand 的老内核）：手动插 <br>，结构仍然是一段一行 */
    range.deleteContents();
    const br = document.createElement('br');
    range.insertNode(br);
    const after = document.createRange();
    after.setStartAfter(br);
    after.collapse(true);
    sel.removeAllRanges();
    sel.addRange(after);
    return true;
  }

  /* ------------------------------------------------------------
     排版菜单：首页和日记详情页共用同一套按钮
     ------------------------------------------------------------
     为什么用 execCommand：它自带「选区跨节点拆分」的处理——选中半句话加粗，
     浏览器会自己把 <span> 拆在选区两端。自己写 Range.surroundContents 在跨节点
     选区上直接抛错，要补齐得写一百多行且很难对。
     它虽然标了 deprecated，但 Chrome / Edge / Safari / Firefox 至今都实现完整，
     这个项目只跑浏览器，不跑 node，可以放心用（见 V2-40）。 */
  const RICH_SIZES = [
    {v:'2', label:'小', px:12},
    {v:'3', label:'正常', px:14},
    {v:'4', label:'中', px:17},
    {v:'5', label:'大', px:20},
    {v:'6', label:'特大', px:24}
  ];
  const RICH_FONTS = [
    {v:'', label:'默认', css:'inherit'},
    {v:'KaiTi, STKaiti, serif', label:'楷体', css:'KaiTi, serif'},
    {v:'SimSun, Songti SC, serif', label:'宋体', css:'SimSun, serif'},
    {v:'SimHei, "Microsoft YaHei", sans-serif', label:'黑体', css:'SimHei, sans-serif'},
    {v:'Georgia, "Times New Roman", serif', label:'衬线', css:'Georgia, serif'},
    {v:'ui-monospace, Menlo, Consolas, monospace', label:'等宽', css:'monospace'}
  ];
  const RICH_COLORS = [
    {v:'#2D2A26', label:'墨黑'},
    {v:'#B4693A', label:'暖棕'},
    {v:'#C0392B', label:'朱红'},
    {v:'#3C7A2E', label:'松绿'},
    {v:'#3B6EA5', label:'靛蓝'},
    {v:'#8C6BB1', label:'藕紫'}
  ];
  /* 表情按「写日记最常用的」挑，不堆一屏没用的 */
  const RICH_EMOJIS = ['😀','😊','🥰','😍','😌','😉','😴','🥲','😂','🤣','😭','😮','🤔','😤','😡','🥺',
    '😅','🙃','😇','🤗','👍','👏','🙏','💪','✨','🌟','🔥','💛','❤️','🌈','☀️','🌙',
    '🌧️','❄️','🌸','🍀','🍂','🎂','☕','🍜','🚲','📚','🎧','🎬','📷','🏔️','🌊','🛏️'];

  /* 一次挂载：bar 是空容器，getEditor 返回「当前该被排版的那个 contenteditable」 */
  function mountRichBar(bar, getEditor, onChange){
    if(!bar || bar.dataset.richMounted) return;
    bar.dataset.richMounted = '1';
    bar.classList.add('rich-bar');

    const sizes = RICH_SIZES.map(s =>
      `<button type="button" class="rb-item" data-size="${s.v}" style="font-size:${s.px}px">${s.label}</button>`).join('');
    const fonts = RICH_FONTS.map(f =>
      `<button type="button" class="rb-item" data-font="${escHtml(f.v)}" style="font-family:${escHtml(f.css)}">${f.label}</button>`).join('');
    const colors = RICH_COLORS.map(c =>
      `<button type="button" class="rb-dot" data-color="${c.v}" title="${c.label}" style="background:${c.v}"></button>`).join('');
    const emojis = RICH_EMOJIS.map(e => `<button type="button" class="rb-emo" data-emoji="${e}">${e}</button>`).join('');

    bar.innerHTML = `
      <button type="button" class="rb" data-cmd="bold" title="加粗 · Ctrl+B" aria-label="加粗"><b>B</b></button>
      <button type="button" class="rb" data-cmd="italic" title="斜体 · Ctrl+I" aria-label="斜体"><i>I</i></button>
      <button type="button" class="rb" data-cmd="underline" title="下划线 · Ctrl+U" aria-label="下划线"><u>U</u></button>
      <button type="button" class="rb" data-cmd="strikeThrough" title="删除线" aria-label="删除线"><s>S</s></button>
      <span class="rb-sep"></span>
      <span class="rb-wrap">
        <button type="button" class="rb rb-wide" data-pop="size" title="字号">字号 ▾</button>
        <span class="rb-pop rb-pop-size">${sizes}</span>
      </span>
      <span class="rb-wrap">
        <button type="button" class="rb rb-wide" data-pop="font" title="字体">字体 ▾</button>
        <span class="rb-pop rb-pop-font">${fonts}</span>
      </span>
      <span class="rb-wrap">
        <button type="button" class="rb rb-color" data-pop="color" title="文字颜色"><i></i></button>
        <span class="rb-pop rb-pop-color">${colors}</span>
      </span>
      <span class="rb-wrap">
        <button type="button" class="rb" data-pop="emoji" title="表情符号">☺</button>
        <span class="rb-pop rb-pop-emoji">${emojis}</span>
      </span>
      <button type="button" class="rb rb-wide rb-clear" data-cmd="unformat" title="回到纯文字（去掉全部格式）">清格式</button>`;

    const editor = () => {
      const ed = getEditor();
      return ed && ed.isConnected ? ed : null;
    };
    const say = msg => { if(typeof noteGlobal === 'function') noteGlobal(msg); };
    /* 改完主动通知一次：本文件的编辑器都靠 input 事件写回数据 */
    const fire = ed => {
      try{ ed.dispatchEvent(new Event('input', {bubbles: true})); }catch(e){}
      if(typeof onChange === 'function') onChange(ed);
    };
    const run = (cmd, val) => {
      const ed = editor();
      if(!ed){ say('先点一下正文，再排版'); return; }
      ed.focus();
      if(cmd === 'unformat'){
        /* 清格式：先摘掉自己插的 span，再交给浏览器把剩下的粗体/斜体抹平 */
        try{ document.execCommand('styleWithCSS', false, false); }catch(e){}
        try{ document.execCommand('removeFormat', false, null); }catch(e){}
        fire(ed);
        return;
      }
      /* styleWithCSS：让浏览器输出 <span style="…"> 而不是 <font>，
         否则每条样式都要在清洗白名单里多认一个老标签 */
      try{ document.execCommand('styleWithCSS', false, true); }catch(e){}
      try{ document.execCommand(cmd, false, val == null ? null : String(val)); }catch(e){}
      fire(ed);
    };

    const closePops = except => {
      bar.querySelectorAll('.rb-wrap.on').forEach(w => {
        if(w !== except) w.classList.remove('on');
      });
    };

    /* 关键：按下按钮不能把焦点从编辑器抢走，否则选区没了，加粗落不到任何字上 */
    bar.addEventListener('pointerdown', e => {
      if(e.target.closest('.rb-pop')) return;
      e.preventDefault();
    });

    bar.addEventListener('click', e => {
      const btn = e.target.closest('button');
      if(!btn || !bar.contains(btn)) return;

      if(btn.dataset.cmd){ run(btn.dataset.cmd); closePops(null); return; }

      if(btn.dataset.pop){
        const wrap = btn.parentElement;
        const on = wrap.classList.contains('on');
        closePops(wrap);
        wrap.classList.toggle('on', !on);
        return;
      }
      if(btn.dataset.size){
        /* 先清空字号再加：不然「小 → 大」会套成两层，字号越叠越乱 */
        run('fontSize', btn.dataset.size);
        closePops(null);
        return;
      }
      if('font' in btn.dataset){
        const v = btn.dataset.font;
        if(!v){
          /* 「默认」= 去掉字体那一层：选中后统一 normalize 一次 */
          const ed = editor();
          if(ed){ ed.focus(); normalizeFontSpans(ed); fire(ed); }
        }else{
          run('fontName', v);
        }
        closePops(null);
        return;
      }
      if(btn.dataset.color){ run('foreColor', btn.dataset.color); closePops(null); return; }
      if(btn.dataset.emoji){ run('insertText', btn.dataset.emoji); closePops(null); return; }
    });

    /* 点别处收起面板（面板里的小按钮不能算「别处」） */
    document.addEventListener('pointerdown', e => {
      if(!bar.contains(e.target)) closePops(null);
    });
    bar.addEventListener('keydown', e => { if(e.key === 'Escape') closePops(null); });
  }

  /* 去掉「字体」那一层：把只带 font-family 的 span 拆开，别让 <span> 越包越多 */
  function normalizeFontSpans(root){
    const spans = [...root.querySelectorAll('span[style]')];
    spans.forEach(sp => {
      const keep = richStyleOnly(sp.getAttribute('style'));
      if(/font-family/i.test(keep) && !/font-size|color|background|font-weight|font-style/i.test(keep)){
        sp.removeAttribute('style');
      }
    });
  }


  /* 这些状态被风格网格、创作页、作品页同时读。必须在这里声明——
     后面分镜/风格相关的初始化会读到它们；若留在更靠下的位置就会形成
     暂时性死区，整个文件在初始化时抛错，表现为「全站按钮失效」（V2-01）。 */
  /* 光影包：只在「日系动画」下有效，暖光日常 / 逆光青春。
     它和风格是两个维度 —— 风格决定画风（要不要整条重出），
     光只决定这一版的光线氛围，所以单独一个变量、单独一列存。 */
  /* 重画代数：每次 renderShots 加一。旧一代输入框的 blur 会把旧值写回数据
     （重画 = 旧节点被拆，浏览器会派发一次 blur），靠这个代数把它们认出来并丢掉。 */
  /* 这一片里的人和地方。跟 C.shots 同级、不挂在某一格下面 ——
     人物是全片级的设定：他出现在第 2 格和第 5 格，说的是同一个「他」。
     每格的 cast / scene 只是对这里的 **引用（id）**，所以改一次名字，
     全片一起改；不会出现「第 2 格叫妈妈、第 5 格叫妈」。 */
  let WORKS = [];                   /* 作品列表：一次「创作」= 一个作品 */
  /* D-17：出片队列。浏览器只负责「入队 + 轮询」，关掉页面任务还在服务器上跑。
     C.job 是当前挂着的那一条；C.editFrom / C.editVer 是「再改一版」的来源与版本号。 */

  /* 创作页的状态全在 create/state.js（C.mode / C.style / C.shots / C.cast …）：
     它们被风格、时长、分镜、人物、字幕、队列六七个模块同时读写，
     留在闭包里新模块只能靠 window 传值。字段含义见那个文件。 */

  /* ---------- 配乐（v2.1 P2） ----------
     曲库 4 首全自作曲（backend/make_bgm.py 合成，无版权）；'none' = 不要。
     幻灯片 / 动起来两个模式都用这一份选择；新作品默认「温柔」（用户拍板 Q8），
     「再改一版」沿用那条作品上次的选择（作品的 _bgm）。 */
  /* 配乐（曲库 / 选曲 / 试听 15 秒）在 create/bgm.js：CHOICES、bgmNorm、
     renderBgmRow、stopBgmPreview 都在那儿；选择本身是 C.bgm（create/state.js）。
     试听用的 <audio> 与定时器是这一行的私事，也跟着搬进模块闭包。 */

  /* 多选的段号（每格一个小勾）。用户对哪几段不满意，勾上一起重出 ——
     一格格点着等，比整条重做省钱，也比只改一段更省事。 */
  let mediaStats = null;
  /* 导航/视图状态已搬进 core/store.js：
       S.view → S.view      S.homeTab → S.homeTab
       S.worksTab → S.worksTab  S.diaryTab → S.diaryTab
       S.workId   → S.workId    S.seg     → S.seg
     为什么这几个先搬：S6 要搬的日记本/详情页/分享面板都要读写它们，
     留在闭包里新模块碰不到，只能靠 window 传值 —— 那正是要消掉的脏活。 */

  /* 幻灯片时长估算（与后端同一套规则：约 15 字一行、每屏 4 行、文字屏 3-6 秒、照片 3 秒） */
  /* 照片插在句子中间时，渲染端会把断口两侧的文字接回去，保证不出现半句话一屏。
     估算必须用同一套规则，否则预估会偏大。 */
  /* 时长预估与「成片预览」说明条在 create/estimate.js：
     SENT_END / SENT_CLOSE（分句规则）、mergeSplitSentences、estimateSlideSec、
     updateAiNote、refreshEstimate。纯函数与文案在一起，改算法不会漏改文案。 */

  /* ===== 正文照片：小缩略图 + 文件名胶囊 + 悬停大图 ===== */
  /* ===== 首页编辑器（正文 / 照片胶囊 / 音视频胶囊） =====
     整块搬进 features/home-editor.js：两种胶囊的渲染与交互、悬停预览、
     拖动时的插入光标、DOM → 块的序列化触发、两条上传入口、以及正文与
     三个「加素材」按钮的全部接线。**一起搬而不是只搬渲染**：胶囊画出来的时候
     就绑了预览 / 拖动 / 播放 / 转字，切开等于把同一个交互劈成两半。

     注入的都是「别的模块的活」：切页、首页重排、进度条、推送、创作页动作。
     `mode` 必须传 getter —— 它是个会变的开关，传值会永远停在 'slide'。 */
  const HOME = createHomeEditor({
    mediaUrl: (u) => mediaUrl(u),      /* const 在后面才初始化，包一层避开 TDZ */
    pushDiaryNow,
    renderDays,
    renderRecents,
    saveBlocks,
    paintSaveState,
    refreshEstimate,
    renderDiaryEdit,
    renderEntryPage,
    renderMonthProgress,
    openRecorder,                      /* 函数声明，定义在下面（提升） */
    commitSlide,
    mountRichBar,
    insertSoftBreak,
    mode: () => C.mode
  });

  /* 同名包装：全站 90 多处调用点一行不改 */
  function renderDiary(){ return HOME.render(); }
  function renderPhotos(){ return HOME.renderPhotos(); }
  function refreshAVViews(){ return HOME.refresh(); }
  function renderAVMaterials(){ return HOME.materials(); }
  function updateDiaryMeta(){ return HOME.updateMeta(); }
  function onDiaryChanged(){ return HOME.changed(); }
  function uploadPhotos(files){ return HOME.uploadPhotos(files); }
  function uploadHomeMedia(files, kind, name){ return HOME.uploadHome(files, kind, name); }
  function rememberCursor(){ return HOME.rememberCursor(); }
  function transcribeChipAfter(node, btn){ return HOME.transcribeChip(node, btn); }
  function transcribeAVBlock(b){ return HOME.transcribeBlock(b); }
  function openAVPlayer(b){ return HOME.openPlayer(b); }
  function photoName(b){ return HOME.photoName(b); }
  function avLabel(b){ return HOME.avLabel(b); }

  /* ---------- 详情页：上传语音 / 视频、口述录音 ---------- */
  async function addEntryMedia(file, kind, fallbackName){
    const tip = document.getElementById('entryAddTip');
    const k = S.entryKey;
    if(!k){ noteGlobal('先挑好一天再加'); return; }
    if(tip) tip.textContent = '上传中…';
    try{
      /* 「建表单 + 上传 + 造块」与首页那份合并到 features/media/upload.js 了。
         id 由调用方补：详情页的 id 前缀是 vid_/aud_，首页是 video_/audio_序号，
         两个入口的既有块 id 不能变（老数据里存着）。 */
      const up = await uploadMedia(file, kind, fallbackName);
      if(kind !== 'video') delete up.cover;    /* 语音块历来不带 cover 键，别让数据长出新字段 */
      if(S.entryKey !== k) return;            /* 上传途中切走了，别塞进别的篇 */
      const b = Object.assign({id: (kind === 'video' ? 'vid_' : 'aud_') + Date.now()}, up);
      entryBlocks().push(b);
      renderEntryPage();
      entryTouched(kind === 'video' ? '视频加好了 · 可以点「提取文字」' : '语音加好了 · 可以点「提取文字」');
      return b;                  /* 口述链路要拿它接着自动转文字 */
    }catch(e){
      noteGlobal('上传失败：' + String(e.message || e).slice(0, 90));
      return null;
    }finally{
      if(tip) tip.textContent = '照片可以直接拖到这块区域里';
    }
  }

  /* 口述写日记（用户拍板第 3 条）：面板、麦克风、录、停、上传都在
     features/media/recorder.js；这里只交代「录完落到哪」——
     首页插到正文光标处并自动转字，详情页推进正在编辑的那一篇。

     为什么用回调而不是让 recorder 直接调这些函数：那会让 media 反过来依赖
     首页编辑器与详情页，依赖方向就倒了。 */
  const recorder = createRecorder({
    toast: (msg) => noteGlobal(msg),
    /* 只有详情页落点才用 entryKey；首页与幻灯片创作页都落在「正在看的这一天」。
       新增 create 分支沿用这条规则 —— 口述的文件名跟着真正的落点日子走 */
    nameFor: (target, sec) => `口述 ${mdLabel(target === 'entry' ? (S.entryKey || S.selKey) : S.selKey)}（${sec} 秒）`,
    onInsecure: () => showRecHelp(),
    onHome: async (file, name) => {
      rememberCursor();        /* 先钉住光标，chip 才会落在用户刚点的地方 */
      const node = await uploadHomeMedia([file], 'audio', name);
      if(node) await transcribeChipAfter(node, node.querySelector('.av-tt'));
    },
    onEntry: async (file, name) => {
      const b = await addEntryMedia(file, 'audio', name);
      if(b) await transcribeAVBlock(b);
    },
    /* 幻灯片创作页「🎙 说一段」：录音推进当天的分屏末尾（只作素材、不进成片），
       自动转出的字直接插到它后面变成文字屏 —— 与首页「说一段」同一套自动识别，
       但不弹「留着/删掉」确认：录音本来就是素材，文字屏不要可以在分屏里删。 */
    onCreate: async (file, name) => {
      try{
        const up = await uploadMedia(file, 'audio', name);
        delete up.cover;                  /* 语音块历来不带 cover 键，别让数据长出新字段 */
        const b = Object.assign({id: 'audio_' + Date.now()}, up);
        editBlocks(S.selKey).push(b);
        commitSlide('录音加好了 · 只作素材不进成片 · 正在把你说的话写成文字…');
        noteGlobal('正在识别这段录音（音频会上传阿里云）…');
        const text = await transcribe(b.src);
        if(!text){
          noteGlobal('没听出内容来 —— 录音留着，可以在卡片上点「提取文字」再试');
          return;
        }
        const arr = editBlocks(S.selKey);
        const at = arr.indexOf(b);
        arr.splice(at + 1, 0, {type: 'text', value: text});
        commitSlide('你说的话已经写成文字屏 · 录音还留着，点卡片上的「播放」可以回听');
      }catch(e){
        noteGlobal('上传失败：' + String(e.message || e).slice(0, 90));
      }
    }
  });
  function openRecorder(target){ recorder.open(target); }

  /* 创作页那两个「加照片」按钮要知道「这次落在分屏末尾」和「正在上传」 */
  function photoTargetTo(v){ HOME.setTarget(v); }

  /* 首屏：日期、月历、最近、正文、去年今天 —— 全部由「今天」推出来 */
  renderTopDate(); renderDays(); renderRecents(); renderDiary(); renderLastYear();

  /* ===== 心情弹窗 ===== */
  const overlay = document.getElementById('moodOverlay');
  const grid = document.getElementById('moodGrid');
  function openMood(day){
    grid.innerHTML = '';
    /* 从详情页进来改的可能不是今天：标题照写「今天」会把人绕进去（V2-46） */
    const title = document.getElementById('moodTitle');
    if(title) title.textContent = day === TODAY_KEY ? 'Hi，今天心情怎么样' : 'Hi，这天心情怎么样';
    const sub = document.getElementById('moodSub');
    if(sub){
      sub.textContent = day === TODAY_KEY
        ? '选一个粘土小人代表今天 · 会标记在日历上'
        : `${mdLabel(day)} · 选一个粘土小人 · 会标记在日历上`;
    }
    MOOD_LIST.forEach(name => {
      const b = document.createElement('div');
      b.className = 'mood-blob' + (S.moods[day]===name?' selected':'');
      const shape = name === '自定义'
        ? '<div class="face-shape face-custom"><b>+</b></div>'
        : `<div class="face-shape" style="background:${MOODS[name].color};border-radius:${44+(name.length*3)%9}% ${53-(name.length*2)%8}% ${46}% ${54}% / ${53}% ${47}% ${56-(name.length*2)%7}% ${44}%">`+
          `<svg viewBox="0 0 52 44">${MOODS[name].face}</svg></div>`;
      b.innerHTML = shape + `<span>${name}</span>`;
      b.onclick = () => {
        let final = name;
        if(name === '自定义'){
          const v = prompt('自定义心情（2-4 个字）：');
          if(!v) return;
          final = v;
        }
        S.moods[day] = final;
        saveMoods();                   /* 心情以前只存在内存里，刷新就没了 */
        /* 标心情是一次明确的记录动作，不再是「顺手看一眼」——
           所以它直接落成一篇（哪怕这天还没写字）。文字和照片要等「保存日记」，
           因为打字是连续动作，不适合每敲一个字就多一篇。 */
        S.saved.add(day);
        persistLocal();
        pushDiaryNow(day);             /* 连着日记一起落库；标心情也是明确动作 */
        if(day === S.selKey){
          const am = document.getElementById('aiMood');
          if(am) am.textContent = final;
          document.getElementById('moodBadge').innerHTML =
            `<i style="background:${MOOD_COLORS[final]||'#FF7A59'}"></i>心情：${final} · 点击修改`;
        }
        closeMood(); renderDays(); renderRecents(); renderDiary(); renderLastYear();
        if(S.view === 'entry' && day === S.entryKey){
          /* 详情页改心情：徽章、字数行、日历一起跟着变；这篇已经在本子里，改完即同步 */
          paintEntryHead();
          entryTouched('心情改好了 · 这篇跟着更新');
          noteGlobal(`心情改成「${final}」了`);
        }
        if(day === S.selKey && S.view !== 'entry'){
          paintSaveState();
          noteGlobal(dayHasContent(day)
            ? `心情记下了 · ${mdLabel(day)} 这篇也跟着更新了`
            : `心情记下了 · ${mdLabel(day)} 现在是一篇「只有心情」的日记`);
        }
      };
      grid.appendChild(b);
    });
    overlay.classList.remove('hidden');
  }
  function closeMood(){ overlay.classList.add('hidden'); }
  document.getElementById('moodClose').onclick = closeMood;
  overlay.onclick = e => { if(e.target === overlay) closeMood(); };
  document.addEventListener('keydown', e => {
    if(e.key !== 'Escape') return;
    if(!overlay.classList.contains('hidden')){ closeMood(); return; }
    /* 自己弹出的对话框也要能 ESC 掉：改日期、确认删除都是模态，拦住时不该没出口 */
    const masks = document.querySelectorAll('.en-mask');
    if(masks.length){ masks[masks.length - 1].remove(); return; }
    closeShareMenu();
  });
  document.getElementById('moodBadge').onclick = () => openMood(S.selKey);

  /* ===== 保存日记：日记唯一的产生入口之一（另一个是标心情） ===== */
  const btnSaveDiary = document.getElementById('btnSaveDiary');
  if(btnSaveDiary) btnSaveDiary.onclick = () => saveDiaryNow();
  /* Ctrl/⌘ + S 也能存。浏览器自带的「保存网页」在首页被接管，
     免得用户按了之后下载了一个 html 还以为日记存好了 */
  document.addEventListener('keydown', e => {
    if(!(e.ctrlKey || e.metaKey) || String(e.key).toLowerCase() !== 's') return;
    if(S.view !== 'home') return;
    e.preventDefault();
    if(!S.saved.has(S.selKey)) saveDiaryNow();
    else noteGlobal('这篇已经在日记本里了 · 改动会自动跟着存');
  });

  /* ===== 日期导航：按真实日历走，跨月、跨年都对 ===== */
  function shiftDay(delta){
    const d = keyToDate(S.selKey) || TODAY;
    d.setDate(d.getDate() + delta);
    if(d > TODAY){ warnFuture(d); return; }        /* 明天还没来，不往前走 */
    selectKey(dateKey(d));
  }
  document.getElementById('prevDay').onclick = () => shiftDay(-1);
  document.getElementById('nextDay').onclick = () => shiftDay(1);
  document.getElementById('todayBack').onclick = () => selectKey(TODAY_KEY);

  /* 左栏翻月：只换「正在看哪个月」，不动选中那天 ——
     翻到 10 月是想回看，不是想把正文切走 */
  /* 翻月按钮：真正的实现在 features/calendar.js，这里只接线 */
  document.getElementById('calPrev').onclick = () => shiftMonth(-1);
  document.getElementById('calNext').onclick = () => shiftMonth(1);

  /* ============================================================
     地址栏深链：播放页 / 日记详情页
     ------------------------------------------------------------
       #/work/w-ai-1        我的作品 · 播放页（第 1 镜）
       #/entry/2026-11-29   日记本 · 某一篇

     只有这两层值得有地址：首页/列表刷新回来本来就是它们，写进地址栏只会让
     「点回列表」之后按后退又弹回详情页。所以其余视图一律把 hash 清掉。

     写入策略：
       · 列表 → 详情：`location.hash = ...`，留一条历史，浏览器后退 = 回列表
       · 详情 → 详情（如改日期后换 key）：`replaceState`，不制造多余历史
       · 详情 → 上层：`replaceState` 清空，后退不会又被拉回来

     file:// 下 `replaceState` 可能被浏览器禁掉，所以整体包了 try/catch，
     退化成直接改 hash —— 会多一条历史，但功能不丢。
     ============================================================ */
  function hashForView(v){
    if(v === 'work' && S.workId) return '#/work/' + encodeURIComponent(S.workId);
    if(v === 'entry' && S.entryKey) return '#/entry/' + encodeURIComponent(S.entryKey);
    if(v === 'queue') return '#/queue';
    return '';
  }

  /* 把当前视图同步进地址栏；已经一致就什么都不做（避免无意义的 replaceState） */
  function syncHash(v){
    const want = hashForView(v);
    const now = location.hash || '';
    if(want === now) return;
    try{
      /* 队列是顶层工具页，不是详情：用 replaceState，别让浏览器后退时
         停在「地址已经清空、页面还在队列」的半截状态。 */
      if(v === 'queue' && want) history.replaceState(null, '', want);
      else if(want && !now) location.hash = want;
      else if(want) history.replaceState(null, '', want);
      else history.replaceState(null, '', location.pathname + location.search);
    }catch(e){
      try{ location.hash = want || ''; }catch(_){}
    }
  }

  function parseHash(){
    const raw = String(location.hash || '').replace(/^#\/?/, '');
    if(!raw) return null;
    const cut = raw.indexOf('/');
    const kind = cut < 0 ? raw : raw.slice(0, cut);
    let val = cut < 0 ? '' : raw.slice(cut + 1);
    try{ val = decodeURIComponent(val); }catch(e){ /* 乱码就按原样 */ }
    if(kind === 'work' && val) return {view: 'work', id: val};
    if(kind === 'entry' && isDateKey(val)) return {view: 'entry', key: val};
    if(kind === 'queue' && !val) return {view: 'queue'};
    return null;
  }

  /* 地址栏 → 页面。幂等：已经停在那一页就什么都不做。
     quiet=true 时不弹「已经不在了」——启动阶段数据还没同步回来，别急着下结论。 */
  function applyHash(quiet){
    const r = parseHash();
    if(!r){
      /* hash 被清空（浏览器后退 / 手动删地址）：在深处就退回上一层 */
      if(S.view === 'work'){ switchView('works'); return; }
      if(S.view === 'entry'){ switchView('diary'); return; }
      if(S.view === 'queue'){ switchView('home'); return; }
      return;
    }
    if(r.view === 'queue'){
      if(S.view !== 'queue') switchView('queue');
      return;
    }
    if(r.view === 'work'){
      if(S.view === 'work' && S.workId === r.id) return;
      if(!findWork(r.id)){
        if(!quiet) noteGlobal('这条作品已经不在了');
        switchView('works');
        return;
      }
      openWork(r.id);
      return;
    }
    if(S.view === 'entry' && S.entryKey === r.key) return;
    if(!hasEntry(r.key)){
      if(!quiet) noteGlobal('这篇日记已经不在了');
      switchView('diary');
      return;
    }
    openEntry(r.key);
  }

  /* ============================================================
     页面切换：首页 / 创作页 / 日记本 / 我的作品
     ============================================================ */
  function switchView(v){
    /* 离开日记详情页之前先收尾：那一页的改动是「随写随存」，
       落库、清空判定、首页正文重画都在这里做一次（D-14） */
    if(S.view === 'entry' && v !== 'entry') flushEntryEdit();
    /* 离开队列页就停掉它自己的 2.5 秒轮询；创作页的 C.job 心跳不在这里管 */
    if(S.view === 'queue' && v !== 'queue') QUEUE.stop();
    S.view = v;
    /* 只在「首页」和「创作」之间来回时改记忆；去日记本/我的作品不碰它，
       这样点回「首页」才知道原来停在哪一层 */
    if(v === 'home') S.homeTab = 'home';
    if(v === 'create') S.homeTab = 'create';
    /* 同理：「我的作品」也有列表和播放页两层（E-3） */
    if(v === 'works') S.worksTab = 'list';
    if(v === 'work') S.worksTab = 'work';
    /* 日记详情页属于「日记本」这一路，离开时记住，点回来还落在这篇上（E-1） */
    if(v === 'diary') S.diaryTab = 'list';
    if(v === 'entry') S.diaryTab = 'entry';
    document.querySelectorAll('.nav a').forEach(a =>
      /* 创作页属于「首页」这一路、播放页属于「我的作品」、详情页属于「日记本」，
         高亮要挂在上一层，别让三个 tab 全灰 */
      a.classList.toggle('active',
        a.dataset.view === (v === 'create' ? 'home'
          : v === 'work' ? 'works'
          : v === 'entry' ? 'diary' : v)));
    ['home','create','diary','works','work','entry','queue'].forEach(k => {
      const el = document.getElementById('view-' + k);
      if(el) el.classList.toggle('hidden', k !== v);
    });
    /* 「首页」会把你带回创作页时，至少让 hover 能看出这句话是什么意思 */
    const homeTab = document.querySelector('.nav a[data-view="home"]');
    if(homeTab){
      homeTab.title = S.homeTab === 'create'
        ? (v === 'create' ? '回首页' : '回到刚才的创作页')
        : '';
    }
    const worksTab = document.querySelector('.nav a[data-view="works"]');
    if(worksTab){
      worksTab.title = S.worksTab === 'work'
        ? (v === 'work' ? '回作品列表' : '回到刚才那条作品')
        : '';
    }
    const diaryTab = document.querySelector('.nav a[data-view="diary"]');
    if(diaryTab){
      diaryTab.title = S.diaryTab === 'entry'
        ? (v === 'entry' ? '回日记本' : '回到刚才那篇日记')
        : '';
    }
    if(v === 'create') openCreate();
    if(v === 'diary') renderDiaryBook();
    if(v === 'works'){ renderWorks(); refreshMediaUse(); }
    if(v === 'queue') QUEUE.open();
    if(v === 'work') renderWorkPage();
    if(v === 'entry') renderEntryPage();
    /* 胶囊跟着「人在哪一页」变：在创作页要它干吗，那儿有整块进度 */
    paintPill();
    /* 切走时把手机里的成片停住 —— 它只是被 hidden，不会自己停 */
    if(v !== 'create'){
      const sv = document.getElementById('screenVideo');
      if(sv && !sv.paused) sv.pause();
    }
    if(v !== 'work'){
      const wv = document.getElementById('workVideo');
      if(wv && !wv.paused) wv.pause();
    }
    /* 地址栏跟着走。渲染时可能被兜底切到别的视图（作品没了 / 日记空了），
       那时 S.view 已经不是 v，别把 hash 又写回去 */
    if(S.view === v) syncHash(v);
    window.scrollTo({top:0, behavior:'smooth'});
  }
  document.querySelectorAll('.nav a').forEach(a => {
    a.onclick = e => {
      e.preventDefault();
      const want = a.dataset.view;
      if(want === 'diary'){
        /* 已经在详情页了还点「日记本」，那就是想回列表 */
        if(S.view === 'entry'){ switchView('diary'); return; }
        switchView(S.diaryTab === 'entry' && S.entryKey && hasEntry(S.entryKey) ? 'entry' : 'diary');
        return;
      }
      if(want === 'works'){
        /* 已经在播放页了还点「我的作品」，那就是真想退出去看列表 */
        if(S.view === 'work'){ switchView('works'); return; }
        switchView(S.worksTab === 'work' && findWork(S.workId) ? 'work' : 'works');
        return;
      }
      if(want !== 'home'){ switchView(want); return; }
      /* 已经在创作页了还点「首页」，那就是真想退出去（创作页左边也有「← 回首页」） */
      if(S.view === 'create'){ switchView('home'); return; }
      switchView(S.homeTab === 'create' ? 'create' : 'home');
    };
  });

  /* 跳到某一天：回首页 + 选中 + 光标落到日记里 */
  function openDay(key){
    switchView('home');
    selectKey(key || S.selKey);
    setTimeout(() => {
      const t = document.getElementById('diaryText');
      if(!t) return;
      t.focus();
      /* contenteditable 不是 input：它没有 setSelectionRange（真浏览器也一样），
         要用 Range 把光标放到末尾。以前这行会抛 TypeError，只是没人看控制台。 */
      try{
        const r = document.createRange();
        r.selectNodeContents(t);
        r.collapse(false);
        const s = window.getSelection();
        if(s){ s.removeAllRanges(); s.addRange(r); }
      }catch(e){ /* 放不上光标不影响写字，聚焦已经够用 */ }
    }, 260);
  }

  /* ===== 日记本页 ===== */
  /* 选择模式（E-2）：整页列表变「可勾选」，底部浮出批量操作条。
     状态只有两个：picking 开/关 + picked 这个集合。 */
  let picking = false;
  const picked = new Set();

  /* 日记本里的所有篇目：和「最近」「本月进度」同一份判断，不另开标准 */
  /* 日记本整块（卡片列表 / 搜索 / 批量选择与删除）搬进 features/diarybook.js。
     下面这层同名包装让调用点一行不改；装配时把「打开详情页」「切视图」这些
     跨页面的动作以回调传进去，避免 features 之间互相 import。 */
  const BOOK = createBook({
    entryKeys: () => CAL.entryKeys(),
    faceSvg: (m) => faceSvg(m),
    hasEntry: (k) => hasEntry(k),
    openEntry: (k) => openEntry(k),
    switchView: (v) => switchView(v),
    openDay: (k) => openDay(k),
    selectKey: (k) => selectKey(k),
    confirm: (o) => askConfirm(o),
    toast: (msg) => noteGlobal(msg),
    syncRemove: (k) => deleteDiaryRemote(k),
    onRemoved: () => refreshHomeAfterChange()
  });
  function renderDiaryBook(){ return BOOK.renderDiaryBook(); }
  function removeEntry(key){ return BOOK.removeEntry(key); }
  function diaryKeys(){ return BOOK.diaryKeys(); }
  function paintPick(){ return BOOK.paintPick(); }

  function deleteDiaryRemote(key){
    if(!dataServerOK) return;
    http('/api/diary/' + encodeURIComponent(key), {method: 'DELETE'})
      .then(r => { if(!r.ok && r.status !== 404) throw new Error('HTTP ' + r.status); })
      .catch(e => {
        dataServerOK = false;
        console.warn('删除同步到服务端失败，转回本地模式：', e.message);
      });
  }

  /* 改完之后首页那几块（日历绿点、最近、去年今天、正文）一起重画 */
  function refreshHomeAfterChange(){
    renderDays(); renderRecents(); renderDiary(); renderTopDate(); renderLastYear();
  }

  /* askConfirm / noteGlobal / copyPlain 已搬到 core/dom.js（同名 import，调用点零改动）。 */

  /* ===== 分享给朋友（v2.1 补）=====
     地址由后端实时给：前端可能开在 127.0.0.1 上，自己拼出来的地址对别人没用。
     口令是后端真认的 4 位码（数字+大写字母）—— 朋友输进去就能进，不是装饰文字。 */

  /* 分享面板（fetchShare / paintShare / openSharePanel）已整体搬到 features/share.js。
     它只依赖 core，不碰编辑器，是这次搬得最干净的一块。
     下面 showRecHelp 仍要用 fetchShare 拿 https 地址，从模块 import。 */
  /* 局域网 http 下「说一段」必然拿不到麦克风（V2-87）。
     现在有一条 https 通道，就把地址摆成一个能点的按钮，别让人手抄 IP。 */
  function showRecHelp(){
    const mask = document.createElement('div');
    mask.className = 'en-mask';
    mask.innerHTML = `<div class="en-dialog rec-help-dialog">
      <h4>这条地址录不了音</h4>
      <p>浏览器只在「https 或本机地址」下开放麦克风。你现在是 <b>http + 局域网 IP</b> 打开的，
         所以按钮拿不到麦克风 —— 不是坏了。</p>
      <p class="rec-help-url" id="recHelpUrl">正在找这台电脑的 https 地址…</p>
      <div class="en-acts">
        <button class="ghost" type="button" data-act="cancel">知道了</button>
        <button class="ok hidden" type="button" data-act="go" id="recHelpGo">用 https 打开</button>
      </div>
    </div>`;
    mask.addEventListener('click', e => {
      const act = e.target.dataset ? e.target.dataset.act : '';
      if(e.target === mask || act === 'cancel'){ mask.remove(); return; }
      if(act === 'go' && mask._https) location.href = mask._https;
    });
    document.body.appendChild(mask);
    fetchShare(false).then(d => {
      const p = mask.querySelector('#recHelpUrl');
      const go = mask.querySelector('#recHelpGo');
      if(!p) return;
      if(d.https_url){
        mask._https = d.https_url;
        p.innerHTML = `换这条地址打开：<b>${escHtml(d.https_url)}</b><br>`
          + `<span style="color:#8A857C">首次会提示证书不安全，点「高级 → 继续访问」就好；`
          + `登录状态跟着过去，不用再输口令。</span>`;
        if(go) go.classList.remove('hidden');
      }else{
        p.textContent = '这台电脑没开 https 通道（backend/.env 里把 HTTPS 设为 1 再重启）。'
          + '现在可以先用「＋ 加语音」把现成的录音传上来。';
      }
    }).catch(() => {
      const p = mask.querySelector('#recHelpUrl');
      if(p) p.textContent = '取地址失败。现在可以先用「＋ 加语音」把现成的录音传上来。';
    });
  }

  const btnShare = document.getElementById('btnShare');
  if(btnShare) btnShare.onclick = openSharePanel;

  /* 带「撤销」的提示条：删掉一段 / 一张照片之后，6 秒内点一下就放回去。
     删除只要一次点击，撤销就不能是一条只能看不能点的黑条（V2-46）。 */
  function noteUndo(msg, onUndo){
    const oldNote = document.getElementById('toastNote');
    if(oldNote) oldNote.style.opacity = '0';
    const prev = document.getElementById('toastUndo');
    if(prev) prev.remove();
    const el = document.createElement('div');
    el.id = 'toastUndo';
    el.style.cssText = 'position:fixed;left:50%;bottom:26px;transform:translateX(-50%);'
      + 'z-index:91;display:flex;align-items:center;gap:14px;'
      + 'background:#2D2A26;color:#FFFDF8;font-size:13px;line-height:1.5;font-family:inherit;'
      + 'padding:9px 10px 9px 18px;border-radius:14px;box-shadow:3px 3px 0 rgba(45,38,30,.22);';
    const text = document.createElement('span');
    text.textContent = msg;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = '撤销';
    btn.style.cssText = 'font-family:inherit;font-size:12.5px;font-weight:700;color:#2D2A26;'
      + 'background:#FFD86B;border:2px solid #2D2A26;border-radius:9px;padding:4px 12px;cursor:pointer;';
    btn.onclick = () => { clearTimeout(el._t); el.remove(); onUndo(); };
    el.appendChild(text);
    el.appendChild(btn);
    document.body.appendChild(el);
    el._t = setTimeout(() => el.remove(), 6000);
  }

  /* ===== 日记详情页（E-1 / D-14） =====
     整块搬进 features/detail.js：页头 / 行渲染 / 拖拽换位 / 照片增删换 /
     改日期 / 这一页的按钮与输入框。**一起搬而不是只搬渲染**，因为 entryRow
     在画出来的时候就绑了拖动、换图、删行、转文字五种交互，切开比不切更乱。

     下面这层同名包装让全站调用点一行不改；包装体只有一行转发。
     注入的都是「别的模块的活」：切页、首页重画、推送、上传落地、排版条。

     状态归属：正在看哪一篇 = S.entryKey（core/store.js），口述录音、上传落地、
     地址栏深链都要读它；页面内部的四个（焦点段 / 落库防抖 / 换图模式 / 第几张）
     已进 features/detail.js，外面不需要知道。 */
  const DETAIL = createDetail({
    switchView,
    refreshHomeAfterChange,
    removeEntry,
    openMood,
    openDay,
    openRecorder,
    addEntryMedia,
    transcribeAVBlock,
    noteUndo,
    mediaUrl: (u) => mediaUrl(u),      /* const 在后面才初始化，包一层避开 TDZ */
    photoName,
    avLabel,
    mountRichBar,
    insertSoftBreak,
    deleteDiaryRemote,
    pushDiaryNow,
    scheduleDiaryPush,
    renderDays,
    renderRecents,
    syncHash
  });
  function openEntry(key){ return DETAIL.open(key); }
  function entryBlocks(){ return DETAIL.blocks(); }
  function paintEntryHead(){ return DETAIL.paintHead(); }
  function entryTouched(msg){ return DETAIL.touched(msg); }
  function flushEntryEdit(){ return DETAIL.flush(); }
  function renderEntryPage(){ return DETAIL.render(); }

  /* ===== 我的作品页 ===== */
  /* 一条作品 = 一次「创作」。从 v2.1 起不再有插画组图 / 朋友圈文案，
     作品只记「成片」——没出过片的不进列表，避免列表里躺着一条没有视频的假卡片。 */
  try{
    const w = JSON.parse(localStorage.getItem('sgj_works') || 'null');
    /* 后端连不上时的兜底（见 syncFromServer）。只认有视频的作品——
       老版本塞进来的「方案」占了位却没有片子，正是 D-5 要清掉的假数据 */
    if(Array.isArray(w)) WORKS = w.filter(x => x && Array.isArray(x.videos) && x.videos.length);
  }catch(e){}
  /* now=true：这是用户刚确认过的动作（删了 / 收进一条新片），立刻推，别等防抖 */
  const saveWorks = (now) => {
    try{ localStorage.setItem('sgj_works', JSON.stringify(WORKS)); }catch(e){}
    if(now) pushWorksNow(); else scheduleWorksPush();
  };

  function nowLabel(){
    const d = new Date();
    return `${d.getMonth()+1}月${d.getDate()}日 ${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}`;
  }
  const modeLabel = m => (m === 'slide' ? '幻灯片' : 'AI 动起来');
  /* 媒体地址可能是 /media/x.mp4，也可能是万相返回的临时公网地址。
     作品封面用 `#t=1.6` 让浏览器直接画第 1.6 秒那一帧当封面（前 1 秒是淡入，会是一片空白），
     否则 preload=metadata 的 video 在没悬停时是一片空白。 */
  const mediaUrl = u => (/^https?:/.test(u || '') ? u : API_BASE + u);

  /* 一条作品存的是哪一天：新数据有 date；老数据只有「几号」，
     就按当前年月补成真日期（这批老作品都是本月的，能对上） */
  function workDate(w){
    if(w && isDateKey(w.date)) return w.date;
    if(w && w.day) return `${TODAY.getFullYear()}-${pad2(TODAY.getMonth() + 1)}-${pad2(w.day)}`;
    return '';
  }

  /* 作品的稳定身份（E-4）。后端 work 表的 rowid 会随「整表替换」重排，
     所以 id 由前端生成、跟着作品一起存。老作品没有就补一个并写回去，
     下回刷新还是同一个 id，播放页才不会「刷一下就换了个人」。 */
  let workSeq = 0;
  function newWorkId(){
    workSeq++;
    return `w-${Date.now().toString(36)}-${workSeq.toString(36)}`;
  }
  function normalizeWorks(){
    if(!Array.isArray(WORKS)) return;
    let dirty = false;
    WORKS.forEach((w, i) => {
      if(!w) return;
      if(!w.id){ w.id = `w-legacy-${workDate(w).replace(/-/g, '') || '0000'}-${i}`; dirty = true; }
      if(!Array.isArray(w.videos)) { w.videos = []; dirty = true; }
    });
    if(dirty) saveWorks();
  }

  /* 生成当时的素材快照（E-4）：把「这一刻用了什么」拷成字符串/地址存进作品。
     不拷的话，日记改完、照片删完，作品页就再也说不出自己是用什么做出来的。 */
  function snapDiaryNow(key){
    return (blocksOf(key) || [])
      .filter(b => b.type === 'text' && String(b.value || '').trim())
      .map(b => String(b.value).trim());
  }
  function snapPhotosNow(key){
    return (blocksOf(key) || [])
      .filter(b => b.type === 'img' && b.src)
      .map(b => ({src: b.src, name: photoName(b)}));
  }

  function renderWorks(){
    normalizeWorks();
    const grid = document.getElementById('worksGrid');
    document.getElementById('workCount').textContent = WORKS.length;
    grid.innerHTML = '';
    if(!WORKS.length){
      grid.innerHTML = '<div class="w-empty">还没有作品<br>回首页写下今天 → 点「进入创作」→ 在创作页点「创 作」</div>';
      return;
    }
    WORKS.forEach(w => {
      const vids = w.videos || [];
      const mode = w.mode === 'slide' ? 'slide' : 'ai';
      const title = mode === 'slide' ? '幻灯片成片' : (w.style ? styleCanon(w.style) : 'AI 动起来');
      const card = document.createElement('div');
      card.className = 'w-card';
      card.dataset.id = w.id;
      card.innerHTML = `
        <div class="w-cover" style="background:linear-gradient(160deg, ${styleColor(w.style)} 0%, #FAF3E7 100%)">
          <span class="w-badge ${vids.length ? 'live' : ''}">${vids.length ? '✓ 已成片' : '未出片'}</span>
          <span class="w-mode ${mode}">${modeLabel(mode)}</span>
          ${w.ver > 1 ? `<span class="w-ver">第 ${w.ver} 版</span>` : ''}
          ${w.id === C.newWork ? `<span class="w-new">新 · ${mdLabel(workDate(w)) || ''}</span>` : ''}
          ${vids.length ? `<video src="${mediaUrl(vids[0])}#t=1.6" muted loop playsinline preload="metadata"></video>` : ''}
        </div>
        <div class="w-body">
          <div class="w-title">${mdLabelY(workDate(w)) || '没记日期'} · ${escHtml(title)}</div>
          <div class="w-meta">${escHtml(w.mood || '未标心情')} · ${w.dur ? w.dur + ' 秒' : '—'}${mode === 'ai' && w.shots ? ` · ${w.shots} 镜` : ''}<br>生成于 ${escHtml(w.at || '—')}</div>
          <div class="w-tags">
            ${vids.length
              ? `<span class="w-tag ok">${vids.length > 1 ? `旧版逐镜 · ${vids.length} 段` : '成片 1 条'}</span>`
              : '<span class="w-tag no">未出片</span>'}
            ${hasEntry(workDate(w)) ? '' : '<span class="w-tag no">原日记已删除</span>'}
          </div>
        </div>`;
      const v = card.querySelector('video');
      if(v){
        card.onmouseenter = () => v.play().catch(()=>{});
        card.onmouseleave = () => { v.pause(); };
      }
      card.onclick = () => openWork(w.id);
      grid.appendChild(card);
    });
  }

  /* ---------- 媒体占用：只说数字，不自动删东西 ----------
     以前删一条作品只删记录，文件永久留着 —— 实测攒出过 461 MB 没人认领的孤儿。
     现在文件按内容存（同样的字节只有一份），没人引用的进回收站。
     这里只提示占用和「可回收多少」，删不删由用户点。 */
  async function refreshMediaUse(){
    const el = document.getElementById('mediaUse');
    const btn = document.getElementById('mediaClean');
    if(!el) return;
    let s = null;
    try{
      s = await http('/api/media/stats', {cache: 'no-store'}).then(x => x.json());
    }catch(e){
      el.textContent = '';
      return;
    }
    if(!s || !s.ok){ el.textContent = ''; return; }
    mediaStats = s;
    el.textContent = `媒体 ${s.total_mb} MB`
      + (s.reclaim_mb >= 1 ? ` · 可回收 ${s.reclaim_mb} MB` : '')
      + (s.trash_mb >= 1 ? ` · 回收站 ${s.trash_mb} MB` : '');
    /* 只在「真的有人能收」时才给按钮：回收站里的东西不归这个按钮管，
       摆一个点了没反应的「清理」比不摆更糟。 */
    if(btn){
      btn.classList.toggle('hidden', !(s.reclaim_mb >= 1));
      btn.title = '清理没有任何作品/日记引用的文件（先移进回收站）';
    }
  }

  document.getElementById('mediaClean').onclick = () => {
    const s = mediaStats || {};
    askConfirm({
      title: '清理没人引用的文件？',
      text: `只清理没有任何作品、日记引用的文件${s.reclaim_mb ? `（约 ${s.reclaim_mb} MB）` : ''}。`
        + '它们会先进回收站，不会立刻删除 —— 需要的话还能搬回来。正在生成的任务不受影响。',
      ok: '清理',
      onOk: async () => {
        try{
          /* 不能只看 body：后端 500 也会带回一段 JSON，把它读成「没有需要清理的文件」
             就等于骗用户「清过了」，其实回收站一个文件都没动。 */
          const resp = await http('/api/media/gc?dry_run=false', {method: 'POST'});
          const r = await resp.json().catch(() => ({}));
          if(!resp.ok || r.ok === false) throw new Error(r.error || ('HTTP ' + resp.status));
          noteGlobal(r.count ? `已收进回收站 ${r.count} 个文件 · ${r.freed_mb} MB` : '没有需要清理的文件');
          refreshMediaUse();
        }catch(e){
          noteGlobal('清理失败：' + String(e.message || e).slice(0, 60));
          refreshMediaUse();          /* 失败时按钮得留下，用户才好重试 */
        }
      }
    });
  };

  /* 一次「创作」成功 → 记一条作品。重新编辑再创作就是新的一条，不覆盖旧的。
     素材（文字段落 / 照片）在这里拍快照，之后日记怎么改都不影响这条作品。 */
  function saveWork(o){
    const w = {
      id: newWorkId(),
      day: keyToDate(S.selKey) ? keyToDate(S.selKey).getDate() : 0,   /* 旧字段留着，兼容老作品 */
      date: S.selKey,
      mode: o.mode,
      style: o.mode === 'ai' ? (o.style || C.style) : '',
      light: o.mode === 'ai' ? (o.light != null ? o.light : C.light) : '',
      dur: o.dur || 0,
      mood: S.moods[S.selKey] || '',
      at: nowLabel(),
      shots: o.shots || 0,
      /* 逐段明细：「再改一版」要靠它把上次的片段带回来，只重出改过的那一段。
         没有它就只能整条重做，等于把用户的钱再烧一遍。 */
      segs: o.segs || null,
      /* 用到了哪些自己拍的视频（幻灯片没有段表，只能单独记一份）。
         落库走 assets 这一列 —— 不为了一个列表去动表结构。 */
      clips: Array.isArray(o.clips) ? o.clips : null,
      assets: o.assets || (Array.isArray(o.clips) && o.clips.length ? {clips: o.clips} : undefined),
      from: o.from || null,
      ver: o.ver || 1,
      videos: o.videos || [],
      _bgm: C.bgm,            /* 配乐跟着作品存：再改一版时沿用（幻灯片路径） */
      snapDiary: snapDiaryNow(S.selKey),
      snapPhotos: snapPhotosNow(S.selKey)
    };
    WORKS.unshift(w);
    C.newWork = w.id;
    saveWorks(true);      /* 用户刚等到一条片，刷新不能把它弄丢 */
    renderWorks();
    return w;
  }

  /* ============================================================
     作品播放页（E-3）
     ------------------------------------------------------------
     为什么要单独一页：作品列表只能看个封面，播放页才回答三个问题——
       1. 这条片子长什么样（左，9:16 原尺寸，多镜可切）
       2. 它是用什么做出来的（右，生成那一刻的日记与照片快照）
       3. 想改怎么办（底部「重新编辑」回到那一天，改完存成新的一条）
     ============================================================ */

  function findWork(id){
    return WORKS.find(w => w && w.id === id) || null;
  }

  function openWork(id){
    const w = findWork(id);
    if(!w) return;
    S.workId = w.id;
    S.seg = 0;
    switchView('work');
  }

  function workSegCount(w){
    return ((w && w.videos) || []).filter(Boolean).length;
  }

  /* 素材：优先用出片时的快照；老作品没快照就按当天日记现取，并在标题旁挂一个诚实的标签 */
  function workMaterial(w){
    const key = workDate(w);
    const hasSnap = !!(w && Array.isArray(w.snapDiary));
    const texts = hasSnap
      ? w.snapDiary.map(s => String(s || '').trim()).filter(Boolean)
      : String(textOf(key) || '').split('\n').map(s => s.trim()).filter(Boolean);
    const photos = (w && Array.isArray(w.snapPhotos))
      ? w.snapPhotos.filter(p => p && p.src)
      : (blocksOf(key) || []).filter(b => b.type === 'img' && b.src)
          .map(b => ({src: b.src, name: photoName(b)}));
    /* 视频：这条片子真的用上了 —— 段表里 kind=video 的那几段（用户自己拍的现场）。
       录音不参与成片，但用户想知道「这条作品用到了哪些素材」，所以也列出来并标清楚。
       三个来源都要认：
         · AI 作品 → w.segs 里的 video 段（真的拼进片子了）
         · 幻灯片作品 → 出片时存的 w.clips / w.assets.clips（幻灯片没有段表）
         · 老幻灯片作品没存 → 按当天日记里的视频块现取（和照片兜底同一口径） */
    const rawClips = []
      .concat(Array.isArray(w && w.segs) ? w.segs.filter(s => s && s.kind === 'video') : [])
      .concat(Array.isArray(w && w.clips) ? w.clips : [])
      .concat(w && w.assets && Array.isArray(w.assets.clips) ? w.assets.clips : []);
    if(!rawClips.length && w && w.mode === 'slide'){
      (blocksOf(key) || []).filter(b => b.type === 'video' && b.src).forEach(b => rawClips.push(b));
    }
    const seenClip = new Set();
    const clips = [];
    rawClips.forEach(s => {
      const src = s && (s.src || s.video);
      if(!src || seenClip.has(src)) return;
      seenClip.add(src);
      clips.push({kind: 'video', src,
                  name: s.videoName || s.name || '你拍的视频', dur: Number(s.dur) || 0});
    });
    const seen = new Set(clips.map(c => c.src));
    const audios = (blocksOf(key) || [])
      .filter(b => b.type === 'audio' && b.src && !seen.has(b.src))
      .map(b => ({kind: 'audio', src: b.src, name: b.name || '录音',
                  dur: Number(b.dur) || 0}));
    return {key, hasSnap, texts, photos, clips, audios};
  }

  function renderWorkPage(){
    const w = findWork(S.workId);
    if(!w){ switchView('works'); return; }
    const mode = w.mode === 'slide' ? 'slide' : 'ai';
    const vids = (w.videos || []).filter(Boolean);
    const m = workMaterial(w);

    document.getElementById('workTitle').textContent =
      `${mdLabelY(m.key) || '没记日期'} · ${mode === 'slide' ? '幻灯片成片' : (w.style ? styleCanon(w.style) : 'AI 动起来')}`;
    document.getElementById('workSub').textContent =
      `生成于 ${w.at || '—'}` + (w.dur ? ` · 成片 ${w.dur} 秒` : '');
    const modeEl = document.getElementById('workMode');
    modeEl.textContent = mode === 'slide' ? '幻灯片 · 0 元' : 'AI 动起来';
    modeEl.className = 'page-sub wk-head-mode' + (mode === 'slide' ? ' slide' : '');

    /* 视频：一镜一 src，切镜就换源 */
    const vd = document.getElementById('workVideo');
    const none = document.getElementById('workNoVideo');
    if(vids.length){
      vd.classList.remove('hidden');
      none.classList.add('hidden');
      if(S.seg >= vids.length) S.seg = 0;
      const src = mediaUrl(vids[S.seg]);
      if(vd.getAttribute('src') !== src){
        vd.setAttribute('src', src);
        vd.load();
      }
    }else{
      vd.classList.add('hidden');
      none.classList.remove('hidden');
      none.textContent = '这条作品没留下片子 —— 可能是出片失败后被记了下来';
    }
    /* 地址失效（media 目录被清过）时别留一块黑屏：说清楚是片子打不开，不是还在加载 */
    vd.onerror = () => {
      if(!vd.getAttribute('src')) return;
      none.textContent = '这段片子打不开了 —— 源文件可能已经被清理';
      none.classList.remove('hidden');
    };
    vd.onloadeddata = () => { if(vids.length) none.classList.add('hidden'); };

    const segsEl = document.getElementById('workSegs');
    segsEl.innerHTML = '';
    const many = vids.length > 1;
    segsEl.classList.toggle('hidden', !many);
    if(many){
      vids.forEach((u, i) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'wk-seg' + (i === S.seg ? ' on' : '');
        b.textContent = `第 ${i + 1} 镜`;
        b.onclick = () => {
          S.seg = i;
          renderWorkPage();
          const v = document.getElementById('workVideo');
          if(v) v.play().catch(() => {});
        };
        segsEl.appendChild(b);
      });
    }
    document.getElementById('workStageTip').textContent = many
      ? `${vids.length} 镜 · 点上面切换 · 手机上点播放器右下角可全屏`
      : '手机上点播放器右下角可以全屏看';

    /* 右栏：日记快照 */
    const dEl = document.getElementById('workDiary');
    dEl.innerHTML = '';
    if(m.texts.length){
      m.texts.forEach(t => {
        const p = document.createElement('p');
        p.textContent = t;
        dEl.appendChild(p);
      });
    }else{
      dEl.innerHTML = '<div class="wk-none">这天只有照片，没有写字</div>';
    }
    document.getElementById('workSnapTag').classList.toggle('hidden', m.hasSnap);

    /* 右栏：照片快照 */
    const pEl = document.getElementById('workPhotos');
    pEl.innerHTML = '';
    if(m.photos.length){
      m.photos.forEach(p => {
        const d = document.createElement('div');
        d.className = 'wk-photo';
        d.title = `${p.name || '照片'} · 点开看原图`;
        d.innerHTML = `<img src="${mediaUrl(p.src)}" alt="${escHtml(p.name || '照片')}" loading="lazy">
          <span>${escHtml(p.name || '照片')}</span>`;
        d.onclick = () => window.open(mediaUrl(p.src), '_blank');
        pEl.appendChild(d);
      });
    }else{
      pEl.innerHTML = '<div class="wk-none">这条作品没有用到照片</div>';
    }

    /* 右栏：视频 / 录音。视频是成片里真的用到的；录音不参与成片，写清楚免得误会 */
    const mdBlock = document.getElementById('workMediaBlock');
    const mdEl = document.getElementById('workMedia');
    if(mdEl){
      mdEl.innerHTML = '';
      const items = m.clips.concat(m.audios);
      if(items.length){
        items.forEach(it => {
          const d = document.createElement('div');
          d.className = 'wk-photo';
          const sec = Math.max(1, Math.round(it.dur || 0));
          d.title = `${it.name} · ${it.kind === 'video' ? `视频 · ${sec} 秒 · 已拼进成片` : '录音 · 不参与成片'}`;
          d.innerHTML = it.kind === 'video'
            ? `<video src="${mediaUrl(it.src)}#t=0.2" muted playsinline preload="metadata"></video>
               <span class="wk-media-tag">视频 · ${sec}s</span>
               <span>${escHtml(it.name)}</span>`
            : `<i class="wk-audio-glyph">🎙</i>
               <span class="wk-media-tag">录音 · 不进成片</span>
               <span>${escHtml(it.name)}</span>`;
          d.onclick = () => window.open(mediaUrl(it.src), '_blank');
          mdEl.appendChild(d);
        });
        if(mdBlock) mdBlock.classList.remove('hidden');
      }else{
        mdEl.innerHTML = '<div class="wk-none">这条作品没有用到视频或录音</div>';
        if(mdBlock) mdBlock.classList.remove('hidden');
      }
    }

    /* 右栏：元信息 */
    const rows = [
      ['成片方式', mode === 'slide' ? '幻灯片（本地渲染）' : 'AI 逐镜生成'],
      mode === 'ai' ? ['风格', w.style ? styleCanon(w.style) : '—'] : null,
      ['时长', w.dur ? w.dur + ' 秒' : '—'],
      mode === 'ai' ? ['段落', `${w.shots || vids.length} 段 · ${vids.length > 1 ? `旧版逐镜 ${vids.length} 段` : (vids.length ? '已拼成 1 条' : '未出片')}`] : ['屏数', `${(w.screens || w.shots || '—')} 屏`],
      ['心情', w.mood || '未标'],
      ['素材', `${m.texts.length} 段文字 · ${m.photos.length} 张照片`
        + (m.clips.length ? ` · ${m.clips.length} 段视频` : '')
        + (m.audios.length ? ` · ${m.audios.length} 段录音（不进成片）` : '')],
      ['生成于', w.at || '—']
    ].filter(Boolean);
    document.getElementById('workMeta').innerHTML = rows
      .map(([k, v]) => `<div class="wk-row"><span class="wk-k">${k}</span><span class="wk-v">${escHtml(String(v))}</span></div>`)
      .join('');

    document.getElementById('workNote').textContent = m.hasSnap
      ? '素材是出片那一刻的快照 —— 之后改日记、删照片，这条作品都不会跟着变'
      : '这条是老作品，没留素材快照 —— 右边是按当天日记现取的，日记改了这里也会跟着变';
    delete document.getElementById('workNote').dataset.keep;

    /* 没有片子就没有可分享的东西 —— 按钮直接不出现，不留一个点了没反应的假按钮 */
    const sb = document.getElementById('workShare');
    if(sb) sb.classList.toggle('hidden', !vids.length);

    closeShareMenu();
  }

  /* 重新编辑：回到那一天，带上当时的模式与风格；改完「创 作」会存成新的一条。
     D-17 起多带一样东西：**当时的逐段片段**（w.segs）。有了它，改一版就只需要
     重出真正改过的那一段，其余直接沿用 —— 既不重复扣费，也不用干等四遍。 */
  function reeditWork(w){
    if(!w) return;
    const key = workDate(w);
    const mode = w.mode === 'slide' ? 'slide' : 'ai';
    const hasSegs = mode === 'ai' && Array.isArray(w.segs) && w.segs.length > 0;
    closeShareMenu();
    if(key && key !== S.selKey) selectKey(key);
    setMode(mode);
    S.workId = '';

    /* 编辑态必须在 switchView('create') 之前设好：
       openCreate 一进去就要按「有没有来源作品」决定按钮文案和编辑条。 */
    if(hasSegs){
      C.editFrom = w.id;
      C.editVer = (w.ver || 1) + 1;
      /* 改一版时人关心的是分镜，不是那 500 字日记 —— 默认收起，省一屏 */
      diaryOpen = false;
      /* 老作品的风格名可能已经下线（吉卜力/像素风…），必须先归一：
         否则风格格不亮、且会被判成「换了风格」而整条重出。 */
      C.style0 = styleCanon(w.style || '');
      /* 光：老作品没有 light 列，就按老风格名反推 ——
         吉卜力 → 暖光日常，新海诚 → 逆光青春；再不行落到该档第一个。
         不这么写，老作品一进编辑页光就丢了，重出时整片光线会变。 */
      C.light0 = lightCanon(w.light || w.style || '') || (lightsOf(C.style0)[0] || {}).name || '';
      C.base = JSON.parse(JSON.stringify(w.segs));
      C.shots = w.segs.map(s => ({...s, state: '', stateText: '', revised: s.revised || 0, dirty: false}));
      /* 人物表 / 场景表跟着作品回来：这是删除后重出还能「同一个人」的唯一依据 ——
         老作品没有这一列，退回空表，出片端会按 prompt 里的文字描述画（跟以前一样）。 */
      C.cast = (Array.isArray(w.characters) ? w.characters : []).map(c => ({...c, aka: (c.aka || []).slice()}));
      C.places = (Array.isArray(w.scenes) ? w.scenes : []).map(s => ({...s, aka: (s.aka || []).slice()}));
      C.bgm = bgmNorm(w._bgm);              /* 配乐沿用上次的选择（老作品 true→温柔） */
      if(w.style){                            /* 直接赋值：不走 selectStyle 那套「要重排」的文案 */
        C.style = C.style0;
        C.light = C.light0;
      }
      C.boardKey = boardKeyNow();              /* 必须在 C.style 之后算，否则会被判成「风格变了」 */
    }else{
      C.editFrom = ''; C.base = []; C.editVer = 1; C.style0 = ''; C.light0 = ''; C.light0 = '';
      C.cast = []; C.places = [];
      C.bgm = 'soft';                       /* 全新创作回到默认「温柔」 */
    }

    switchView('create');
    renderLightRow();
    if(!hasSegs && mode === 'ai' && w.style) selectStyle(styleCanon(w.style));
    if(hasSegs){
      renderShots();
      renderCreateMeta();
      refreshEditBar();
      setCreateStatus('idle',
        `正在改「${mdLabelY(key) || '那天'}」那条 · 原片不动 · 拼好存成第 ${C.editVer} 版`);
      return;
    }
    refreshEditBar();
    setCreateStatus('idle',
      `已回到 ${mdLabelY(key) || '那天'} 的素材 · 这里的改动会存成一条新作品，原来那条不动`);
  }

  document.getElementById('workBack').onclick = () => switchView('works');
  document.getElementById('workReedit').onclick = () => reeditWork(findWork(S.workId));

  /* 删掉一条作品：只删这条记录，片子文件留在服务器上，日记与照片更不受影响。
     删了就没有了，所以走确认框（不是撤销条）。 */
  document.getElementById('workDel').onclick = () => {
    const w = findWork(S.workId);
    if(!w) return;
    askConfirm({
      title: '删掉这条作品？',
      text: `${mdLabelY(workDate(w)) || '这一天'} 的这条片子会从作品列表里消失，没有撤销。`
        + `日记和照片不受影响 —— 想再做一条，回那天重新编辑就行。`,
      ok: '删除',
      danger: true,
      onOk: () => {
        WORKS = WORKS.filter(x => x && x.id !== w.id);
        saveWorks(true);      /* 不可撤销的动作：先落库，再说「已删除」 */
        S.workId = '';
        S.worksTab = 'list';
        closeShareMenu();
        switchView('works');
        noteGlobal('已删除这条作品');
      }
    });
  };

  /* ---------- 分享：两个选项 ----------
     1. 保存到本地：同源就 fetch 成 blob 另存；跨域拿不到文件（万相临时地址）就开新窗口 + 给步骤
     2. 用微信发给朋友：浏览器**没有**「打开微信的选人界面」这种能力，
        能做到的最接近一步是 navigator.share —— 系统分享面板里就有微信，
        选微信就进微信的「发送给」对话框（和手动转发一模一样）。
        浏览器不支持文件分享时，先把文件下下来，再给「拖进微信」的分步说明，
        不摆一个点了没反应的按钮。 */
  const shareMenuEl = document.getElementById('workShareMenu');
  const shareBtnEl = document.getElementById('workShare');

  function closeShareMenu(){
    if(shareMenuEl) shareMenuEl.classList.add('hidden');
  }

  /* 探针：用一个空 mp4 File 问浏览器「你能分享文件吗」。
     不碰网络、不碰真片子，桌面 Chrome 会答不能、手机 Safari/Chrome 会答能。 */
  function canShareFiles(){
    try{
      if(!navigator.canShare) return false;
      const probe = new File([new Blob([''], {type: 'video/mp4'})], 'probe.mp4', {type: 'video/mp4'});
      return !!navigator.canShare({files: [probe]});
    }catch(e){ return false; }
  }

  function shareFileName(w, i){
    const key = (workDate(w) || '').replace(/-/g, '.') || '今天';
    return `拾光机-${key}${workSegCount(w) > 1 ? `-第${i + 1}镜` : ''}.mp4`;
  }

  function noteFlash(msg){
    const el = document.getElementById('workNote');
    if(!el) return;
    if(!el.dataset.keep) el.dataset.keep = el.textContent;
    el.textContent = msg;
    clearTimeout(noteFlash._t);
    noteFlash._t = setTimeout(() => {
      el.textContent = el.dataset.keep || el.textContent;
      delete el.dataset.keep;
    }, 4200);
  }

  function openShareMenu(){
    const w = findWork(S.workId);
    if(!w) return;
    const vids = (w.videos || []).filter(Boolean);
    if(!vids.length) return;
    const i = Math.min(S.seg, vids.length - 1);
    const canNative = canShareFiles();
    const items = [
      `<button type="button" data-act="download">
         <b>保存到本地</b><small>存成 mp4 · ${escHtml(shareFileName(w, i))}</small>
       </button>`,
      `<button type="button" data-act="wechat">
         <b>用微信发给朋友</b><small>${canNative ? '弹系统分享，选微信 → 挑联系人' : '先存到本机，再拖进微信聊天框'}</small>
       </button>`,
      `<div class="wk-sh">${canNative
        ? '网页没法直接打开微信的联系人列表，走的是系统分享 —— 面板里选微信就进「发送给」'
        : '这个浏览器不支持分享文件：点第二项会先下载，再按提示拖进微信'}</div>`
    ];
    shareMenuEl.innerHTML = items.join('');
    shareMenuEl.classList.remove('hidden');
  }

  /* 注意：这里**故意不走 core/api.js 的 http()** —— 它拿的是成片/素材的绝对地址
     （可能是阿里云的临时 OSS 链接，不在 /api 下），既要能跨域，也不该带 API_BASE
     前缀和口令 cookie 的处理。媒体下载与接口调用是两回事。 */
  async function fetchBlob(url){
    const r = await fetch(url);
    if(!r.ok) throw new Error('HTTP ' + r.status);
    const blob = await r.blob();
    if(!blob.size) throw new Error('文件是空的');
    return blob;
  }

  function saveBlob(blob, name){
    const href = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = href;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 10000);
  }

  /* 取文件并另存。成功 true；失败（跨域 / 地址过期）开新窗口并返回 false，
     调用方据此决定是「已下载，接着这样发」还是「下不来，手动存」—— 不假报成功。 */
  async function fetchAndSave(btn){
    const w = findWork(S.workId);
    if(!w) return false;
    const vids = (w.videos || []).filter(Boolean);
    const i = Math.min(S.seg, vids.length - 1);
    const url = mediaUrl(vids[i]);
    const name = shareFileName(w, i);
    const old = btn ? btn.innerHTML : '';
    if(btn){ btn.disabled = true; btn.textContent = '正在取文件…'; }
    try{
      const blob = await fetchBlob(url);
      saveBlob(blob, name);
      noteFlash(`已保存 ${name}（${(blob.size / 1048576).toFixed(1)} MB）· 在浏览器的下载里`);
      return true;
    }catch(err){
      window.open(url, '_blank');
      return false;
    }finally{
      if(btn){ btn.disabled = false; btn.innerHTML = old; }
    }
  }

  /* 「保存到本地」下不来时不能默默开个新窗口就完事：地址过期/跨域是常见情况，
     用户只会觉得「点了没反应」。给一份手动保存的步骤，比假装成功诚实。 */
  async function downloadWork(btn){
    const ok = await fetchAndSave(btn);
    if(!ok){
      showSaveGuide('这条片子的地址不允许网页直接下载（多半是 AI 生成的临时地址），'
        + '已经在新窗口打开，可以按下面三步另存。', 'save');
    }
  }

  /* 用微信发：能调系统分享就调（面板里选微信 = 微信的「发送给」界面）；
     调不了就先把文件存下来，再给「拖进微信」的分步说明。 */
  async function wechatShareWork(btn){
    const w = findWork(S.workId);
    if(!w) return;
    const vids = (w.videos || []).filter(Boolean);
    if(!vids.length) return;
    const i = Math.min(S.seg, vids.length - 1);
    if(canShareFiles()){
      const old = btn ? btn.innerHTML : '';
      if(btn){ btn.disabled = true; btn.textContent = '准备中…'; }
      try{
        const blob = await fetchBlob(mediaUrl(vids[i]));
        const file = new File([blob], shareFileName(w, i), {type: blob.type || 'video/mp4'});
        if(navigator.canShare && navigator.canShare({files: [file]})){
          closeShareMenu();
          await navigator.share({
            files: [file],
            title: `拾光机 · ${mdLabelY(workDate(w)) || '这一天'}`,
            text: '拾光机 · 拾起一天，还给一天'
          });
          return;
        }
      }catch(err){
        if(err && err.name === 'AbortError') return;      /* 自己点了取消，不算失败 */
        /* 其它错误往下走：改成「先存再拖」 */
      }finally{
        if(btn){ btn.disabled = false; btn.innerHTML = old; }
      }
    }
    const ok = await fetchAndSave(btn);
    showSaveGuide(ok
      ? '文件已经存到本机了，接着把它发到微信：'
      : '这条片子的地址不允许网页直接下载（多半是 AI 生成的临时地址），已经在新窗口打开，可以右键另存。', 'wechat');
  }

  function showSaveGuide(reason, mode){
    if(document.getElementById('wkGuideMask')) return;
    let touch = false;
    try{ touch = window.matchMedia('(pointer:coarse)').matches; }catch(e){}
    const isWx = mode === 'wechat';
    const steps = isWx
      ? (touch
          ? ['视频已经存到相册或「文件」里', '打开微信，进入要发的那个人 / 群聊', '点输入框右边的「＋」→ 相册（或文件）→ 选刚存的视频']
          : ['视频已经存到浏览器的「下载」文件夹', '打开微信，进入要发的那个人 / 群聊', '把文件直接拖进聊天输入框（或点「＋」→ 文件）就能发'])
      : (touch
          ? ['让这段片子播起来（点一下画面）', '长按画面，选「存储视频」或「下载视频」', '到相册或「文件」里就能找到它']
          : ['在画面上点鼠标右键', '选「视频另存为…」', '存到本地，就能发给别人了']);
    const mask = document.createElement('div');
    mask.className = 'wk-guide-mask';
    mask.id = 'wkGuideMask';
    mask.innerHTML = `<div class="wk-guide">
        <h4>${isWx ? '最后一步：发到微信' : '怎么把这段片子存下来'}</h4>
        <p class="sub">${escHtml(reason || (isWx ? '按下面三步发出去。' : '这个浏览器没有一键分享，按下面的步骤手动存。'))}</p>
        <ol>${steps.map((s, i) => `<li><b>${i + 1}</b><span>${escHtml(s)}</span></li>`).join('')}</ol>
        <button class="wk-guide-close" type="button">知道了</button>
      </div>`;
    mask.addEventListener('click', e => {
      if(e.target === mask || e.target.classList.contains('wk-guide-close')) mask.remove();
    });
    document.body.appendChild(mask);
  }

  if(shareBtnEl){
    shareBtnEl.onclick = e => {
      e.stopPropagation();
      if(!shareMenuEl.classList.contains('hidden')){ closeShareMenu(); return; }
      openShareMenu();
    };
  }
  if(shareMenuEl){
    shareMenuEl.onclick = e => {
      const b = e.target.closest('button[data-act]');
      if(!b) return;
      const act = b.dataset.act;
      if(act !== 'wechat') closeShareMenu();
      if(act === 'download') downloadWork(b);
      if(act === 'wechat') wechatShareWork(b);
    };
  }
  document.addEventListener('click', e => {
    if(shareMenuEl && !shareMenuEl.contains(e.target)) closeShareMenu();
  });

  /* 左栏「全部」→ 日记本 */
  const allBtn = document.querySelector('.recent .sec-title span');
  if(allBtn) allBtn.onclick = () => switchView('diary');

  /* ===== 风格库：表与纯函数已搬去 create/style.js，这里只做装配 =====
     风格 / 光影的界面要联动「分镜要不要重排」「状态栏说什么」，
     那些归分镜与出片那边；用 deps 注入，style.js 不反向依赖它们。 */
  const styleUI = createStyleUI({
    onStatus: setCreateStatus,
    renderShots,
    createSubText,
    renderCreateMeta,
    refreshStaleChip,
    refreshScriptBtn
  });

  /* 同名包装：调用点一个都不用改（和「同名 import 回原处」是同一套做法） */
  function renderStyleGrid(){ return styleUI.renderStyleGrid(); }
  function renderLightRow(){ return styleUI.renderLightRow(); }
  function renderStyleRec(r){ return styleUI.renderStyleRec(r); }
  function selectStyle(name){ return styleUI.selectStyle(name); }
  function selectLight(name){ return styleUI.selectLight(name); }
  function syncStyleFold(){ return styleUI.syncStyleFold(); }
  function setStyleFold(v){ styleUI.setFold(v); }

  /* 「生成分镜脚本」按钮的文案跟状态走：没选风格 → 可以生成 → 需要重排 → 可再生成 */
  function refreshScriptBtn(){
    const b = document.getElementById('btnScript');
    if(!b) return;
    b.disabled = false;
    b.classList.remove('stale');
    const t = b.querySelector('.bs-t'), s = b.querySelector('.bs-s');
    if(!t || !s) return;
    const n = Math.max(2, Math.min(6, Math.round(C.dur / 5)));
    if(!C.style){
      t.textContent = '生成分镜脚本';
      s.textContent = '先在上面选一个风格';
      return;
    }
    if(!C.shots.length || !C.boardKey){
      t.textContent = '生成分镜脚本';
      s.textContent = `按「${C.style}」排约 ${n} 段 · 一般 10–30 秒`;
      return;
    }
    const why = staleReason();
    if(why === 'text'){
      t.textContent = '日记改了，重新生成 ↺';
      s.textContent = '下面还是改之前那版分镜';
      b.classList.add('stale');
    }else if(why){
      t.textContent = '按新风格重新生成 ↺';
      s.textContent = why === 'dur' ? '时长变了，下面还是旧分镜' : '风格变了，下面还是旧分镜';
      b.classList.add('stale');
    }else{
      t.textContent = '重新生成分镜脚本 ↺';
      s.textContent = '不满意就再点一次，每次都是新排法';
    }
  }

  /* 换了风格、时长，或者改了日记，分镜就跟不上了 —— 提示一下，别让用户以为已经重排了 */
  function refreshStaleChip(){
    const isAI = C.mode === 'ai';
    const stale = isAI && !!staleReason();
    const title = document.getElementById('createListTitle');
    if(title) title.textContent = isAI ? (stale ? '分镜脚本 · 待重排' : '分镜脚本') : '分屏预览';
    refreshScriptBtn();
    updatePreviewCaption();
  }

  /* 日记内容的指纹：改了字、加了照片、加了录音/视频、删了任何一样都会变。
     分镜是照着某一版日记排的，内容一变就该提示重排 —— 只比日期/风格/时长会漏掉这一种。
     音视频不进分镜（后端忽略），但它们改变「素材是什么」这件事本身，照样要提醒重排。 */
  /* 指纹算法在 data/diary.js（blocksSig）；这里只负责「算哪一天的」 */
  function contentSig(){ return blocksSig(blocksOf(S.selKey)); }

  function boardKeyNow(){ return `${S.selKey}|${C.style}|${C.dur}|${contentSig()}`; }

  /* 分镜为什么过期了？返回 day / style / dur / text，没过期返回空 */
  function staleReason(){
    if(!C.boardKey) return '';
    const p = C.boardKey.split('|');
    if(p[0] !== S.selKey) return 'day';
    if(p[1] !== C.style) return 'style';
    if(p[2] !== String(C.dur)) return 'dur';
    if(p[3] !== contentSig()) return 'text';
    return '';
  }

  /* ===== 时长（只影响 AI 模式：一镜约 5 秒，10–60 秒对应 2–6 镜） ===== */
  document.querySelectorAll('#durRow button').forEach(b => {
    b.onclick = () => {
      document.querySelectorAll('#durRow button').forEach(x => x.classList.remove('on'));
      b.classList.add('on');
      C.dur = parseInt(b.dataset.sec, 10);
      refreshStaleChip();
      renderCreateMeta();
      const sub = document.getElementById('createSub');
      if(sub) sub.textContent = createSubText();
      setCreateStatus('idle', C.shots.length
        ? `时长改成 ${C.dur} 秒 · 分镜还是旧的，点「按新风格重新生成 ↺」`
        : `时长 ${C.dur} 秒 · 接着点「生成分镜脚本」`);
    };
  });

  /* ===== 生成（真实 API 优先，失败自动降级演示模式） ===== */
  /* ===== 成片方式切换 ===== */
  const modeRowEl = document.getElementById('modeRow');
  function setMode(m){
    C.mode = m;
    modeRowEl.querySelectorAll('.mode').forEach(x => x.classList.toggle('on', x.dataset.mode === m));
    const stylesBlockEl = document.getElementById('stylesBlock');
    if(stylesBlockEl) stylesBlockEl.classList.toggle('hidden', m !== 'ai');   /* 风格只在 AI 模式下有意义 */
    refreshEstimate();
    /* 正站在创作页里切模式：必须整套重画（风格格 / 日记区 / 分镜区都在 openCreate 里），
       只翻可见性会留下一页空格子（V2-50） */
    const cv = document.getElementById('view-create');
    if(cv && !cv.classList.contains('hidden')) openCreate();
  }
  modeRowEl.querySelectorAll('.mode').forEach(x => x.addEventListener('click', () => setMode(x.dataset.mode)));
  setMode('slide');

  /* 代价说明弹层 */
  document.getElementById('costHelp').onclick = () => {
    if(document.getElementById('costMask')) return;
    const mask = document.createElement('div');
    mask.className = 'cost-mask';
    mask.id = 'costMask';
    mask.innerHTML = `
      <div class="cost-card">
        <h4>两种方式差在哪</h4>
        <table>
          <tr><th></th><th>幻灯片</th><th>让照片动起来</th></tr>
          <tr><td>画面</td><td>你的原图 + 缓慢推拉</td><td>AI 以照片为首帧重绘</td></tr>
          <tr><td>出片</td><td>约 30 秒</td><td>每镜约 4 分钟</td></tr>
          <tr><td>费用</td><td>0 元</td><td>约 0.3–0.5 元/镜</td></tr>
          <tr><td>真实度</td><td>100% 原图</td><td>可能变形、可能加戏</td></tr>
          <tr><td>可控性</td><td>所见即所得</td><td>需挑风格，出片较慢</td></tr>
        </table>
        <button class="close">知道了</button>
      </div>`;
    mask.addEventListener('click', e => {
      if(e.target === mask || e.target.classList.contains('close')) mask.remove();
    });
    document.body.appendChild(mask);
  };

  /* ============================================================
     创作页：先看分镜 / 分屏，改完再出片
     ------------------------------------------------------------
     首页只负责「选成片方式 + 进入创作」。真正的编辑和出片都在这一页：
       · AI 模式：编剧 agent 先排分镜 → 点句子原地改 → 点「创 作」逐段生成，最后拼成一条成片
       · 幻灯片模式：没有 AI 分镜，这一页展示「文字/照片会怎么切屏」，
         点文字直接改（写回当天的块序列），点「创 作」才真的渲染
     这样「生成」不再是一键黑盒，用户改的每一句都真的进了片子。
     ============================================================ */

  const shotList = document.getElementById('shotList');
  const btnMake = document.getElementById('btnMake');
  const btnStop = document.getElementById('btnStop');

  /* 播放器元素：v0.8 起是真进度条，出片后能拖着看 */
  const screenVideo = document.getElementById('screenVideo');
  const playerTime = document.getElementById('playerTime');
  const seekTrack = document.getElementById('seekTrack');
  const seekFill = document.getElementById('seekFill');
  const seekKnob = document.getElementById('seekKnob');
  const playBtn = document.getElementById('playBtn');
  let previewSec = 0;             /* 没出片时的「名义时长」：进度条只显示，拖不动 */
  let seekDragging = false;

  /* 这段的 pad2 已搬到 core/util.js（import 绑定在模块执行前就绪，不会死区）。
     下面两个仍必须是函数声明：初始化时 refreshStaleChip() → updatePreviewCaption()
     会在这行之前就调用它们，用 const 箭头函数会形成暂时性死区（V2-01）。 */
  function fmtSec(sec){ return `${pad2(Math.floor(sec / 60))}:${pad2(Math.round(sec % 60))}`; }
  function createKey(){ return `${S.selKey}|${C.mode}`; }
  let lastResult = null;          /* 本页最近一次成片：切到别的页面再回来不丢 */

  function setCreateStatus(kind, text){
    const bar = document.querySelector('.create-status');
    const badge = document.getElementById('createBadge');
    if(!bar || !badge) return;
    bar.classList.toggle('bad', kind === 'bad');
    bar.classList.toggle('warn', kind === 'warn');
    badge.textContent = kind === 'ok' ? '✓' : kind === 'bad' ? '！' : kind === 'warn' ? '!' : '·';
    document.getElementById('createStatus').textContent = text;
  }

  /* ---------- 播放器 ---------- */
  function paintProgress(pct){
    const p = Math.max(0, Math.min(100, pct));
    if(seekFill) seekFill.style.width = p + '%';
    if(seekKnob) seekKnob.style.left = p + '%';
    return p;
  }

  function videoReady(){
    return !!screenVideo && !screenVideo.classList.contains('hidden')
      && isFinite(screenVideo.duration) && screenVideo.duration > 0;
  }

  function paintTime(){
    if(!playerTime) return;
    const ready = videoReady();
    const total = ready ? screenVideo.duration : previewSec;
    const cur = ready ? screenVideo.currentTime : 0;
    playerTime.textContent = `${fmtSec(cur)} / ${fmtSec(total || 0)}`;
  }

  function paintAll(){
    const ready = videoReady();
    if(seekTrack) seekTrack.classList.toggle('novideo', !ready);
    paintProgress(ready ? screenVideo.currentTime / screenVideo.duration * 100 : 0);
    paintTime();
  }

  /* 点哪跳到哪；按住还能拖（pointer 事件统一处理鼠标和手指） */
  function seekTo(clientX){
    if(!videoReady() || !seekTrack) return;
    const r = seekTrack.getBoundingClientRect();
    if(!r.width) return;
    const p = Math.max(0, Math.min(1, (clientX - r.left) / r.width));
    screenVideo.currentTime = p * screenVideo.duration;
    paintProgress(p * 100);
    paintTime();
  }

  if(seekTrack){
    seekTrack.addEventListener('pointerdown', e => {
      if(!videoReady()) return;
      seekDragging = true;
      if(seekTrack.setPointerCapture) seekTrack.setPointerCapture(e.pointerId);
      seekTo(e.clientX);
      e.preventDefault();
    });
    seekTrack.addEventListener('pointermove', e => { if(seekDragging) seekTo(e.clientX); });
    const stopSeek = () => { seekDragging = false; };
    seekTrack.addEventListener('pointerup', stopSeek);
    seekTrack.addEventListener('pointercancel', stopSeek);
    seekTrack.addEventListener('lostpointercapture', stopSeek);
  }

  if(playBtn){
    playBtn.onclick = () => {
      if(!videoReady()){
        setCreateStatus('warn', '还没有片子 · 先点「创 作」出片，这里就能拖着看了');
        return;
      }
      if(screenVideo.paused) screenVideo.play().catch(() => {});
      else screenVideo.pause();
    };
  }

  if(screenVideo){
    screenVideo.addEventListener('loadedmetadata', paintAll);
    screenVideo.addEventListener('timeupdate', () => {
      if(!videoReady()) return;
      paintProgress(screenVideo.currentTime / screenVideo.duration * 100);
      paintTime();
    });
    screenVideo.addEventListener('play', () => playBtn && playBtn.classList.add('playing'));
    screenVideo.addEventListener('pause', () => playBtn && playBtn.classList.remove('playing'));
    screenVideo.addEventListener('ended', () => {
      if(playBtn) playBtn.classList.remove('playing');
      paintProgress(100);
      paintTime();
    });
  }

  /* ---------- 左边那台手机 ---------- */
  function resetPreview(){
    if(screenVideo){
      screenVideo.pause();
      screenVideo.removeAttribute('src');
      screenVideo.load();
      screenVideo.classList.add('hidden');
    }
    if(playBtn) playBtn.classList.remove('playing');
    const sun = document.getElementById('screenSun');
    if(sun) sun.style.display = '';
    const cap = document.getElementById('screenCaption');
    if(cap) cap.style.display = '';
    const tagL = document.getElementById('screenTagL');
    if(tagL) tagL.textContent = '预览';
    previewSec = 0;
    paintAll();
  }

  function showResultVideo(url, dur){
    if(!screenVideo) return;
    screenVideo.src = mediaUrl(url);
    screenVideo.classList.remove('hidden');
    screenVideo.loop = false;
    const pr = screenVideo.play();
    if(pr && pr.catch) pr.catch(() => {});   /* jsdom / 受限环境 play() 可能不返回 Promise */
    const sun = document.getElementById('screenSun');
    if(sun) sun.style.display = 'none';
    const cap = document.getElementById('screenCaption');
    if(cap) cap.style.display = 'none';
    document.getElementById('screenTagL').textContent = `完整版 ${dur}s`;
    previewSec = dur;
    paintAll();                 /* 元数据还没到之前先用估算时长顶着 */
  }

  /* 还没出片时，手机里先演一遍「第一句 + 预计时长」，让人知道会成什么样 */
  function updatePreviewCaption(){
    if(!screenVideo || !screenVideo.classList.contains('hidden')) return;   /* 已经有成片，别覆盖 */
    const cap = document.getElementById('screenCaption');
    const tagL = document.getElementById('screenTagL');
    const tagR = document.getElementById('screenTagR');
    if(C.mode === 'slide'){
      const blocks = blocksOf(S.selKey);
      const first = blocks.find(b => b.type === 'text' && (b.value || '').trim());
      const sec = estimateSlideSec(blocks);
      if(cap) cap.textContent = first ? first.value.replace(/\s+/g, ' ').slice(0, 24) : '写两句日记，这里先演一遍';
      if(tagL) tagL.textContent = `预览 · 约 ${sec} 秒`;
      if(tagR) tagR.textContent = '幻灯片';
      previewSec = sec;
    }else{
      if(cap) cap.textContent = (C.shots[0] && C.shots[0].caption) || (C.style ? '正在排分镜…' : '选好风格，点「生成分镜脚本」');
      if(tagL) tagL.textContent = `预览 · ${C.dur} 秒`;
      if(tagR) tagR.textContent = C.style || '未选风格';
      previewSec = C.dur;
    }
    paintAll();
  }

  /* 这条任务做的是「现在这一天、这一版日记」吗？
     队列是全局的、创作页是「一天一版」的 —— 两者对不上时，绝不能拿旧任务
     当这一页的进度。2026-12-03 用户报的正是这个：有任务在跑，重新写日记
     想做一条新的，打开却是上一条的制作界面。 */
  function jobMatchesDiary(j){
    const p = (j && j.payload) || {};
    if(!p.date) return true;
    if(p.date !== S.selKey) return false;
    if(!Array.isArray(p.blocks)) return true;    /* 老任务没带日记内容，只能按同一天算 */
    const now = blocksOf(S.selKey).filter(b => b.type === 'img' || b.type === 'video'
      || (b.value || '').trim());
    return blocksSig(p.blocks) === blocksSig(now);
  }

  function syncJobScope(){
    const j = C.job;
    if(!j){ C.jobPage = true; C.jobLock = true; return; }
    const p = j.payload || {};
    const mine = !p.date || p.date === S.selKey;
    const live = j.status === 'queued' || j.status === 'running';
    /* 这一页要不要跟着这条任务走：
       同一天 + 还在跑 + 日记没改过 + 不是「重出」→ 跟（显示进度、给停止、锁按钮）；
       其余一律不跟：只走右下角胶囊和「制作队列」，绝不把这一页绑到别人的任务上。
       不跟的原因很实在 —— 跟了就会把旧任务的分镜写进这一页，
       用户按新日记点「创 作」时带上去的还是旧分镜，出来的还是旧片子。 */
    const follow = mine && live && j.kind !== 'reseg' && jobMatchesDiary(j);
    C.jobPage = follow;
    C.jobLock = follow;
    C.makeBusy = follow;
    if(!follow) btnMake.disabled = false;
  }

  /* 从「制作队列」点某一条进来：回到那一天，把这条任务的段状态原样接上。
     重出这类任务本身不产出作品，所以必须回到「改这一版」，
     否则按钮写着「创 作」，一点就整条重排、整条扣费。 */
  async function openCreateWithJob(jobId){
    let job = null;
    try{
      const r = await http('/api/queue/job/' + encodeURIComponent(jobId), {cache: 'no-store'})
        .then(x => x.json());
      job = (r && r.job) || null;
    }catch(e){ job = null; }
    if(!job){ switchView('create'); return; }
    const p = job.payload || {};
    if(p.date && p.date !== S.selKey) selectKey(p.date);
    if(job.kind === 'slide'){
      /* 幻灯片没有分镜：回到那一天的幻灯片创作页就行 */
      if(C.mode !== 'slide') setMode('slide');
      switchView('create');
      return;
    }
    if(C.mode !== 'ai') setMode('ai');
    if(!C.style && p.style) C.style = styleCanon(p.style);
    if(Array.isArray(job.shots) && job.shots.length){
      C.shots = job.shots.map(s => ({...s}));
      const from = p.from || job.work_id || '';
      if(from && job.kind !== 'film'){
        C.editFrom = from;
        C.editVer = Number(p.ver) || 1;
        const w = findWork(from);
        if(w){
          C.base = (Array.isArray(w.segs) ? w.segs : []).map(s => ({...s}));
          if(w.style){
            C.style0 = styleCanon(w.style);
            C.light0 = lightCanon(w.light || w.style);
            C.style = C.style0;
            C.light = C.light0;
          }
          C.bgm = bgmNorm(w._bgm);
        }
      }
      C.boardKey = Array.isArray(p.blocks)
        ? `${p.date || S.selKey}|${p.style || C.style || ''}|${p.duration || C.dur}|${blocksSig(p.blocks)}`
        : boardKeyNow();
    }
    switchView('create');
    if(job.status === 'queued' || job.status === 'running'){
      attachJob(job, '接上这一条 · 进度还在', {lock: true});
    }else{
      C.job = job;
      C.jobPage = true;
      C.jobLock = false;
      applyJob(job);
      refreshStopBtn();
    }
  }

  /* ---------- 进页面 ---------- */
  function openCreate(){
    resetPreview();
    hideUndo();                    /* 换天/重进页面，上一份撤销快照就过期了 */
    syncJobScope();
    if(lastResult && lastResult.key === createKey()) showResultVideo(lastResult.url, lastResult.dur);

    document.getElementById('createSub').textContent = createSubText();
    const isAI = C.mode === 'ai';
    /* 换了一天：上一日的分镜 / 人物 / 地方都不能顶上来。
       以前这一步只在 AI 模式做，于是「先看老君山的动起来，再进博物馆的幻灯片」时，
       人物与地方还是老君山那 7 处（2026-12-03 用户带截图报的）。
       幻灯片页本来就不该显示它们（castBox 由 renderCastBox 按模式隐藏），
       但数据不清掉，一切回「动起来」就把上一天的人摆出来了。 */
    const boardDay = (C.boardKey || '').split('|')[0];
    if(boardDay && boardDay !== S.selKey){
      C.shots = [];
      C.cast = []; C.places = [];
      C.boardKey = '';
    }
    document.getElementById('diaryBox').classList.toggle('hidden', !isAI);
    if(isAI) setDiaryOpen(diaryOpen);      /* 上次收起过就保持收起 */
    document.getElementById('stylesBlock').classList.toggle('hidden', !isAI);
    /* 有分镜就把风格收成一行；没分镜（刚进创作页）铺开让用户选 */
    syncStyleFold();
    document.getElementById('shotList').classList.toggle('hidden', !isAI);
    document.getElementById('screenList').classList.toggle('hidden', isAI);
    document.getElementById('screenAdd').classList.toggle('hidden', isAI);
    document.getElementById('whyBox').classList.toggle('hidden', !isAI);
    renderBgmRow();                   /* 配乐行：两个模式都在，重出沿用作品的选择 */
    document.getElementById('createListTitle').textContent = isAI ? '分镜脚本' : '分屏预览';
    /* 「全部展开」只属于分镜清单；分屏预览那一套没有展开/收起 */
    const foldAllBtn = document.getElementById('btnFoldAll');
    if(foldAllBtn) foldAllBtn.classList.toggle('hidden', !isAI);
    refreshEditBar();
    /* 锁着的（这一页正在等的那条）就别放开按钮：以前这里无条件放开，
       于是「做片中」的按钮变成可点的「创 作」，点下去又是一条任务。 */
    btnMake.disabled = !!C.makeBusy;
    /* 编辑态下这个按钮不是「创作」：还有段要重出就先重出，全齐了就直接拼 */
    refreshMakeBtn();
    renderCreateMeta();

    if(isAI){
      /* 还没分镜时的基线文案；有分镜的话，renderShots 会按「有没有片」重写 */
      document.getElementById('createListSub').textContent = C.editFrom
        ? '点句子就能改 · 改完这一段会重出，其余沿用'
        : '点句子就能改 · 改完点「创 作」一次出片';
      /* 风格网格每次进来都重算推荐（日记可能刚改过），但绝不预选 */
      renderStyleGrid();
      /* 编辑态不给「生成分镜脚本」：重排会把已出的段全丢掉，那是另一件事，不该藏在这个按钮里 */
      const sbBtn = document.getElementById('btnScript');
      if(sbBtn) sbBtn.classList.toggle('hidden', !!C.editFrom);
      renderDiaryEdit();
      if(C.shots.length){
        /* 之前排过：留着旧分镜，风格/时长/日记变了就提示重排，不偷偷清空 */
        renderShots();
        const why = staleReason();
        setCreateStatus('idle', !why
          ? `分镜已排好 · 共 ${C.shots.length} 段 · 改完点「创 作」`
          : why === 'text'
            ? '日记改过了 · 下面还是改之前那版分镜，点「日记改了，重新生成 ↺」'
            : '风格或时长变了 · 分镜下还是旧的，点「按新风格重新生成 ↺」');
      }else{
        C.boardKey = '';
        shotList.innerHTML = '<div class="sc-empty">还没有分镜。<br>上面选一个风格和时长，点「生成分镜脚本」。</div>';
        setCreateStatus('idle', C.style
          ? `风格选好了：${C.style} · 点「生成分镜脚本」`
          : '先选一个风格，再点「生成分镜脚本」');
      }
      updatePreviewCaption();
      refreshStaleChip();
      /* 编辑态优先：这时候说的不是「分镜排好了」，而是「改的是哪一版」 */
      if(C.editFrom && C.shots.length){
        const n = dirtyShots().length;
        setCreateStatus('idle', n
          ? `正在改第 ${C.editVer} 版 · ${n} 段要重出 · 其余沿用`
          : `正在改第 ${C.editVer} 版 · ${C.shots.length} 段都能沿用 · 点「拼成新的」`);
      }
      /* 创作页也提醒一句：哪一段不满意，勾上就能只重做那几段。
         （副标题由 renderShots 统一维护，排完分镜就会出现） */
      /* 进场顺手体检：有地方没描述、锚还是空镜公路的，趁现在补上并标脏。
         不补的话，用户点「拼成新的」只会烧旧字幕，画面一个字都不会变。 */
      if(REAL_MODE) healPlaces();
    }else{
      document.getElementById('createListSub').textContent = '拖左侧手柄换顺序 · 点字直接改 · ✕ 删掉';
      renderScreenList();
      updatePreviewCaption();
      refreshStaleChip();
      setCreateStatus('idle', '改完顺序和文字，点右边「创 作」出片');
    }

    /* 人物 / 地方只属于「动起来」：幻灯片页必须收起来。
       以前这一段只在 renderShots 里刷新，幻灯片模式下没人调它，
       上一个 AI 会话留下的「老君山 7 处」就一直挂在分屏预览上面。 */
    renderCastBox();

    /* 这一页本来就在等这条任务（刷新过、或者从别的页面回来）：把心跳接回来。
       不接的话页面看着像在等，其实早就不刷了 —— 进度停在那儿不动，
       用户以为卡死了，多半会再点一次「创 作」。 */
    if(C.job && C.jobPage !== false
       && (C.job.status === 'queued' || C.job.status === 'running')){
      attachJob(C.job, '接上刚才那条任务 · 进度还在', {lock: C.jobLock !== false});
    }
  }

  function createSubText(){
    const blocks = blocksOf(S.selKey);
    const photos = blocks.filter(b => b.type === 'img').length;
    if(C.mode === 'slide'){
      return `${mdLabel(S.selKey)} · 幻灯片 · 约 ${estimateSlideSec(blocks)} 秒 · ${photos} 张照片 · 免费`;
    }
    /* 成片是一条：漫画段 + 照片段，照片不占时长预算，所以实际长度会超过所选时长 */
    const segs = C.shots.length || (Math.round(C.dur / 5) + photos);
    const sec = Math.round(segs * 5 - 0.3 * Math.max(0, segs - 1));
    return `${mdLabel(S.selKey)} · AI 动起来 · ${C.style || '未选风格'}`
      + `${C.light ? '·' + C.light : ''} · 约 ${sec} 秒`
      + ` · ${segs} 段 · 约 ${(segs * 0.4).toFixed(1)} 元`;
  }

  function countScreens(blocks){ return slideBoard.countScreens(blocks); }

  function renderCreateMeta(){
    const box = document.getElementById('createMeta');
    if(!box) return;
    const blocks = blocksOf(S.selKey);
    const photos = blocks.filter(b => b.type === 'img').length;
    if(C.mode === 'slide'){
      const sec = estimateSlideSec(blocks);
      box.innerHTML = `<span>9:16</span><span>1080×1920</span><span>约 ${sec} 秒</span>`
        + `<span>${countScreens(blocks)} 屏</span><span>${photos} 张照片</span><span>0 元</span>`;
    }else{
      const n = C.shots.length;
      box.innerHTML = `<span>9:16</span><span>1080×1920</span><span>${n || '—'} 镜 × 5 秒</span>`
        + `<span>${photos} 张照片当首帧</span><span>约 ${(n * 0.4).toFixed(1)} 元</span><span>每镜约 1–4 分钟</span>`;
    }
  }

  /* ===== 幻灯片分屏：整套逻辑在 create/slide-board.js，这里只做装配 =====
     分屏是日记的另一处视图（动的是 S.blocks），改完要同步首页正文、日期条、
     分镜「待重排」；那些都是别的模块的活，所以走 deps 注入。 */
  const slideBoard = createSlideBoard({
    onStatus: setCreateStatus,
    renderDiary,
    renderDays,
    renderRecents,
    saveBlocks,
    renderDiaryEdit,
    renderCreateMeta,
    createSubText,
    updatePreviewCaption,
    refreshStaleChip,
    photoName: (b) => photoName(b),
    /* 录音卡上的「播放 / 提取文字」：遮罩播放器与识别都在首页编辑器那一份 */
    playAV: (b) => openAVPlayer(b),
    transcribeAV: (b) => transcribeAVBlock(b)
  });

  /* 同名包装：调用点零改动（含 HOME 注入的 commitSlide、底部按钮接线） */
  function slideUnits(){ return slideBoard.slideUnits(); }
  function syncSlideViews(){ return slideBoard.syncSlideViews(); }
  function commitSlide(msg, kind){ return slideBoard.commitSlide(msg, kind); }
  function pushSlideUndo(label){ return slideBoard.pushSlideUndo(label); }
  function hideUndo(){ return slideBoard.hideUndo(); }
  function doSlideUndo(){ return slideBoard.doSlideUndo(); }
  function renderScreenList(){ return slideBoard.renderScreenList(); }
  function bindEditable(ed, b, i, host){ return slideBoard.bindEditable(ed, b, i, host); }

  /* ---------- AI 模式：日记与照片（首页那份数据的另一处视图） ---------- */
  let diaryOpen = true;

  function diarySummary(){
    const blocks = blocksOf(S.selKey);
    const chars = blocks.filter(b => b.type === 'text')
      .map(b => (b.value || '').replace(/\s/g, '')).join('').length;
    const photos = blocks.filter(b => b.type === 'img').length;
    const base = `${mdLabel(S.selKey)} · ${chars} 字 · ${photos} 张照片`;
    if(diaryOpen) return base;
    /* 收起时把第一句带出来：不然只剩「27 字」，看不出写了什么 */
    const first = blocks.find(b => b.type === 'text' && (b.value || '').trim());
    const peek = first ? first.value.replace(/\s+/g, ' ').trim() : '';
    return peek ? `${base} · 「${peek.slice(0, 16)}${peek.length > 16 ? '…' : ''}」` : base;
  }

  function setDiaryOpen(open){
    diaryOpen = open;
    const body = document.getElementById('diaryBody');
    if(body) body.classList.toggle('hidden', !open);
    const btn = document.getElementById('diaryToggle');
    if(btn){
      btn.textContent = open ? '收起' : '展开改';
      btn.setAttribute('aria-expanded', String(open));
    }
    const sum = document.getElementById('diarySum');
    if(sum) sum.textContent = diarySummary();
  }

  function renderDiaryEdit(){
    const box = document.getElementById('diaryEdit');
    if(!box) return;
    const sum = document.getElementById('diarySum');
    if(sum) sum.textContent = diarySummary();

    /* 录音块不进 AI 日记区：它一直在下面的素材区露面（renderAVMaterials）——
       slideUnits 现在带录音（幻灯片分屏要画素材卡），这里滤回去，AI 模式的
       「日记与照片」版面保持原样，不给它多出一行 */
    const units = slideUnits().filter(({b}) => b.type !== 'audio');
    if(!units.length){
      box.innerHTML = '<div class="db-empty">这一天还没写东西 · 点下面「＋ 加一段」开始</div>';
      return;
    }
    box.innerHTML = '';
    /* 和分屏同一套手势：左边一个手柄可以拖、选中后按 ↑↓ 也行。
       以前 AI 这页只能靠「删掉再重加」来换顺序，视频/录音更是加不进来。 */
    const grip = (k) => `<button class="db-grip" type="button"
        title="按住可以拖动换顺序（也可以用 Tab 选中后按 ↑ ↓）"
        aria-label="拖动调整第 ${k + 1} 段的顺序">${slideBoard.gripSvg()}</button>`;
    const tools = (k, last) => `<span class="db-tools">
        <button class="db-ic" type="button" data-act="up" title="往上挪一段" ${k === 0 ? 'disabled' : ''}>↑</button>
        <button class="db-ic" type="button" data-act="down" title="往下挪一段" ${last ? 'disabled' : ''}>↓</button>
        <button class="db-x" type="button" title="删掉这一段">✕</button>
      </span>`;
    units.forEach(({b, i}, k) => {
      const row = document.createElement('div');
      row.className = 'db-p';
      row.dataset.bi = String(i);
      const head = grip(k) + `<span class="db-no">${pad2(k + 1)}</span>`;
      const tail = tools(k, k === units.length - 1);
      if(b.type === 'img'){
        row.innerHTML = `${head}
          <img src="${photoSrc(b.src)}" alt="">
          <span class="db-fn" title="${escHtml(photoName(b))}">${escHtml(photoName(b))}</span>
          <span class="db-tag">首帧</span>
          ${tail}`;
      }else if(b.type === 'video'){
        /* 视频要按它在日记里的位置出现在这一行里（以前掉进 else 分支，变成一行空白输入框，
           看起来就像「视频没加进去」）。它不可编辑文字，只给播放 / 提取文字 / 删除。
           时长已经在 avLabel 里（「hi.mp4 · 3″」），这里不再重复写一遍。 */
        row.innerHTML = `${head}
          <div class="av-item db-avrow">
            <span class="av-glyph">▶</span>
            <span class="av-name">${escHtml(avLabel(b))}</span>
            <span class="av-tag">视频 · 会拼进成片</span>
            <button type="button" data-act="play">播放</button>
            <button type="button" data-act="trans">提取文字</button>
          </div>
          ${tail}`;
        const play = row.querySelector('[data-act=play]');
        const trans = row.querySelector('[data-act=trans]');
        if(play) play.onclick = () => openAVPlayer(b);
        if(trans) trans.onclick = () => transcribeAVBlock(b);
      }else{
        row.innerHTML = `${head}
          <div class="db-t edit-inline" contenteditable="true" spellcheck="false">${richHtmlOf(b)}</div>
          ${tail}`;
        bindEditable(row.querySelector('.db-t'), b, i, row);
      }
      const gripEl = row.querySelector('.db-grip');
      gripEl.addEventListener('pointerdown', ev => slideBoard.beginRowDrag(ev, row));
      gripEl.addEventListener('keydown', ev => {
        if(ev.key === 'ArrowUp'){ ev.preventDefault(); moveUnit(i, -1); }
        if(ev.key === 'ArrowDown'){ ev.preventDefault(); moveUnit(i, 1); }
      });
      row.querySelectorAll('.db-ic').forEach(btn => {
        btn.addEventListener('click', () => moveUnit(i, btn.dataset.act === 'up' ? -1 : 1));
      });
      row.querySelector('.db-x').onclick = () => deleteUnit(i);
      box.appendChild(row);
    });
    /* 音视频素材条目：在「日记与照片」这块的下面露面（录音不参与成片；视频会拼进去） */
    renderAVMaterials();
  }

  function moveUnit(bi, dir){ return slideBoard.moveUnit(bi, dir); }
  function deleteUnit(bi){ return slideBoard.deleteUnit(bi); }
  function addTextBlock(){ return slideBoard.addTextBlock(); }

  /* ---------- AI：分镜卡（点句子原地改；描述就是这一格的事实来源） ---------- */
  function defWhy(s){
    const role = /开场|起/.test(s.name || '') ? '定情绪基调'
      : /收|尾|落/.test(s.name || '') ? '收情绪落点' : '讲事情经过';
    return `这一镜负责${role}，${s.time || '约 5 秒'}的节奏最稳。`;
  }

  function paintShotState(i){
    const el = shotList.querySelector(`.shot[data-i="${i}"]`);
    if(!el) return;
    const s = C.shots[i] || {};
    const prog = el.querySelector('.shot-progress');
    if(!prog) return;
    prog.className = 'shot-progress' + (s.state ? ' show' : '');
    prog.innerHTML = escHtml(s.stateText || '')
      + (s.state === 'bad' ? ' <button class="shot-video-btn" type="button">重试这一段</button>' : '');
    const btn = prog.querySelector('button');
    if(btn) btn.onclick = () => regenShot(i);
  }

  /* 「再改一版」时每段左侧的一枚状态签：沿用 / 字幕已改 / 待重出。
     有了它，用户一眼就知道「改这一句要花多少钱」—— 字幕免费，画面要重出。 */
  function editChip(s, i){
    const b = C.base[i] || {};
    if(s.dirty) return {cls: 'reseg', txt: '待重出'};
    if(s.regen) return {cls: 'redo', txt: '已重出'};
    if(capText(s) !== capText(b)) return {cls: 'cap', txt: '字幕已改'};
    if((s.desc || '') !== (b.desc || '')) return {cls: 'reseg', txt: '待重出'};
    return {cls: 'keep', txt: '沿用'};
  }

  /* 创作按钮的文案跟着「有没有段要重出」走：改完描述那一刻就该变，
     不然用户看不出这一步到底会花几次钱。 */
  function refreshMakeBtn(){
    if(C.makeBusy) return;
    const dirty = dirtyShots();
    btnMake.textContent = C.editFrom
      ? (dirty.length
          ? (dirty.length > 1 ? `重出这 ${dirty.length} 段` : '重出这一段')
          : '拼成新的')
      : '创 作';
  }

  /* ---------- 停止制作 ----------
     出片要一两分钟，以前只能干等（或者刷新页面干等）。现在有任务在跑时
     「创 作」旁边会多一个「停止制作」：点一下把这条任务标成已取消，
     已经做好的段全都留着 —— 想接着补就再点一次（只会补没出来的段）。 */
  function refreshStopBtn(){
    if(!btnStop) return;
    const j = C.job;
    const live = !!(j && (j.status === 'queued' || j.status === 'running'));
    /* 只有「这一页的这一条」才在这里给停止按钮：别的日子的任务跑到这一页来
       显示「停止制作」，用户会以为停的是自己刚要做的那条。 */
    btnStop.classList.toggle('hidden', !live || C.jobPage === false || S.view !== 'create');
  }

  async function stopMake(){
    const j = C.job;
    if(!j || !j.id) return;
    if(j.status !== 'queued' && j.status !== 'running') return;
    stopJobTimer();                       /* 先停心跳，免得停的过程中又被拉回进度文案 */
    btnStop.disabled = true;
    btnStop.textContent = '正在停…';
    setCreateStatus('idle', '正在停 · 已经做好的段都留着');
    try{
      await http('/api/queue/job/' + j.id, {method: 'DELETE'});
      await pollJob();                    /* 立刻看一次结果，不必等 2.5 秒的心跳 */
      const still = C.job && (C.job.status === 'queued' || C.job.status === 'running');
      if(still) C.jobTimer = setInterval(pollJob, 2500);   /* 万一没停成，心跳接着跳 */
    }catch(e){
      setCreateStatus('bad', '停不下来：' + String(e.message || e).slice(0, 60));
      C.jobTimer = setInterval(pollJob, 2500);
    }finally{
      btnStop.disabled = false;
      btnStop.textContent = '停止制作';
    }
  }

  /* ===== 这一片里的人 / 地方：整套在 create/cast.js，这里只做装配 =====
     人物是全片级设定，每格的「出场」只是对人的引用（id）；定妆图是「长相」的唯一来源。
     标脏某一段、重画分镜、写状态栏都是分镜与出片那边的活，走 deps 注入。 */
  const castScene = createCastScene({
    onStatus: setCreateStatus,
    renderShots,
    refreshEditBar,
    markShotOutdated,
    mediaUrl: (u) => mediaUrl(u),   /* const 在下面才初始化？不，在前面；包一层沿用既有写法 */
    realMode: () => REAL_MODE,      /* let，装配时还没赋值，必须 getter */
    setShotScene: (i, id) => setShotScene(i, id)
  });

  /* 同名包装：调用点零改动（分镜卡的下拉／「＋」按钮、出片流程里的补锚） */
  function renderCastBox(){ return castScene.renderCastBox(); }
  function markPlaceDirty(id){ return castScene.markPlaceDirty(id); }
  function autoSheets(){ return castScene.autoSheets(); }
  function openAddPerson(i){ return castScene.openAddPerson(i); }
  function openAddPlace(i){ return castScene.openAddPlace(i); }
  function healPlaces(){ return castScene.healPlaces(); }

  /* 这一格的画面作废了（换场景 / 换人 / 改描述）。
     注意三样东西都要清：dirty（后端据此重出）、frame（首帧是按老内容画的，
     留着就会「改了没变」——用户换到公路上，动起来的还是缆车那张）、状态文案。
     以前只在「再改一版」里标脏，正常创作页改场景不标 —— 于是点「创 作」
     后端认为这一段有 video 就沿用了，改了等于没改。 */
  function markShotOutdated(i, text, opts){
    const s = C.shots[i];
    /* 照片段、用户拍的视频段都不「重画」，标脏没有意义 */
    if(!s || s.kind === 'photo' || s.kind === 'video') return;
    s.dirty = true;
    s.frame = '';
    s.state = 'pending';
    s.stateText = text || '改了 · 重出这一段才会变';
    /* 刚改的那一段会自动铺开：改完看不到「重出这一段」按钮，等于白改。
       批量标脏（改了人物外形 / 删了人）不要铺：那会一次摊开十几段，
       整页又变回又长又难找 —— 用户要看的是「哪几段待重出」，不是全部详情。 */
    if(!opts || opts.expand !== false) expandedShots.add(i);
    if(typeof refreshEditBar === 'function') refreshEditBar();
  }

  /* ---------- 字幕：一段可以有多条，一条就是一行 ----------
     用户定的规矩：一行最多 14 字，超了拦住并提示；可以自己增删行。
     为什么是「一行」而不是「一条自动折行」：14 字是**一句话的长度**，不是排版上限
     （画布 1080 宽、字幕框 780px、42px 字，一行实际能排约 18 字）。
     拆成多行 = 让字幕读起来像日记旁白，而不是滚动字幕条；顺带把
     「超过 3 行直接丢字」那个老坑从根上去掉。
     数据上 captions 是主数据，caption 只是第一条的副本（老作品、摘要、老接口用）。 */
  const CAP_MAX = 14;          /* 一行字幕最多几个字 */
  const CAP_MIN_SEC = 1.4;     /* 一条字幕至少停留多久，低于这个读不完 */

  /* 取一段的字幕行。老作品只有 caption（单条），读时当成一条 —— 不迁移数据。
     空行**保留**：用户点「加一行」还没填的那一行就是空行，
     过滤掉它会让刚加的行立刻消失（看着像点了没反应）。 */
  function capLines(s){
    if(!s) return [];
    if(Array.isArray(s.captions) && s.captions.length){
      return s.captions.map(x => ({
        text: String((x && x.text !== undefined ? x.text : x) || '').trim(),
        manual: !!(x && x.manual)
      }));
    }
    const one = String(s.caption || '').trim();
    return one ? [{text: one, manual: !!s.capUser}] : [];
  }

  /* 写回：captions 为主，caption 同步成**第一条非空**的（摘要与老接口用）。
     全是空行时把 captions 整个删掉，回到「这一段没有字幕」。

     ⚠️ 这里**不截断**：老作品的字幕本来就可能超过 14 字（v2.1 之前写下的片子），
     一截就成了「点进去再点出来少几个字」，而且一声不响。
     新输入由输入框的 maxlength 挡住；旧的长行在界面上标红，旁边给「拆分」。 */
  function setCapLines(s, arr){
    if(!s) return;
    const list = (arr || []).map(x => ({
      text: String((x && x.text !== undefined ? x.text : x) || '').trim()
    }));
    const real = list.filter(x => x.text);
    /* 空行也存着：用户点「加一行」还没填的那一行，下一帧得还在。
       一行都没有时才删掉 captions（回到「这一段没有字幕」）。 */
    if(list.length) s.captions = list;
    else delete s.captions;
    s.caption = (real[0] || {}).text || '';
  }

  /* 比较两条字幕是否一样（多条拼起来比，供「字幕已改」判定用） */
  function capText(x){ return capLines(x).map(l => l.text).join('\n'); }

  /* 按标点优先、其次按字数把一段长文字切成多行，每行都不超过 max —— 一个字都不丢。
     粘贴 30 字进来时用它：拆成两行，而不是截断。 */
  function splitCaption(text, max){
    const s = String(text || '').replace(/\s+/g, ' ').trim();
    if(!s) return [];
    if(s.length <= max) return [s];
    const PUNC = '，。！？；、,.!?;:：';
    const out = [];
    let rest = s;
    while(rest.length > max){
      let cut = -1;
      /* 在 max 之内、至少半行处找标点：在标点后断，读起来才像话 */
      for(let k = Math.min(max, rest.length - 1); k >= Math.ceil(max * 0.5); k--){
        if(PUNC.includes(rest[k - 1])){ cut = k; break; }
      }
      if(cut < 0) cut = max;
      out.push(rest.slice(0, cut).trim());
      rest = rest.slice(cut).trim();
    }
    if(rest) out.push(rest);
    return out;
  }

  /* 这一段的时长最多放得下几条字幕（每条至少 CAP_MIN_SEC） */
  function capCapacity(s){
    const dur = Number(s && s.dur) || 5;
    return Math.max(1, Math.floor(dur / CAP_MIN_SEC));
  }

  /* 折叠态的摘要：两条以内全显示，多了给 +N（空行不算） */
  function capBrief(s){
    const ls = capLines(s).filter(x => x.text);
    if(!ls.length) return '<i>还没有</i>';
    const head = escHtml(ls.slice(0, 2).map(x => x.text).join(' · '));
    return ls.length > 2 ? `${head} <em>+${ls.length - 2}</em>` : head;
  }

  /* 展开态的字幕编辑区：一行一个输入框 + n/14 计数 + 删除，底部「加一行」。
     只剩一条时不给删除（删完这段就没字幕了，容易让人以为坏了）。 */
  function capEditor(s, i){
    const ls = capLines(s);
    const rowsData = ls.length ? ls : [{text: ''}];
    const rows = rowsData.map((c, k) => {
      const n = String(c.text || '').length;
      return `<div class="cap-row">
          <span class="cap-idx">${k + 1}</span>
          <input class="cap-line" type="text" maxlength="${CAP_MAX}"
                 value="${escHtml(c.text || '')}" data-cap-row="${k}" autocomplete="off"
                 placeholder="${k === 0 ? `这一格说什么（一行，最多 ${CAP_MAX} 字）` : '再补一句'}">
          <span class="cap-count${n >= CAP_MAX ? ' full' : (n >= 10 ? ' warm' : '')}">${n}/${CAP_MAX}</span>
          ${n > CAP_MAX ? `<button type="button" class="cap-split" data-cap-split="${k}"
            title="按标点拆成几行，一个字都不丢">拆分</button>` : ''}
          ${rowsData.length > 1 ? `<button type="button" class="cap-del" data-cap-del="${k}" title="删掉这一行">×</button>` : ''}
        </div>`;
    }).join('');
    const cap = capCapacity(s);
    const used = ls.filter(x => x.text).length;
    const over = used > cap;
    return `<div class="shot-cap" data-cap-wrap="${i}">
        <div class="cap-head">字幕 <span class="cap-tip">${used ? used + ' 条' : '还没有'}${over
          ? ` · 这一段 ${Math.round(Number(s.dur) || 5)} 秒最多放 ${cap} 条，再多就一闪而过`
          : ''}</span></div>
        ${rows}
        <button type="button" class="cap-add" data-cap-add="${i}">＋ 加一行</button>
      </div>`;
  }

  /* 字幕编辑区的交互：计数、14 字硬限、粘贴拆行、增删。
     三个刻意的选择：
     ① 到 14 字是**拦住**而不是静默截断 —— 用户要的是「不让写并提示」；
     ② 粘贴超长**拆成多行**，不丢字（丢字是最差的一种降级，V2-33 的老账）；
     ③ 改字幕只标「字幕变了」，绝不标「画面过期」—— 字幕是拼接时才烧上去的，
        改它不该逼用户重出一段视频（那是钱）。 */
  function bindCapEditor(el, s, i){
    const wrap = el.querySelector('[data-cap-wrap]');
    if(!wrap) return;
    const ep = C.capEpoch;
    const rows = () => Array.from(wrap.querySelectorAll('.cap-line'));
    const commit = () => {
      /* 节点已经被重画拆掉了，这次 blur 不是「用户离开输入框」，而是拆 DOM 的副作用。
         不拦住的话，重画时旧输入框会把**旧值**写回数据 —— 刚拆好的两行字幕
         会被一个空值盖掉（这个坑很隐蔽：IDE 里看数据是对的，看界面是空的）。 */
      if(ep !== C.capEpoch || !wrap.isConnected) return;
      setCapLines(s, rows().map(x => x.value));
      s.capUser = true;                    /* 他自己写的字幕，以后不再自动改 */
      if(i === 0) updatePreviewCaption();
    };    const paint = (inp) => {
      const c = inp.parentElement.querySelector('.cap-count');
      if(!c) return;
      const n = inp.value.length;
      c.textContent = n + '/' + CAP_MAX;
      c.className = 'cap-count' + (n >= CAP_MAX ? ' full' : (n >= 10 ? ' warm' : ''));
    };
    rows().forEach((inp, k) => {
      /* 边打边把值写回数据（不重画）：用户常打完字直接点「拼成新的」，
         不经过 blur —— 只靠 blur 提交会丢掉最后敲的几个字。 */
      inp.addEventListener('input', () => { paint(inp); commit(); });
      inp.addEventListener('blur', commit);
      inp.addEventListener('keydown', ev => {
        if(ev.key === 'Enter'){ ev.preventDefault(); inp.blur(); }
      });
      inp.addEventListener('paste', ev => {
        const dt = ev.clipboardData || window.clipboardData;
        /* 'text/plain' 与 'text' 两种写法都要试：自定义的 DataTransfer 只认精确类型 */
        const raw = dt ? (dt.getData('text/plain') || dt.getData('text') || dt.getData('Text') || '') : '';
        const txt = String(raw).replace(/\s+/g, ' ').trim();
        if(!txt) return;
        const merged = (inp.value + txt).trim();
        if(merged.length <= CAP_MAX) return;         /* 放得下就交给浏览器默认行为 */
        ev.preventDefault();
        const parts = splitCaption(merged, CAP_MAX);
        const all = rows().map(x => x.value);
        all.splice(k, 1, ...parts);
        setCapLines(s, all);
        s.capUser = true;
        if(i === 0) updatePreviewCaption();
        renderShots();
        setCreateStatus('idle',
          `粘进来 ${txt.length} 字 · 拆成了 ${parts.length} 行字幕，一行不超过 ${CAP_MAX} 字`);
      });
    });
    wrap.querySelectorAll('[data-cap-split]').forEach(btn => {
      btn.onclick = () => {
        const k = Number(btn.dataset.capSplit);
        const all = rows().map(x => x.value);
        const txt = String(all[k] || '').trim();
        if(txt.length <= CAP_MAX) return;
        /* 和粘贴走同一个拆法：标点优先、其次按字数，一个字都不丢 */
        const parts = splitCaption(txt, CAP_MAX);
        if(parts.length < 2) return;
        all.splice(k, 1, ...parts);
        setCapLines(s, all);
        s.capUser = true;
        if(i === 0) updatePreviewCaption();
        renderShots();
        setCreateStatus('idle',
          `第 ${i + 1} 段第 ${k + 1} 行 ${txt.length} 字 · 按标点拆成了 ${parts.length} 行，一个字都没丢`);
      };
    });
    wrap.querySelectorAll('[data-cap-del]').forEach(btn => {
      btn.onclick = () => {
        const all = rows().map(x => x.value);
        all.splice(Number(btn.dataset.capDel), 1);
        setCapLines(s, all);
        s.capUser = true;
        if(i === 0) updatePreviewCaption();
        renderShots();
        setCreateStatus('idle', `第 ${i + 1} 段删了一条字幕 · 拼接时才生效，不用重出`);
      };
    });
    const add = wrap.querySelector('[data-cap-add]');
    if(add) add.onclick = () => {
      const all = rows().map(x => x.value);
      all.push('');
      setCapLines(s, all);                 /* 空行会留下来，下一帧就是「第 N 行」 */
      s.capUser = true;
      if(i === 0) updatePreviewCaption();
      renderShots();
      /* 加完把光标放进新行，不然「点了一下没反应」 */
      const box = shotList.querySelector(`[data-i="${i}"] [data-cap-wrap]`);
      const list = box ? Array.from(box.querySelectorAll('.cap-line')) : [];
      if(list.length) list[list.length - 1].focus();
    };
  }

  /* ===== 视频段的「实时字幕」：按视频里说话的时间出现（2026-12-02 用户提） =====
     和漫画格的字幕不是一回事：漫画格的字幕是编剧写的一句文案，按时间窗均分；
     这边是先识别视频的原声，拿到每句话的起止时间，再按那个时间烧上去。
     数据放在 shot.caps = [{text, start, end}]（秒，相对这一段视频）。
     改字/删行只影响拼接，不重出视频 —— 和漫画格字幕一个道理。 */
  function subLines(s){
    const arr = Array.isArray(s && s.caps) ? s.caps : [];
    return arr.map(c => ({
      text: String((c && c.text) || '').trim(),
      start: Number(c && c.start) || 0,
      end: Number(c && c.end) || 0
    })).filter(c => c.text);
  }

  function subBrief(s){
    const ls = subLines(s);
    if(!ls.length) return '<i>还没有</i>';
    const head = escHtml(ls.slice(0, 2).map(x => x.text).join(' · '));
    return ls.length > 2 ? `${head} <em>+${ls.length - 2}</em>` : head;
  }

  function subTime(t){
    const n = Math.max(0, Number(t) || 0);
    const m = Math.floor(n / 60), sec = n % 60;
    const ss = (Math.round(sec * 10) / 10).toFixed(1).replace(/\.0$/, '');
    return m ? `${m}:${String(Math.round(sec)).padStart(2, '0')}` : `${ss}s`;
  }

  function subEditor(s, i){
    const ls = subLines(s);
    const rows = ls.map((c, k) => `<div class="cap-row">
        <span class="cap-idx sub-idx" title="这句话在视频里的时间">${subTime(c.start)}</span>
        <input class="cap-line" type="text" maxlength="40" value="${escHtml(c.text)}"
               data-sub-row="${k}" autocomplete="off">
        <button type="button" class="cap-del" data-sub-del="${k}" title="删掉这一句">×</button>
      </div>`).join('');
    return `<div class="shot-cap sub-cap" data-sub-wrap="${i}">
        <div class="cap-head">实时字幕 <span class="cap-tip">${ls.length
          ? ls.length + ' 句 · 按视频里说话的时间出现'
          : '还没有 · 可以按视频的原声自动加'}</span>
          <button type="button" class="sub-auto" data-sub-auto="${i}">${ls.length ? '重新识别' : '自动加字幕'}</button>
        </div>
        ${rows || `<div class="cap-empty">点「自动加字幕」，识别这段视频说了什么，字幕会跟着说话的时间出现；改字只重拼，不用重出视频。</div>`}
      </div>`;
  }

  /* 调 /api/subtitle/auto：抽音轨 → 带时间戳的 ASR → 每句一行。
     识别结果按「路径 + 大小 + mtime」缓存在后端，同一段视频只花一次钱。 */
  async function autoSubs(i){
    const s = C.shots[i];
    if(!s) return;
    const src = s.src || s.video || '';
    if(!src){
      setCreateStatus('bad', '这段还没有视频，先出片再加字幕');
      return;
    }
    const btns = Array.from(shotList.querySelectorAll(`[data-sub-auto="${i}"]`));
    btns.forEach(b => { b.disabled = true; b.textContent = '识别中…'; });
    setCreateStatus('idle', '正在听这段视频说了什么（几秒）…');
    try{
      const r = await apiPost('/api/subtitle/auto', {src});
      const lines = (r && r.lines) || [];
      if(!lines.length){
        setCreateStatus('bad', '这段里没听出说话 —— 环境太吵，或者本来没人声');
        return;
      }
      s.caps = lines.map(c => ({
        text: String((c && c.text) || '').trim(),
        start: Number(c && c.start) || 0,
        end: Number(c && c.end) || 0
      })).filter(c => c.text);
      renderShots();
      setCreateStatus('ok',
        `加好了 ${s.caps.length} 句字幕 · 点「拼成新的」就烧进成片（不用重出视频）`);
    }catch(e){
      setCreateStatus('bad', '识别没成功：' + String((e && e.message) || e).slice(0, 90));
    }finally{
      btns.forEach(b => { b.disabled = false; b.textContent = '自动加字幕'; });
    }
  }

  function bindSubEditor(el, s, i){
    const wrap = el.querySelector('[data-sub-wrap]');
    if(!wrap) return;
    const ep = C.capEpoch;
    const rowsEl = () => Array.from(wrap.querySelectorAll('.cap-line'));
    const commit = () => {
      if(ep !== C.capEpoch || !wrap.isConnected) return;   /* 重画拆 DOM 的 blur 不算用户改 */
      const vals = rowsEl().map(x => x.value);
      s.caps = subLines(s).map((c, k) => ({text: String(vals[k] || '').trim(), start: c.start, end: c.end}))
        .filter(c => c.text);
      if(!s.caps.length) delete s.caps;
    };
    rowsEl().forEach(inp => {
      inp.addEventListener('input', commit);       /* 打完就点「拼成新的」也不会丢字 */
      inp.addEventListener('blur', commit);
      inp.addEventListener('keydown', ev => {
        if(ev.key === 'Enter'){ ev.preventDefault(); inp.blur(); }
      });
    });
    wrap.querySelectorAll('[data-sub-del]').forEach(btn => {
      btn.onclick = () => {
        const k = Number(btn.dataset.subDel);
        const vals = rowsEl().map(x => x.value);
        s.caps = subLines(s).map((c, n) => ({text: String(vals[n] || '').trim(), start: c.start, end: c.end}))
          .filter((c, n) => n !== k && c.text);
        renderShots();
        setCreateStatus('idle', `第 ${i + 1} 段删了一句字幕 · 拼接时才生效，不用重出`);
      };
    });
    const auto = wrap.querySelector('[data-sub-auto]');
    if(auto) auto.onclick = () => autoSubs(i);
  }

  /* 描述/场景一改，字幕往往就过时了 —— 画面已经是大巴在山间公路上，
     字幕还烧着「第一次坐缆车，得意！」。字幕是拼接时烧进成片的，
     看片的人第一眼就读到它，比画面更能决定他觉得「场景到底换没换」。
     所以这里跟着改写一次；用户自己手改过字幕（capUser）就不动 —— 那是他要的。 */
  async function autoCaption(i){
    const s = C.shots[i];
    if(!s || s.kind === 'photo' || s.kind === 'video' || s.capUser || !REAL_MODE) return;
    const desc = String(s.desc || '').trim();
    if(!desc) return;
    /* 连改几次只认最后一次回来的，别让先到的把新的盖掉 */
    const seq = s.__capSeq = (s.__capSeq || 0) + 1;
    /* 条数跟着用户现在用的条数走（不超过这一段放得下的条数）：
       他拆了 2 条，就别给写成 1 条；原来 1 条也不会自己膨胀成 3 条。
       数的是**有字的**行——空行只是还没填，不算一条。 */
    const using = capLines(s).filter(x => x.text).length;
    const want = Math.max(1, Math.min(using || 1, capCapacity(s)));
    try{
      const r = await apiPost('/api/shot/caption', {
        desc,
        caption: s.caption || '',
        count: want,
        cast: (s.cast || []).map(k => (castById(k) || {}).name).filter(Boolean),
        scene: (placeById(s.scene) || {}).name || ''
      });
      if(seq !== s.__capSeq) return;
      const got = (Array.isArray(r && r.captions) && r.captions.length)
        ? r.captions.map(x => String(x || '').trim()).filter(Boolean)
        : (r && r.caption ? [String(r.caption).trim()] : []);
      if(!got.length) return;
      const before = capText(s);
      setCapLines(s, got);
      if(capText(s) === before) return;
      if(i === 0) updatePreviewCaption();
      renderShots();
      setCreateStatus('idle', got.length > 1
        ? `第 ${i + 1} 段字幕跟着改了 ${got.length} 条：「${got.join('」「')}」`
        : `第 ${i + 1} 段字幕跟着改了：「${got[0]}」`);
    }catch(e){ /* 字幕写不出来不该挡住出片，静默 */ }
  }

  /* 一格里的「出场 / 场景」：两个都是下拉框。
     下拉里列的就是开头那一份（本片所有人物 / 所有地方）—— 用户挑就行，
     不用记名字，也不怕「这个人到底是 p3 还是 p5」。
     人物是多选（勾），场景是单选（选），末尾都能直接加一个。 */
  function shotMetaRow(s, i){
    const on = s.cast || [];
    const names = on.map(id => (castById(id) || {}).name).filter(Boolean);
    const rows = C.cast.length
      ? C.cast.map(c => `<label class="pick-row${on.includes(c.id) ? ' on' : ''}">
            <input type="checkbox" data-pick-cast="${escHtml(c.id)}"${on.includes(c.id) ? ' checked' : ''}>
            <span class="pk-name">${escHtml(c.name || '?')}</span>
            <em>${escHtml([c.gender, c.role].filter(Boolean).join(' · '))}</em>
          </label>`).join('')
      : '<div class="pick-empty">这一片还没有人物</div>';
    const cast = `<details class="pick" data-pick="cast">
        <summary${names.length ? '' : ' class="empty"'}><span>${escHtml(names.length ? names.join('、') : '选人物')}</span><i>▾</i></summary>
        <div class="pick-body">
          <div class="pick-hd">这一格谁出场 · 最多 3 个</div>
          ${rows}
          <div class="pick-acts"><button type="button" data-cast-add="1">＋ 新建人物</button></div>
        </div>
      </details>`;

    /* 下拉里把**当前选中的那一处放第一个**：展开时第一眼看到的就是这一格现在在哪，
       不用在一长串里找哪一行是加粗的（原生 select 的选中项只是灰底，很难认）。 */
    const cur = C.places.find(p => p.id === s.scene) || null;
    const rest = C.places.filter(p => p.id !== s.scene);
    const scene = `<select class="scene-sel" data-scene="1">
        ${cur ? '' : '<option value="" disabled selected>这一格在哪</option>'}
        ${cur ? `<option value="${escHtml(cur.id)}" selected>${escHtml(cur.name)}</option>` : ''}
        ${rest.map(p => `<option value="${escHtml(p.id)}">${escHtml(p.name)}</option>`).join('')}
        <option value="__add">＋ 加一个地方…</option>
      </select>`;
    return `<div class="shot-meta-row">
      <span class="smr-lb">出场</span>${cast}
      <span class="smr-lb sec">场景</span>${scene}</div>`;
  }

  /* 面板是绝对定位的浮层：改完一格要重画整张卡，面板会跟着关掉。
     多选时这很烦（选第 2 个人还得再点开一次），所以重画后按原状态再拉开。 */
  function reopenPick(i, kind){
    const el = shotList.querySelector(`.shot[data-i="${i}"]`);
    const d = el && el.querySelector(`details[data-pick="${kind}"]`);
    if(d) d.open = true;
  }

  /* 点面板外面就把下拉收起来（原生 details 不会自己关）。
     用捕获阶段：卡片内部别处的点击也先过这里，免得「点一下描述，面板还杵在那儿」。 */
  document.addEventListener('click', ev => {
    document.querySelectorAll('details.pick[open]').forEach(d => {
      /* 用 open=false 而不是 d.close()：个别内核没实现 close()，一抛异常
         整个监听就断了（表现是「点外面收不起来」，还刷一屏红字） */
      if(!d.contains(ev.target)) d.open = false;
    });
  }, true);

  function toggleCast(i, id, keepOpen){
    const s = C.shots[i];
    if(!s || s.kind === 'photo') return;
    const cast = Array.isArray(s.cast) ? s.cast.slice() : [];
    const at = cast.indexOf(id);
    if(at >= 0){
      cast.splice(at, 1);
    }else{
      if(cast.length >= 3){
        setCreateStatus('warn', '一格最多 3 个人 —— 再多模型就开始串脸了');
        return;
      }
      cast.push(id);
    }
    s.cast = cast;
    markShotOutdated(i, `第 ${i + 1} 格的出场改了 · 这一段要重出`);
    renderShots();
    if(keepOpen) reopenPick(i, 'cast');
    setCreateStatus('idle', cast.length
      ? `第 ${i + 1} 格出场：${cast.map(k => (castById(k) || {}).name).filter(Boolean).join('、')}`
        + (C.editFrom ? ' · 点「创 作」只重出这一段' : ' · 这一段会重出，其余沿用')
      : `第 ${i + 1} 格现在是空镜（没人也没关系，就是没人的画面）`);
  }

  function setShotScene(i, id){
    /* 「加一个地方」是个动作不是一个值：先把下拉还原成当前场景，再弹窗 */
    if(id === '__add'){ renderShots(); openAddPlace(i); return; }
    if(i == null){ renderShots(); return; }
    const s = C.shots[i];
    if(!s || !id || s.scene === id){ renderShots(); return; }
    const prev = placeById(s.scene);
    const next = placeById(id);
    s.scene = id;
    /* 这处地方还没描述时，就拿这一格的描述补上：场景锚是从描述写出来的，
       描述空着，模型只能写一句「山间公路」的空镜 ——
       「人坐在大巴里往外看」这件事没人告诉它，画出来就成了从高处俯看公路
       （一眼看过去像在缆车上）。这正是「换成公路了还是缆车」的另一半原因。 */
    if(next){
      const had = String(next.desc || '').trim();
      if(!had && String(s.desc || '').trim()) next.desc = String(s.desc).trim();
      if(!String(next.anchor || '').trim() || (!had && next.desc)){
        const name = next.name || '';
        const desc = String(next.desc || '').trim();
        setCreateStatus('idle', `正在按「${name || '这个场景'}」写场景锚（会写清是车里还是车外）…`);
        apiPost('/api/scene/anchor', {name, desc, hint: String(s.desc || '')})
          .then(r => {
            if(r && r.anchor){
              next.anchor = r.anchor;
              markPlaceDirty(next.id);   /* 同一个地方的别的格子也一起重出 */
              renderShots();
            }
          }).catch(() => {});
      }
    }
    markShotOutdated(i, `第 ${i + 1} 格换到「${(next || {}).name || '这个场景'}」· 这一段要重出`);
    renderShots();
    autoCaption(i);
    /* 描述是出片的依据：它还写着「缆车」而你已经换到公路上时，
       画面会按描述走 —— 这是「换了场景没生效」最容易复发的地方，得当场说清楚。 */
    const stale = prev && prev.name && prev.name !== (next || {}).name
      && (s.desc || '').includes(prev.name);
    setCreateStatus(stale ? 'warn' : 'idle',
      `第 ${i + 1} 格换到「${(next || {}).name || '这个场景'}」· `
      + (C.editFrom ? '点「创 作」只重出这一段' : '再点「创 作」时这一段会按新地方重画，其余沿用')
      + (stale ? ` · 但这格的描述里还写着「${prev.name}」，一起改掉才画得对` : ''));
  }

  /* 哪几段是「展开」的（看详情：出场/场景/改描述/改字幕）。
     默认全收起：12 段一屏列成清单，扫一眼就知道排得对不对；
     要改哪一段再点开 —— 这也是长度问题真正的解法：不是把每段压小，
     而是让大部分段只占一行，只有你正在改的那段才铺开。 */
  let expandedShots = new Set();

  function toggleShotOpen(i, focusDesc){
    if(expandedShots.has(i)) expandedShots.delete(i);
    else expandedShots.add(i);
    renderShots();
    const el = shotList.querySelector(`.shot[data-i="${i}"]`);
    if(el){
      if(!expandedShots.has(i)) el.scrollIntoView({block: 'nearest', behavior: 'smooth'});
      if(focusDesc){
        const ed = el.querySelector('.shot-desc');
        if(ed) setTimeout(() => ed.focus(), 30);
      }
    }
  }

  function renderShots(){
    C.capEpoch++;
    shotList.innerHTML = '';
    /* 分镜换了、段数变了：勾过的段号可能越界，先剃掉，免得批量重出到不存在的段 */
    [...C.pickSegs].forEach(i => { if(!C.shots[i]) C.pickSegs.delete(i); });
    if(!C.shots.length){
      shotList.innerHTML = C.editFrom
        ? '<div class="sc-empty">这条作品没有留下分段 —— 只能整条重做</div>'
        : '<div class="sc-empty">还没有分镜</div>';
      renderCastBox();
      return;
    }
    /* 多选只服务于「重出已有片段」：一段都没出片时不给勾，
       否则勾了也只能去点「创 作」，和这里的文案对不上。
       两段起才有得选（只有一段，勾了也就是它自己）。 */
    /* 勾选只服务于「重出」；用户自己拍的视频段不重画，别让它进勾选清单 */
    const canPick = C.shots.length > 1 && C.shots.every(s => s.video && s.kind !== 'video');
    [...expandedShots].forEach(i => { if(!C.shots[i]) expandedShots.delete(i); });
    C.shots.forEach((s, i) => {
      const isPhoto = s.kind === 'photo';
      const isVideo = s.kind === 'video';
      const chip = C.editFrom ? editChip(s, i) : null;
      const open = expandedShots.has(i);
      /* 不再给「换一句」：描述本来就是可改的（点那句中文就能改），
         再放一个「从日记里另抽一句」既和它打架，也容易让人以为那是「重写」。 */
      const ops = isPhoto
        ? '<span class="shot-hint">这张照片按它原来的位置插在这里，只做轻微动效</span>'
        : isVideo
          ? '<span class="shot-hint">你自己拍的视频 · 原样拼进成片，不重画；字幕按原声里的说话时间加</span>'
          : '';
      /* 「重出这一段」只在这一格**真的有片**时才给。
         刚排完分镜、一段视频都还没生成的时候，这里没有「重出」可言 ——
         那是「创 作」一次把整条做出来；没片还挂一个重出按钮，等于让用户
         白点一次、白等一场，也把「先排分镜、再出片」这个顺序讲乱了。 */
      const resegLabel = isPhoto ? '重做这段动效' : '重出这一段';
      /* 视频段永远不给「重出」：那是用户拍的现场，重画就等于换掉他的东西 */
      const resegOp = (s.video && !isVideo)
        ? `<button data-op="reseg" type="button" class="reseg-btn${s.dirty ? '' : ' minor'}"`
          + ` title="${isPhoto ? '这段动效不理想？只重做这一段，别的段不动' : '这段不理想？只重出这一段，别的段不动'}">`
          + `${resegLabel}</button>`
        : '';
      /* 收起态左侧那张小图：按 9:16 原比例缩到一行高，不裁切 ——
         裁切的缩略图会让人误判画面（以前 9:16 塞进横条，只剩半截窗和手，看着像在缆车里）。
         展开时换成详情顶部的大图：一段只保留一个 <video>，不重复拉片。 */
      /* 视频段还没有生成片时，缩略图直接用用户那段视频的第一帧 */
      const vidSrc = s.video || (isVideo ? (s.src || '') : '');
      const mini = vidSrc
        ? `<video src="${mediaUrl(vidSrc)}#t=0.2" muted playsinline preload="metadata"></video>`
          + `<em class="dur">${Math.round(s.dur || 5)}s</em>`
        : (isPhoto && s.src
            ? `<img src="${mediaUrl(s.src)}" alt="${escHtml(s.photoName || '照片')}" loading="lazy">`
            : `<span class="mini-no">${escHtml(s.no || pad2(i + 1))}</span>`);
      const hero = open
        ? (vidSrc
            ? `<div class="shot-hero"><video src="${mediaUrl(vidSrc)}" muted loop playsinline controls preload="metadata"></video><em class="dur">${Math.round(s.dur || 5)}s</em></div>`
            : (isPhoto && s.src
                ? `<div class="shot-hero"><img src="${mediaUrl(s.src)}" alt="${escHtml(s.photoName || '照片')}"></div>`
                : ''))
        : '';
      const el = document.createElement('div');
      el.className = 'shot' + (isPhoto ? ' shot-photo' : '') + (isVideo ? ' shot-video' : '')
        + (s.dirty ? ' shot-dirty' : '') + (C.pickSegs.has(i) ? ' shot-picked' : '')
        + (open ? ' open' : '');
      el.dataset.i = i;
      el.innerHTML = `
        <div class="shot-row">
          ${canPick && !isVideo ? `<label class="seg-pick" title="勾上它，可以和别的段一起重出">
            <input type="checkbox" data-pick-seg="${i}"${C.pickSegs.has(i) ? ' checked' : ''}><i></i></label>` : ''}
          ${open ? '' : `<div class="shot-mini${s.video ? ' has-video' : ''}">${mini}</div>`}
          <div class="shot-brief">
            <div class="shot-head">
              <span class="shot-no">${escHtml(s.no || pad2(i + 1))}</span>
              <span class="shot-kind ${isVideo ? 'video' : (isPhoto ? 'photo' : 'comic')}">${isVideo ? '实拍视频' : (isPhoto ? '实拍插页' : '漫画格')}</span>
              ${chip ? `<span class="seg-chip ${chip.cls}">${chip.txt}</span>` : ''}
              <b>${escHtml(s.name || '')}</b>
              <span class="time">${escHtml(s.time || '')}</span>
            </div>
            <div class="shot-brief-desc${s.desc ? '' : ' empty'}">${escHtml(s.desc || '（这一段还没写画面描述 · 点开补一句）')}</div>
            <div class="shot-brief-cap">字幕：${isVideo ? subBrief(s) : capBrief(s)}</div>
            <div class="shot-progress"></div>
          </div>
          <div class="shot-rowops">
            ${resegOp}
            <button data-op="toggle" type="button" class="shot-fold">${open ? '收起 ▴' : '展开 ▾'}</button>
          </div>
        </div>
        <div class="shot-detail">
          ${hero}
          ${(isPhoto || isVideo) ? '' : shotMetaRow(s, i)}
          ${isVideo
            ? `<div class="shot-desc shot-desc-fixed">${escHtml(s.desc || '这一段是你自己拍的视频，原样拼进成片')}</div>`
            : `<div class="shot-desc edit-inline" contenteditable="true" spellcheck="false" data-field="desc">${escHtml(s.desc || '')}</div>`}
          ${isVideo ? subEditor(s, i) : capEditor(s, i)}
          ${ops ? `<div class="shot-ops">${ops}</div>` : ''}
          <div class="why-line"><span class="why">为什么这样分 ▾</span></div>
          <div class="why-detail hidden">${escHtml(s.why || defWhy(s))}</div>
        </div>`;
      const whyEl = el.querySelector('.why');
      if(whyEl) whyEl.onclick = ev => {
        ev.stopPropagation();
        el.querySelector('.why-detail').classList.toggle('hidden');
      };
      /* 点描述/字幕/小图 = 展开这一段；点描述还会把光标直接放进去 */
      const briefEl = el.querySelector('.shot-brief');
      if(briefEl && !open) briefEl.onclick = ev => {
        if(ev.target.closest('button, input, select, label')) return;
        toggleShotOpen(i, ev.target.closest('.shot-brief-desc') ? true : false);
      };
      const miniEl = el.querySelector('.shot-mini');
      if(miniEl && !open) miniEl.onclick = () => toggleShotOpen(i);
      const foldBtn = el.querySelector('[data-op=toggle]');
      if(foldBtn) foldBtn.onclick = () => toggleShotOpen(i);
      bindCapEditor(el, s, i);
      bindSubEditor(el, s, i);
      el.querySelectorAll('.edit-inline').forEach(ed => {
        ed.addEventListener('keydown', ev => {
          if(ev.key === 'Enter' && !ev.shiftKey){ ev.preventDefault(); ed.blur(); }
        });
        ed.addEventListener('blur', () => {
          const field = ed.dataset.field;
          const v = ed.textContent.replace(/\u00a0/g, ' ').replace(/\s+$/, '');
          if(v === (s[field] || '')) return;
          s[field] = v;
          /* 画面描述是这一格的「事实来源」：出片前会按它重写英文画面句，
             所以改了就一定得重出；字幕跟着重写（字幕是烧在成片里的旧句子，
             不改的话用户看到的第一眼还是「坐缆车」）。 */
          if(field === 'desc'){
            markShotOutdated(i, `第 ${i + 1} 段画面改了 · 要重出这一段`);
            autoCaption(i);
          }
          renderShots();
          if(C.editFrom) refreshEditBar();
          setCreateStatus('idle', field === 'desc'
            ? `第 ${i + 1} 段画面描述改了 · 这一段会按新描述重画，其余沿用`
            : `第 ${i + 1} 段字幕改了 · 不用重出，拼接时生效`);
        });
      });
      const resegBtn = el.querySelector('[data-op=reseg]');
      if(resegBtn) resegBtn.onclick = () => resegShots([i]);
      const pickBox = el.querySelector('[data-pick-seg]');
      if(pickBox) pickBox.onchange = () => togglePickSeg(i, pickBox.checked);
      /* 人物下拉 / 场景下拉：改了就等于改了这一段的内容，编辑态下要重出 */
      el.querySelectorAll('[data-pick-cast]').forEach(b => {
        b.onchange = () => toggleCast(i, b.dataset.pickCast, true);
      });
      const addCastBtn = el.querySelector('[data-cast-add]');
      if(addCastBtn) addCastBtn.onclick = ev => { ev.preventDefault(); openAddPerson(i); };
      const sceneSel = el.querySelector('[data-scene]');
      if(sceneSel) sceneSel.onchange = () => setShotScene(i, sceneSel.value);
      shotList.appendChild(el);
      if(s.state) paintShotState(i);
    });
    refreshMakeBtn();
    renderBulkBar();
    renderCastBox();
    /* 副标题跟着「现在能不能重出」变：
       已经有片的段才谈得上重出；一段都没出片时，这里是「改完去创作」。 */
    const anyVideo = C.shots.some(s => s.video);
    const sub = document.getElementById('createListSub');
    if(sub){
      sub.textContent = !anyVideo
        ? '点句子就能改 · 改完点「创 作」一次出片'
        : (C.shots.length > 1
            ? '点句子就能改 · 每段都能单独重出 · 勾几段可以一起重出'
            : '点句子就能改 · 改完这一段会重出，其余沿用');
    }
    const foldAll = document.getElementById('btnFoldAll');
    if(foldAll){
      foldAll.classList.toggle('hidden', C.shots.length < 2);
      const allOpen = C.shots.length > 0 && C.shots.every((_, i) => expandedShots.has(i));
      foldAll.textContent = allOpen ? '全部收起' : '全部展开';
    }
    syncStyleFold();
  }

  /* ---------- 多选批量重出 ----------
     勾选框在每张卡片上；只要勾了，就在分镜列表顶上出现一条「已选 N 段 · 重出」。
     它和「重出这一段」走的是同一个后端任务（reseg 带 indexes），
     区别只是段号从一段变成一串 —— 其余段照样原样沿用，不重做、不重复扣费。 */
  function bulkBarEl(){
    let el = document.getElementById('bulkBar');
    if(el) return el;
    el = document.createElement('div');
    el.id = 'bulkBar';
    el.className = 'bulk-bar hidden';
    shotList.parentNode.insertBefore(el, shotList);
    return el;
  }

  function togglePickSeg(i, on){
    if(on) C.pickSegs.add(i); else C.pickSegs.delete(i);
    const el = shotList.querySelector(`.shot[data-i="${i}"]`);
    if(el) el.classList.toggle('shot-picked', !!on);
    renderBulkBar();
  }

  function renderBulkBar(){
    const bar = bulkBarEl();
    const sel = [...C.pickSegs].filter(i => C.shots[i]).sort((a, b) => a - b);
    if(!sel.length){
      bar.classList.add('hidden');
      bar.innerHTML = '';
      return;
    }
    const all = C.shots.length;
    const every = sel.length === all;
    bar.classList.remove('hidden');
    bar.innerHTML = `
      <span class="bk-n">已选 <b>${sel.length}</b> 段</span>
      <span class="bk-t">只重做选中的，其余段原样沿用</span>
      <button type="button" class="bk-go">重出这 ${sel.length} 段</button>
      <button type="button" class="bk-all">${every ? '取消全选' : '全选'}</button>
      <button type="button" class="bk-none">清空</button>`;
    bar.querySelector('.bk-go').onclick = () => resegShots(sel);
    bar.querySelector('.bk-all').onclick = () => {
      if(every) C.pickSegs.clear();
      else C.shots.forEach((_, i) => C.pickSegs.add(i));
      renderShots();
    };
    bar.querySelector('.bk-none').onclick = () => {
      C.pickSegs.clear();
      renderShots();
    };
  }

  /* ---------- 分镜来源：编剧 agent；没连上就按日记原句切 ----------
     只在用户点「生成分镜脚本」时调用（force=true）。重复点就是重新排一份。 */
  async function ensureStoryboard(force){
    if(!C.style){
      setCreateStatus('bad', '先选一个风格 —— 风格决定镜头怎么排');
      refreshScriptBtn();
      return;
    }
    if(C.makeBusy) return;
    const key = boardKeyNow();
    if(!force && C.boardKey === key && C.shots.length){
      renderShots();
      renderCreateMeta();
      updatePreviewCaption();
      setCreateStatus('idle', `分镜已排好 · 共 ${C.shots.length} 段 · 改完点「创 作」`);
      return;
    }
    const diaryText = plainTextOf(S.selKey).trim();
    if(!diaryText){
      C.shots = []; C.cast = []; C.places = []; C.boardKey = '';
      renderShots();
      setCreateStatus('bad', '先写一句日记吧 —— 分镜是从你的文字里排出来的');
      refreshScriptBtn();
      return;
    }

    /* 排的过程中锁住按钮，避免连点堆出几份分镜 */
    const sb = document.getElementById('btnScript');
    if(sb){
      sb.disabled = true;
      sb.classList.remove('stale');
      const t = sb.querySelector('.bs-t'), s = sb.querySelector('.bs-s');
      if(t) t.textContent = '编剧正在排分镜…';
      if(s) s.textContent = `按「${C.style}」读你的日记，一般 10–30 秒`;
    }
    shotList.innerHTML = '<div class="sc-empty">编剧 agent 正在读日记、排情绪…</div>';
    setCreateStatus('idle', '编剧 agent 正在读日记、排情绪…');

    let data = null;
    /* 视频块没有 value，只按文字过滤会被悄悄删掉 —— 分镜里就少了这一段，
       成片里自然也看不到用户拍的视频（2026-12-02 修）。 */
    const blocks = blocksOf(S.selKey).filter(b => b.type === 'img' || b.type === 'video'
      || (b.value || '').trim());
    if(REAL_MODE){
      /* 大模型排分镜一般 10–30 秒，超过 8 秒还没回来就先说明一下，别让人以为卡死 */
      const hint = setTimeout(() => setCreateStatus('idle',
        '编剧还在写分镜（大模型一般 10–30 秒），写好会自动出现在这里…'), 8000);
      try{
        const r = await apiPost('/api/storyboard', {
          blocks: blocks.map(b => b.type === 'img'
            ? {type: 'img', src: b.src, name: photoName(b)}
            : b.type === 'video'
              ? {type: 'video', src: b.src, dur: Number(b.dur) || 0, name: b.name || ''}
              : {type: 'text', value: b.value}),
          mood: S.moods[S.selKey] || '治愈',
          style: C.style, light: C.light, duration: C.dur,
          /* 已经定下的人和地方带上：重排分镜时沿用它们，
             否则用户刚改好的人物会被编剧重新编一批盖掉。 */
          characters: C.cast, scenes: C.places
        });
        if(r && r.ok) data = r.data;
      }catch(e){
        console.warn('[拾光机] 编剧 agent 调用失败，改按日记原句切分镜：', e.message || e);
      }finally{
        clearTimeout(hint);
      }
    }

    if(data && Array.isArray(data.shots) && data.shots.length){
      applyStoryboard(data);
      const comic = C.shots.filter(s => s.kind === 'comic').length;
      const photo = C.shots.length - comic;
      setCreateStatus('idle',
        `排好了 ${C.shots.length} 段（${comic} 格漫画${photo ? ` · ${photo} 张实拍` : ''}）· 点句子就能改，改完点「创 作」`);
      /* 人物、场景已经在 applyStoryboard 里出来了；定妆图接着自动画。
         不 await：让用户马上就能看到分镜、开始改句子，脸在后台一张张补上。 */
      autoSheets();
    }else{
      C.shots = localStoryboard(blocks);
      /* 退回本地切分：没有编剧，也就没有人物表 —— 留着上一部的会让出片端
         拿着上一部的人去画这一部 */
      C.cast = []; C.places = [];
      C.boardKey = key;
      renderShots();
      setCreateStatus('warn', REAL_MODE
        ? '编剧接口没返回，先按你自己的句子顺序切了段（句子一个字没改）'
        : '没连上编剧模型，先按你自己的句子顺序切了段（句子一个字没改）');
    }
    C.boardKey = key;
    document.getElementById('createSub').textContent = createSubText();
    renderCreateMeta();
    updatePreviewCaption();
    refreshStaleChip();
  }

  /* 没有大模型时的兜底分镜：只做切分，不改写任何内容。
     v1.4 起要跟后端保持同一套规则 —— 文字按句切成漫画格，照片按它在日记里的位置插进去，
     否则「没连上模型」和「连上了」会排出两种顺序完全不同的片子。 */
  function localStoryboard(blocks){
    const events = [];
    blocks.forEach(b => {
      if(b.type === 'img' && b.src){
        events.push({k: 'p', src: b.src, name: photoName(b)});
        return;
      }
      if(b.type !== 'text') return;
      (b.value || '').split(/(?<=[。！？!?…；;])/).map(t => t.trim()).filter(Boolean)
        .forEach(t => events.push({k: 's', v: t}));
    });

    const runs = [];
    let cur = [];
    events.forEach(e => {
      if(e.k === 'p'){
        if(cur.length){ runs.push({text: cur}); cur = []; }
        runs.push({photo: e});
      }else{
        cur.push(e.v);
      }
    });
    if(cur.length) runs.push({text: cur});

    const target = Math.max(1, Math.min(6, Math.round(C.dur / 5)));
    const textIdx = runs.map((r, i) => (r.text ? i : -1)).filter(i => i >= 0);
    const totalS = textIdx.reduce((a, i) => a + runs[i].text.length, 0);
    const alloc = {};
    textIdx.forEach(i => {
      alloc[i] = Math.max(1, Math.round(runs[i].text.length / Math.max(1, totalS) * Math.min(target, totalS)));
    });
    let sum = Object.values(alloc).reduce((a, b) => a + b, 0);
    while(sum > target){
      const cand = Object.keys(alloc).filter(k => alloc[k] > 1);
      if(!cand.length) break;
      const k = cand.reduce((a, b) => (alloc[a] >= alloc[b] ? a : b));
      alloc[k]--; sum--;
    }

    const segs = [];
    runs.forEach((r, i) => {
      if(r.photo){
        segs.push({kind: 'photo', src: r.photo.src, photoName: r.photo.name, text: ''});
      }else{
        const k = Math.max(1, Math.min(alloc[i] || 1, r.text.length));
        let start = 0;
        for(let g = 0; g < k; g++){
          const end = start + Math.floor((r.text.length - start) / (k - g));
          segs.push({kind: 'comic', src: '', photoName: '', text: r.text.slice(start, end).join('')});
          start = end;
        }
      }
    });

    return segs.map((s, i) => ({
      id: `s${i + 1}`, kind: s.kind, src: s.src, photoName: s.photoName,
      no: pad2(i + 1),
      name: i === 0 ? '开场' : i === segs.length - 1 ? '收尾' : '推进',
      time: `${i * 5}-${(i + 1) * 5}s`,
      dur: 5,
      desc: s.kind === 'photo' ? '这一格是当时拍下的照片，让它自己轻轻动起来'
        : (s.text.length > 46 ? s.text.slice(0, 46) + '…' : s.text),
      caption: s.kind === 'photo' ? '实拍 · 那一刻'
        : s.text.replace(/\s/g, '').replace(/[。！？…；;，,、]+$/, '').slice(0, 12),
      prompt: '',
      why: '没连上大模型，所以按你日记里的句子顺序切段、照片留在它原来的位置，句子一个字没改。'
    }));
  }

  /* ---------- 出片 ---------- */
  async function makeWork(){
    if(C.makeBusy) return;
    if(C.mode === 'slide') return makeSlide();
    /* 「再改一版」时这个按钮有两个含义：
       还有段等着重出 → 先重出那一段（只补它，别的沿用）；
       全都齐了 → 直接拼成新的（只改字幕时走这里，零成本）。 */
    if(C.editFrom){
      const dirty = dirtyShots();
      /* 改过几段就一起重出几段：以前只重出第一段，剩下几段得再点几次，
         每次都是「重新排队 → 等 → 再点」，白白多等几轮。 */
      if(dirty.length) return resegShots(dirty);
      return stitchEdit();
    }
    return makeAI();
  }

  async function makeSlide(){
    /* 空段落（刚加还没写字）不能送进渲染，先滤掉。
       视频块没有 value，但它要进成片 —— 只按文字过滤会把它悄悄删掉。 */
    const blocks = blocksOf(S.selKey).filter(b => b.type === 'img' || b.type === 'video'
      || (b.value || '').trim());
    if(!blocks.some(b => b.type === 'text' && (b.value || '').trim())){
      setCreateStatus('bad', '先写一句日记吧 —— 短片里总得有你的文字');
      return;
    }
    const sec = estimateSlideSec(blocks);
    if(sec > 120){
      setCreateStatus('bad', `约 ${sec} 秒，超过 2 分钟上限，精简一点吧`);
      return;
    }
    /* 幻灯片从「页面里等 30 秒」改成「进同一条队列」：
       以前它不产生任务记录，制作队列里看不到，也停不了、关掉页面就白等。
       现在它是一条 kind=slide 的任务（后端走单独通道，不排在 AI 片子后面），
       队列里能看到、能停、能重试 —— 和「动起来」同一套口径。 */
    C.makeBusy = true;
    btnMake.disabled = true;
    btnMake.textContent = '入队中…';
    setCreateStatus('idle', `正在合成约 ${sec} 秒的片子（纯本地渲染，不花钱）· 一般 20–40 秒`);
    try{
      await enqueue({
        kind: 'slide',
        date: S.selKey,
        mood: S.moods[S.selKey] || '',
        date_label: S.selKey.replace(/-/g, '.'),
        /* 文字、照片、视频都进成片；录音不参与（用户 2026-12-02 拍板：
           视频地位和照片、文字一样，音频保持现状）。视频按日记里的顺序整段拼，不裁。 */
        blocks: blocks.filter(b => b.type === 'text' || b.type === 'img' || b.type === 'video')
          .map(b => b.type === 'img'
          ? {type: 'img', src: b.src, name: photoName(b)}
          : b.type === 'video'
            ? {type: 'video', src: b.src, dur: Number(b.dur) || 0, name: b.name || '',
               /* 实时字幕跟着视频块走：[{text,start,end}]，按说话时间窗烧进成片 */
               caps: Array.isArray(b.caps) ? b.caps.filter(c => c && (c.text || '').trim()) : []}
            : {type: 'text', value: b.value}),
        /* '' = 不要配乐（幻灯片从无声升级到可选） */
        bgm: C.bgm === 'none' ? '' : C.bgm,
        photo_sec: 3.0,
        snapDiary: snapDiaryNow(S.selKey),
        snapPhotos: snapPhotosNow(S.selKey)
      }, '已交给服务器合成 · 可以离开这页，关掉也不会停');
    }catch(e){
      C.makeBusy = false;
      btnMake.disabled = false;
      btnMake.textContent = '重新创作';
      setCreateStatus('bad', '入队失败：' + String(e.message || e).slice(0, 90));
    }
  }

  /* ---------- 出片：逐段串行 → 全成功 → 本地拼成一条 ---------- */
  /* 为什么必须串行：漫画段要拿上一段的最后一帧当首帧（首帧串接），
     第 N 段就得等第 N-1 段。照片段不用等，但它会打断这条链 ——
     一张真照片动起来之后，画风已经回不到二次元，所以下一格从文字重新起。 */

  /* ---------- 出片：交给服务端队列 ----------
     以前这里是一个 for 循环：逐段 await、逐段刷新状态，全在浏览器里跑。
     一档片子一两分钟，中途刷新或关页面进度就全没 —— 这正是「我生成的作品不见了」
     那类问题的根源（V2-50）。现在浏览器只做三件事：入队 → 轮询进度 → 原地放结果。
     真正在干活的是 backend/jobq.py 里的单 worker，页面关掉它也照跑。 */

  /* 一段 → 一条可入队的记录。
     video 就是「已有片段」：带上它，服务端直接跳过这段，不再扣一次费 ——
     「再改一版」和「失败重试」都靠这个字段省下已经花过的钱。 */
  function shotPayload(s, i){
    return {
      no: s.no || pad2(i + 1),
      kind: s.kind === 'video' ? 'video' : (s.kind === 'photo' ? 'photo' : 'comic'),
      desc: s.desc || '',
      caption: s.caption || '',
      /* 一段可以有多条字幕（一条一行，≤14 字）。后端按它算时间窗挨个烧上去；
         老作品没有 captions，后端会用 caption 兜一条，所以这里传空数组也无妨。 */
      captions: capLines(s).map(x => x.text),
      /* 视频段的实时字幕：带时间（相对这一段），后端按这个时间窗烧白字黑边。
         漫画格用 captions（不带时间，按段长均分），两者互不影响。 */
      caps: subLines(s),
      prompt: s.prompt || '',
      /* 视频段用它自己的长度：整段拼，不裁 */
      dur: s.kind === 'video' ? (Number(s.dur) || 5) : (s.dur || 5),
      video: s.kind === 'video' ? (s.video || s.src || '') : (s.video || ''),
      src: s.src || '',
      /* 这一格谁出场、在哪。存 id 不存名字：名字改了不该让已出的片段看起来「换人」。 */
      cast: Array.isArray(s.cast) ? s.cast.slice() : [],
      scene: s.scene || '',
      dirty: !!s.dirty
    };
  }

  /* 编辑态里「真要重出」的段：改了画面描述、换了照片。
     只改字幕不算 —— 字幕是拼接时才烧上去的，重拼一下就变，零成本。 */
  function dirtyShots(){
    const out = [];
    C.shots.forEach((s, i) => { if(s.dirty) out.push(i); });
    return out;
  }

  function jobBody(kind, extra){
    /* 视频块没有 value，只按文字过滤会把它丢掉 —— 服务端重排分镜时就没有这一段，
       成片里用户拍的视频凭空消失（2026-12-02 修）。 */
    const blocks = blocksOf(S.selKey).filter(b => b.type === 'img' || b.type === 'video'
      || (b.value || '').trim());
    const body = {
      kind,
      date: S.selKey,
      mood: S.moods[S.selKey] || '治愈',
      style: C.style || '',
      light: C.light || '',
      duration: C.dur,
      date_label: S.selKey.replace(/-/g, '.'),
      world: C.boardWorld || '',
      blocks: blocks.map(b => b.type === 'img'
        ? {type: 'img', src: b.src, name: photoName(b)}
        : b.type === 'video'
          ? {type: 'video', src: b.src, dur: Number(b.dur) || 0, name: b.name || ''}
          : {type: 'text', value: b.value}),
      shots: C.shots.map(shotPayload),
      /* 人物表 / 场景表原样带给后端：出片时按它取定妆图、算人物锚和场景锚。
         不带的话后端只能从文字重新猜人，「同一个人」就断在这里。 */
      characters: C.cast,
      scenes: C.places,
      bgm: C.bgm,             /* 配乐跟着选择走：重出、编辑态拼接都沿用 */
      from: C.editFrom || '',
      ver: C.editVer || 1,
      snapDiary: snapDiaryNow(S.selKey),
      snapPhotos: snapPhotosNow(S.selKey)
    };
    return Object.assign(body, extra || {});
  }

  async function enqueue(body, note){
    const r = await apiPost('/api/queue/enqueue', body);
    attachJob(r.job, r.reused ? r.note : note);
    return r;
  }

  /* 出片前给「没写描述的地方」补一句，并重写它的场景锚。
     为什么要在出片前做：锚是唯一会留在画面里的东西，而锚是从描述写出来的。
     用户在「加一个地方」里只填了名字（「去老君山的公路上」），描述空着，
     模型就会写一句公路空镜 —— 人在车里这件事丢了，画出来像从缆车/天上看下去。
     已有描述的地方不动；用户手改过锚（anchorUser）的也不动。 */

  /* 字幕里还写着「别处」吗？
     片子里有「老君山缆车」这一处，这一格现在却在「去老君山的公路上」，
     字幕却还烧着「第一次坐缆车，得意！」—— 看片的人第一眼就读这句。
     做法：把每个地名切成两个字一段，字幕里出现了别处的词、却没出现在现在这处，
     就算「串味了」，得按现在的描述重写一次。 */
  function captionSmellsWrong(i){
    const s = C.shots[i];
    if(!s || s.kind === 'photo') return false;
    const cap = capText(s);          /* 多条字幕一起查，别只看第一条 */
    if(!cap) return false;
    const cut = t => {
      const out = new Set(); const v = String(t || '');
      for(let k = 0; k + 2 <= v.length; k++) out.add(v.slice(k, k + 2));
      return out;
    };
    const cur = placeById(s.scene);
    const curG = cut((cur || {}).name || '');
    for(const p of C.places){
      if(p === cur) continue;
      for(const g of cut(p.name)){
        if(!curG.has(g) && cap.includes(g)) return true;
      }
    }
    return false;
  }

  /* 出片前的自检（点「创 作」/「重出这一段」都会走一遍）：
     ① 没描述的地方补描述、重写场景锚（锚空着，模型只能画成空镜公路）；
     ② 要重出的段、以及字幕里还写着别处的段，按现在的描述重写字幕。
     这一步不花出片的钱，只是几句小模型调用；不做的话，用户会看到
     「画面换了、字幕还是缆车」，或者「锚还是空镜，画出来像航拍」。 */
  async function preflight(){
    await healPlaces();
    await refreshCaptions();
  }

  /* 只重写字幕：拼接不花钱，字幕是拼的时候才烧上去的，所以「拼成新的」也该顺手核一遍。
     不能连带 healPlaces —— 改锚会让格子变脏，而「拼成新的」不会重出画面。 */
  async function refreshCaptions(){
    const todo = [];
    C.shots.forEach((s, i) => {
      if(s.kind === 'photo' || s.capUser) return;
      if(s.dirty || captionSmellsWrong(i)) todo.push(i);
    });
    for(const i of todo){
      await autoCaption(i);
    }
  }

  async function makeAI(){
    /* 先说最根本的那件事：没有日记文字，选什么风格都出不了片。
       以前先问风格，用户选完才被告知「先写一句日记」，白走一步。 */
    const blocks0 = blocksOf(S.selKey);
    if(!blocks0.some(b => b.type === 'text' && (b.value || '').trim())){
      setCreateStatus('bad', '先写一句日记吧 —— 短片里总得有你的文字');
      return;
    }
    if(!C.style){
      setCreateStatus('bad', '先选一个风格 —— 分镜要按风格排');
      return;
    }
    if(!REAL_MODE){
      setCreateStatus('bad', '「让照片动起来」要连上百炼才能出片。现在没连上，回首页选「幻灯片」可以免费出片。');
      return;
    }
    const blocks = blocks0;
    C.makeBusy = true;
    btnMake.disabled = true;
    btnMake.textContent = '入队中…';
    C.shots.forEach(s => { if(!s.video){ s.state = ''; s.stateText = ''; } });
    renderShots();
    try{
      /* 没有分镜也能直接点「创 作」：后端会先排分镜再出片（一键到底）。
         不该逼用户先点一次「生成分镜脚本」、再点一次「创 作」。 */
      if(C.shots.length) await preflight();
      await enqueue(jobBody('film'),
        C.shots.length ? '已交给服务器做 · 可以离开这页，关掉也不会停'
                     : '正在排分镜，排好就开始出片 · 可以离开这页');
    }catch(e){
      C.makeBusy = false;
      btnMake.disabled = false;
      refreshMakeBtn();
      setCreateStatus('bad', '入队失败：' + String(e.message || e).slice(0, 90));
    }
  }

  function stopJobTimer(){
    if(C.jobTimer){ clearInterval(C.jobTimer); C.jobTimer = null; }
  }

  function attachJob(job, note, opts){
    /* lock=true（默认）：这一页正在等这条任务，创作按钮锁住、只显示进度 ——
       点「创 作」当场入队时用这个。
       lock=false：「接上一条还在跑的」，看得到进度但按钮不锁 —— 用户手上
       还有新写的东西要做，不能因为上一条没跑完就点不动。 */
    const lock = !(opts && opts.lock === false);
    C.job = job;
    C.jobPage = true;               /* 这条就是当前这一页的任务 */
    C.jobLock = lock;
    C.makeBusy = lock;
    btnMake.disabled = lock;
    if(lock) btnMake.textContent = job.kind === 'slide'
      ? '合成中…'
      : (job.status === 'queued' ? '排队中…' : '做片中…');
    else refreshMakeBtn();
    if(Array.isArray(job.shots) && job.shots.length && C.shots.length !== job.shots.length){
      /* 服务端刚排出来的分镜：拿回来画成卡片，等待期间才有东西可看 */
      C.shots = job.shots.map(s => ({...s}));
      renderShots();
    }
    setCreateStatus('idle', note || '已经交给服务器了 · 这一页关掉也不会停');
    paintPill();
    refreshStopBtn();
    stopJobTimer();
    C.jobTimer = setInterval(pollJob, 2500);
    QUEUE.refresh();          /* 导航上的队列角标跟着真实条数走，不只写 1 */
    pollJob();
  }

  /* 这条任务跑了多久。并发时进度会「憋」一阵再跳，光看数字分不清是在跑还是卡死 ——
     时间在动就是活的，「已用 2:10」比一根不动的条更让人放心。 */
  function jobElapsed(j){
    const t = Date.parse(String(j.created_at || '').replace(' ', 'T'));
    if(!t) return '';
    const sec = Math.max(0, Math.round((Date.now() - t) / 1000));
    if(sec < 5) return '';
    const m = Math.floor(sec / 60);
    return m ? `${m}:${pad2(sec % 60)}` : `${sec} 秒`;
  }

  async function pollJob(){
    if(!C.job || !C.job.id){ stopJobTimer(); return; }
    let r = null;
    try{
      r = await http('/api/queue/job/' + C.job.id, {cache: 'no-store'})
        .then(x => x.json());
    }catch(e){
      return;                     /* 网络抖一下不算失败，下一轮再看 */
    }
    if(!r || !r.ok || !r.job) return;
    C.job = r.job;
    applyJob(r.job);
    refreshStopBtn();                 /* 跑完 / 失败 / 被停：这一下把「停止制作」收回去 */
  }

  /* 把 job 的分段状态映射回分镜卡片 —— 卡片本身就是进度条。
     每段一出片就贴上它的缩略图，等待期间有东西看，不是干等一根条。

     onPage=false：这条任务不是这一页的（比如别的日子那条还在跑）。
     只更新胶囊/角标与作品，绝不往当前创作页写进度、改按钮 —— 否则用户
     写完新日记进来，看到的是上一条片子的制作界面（2026-12-03 用户报的 bug）。 */
  function applyJob(j){
    const onPage = C.jobPage !== false;
    const locked = C.jobLock !== false;
    const shots = (onPage && Array.isArray(j.shots)) ? j.shots : [];
    const before = onPage ? C.shots.map(s => s.video || '').join('|') : '';
    if(shots.length){
      if(C.shots.length !== shots.length){
        C.shots = shots.map(s => ({...s, state: s.state || '', stateText: s.stateText || ''}));
        renderShots();
      }else{
        shots.forEach((s, i) => {
          const cur = C.shots[i];
          if(!cur) return;
          cur.state = s.state || '';
          cur.stateText = s.stateText || '';
          if(s.video) cur.video = s.video;
          if(s.planSeen) cur.planSeen = s.planSeen;
          /* 出片端按新描述重写过这一格的英文画面句：拿回来，
             不然下次再点「创 作」带的还是老句子（写了 cable car 的那句）。 */
          if(s.prompt) cur.prompt = s.prompt;
          /* 视频段的实时字幕在出片期间不会变，但任务态里的那份要能回填
             （「再改一版」从作品快照进编辑态时，靠它把字幕带回来） */
          if(Array.isArray(s.caps)) cur.caps = s.caps;
          /* 这一段已经按新内容出完了：脏标记必须清掉，
             否则每点一次「创 作」都会把它再重做一遍、再扣一次钱。 */
          if(s.state === 'ok' || s.state === 'keep') cur.dirty = false;
        });
      }
    }
    if(onPage){
      const after = C.shots.map(s => s.video || '').join('|');
      if(after !== before){ renderShots(); renderCreateMeta(); }
      else C.shots.forEach((s, i) => paintShotState(i));
    }

    if(j.status === 'done'){ onJobDone(j, onPage); return; }
    if(j.status === 'failed'){ onJobFailed(j, onPage); return; }
    if(j.status === 'canceled'){
      stopJobTimer();
      if(!onPage){ paintPill(); QUEUE.refresh(); return; }
      C.makeBusy = false;
      btnMake.disabled = false;
      refreshMakeBtn();
      setCreateStatus('idle', j.kind === 'slide'
        ? '已取消 · 没存进作品，重新点一次「创 作」就行'
        : '已取消 · 已经做好的段都留着，随时可以接着补');
      paintPill();
      QUEUE.refresh();
      return;
    }
    if(!onPage){ paintPill(); return; }
    const n = j.total || C.shots.length;
    const p = Math.min(j.progress || 0, n || 0);
    /* 后端并发跑的文案自带「已完成 3/6」，这里再加一次就成了「3/6 · 3/6」 */
    let tip = j.stage || '正在做…';
    if(n && !/\d\s*\/\s*\d/.test(tip)) tip += ` · ${p}/${n}`;
    const spent = jobElapsed(j);
    if(spent) tip += ` · 已用 ${spent}`;
    /* 没锁着的（接上来的旧任务）：说清楚「按钮能点，点了就是再做一条」 */
    if(!locked) tip += ' · 这条在后台跑，要做新的直接点右边';
    setCreateStatus('idle', tip);
    /* 按钮上直接报数：6 段同时在跑，光看「做片中…」分不清是在跑还是卡死了 */
    if(!locked){ btnMake.disabled = false; refreshMakeBtn(); }
    else if(j.kind === 'slide') btnMake.textContent = '合成中…';
    else btnMake.textContent = (j.kind === 'film' && n) ? `做片中 ${p}/${n}` : '做片中…';
    paintPill();
  }

  function onJobDone(j, onPage){
    const page = onPage !== false;
    stopJobTimer();
    C.makeBusy = false;
    btnMake.disabled = false;
    const idx = (j.payload && j.payload.index) || 0;

    /* 幻灯片：不拼段、没有分镜，只把成片放出来 + 作品收进来。
       作品是后端写库的（关掉页面也存得住），这里只做「拿回来给页面看」。 */
    if(j.kind === 'slide'){
      const w = j.work || null;
      if(w) adoptWork(w);
      const dur = (w && w.dur) || 0;
      if(j.video_url && page){
        lastResult = {key: createKey(), url: j.video_url, dur};
        if(S.view === 'create') showResultVideo(j.video_url, dur);
      }
      if(page){
        const screens = (w && (w.screens || w.shots)) || 0;
        setCreateStatus('ok', `成片了 · ${dur} 秒${screens ? ' · ' + screens + ' 屏' : ''}`
          + ` · 0 元 · 已存进「我的作品」`);
        btnMake.textContent = '再创作一次';
      }
      paintPill();
      QUEUE.refresh();
      if(!page || S.view !== 'create') noteGlobal(`幻灯片好了 · ${dur} 秒 · 去「我的作品」看`);
      return;
    }

    /* 重出（一段或几段）：只换这几段，不拼、不存作品 —— 等用户确认满意再点「拼成新的」 */
    if(j.kind === 'reseg'){
      const idxs = (j.payload && Array.isArray(j.payload.indexes) && j.payload.indexes.length)
        ? j.payload.indexes.map(Number).filter(k => C.shots[k])
        : [idx];
      idxs.forEach(k => {
        const s = C.shots[k];
        if(!s) return;
        /* 视频地址已经由 applyJob 贴上来了；这里只收尾状态与「新基准」 */
        s.state = 'ok';
        s.stateText = idxs.length > 1 ? `✓ 这一段已重出（共 ${idxs.length} 段）` : '✓ 已重新出片';
        s.dirty = false;
        /* 「沿用」这个签是说给「跟原片比没动过」的段听的。
           这一段画面已经换成新出的了，再挂「沿用」就是骗人 —— 记一个已重出。 */
        s.regen = true;
        C.pickSegs.delete(k);              /* 重出过的段不再占着勾选 */
        if(C.base[k]){
          C.base[k] = Object.assign({}, C.base[k], {
            desc: s.desc || '', caption: s.caption || '',
            captions: capLines(s).map(x => ({text: x.text})),
            prompt: s.prompt || '', video: s.video || ''
          });
        }
      });
      if(!page){ paintPill(); QUEUE.refresh(); return; }
      renderShots();
      const label = idxs.length === 1
        ? `第 ${idxs[0] + 1} 段`
        : `第 ${idxs.map(x => x + 1).join('、')} 段`;
      setCreateStatus('ok', C.editFrom
        ? `${label}重出了 · 其余段沿用 · 点「拼成新的」就出一条新片（存成第 ${C.editVer} 版）`
        : `${label}重出了 · 其余段沿用`);
      refreshMakeBtn();
      paintPill();
      return;
    }

    const w = j.work || null;
    if(w) adoptWork(w);
    const dur = (w && w.dur) || 0;
    if(!page){ paintPill(); QUEUE.refresh(); return; }
    if(j.video_url){
      lastResult = {key: createKey(), url: j.video_url, dur};
      if(S.view === 'create') showResultVideo(j.video_url, dur);
    }
    C.shots.forEach(s => { if(s.video){ s.state = 'ok'; s.stateText = '✓ 已出片'; } });
    renderShots();
    const ver = (w && w.ver) || C.editVer || 1;
    setCreateStatus('ok',
      `成片了 · ${dur} 秒 · 已存进「我的作品」` + (ver > 1 ? ` · 第 ${ver} 版` : ''));
    btnMake.textContent = '再创作一次';
    C.editFrom = ''; C.base = []; C.editVer = 1; C.style0 = ''; C.light0 = '';
    C.bgm = 'soft';                    /* 新的一条回到默认「温柔」 */
    renderBgmRow();
    refreshEditBar();
    paintPill();
    QUEUE.refresh();
    if(S.view !== 'create') noteGlobal(`片好了 · ${dur} 秒 · 去「我的作品」看`);
  }

  function onJobFailed(j, onPage){
    const page = onPage !== false;
    stopJobTimer();
    C.makeBusy = false;
    btnMake.disabled = false;
    paintPill();
    QUEUE.refresh();
    if(!page) return;
    const err = (j.error || '').slice(0, 60);
    /* 幻灯片没有「段」：说的是「这一版没合出来，再合一次」，别拿分镜的话术套 */
    if(j.kind === 'slide'){
      btnMake.textContent = '重新合成';
      setCreateStatus('bad', `${j.stage || '没合出来'}${err ? '（' + err + '）' : ''}`
        + ' · 点「创 作」再合一次（本地渲染，不花钱）');
      return;
    }
    C.shots.forEach(s => {
      if(!s.video){
        s.state = 'bad';
        s.stateText = `没出来${err ? '：' + err : ''}`;
      }
    });
    renderShots();
    if(C.editFrom) refreshMakeBtn();       /* 编辑/精修态：有段缺就是「拼成新的」或「重出」 */
    else btnMake.textContent = '重试出片';
    setCreateStatus('bad',
      `${j.stage || '有一段没出来'} · 已出的段都留着，重试只补缺的那段`
      + (err ? `（${err}）` : ''));
  }

  /* 后端出的作品直接收进来（队列写库 + 这里同步一次，两边就不会对不上） */
  function adoptWork(w){
    if(!w || !w.id) return;
    const i = WORKS.findIndex(x => x && x.id === w.id);
    if(i >= 0) WORKS[i] = w;
    else WORKS.unshift(w);
    C.newWork = w.id;
    saveWorks(true);      /* 队列刚出的片：立刻落库，别等 400ms 防抖 */
    renderWorks();
  }

  /* 某一段失败后的重试：整条重新入队，但已出的段带着 video 上去 —— 服务端直接跳过，
     只补缺的那段，补齐了自动拼成一条。 */
  async function regenShot(i){
    if(C.makeBusy) return;
    if(!REAL_MODE){
      setCreateStatus('bad', '要连上百炼才能重出这一段');
      return;
    }
    if(!C.shots[i]) return;
    C.makeBusy = true;
    btnMake.disabled = true;
    btnMake.textContent = '入队中…';
    try{
      await enqueue(jobBody('film'),
        `第 ${i + 1} 段重新排队 · 已出的段不会重做、不会重复扣费`);
    }catch(e){
      C.makeBusy = false;
      btnMake.disabled = false;
      btnMake.textContent = '重试出片';
      setCreateStatus('bad', '重试失败：' + String(e.message || e).slice(0, 90));
    }
  }

  /* 用户对某几段不满意：只重出这几段，其余段原样沿用。
     一段和多段是同一条路（后端 reseg 认 indexes），所以「重出这一段」和
     「勾几段一起重出」不会走到两套逻辑上去，行为永远一致。
     如果这一片已经出过片（有作品），顺手进入「改这一版」的状态 ——
     重出完点「拼成新的」就能落成新一版，而不是整条重排一遍。 */
  async function resegShots(idxs){
    if(C.makeBusy){
      /* 点了没反应是最糟的反馈：手上那条还没跑完，就说清楚为什么 */
      setCreateStatus('warn', '正在做片 · 等这一段跑完再点重出（同时跑会互相挤占额度）');
      return;
    }
    const list = (idxs || []).map(Number).filter(i => Number.isInteger(i) && C.shots[i])
      .filter((v, k, a) => a.indexOf(v) === k).sort((a, b) => a - b);
    if(!list.length) return;
    if(!REAL_MODE){
      setCreateStatus('bad', '要连上百炼才能重出这一段');
      return;
    }
    enterRefine();
    C.makeBusy = true;
    btnMake.disabled = true;
    btnMake.textContent = '入队中…';
    const label = list.length === 1
      ? `第 ${list[0] + 1} 段`
      : `第 ${list.map(x => x + 1).join('、')} 段`;
    try{
      await preflight();
      await enqueue(jobBody('reseg', {
        index: list[0],
        indexes: list,
        revised: Math.max(...list.map(i => (C.shots[i].revised || 0) + 1))
      }), `${label}重新出片 · 其余段原样沿用，不重新生成`);
    }catch(e){
      C.makeBusy = false;
      btnMake.disabled = false;
      refreshMakeBtn();
      setCreateStatus('bad', '重出失败：' + String(e.message || e).slice(0, 90));
    }
  }

  /* 兼容老调用点（失败重试、主按钮）：单段就是「只有一段的批量」 */
  function resegShot(i){ return resegShots([i]); }

  /* 已经在创作页把片出完了，用户接着对某一段不满意 —— 这时还没有「编辑态」，
     直接重出会得到一段新视频、却拼不进任何一版里去（按钮还写着「创 作」）。
     所以重出前先认一下：这一天最新的那条作品如果留着分段快照，就把它当作
     「正在改这一版」，重出完的落点就是「拼成新的」。
     找不到作品（还没出过片）也没关系：重出的段会带着 video 回去，
     下次点「创 作」时后端会跳过它，只补缺的段。 */
  function enterRefine(){
    if(C.editFrom) return true;
    const cands = (WORKS || []).filter(w => w && workDate(w) === S.selKey
      && Array.isArray(w.segs) && w.segs.length === C.shots.length);
    const w = cands[0] || null;
    if(!w) return false;
    C.editFrom = w.id;
    C.editVer = (w.ver || 1) + 1;
    C.style0 = styleCanon(w.style || C.style || '');
    C.light0 = lightCanon(w.light || w.style || '') || C.light || '';
    C.base = w.segs.map(s => ({...s}));
    C.bgm = bgmNorm(w._bgm);
    refreshEditBar();
    return true;
  }

  /* 编辑态 · 直接拼成新的一条：改的只有字幕时走这里，一点钱都不花 */
  async function stitchEdit(){
    if(C.makeBusy) return;
    C.makeBusy = true;
    btnMake.disabled = true;
    btnMake.textContent = '入队中…';
    try{
      await refreshCaptions();
      await enqueue(jobBody('stitch'), '正在拼成新的（本地拼，不花钱）');
    }catch(e){
      C.makeBusy = false;
      btnMake.disabled = false;
      refreshMakeBtn();
      setCreateStatus('bad', '拼接失败：' + String(e.message || e).slice(0, 90));
    }
  }

  /* ---------- 悬浮胶囊：只有离开了创作页才浮出来 ----------
     出片要一两分钟，用户不会干等着 —— 会回首页写日记、翻日历。
     进度得跟着人走，而不是锁在某个页面里。 */
  function paintPill(){
    const box = document.getElementById('qPills');
    if(!box) return;
    refreshQueueBadge();
    if(!C.job || S.view === 'create' || S.view === 'queue'){
      box.className = 'q-pills hidden';
      box.innerHTML = '';
      return;
    }
    const j = C.job;
    const n = j.total || (j.shots || []).length || 0;
    const p = Math.min(j.progress || 0, n || 0);
    let cls = 'run';
    let html = '';
    if(j.status === 'done'){
      const dur = (j.work && j.work.dur) || 0;
      cls = 'ok';
      html = `<b>好了${dur ? ' · ' + dur + ' 秒' : ''}</b><span>点开看 ▸</span>`;
    }else if(j.status === 'failed'){
      cls = 'bad';
      html = `<b>${escHtml(String(j.stage || '有一段没出来').slice(0, 14))}</b><span>点一下重试</span>`;
    }else if(j.status === 'canceled'){
      cls = 'bad';
      html = `<b>已取消</b><span>点开看</span>`;
    }else{
      html = j.kind === 'slide'
        ? `<i class="p-spin"></i><b>合成中${n ? ' ' + p + '/' + n : ''}</b><span>▸</span>`
        : `<i class="p-spin"></i><b>做片中${n ? ' ' + p + '/' + n : ''}</b><span>▸</span>`;
    }
    box.className = 'q-pills';
    box.innerHTML = `<button type="button" class="q-pill ${cls}" id="qPillBtn">${html}</button>`;
    document.getElementById('qPillBtn').onclick = onPillClick;
  }

  function onPillClick(){
    const j = C.job;
    if(!j) return;
    if(j.status === 'queued' || j.status === 'running'){
      /* 任务还在跑：切到「这一天的 AI 片」并把进度接回来。
         只切视图的话，创作页会按幻灯片那套文案说「点右边创作出片」，
         和左上角「做片中」自相矛盾 —— 用户很可能再点一次，重复排队。
         幻灯片任务则回到幻灯片那一版，别把人硬拽到 AI 页。 */
      const d = j.payload && j.payload.date;
      if(d && d !== S.selKey) selectKey(d);
      const want = j.kind === 'slide' ? 'slide' : 'ai';
      if(C.mode !== want) setMode(want);
      switchView('create');
      attachJob(j, '接上刚才那条任务 · 进度还在');
      return;
    }
    if(j.status === 'done'){
      const w = j.work;
      C.job = null;
      paintPill();
      if(w && findWork(w.id)) openWork(w.id);
      else switchView('works');
      return;
    }
    if(j.status === 'failed' || j.status === 'canceled'){
      if(j.payload && j.payload.date && j.payload.date !== S.selKey) selectKey(j.payload.date);
      if(j.kind === 'slide'){
        /* 幻灯片没有「重出这一段」：回那一天，重新点一次「创 作」就行 */
        if(C.mode !== 'slide') setMode('slide');
        switchView('create');
        return;
      }
      switchView('create');
      regenShot(0);
      return;
    }
    switchView('create');
  }

  function refreshQueueBadge(){
    const el = document.getElementById('worksBadge');
    if(!el) return;
    const live = C.job && (C.job.status === 'queued' || C.job.status === 'running');
    el.classList.toggle('hidden', !live);
    el.textContent = '1';
  }

  /* 刷新页面 / 重进之后把还没跑完的任务挂回来 —— 这是「关掉也不停」的另一半。
     不主动发 GET 的话，用户回来只会看到一个空的创作页，以为白等了一场。 */
  async function resumeQueue(){
    let r = null;
    try{
      r = await http('/api/queue/jobs?active=1', {cache: 'no-store'})
        .then(x => x.json());
    }catch(e){
      return;
    }
    const jobs = (r && r.jobs) || [];
    if(!jobs.length){ C.job = null; QUEUE.badge(0); paintPill(); return; }
    QUEUE.badge(jobs.length);
    const job = jobs[jobs.length - 1];
    C.job = job;
    const sameDay = !!(job.payload && job.payload.date) && job.payload.date === S.selKey;
    C.jobPage = sameDay;
    if(sameDay && Array.isArray(job.shots) && job.shots.length){
      C.shots = job.shots.map(s => ({...s}));
      renderShots();
      renderCreateMeta();
    }
    if(sameDay && S.view === 'create'){
      /* 日记改过、或者是重出任务：接上进度，但按钮不锁 ——
         这条出的是旧版，用户要按现在这版再做一条，不能被它挡着。 */
      const lock = job.kind !== 'reseg' && jobMatchesDiary(job);
      attachJob(job, lock ? '接上刚才那条任务 · 进度还在'
        : '这一条在后台跑 · 改过日记的话，直接点「创 作」就能再做一条', {lock});
    }else{
      C.jobLock = false;
      paintPill();
      if(S.view !== 'create'){
        noteGlobal(`「${mdLabelY(job.payload && job.payload.date)}」的片还在做 · 右下角能看到进度`);
      }
    }
  }

  /* 编辑条：告诉用户改的是哪一条、原片不动、存成第几版 */
  function refreshEditBar(){
    const bar = document.getElementById('editBar');
    if(!bar) return;
    bar.classList.toggle('hidden', !C.editFrom);
    if(!C.editFrom) return;
    const t = document.getElementById('editBarText');
    if(t) t.textContent = `正在改 ${mdLabelY(S.selKey) || '这一条'} 的片 · 拼好存成第 ${C.editVer} 版`;
  }

  document.getElementById('editExit').onclick = () => {
    C.editFrom = ''; C.base = []; C.editVer = 1; C.style0 = ''; C.light0 = '';
    C.bgm = 'soft';
    renderBgmRow();
    C.shots.forEach(s => { delete s.dirty; });
    C.job = null;
    stopJobTimer();
    C.makeBusy = false;
    refreshEditBar();
    renderShots();
    btnMake.disabled = false;
    btnMake.textContent = '创 作';
    setCreateStatus('idle', '已退出改动 · 原来那条作品没动过');
    switchView('works');
  };

  /* ---------- 入口绑定 ---------- */
  function enterCreate(){
    const warn = document.getElementById('pickWarn');
    const blocks = blocksOf(S.selKey);
    const hasText = blocks.some(b => b.type === 'text' && (b.value || '').trim());
    const photos = blocks.filter(b => b.type === 'img').length;
    if(C.mode === 'slide'){
      if(!hasText){
        warn.textContent = photos ? '只有照片不行哦 —— 写两句吧，短片里总得有你的文字' : '先写一句日记吧';
        warn.classList.add('show');
        return;
      }
      const sec = estimateSlideSec(blocks);
      if(sec > 120){
        warn.textContent = `内容太长（约 ${sec} 秒），最长支持 2 分钟，精简一点吧`;
        warn.classList.add('show');
        return;
      }
    }else if(!photos){
      warn.textContent = '「让照片动起来」至少要 1 张照片';
      warn.classList.add('show');
      return;
    }
    warn.textContent = '';
    warn.classList.remove('show');
    /* 要拿这一天的内容出片了，说明它是真要留下的 —— 顺手存成一篇。
       否则用户写完没点保存，出完片回日记本发现「怎么没有这篇」。 */
    if(!S.saved.has(S.selKey)) saveDiaryNow();
    switchView('create');
  }

  document.getElementById('btnCreate').onclick = enterCreate;
  document.getElementById('createBack').onclick = () => switchView('home');
  btnMake.onclick = makeWork;
  /* 停止制作：有任务在跑时才露出来（refreshStopBtn 管显示） */
  if(btnStop) btnStop.onclick = stopMake;
  /* 生成分镜脚本：只在点了之后才调 LLM，重复点就是重新排一份 */
  document.getElementById('btnScript').onclick = () => ensureStoryboard(true);
  /* 风格摘要行 = 展开；标题右边的「收起」= 收回 */
  const styleBriefEl = document.getElementById('styleBrief');
  if(styleBriefEl) styleBriefEl.onclick = () => { setStyleFold(false); syncStyleFold(); };
  const styleFoldBtnEl = document.getElementById('styleFoldBtn');
  if(styleFoldBtnEl) styleFoldBtnEl.onclick = () => { setStyleFold(true); syncStyleFold(); };
  /* 全部展开 / 全部收起：12 段一屏扫完 vs 一次改好几段，两种用法都常见 */
  document.getElementById('btnFoldAll').onclick = () => {
    const allOpen = C.shots.length > 0 && C.shots.every((_, i) => expandedShots.has(i));
    if(allOpen) expandedShots.clear();
    else C.shots.forEach((_, i) => expandedShots.add(i));
    renderShots();
  };

  /* 分屏预览：加段落 / 撤销 */
  document.getElementById('addTextBlock').onclick = addTextBlock;
  document.getElementById('addPhotoBlock').onclick = () => {
    if(HOME.busy()) return;
    photoTargetTo('create');
    document.getElementById('photoInput').click();
  };
  /* 分屏加视频 / 加录音 / 说一段（2026-12-03 用户需求）：走首页同一套上传接口
     （/api/upload/video、/api/upload/audio），只是落点不同 —— 排在分屏末尾，
     由 avTarget='create' 分流（uploadHomeMedia 开头就消费掉，不会带偏下一次）。 */
  document.getElementById('addVideoBlock').onclick = () => {
    if(HOME.busy()) return;
    photoTargetTo('create');
    document.getElementById('homeVideoInput').click();
  };
  document.getElementById('addAudioBlock').onclick = () => {
    if(HOME.busy()) return;
    photoTargetTo('create');
    document.getElementById('homeAudioInput').click();
  };
  document.getElementById('addRecBlock').onclick = () => {
    if(HOME.busy()) return;
    photoTargetTo('create');
    openRecorder('create');
  };
  /* AI 日记区：加段落 / 加照片 / 加视频 / 加录音 / 说一段 —— 全跟分屏是同一套动作，
     只是落点那一栏换成了「日记与照片」（照片、视频按日记顺序，录音进素材区） */
  document.getElementById('dAddText').onclick = addTextBlock;
  document.getElementById('dAddPhoto').onclick = () => {
    if(HOME.busy()) return;
    photoTargetTo('create');
    document.getElementById('photoInput').click();
  };
  document.getElementById('dAddVideo').onclick = () => {
    if(HOME.busy()) return;
    photoTargetTo('create');
    document.getElementById('homeVideoInput').click();
  };
  document.getElementById('dAddAudio').onclick = () => {
    if(HOME.busy()) return;
    photoTargetTo('create');
    document.getElementById('homeAudioInput').click();
  };
  document.getElementById('dAddRec').onclick = () => {
    if(HOME.busy()) return;
    photoTargetTo('create');
    openRecorder('create');
  };
  document.getElementById('diaryToggle').onclick = () => setDiaryOpen(!diaryOpen);
  document.getElementById('undoBtn').onclick = doSlideUndo;
  document.addEventListener('keydown', e => {
    if(!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== 'z') return;
    if(document.getElementById('view-create').classList.contains('hidden')) return;
    /* 正在输入框里打字时把撤销让给浏览器自己的 */
    const t = e.target;
    if(t && (t.isContentEditable || /^(INPUT|TEXTAREA)$/.test(t.tagName))) return;
    if(!slideBoard.hasUndo()) return;
    e.preventDefault();
    doSlideUndo();
  });

  /* ============================================================
     真实 API 接入层（百炼：编剧 agent + 万相视频生成）
     ------------------------------------------------------------
     API_BASE / http / json / send / apiPost 已搬到 core/api.js：
     全站请求只走那一处（18 处 fetch 收敛成 5 个函数）。这里只留业务编排。
     ============================================================ */
  let REAL_MODE = false;

  /* 启动时探测后端：health 只说明"有 Key"，check 才验证 Key 真能用 */
  async function checkAPI(){
    const pill = document.getElementById('apiPill');
    if(!pill) return;
    pill.className = 'api-pill';
    pill.innerHTML = '<i></i>检测中…';
    let h = null;
    try{
      h = await http('/api/health', {cache: 'no-store'}).then(r => r.json());
    }catch(e){
      REAL_MODE = false;
      pill.className = 'api-pill off';
      pill.innerHTML = '<i></i>演示模式 · 后端未启动';
      pill.title = '运行 backend/server.py 后刷新页面（点这里可重试）';
      return;
    }
    if(!h.ok || !h.key_ready){
      REAL_MODE = false;
      pill.className = 'api-pill off';
      pill.innerHTML = '<i></i>未配置百炼 Key';
      pill.title = '点顶栏「设置」就能填 Key（也可直接改 backend/.env）· https://bailian.console.aliyun.com';
      return;
    }
    /* 真正验一次：分别探测「对话」和「视频」两路鉴权，避免假连接 */
    pill.innerHTML = '<i></i>正在验证 Key…';
    let c = null;
    try{
      c = await http('/api/check', {cache: 'no-store'}).then(r => r.json());
    }catch(e){ /* 探测本身异常就不阻塞，按可用处理 */ }
    const chatOK = !c || c.chat === 'ok';
    const videoOK = !c || c.video === 'auth-ok';
    if(chatOK && videoOK){
      REAL_MODE = true;
      pill.className = 'api-pill on';
      pill.innerHTML = '<i></i>已连接百炼 · 真实生成';
      pill.title = `编剧模型 ${h.llm_model} · 视频模型 ${h.t2v_model}`;
      /* 页面可能在后端启动之前就加载了：启动同步失败后 dataServerOK 永远是 false，
         生成接口不查它所以照样能用，但日记/作品永远不会推上服务端 —— 刷新即丢（V2-50）。
         用户点状态灯重试连接时，顺手把数据通道也恢复；启动那次不补（马上有正式同步）。 */
      if(!dataServerOK && bootSyncSettled) syncFromServer();
    }else{
      REAL_MODE = false;
      pill.className = 'api-pill off';
      pill.innerHTML = '<i></i>Key 无效或无视频权限';
      pill.title = [
        `对话：${c ? c.chat : '?'} · 视频：${c ? c.video : '?'}`,
        c && c.detail ? c.detail.slice(0, 260) : '',
        '多半是 .env 里的 DASHSCOPE_API_KEY 不是百炼 Key，或该 Key 没开通视频生成'
      ].filter(Boolean).join('\n');
    }
  }

  /* 把编剧 agent 的返回灌进分镜卡
     v1.4 起成片是一条视频：段落分两种 —— 漫画格（按风格+脚本生成）
     和实拍插页（日记里那张照片按它原来的位置插进来）。
     位置是后端按块序算好的，模型只负责写 desc/prompt/caption。 */
  function applyStoryboard(d){
    /* 换了一版分镜：上一版还在后台画定妆图的任务全部作废，
       否则旧的脸会贴到新排出来的人身上（见 create/cast.js 的 sheetEpoch）。 */
    castScene.invalidateSheets();
    C.boardWorld = d.world || '';
    /* 重排了分镜：旧的勾选跟着作废（段号已经对不上新的一份了） */
    C.pickSegs.clear();
    /* 人物表 / 场景表：编剧**按每一格的文字**判出来、再在片内归并的结果。
       aka 是「同一个人被写成的其他叫法」（妈妈 / 妈），显示出来用户才知道为什么并在一起。
       每格只存 id 引用，所以这里一换，分镜卡上的名字、出场 chips 全都跟着换。 */
    C.cast = Array.isArray(d.characters) ? d.characters.map(c => ({
      id: c.id || '', name: c.name || '', gender: c.gender || '',
      role: c.role || '', note: c.note || '', look: c.look || '', sheet: c.sheet || '',
      aka: Array.isArray(c.aka) ? c.aka.slice() : []
    })) : [];
    C.places = Array.isArray(d.scenes) ? d.scenes.map(s => ({
      id: s.id || '', name: s.name || '', desc: s.desc || '', anchor: s.anchor || '',
      aka: Array.isArray(s.aka) ? s.aka.slice() : []
    })) : [];
    if(d.analysis){
      const note = document.getElementById('aiNoteBody');
      note.innerHTML =
        `<b>智能体分析：</b>${escHtml(d.analysis)} 心情「${escHtml(S.moods[S.selKey] || '未标记')}」`
        + `→ 已选 <b>${escHtml(C.style)}</b> 风格分镜。`
        + (C.cast.length ? `认出 ${C.cast.length} 个人：${C.cast.map(c => escHtml(c.name)).join('、')}。` : '');
      note.dataset.src = 'analysis';      /* 真实分析优先，别被通用说明覆盖 */
    }
    if(Array.isArray(d.shots) && d.shots.length){
      C.shots = d.shots.map(s => ({
        id: s.id || '',
        kind: s.kind === 'video' ? 'video' : (s.kind === 'photo' ? 'photo' : 'comic'),
        src: s.src || '',
        photoName: s.photoName || '',
        world: s.world || d.world || '',
        no: s.no || '', name: s.name || '', time: s.time || '',
        dur: s.kind === 'video' ? (Number(s.dur) || 5) : (s.dur || 5),
        desc: s.desc || '', caption: s.caption || '',
        /* 分镜接口要是给了多条就用它；没给则留空，capLines() 会退回 caption 那一条 */
        captions: Array.isArray(s.captions) && s.captions.length
          ? s.captions.map(x => ({text: String((x && x.text !== undefined ? x.text : x) || '').trim(),
                                  manual: !!(x && x.manual)})).filter(x => x.text)
          : undefined,
        /* 视频段的实时字幕带时间；服务端排出来的新分镜没有它，就是空 */
        caps: Array.isArray(s.caps)
          ? s.caps.map(c => ({text: String((c && c.text) || '').trim(),
                              start: Number(c && c.start) || 0,
                              end: Number(c && c.end) || 0})).filter(c => c.text)
          : [],
        prompt: s.prompt || '', why: s.why || '',
        /* 视频段一进来就已经有「片」了：它就是用户自己拍的那段，出片时只拼接、不重画 */
        video: s.kind === 'video' ? (s.src || '') : '',
        /* 这一格谁出场、在哪 —— 只存 id。人名在 C.cast 里改一次，全片一起改 */
        cast: Array.isArray(s.cast) ? s.cast.slice() : [],
        scene: s.scene || ''
      }));
      renderShots();
    }
    if(d.why){
      const box = document.getElementById('whyBox');
      if(box) box.innerHTML = `<b>为什么是这几段</b>${escHtml(d.why)}`;
    }
  }

  /* 注：D-17 之后「提交万相任务 + 轮询 + 下载」全在服务端（jobq + server.py 的
     i2v_submit / wait_video）。前端只跟自己的队列接口打交道，不再直接碰万相任务，
     所以原来那两个函数（waitTask / submitAndWait）已删除 —— 留着会让人以为
     页面还握着生成进度。 */

  document.getElementById('apiPill').onclick = checkAPI;
  checkAPI();

  /* 顶栏「设置」：改百炼 Key 与模型名。面板在 features/settings.js，
     保存后后端热生效（不用重启），面板还会顺手验一次 Key。 */
  const btnSettings = document.getElementById('btnSettings');
  if (btnSettings) btnSettings.onclick = openSettingsPanel;

  /* 放在最后：此时所有 const/let 都已完成初始化，syncFromServer 里可以安全用 API_BASE。
     它会拉一次 /api/data；空库则把当前页面内容上迁；失败则保持纯本地。
     拉完再问一次队列：有还没跑完的任务就挂回来，别让人以为白等了一场。

     深链（#/work/... / #/entry/...）放在同步之后恢复：早于同步，本地缓存里
     可能还没有这条作品，会被误判成「已经不在了」并清掉地址。 */
  syncFromServer().then(() => { applyHash(); resumeQueue(); })
    .catch(() => { applyHash(); });

  /* 地址栏手改 / 浏览器后退前进，都按 hash 重新对齐页面 */
  window.addEventListener('hashchange', () => applyHash());

  /* ============================================================
     legacy 桥（2026-12-01 · 代码重整 S5）
     ------------------------------------------------------------
     新模块（js/core/*、后续 js/features/*）**不重复实现**老逻辑，
     而是从这里取门面。约定：

     · 只导出「一块功能搬走时必然要用到」的入口，不把内部小函数一股脑暴露；
     · 每搬走一块功能，就把这里的对应一项删掉；S7 删掉本文件时整块消失；
     · 一律 Object.freeze —— 新模块不许往桥上挂东西，否则职责又糊了。

     现在导出的三组对应 S6 的搬迁顺序：media → diary → book/detail/share → calendar。
     ============================================================ */
  window.__SGJ = Object.freeze({
    /* 日记块模型：读 / 编辑副本 / 落库 / 「算不算一篇」的唯一判定 */
    blocks: Object.freeze({
      read: (day) => readBlocks(day),
      edit: (day) => editBlocks(day),
      save: () => saveBlocks(),
      hasContent: (b) => blockHasContent(b),
      plainText: (day) => plainTextOf(day),
      dayHasContent: (day) => dayHasContent(day),
      hasEntry: (day) => hasEntry(day)
    }),
    /* 视图刷新：新模块改完数据只调刷新，不自己重画（避免两套渲染口径） */
    render: Object.freeze({
      calHead: () => renderCalHead(),
      days: () => renderDays(),
      recents: () => renderRecents()
    }),
    /* 落库推送：防抖 / 立刻推，二者共用同一份脏标记 */
    push: Object.freeze({
      diary: (day) => scheduleDiaryPush(day),
      diaryNow: (day) => pushDiaryNow(day),
      worksNow: () => pushWorksNow()
    }),
    /* 服务端同步 */
    server: Object.freeze({
      sync: () => syncFromServer(),
      apply: (d) => applyServerData(d)
    })
  });
