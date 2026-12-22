/* create/estimate.js —— 时长预估与「成片预览」说明条
   ------------------------------------------------------------
   两件事：
     · mergeSplitSentences / estimateSlideSec —— 把日记块排成幻灯片，算出全片秒数
       （纯函数：给块序列就能算，不碰 DOM）
     · updateAiNote / refreshEstimate —— 把结果写进页面上的说明条与「≈ N 秒」

   **分句规则**（SENT_END / SENT_CLOSE）也在这里：图片把一段文字切成两段时，
   要靠它判断「上一段是不是断在半句」，再把下一段的开头补过去。规则一改，
   预估值就会变，所以它必须和估时长的算法待在一起。
   ------------------------------------------------------------ */

import { S } from '../core/store.js';
import { escHtml } from '../core/util.js';
import { serializeDiary } from '../data/diary.js';
import { C } from './state.js';

  const SENT_END = '。！？!?…；;';
  const SENT_CLOSE = '”』」）)】》〉"\'';
  function mergeSplitSentences(blocks){
    const out = blocks.map(b => ({...b}));
    const isOpen = t => {
      if(!t) return false;
      if(/\n$/.test(t)) return false;
      const s = t.replace(/\s+$/, '');
      if(!s) return false;
      const last = s.slice(-1);
      return !SENT_END.includes(last) && !SENT_CLOSE.includes(last);
    };
    const cutAt = t => {
      for(let i = 0; i < t.length; i++){
        if(SENT_END.includes(t[i])){
          let j = i + 1;
          while(j < t.length && (SENT_CLOSE.includes(t[j]) || SENT_END.includes(t[j]))) j++;
          return j;
        }
      }
      return t.length;
    };
    for(let i = 0; i < out.length; i++){
      if(out[i].type !== 'img') continue;
      let prev = null;
      for(let k = i - 1; k >= 0; k--) if(out[k].type === 'text'){ prev = out[k]; break; }
      if(!prev || !isOpen(prev.value || '')) continue;
      let nxt = null;
      for(let k = i + 1; k < out.length; k++) if(out[k].type === 'text'){ nxt = out[k]; break; }
      if(!nxt) continue;
      const raw = nxt.value || '';
      const c = cutAt(raw);
      if(c <= 0) continue;
      prev.value = (prev.value || '').replace(/\s+$/, '') + raw.slice(0, c);
      nxt.value = raw.slice(c);
      /* 两块文字被拼接后，各自的 rich 只描述原来那半句，留着会显示错位；
         这一段只为「估时长 / 排版」服务，丢掉格式不影响成片 */
      delete prev.rich;
      delete nxt.rich;
    }
    /* 音频块不参与幻灯片；**视频块参与**（2026-12-02 用户拍板：视频地位和照片、文字一样）。
       这里不滤掉的话，下面估时长的 b.value.replace 会在 undefined 上炸。 */
    return out.filter(b =>
      b.type === 'img' || b.type === 'video' ||
      (b.type === 'text' && (b.value || '').trim()));
  }

  function estimateSlideSec(blocks){
    if(!blocks || !blocks.length) return 0;
    let sec = 0, screens = 0;
    mergeSplitSentences(blocks).forEach(b => {
      if(b.type === 'img'){
        sec += 3; screens++;
        return;
      }
      if(b.type === 'video'){
        /* 用户视频整段用，不裁 —— 时长就是它自己的长度 */
        sec += Math.max(1, Number(b.dur) || 3); screens++;
        return;
      }
      if(b.type !== 'text') return;         /* 音频块不进幻灯片 */
      /* 每个文字块独立排版：图片会把它切成两段，行数要分开算 */
      let left = Math.ceil((b.value || '').replace(/\s/g, '').length / 15);
      while(left > 0){
        const n = Math.min(4, left);
        sec += Math.max(3, n * 1.2);
        left -= n;
        screens++;
      }
    });
    if(!screens) return 0;
    return Math.max(3, Math.round(sec - 0.35 * Math.max(0, screens - 1)));
  }

/* 说明条：幻灯片模式给真实的排版预览，AI 模式给「接下来会发生什么」。
     注意别写死文案——这里曾经写着「已选吉卜力 BGM 池」，而 BGM 早就砍了。 */
  function updateAiNote(){
    const note = document.getElementById('aiNoteBody');
    if(!note) return;

    if(C.mode !== 'slide'){
      /* 编剧 agent 已经给出真实分析时不再覆盖（applyStoryboard 标了 src=analysis） */
      if(note.dataset.src === 'analysis') return;
      const key = 'ai:' + C.dur;
      if(note.dataset.mode !== key){
        note.dataset.mode = key;
        const n = Math.max(2, Math.min(6, Math.round(C.dur / 5)));
        const mood = S.moods[S.selKey] || '未标记';
        note.innerHTML = `<b>接下来：</b>进创作页先挑一个风格和时长，点「生成分镜脚本」，`
          + `编剧 agent 会把「${escHtml(mood)}」这一天排成约 <b>${n}</b> 个镜头；`
          + `每镜出片前先让视觉模型看照片，只让照片里有的东西动。`;
      }
      return;
    }

    const blocks = serializeDiary();
    const chars = blocks.filter(b => b.type === 'text')
      .reduce((n, b) => n + b.value.replace(/\s/g, '').length, 0);
    const photos = blocks.filter(b => b.type === 'img').length;
    note.dataset.mode = 'slide';

    if(!chars){
      note.innerHTML = '<b>成片预览：</b>写两句日记，这里会显示它会拆成几屏、大概多长。';
      return;
    }
    const sec = estimateSlideSec(blocks);
    const screens = Math.ceil(Math.ceil(chars / 15) / 4);
    note.innerHTML = `<b>成片预览：</b>${chars} 字拆成 <b>${screens}</b> 屏文字`
      + (photos ? ` + <b>${photos}</b> 张照片` : '')
      + `，全片约 <b>${sec}</b> 秒，本地渲染不花钱。`;
  }

  function refreshEstimate(){
    const warn = document.getElementById('pickWarn');
    const estEl = document.getElementById('estSec');
    if(!warn || !estEl || typeof serializeDiary !== 'function') return;

    updateAiNote();
    const blocks = serializeDiary();
    const hasText = blocks.some(b => b.type === 'text' && b.value.trim());
    const photos = blocks.filter(b => b.type === 'img').length;
    const chars = blocks.filter(b => b.type === 'text')
      .reduce((n, b) => n + b.value.replace(/\s/g, '').length, 0);

    if(C.mode === 'slide'){
      if(!hasText){
        estEl.textContent = '—';
        warn.textContent = photos
          ? '只有照片不行哦 —— 写两句吧，短片里总得有你的文字'
          : '先写一句日记吧';
        warn.classList.add('show');
        return;
      }
      const sec = estimateSlideSec(blocks);
      estEl.textContent = sec + ' 秒';
      if(sec > 120){
        warn.textContent = `内容太长（约 ${sec} 秒），最长支持 2 分钟，精简一点吧`;
        warn.classList.add('show');
      }else if(sec > 60){
        warn.textContent = `约 ${sec} 秒，超过 1 分钟，生成会久一些`;
        warn.classList.add('show');
      }else{
        warn.textContent = '';
        warn.classList.remove('show');
      }
    }else{
      estEl.textContent = '—';
      warn.textContent = photos ? '' : '「让照片动起来」至少要 1 张照片';
      warn.classList.toggle('show', !photos);
    }
  }

export { mergeSplitSentences, estimateSlideSec, updateAiNote, refreshEstimate };
