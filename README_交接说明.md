# 拾光机（Shiguangji）项目交接说明

「拾光机」= 写一篇日记 → 变成一支**动画短片**（两种方式：本地幻灯片合成 / AI 让照片动起来）。
前端为粘土风静态页（三个文件，无构建工具），后端为 FastAPI + SQLite，调用阿里云百炼的编剧模型、视觉模型与视频生成。

> 插画组图 / 朋友圈文案两条「吃」已在 v2.1 砍掉（UI、结构、假数据一并清干净）。
> 当前流程：**写日记 → 选成片方式 → 进入创作 → 改分镜/分屏 → 点「创 作」**。

## 文件结构

```
shiguangji-app/
├── index.html          # 只放标记（约 11KB）
├── css/                # 样式：01→08 共 8 份，**引入顺序即层叠顺序**
│   ├── 01-tokens.css       # 设计变量（颜色/圆角/边框/阴影/字体）
│   ├── 02-base.css         # 重置 + 页面容器 + 工具类
│   ├── 03-layout.css       # 顶栏 + 主布局（左栏/日历/工作台骨架）
│   ├── 04-home.css         # 首页工作台（日记/照片/配乐/音视频/成片方式）
│   ├── 05-create.css       # 创作页（风格网格/分镜卡/创作条/手机壳/分镜脚本）
│   ├── 06-pages.css        # 日记本 + 我的作品
│   ├── 07-dialogs.css      # 弹层与细节（弹窗/字幕/详情页/分享/表单外壳）
│   └── 08-queue-cast.css   # 出片队列 UI + 人物与场景区
├── js/                 # 前端脚本（2026-12-01 起按层拆，原生 ES module，无打包器）
│   ├── main.js         # 唯一入口：只做装配（import legacy 与 core）
│   ├── legacy.js       # 待拆的单体逻辑（原 app.js，239 个函数）；末尾 window.__SGJ 桥
│   ├── core/
│   │   ├── util.js     # 纯函数 + 常量：日期换算 / pad2 / escHtml / 字数 / 媒体地址 / 防抖 / WEEK_CN / MOOD_COLORS
│   │   ├── dom.js      # 确认框 / 轻提示（toast）/ 复制 / $ / $$ / 事件委托
│   │   ├── api.js      # API_BASE + 全部 HTTP 请求（http / json / send / apiPost）
│   │   └── store.js    # 唯一可变状态：导航（S.view/S.worksTab/S.workId/S.entryKey…）+ 日记（S.blocks/S.diaries/S.moods/S.saved）
│   ├── data/
│   │   ├── diary.js    # 块模型：判定 / 读写 S.blocks / persistLocal / serializeDiary
│   │   └── rich.js     # 富文本清洗：白名单 / cleanRichHtml / htmlToText / richHtmlOf
│   ├── create/          # 创作页（2026-12-02 起拆）
│   │   ├── state.js     # 创作页状态 C：mode/style/light/dur/shots/cast/places/bgm/job/editFrom…
│   │   ├── bgm.js       # 配乐：曲库 / 老数据归一 / 选曲 + 试听 15 秒
│   │   └── estimate.js  # 分句规则 + 时长预估 + 「成片预览」说明条
│   └── features/
│       ├── share.js    # 分享面板：地址 / 口令 / 复制 / 换口令
│       ├── calendar.js # 月历 / 进度 / 最近 / 去年今天 / 换天（selectKey 唯一入口）
│       ├── diarybook.js# 日记本：卡片列表 / 搜索 / 批量删除（自持搜索与勾选状态）
│       ├── detail.js   # 日记详情页：页头 / 行渲染 / 拖拽换位 / 照片增删换 / 改日期（createDetail）
│       ├── home-editor.js # 首页编辑器：照片/音视频胶囊、悬停预览、拖动落点、两条上传与转字（createHomeEditor）
│       ├── queue-page.js  # 制作队列页：轮询 / 停止 / 重试 / 移除记录 / 看成片（createQueuePage）
│       ├── diary/
│       │   └── render.js     # 块序列 → DOM + 正文上方小字（节点构建仍由调用方给）
│       └── media/
│           ├── upload.js     # 照片压缩上传 + 语音/视频上传（唯一一份）
│           ├── insert.js     # 插到正文光标处（照片与胶囊共用）
│           ├── transcribe.js # 调 /api/transcribe 取文字（写在哪由调用方定）
│           └── recorder.js   # 「说一段」：面板 / 麦克风 / 录 / 停（落到哪由回调给）
├── styles/             # 动画风格示例图（吉卜力/皮克斯/水墨/新海诚）
├── media/              # 内容寻址：uploads/ 照片 · clips/ 片段 · films/ 成片 · frames/ 临时
├── .trash-media/       # 回收站（GC 移过来的文件 + manifest.json，不对外暴露）
├── .purged-manifests/  # 已清空的回收站留下的清单（文件名 + sha256，追溯用）
├── data/               # SQLite 库 shiguangji.db（日记块序列、心情、作品）
└── backend/
    ├── server.py       # 装配层：路由 + 口令 + 启动（业务实现已按层拆进 app/）
    ├── app/            # 2026-12-01 起的分层，依赖单向：api → domain → clients/infra → config
    │   ├── config.py           # 路径 / .env / CFG / API Key（全项目唯一配置来源）
    │   ├── clients/            # dashscope.py 唯一 HTTP 出口 · llm.py 对话与看图
    │   ├── domain/             # prompts 画风 · cast 人物锚 · sheets 生图 · segments 逐段 · photo 运镜 · pipeline 编排
    │   ├── api/                # queue.py：出片队列路由
    │   └── infra/              # images.py：图片→data URL、/media 路径校验
    ├── jobq.py         # 出片队列：两条 lane（film/reseg/stitch 串行 + slide 单开）· 单段自动重试（D-17）
    ├── media.py        # 媒体层：sha256 命名去重 + 引用回收（D-17）
    ├── db.py           # SQLite 数据层（diary / work / job）
    ├── render.py       # 幻灯片与成片渲染（PIL 画字 + ffmpeg 动效/拼接）
    ├── make_bgm.py     # 曲库合成：温柔 / 轻快 / 安静 / 怀旧（4 首自作曲）
    ├── make_cert.py    # 局域网 https 自签证书（手机录音需要安全上下文）
    ├── requirements.txt
    ├── .env            # API Key / 模型名配置（内含密钥，注意保密！）
    ├── tests/          # 走查：全部打桩，¥0
    │   ├── harness.py      # 唯一骨架（浏览器 / 口令 cookie / 记账 / 收尾 / 会翻月的 daycell）
    │   ├── qa_*.py         # 各页走查，只写自己的用例与打桩
    │   └── fixtures/       # 走查自己造的假照片 / 假音视频（缺了会自动重建）
    └── tools/
        ├── probes/         # 11 个一次性探针（筛模型、筛画风时留的证据）
        ├── retry_job.py    # 补跑某个失败任务：python tools/retry_job.py <job_id>
        └── test_live_parallel.py  # 6 路真跑压测（约 ¥5.9，手动跑）
```

## 快速启动

```bash
cd shiguangji-app/backend
pip install -r requirements.txt
python server.py
# 然后浏览器打开 http://127.0.0.1:8000
```

- 局域网访问口令保存在 `shiguangji-app/backend/.env` 的 `ACCESS_CODE` 中，未配置时首次启动自动生成。
- `.env` 留空时会自动读取 `~/.claude/settings.json` 里的 Key

## 后端要点（`backend/app/`，2026-12-01 起按层拆分；`server.py` 只做装配）

> 下面每条接口的**路径、字段、状态码都没变**，只是实现从 `server.py` 搬进了 `app/`。
> 找代码：`grep -rn "<接口路径>" backend/app backend/server.py`。

