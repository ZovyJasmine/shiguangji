/* features/share.js —— 「分享给朋友」面板
   ------------------------------------------------------------
   地址由后端实时给（前端可能开在 127.0.0.1 上，自己拼出来的地址对别人没用）；
   口令是后端真认的 4 位码（数字+大写字母），朋友输进去就能进，不是装饰文字。
   换口令只会让旧码失效，不会把主人踢下线（后端 `/api/share` 里做的）。

   这块从 legacy 整体搬来，交互、文案、DOM 结构一字未改 —— 它只依赖 core
   （api / dom / util），不碰首页编辑器，所以是 S6 里最干净的一刀。
   ------------------------------------------------------------ */

import { http } from '../core/api.js';
import { copyPlain, noteGlobal } from '../core/dom.js';
import { escHtml } from '../core/util.js';

/* rotate=true 换一个新口令（旧码立刻失效） */
export async function fetchShare(rotate) {
  const r = await http('/api/share', {
    method: 'POST',
    body: { rotate: !!rotate }
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || ('HTTP ' + r.status));
  return data;
}

/* 把接口结果画进面板。面板可能已经被关掉了（异步回来的晚），此时什么都不做。 */
function paintShare(data) {
  const pre = document.getElementById('shareText');
  if (!pre) return;
  pre.textContent = data.text || '';
  const others = document.getElementById('shareOthers');
  if (others) {
    const list = data.others || [];
    if (list.length) {
      others.innerHTML = '连不上就试另一条：'
        + list.map(u => `<a href="${escHtml(u)}" target="_blank">${escHtml(u)}</a>`).join('、');
      others.classList.remove('hidden');
    } else {
      others.classList.add('hidden');
    }
  }
  const regen = document.getElementById('shareRegen');
  if (regen) regen.classList.toggle('hidden', !data.code);
}

export function openSharePanel() {
  const mask = document.createElement('div');
  mask.className = 'en-mask';
  mask.id = 'shareMask';
  mask.innerHTML = `<div class="en-dialog share-dialog">
      <h4>分享给朋友</h4>
      <p>同一 Wi-Fi 下打开下面这段就行；口令输一次记 30 天。</p>
      <pre class="share-text" id="shareText">正在取这台电脑的地址…</pre>
      <p class="share-others hidden" id="shareOthers"></p>
      <div class="en-acts">
        <button class="ghost" type="button" data-act="cancel">关闭</button>
        <button class="ok" type="button" data-act="copy">复制</button>
      </div>
      <button class="share-regen hidden" id="shareRegen" type="button" data-act="regen">换个新口令（旧口令随之失效）</button>
    </div>`;
  const onClick = async e => {
    const act = e.target.dataset ? e.target.dataset.act : '';
    if (e.target === mask || act === 'cancel') { mask.remove(); return; }
    if (act === 'copy') {
      const pre = document.getElementById('shareText');
      if (!pre) return;
      const done = await copyPlain(pre.textContent);
      const btn = e.target;
      btn.textContent = done ? '已复制' : '请长按选中';
      setTimeout(() => { if (btn.isConnected) btn.textContent = '复制'; }, 1600);
      if (!done) noteGlobal('这个浏览器不让自动复制，长按上面的文字手动复制也一样');
      return;
    }
    if (act === 'regen') {
      try {
        paintShare(await fetchShare(true));
        noteGlobal('换了新口令 · 旧口令已失效');
      } catch (err) {
        noteGlobal(String(err.message || err).slice(0, 40));
      }
    }
  };
  mask.addEventListener('click', onClick);
  document.body.appendChild(mask);
  fetchShare(false).then(paintShare).catch(err => {
    const pre = document.getElementById('shareText');
    if (pre) pre.textContent = '取地址失败：' + String(err.message || err).slice(0, 60);
  });
}
