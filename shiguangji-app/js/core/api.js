/* core/api.js —— 所有 HTTP 请求的唯一出口
   ------------------------------------------------------------
   以前 18 处 fetch 散在全文件里：每一处自己拼 API_BASE、自己设 Content-Type、
   自己判 r.ok、自己拼「HTTP 503」这种没人看懂的错误。改一个请求头要翻 18 个地方。

   这里只做**传输层**，不做业务语义（「保存日记」该发什么，仍是调用方的事）：
     http()     发请求，拿回原始 Response —— 需要看状态码/自己解析时用
     json()     发请求 + 解析 JSON；非 2xx 抛后端给的 detail（没有就说 HTTP xxx）
     send()     只要「成没成」的写操作，非 2xx 抛
     apiPost()  老代码里的老名字，等价于 json(path, {method:'POST', body})

   三条约定，改之前先看：
   1. body 传普通对象时自动 JSON.stringify + 设 Content-Type；传 FormData 时**不设**
      Content-Type（浏览器要自己写 boundary，手写会让上传直接坏掉）。
   2. 不设 credentials —— 同源请求默认就带 cookie，行为与老代码一致；
      跨端口（从预览面板打开）本来也带不上，硬设反而会引出 CORS 预检。
   3. 不做 401 跳口令门、不做超时重试：现在还没有这些行为，加了就是改行为（红线）。
      等需要时在这里加一处，全站自动生效 —— 这正是集中的意义。
   ------------------------------------------------------------ */

/* 后端地址：file: 打开或不是 8000 端口（从预览面板/mock 打开）时，回落到本机后端。
   注意 util.photoSrc 有一份等价的判断，但那个在 API_BASE 之前就会被调用，不能共用。 */
export const API_BASE = (() => {
  if (location.protocol === 'file:') return 'http://127.0.0.1:8000';
  if (location.port === '8000') return '';          // 由后端托管，同源
  return 'http://127.0.0.1:8000';
})();

/** 唯一发请求的地方。opt: {method, body, headers, cache, credentials} */
export function http(path, opt = {}) {
  const init = { method: opt.method || 'GET' };
  if (opt.cache) init.cache = opt.cache;
  if (opt.credentials) init.credentials = opt.credentials;
  if (opt.headers) init.headers = Object.assign({}, opt.headers);
  if (opt.body !== undefined && opt.body !== null) {
    if (typeof FormData !== 'undefined' && opt.body instanceof FormData) {
      init.body = opt.body;                          // 不设 Content-Type，交给浏览器
    } else {
      init.headers = Object.assign({ 'Content-Type': 'application/json' }, init.headers);
      init.body = JSON.stringify(opt.body);
    }
  }
  return fetch(API_BASE + path, init);
}

/* 从响应里挖一句能给人看的话：后端统一用 {detail} 或 {error} */
async function failText(r) {
  let data = null;
  try { data = await r.json(); } catch (e) { /* 非 JSON（比如口令门的 HTML） */ }
  return (data && (data.detail || data.error)) || ('HTTP ' + r.status);
}

/** 发请求 + 解析 JSON。非 2xx 抛出后端给的 detail。 */
export async function json(path, opt) {
  const r = await http(path, opt);
  if (!r.ok) throw new Error(await failText(r));
  try { return await r.json(); } catch (e) { return null; }
}

/** 写操作只要结果：非 2xx 抛出。返回 Response 供少数需要再读一眼的调用方用。 */
export async function send(path, opt) {
  const r = await http(path, opt);
  if (!r.ok) throw new Error(await failText(r));
  return r;
}

/** 老名字：POST 一段 JSON 并解析。 */
export const apiPost = (path, body) => json(path, { method: 'POST', body });