- `/api/storyboard`：编剧 Agent，LLM = `deepseek-v4-flash-0731`（百炼 anthropic 端点 + compatible-mode 双通道）。返回只有 `analysis / shots / why`（插画与朋友圈文案已从 prompt 里删掉）
- `/api/photo/plan`：看图写运镜，VLM = `qwen3-vl-plus`。只描述照片里看得见的东西，返回 `visible / absent / prompt`；`absent` 同时用作 `negative_prompt` 与界面提示
- `/api/render/slide`：幻灯片成片（纯本地，不调生成模型，0 元）；`dry_run:true` 只算时长。
  **2026-12-03 起页面不再直接调它** —— 幻灯片走 `POST /api/queue/enqueue {kind:"slide"}`，由队列里的 `_run_slide_job()` 调同一个渲染函数；这条同步接口保留给脚本/自检用
- `/api/queue/enqueue` 的 `kind`：`film`（整条）/ `reseg`（重出）/ `stitch`（只拼）/ `slide`（幻灯片，走单独一条 lane）。防重复扣费按**内容指纹**判断：同一天同风格 + 同一版日记才复用
- `GET /api/data`、`PUT /api/diary/{date}`、`PUT /api/works`、`POST /api/import`：SQLite 数据接口（`backend/db.py`）。**`date` 是 `YYYY-MM-DD`**，不是「几号」——老库（`diary.day INTEGER`）在第一次连接时自动重建表迁移，见 `db.py::_migrate()`
- `/api/photo`：照片上传（multipart），存到 `media/uploads/`，返回 `/media/uploads/xxx.jpg`
- `/api/video/t2v`：文生视频，模型 `wan2.5-t2v-preview`
- `/api/video/i2v`：图生视频，模型 `wan2.6-i2v-flash`；`image` 可传 `/media/uploads/xxx.jpg`、公网 URL 或 `data:image/...;base64,...`，后端会把本地文件读成 base64（万相不需要图床）
- `/api/video/i2v` 支持 `"dry_run": true`：只回请求体、不下单，用来免费自检
- `/api/video/task/{id}`：轮询任务状态，完成后自动下载 mp4 到 `../media/`
- `/auth`：口令登录，cookie `sgj_auth` 30 天
- `/api/settings`（GET / POST）：首页顶栏「设置」面板的读写接口 —— 改 `.env` 里的 Key 与模型名。
  **写盘后热生效**：`app/config.py::apply_runtime()` 会把 `CFG` 更新掉，并把各模块里
  `from app.config import API_KEY` 留下的那份副本一起替换（否则要重启才认新 Key）。
  Key **只回掩码**（`sk-abc…wxyz`），只有主人能调（分享码不行），见 `app/api/settings.py`
- ⚠️ 坑：deepseek-v4-flash 是推理模型，`max_tokens` 必须给够（当前 4000），否则只输出思考过程没有正文
- ⚠️ 坑：万相 `img_url` 三种输入（公网 URL / `file://` / `data:image/...;base64,`），20MB 上限，PNG **不能带透明通道**；后端用 Pillow 统一转 JPEG（长边 2000、质量 88）
- ⚠️ 坑：图生视频的输出比例跟着首帧图走，想要竖屏 9:16 得先裁成竖图
- ⚠️ 坑：`wan2.6-i2v-flash` **只支持 720P / 1080P**，传 480P 任务能创建但会 FAILED（"resolution 480P is not supported"）；后端已在本地拦截，直接返回 400
- ⚠️ 坑：`/api/health` 只代表 Key 非空，**不代表 Key 有效**；判断真实可用要调 `/api/check`（分别探对话与视频两路鉴权）
- ⚠️ 坑：视觉模型名要按这把 Key 的权限选。`qwen-vl-max-latest` 403、`qwen-vl-plus` 404，只有 `qwen3-vl-plus` 可用（见 `03-踩坑与约束.md` V2-25）

## 人物 / 场景：逐段判定 + 片内归并（**没有库**）

人物库、场景库已下线（`asset` 表在迁移里 `DROP`）。现在没有任何跨片子的复用，
所有设定只属于**这一条作品**，跟着快照存。

### 判定口径：每一段自己说了算

编剧 agent 在分镜阶段**逐段**输出 `cast` / `scene`，提示词里把顺序写死了三步：

1. 先逐段读文字，写下这一段出现了谁、在哪；
2. 再为每一段写画面（`desc` / `prompt` / `caption`）；
3. 最后回头查整个人物表和场景表 —— 每个名字都得能在某一段里找到出处，
   同一个人被写成两个名字的要合并。

**每一步都必须给出 cast 和 scene**（产品口径：每格都要看得出「谁、在哪」）：

```json
"shots": [{
  "id": "s2",
  "desc": "大巴行驶在公路上，窗外树木渐多（中文，用户可改，是这一格的**事实来源**）",
  "prompt": "…English…（只写人物/动作/道具/机位/光线，**不写地点**）",
  "cast": [{"name":"妈","gender":"女","role":"妈妈",
            "note":"妈妈，陪「我」去看外婆，一路在削苹果（中文，给用户看）",
            "look":"a woman in her fifties, grey bun…（英文，出片用）"}],
  "scene": {"name":"外婆家的厨房","desc":"中午的厨房","anchor":"A worn tiled kitchen…"}
}]
```

- 依据是**这一段的日记文字**，不是整篇的世界设定：第 3 段只写了妈妈和外婆，主角就不该出现
- 模型偶尔漏写：**场景**就近补（空的沿用上一段，再退到下一段）；**人物**补主角 ——
  与其留一格空白，不如图上「我在看着这一切」。真想空镜，用户可以在那一格的下拉里把人取消
- 编造的人不安排镜头（system prompt 里写死这一条）
- **`prompt` 里不许写地点**：地点只由 `scene.anchor` 在出片时拼到句尾。
  模型要是把「inside a cable car」写进句子主体，用户之后换场景就换不动 ——
  句子里还留着老地方，出片端只会再追加一句新 Setting，两句打架，模型听前面那句
- **`note` 是给用户看的一行中文**（这个人在这片子里是谁、做了什么），卡片上显示的就是它，
  不是那句英文外形

### 片内归并：同一个人的不同写法必须并起来

写法在日记里天然不统一：「妈妈 / 妈 / 我妈妈」「厨房 / 外婆家的厨房」。
`_merge_key()` 把这些压成同一个键（去「我／我家的」前缀、去「XX家的」、叠字压单字），
同键 = 同一个人/同一个地方，只出一张定妆图、一句场景锚。

- ⚠️ 不并的后果是实测过的：6 格 6 张脸、一间厨房画成三间屋子 —— 观众看到的是「换了演员、换了片场」
- 并过头也不好：只按名字键并，不做模糊相似度（`外婆` 和 `奶奶` 是两个地方，不合并）
- 归并结果带 `aka`（「也叫 妈」），显示在人物卡上 —— 用户看到的是「为什么这两个写法是一张卡」
- 想拆开：改名（名字不同键就不同）。`_seed_rows()` 会把用户的表当底子，
  用户改过的名字/外形/简介/定妆图/场景描述与锚**不会被模型重排盖掉**
  （`user_fixed` 那一组只补空字段，不覆盖 —— 模型这版写得更长也不换）
- id 是片内自增（`p1/p2…`、`loc1/loc2…`），每格只存 id；海报和队列都不关心 id 长什么样

### 一致性靠两条链（与库无关）

1. **定妆图**：`_ensure_sheets()` 给每个出场人物画一张（正面/全身/纯色底），存 `media/sheets/`
2. **锚**：`_with_anchor()` 把这一格出场人物的 `look` 写成前置锚，`_with_scene()` 挂场景锚；
   两者幂等且可重算（`_strip_anchor()` 先剥再加）—— 用户改了外形/场景，旧锚不会赖在 prompt 里

**用户改过的东西，出片前必须重算一遍**（这是「改了场景，画面还是缆车」的根治）：

