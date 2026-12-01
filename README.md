# 彩色标记生词自动提取与词义整理工具

用红/蓝/绿等**非黑色彩色笔**在纸质试卷或文章上给生词画横线或圈圈，拍照后自动提取被标记的英文生词，通过**本地 ECDICT 词库优先 + 在线回退**查询释义，按阅读顺序生成 `生词本.txt`。

## 快速上手（3 步开用）

### 第 1 步：配置视觉识别后端
复制 `.env.example` 为 `.env`：

* **方式 A（推荐，云端高精度）**：使用阿里云百炼
  1. 登录阿里云百炼控制台获取 API Key；
  2. 在 `.env` 中保持 `PROVIDER=bailian`，填入 `DASHSCOPE_API_KEY=...`。
* **方式 B（纯离线，用本机 RTX 4060）**：使用 Ollama
  1. 安装并启动 Ollama，拉取视觉模型：`ollama pull qwen2.5vl:7b`；
  2. 在 `.env` 中将 `PROVIDER=bailian` 改为 `PROVIDER=ollama`。

### 第 2 步：运行提取
* **图形界面（最推荐）**：双击 **`启动图形界面.bat`**（或在终端运行 `uv run vocab-gui`），在窗口里直接选图、预览照片、配置 API Key / 切换本地 Ollama、查看并导出 `生词本.txt`。
* **拖放快捷方式**：直接把拍好的试卷照片（支持多张）**拖放到 `拖入图片生成生词本.bat`** 上，处理完会在照片同目录自动生成 `生词本.txt`。
* **命令行方式**：
  ```powershell
  # 单张或多张照片
  uv run vocab-extract page1.jpg page2.jpg

  # 整个文件夹
  uv run vocab-extract ./exam_photos -o 我的生词本.txt

  # 临时指定使用本机 Ollama 离线模式（且查词不联网）
  uv run vocab-extract page1.jpg --provider ollama --offline
  ```

### 本地词库说明
项目已内置初始化 **ECDICT 完整版 SQLite（77 万词条 + 45.6 万条词形变化反查映射）**，保存在 `data/ecdict.db`，查词毫秒级响应、完全离线可用。如需重新下载初始化，可运行：
```powershell
uv run vocab-setup-dict
```

## 拍照小贴士（提高准确率）
* 尽量用**鲜艳的红笔、蓝笔、绿笔或荧光笔**，避开深灰/黑笔；
* 手机正对纸面拍摄，避免严重反光和阴影；
* 画圈或下划线尽量不要把字母完全涂死（如果压到字母，程序会自动把存疑词列入末尾的 `【待确认列表】`）。
