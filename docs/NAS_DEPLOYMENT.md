# 星环相册 UI V0.13 · NAS 部署与升级

## 交付范围与当前状态

沿用**电脑处理、NAS 轻量展示**，只读接入 Honey 严格 schema v1 的照片索引与 JPEG 衍生图。不改旧库列/表，不运行旧工程，不在 NAS 安装 AI 环境/模型，也不挂载原图。

相册为**时间线／地点／成长记录／循环展示**四个入口；后台模型索引保留，UI 已移除主题分组按钮。保留旧照片稳定 ID、source 过滤、有效特征关联，不能将地图或样例接入当成主库迁移。

地点由可选侧库提供：真实 GPS 仅电脑明确 `process` 时读取授权原图，NAS [地点 helper](<../apps/api/app/services/place_catalog.py>) 只用标准库读取，不访问原图。旧库没有侧库或 GPS 时显示独立“未记录地点”相册，不猜位置。成长事件独立持久化，可人工创建；临时浏览器导入不上传或持久入库。

默认本地 16 张 Pexels 成长摄影已下载/视觉检查，来自不同儿童，并非一个孩子的真实成长史，日期与杭州/上海/北京三城明确模拟；见[样例许可](<PUBLIC_GROWTH_SAMPLES.md>)。这些照片不是 NAS 代码包内容，旧 NASA 样例也不再默认展示。

电脑 Chrome 桌面及 390×844 地图已验证，默认 0 外部请求/JS 错误/HTTP 失败；**未连接或改动生产 NAS，尚无 Docker/NAS 实机验收**。本地测试不可替代下述生产步骤。

## 地图联网与数据边界

- 默认离线 World Atlas／Natural Earth 公有领域底图；公共地图代码/数据可随前端打包，不含用户照片或坐标数据集。
- 地图纵览适配地点并聚合附近点；点击放大，桌面右侧/手机下方展示该处照片，纵览／收起返回。
- 只有主动开启“街道底图（联网）”才请求 OpenStreetMap 瓦片，并显示归属。不上传照片，但第三方能看到客户端瓦片请求；内网完全断网时保留默认底图。
- Pexels 摄影许可与底图公有领域许可不是一回事；导出公开样例应保留摄影者、来源与许可，不声称照片是 CC0。

## 电脑端入口、打包与授权导出

Windows 双击 [project.bat](<../project.bat>) 可本地预览，依次选择已处理公开样例、缓存摄影或内置插画。使用 `preview -Config` 可浏览明确指定的已处理图库，原图可以离线。

```powershell
.\project.bat process                       # 明确本地模型处理已准备的公开成长样例
.\project.bat preview                       # 本地浏览验收
.\project.bat check                         # 检查不等于已通过声明
.\project.bat nas                           # NAS代码包，重新检查/构建前端
.\project.bat source                        # 白名单源码包
.\project.bat library-export -Config .\library.config.json -IncludePrivateData
# -Output 可指定新的ZIP路径；不覆盖已有包
```

工作站最大 Giant-opt/384 FP32 已真实完成双塔导出及 CPU/GPU 验证，选择 GPU batch 1，16 张成长图最大档重建已完成（1536 维、10 个后台组），但它不是 NAS 依赖。最大档 NPU 拒绝 f32，不降精度；Base 原文件/profile 保留，Base FP16 NPU 真通过。Gemma CPU/GPU 有独立 4 图实测，其 NPU 为另一项模型图编译失败。设备问题不等于 NPU 硬件坏，详见[模型状态](<AI_MODELS.md>)与[最大档实测](<SIGLIP_MAX.md>)。

`nas/source` 都不包含照片、数据库、权重、真实配置或运行数据；NAS 包排除本机 `app/library` AI worker，包含标准库地点服务。白名单打包不读取真实 NAS 配置/数据，不覆盖已有 ZIP。图库导出是另一种 **PRIVATE 数据包**，不能当源码分享。

[图库导出器](<../scripts/export-library.py>) 在既有单写锁内以只读 SQLite backup 导出主库及存在的地点侧库，严格拒绝其他 source、路径逃逸和不兼容侧库；检查副本完整性并转为 DELETE journal，不导出 WAL/SHM。可选侧库含精确 GPS，**仍必须显式 `-IncludePrivateData`**。固定公开成长样例有署名 JSON 时验证并原样保留，普通私人库不额外抓取署名文件。数据包不含原图、模型、真实配置或成长记录。

## 通过 NAS 的镜像更新功能升级

镜像配置默认使用 Docker Hub 的 `chrisear/star-album-api:stable` 和 `chrisear/star-album-web:stable`。发布者先在 GitHub 仓库的 Actions secrets 中保存具有写权限的 Docker Hub 令牌，名称为 `DOCKERHUB_TOKEN`。向 `main` 推送时工作流构建并验证程序；发布 `nas-v*` 标签或在 `main` 手动运行 **NAS images** 时，工作流还会发布 amd64、arm64 镜像。每次发布同时保留 `sha-<完整提交号>` 标签。

请先确认 NAS 能拉取同一版本的两个镜像。使用其他镜像仓库时，可在原项目的环境设置中填写 `STAR_ALBUM_IMAGE_PREFIX`，例如 `registry.example.org/family/star-album`。

首次切换时，在原项目中选择这份 Compose 配置，并保留原项目名、工作目录、端口、图库配置和挂载。发布者将新版本的两个镜像推送到同一个更新标签后，可在支持镜像更新的 NAS 面板中检查更新并更新整个项目。回退时将 `STAR_ALBUM_TAG` 设为仓库中保留的旧版本标签，再更新两个服务。