- 前端任何改动（换场景 / 换人 / 改描述 / 改外形 / 改场景锚）都调 `markShotOutdated()`：
  置 `dirty`、**清掉 `frame`（首帧！）**、把这一段标成「待重出」。
  以前只在「再改一版」里标脏，正常创作页改场景不标 —— 点「创 作」时后端看到有 `video`
  就整段沿用，改了等于没改
- 后端 `_gen_comic` 见到 `dirty` 先调 `_shot_prompt_core()`：拿**当前的中文描述**重写英文画面句
  （只写人和动作，严禁写地点），再挂当前人物锚 + 当前场景锚，并丢掉旧首帧重画。
  不重写的话，旧句子里写着 cable car，句尾挂一句「mountain road」只会自相矛盾
- `_strip_anchor()` 现在也剥 `Setting:`：换场景后旧锚不会叠在 prompt 里
- 代价：每段「改过再重出」多一次小 LLM 调用（约 1 秒、几分钱）；没改的段一分不花

- ⚠️ 还有个容易复发的点：**描述里写着老地方**。用户把场景换成「公路」，描述还是「缆车里…」，
  画面会按描述走。前端换场景时会当场提醒（状态栏变黄：「描述里还写着『XX』，一起改掉才画得对」）

- ⚠️ 坑：定妆图必须存 `media/sheets/`，不能存 `media/frames/`（`frames` 在 `TEMP_DIRS` 里会被 GC 收走）。
  库没了之后它的引用只在**作品快照**和**任务 payload**里，`media.refs()` 这两处都要扫，
  漏一处用户点一次「清理」老片想「再改一版」时脸就没了
- ⚠️ 坑：多图输入（多人同框）不是每个模型版本都收。`t2i_submit` 遇 400 自动退成只用第一张

### 性别不是「显示字段」：改性别必须改写英文外形

用户把「女」改成「男」，点「重新出定妆图」，画出来还是女的 —— 这不是缓存问题：
`look` 这句英文里写着 `a young woman … shoulder-length hair`，**定妆图和每一格的锚都照它画**，
界面上那个「男」字一个字都没进 prompt。

所以现在三处一起改（缺一处就会复发）：

1. **前端改性别即改写外形**：`syncLookGender()` 带 `prev` 调 `/api/character/look`，
   让模型保留年龄/服装/配色，只把性别相关的词换掉（连发型一起：
   `shoulder-length black hair → short cropped black hair`）；拿不到模型就在本地
   `regenderLook()` 按词表换（`woman→man`、`she→he`、`her→his`，顺带把
   `shoulder-length/long hair`、`ponytail`、`skirt/dress` 换成男性版）。
   同时**作废旧定妆图**（`sheet=''`）并把全片标脏 —— 脸变了，旧片段就废了。
2. **点「出定妆图」之前再对齐一次**：`remakeSheet()` 发现 `lookContradicts(look, gender)`
   就先改写再画；这对「从别处带着旧外形进来」的情况同样有效。
3. **后端兜底**：`/api/sheet` 收 `gender`，`_sheet_for()` 用 `_regender()` 再改一遍词，
   并在 prompt 尾巴加一句 `The character is male/female: …`。
   `_ensure_sheets()` 出片时也把 `gender` 传下去，所以「不点定妆图、直接创作」也不会画反。

- ⚠️ 判断是否「打架」必须按整词：`woman` 里含 `man`，用 `in` 会得出「又是女又是男」，
  结果是该改的时候不改（这个坑踩过，Python 和 JS 两边都用 `\b` 正则）
- ⚠️ 有人的 `look` 是空的（编剧漏了）：以前按钮直接置灰，中文用户没法自己写英文。
  现在按钮可点，先 `/api/character/look` 补一句外形再画。

### 「换成公路了，画出来还在缆车上」——根因有三层，缺一层就复发

1. **旧英文句子里还写着 cable car** → `_shot_prompt_core()` 重写 + `_strip_anchor()` 剥旧锚（见上）
2. **场景锚只写了「路」，没写「从哪儿看」** → `/api/scene/anchor` 现在必须先写清机位：
   室内 / 室外 / **车里往外看**。名字或描述里出现「车、行驶、窗外、路上、缆车」，
   锚就要写成 `Interior of a coach bus with rows of seats and large side windows, outside the windows ...`，
   并且**明确禁止**航拍 / 俯视 / bird's-eye（旧锚写成「航拍公路」，画出来人就像飘在天上/缆车里）。
   同理 `_shot_prompt_core` 的产物再过一道 `_drop_place_bits()`：模型总忍不住补一句
   `medium shot from inside the bus`，那半句就是旧场景借尸还魂的地方，按小句删掉。
3. **字幕还是旧的那句**（最容易被忽略）：字幕是 `render.comic_overlay()` 在拼接时才烧进成片的，
   只跟着分镜时的旧描述走。画面换了大巴，字幕还写着「第一次坐缆车，得意！」——
   看片的人第一眼就读这句，比画面更能决定他判断你换没换。现在：
   - `POST /api/shot/caption`：按当前中文描述重写一句（≤14 字，不许出现描述里没有的东西）
   - 前端改描述 / 换场景 → `autoCaption(i)` 立刻跟着改；用户手改过字幕（`capUser`）就不动
   - 出片前 `preflight()`：给没描述的地方补描述 + 重写锚（`healPlaces()`），
     再把「要重出的段」和「字幕里还写着别处」的段（`captionSmellsWrong()`）各重写一次字幕
   - 只点「拼成新的」时走 `refreshCaptions()`，**不**改锚（改锚会让格子变脏，拼接又不重出画面）

- ⚠️ 别再让「加地方」只填名字：描述空着 → 锚只能写成空镜公路。`openCreate` 进场会
  `healPlaces()` 按用到它的那一格的描述补上，并 `markPlaceDirty()`；用户手改过锚（`anchorUser`）的不动
- ⚠️ 缩略图别用 `object-fit: cover`：9:16 的片子塞进横条，一裁就只剩中间那截窗和手，
  看着就是在缆车里。现在整幅 contain + 纸色底（`css/08-queue-cast.css` 的 `.shot-thumb.shot-play`）

### 重出：一段、几段，都走同一条路

「重出」是这产品最基本的动作，不是「改过才给按钮」的补丁 —— 用户对哪一段不满意是常态
（画面不对、表情怪、动作僵），跟有没有改过无关。

- **每段都有按钮**：`renderShots()` 里每个 comic 段都给 `[data-op=reseg]`（照片段叫「重做这段动效」）。
  改过的段用黄底，没改过的退成纸色，但都能点
- **多选批量**：每张卡片左上 `[data-pick-seg]` 勾选框（只有 1 段时不给，勾了也没意义），
  勾上后分镜列表顶上出现 `#bulkBar`：`已选 N 段 · 重出这 N 段 · 全选 · 清空`。
  段号收在 `pickSegs`（`Set`），`renderShots()` 每次重建 DOM 都按它回勾；
  重排分镜（`applyStoryboard`）会清空 —— 段号已经对不上新的一份了
- **前端只有一个出口**：`resegShots(idxs)`。单段就是 `resegShots([i])`，
  载荷 `{kind:'reseg', index, indexes, revised}`；`resegShot(i)` 只是它的包装，
  所以「重出这一段」和「批量重出」永远同一套行为
- **后端也只有一个函数**：`run_reseg` 读 `indexes`（没给就退回 `index`），循环逐段
  `_gen_segment`；**某段失败不打断后面的段**（钱已经花了，让剩下的跑完），
  已出的段 `patch_shot` 留下，最后把失败段号汇总成一条 `SegError` 如实报出
- **创作页出完片之后**：还没有 `editFrom`，直接重出会得到一段新视频却没处拼。
  所以 `resegShots` 先 `enterRefine()`：拿这一天最新、且段数对得上的作品当「正在改这一版」，
  重出完落点是「拼成新的」（`stitchEdit`，本地拼、不花钱）。
  找不到作品（还没出过片）就照常重出，那些段带着 `video` 回去，下次点「创 作」后端跳过它们
