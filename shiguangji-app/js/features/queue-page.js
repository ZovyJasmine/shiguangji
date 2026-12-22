/* features/queue-page.js —— 制作队列页
   ------------------------------------------------------------
   用户要的是「一眼看清所有在做的片子，能停、能重试、能删记录」。
   这里只做这三件事，不碰创作页原有的「停止制作」、右下角胶囊和作品页。

   数据全部走已有的 /api/queue/*：
     GET    /api/queue/jobs?limit=20   列表（payload/shots 都在里面）
     DELETE /api/queue/job/{id}        停止（取消）
     POST   /api/queue/job/{id}/retry  重新排队（只补没出来的段）
     DELETE /api/queue/job/{id}/record 删除已结束任务的记录（新加）
   ------------------------------------------------------------ */

import { http } from '../core/api.js';
import { escHtml, mdLabelY, photoSrc } from '../core/util.js';
import { S } from '../core/store.js';
import { askConfirm, noteGlobal } from '../core/dom.js';

const STATUS = {
  queued:   { text: '排队中', cls: 'queued' },
  running:  { text: '正在制作', cls: 'run' },
  done:     { text: '已完成', cls: 'done' },
  failed:   { text: '没做出来', cls: 'failed' },
  canceled: { text: '已停止', cls: 'canceled' }
};

const KIND = {
  film: '整条成片', reseg: '重出片段', stitch: '重新拼接',
  slide: '本地合成'          /* 幻灯片：纯 ffmpeg，不调模型 */
};

/* 成片方式：用户要一眼分清「这条是幻灯片还是动起来」。
   两种片子在同一条队列里，混着看必须标清楚，否则「0 元」和「约 2 元」分不清。 */
const TYPE = {
  slide: { text: '幻灯片', cls: 'slide' },
  film: { text: '动起来', cls: 'ai' },
  reseg: { text: '动起来', cls: 'ai' },
  stitch: { text: '动起来', cls: 'ai' }
};

function jobType(j) {
  return TYPE[j && j.kind] || { text: '出片', cls: 'ai' };
}

function unitOf(j) {
  return j && j.kind === 'slide' ? '屏' : '段';
}

function isLive(j) {
  return j && (j.status === 'queued' || j.status === 'running');
}

function elapsed(j) {
  const t = Date.parse(String((j && j.created_at) || '').replace(' ', 'T'));
  if (!t) return '';
  const sec = Math.max(0, Math.round((Date.now() - t) / 1000));
  if (sec < 5) return '刚开始';
  const m = Math.floor(sec / 60);
  return m ? `${m} 分 ${String(sec % 60).padStart(2, '0')} 秒` : `${sec} 秒`;
}

function jobDate(j) {
  const d = j && j.payload && j.payload.date;
  return d ? mdLabelY(d) : '没记日期';
}

function jobKind(j) {
  const base = KIND[j.kind] || '出片';
  const p = j.payload || {};
  if (j.kind === 'reseg') {
    const n = Array.isArray(p.indexes) ? p.indexes.length : 0;
    return n > 1 ? `重出 ${n} 段` : base;
  }
  return base;
}

function jobStyle(j) {
  /* 幻灯片没有风格这回事：老载荷里可能还留着 QueueIn 的默认值，别把它当风格显示 */
  if (j && j.kind === 'slide') return '';
  const p = j.payload || {};
  return p.style ? String(p.style) : '';
}

function progressOf(j) {
  const total = Number(j.total) || (Array.isArray(j.shots) ? j.shots.length : 0) || 0;
  const done = Math.min(Number(j.progress) || 0, total || Number(j.progress) || 0);
  if (total) return { total, done, pct: Math.max(0, Math.min(100, Math.round(done / total * 100))) };
  if (j.status === 'done') return { total: 0, done: 0, pct: 100 };
  if (j.status === 'running') return { total: 0, done: 0, pct: 35 };
  return { total: 0, done: 0, pct: 0 };
}

function segsHtml(j) {
  const shots = Array.isArray(j.shots) ? j.shots : [];
  if (!shots.length) return '';
  const cells = shots.map((s, i) => {
    const st = String(s.state || '');
    const label = st === 'ok' ? '好了'
      : st === 'run' ? '在做'
      : st === 'retry' ? '重试'
      : st === 'fail' ? '失败'
      : (j.status === 'queued' ? '排队' : '');
    const no = String(s.no || String(i + 1).padStart(2, '0'));
    const inner = s.video
      ? `<video src="${escHtml(photoSrc(s.video))}#t=0.2" muted playsinline preload="metadata"></video>`
      : `<span class="queue-seg-no">${escHtml(no)}</span>`;
    return `<div class="queue-seg ${escHtml(st)}" title="${escHtml(s.stateText || s.desc || no)}">`
      + inner + `<span class="queue-seg-state">${escHtml(label)}</span></div>`;
  });
  return `<div class="queue-segs">${cells.join('')}</div>`;
}

