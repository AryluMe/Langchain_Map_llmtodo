# 武汉街溜子

武汉街溜子是一款面向武汉城市生活方式的出行与扫街助手。  
应用由后端服务驱动，结合高德地图的公交/驾车/步行/骑行路线、实时天气与路况，并通过缓存减少重复请求。前端采用简洁现代的设计风格，支持自然语言输入、地图动画、常用地点收藏与实时反馈，旨在让出行更加便捷直观。

## 功能亮点
- **智能解析与建议**：理解自然语言或结构化输入，自动补全起终点、偏好与出发时间，并给出中文化推荐、注意事项和建议出发时间。
- **多模态路线规划**：统一展示公交/地铁、驾车、步行、骑行方案，显示时长、距离、费用、换乘信息及关键节点，点击即可在地图中动态预览。
- **实时洞察与情境推荐**：后端聚合高德天气与路况并生成摘要供系统使用；前端实时展示情况，并在建议中结合天气/拥堵给出解释。
- **常用地点与地图交互**：支持点击地图快速标记目的地、收藏地点（自动补充经纬度）、一键定位和起终点切换。
- **会话记忆与缓存**：会话按 `session_id` 记住用户最近的起点、终点和偏好；命中缓存时即时响应并注明“来自缓存”。
- **可选网页兜底**：若地图文本搜索无法解析地名，可启用页面抓取作为兜底（默认关闭）。

## 环境配置
在项目根目录创建 `.env` 或通过系统环境变量提供配置：


前端使用高德 JavaScript Key，在 `frontend/index.html` 中替换：

```html
<script src="https://webapi.amap.com/maps?v=2.0&key=请替换为你的JS Key&plugin=AMap.PlaceSearch,AMap.AutoComplete,AMap.Geocoder,AMap.MoveAnimation"></script>
```
若需开启网页抓取兜底，请额外安装 playwright 并执行 playwright install chromium，同时通过环境变量打开该功能（示例）：
INSIGHTS_ENABLE_SEARCH_FALLBACK=true

安装与运行

安装依赖：pip install -r requirements.txt

启动后端：python -m backend.app

前端：直接打开 frontend/index.html，或使用任意静态服务器托管（同源访问时无需修改配置）。

浏览器会自动生成 session_id 用于会话记忆。

API 一览

GET /healthz：健康检测。

GET /config_status：查看关键配置是否就绪（不返回敏感值）。

POST /query_route：提交路线请求，参数包括：

query：自然语言描述（可为空，需提供起点终点）。

origin / destination：显式起终点（可选）。

session_id：会话标识，用于上下文记忆。

preferences：偏好字典，例如 { "preference": "fastest", "notes": "雨天优先地铁" }。

force_refresh：是否绕过缓存重新请求。

前端操作指南

自然语言输入：例如“明早 8 点从家去武汉大学，少换乘”，或直接填写起终点、偏好与备注。

地图操作：点击地图任意位置可快速填充终点；路线绘制后可播放动态动画，查看换乘关键节点。

建议面板：建议会逐条呈现，点击任一建议可在地图中聚焦对应路线。

常用地点：保存地点时会自动补全经纬度，后续可一键设为起终点或在地图中定位。

依赖说明

Python 依赖见 requirements.txt。

可选依赖：Playwright（仅在需要网页兜底搜索时安装）。

前端无打包步骤，直接使用原生 HTML/CSS/JS。