- **主按钮跟着脏段数走**：`refreshMakeBtn()` —— 编辑/精修态下，有 1 段脏叫「重出这一段」，
  多段叫「重出这 N 段」（`makeWork` 一次把 `dirtyShots()` 全交给 `resegShots`），
  全齐了叫「拼成新的」。以前只重出 `dirty[0]`，改三段就得点三轮、排三次队
- ⚠️ 坑：`applyJob()` 每 2.5 秒 `renderShots()` 一次。勾选状态必须存在 `pickSegs` 里、
  渲染时回填，存在 DOM 上会被下一轮轮询刷掉（表现是「勾着勾着就没了」）

### 接口（都不落库，只算一次）

| 接口 | 干什么 | 什么时候花钱 |
|---|---|---|
| `POST /api/sheet` | `{look, style}` → 定妆图地址 | 用户点「出定妆图」才画，约几分钱 |
| `POST /api/character/look` | `{name, gender, role, hint}` → `{look, note}`（英文外形 + 中文简介） | 用户手动加人时（LLM 一次，忽略不计） |
| `POST /api/scene/anchor` | `{name, desc, hint}` → 一句英文场景锚（含机位） | 用户手动加地点时；改场景描述时也会调，按新描述重写锚 |
| `POST /api/shot/caption` | `{desc, caption, cast, scene}` → 一句中文字幕 | 改描述 / 换场景 / 出片前自检；一次几分钱 |

旧的 `GET/POST/DELETE /api/assets*` 已删除（前端不再调用；老客户端会 404）。

- ⚠️⚠️ **最大的坑：编剧模型默认开着「思考」，必须传 `enable_thinking: False`。**
  这个模型是推理模型，分镜这种长 JSON 的任务里，思考能吃掉几千 token，
  一到 `max_tokens` 就把回答挤没了 —— 接口仍然 200，但 `content` 是空字符串。
  空串会让 `extract_json()` 报「模型没有输出 JSON」，重试 3 次全空，
  最后整份分镜**退化成日记原句**：没有人物、没有场景、每一格都"没判出来"。
  关掉思考后同一条日记 15–18 秒返回、结构完整（V2-5x）。
  视觉模型 `vlm_json` 同一个坑，也一起关了。

## 前端要点（index.html + css/01..08 + js/）

> **脚本按层拆（2026-12-01，S5 起）**：`index.html` 只引 `<script type="module" src="js/main.js">`，
> main.js 再 import `js/legacy.js`（老的单体逻辑）+ `js/core/*` + `js/data/*` + `js/features/*`。
> **依赖方向单向**：`features/data → core → （无）`；`legacy` 可以 import 上面三层，
> 上面三层**不许** import legacy（要什么就从 `window.__SGJ` 桥取，或让它变成参数传进来）。
> 几件必须知道的事：
> - `legacy.js` 已转成 **ES module → 严格模式**：不能再给未声明变量赋值；顶层 `function` 不再挂到 `window`。
>   本仓库没有内联 `onclick` / 字符串 `setTimeout`，所以这条不影响（当初扫描确认过）。
> - 新增的前端逻辑**写进 `core/` / `data/` / `features/`**，不要往 legacy 里加。
> - **合并重复实现前先列对照表**：字段、键的有无、id 前缀、执行顺序、文案都可能不同，
>   那些差异带着历史原因，合并时不许顺手统一（V2-111）。
> - **搬功能前先确认有对应走查组**；没有就先补走查再搬（方案红线 5 / 纪律 122）。
> - 版本号 `?v=` 由 `server.py` 的 `index_page()` 扫 `index.html + css/*.css + js/**/*.js` 的最新 mtime 得出。
>   **新加目录要同步改这段扫描**，否则改了文件 URL 里的 v 不变，浏览器还在用旧的（V2-108）。
> - ⚠️ **双击 `index.html` 不再能用**（2026-12-01 起）：浏览器不允许从 `file://` 加载 ES module，
>   会是一片空白（页面顶部有一条红字说明）。请始终通过后端地址打开：`http://127.0.0.1:8000`。

> **样式分 8 份（2026-12-01 拆分）**：每份都是原 `style.css` 的**连续区间**，
> `index.html` 里按 `01→08` 引入，顺序就是层叠顺序 —— 所以拆分本身不改变任何规则的先后关系。
> 改样式先按「这属于哪一层」找文件；想调顺序或合并，**必须**先跑等价性比对：
>
> ```bash
> cd backend
> ./.venv/Scripts/python.exe tools/css_snapshot.py ../.shots/before.json   # 改前
> # ……改 CSS……
> ./.venv/Scripts/python.exe tools/css_snapshot.py ../.shots/after.json    # 改后
> ./.venv/Scripts/python.exe tools/css_snapshot.py --diff ../.shots/before.json ../.shots/after.json
> ```
>
> 它会采 **7 个视图 × 3 个宽度**的截图 + 全量 computed style（每个元素 85 个属性），
> 逐项比对。截图看不出 1px 的差别，computed style 能。

- 设计系统：奶油底 `#FAF3E7`、3px 深棕黑描边、28px 大圆角、6px 错位实心阴影（粘土动画风）
- 页面切换：`switchView(v)`，home / **create（创作页）** / diary（日记本）/ **entry（日记详情）** / works（我的作品）/ **work（作品播放页）**
- 核心数据：`BLOCKS`（当天有序块序列：文字与照片混排，`localStorage sgj_blocks` + 服务端 SQLite）、`DIARIES`（纯文本视图，由 blocks 推导）、`SAVED`（**已保存名单**，`sgj_saved`）、`SHOTS`（分镜）、`WORKS`（一次创作 = 一条作品，带 `id` / `mode` / `snapDiary` / `snapPhotos`）
- 日记的产生（D-13）：正文里写的**只是草稿**，点「保存日记」才 `SAVED.add(selKey)` 并推后端。**两个判断别混用**——`dayHasContent(k)` 只回答「有没有字/图」，`hasEntry(k)` 才回答「算不算一篇」（`SAVED` 里有 且有字/图/心情）。日历绿点、本月进度、最近、日记本、去年今天全走 `hasEntry`。已保存的日记再编辑直接同步（改一个字不必再点保存）；标心情是例外，主动点选即落成一篇
- ⚠️ 坑：`blocksOf()` 以前会 `BLOCKS[day] = out`（读取路径偷偷写存储），导致「点开某天 / 看一条作品 → 之后任意一次自动保存」就凭空多一篇空日记。现在它是 `readBlocks` 的别名（**只读**），要改内容用 `editBlocks(day)`（V2-38 / V2-39）
- 日历：只有三个量——`TODAY`（零点 Date）、`calYM`（左栏正在看的月份）、`selKey`（选中的那天 `'YYYY-MM-DD'`）。**所有日期相关的显示都从它们算**：`renderCalHead/renderDays/renderMonthProgress/renderTopDate/renderRecents/renderLastYear`。换天只有一个入口 `selectKey(k)`；翻月 `shiftMonth(±1)` 只改 `calYM`，不动选中（不进未来月）。红色只留给「今天」，选中是深色外框
- ⚠️ 「这天有没有内容」要用 `dayHasContent(k)` / `textOf(k)`，别直接读 `DIARIES[k]`：启动瞬间 `BLOCKS` 已有数据、`DIARIES` 还没推导出来（V2-32）
- ⚠️ 日期就是存储键：`BLOCKS / DIARIES / moodByDay / WORKS.date` 全是 `'YYYY-MM-DD'`。往 `getDate()` 上写数据，翻月就会串（V2-30）。旧 localStorage 的「几号」键由 `migrateDayKeys()` 按当月还原
- 创作页两套渲染：
  - 幻灯片 → `renderScreenList()` 按块列「分屏预览」。每段有六点手柄（pointer 拖拽换序）、`↑ ↓ ✕`；底部「＋ 加一段文字 / ＋ 加一张照片」；删段后状态条浮出「撤销」（单步，`Ctrl/⌘+Z` 同效）。结构改动统一走 `commitSlide()`：滤空段 → 首页正文同步 → 落库 → 重画
  - AI → **选风格 → 选时长 → 点「生成分镜脚本」**（`ensureStoryboard(true)`，重复点=重排）→ `renderShots()` 卡片（**漫画格 / 实拍插页**两种：漫画格描述/字幕可改；实拍插页带照片缩略图）→ 点「创 作」交给服务端队列：**先给每个出场人物出定妆图（已有就复用）→ 每格用自己的定妆图画出「第一秒」→ i2v 让这一格动起来**（`SEG_CONCURRENCY` 路并发，默认 6）→ **全部成功**才本地拼成**一条** mp4（分格边框 + 对白框字幕 + 转场 + BGM）。任一段失败标红可单段重试，补齐后自动重拼；没有残片（D-16）
  - ⚠️ 已经不用的老做法：**「抽上一格末帧当下一格首帧」**。并发时上一段还没出片，帧根本抽不到；而且上一格的误差会一段段累积。现在每格独立从定妆图派生，全片靠「同一张脸」连起来，不靠帧链
