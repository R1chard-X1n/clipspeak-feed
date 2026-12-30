# ClipSpeak · 刷英 每日英语 Feed

这个仓库为 Android 应用 **ClipSpeak · 刷英** 自动发布每日英语听力 feed。应用本身在另一个项目中；这里只负责生成并公开 `feed.json`。

## Feed 地址

仓库是公开的，应用可以直接读取：

https://raw.githubusercontent.com/R1chard-X1n/clipspeak-feed/main/feed.json

无需登录，也不需要开启 GitHub Pages。

## 每日更新

GitHub Actions 工作流 [`.github/workflows/daily-feed.yml`](.github/workflows/daily-feed.yml) 会：

- 每天 **00:15（中国标准时间）** 自动运行一次
- 也可以在 GitHub 上手动运行

如果新内容生成成功，并且 `feed.json` 有变化，工作流会把更新提交回 `main`。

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
```

脚本只保存视频链接、标题和字幕/讲稿文本，不会下载或提交视频、音频文件。

## 主题

每个主题大约 3 条短片段，优先选择口语清楚、适合跟听跟读的公开英文视频：

1. `AI 与前沿科技`
2. `数码与效率工具`
3. `音乐 / 影视 / 流行文化`
4. `游戏与二次元`
5. `日常口语与趣味科普`
6. `足球篮球运动`

`topic` 字段使用上面这些中文名称，必须完全一致。

## JSON 结构

当前 Android 项目的 `assets/starter_feed.json` 不在这个仓库里，所以这里使用下面这份固定结构。完整 JSON Schema 见 [`schema/feed.schema.json`](schema/feed.schema.json)。

```json
{
  "updatedAt": "2026-12-29T16:15:00Z",
  "clips": [
    {
      "id": "qdA2RsUHUFA-12",
      "topic": "AI 与前沿科技",
      "title": "Example title",
      "youtubeVideoId": "qdA2RsUHUFA",
      "youtubeUrl": "https://www.youtube.com/watch?v=qdA2RsUHUFA",
      "startSeconds": 12.0,
      "endSeconds": 82.4,
      "transcript": [
        {
          "start": 12.0,
          "end": 16.2,
          "en": "Example English sentence.",
          "zh": "示例英文句子。"
        }
      ],
      "expressions": [
        {
          "en": "example sentence",
          "zh": "示例表达"
        }
      ],
      "shadowing": {
        "en": "Example English sentence.",
        "zh": "示例英文句子。"
      }
    }
  ]
}
```

字段说明：

- `updatedAt`：本次 feed 的 UTC 生成时间
- `clips[].id`：片段 ID
- `clips[].topic`：六个主题之一
- `clips[].title`：视频标题
- `clips[].youtubeVideoId` / `youtubeUrl`：YouTube 视频
- `clips[].startSeconds` / `endSeconds`：建议练习的起止秒数
- `clips[].transcript[]`：带时间戳的中英字幕行
- `clips[].expressions[]`：1 到 2 个重点表达及中文注释
- `clips[].shadowing`：一句跟读句子及中文翻译

## YouTube 限制

脚本会先搜索公开英文 YouTube 视频，再下载字幕文本。YouTube 经常拦截云服务器和 GitHub Actions 运行器，返回 “Sign in to confirm you’re not a bot”。

遇到这种情况时：

- 工作流**不会假装抓取成功**
- 会在日志里明确写出拦截或失败原因
- **保留上一份可用的 `feed.json`**，避免把坏数据推到 `main`
- 如果 YouTube 字幕不可用，但能从对应视频的公开讲稿（例如 TED）拿到带时间戳的英文文本，脚本会用这些讲稿生成 feed，并在日志中说明

如果某次运行既拿不到 YouTube 字幕，也凑不够每个主题的最少片段，任务会失败，旧 feed 继续可用。