function headHtml(j, st) {
  const t = jobType(j);
  const style = jobStyle(j);
  return `<div class="queue-card-head">
      <span class="queue-type ${t.cls}">${t.text}</span>
      <span class="queue-kind">${escHtml(jobKind(j))}</span>
      <span class="queue-date">${escHtml(jobDate(j))}</span>
      ${style ? `<span class="queue-style">${escHtml(style)}</span>` : ''}
      <span class="queue-status ${st.cls}">${st.text}</span>
    </div>`;
}

function activeCard(j) {
  const st = STATUS[j.status] || STATUS.queued;
  const { total, done, pct } = progressOf(j);
  const unit = unitOf(j);
  const meta = [];
  if (total) meta.push(`<span><b>${done}/${total}</b> ${unit}</span>`);
  meta.push(`<span>已用 ${escHtml(elapsed(j))}</span>`);
  if (j.attempts) meta.push(`<span>第 <b>${j.attempts + 1}</b> 次尝试</span>`);
  if (j.kind === 'slide') meta.push('<span>不花钱</span>');
  return `<article class="queue-card ${st.cls}" data-id="${escHtml(j.id)}">
    ${headHtml(j, st)}
    <div class="queue-stage">${escHtml(j.stage || (j.status === 'queued' ? '排队中，很快开始' : '正在准备…'))}</div>
    <div class="queue-bar"><i style="width:${pct}%"></i></div>
    <div class="queue-meta">${meta.join('')}</div>
    ${segsHtml(j)}
    <div class="queue-actions">
      <button class="queue-act open" type="button" data-qact="create" data-id="${escHtml(j.id)}">去创作页看进度</button>
      <button class="queue-act stop" type="button" data-qact="stop" data-id="${escHtml(j.id)}">停止制作</button>
    </div>
  </article>`;
}

function historyCard(j) {
  const st = STATUS[j.status] || STATUS.done;
  const t = jobType(j);
  const err = j.error ? `<span title="${escHtml(j.error)}">${escHtml(String(j.error).slice(0, 42))}</span>` : '';
  const actions = [];
  if (j.status === 'done' && j.work_id) {
    actions.push(`<button class="queue-act open" type="button" data-qact="open" data-id="${escHtml(j.id)}">看成片</button>`);
  }
  /* 重出片段这类任务不出作品，做完之后要回得去「那一天的分镜」接着拼成新的。
     以前只有「移除记录」，等于把用户卡在队列页里。 */
  if (j.status === 'done' && !j.work_id &&
      (j.kind === 'reseg' || j.kind === 'stitch' || j.kind === 'film')) {
    actions.push(`<button class="queue-act open" type="button" data-qact="create" data-id="${escHtml(j.id)}">去创作页</button>`);
  }
  if (j.status === 'failed' || j.status === 'canceled') {
    actions.push(`<button class="queue-act retry" type="button" data-qact="retry" data-id="${escHtml(j.id)}">重试</button>`);
  }
  actions.push(`<button class="queue-act del" type="button" data-qact="remove" data-id="${escHtml(j.id)}">移除记录</button>`);
  return `<div class="queue-hcard" data-id="${escHtml(j.id)}">
    <span class="queue-type ${t.cls}">${t.text}</span>
    <span class="queue-kind">${escHtml(jobKind(j))}</span>
    <span class="queue-date">${escHtml(jobDate(j))}</span>
    <span class="queue-status ${st.cls}">${st.text}</span>
    <span class="queue-stage">${escHtml(j.stage || '')}${err ? ' · ' + err : ''}</span>
    <div class="queue-actions">${actions.join('')}</div>
  </div>`;
}