- **创作页布局：一屏能看完整条片**（页面一度长到 4800px，改到第 9 段要滚半天）
  - 分镜默认**一段一行**（`.shot-row`：勾选框 + 42×76 小图 + 段号/类型/状态签/名字 + 描述一行 + 字幕一行 + 「重出这一段」+「展开」）。
    点行 / 点描述 / 点小图 = 展开（`.shot.open`）：顶部整幅大图（`.shot-hero`，9:16 不裁切、能直接播）+ 出场/场景下拉 +
    可改的描述与字幕 + 「为什么这样分」。`expandedShots`（Set）记住哪些段展开着，`renderShots()` 每次回填；
    `markShotOutdated()` 会自动把刚改的那段展开（改完看不到「重出这一段」等于白改）
  - 列表头「全部展开 / 全部收起」只改视图：12 段从三屏多压到一屏半（约 1330px）
  - **人物 / 地方可折叠**：`.cast-fold` 两块各自收起（人物默认开、地方默认收 —— 地方常七八处、一摊就是三行，
    收起时留一行地名给你核对）。切换只改 class、**不重绘**，否则正在编辑的 `contenteditable` 会丢焦点
  - **风格区自动收起**：排好分镜后 `syncStyleFold()` 把它收成一行「日系动画 · 暖光日常 · 15 秒 · 换风格 ▾」；
    `styleFoldUser`（null=自动）记住用户手动展开过，别每次重画又收回去。还没排分镜时仍然是铺开的
  - 底部 `create-bar` 用 `position:sticky; bottom:10px`：滚到第 9 段也能直接点「创 作 / 拼成新的」
  - 进编辑态（`reeditWork()`）默认收起日记盒（`diaryOpen=false`）：改一版时关心的是分镜，不是那 500 字
  - ⚠️ 坑：窄屏（≤860px）`workbench` 变单列后，`.phone` 的 `position:sticky` 会一路浮在分镜上把它整块盖住。
    媒体查询要写 `.workbench .phone{position:static}` —— 那段 `@media` 在 `.phone` 规则**之前**，同权重会被后者覆盖
  - ⚠️ 坑：`.shot-mini` 必须保持 9:16 原比例。为了"塞满一行"改比例（或 cover 裁切）会让人误判画面，
    之前「缩略图看着像缆车」就是这么来的
- 风格网格：`STYLES` **3 档**（日系动画 / 3D卡通 / 绘本手绘），一行 3 格，**只在创作页的 AI 模式出现**。`currentStyle` 初值是 `''`（未选）；`recommendStyle()` 按日记关键词打分给出推荐，只挂「荐」角标、**不写进 `currentStyle`**，必须用户自己点。日系动画下面挂两个**光影包**（`#lightRow`：暖光日常 / 逆光青春），其它两档没有这一行
- 时长（10/15/30/60 秒）与风格同块，`#durRow`；`boardKey = 日期|风格|时长`，任一变化 → 主按钮变红「按新风格重新生成 ↺」
- 播放器：`#seekTrack` 真进度条，`timeupdate` 画填充、pointer 拖拽 seek、`#playBtn` 真播停；没出片时 `.novideo` 只显示不响应
- 创作页（AI）顶部「日记与照片」：`renderDiaryEdit()` 把 `BLOCKS` 渲染成紧凑块列表（照片行带「首帧」标签、每行右侧 ✕）。改字/加段/加照片/删段都走 `commitSlide()`，所以首页正文同步；收起状态记在 `diaryOpen`，收起时摘要后带第一句预览
- **人物区 + 地方区**（`#castBox`，`renderCastBox()`）：分镜列表**上方**独立一块，两块并排讲同一件事——
  这一片有谁、有哪几处。**明面上全是中文**（用户不该在这里读英文）：
  人物卡 = 定妆图缩略图 / 名字 / **性别 / 身份**（各自可点着改，以前是一整块只读文字）/
  出现几格（没用上写「未出场」）/ **中文简介 `note`**（这个人在这片子里是谁、做了什么）/
  「也叫 妈」（`aka`）/ 「出定妆图」/ 右上 ✕。
  英文外形折在「外形（英文，出片用）」里，默认收起 —— 它只影响出片，改它等于换人（缩略图作废）
- **地方卡**（`placeCard()`）：名字 / 出现几格 / **中文描述** / 「场景锚（英文，出片用）」（折起）。
  改描述 → 先调 `POST /api/scene/anchor` 按新描述重写锚，再 `markPlaceDirty()` 标脏；
  改锚同理；改名只影响显示。右上 ✕ `dropPlace()` 移出本片，用到它的格子退回「没定场景」
- **每格的「出场 / 场景」**（`shotMetaRow(s, i)`）：**两个都是下拉框**，里面列的就是开头那一份。
  人物是自定义 `<details>` 面板 + 复选框（原生 `select` 不能多选，`multiple` 要按 Ctrl，手机没法用），
  最多 3 个，末尾「＋ 新建人物」；场景是原生 `select` + 末尾「＋ 加一个地方…」，
  **当前选中的那一处排在第一位**（展开第一眼就看到这一格现在在哪）。
- 分镜卡上**没有「换一句」**了：描述本来就点一下就能改，再放一个「从日记里另抽一句」
  既和它打架，也容易让人以为那是「重写」
- 联动是双向的：改一格 → `renderShots()` → `renderCastBox()` 重算「几格」并重绘开头；
  开头改名/加人 → 每格的下拉跟着变（都读 `CAST` / `PLACES` 这两个数组）
- ⚠️ 坑：下拉面板重画后会关掉（整张卡重建）。多选时很烦，所以 `toggleCast(i, id, keepOpen)`
  在重画后用 `reopenPick()` 把面板再拉开；`document` 捕获阶段监听负责「点外面收起」
- ⚠️ 坑：`details.close()` 在个别内核上不存在，抛异常会把监听整条打断（表现是「点外面收不起来」+ 红字），
  用 `d.open = false`
- **改了就作废**（`markShotOutdated(i, why)`）：换场景 / 换人 / 改描述 / 改外形 / 改场景锚 →
  `dirty=true` + **`frame=''`** + 状态「改了 · 重出这一段才会变」。以前只在「再改一版」里标脏，
  正常创作页改场景不标，点「创 作」后端看到有 `video` 就整段沿用 —— 这就是「改了场景没生效」。
  `applyJob()` 在一段成功后清 `dirty` 并取回后端重写过的 `prompt`，否则每次都会重做同一段、重复扣费
- 出片进度（`applyJob()`）：文案优先用后端 `stage`（并发时它自带「已完成 3/6」），**不重复拼数字**；
  再补一个 `jobElapsed()`「已用 1:24」—— 并发时进度会憋一阵再跳，时间在动才不像卡死。
  主按钮同时显示「做片中 3/6」（只对 `kind==='film'`，单段重出没有分母）