## 推荐：升级已有 Honey NAS

**不要整目录覆盖生产目录，不要更换 Compose 项目名/目录名而误启第二套。**

1. 记录旧部署目录、Compose 项目名、端口及实际来源 ID、数据目录。原默认 Web 端口为 8080，服务名为 api/web。
2. 在维护窗口停止旧服务及所有同步/处理写入：在原目录执行 `docker compose stop`。一致备份代码、配置、data、state、环境设置与成长记录。SQLite 主文件与 WAL/SHM 不可拆开复制；在线备份必须用 SQLite backup API。
3. 将交付 ZIP 解压到**临时目录**，进入交付根目录，先执行 `sha256sum -c MANIFEST_SHA256.txt`。
4. 只更新后端代码、预构建 web、Compose/容器定义。保留旧配置、data、state、环境设置，绝不拿示例配置覆盖真实配置。
5. 核对实际 `source_id` 与旧库一致。容器数据目录通常为 `/data/library`，必须位于只读挂载数据根下；相对路径按配置文件所在目录解析，不按工程根。展示端不需要 `source_root` 在线。
6. 在原部署目录执行：

   ```sh
   mkdir -p state
   docker compose config
   docker compose up -d --build
   docker compose ps
   docker compose logs --tail=100 api web
   ```

7. 用实际 NAS 地址/配置端口打开并刷新。检查真实照片、时间线、地点纵览/展开/收起、无 GPS 相册、移动布局；新建人工成长事件，重启后确认留存。不要把 health 或首页 HTTP 200 当作数据/媒体/持久化全部通过。

### 数据路径契约

```text
生产部署目录/
  compose.yaml
  backend/                        新API与轻量依赖，不含app/library AI worker
  web/public/                     电脑预构建UI与公共离线地图代码
  config/library.json             保留真实配置，只读挂载
  data/library/                   整个data只读挂载
    library.sqlite3               原Honey严格v1主库
    photo-places.sqlite3          可选地点侧库，可能含精确GPS
    SAMPLE_ATTRIBUTION.json       仅公开成长样例的可选来源/许可/署名
    thumbnails/*.jpg
    previews/*.jpg
  state/
    growth.sqlite3                独立可写成长记录
    slideshow/config.json         周岁宴循环展示片单
    slideshow/music/              用户自行放入的授权背景音乐（可选）
    core_engine.db                演示骨架自身数据库，不与旧主库共用
  .env                            保留端口等真实环境设置
```

**每次备份同时包含配置、data 和 state。** 成长记录不在图库导出包中；不能删除 state 或用本地样例成长库覆盖。旧版本回退时停止新容器、恢复旧代码/Compose/环境，保留新版 state；正常展示升级不改旧照片库，不应无故拿旧备份覆盖现有照片数据。

## 可选地点侧库的发布规则

主库严格 v1 完全不迁移。侧库自有 application_id `0x504C4345`、user_version 1，表以 source/id、source/photo_id 为复合主键；unknown=0，EXIF/demo/null 来源分明。legacy 只按相同来源、active、photo ID **和 content_hash** 展示有效记录，不展示陈旧 hash 的位置。

- 缺侧库保持兼容；外来/坏 schema 明确错误，不在 NAS 修复、迁移或写入。
- 静态 NAS 快照应 checkpoint 完整、无非空地点 WAL/journal；不允许 immutable 忽略未提交到主文件的数据。电脑导出器以 backup API 生成可独立读取副本。
- 本机明确 live 模式采用 `mode=ro` 尊重 SQLite 锁；它不是在 NAS 生产目录持续写库的许可。
- 发布新的主库/地点侧库/衍生图前停止展示服务，作为一组快照一致替换。不要在服务运行时热改数据库或只复制有 WAL 的主文件。

## 首次安装与来源切换

首次安装应先复制示例配置并填入真实 source，准备一致的已处理库/衍生图（可选地点与署名），建立独立 state，再按上方 Compose 步骤启动；不放原图/模型。NAS 无需 Node.js/npm/PyTorch，前端在电脑构建。

NAS 需要 Docker Compose（支持健康依赖）及目标架构镜像，部署时仍需获取 Python/nginx 镜像和轻依赖，不是离线容器镜像包。镜像/依赖源可在环境设置覆盖；amd64/arm64 以实际基础镜像支持为准，不宣称已实机验证所有架构。

现代 archive 是另一格式，存在完整 archive 时可能优先于 legacy 库，且照片 ID 不同，可能使成长事件关联失效。不要混放；默认升级保留 legacy 数据目录，不用 archive 覆盖 Honey 主库。配置、数据与已有成长记录的来源切换必须人工核对。

## 验证范围与安全

最新完整检查 141 项中 140 通过、1 个实际 symlink 权限案例跳过（另有 Mock 拒绝覆盖）；导出 13 项、类型/结构/原星环不变量与生产构建通过。地图另有无 GPS 0 标记/16 张可用相册、模拟 OSM 503 后离线仍可用的只读浏览器测试，未真联网或改实际库。证据见[验证记录](<NAS_VALIDATION.md>)；这些不等于 NAS 实机通过。最终源码/NAS 包须在收尾后重新生成，以新包实际清单和校验值为准，不将旧 ZIP/SHA 当作最终交付。

服务无登录/写接口鉴权，成长事件可写，仅限可信局域网或 VPN，禁止直接暴露公网。健康检查不逐图扫描媒体；还需实际打开缩略图和大图。未执行真实 NAS 重建/容器只读挂载/持久化验收。详见[本地处理](<LOCAL_PHOTO_AI.md>)与[Windows 操作](<WINDOWS_LOCAL_RUN.md>)。