export function createQueuePage({ switchView, openCreateFor, openWorkById, canCreate }) {
  const root = document.getElementById('view-queue');
  if (!root) {
    return { open() {}, stop() {}, refresh() {}, badge() {} };
  }
  const activeBox = document.getElementById('queueActive');
  const historyBox = document.getElementById('queueHistory');
  const sub = document.getElementById('queueSub');
  const badgeEl = document.getElementById('queueBadge');
  const refreshBtn = document.getElementById('queueRefresh');
  const newBtn = document.getElementById('queueNew');

  let timer = null;
  let loading = false;
  let again = false;
  let jobs = [];

  function badge(n) {
    if (!badgeEl) return;
    const k = Math.max(0, Number(n) || 0);
    badgeEl.textContent = k > 9 ? '9+' : String(k);
    badgeEl.classList.toggle('hidden', !k);
  }

  function paint(list) {
    jobs = Array.isArray(list) ? list : [];
    const live = jobs.filter(isLive);
    const running = live.filter(j => j.status === 'running').length;
    const queued = live.length - running;
    const hist = jobs.filter(j => !isLive(j)).slice(0, 12);

    if (sub) {
      const slides = live.filter(j => j.kind === 'slide').length;
      const films = live.length - slides;
      const mix = live.length
        ? ` · 动起来 ${films} · 幻灯片 ${slides}`
        : '';
      sub.innerHTML = `正在做 <b>${running}</b> 条 · 排队 <b>${queued}</b> 条${mix}`;
    }
    if (activeBox) {
      activeBox.innerHTML = live.length
        ? live.map(activeCard).join('')
        : '<div class="queue-empty"><b>现在没有在做的片子</b><br>回首页写两句，点「进入创作」→「创 作」，新任务就会出现在这里。</div>';
    }
    if (historyBox) {
      historyBox.innerHTML = hist.length
        ? hist.map(historyCard).join('')
        : '<div class="queue-empty">还没有做完或停下来的任务。</div>';
    }
    badge(live.length);
  }

  async function load() {
    /* 停止/重试后正好撞上一次轮询：不丢这次请求，等手上这次回来再补拉一次。 */
    if (loading) { again = true; return; }
    loading = true;
    try {
      const r = await http('/api/queue/jobs?limit=20', { cache: 'no-store' }).then(x => x.json());
      if (!r || !r.ok) throw new Error((r && r.error) || '队列读取失败');
      paint(r.jobs || []);
    } catch (e) {
      if (S.view === 'queue') {
        if (activeBox) {
          activeBox.innerHTML = `<div class="queue-empty">队列读不出来：${escHtml(String(e.message || e).slice(0, 80))}<br>点右上角「刷新」再试一次。</div>`;
        }
        if (historyBox) historyBox.innerHTML = '';
      }
    } finally {
      loading = false;
      if (again) { again = false; load(); }
    }
  }

  async function stopJob(id, btn) {
    const old = btn ? btn.textContent : '';
    if (btn) { btn.disabled = true; btn.textContent = '正在停…'; }
    try {
      const r = await http('/api/queue/job/' + encodeURIComponent(id), { method: 'DELETE' })
        .then(x => x.json());
      if (!r || r.ok === false) throw new Error((r && (r.error || r.detail)) || '停不下来');
      noteGlobal('已停止这一条 · 已经做好的段都留着');
      await load();
    } catch (e) {
      if (btn) { btn.disabled = false; btn.textContent = old; }
      noteGlobal('停不下来：' + String(e.message || e).slice(0, 60));
    }
  }

  async function retryJob(id, btn) {
    const old = btn ? btn.textContent : '';
    if (btn) { btn.disabled = true; btn.textContent = '排队中…'; }
    try {
      const r = await http('/api/queue/job/' + encodeURIComponent(id) + '/retry', { method: 'POST' })
        .then(x => x.json());
      if (!r || r.ok === false) throw new Error((r && (r.error || r.detail)) || '重试失败');
      noteGlobal('已重新排队 · 只补没出来的段，已经做好的不重做');
      await load();
    } catch (e) {
      if (btn) { btn.disabled = false; btn.textContent = old; }
      noteGlobal('重试失败：' + String(e.message || e).slice(0, 60));
    }
  }

  function removeJob(id) {
    askConfirm({
      title: '从队列里删掉这条记录？',
      text: '只删这条任务记录，不删已经做好的片段和作品。删掉后就不能在这里重试了。',
      ok: '删掉记录',
      onOk: async () => {
        try {
          const r = await http('/api/queue/job/' + encodeURIComponent(id) + '/record', { method: 'DELETE' })
            .then(x => x.json());
          if (!r || r.ok === false) throw new Error((r && (r.error || r.detail)) || '删不掉');
          noteGlobal('记录已从队列移除 · 作品和片段都还在');
          await load();
        } catch (e) {
          noteGlobal('删不掉：' + String(e.message || e).slice(0, 60));
        }
      }
    });
  }

  function jobById(id) {
    return jobs.find(j => j && j.id === id) || null;
  }

  root.addEventListener('click', e => {
    const btn = e.target && e.target.closest ? e.target.closest('[data-qact]') : null;
    if (!btn) return;
    const id = btn.dataset.id;
    const act = btn.dataset.qact;
    const job = jobById(id);
    if (act === 'stop') { stopJob(id, btn); return; }
    if (act === 'retry') { retryJob(id, btn); return; }
    if (act === 'remove') { removeJob(id); return; }
    if (act === 'create') {
      /* 带上任务 id：重出/拼接这类任务回到创作页要接上它自己的段状态，
         否则页面按「全新创作」摆，按钮写成「创 作」，一点就整条重排扣费。 */
      if (job && job.payload && job.payload.date) openCreateFor(job.payload.date, job.id);
      else switchView('create');
      return;
    }
    if (act === 'open' && job && job.work_id) {
      openWorkById(job.work_id);
    }
  });

  if (refreshBtn) refreshBtn.onclick = () => load();
  if (newBtn) {
    newBtn.onclick = () => {
      if (canCreate()) { switchView('create'); return; }
      noteGlobal('先写两句日记，再进创作页出新任务');
      switchView('home');
    };
  }

  return {
    open() {
      load();
      if (!timer) timer = setInterval(load, 2500);
    },
    stop() {
      if (timer) { clearInterval(timer); timer = null; }
    },
    refresh() { load(); },
    badge(n) { badge(n); }
  };
}
