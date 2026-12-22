/* features/media/transcribe.js —— 「把这段话转成文字」
   ------------------------------------------------------------
   同一个接口 /api/transcribe，原来在两个地方各自拼请求：
     · 首页正文的胶囊按钮（`transcribeChipAfter`）—— 字写在胶囊后面
     · 详情页 / 创作页素材区的「提取文字」（`transcribeAVBlock`）—— 字插成新段落再问留不留

   两处「怎么调、怎么取文字、空结果怎么算」是一样的，只有「写到哪」不同。
   所以这里只管**拿文字**，写到哪由调用方决定。

   注意：音频是上传到阿里云识别的，调用方要先提示用户（各入口的文案不同，
   所以提示留在调用方，不在这里统一 —— 统一会改掉现有文案）。
   ------------------------------------------------------------ */

import { apiPost } from '../../core/api.js';

/**
 * 识别一段音频/视频里的说话内容。
 * @param {string} src  媒体地址（/media/... 或绝对地址）
 * @returns {Promise<string>} 识别出的文字；没听出来时返回空串（**不是**抛错）
 */
export async function transcribe(src) {
  const r = await apiPost('/api/transcribe', { src });
  return String((r && r.text) || '').trim();
}
