/* features/settings.js —— 顶栏「设置」面板：改百炼 Key 与模型名
   ------------------------------------------------------------
   以前换 Key 要去 backend/.env 改一行、再重启服务（还得先找到那个文件、别忘了
   它是 `.env` 不是 `.env.txt`）。现在点一下就能改，保存后**立即生效**，不用重启。

   三条约定，改之前先看：

   1. **Key 原文永远不回显**。后端只给掩码（sk-abc…wxyz），输入框留空 = 不改这一项。
      这不是洁癖：这个页面在同一 Wi-Fi 下谁都能打开，回显一次就是泄露一次。

   2. 「保存成功」≠「这把 Key 能用」。所以保存完顺手打一次 /api/check，把
      「对话 / 视频」两路鉴权的真实结果直接写回面板 —— 这是本项目踩得最多的坑
      （/api/health 只说明 Key 非空）。

   3. 改完要让右上角那盏灯跟着变。它由 legacy 的 checkAPI 画，这里不去抢那份逻辑，
      直接调 `apiPill.onclick()` 让它自己重跑一遍 —— 不新增全局状态、不动 legacy。

   模型项的中文名与说明由后端给（/api/settings 的 fields），这里不写死第二份。
   ------------------------------------------------------------ */

import { json } from '../core/api.js';

let CFG = null;          // 最近一次读到的配置（面板打开时拉一次）

