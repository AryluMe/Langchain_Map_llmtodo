# 武汉街溜子（AI版）

武汉街溜子是一款面向武汉城市生活方式的智能扫街与出行助手。应用使用 Flask + LangChain 驱动 DeepSeek 大模型，结合高德地图公交/驾车/步行/骑行路线、实时天气路况，并通过 MCP 缓存减少重复请求。全新的 Apple 风格前端支持自然语言对话、地图动画、常用地点收藏与 AI 流式反馈。

## 功能亮点
- **DeepSeek 智能解析**：使用 `deepseek-chat (v3.1)` 模型理解自然语言需求，自动补全起终点、偏好与出发时间，并给出中文推荐、注意事项和建议出发时间。
- **多模态路线规划**：统一展示公交/地铁、驾车、步行、骑行方案，显示时长、距离、费用、换乘信息及关键节点，点击即可在地图中动态预览。
- **实时洞察与情境推荐**：后端聚合高德天气、路况并生成中文摘要传递给 LLM；前端实时展示情况，并在 AI 建议中结合天气/拥堵给出解释。
- **常用地点与地图交互**：支持点击地图快速标记目的地、收藏地点（自动补充经纬度）、一键定位和起终点切换。
- **多轮记忆与 MCP 缓存**：会话按 `session_id` 记住用户最近的起点、终点和偏好；命中缓存时即时响应并注明“来自缓存”。
- **可选 Playwright Fallback**：若高德文本搜索无法解析地名，可启用 Playwright 进行页面兜底抓取（默认关闭）。

## 环境配置
在项目根目录创建 `.env` 或通过系统环境变量提供配置：

```
# 高德 WebService Key（必填）
AMAP_API_KEY=你的高德web服务key
AMAP_CITY=Wuhan
AMAP_EXTENSIONS=all

# DeepSeek / LangChain 模型
DEEPSEEK_API_KEY=你的deepseek_api_key
LANGCHAIN_MODEL_NAME=deepseek-chat
LANGCHAIN_TEMPERATURE=0.0
LANGCHAIN_MAX_TOKENS=512

# 默认地点与对话记忆
DEFAULT_HOME_LABEL=家
DEFAULT_HOME_ADDRESS=武汉天地
DEFAULT_HOME_LNGLAT=114.309000,30.605000
DIALOG_HISTORY_LIMIT=10

# MCP 缓存
MCP_ENABLED=true
MCP_TTL_SECONDS=3600
MCP_MAX_ENTRIES=128
```

前端使用高德 JavaScript Key，在 `frontend/index.html` 中替换：

```
<script src="https://webapi.amap.com/maps?v=2.0&key=请替换为你的JS Key&plugin=AMap.PlaceSearch,AMap.AutoComplete,AMap.Geocoder,AMap.MoveAnimation"></script>
```

如果需要开启 Playwright 兜底，请额外安装 `playwright` 并执行 `playwright install chromium`，同时通过环境变量 `INSIGHTS_ENABLE_SEARCH_FALLBACK=true` 打开功能。

## 安装与运行
1. 安装依赖：`pip install -r requirements.txt`
2. 启动后端：`python -m backend.app`
3. 前端：直接打开 `frontend/index.html`，或使用任意静态服务器托管（同源访问时无需修改配置）。
4. 浏览器会自动生成 `session_id` 用于多轮对话记忆。

### API 一览
- `GET /healthz`：健康检测。
- `GET /config_status`：查看关键配置是否就绪（不返回敏感值）。
- `POST /query_route`：提交智能路线请求，参数包括：
  - `query`：自然语言描述（可为空，需提供起点终点）。
  - `origin` / `destination`：显式起终点（可选）。
  - `session_id`：会话标识，用于上下文记忆。
  - `preferences`：偏好字典，例如 `{ "preference": "fastest", "notes": "雨天优先地铁" }`。
  - `force_refresh`：是否绕过缓存重新请求。

## 前端操作指南
- **自然语言输入**：如“明早 8 点从家去武汉大学，少换乘”，或直接填写起终点、偏好与备注。
- **地图操作**：点击地图任意位置可快速填充终点；路线绘制后可播放蓝色动态动画，查看换乘关键节点。
- **AI 建议**：AI 面板会逐条流式呈现 DeepSeek 推荐，点击标签即可聚焦对应路线。
- **常用地点**：保存地点时会自动补全经纬度，后续可一键设为起终点或在地图中定位。

## 依赖说明
- Python 依赖见 `requirements.txt`（已移除 OpenAI 相关包，默认使用 `langchain-deepseek`）。
- Playwright 为可选依赖，仅在需要网页兜底搜索时安装。
- 前端无打包步骤，直接使用原生 HTML/CSS/JS。

## 许可
项目用于演示与内部测试。正式部署前请遵守高德地图、DeepSeek 以及其他外部服务的使用条款，并妥善保管 API Key。
