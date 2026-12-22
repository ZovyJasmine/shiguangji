/* core/dom.js —— 页面交互元件
   ------------------------------------------------------------
   只放「跟页面元素打交道」的通用东西：取元素、吐司、确认框、复制、事件委托。
   不含任何业务判断（业务在 features/*），也不记状态（状态在 store.js）。

   依赖方向：dom → util（转义）。反向不许。
   ------------------------------------------------------------ */

import { escHtml } from './util.js';

/** 按 id 取元素；不存在返回 null（老代码是 document.getElementById，行为一致） */
export const $ = (id) => document.getElementById(id);

/** 按选择器取全部，返回真数组（不是 NodeList，能用 forEach/map 到底） */
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

/** 事件委托：在 root 上监听一次，命中 sel 的祖先才回调。列表类 UI 都用它，
 *  避免「每次重画都重新绑一遍」导致重复触发。 */
export function onClick(root, sel, fn) {
  root.addEventListener('click', (e) => {
    const hit = e.target.closest ? e.target.closest(sel) : null;
    if (hit && root.contains(hit)) fn(e, hit);
  });
}

/* 通用确认框：只给「删了就没有了」的操作用；
   能撤销的一律给撤销按钮而不是确认框（分屏删段落就是这么做的）。 */
export function askConfirm(o) {
  const mask = document.createElement('div');
  mask.className = 'en-mask';
  mask.id = 'enAskMask';
  mask.innerHTML = `<div class="en-dialog">
      <h4>${escHtml(o.title || '确定吗？')}</h4>
      <p>${escHtml(o.text || '')}</p>
      <div class="en-acts">
        <button class="ghost" type="button" data-act="cancel">${escHtml(o.cancel || '再想想')}</button>
        <button class="${o.danger ? 'danger' : 'ok'}" type="button" data-act="ok">${escHtml(o.ok || '确定')}</button>
      </div>
    </div>`;
  mask.addEventListener('click', e => {
    const act = e.target.dataset ? e.target.dataset.act : '';
    if (e.target === mask || act === 'cancel') { mask.remove(); return; }
    if (act === 'ok') { mask.remove(); if (o.onOk) o.onOk(); }
  });
  document.body.appendChild(mask);
}

/* 一句轻提示：删了、搬了总得有个回音，否则不知道自己到底点成没点成。
   单例元素 + 2.2 秒后淡出，连点只替换文字、不叠加。 */
export function noteGlobal(msg) {
  let el = document.getElementById('toastNote');
  if (!el) {
    el = document.createElement('div');
    el.id = 'toastNote';
    el.style.cssText = 'position:fixed;left:50%;bottom:26px;transform:translateX(-50%);'
      + 'z-index:90;background:#2D2A26;color:#FFFDF8;font-size:13px;line-height:1.5;'
      + 'font-family:inherit;padding:10px 20px;border-radius:14px;'
      + 'box-shadow:3px 3px 0 rgba(45,42,38,.22);opacity:0;pointer-events:none;'
      + 'transition:opacity .18s,transform .18s;';
    document.body.appendChild(el);
  }
  el.textContent = msg;
  el.style.opacity = '1';
  el.style.transform = 'translateX(-50%) translateY(-6px)';
  clearTimeout(noteGlobal._t);
  noteGlobal._t = setTimeout(() => {
    el.style.opacity = '0';
    el.style.transform = 'translateX(-50%)';
  }, 2200);
}

/* 复制到剪贴板。为什么两条路：
   http + 局域网 IP 下 navigator.clipboard 根本不存在（剪贴板 API 也要安全上下文），
   只能退回 textarea + execCommand —— 同样必须在点击手势里调才生效（V2-92）。 */
export async function copyPlain(t) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(t);
      return true;
    }
  } catch (e) { /* 落到下面 */ }
  try {
    const ta = document.createElement('textarea');
    ta.value = t;
    ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0;';
    ta.setAttribute('readonly', '');
    document.body.appendChild(ta);
    ta.focus(); ta.select();
    ta.setSelectionRange(0, t.length);
    const ok = document.execCommand('copy');
    ta.remove();
    return ok;
  } catch (e) { return false; }
}