function esc(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function stateHtml(d) {
  const k = d.key || {};
  if (!k.ready) {
    return '状态：<b>还没有配置 Key</b> —— 填上才能真正出片（纯幻灯片成片不需要 Key）';
  }
  return `状态：<b>已配置</b> <code>${esc(k.masked)}</code>`
    + ` <span class="st-src">来源：${esc(k.source || '.env')}</span>`;
}

function fieldsHtml(d) {
  return (d.fields || []).map(f => `
    <div class="st-field">
      <label>${esc(f.label)}<em>${esc(f.hint || '')}</em></label>
      <input type="text" spellcheck="false" data-m="${esc(f.key)}"
             value="${esc((d.models || {})[f.key] || '')}" placeholder="${esc(f.key)}">
    </div>`).join('');
}

function panelHtml(d) {
  return `<div class="en-dialog settings-dialog" role="dialog" aria-label="设置">
      <h4>设置 · 百炼 Key 与模型</h4>
      <p class="st-state" id="stState">${stateHtml(d)}</p>
      <div class="st-body">
        <div class="st-field">
          <label>API Key<em>留空 = 不改动</em></label>
          <div class="st-key-row">
            <input type="password" id="stKey" spellcheck="false" autocomplete="off"
                   placeholder="${esc(d.key && d.key.ready ? d.key.masked + '（已配置，留空不改）' : 'sk-... 粘贴百炼 Key')}">
            <button class="st-eye" type="button" id="stEye" title="显示/隐藏">👁</button>
          </div>
        </div>
        <p class="st-sec">模型（按这把 Key 开通的权限填，填错会在出片时报 403/404）</p>
        ${fieldsHtml(d)}
      </div>
      <p class="en-msg" id="stMsg"></p>
      <div class="en-acts">
        <button class="ghost" type="button" data-act="cancel">关闭</button>
        <button class="ok" type="button" data-act="save">保存并测试</button>
      </div>
      <p class="st-tip">Key 只写在这台电脑的 <code>backend/.env</code>，不会上传到任何地方。
        Key 在 <a href="https://bailian.console.aliyun.com" target="_blank" rel="noopener">百炼控制台</a> 获取。</p>
    </div>`;
}

function setMsg(mask, text, kind) {
  const el = mask.querySelector('#stMsg');
  if (!el) return;
  el.textContent = text || '';
  el.className = 'en-msg' + (kind ? ' ' + kind : '');
}

/* 保存：先写盘，再验一次 Key，把两路结果写回面板 */
async function doSave(mask) {
  const btn = mask.querySelector('[data-act="save"]');
  const key = (mask.querySelector('#stKey').value || '').trim();
  const models = {};
  (CFG.fields || []).forEach(f => {
    const el = mask.querySelector(`[data-m="${f.key}"]`);
    if (el) models[f.key] = el.value.trim();
  });

  btn.disabled = true;
  const label = btn.textContent;
  btn.textContent = '保存中…';
  setMsg(mask, '正在写 backend/.env …');

  try {
    const d = await json('/api/settings', { method: 'POST', body: { api_key: key, models } });
    CFG = d;
    /* 重画状态行与 Key 输入框：新掩码、占位提示；原文一律清掉 */
    const st = mask.querySelector('#stState');
    if (st) st.innerHTML = stateHtml(d);
    const ki = mask.querySelector('#stKey');
    if (ki) {
      ki.value = '';
      ki.placeholder = d.key && d.key.ready ? d.key.masked + '（已配置，留空不改）' : 'sk-... 粘贴百炼 Key';
      ki.type = 'password';
    }
    setMsg(mask, d.changed ? '已保存，正在验证这把 Key …' : '没有改动，正在验证当前 Key …');
  } catch (e) {
    setMsg(mask, '保存失败：' + String(e.message || e).slice(0, 90), 'bad');
    btn.disabled = false;
    btn.textContent = label;
    return;
  }

  /* 「保存成功」不等于「能用」：分别探对话与视频两路 */
  let c = null;
  try { c = await json('/api/check', { cache: 'no-store' }); } catch (e) { /* 探测挂了就只报保存成功 */ }
  if (!mask.isConnected) return;      // 期间被关掉了，别再往空气里写

  if (!c) {
    setMsg(mask, '已保存。验证没跑通（后端没响应），稍后点右上角状态灯重试。', '');
  } else {
    const chatOK = c.chat === 'ok';
    const videoOK = c.video === 'auth-ok';
    const chatTxt = chatOK ? '对话 ✓' : '对话 ✗（' + (c.chat || '失败') + '）';
    const videoTxt = videoOK ? '视频 ✓' : '视频 ✗（' + (c.video || '失败') + '）';
    const line = (chatOK && videoOK)
      ? `已保存并生效：${chatTxt}　${videoTxt}`
      : `已保存，但鉴权有问题：${chatTxt}　${videoTxt}`;
    setMsg(mask, line + (c.detail ? ' · ' + String(c.detail).slice(0, 80) : ''), (chatOK && videoOK) ? 'ok' : 'bad');
  }

  btn.disabled = false;
  btn.textContent = label;
  /* 让右上角那盏灯自己重跑一遍（checkAPI 挂在它的 onclick 上） */
  const pill = document.getElementById('apiPill');
  if (pill && typeof pill.onclick === 'function') { try { pill.onclick(); } catch (e) { /* 灯坏了不影响设置 */ } }
}

export function openSettingsPanel() {
  if (document.getElementById('settingsMask')) return;

  const mask = document.createElement('div');
  mask.className = 'en-mask';
  mask.id = 'settingsMask';
  mask.innerHTML = '<div class="en-dialog settings-dialog"><h4>设置 · 读取中…</h4></div>';

  mask.addEventListener('click', async e => {
    const act = e.target.dataset ? e.target.dataset.act : '';
    if (e.target === mask || act === 'cancel') { mask.remove(); return; }
    if (e.target.id === 'stEye') {
      const ki = mask.querySelector('#stKey');
      if (ki) ki.type = ki.type === 'password' ? 'text' : 'password';
      return;
    }
    if (act === 'save') await doSave(mask);
  });

  document.body.appendChild(mask);

  json('/api/settings', { cache: 'no-store' }).then(d => {
    CFG = d;
    mask.innerHTML = panelHtml(d);
  }).catch(e => {
    const msg = String(e.message || e);
    mask.innerHTML = `<div class="en-dialog settings-dialog">
        <h4>打不开设置</h4>
        <p>${esc(msg)}</p>
        <div class="en-acts"><button class="ghost" type="button" data-act="cancel">关闭</button></div>
      </div>`;
  });
}
