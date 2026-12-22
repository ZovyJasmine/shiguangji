/* create/bgm.js —— 配乐那一行（选曲 + 试听 15 秒）
   ------------------------------------------------------------
   曲库 4 首全自作曲（backend/make_bgm.py 合成，无版权）；'none' = 不要。
   幻灯片 / 动起来两个模式都用这一份选择；新作品默认「温柔」，
   「再改一版」沿用那条作品上次的选择（作品的 _bgm）。

   试听状态（<audio> 单例与定时器）只在这一行里活着，所以放在本模块闭包里 ——
   它不需要跨模块读。选择本身在 C.bgm（create/state.js），因为出片载荷要用。
   ------------------------------------------------------------ */

import { C } from './state.js';

const CHOICES = [
  { key: 'none',   label: '无' },
  { key: 'soft',   label: '温柔' },
  { key: 'bright', label: '轻快' },
  { key: 'calm',   label: '安静' },
  { key: 'memory', label: '怀旧' }
];

let audio = null;        /* 试听用的 <audio> 单例，切曲先停上一段 */
let stopTimer = 0;

/** 老作品的 _bgm 是 bool（true=配乐）或没有：归一成曲名 key。 */
export function bgmNorm(v) {
  if (v === true) return 'soft';
  if (v === false || v == null) return 'none';
  const k = String(v).toLowerCase();
  return CHOICES.some(c => c.key === k) ? k : 'none';
}

export function stopBgmPreview() {
  if (stopTimer) { clearTimeout(stopTimer); stopTimer = 0; }
  if (audio) {
    try { audio.pause(); audio.currentTime = 0; } catch (e) { /* 已经没了 */ }
    audio = null;
  }
}

export function renderBgmRow() {
  const row = document.getElementById('bgmRow');
  if (!row) return;
  row.innerHTML = `<span class="bgm-label">配乐</span>`
    + CHOICES.map(c =>
      `<button type="button" class="bgm-chip${c.key === C.bgm ? ' on' : ''}" data-bgm="${c.key}"`
      + ` title="${c.key === 'none' ? '成片不带声音' : '点一下选它并试听 15 秒'}">${c.label}</button>`)
      .join('')
    + `<span class="bgm-tip">点一下试听 15 秒 · 再点一次选中</span>`;
  row.querySelectorAll('.bgm-chip').forEach(btn => {
    btn.onclick = () => {
      C.bgm = btn.dataset.bgm;
      renderBgmRow();
      /* 试听：任何一首（含「无」）点了都先停掉上一段 */
      stopBgmPreview();
      if (C.bgm === 'none') return;
      audio = new Audio('/assets/bgm_' + C.bgm + '.m4a');
      audio.play().catch(() => {});
      stopTimer = setTimeout(stopBgmPreview, 15000);
    };
  });
}
