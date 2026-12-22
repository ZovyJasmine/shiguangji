/* core/util.js —— 纯函数与「今天」常量
   ------------------------------------------------------------
   这里只放**没有副作用、不碰 DOM、不发请求**的东西。凡是需要读写页面元素、
   或者要记住状态的，分别去 dom.js / store.js。

   为什么放 ES module 而不是继续堆在 legacy 里：
   老代码里这些函数必须写成 `function` 声明，因为 `const` 箭头函数会有暂时性死区
   （V2-01：初始化路径上用到就整站按钮失效）。模块的 import 绑定在模块执行前
   就已经就位，不存在这个陷阱 —— 这也是把这批函数搬出来的最大收益。

   依赖方向：util 不 import 任何本项目模块（最底层）。
   ------------------------------------------------------------ */

export function pad2(n) {
  return String(n).padStart(2, '0');
}

/* 日期 ←→ 'YYYY-MM-DD' 键。全部按**本地时区**算，不用 toISOString（那是 UTC，
   东八区会把今天算成昨天）。 */
export function dateKey(d) {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

export function isDateKey(k) {
  return /^\d{4}-\d{2}-\d{2}$/.test(String(k || ''));
}

export function keyToDate(k) {
  const p = String(k || '').split('-').map(Number);
  if (p.length !== 3 || p.some(n => !Number.isFinite(n))) return null;
  return new Date(p[0], p[1] - 1, p[2]);
}

export function dayStart(d) {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
}

/* m 从 0 开始（和 Date 一致） */
export function monthDays(y, m) {
  return new Date(y, m + 1, 0).getDate();
}

export function mdLabel(k) {
  const d = keyToDate(k);
  return d ? `${d.getMonth() + 1}月${d.getDate()}日` : '';
}

/* 跨年的日期带上年份：不加的话「11月5日」分不清是今年还是去年 */
export function mdLabelY(k) {
  const d = keyToDate(k);
  if (!d) return '';
  return (d.getFullYear() !== TODAY.getFullYear() ? d.getFullYear() + '年' : '')
    + `${d.getMonth() + 1}月${d.getDate()}日`;
}

/* 「今天」是页面启动那一刻的零点：整站的红点、进度、跨年判断都以它为准。
   与老代码一致 —— 不跟着系统时钟走，刷新页面才会变。 */
export const TODAY = dayStart(new Date());
export const TODAY_KEY = dateKey(TODAY);

/* HTML 转义。用来拼 innerHTML 的一切文本都必须过一遍。 */
export function escHtml(t) {
  return String(t || '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

/* 媒体地址：同源时原样返回；从预览面板/本地文件打开时回落到后端端口。
   注意**不走 api.js 的 API_BASE** —— 这段代码在 API_BASE 就绪之前就会被调用。 */
export function photoSrc(url) {
  if (/^https?:/.test(url)) return url;
  if (location.protocol === 'file:' || location.port !== '8000') return 'http://127.0.0.1:8000' + url;
  return url;
}

/* 心情 → 颜色（日历圆点、最近列表、心情徽章共用；只此一份） */
export const MOOD_COLORS = {
  '治愈': '#9ECB8B', '开心': '#F2A65E', '兴奋': '#F5C842', '平静': '#7FC4E0',
  '疲惫': '#D9D2C4', '难过': '#B4A7D6', '燃': '#FF7A59', '心累': '#B8A894',
  '生气': '#E85D4A', '烦躁': '#8B8FC7', '心动': '#F58FB1', '伤心': '#8FC3E8'
};

/* 星期的中文（日历标签、日记页头、改日期弹窗都用它；只此一份） */
export const WEEK_CN = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

/* 字数：去掉所有空白再数，中文一个字算一个 */
export function diaryWordCount(text) {
  return text.replace(/\s/g, '').length;
}

/* 防抖：最后一次调用后 ms 毫秒才真正执行；返回带 cancel() 的函数。 */
export function debounce(fn, ms) {
  let t = 0;
  const wrapped = (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
  wrapped.cancel = () => { clearTimeout(t); t = 0; };
  return wrapped;
}
