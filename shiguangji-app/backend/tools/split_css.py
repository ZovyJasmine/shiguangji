# -*- coding: utf-8 -*-
"""
CSS 拆分：style.css → css/01..08（每份都是原文的**连续区间**）

为什么按「连续区间」切而不是按「层」重排：
  CSS 的层叠结果依赖**规则的先后顺序**。只要每一份文件都是原文件的连续片段、
  且 <link> 的引入顺序与切点顺序一致，拼接起来就是原文件本身 ——
  层叠结果在数学上不可能变化。按语义重排（把所有组件集中到一个文件）
  会打乱跨区段的先后关系，得多轮像素比对去兜，风险高得多。

用法：cd backend && ./.venv/Scripts/python.exe ../tools/split_css.py
（一次性脚本，拆完即可留档；以后改样式直接改 css/*.css）
"""
import io
from pathlib import Path

APP = Path("E:/agent_培训代码库/简历项目/拾光机_项目交接包/shiguangji-app")
SRC = APP / "style.css"
OUT = APP / "css"

# (文件名, 起始行, 结束行, 标题, 说明)
SEGS = [
    ("01-tokens.css", 1, 14, "设计变量",
     "颜色 / 圆角 / 边框 / 阴影 / 字体都在这里。改主题只动这一份。"),
    ("02-base.css", 15, 21, "基础重置与页面容器",
     "盒模型重置、body 默认、`.wrap` 宽度、`.hidden`、`main` 的 min-width。"),
    ("03-layout.css", 22, 138, "顶栏与主布局",
     "顶栏（品牌 / 日期导航 / 导航项 / 分享按钮）、左栏、日历 7 列网格、绿点与「去年今天」。"),
    ("04-home.css", 139, 300, "首页工作台",
     "日记编辑器、照片区、保存按钮、照片胶囊、配乐一行、音视频胶囊、「转字」、悬停预览、拖动光标、成片方式、"
     "AI 模式的日记与照片、风格网格、光影包、时长。"),
    ("05-create.css", 301, 569, "创作页",
     "风格网格（续）、时长、创作页的分镜卡与工具、拖拽、底部创作条、「停止制作」、"
     "手机壳预览、分镜脚本卡。"),
    ("06-pages.css", 570, 654, "独立页面：日记本 / 我的作品",
     "日记本列表与搜索、我的作品列表与封面裁切。"),
    ("07-dialogs.css", 655, 1091, "弹层与细节",
     "心情弹窗、播放进度条、形式勾选、API 状态灯、手机里的视频、每镜出片按钮、字幕编辑、"
     "播放页、选择模式、排版菜单、日记详情页、音视频块、口述弹窗、加内容区、改日期/删除确认、"
     "分享面板、录不了音的说明框。"),
    ("08-queue-cast.css", 1092, 1452, "出片队列 UI + 人物与场景区",
     "任务徽标、创作页编辑条、每段状态签与缩略图、勾选与批量条、风格摘要、分镜清单、"
     "悬浮进度胶囊、作品卡角标、媒体占用、人物卡与定妆图预览、性别/身份、简介、"
     "出场与场景一行、自定义下拉、地方清单、加人/加地点表单。"),
]

HEAD = """/* ============================================================
   {idx}/8 · {title}
   ------------------------------------------------------------
   {desc}

   ⚠️ 这 8 份文件的**引入顺序就是层叠顺序**（index.html 里按 01→08 引）。
   每一份都是原 style.css 的连续区间（2026-12-01 拆分），所以拆分不改变
   任何一条规则的前后关系。要调整顺序/合并文件，先跑：

       cd backend && ./.venv/Scripts/python.exe tools/css_snapshot.py

   采基线 → 改 → 再采 → --diff 比对（截图逐像素 + 全量 computed style）。
   ============================================================ */

"""


def main() -> None:
    lines = io.open(SRC, encoding="utf-8").read().splitlines(keepends=True)
    total = len(lines)
    OUT.mkdir(exist_ok=True)

    for i, (name, a, b, title, desc) in enumerate(SEGS, start=1):
        body = "".join(lines[a - 1:b])
        head = HEAD.format(idx=i, title=title, desc=desc)
        text = head + body
        if not text.endswith("\n"):
            text += "\n"
        io.open(OUT / name, "w", encoding="utf-8", newline="\n").write(text)
        print("%-20s 行 %4d-%-4d  %6d 字节" % (name, a, b, len(text.encode())))

    # 校验：8 份拼起来必须与原文（去掉 1-14 的旧头，用新头替代）逐字节等长于规则部分
    joined = "".join("".join(lines[a - 1:b]) for _, a, b, _, _ in SEGS)
    assert joined == "".join(lines), "切点没覆盖全文！"
    print("\n覆盖校验通过：%d 行全部归入 8 份文件，无遗漏、无重复" % total)


if __name__ == "__main__":
    main()