- 人物卡的 ✕「移出本片」（`dropCast()`）：只从这一片拿掉（作品快照不受影响），顺手清掉每格的
  `cast` 引用 —— 那一格会退成空镜；编辑态下把受影响的格标脏（人物锚变了，脸会变）
- 人物/场景随队列一起走：`jobBody()` 带 `characters` / `scenes`，`applyStoryboard()` 存回来源，
  「再改一版」从 `w.characters` / `w.scenes` 恢复（作品表 `assets` 列）。**不带就等于把脸丢了**
- ⚠️ 坑：`renderCastBox()` 有重绘签名（`castBoxSig`）。出片期间每 2.5 秒轮到一次 `renderShots`，
  没有签名的话人物卡反复重建，图片一闪一闪、正改到一半的输入框还会丢焦点
- `boardKey = 日期|风格|时长|contentSig()`：**内容指纹不能省**——分镜是照着某一版日记排的，改了字不重算就发现不了。`staleReason()` 返回 `day/style/dur/text`，按钮文案据此说人话
- 导航：`switchView(v)` 共六页（home / create / diary / entry / works / work）。三条路各有「记忆」：**创作页算「首页」这一路的下一层**（`homeTabSub`）、**播放页算「我的作品」的下一层**（`worksTabSub`）、**详情页算「日记本」的下一层**（`diaryTabSub`）。这三个变量只被「上一层」和「本层」赋值，去别的页不碰，所以点回某个 tab 能落回离开时那一层；已在最外层再点该 tab 才是退回列表。当前页由 `currentView` 记着
- 作品：一条作品 = 一次创作，**自带素材快照**（`snapDiary` 文字段落数组 / `snapPhotos` `[{src,name}]`），出片那一刻拷一份，之后改日记、删照片都不影响它。`id` 由前端生成（`w-…`），因为后端整表替换会重排 rowid。老作品没有快照 → `workMaterial()` 按当天日记现取，并挂「老作品 · 按当天日记现取」标签（不冒充快照）
- 播放页（`renderWorkPage`）：左 9:16 画框用**原生 `controls`**（要能全屏、长按保存，自己画的进度条做不到）；多镜时 `#workSegs` 出「第 N 镜」；右栏三块素材 + 元信息；底部 sticky 操作条。片子地址失效时 `onerror` 写「这段片子打不开了」，不留黑屏
- 作品页页头：`[成片方式] [分享] [删除]` 在 `.wk-head-acts`（右上角），底部 `.wk-bar` 只剩「重新编辑 →」。删除走 `askConfirm` → 从 `WORKS` 滤掉 → `saveWorks()` 整表推后端 → 回列表
- 分享（`openShareMenu`）：菜单**只有两项**——`保存到本地`（fetch → blob → `a[download]`）/ `用微信发给朋友`。后者先探 `navigator.canShare({files})`：支持就 `navigator.share()` 弹系统分享面板（面板里选微信 = 进微信「发送给」）；不支持就先把文件下下来，再弹「最后一步：发到微信」三步图（`showSaveGuide(reason, 'wechat')`，按 `pointer:coarse` 分手动/桌面）。**网页没有「直接打开微信联系人列表」的能力**，菜单底部常驻一句说明，不摆假按钮
- 日记详情页（`renderEntryPage`）：**读改合一**（D-14 / D-15）。正文按块渲染成一行行 `contenteditable`（`.en-p`），点进去就改，停下 0.4 秒自动落库并回显「改动已存」；**Enter 只在当前这一段里换一行**（软换行，不新起一段，见 V2-43）；每段右侧有删除按钮（hover 出现，删完 6 秒内可撤销）；照片行三个动作「看大图 / 换一张 / 删掉」，左上角「⠿」按住能上下拖到别的位置（键盘 ↑ ↓ 同效）；**页头的心情徽章就是按钮**，点开和首页同一个心情面板。下方「＋ 写一段」「＋ 加一张照片」，照片可直接拖进那块区域；顶部一行排版菜单（见下条）。底部三个动作——**去首页出片 →** / 改日期 / 删除这篇。改日期弹 `input[type=date]`（`max` = 今天），三条校验：格式 / 不能未来 / 目标那天不能已有日记；`moveEntry(from,to)` 块序列与心情一起搬，旧行 `DELETE`、新行 `PUT`。离开这一页时 `flushEntryEdit()` 会收尾：清空空段落、（字和图都清空且无心情的）整篇从日记本移除、并把首页正文按新内容重画
- 排版菜单（D-14）：`mountRichBar(容器, 取编辑器)` 挂两处——首页 `#homeTools`、详情页 `#entryTools`。按钮：B / I / U / S｜字号 5 档｜字体 5 种｜颜色 6 色｜表情 48 个｜清格式。实现走 `document.execCommand` + `styleWithCSS=true`（见 V2-40）；按钮必须在 `pointerdown` 里 `preventDefault()`，否则焦点被抢走、选区消失、命令落空
- 富文本的存法（D-14）：文字块多一个**可选** `rich` 字段（清洗过的 HTML），`value` 仍是纯文本，两者由 `setBlockRich()` 一次写入。字数、分镜、AI 提示词、作品快照、视频字幕全部只读 `value` —— `<b>` 不会被当成三个字。**排版不进成片**：服务端渲染按 `value` 出字，没有字体族可挑。渲染入口只有一个 `richHtmlOf(b)`，清洗白名单在 `cleanRichHtml()`（标签 10 个、样式 8 种，块级压 `<br>`，`url()` 一律砍）
- ⚠️ 坑：`serializeDiary()` 必须**递归**找照片胶囊。全选加粗时照片会被 `<span>` 包住，只遍历顶层就会把它当文字、把文件名存成正文（V2-41）
- ⚠️ 坑：`DIARIES[k]` 是 `BLOCKS[k]` 的影子，`readBlocks()` 在块序列缺失时会拿它派生。**每个写块的地方都要重算它**，否则清空的日记会被影子「复活」（V2-42）
- 批量删除（`picking` + `picked` 集合）：日记本「选择」进模式，底部浮条「已选 N 篇 / 全选 / 取消 / 删除这 N 篇」。删除走 `removeEntry()`：`BLOCKS` / `DIARIES` / `moodByDay` 三处一起清 + `SAVED.delete` + `DELETE /api/diary/{date}`
- 日记本的「增」：页头「＋ 写一篇」→ 回今天、光标落进正文；今天已有日记则提示「想记别的日子点日历挑一天」。日记本的键来源是 `entryKeys()`（`BLOCKS` + `moodByDay` + `SAVED` 三处合并再过滤 `hasEntry`），只遍历 `BLOCKS` 会漏掉「只有心情」的那天
- 照片：点「+ 加照片」/ 拖进日记区 / `Ctrl+V` 直接粘；行内胶囊节点（不显示原图），悬停出小预览，拖动时显示插入位置光标
- `API_BASE` 自动判断：`file://` 打开 → `127.0.0.1:8000`；同源 → 相对路径
- `REAL_MODE` + 顶栏 `.api-pill` 状态灯：绿 = 后端在线，可真实生成
- ⚠️ 坑：`.workbench` 栅格列必须用 `minmax(0,1fr)` 而非 `1fr`，否则轮播卡片会把页面撑宽。**同样的坑在日历上又踩了一次**：`.days` 用 `repeat(7,1fr)` 时，每格 31px 小圆的最小宽度把 7 列撑到 295px（容器只有 250px），最右一列被裁、十月 31 号点不到。等分网格一律 `repeat(n,minmax(0,1fr))`，表头和网格用同一套 `gap`（V2-31）
- ⚠️ 坑：照片区代码在 `API_BASE` 声明之前执行，拼图片地址必须用 `photoSrc()`，不能直接用 `API_BASE`（TDZ）
- ⚠️ 坑：**初始化调用链上的工具函数一律用 `function` 声明**。`refreshStaleChip() → updatePreviewCaption() → fmtSec()` 这条路踩过一次 `const` 箭头函数的死区，表现是「全站按钮失效」（V2-23）
- ⚠️ 坑：小字号中文标签别用 `font-weight:700`。主字体幼圆只有一档字重，加粗是浏览器合成的，13px 下会出现「一片深一片浅」（V2-26）
- ⚠️ 坑：分镜是手动生成的，**跨天必须显式清 `SHOTS`**。以前 `openCreate()` 进页自动重排顺手兜了跨天/跨风格/空日记三条底，改成手动后没人兜（V2-27）
- ⚠️ 坑：新加的空段落带 `draft:true`，**只在内存里**。它的 value 本来就是 `''`，所以 blur 时的判空必须排在「值没变就 return」之前，否则空白卡片永远收不起来（V2-28）
- ⚠️ 坑：**两个视图不能同时渲染同一份草稿**。`syncSlideViews()` 以前无条件画分屏、AI 模式再补画日记区，两份草稿各有一个 `setTimeout` 去 `focus()`，后一个顶掉前一个 → `blur` → 命中「空白草稿」→ 刚加的段落被自己删掉。真浏览器没炸只因为另一份在 `display:none` 里（V2-29）
- ⚠️ 坑：创作页加照片**不要**复用首页的 `insertPhotoNode()`。那个函数按 `savedRange` 插进 `#diaryText`，在创作页焦点不在正文里，会插到上次的光标位置。走 `photoTarget='create'` 分支 push 到块末尾
- ⚠️ 坑：主操作按钮不要放 `position:sticky; bottom:0` 的浮条，会压住最后一屏的按钮（V2-24）
- ⚠️ 坑：**新增 DOM id 前先 `grep` 一遍**。批量操作条的 id 一开始写成 `pickBar`，跟日历「本月已拾起」的进度条 `<i id="pickBar">` 撞了，`getElementById` 永远只返回先出现的那个 → 浮条永远不出现。jsdom 里同样的骗局：断言「底部条出现」量到的是进度条，照样通过（V2-34）
- ⚠️ 坑：`contenteditable` 没有 `setSelectionRange`（真浏览器也没有），放光标要用 `Range + Selection`（V2-35）
- ⚠️ 坑：全局 `window.addEventListener('error', ..., true)` 会收到 `<img>/<video>` 的资源错误（有 `target`、没 `message`），不排除的话红条会写「页面脚本出错: undefined」（V2-36）
- ⚠️ 坑：`blocksOf()` 只要被看一眼就会写下 `BLOCKS[day] = []`。存盘前用 `pruneEmptyDays()` 扫掉「没字没图没心情」的日子，否则服务端会攒空日记；「删到空」要改走 `DELETE` 而不是 `PUT` 一行空记录（V2-37）

