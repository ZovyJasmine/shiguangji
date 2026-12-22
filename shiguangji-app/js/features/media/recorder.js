/* features/media/recorder.js —— 「🎙 说一段」
   ------------------------------------------------------------
   面板 UI、拿麦克风、录、停、把 blob 交给上层的流程都在这里；
   **录完之后干什么**由调用方决定（首页插到光标处、详情页推进当天日记），
   因为那件事牵扯两个不同视图的编辑器，不属于媒体模块。

   为什么要做成工厂函数：录音状态（面板 / 流 / 数据块 / 起始时间 / 目标）
   得有人存着，而这个模块没有全局状态。开一次工，留一份状态。

   依赖方向：features → core（dom/util），不 import legacy。
   ------------------------------------------------------------ */

/* 一次录音会话的面板 + 媒体流 + 数据块 */
export function createRecorder(deps) {
  const toast = deps.toast || (() => {});
  const nameFor = deps.nameFor || (() => '口述');
  const onHome = deps.onHome;          /* async (file, name) => void */
  const onEntry = deps.onEntry;        /* async (file, name) => void */
  const onCreate = deps.onCreate;      /* 幻灯片创作页：录完推进当天的分屏末尾 */
  const onInsecure = deps.onInsecure || (() => {});

  let panel = null, media = null, chunks = [], startAt = 0, target = 'entry';

  function open(t) {
    target = t || 'entry';
    /* getUserMedia 只在「安全上下文」开放：localhost/https 有，HTTP+IP 没有。
       通过局域网 IP（如 172.24.x.x:8000）打开时按钮看起来「点了没反应」——
       必须在这就说清楚为什么、怎么办；现在多一条 https 通道，把地址直接给成能点的。 */
    if (!window.isSecureContext || !navigator.mediaDevices) {
      onInsecure();
      return;
    }
    panel = document.createElement('div');
    panel.className = 'en-mask';
    panel.id = 'recMask';
    panel.innerHTML = `<div class="en-dialog rec-dialog">
      <h4>说一段</h4>
      <p>说你想记的话，说完点「说完」—— 录音上传后会自动识别，把你说的话直接写进日记。</p>
      <div class="rec-state" id="recState">还没开始</div>
      <div class="en-acts">
        <button class="ghost" type="button" data-act="cancel">取消</button>
        <button class="ok" type="button" data-act="start">开始录</button>
        <button class="ok hidden" type="button" data-act="stop">说完</button>
      </div>
    </div>`;
    panel.addEventListener('click', e => {
      const act = e.target.dataset ? e.target.dataset.act : '';
      if (e.target === panel || act === 'cancel') { stop(false); panel.remove(); panel = null; }
      if (act === 'start') start();
      if (act === 'stop') stop(true);
    });
    document.body.appendChild(panel);
  }

  async function start() {
    const st = panel && panel.querySelector('#recState');
    try {
      media = await navigator.mediaDevices.getUserMedia({ audio: true });
      chunks = [];
      const mime = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4']
        .find(m => MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(m)) || '';
      const mr = new MediaRecorder(media, mime ? { mimeType: mime } : undefined);
      mr.ondataavailable = e => { if (e.data && e.data.size) chunks.push(e.data); };
      mr.onstop = () => finish();
      mr.start();
      startAt = Date.now();
      panel._mr = mr;
      if (st) st.textContent = '正在录… 再点「说完」结束';
      panel.querySelector('[data-act=start]').classList.add('hidden');
      panel.querySelector('[data-act=stop]').classList.remove('hidden');
    } catch (e) {
      /* 拒绝授权是最常见的一种，要说清楚去哪儿放开权限，别只报一个错码 */
      const denied = e && (e.name === 'NotAllowedError' || e.name === 'PermissionDeniedError');
      toast(denied
        ? '麦克风权限被拒绝了 —— 点地址栏左边的图标，把麦克风改成「允许」再试一次'
        : '拿不到麦克风：' + String(e.message || e).slice(0, 60));
      stop(false); if (panel) { panel.remove(); panel = null; }
    }
  }

  function stop(keep) {
    if (panel && panel._mr && panel._mr.state === 'recording') {
      panel._keep = keep;
      panel._mr.stop();
    } else if (!keep) {
      if (media) { media.getTracks().forEach(t => t.stop()); media = null; }
    }
  }

  async function finish() {
    if (media) { media.getTracks().forEach(t => t.stop()); media = null; }
    const keep = panel && panel._keep;
    const t = target;
    if (panel) { panel.remove(); panel = null; }
    if (!keep || !chunks.length) return;
    const blob = new Blob(chunks, { type: chunks[0].type || 'audio/webm' });
    const sec = Math.round((Date.now() - startAt) / 1000);
    const file = new File([blob], 'rec.webm', { type: blob.type });
    toast('录音上传中…');
    /* 首页口述：chip 插到正文光标处（和加照片同一套机制），插好立刻自动转文字
       详情页口述：块落在正在编辑的那篇，上传完同样自动识别
       幻灯片创作页口述：录音推进当天的分屏末尾，自动转出的字变成文字屏 */
    if (t === 'home') await onHome(file, nameFor('home', sec));
    else if (t === 'create' && onCreate) await onCreate(file, nameFor('create', sec));
    else await onEntry(file, nameFor('entry', sec));
  }

  return { open };
}
