/* features/media/insert.js —— 把节点插到「正文光标处」
   ------------------------------------------------------------
   首页正文是可编辑区：加照片、加语音、加视频都走「插到刚才点的地方」。
   这套「读选区 → 插入 → 把光标挪到节点后面 → 记住新位置」的流程原来写了两份
   （`insertPhotoNode` / `insertAVNode`），只差最后一句（照片没有、胶囊要补一个空格）。
   两份代码一模一样的时候，改一处忘一处就是 V2-85 那种事故。

   这里只做「插」，不负责造节点、不负责落库 —— 调用方拿节点自己拼。

   依赖方向：features → core，不 import legacy。光标状态（savedRange）属于调用方的
   编辑区，所以用「传进来 + 回调出去」的方式，模块自己不存。
   ------------------------------------------------------------ */

/**
 * 把 node 插到 host 里当前光标处；没有可用光标就追加到末尾。
 *
 * @param {HTMLElement} host        可编辑容器（首页是 #diaryText）
 * @param {Node} node               要插入的节点
 * @param {Range|null} savedRange   上次记下的光标（宿主已经被重画过就会失效）
 * @param {(r: Range|null) => void} onRange  插入后把新光标交回调用方保存
 * @returns {boolean} true = 插在光标处；false = 追加到末尾
 */
export function insertAtCursor(host, node, savedRange, onRange) {
  let range = null;
  const sel = window.getSelection();
  if (sel && sel.rangeCount && host.contains(sel.anchorNode)) range = sel.getRangeAt(0);
  else if (savedRange && host.contains(savedRange.startContainer)) range = savedRange;

  if (range) {
    range.deleteContents();
    range.insertNode(node);
    /* 把插入点挪到节点后面：一次粘好几张时顺序不会反 */
    try {
      const after = document.createRange();
      after.setStartAfter(node);
      after.collapse(true);
      if (onRange) onRange(after.cloneRange());
      const s2 = window.getSelection();
      if (s2 && host.contains(s2.anchorNode)) { s2.removeAllRanges(); s2.addRange(after); }
    } catch (err) {
      if (onRange) onRange(null);
    }
    return true;
  }

  host.appendChild(node);
  if (onRange) onRange(null);
  return false;
}