## 自测：创作页走查（`backend/tests/qa_creation.py`）

    cd backend && ./.venv/Scripts/python.exe tests/qa_creation.py          # 365 项，全打桩，0 元
    ./.venv/Scripts/python.exe tests/qa_creation.py edit bulk scene        # 只跑几组

按「用户会把创作页怎么用」写的用例：新片全流程、任务进度、编辑旧片、改性别、
性别兜底、改分镜描述/字幕、改场景/换场景、批量重出、接口失败、加人/删人、加地点/删地点、
空日记、单段、照片段、退出编辑、格内加人、换风格/改时长、改名、照片重做、没外形的人、
刷新后恢复任务、幻灯片模式、**字幕三组**（`caption_ui` / `caption_payload` / `caption_auto`）、
**`cast_leak`**（换天/换模式不许把上一片的人物与地方带过来）、
**`ai_materials`**（AI 日记区的加视频/加录音/说一段 + 拖手柄换顺序）。
每条断言打一行 PASS/FAIL，末尾汇总。

两个约定（重要，不然会写出「假通过」的用例）：

- `/api/data` 也要自己给：它才是日记和作品的来源。只种 localStorage 会被启动同步覆盖；
  同时 `PUT /api/diary`、`PUT /api/works` 一律回 ok，**避免写坏真库**
- 等「有没有调用某接口」时用 `pg.wait_for_timeout`，不要用 `time.sleep`：
  Playwright 同步 API 只在调它的方法时派发事件，光 sleep 读到的 `calls` 是旧值
  （这个坑一度让我把三个正常功能误判成 bug）

## 字幕：一段多条（v2.1）

一段的说明文字是 `shots[i].captions`，结构是 `[{text, manual}]`，**一条一行、每行 ≤14 字**。

- 老作品只有 `caption`（单条字符串）：读时当成一条，**不做数据迁移**；写时 `caption` 同步成第一条非空。
- 出片载荷同时带 `caption` 与 `captions`；后端 `captions` 为空就退回 `caption`。
- 渲染：一镜生成 N 张透明图，按 `enable='gte(t,a)*lt(t,b)'` 依次叠上去（`render.cap_windows` 按字数比例分时间，每条 ≥1.4 秒）。
  用 `gte/lt` 不用 `between` —— `between` 是闭区间，交界那一帧两句话会叠在一起。
- 气泡**底边锚定**：换字幕时向上长，画面不跳。
- 改字幕**不产生任何视频生成请求**；重出视频**不碰字幕**。

⚠️ 两个坑（V2-80 / V2-81）：
- 文字放不下只能缩字号/拆行，**永不截断**（原来是 `wrap_text(...)[:3]`，30 字直接少半句）。
- `renderShots()` 重画会拆掉聚焦的输入框，浏览器**同步派发 blur**，旧输入框会把旧值写回 ——
  用重画代数 `capEpoch` 丢弃上一代的提交。`isConnected` 拦不住。

## 自测：首页与日记本走查（`backend/tests/qa_home.py`）

    ./.venv/Scripts/python.exe tests/qa_home.py              # 202 项，全打桩，0 元
    ./.venv/Scripts/python.exe tests/qa_home.py home_save entry_move   # 只跑几组

19 组：首页基线（日历/今天红圈/未来月禁用/进度/绿点/最近倒序/去年今天）、翻月、点日期与回今天、
未来日期拦截、最近列表跳转、草稿→保存→刷新仍在、双击标心情、首页加粗与照片胶囊、顶栏前后一天、
空日记不许进创作；日记本列表与空态、详情页改字/加段/删段撤销/加粗/加删照片、改日期（撞车与未来）、
单篇删除、批量勾选与全选、写一篇、清空所有段落（有心情则保留）、430px 窄屏溢出、320 字长文截断、跨年翻月。

三条约定（都是这轮踩出来的）：

- **每组开始前重算「今天」**：一轮跑十几分钟，跨过午夜后页面读新的一天、脚本还拿旧的，
  「昨天/未来」断言会集体假失败（那轮 16 项红，全是假失败）
- **点卡片一律用 `.d-card:not(.empty)`**：列表最后一张是「+ 还有没记的日子？」功能卡，
  点它等于回首页，后面所有断言都会错位
- 保存后立刻刷新的用例（`save_reload`）是回归 V2-71 的：按钮写着「已保存」时，
  PUT 必须已经发出，不能还挂在 700ms 防抖上

## 地址栏深链（播放页 / 日记详情页）

| 地址 | 落在哪 |
|---|---|
| `#/work/<作品 id>` | 我的作品 · 播放页（第 1 镜） |
| `#/entry/2026-11-29` | 日记本 · 某一篇 |

- 只有这两层写地址；其余视图一律清掉 hash。否则「从详情页点回列表」之后按后退，
  又会被弹回详情页，人会以为按钮坏了
