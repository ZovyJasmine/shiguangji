/* core/store.js —— 全站唯一的状态容器
   ------------------------------------------------------------
   以前「现在在看哪个页面、选的是哪天、镜头切到第几镜」这类状态是散在 legacy 顶层的
   二十几个 `let`：谁都能改、改完谁都不知道，也没法在改动时通知界面重画
   （V2-88「先重画后序列化」就是这类顺序坑）。

   这里只放**跨模块共享、且要长期存在**的状态。下面这些不进来：
     · 一次请求内的局部变量、循环下标、定时器句柄 —— 留在原处；
     · 能从别的状态推出来的（比如「有没有任务在跑」看 activeJob）—— 不存副本。

   用法两选一：
     store.S.view = 'home'            直接读写（大多数场合够用，最省事）
     store.set('view', 'home')        改完要通知别人时用
     store.subscribe('view', fn)      订阅（新模块画的局部界面用它自更新）
   ------------------------------------------------------------ */

import { TODAY } from './util.js';

export const S = {
  /* 导航层次：「首页」这条导航有真首页和创作页两层，转一圈回来要落回原来的层 */
  view: 'home',        // home | create | works | work | diary | entry | queue
  homeTab: 'home',     // home | create
  worksTab: 'list',    // list | work
  diaryTab: 'list',    // list | entry
  workId: '',          // 正在看哪条作品
  seg: 0,              // 多镜作品正在看第几镜

  /* 日历：正在看的月份 + 选中的那天。
     换天只有一个入口（calendar.selectKey），所以这两个值不会互相打架。 */
  calYM: { y: TODAY.getFullYear(), m: TODAY.getMonth() },
  selKey: '',          // 'YYYY-MM-DD'；启动时由 legacy 填成今天

  /* 日记详情页正在看哪一篇：口述录音、上传落地、地址栏深链都要读它，
     所以不能藏在 features/detail.js 的闭包里。 */
  entryKey: '',

  /* 日记数据（运行时唯一状态，服务端只是它的副本）。
     'YYYY-MM-DD' → …
       blocks   这天有序的块序列（文字与照片/音视频混排）
       diaries  纯文本视图（由 blocks 推导，老数据兼容用）
       photos   兼容更老的存档：日期 → 照片地址数组
       moods    每天的心情标签
     saved      已保存的日期集合 —— 在里面的才算「一篇日记」，草稿不算（D-13） */
  blocks: {},
  diaries: {},
  photos: {},
  moods: {},
  saved: new Set()
};

const subs = new Map();   // key → Set<fn>

export function get(key) {
  return S[key];
}

/* 改状态并通知订阅者。值没变则什么都不做（避免无谓重画）。 */
export function set(key, value) {
  const old = S[key];
  if (old === value) return value;
  S[key] = value;
  const box = subs.get(key);
  if (box) {
    Array.from(box).forEach(fn => {
      try { fn(value, old); } catch (e) { console.error('[store] 订阅者出错', key, e); }
    });
  }
  return value;
}

/* 订阅某个 key，返回取消订阅的函数。 */
export function subscribe(key, fn) {
  if (!subs.has(key)) subs.set(key, new Set());
  subs.get(key).add(fn);
  return () => { const b = subs.get(key); if (b) b.delete(fn); };
}
