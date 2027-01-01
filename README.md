# ClipSpeak · 刷英 每日英语 Feed

这个仓库为 Android 应用 **ClipSpeak · 刷英** 自动发布每日英语听力 feed。应用本身在另一个项目中；这里只负责生成并公开 `feed.json`。

## Feed 地址

仓库是公开的，应用可以直接读取：

https://raw.githubusercontent.com/R1chard-X1n/clipspeak-feed/main/feed.json

无需登录，也不需要开启 GitHub Pages。已安装的应用会继续读取这个地址，不需要重新安装。

## 每日更新

GitHub Actions 工作流 [`.github/workflows/daily-feed.yml`](.github/workflows/daily-feed.yml) 会：

- 每天 **00:15（中国标准时间）** 自动运行一次
- 也可以在 GitHub 上手动运行

如果新内容生成成功，并且 `feed.json` 有变化，工作流会把更新后的 `feed.json` 和 [`feed-history.json`](feed-history.json) 一起提交回 `main`。`feed-history.json` 记录最近已经发布过的视频，避免连续几天重复同一批片段。生成结果必须通过 [`scripts/check_feed.py`](scripts/check_feed.py) 的兼容性检查，才会写回仓库。

定时触发有时会因 GitHub Actions 排队而延迟，以 Actions 中实际运行结果与 feed 的 `generatedAt` 为准。

## 如何手动运行

1. 打开仓库的 **Actions** 页面：  
   https://github.com/R1chard-X1n/clipspeak-feed/actions
2. 选择 **Daily ClipSpeak feed**
3. 点击 **Run workflow**
4. 分支选 `main`，再确认运行

本地也可以生成：

```bash
python3 -m pip install -r requirements.txt
python3 scripts/generate_feed.py
python3 scripts/check_feed.py feed.json
```

如果只需要把已有 `feed.json` 转成当前应用契约、而不更换视频：

```bash
python3 scripts/generate_feed.py --convert-existing
```

脚本只保存视频链接、标题和字幕/讲稿文本，不会下载或提交视频、音频文件。

## 主题

每个主题大约 3 条短片段，优先选择口语清楚、适合跟听跟读的公开英文视频：

1. `ai`：`AI 与前沿科技`
2. `gadgets`：`数码与效率工具`
3. `culture`：`音乐 / 影视 / 流行文化`
4. `games`：`游戏与二次元`
5. `daily`：`日常口语与趣味科普`
6. `sports`：`足球篮球运动`

`topic` 字段优先使用上面的短 ID。已安装应用也识别对应的中文主题名。

## JSON 结构

完整 JSON Schema 见 [`schema/feed.schema.json`](schema/feed.schema.json)。当前 feed 面向已安装的 Android 应用，字段如下：

```json
{
  "version": 1,
  "generatedAt": "2026-12-29T18:13:54Z",
  "updatedAt": "2026-12-29T18:13:54Z",
  "clips": [
    {
      "id": "qdA2RsUHUFA-12",
      "topic": "ai",
      "title": "Example title",
      "titleZh": "示例标题",
      "youtubeId": "qdA2RsUHUFA",
      "youtubeUrl": "https://www.youtube.com/watch?v=qdA2RsUHUFA",
      "startSec": 12,
      "endSec": 83,
      "durationSec": 71,
      "source": "TED",
      "transcript": [
        {
          "startMs": 0,
          "endMs": 4200,
          "en": "Example English sentence.",
          "zh": "示例英文句子。"
        }
      ],
      "expressions": [
        {
          "id": "qdA2RsUHUFA-12-expr-1",
          "phrase": "example sentence",
          "meaningZh": "示例表达",
          "exampleEn": "Example English sentence.",
          "exampleZh": "示例英文句子。",
          "tip": "把 “example sentence” 放回原句里跟读，注意连读和重音。"
        }
      ],
      "shadowingTarget": "Example English sentence."
    }
  ]
}
```

字段说明：

- `version`：整数契约版本，当前为 `1`
- `generatedAt`：本次 feed 的 UTC 生成时间
- `updatedAt`：兼容旧读取方的 UTC 时间戳
- `clips[].id`：片段 ID
- `clips[].topic`：六个主题短 ID 之一
- `clips[].title` / `titleZh`：英文标题和中文标题
- `clips[].youtubeId` / `youtubeUrl`：YouTube 视频
- `clips[].startSec` / `endSec`：原视频中的整数起止秒。开始秒向下取整，结束秒向上取整，保证整数窗口覆盖原片段
- `clips[].durationSec`：片段长度，等于 `endSec - startSec`
- `clips[].source`：来源名称，例如频道名
- `clips[].transcript[]`：`startMs` / `endMs` 是相对**当前片段开头**的整数毫秒，不是原视频的绝对秒数
- `clips[].expressions[]`：重点表达，包含 `id`、`phrase`、`meaningZh`、`exampleEn`、`exampleZh`、`tip`
- `clips[].shadowingTarget`：一句纯英文跟读句子

字幕时间会按取整后的 `startSec` 重新计算：`(originalSeconds - startSec) * 1000`。这样应用从整数秒开始播放时，字幕仍能对齐。

YouTube 自动字幕经常出现时间重叠：后一句已经开始，前一句还停留在屏幕上。生成脚本会保留每句原来的开始时间，并把前一句的结束时间收到下一句开始处，这样字幕仍与原视频同步，也不会因为重叠被判定为乱序。单条不合格片段会被跳过，不会让整天的更新失败。

## YouTube 限制

脚本会先搜索公开英文 YouTube 视频，再下载字幕文本。YouTube 经常拦截云服务器和 GitHub Actions 运行器，返回 “Sign in to confirm you’re not a bot”。

遇到这种情况时：

- 工作流**不会假装抓取成功**
- 会在日志里明确写出拦截或失败原因
- **保留上一份可用的 `feed.json`**，避免把坏数据推到 `main`
- 如果上一份 feed 仍是旧字段，生成失败时会先把它转换成当前应用契约再保留
- 如果 YouTube 字幕不可用，但能从对应视频的公开讲稿（例如 TED）拿到带时间戳的英文文本，脚本会用这些讲稿生成 feed，并在日志中说明。这些 fallback 片段也会写成同一套兼容字段

如果某次运行既拿不到 YouTube 字幕，也凑不够每个主题的最少片段，任务会失败，旧 feed 继续可用。

每日更新会优先选择尚未发布过的相关视频。YouTube 搜索会轮换查询并偏向较新的结果；如果字幕被拦截，脚本会从 TED 公开讲稿里继续挑选更新、且未出现在最近 feed 中的演讲，而不是重复固定的旧列表。

备用 TED 来源会按各来源的新近顺序交错扫描、全局去除重复候选。通常每个主题扫描最多 18 个候选；只有仍未达到至少两条时才继续，最多 54 个候选。任何来源无法获取或候选不可用时会记录日志并检查其他候选。不会降低每主题最低数量要求或将最近发布过的视频冒充新内容。