- **列表 → 详情**：`location.hash = ...`，留一条历史 → 浏览器后退 = 回列表
- **详情 → 上层**：`replaceState` 清空，后退不会再被拉回来
- **详情 → 详情**（改日期换了 key）：`replaceState` 换新地址，刷新停在搬过去那天
- 失效链接不白屏：落到上一层列表，提示「这条作品 / 这篇日记已经不在了」，并清掉地址
- 恢复排在 `syncFromServer()` **之后**：早于同步，本地缓存里没有就被误判成「不存在」（V2-78）
- `switchView()` 末尾写 hash 前复核 `currentView === v`：渲染兜底会切到别的视图，
  不复核就会把失效地址又写回去（V2-77）
- `file://` 下 `replaceState` 可能被禁，已包 try/catch 退化成直接改 hash

## 自测：作品页与分享走查（`backend/tests/qa_works.py`）

    ./.venv/Scripts/python.exe tests/qa_works.py             # 198 项，全打桩，0 元
    ./.venv/Scripts/python.exe tests/qa_works.py share_native media_clean   # 只跑几组

24 组：空态、列表卡（版式/徽章/版本/镜数/原日记已删除）、播放页（快照/照片原图/元信息/多镜切换/幻灯片屏数）、
没留下片子、片子 404、删除（取消/确认/删最后一条）、**删完立刻刷新不复活**、重新编辑（带段/+1 版/老作品不残留）、
分享菜单、保存到本地、**下载失败给引导**、不能分享文件的浏览器、能系统分享、用户取消、分享抛错、
媒体占用与清理（含**清理失败**）、导航记忆、430px、老作品补 id、**快照冻结**（改日记不影响作品素材）、
**深链**（冷启动 `#/work/<id>` 与 `#/entry/<date>`、失效链接落到列表、改日期地址跟着换、页内改地址切页）。

三条约定：

- 片子要用 `media/clips` 里最小的真实 mp4 喂给 `**/media/qa/**`，`<video>` 才真能解码，
  「正常播放」和「打不开了」才区分得开；拿假字节会一直触发 `onerror`
- **能力探测分支不要写死**：Windows 版 Edge 的 `navigator.canShare({files})` 是 `true`，
  想测「不能分享」的降级路径必须 `add_init_script` 显式打桩
- 桩要**逐接口**实现并记录请求体；兜底 `{"ok":true}` 只给不关心的接口。
  漏了 `/api/diary` 的 PUT，会让「改动自动保存」的断言拿到空列表（V2-76）

## 自测：其余九份走查（八份打桩 ¥0 + 一份纯逻辑）

```bash
cd backend
./.venv/Scripts/python.exe tests/qa_book.py            # 29 项  日记本搜索
./.venv/Scripts/python.exe tests/qa_share.py           # 23 项  分享口令 + 局域网 https 录音
./.venv/Scripts/python.exe tests/qa_stop.py            # 12 项  「停止制作」
./.venv/Scripts/python.exe tests/qa_queue.py           # 26 项  制作队列页：停止 / 重试 / 移除记录 / 看成片
./.venv/Scripts/python.exe tests/qa_queue2.py          # 33 项  队列与创作页的边界：旧任务不锁新页 / 重出回创作页 / 幻灯片进队列
./.venv/Scripts/python.exe tests/qa_pipeline.py        # 17 项  出片编排（纯逻辑）
./.venv/Scripts/python.exe tests/qa_t2i_fallback.py    # 19 项  生图模型兜底链（纯逻辑）
./.venv/Scripts/python.exe tests/qa_reseg_parallel.py  # 16 项  批量重出并发 + 取消（纯逻辑）
./.venv/Scripts/python.exe tests/test_concurrency.py   # 18 项  并发写库 / 队列重试 / 首帧复用（纯逻辑）
```

- **后四份不开浏览器**、不打网络，几秒跑完；改后端时先跑它们，再跑要浏览器的
- `qa_share` 是唯一**要真后端 + 真证书**的：验证「口令真能登录」与「http 下弹说明框 / https 下能开录」
- 脚本从任何目录运行都可以（自己把 backend 根塞进 `sys.path`），但**要先起服务**：

      cd backend && ./.venv/Scripts/python.exe server.py

**新增走查的三条硬规矩**：

1. 一律 `from tests.harness import ok, run`，不要再复制一份 `main()`（V2-100：骨架复制六份，加个参数要改六处）
2. 组名写错会报错并列出可选组 —— 以前写错会「跑 0 组、0 项 0 失败」**静默通过**
3. 输入自己造、日期相对今天：`work_fixture()` / `past_day(n)` / 会翻月的 `daycell()`
   （V2-99：拿真库作品当样本，库里形态一变整组假红）

## 待办 / 可继续的方向

- ~~完整真实链路没整跑过一遍~~：已跑通 —— 真实分镜 + 定妆图 + 逐段 i2v + 拼接，成片
  `media/films/28c12a6e3f574e1fb3d3.mp4`（28.5 秒 6 镜，六机位人脸一致）
- **跨片子的一致性没有了**（这是删库的直接代价）：同一个人今天这部和明天那部是两张脸。
  如果以后要「还是那个人」，正确的做法不是把库加回来，而是让用户从**老作品**里挑一张定妆图当参考
  —— 数据已经在作品快照里了，只差一个「从作品里选脸」的入口
- 归并只看名字键，不做语义判断：「我妈」和「母亲」会被当成两个人（各出一张定妆图）。
  真要做就得让模型在分镜时顺带输出一个 `same_as` 指向，目前没有
- 手动加的人/地方要**多花一次 LLM**（写外形/写锚）。断网或 Key 无效时加不了，只能改现有条目的文字
- 多人同框的相似度没量化：单人是实测过的（六机位一致），两人靠「两张定妆图 + 一句 order 说明」，
  次人容易画得不太像 —— 要看模型对多图输入的接受度（`t2i_submit` 里已做 400 降级兜底）
- 照片→动画风格（图生图）还没接：照片格刻意保真（相纸边框实拍插页）；要「整条都漫画化」需先接图生图，但人脸会走样
- 出片已经是**并发**的（`SEG_CONCURRENCY=6`，12 段实测约 7.5 分钟，串行要一小时）。代价是**限流来自生图**：
  `T2I_CONCURRENCY=2` + 2/4/8/16 秒指数退避，再往上提并发只会换来成片慢、钱照花
- 改日记日期不联动作品的日期：作品记的是「出片那一刻」，挪了日记它仍写原日期（快照语义，要不要改还没定）
- ~~media 文件夹的视频没有清理机制~~：D-17 已解决 —— `media.py` 按内容命名 + 引用集合 GC，回收站 `.trash-media/`；作品页有「清理」按钮，只收没人引用的文件
- 回收站不会自动清：`media.purge_trash(7)` 写好了但没挂定时器（不想让程序自己删东西）；要清得显式调 `POST /api/media/gc?purge_trash_days=7`（删超 7 天的）或 `?purge_all=true`（全清，`dry_run=true` 时不生效）
- **草稿没有清理入口**：写了半篇没保存就再也不回来的那种，内容会一直留在 `sgj_blocks` 里（日记本看不到、日历没标记、只有点回那天才出现）；暂时没有「丢弃草稿」的操作
- **排版只活在界面上**：日记里的粗体/字号/字体不会进视频和幻灯片（服务端用 PIL 画字，没有字体族）。如果答辩要展示「排版进成片」，得先给 `render.py` 装字体并支持行内样式
- **详情页的拖拽只在「行之间」**：照片能拖到任意两段之间，不能拖进某一段的文字流里（块序列模型下，照片本来就是独立一行）
- 表情只有 48 个固定项，没有「最近用过」，面板超过 198px 高要滚动
- 微信分享依赖 `navigator.share`：桌面 Chrome 只能「下载 + 拖进聊天框」，真机微信面板没条件实测
- 打包成桌面应用 / 小程序的可能性

## 相关文档（同批交付）

- `拾光机_方案文档.md`：架构 / 算法 / prompt / 两周排期
- `拾光机_JTBD需求分析.md`：JTBD 需求分析
- `发圈配乐官_方案文档.md`：早期方案（已合并进拾光机）
