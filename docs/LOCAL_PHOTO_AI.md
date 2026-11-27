# 本地处理、地图浏览验收与 NAS 发布

Windows 用户操作统一通过 [project.bat](<../project.bat>)。只有一个 `preview`；先公开成长摄影样例，再明确本地模型处理、本地浏览验收，之后才 NAS 发布。页面打开不会触发模型、下载或扫描私人照片。

## 1. 公开样例与离线预览

```powershell
.\project.bat preview
.\project.bat preview -NoBrowser -SmokeTest
.\project.bat preview -NoBrowser -KeepRunning
.\project.bat preview -Config .\my-index.json
.\project.bat stop
```

需要 Node.js LTS、Python 3.10+。未传 `-Config` 时，优先[已处理成长样例配置](<../data/benchmarks/growth-sample-library/library.config.json>)对应索引；不存在时用离线[成长摄影 archive](<../.local-run/album-growth-samples/archive/>)。不继承根私人配置或环境中的私人图库，不访问原图来源。

默认 16 张 Pexels 真实公开摄影已下载、逐图视觉检查。**来自不同儿童，不是同一孩子的真实成长史。** 2026 年 7–9 月是演示日期；杭州、上海、北京是明确标注的模拟点。许可、摄影者、来源与哈希见[公开成长样例说明](<PUBLIC_GROWTH_SAMPLES.md>)及[manifest](<../data/benchmarks/growth-sample-photos/manifest.json>)。旧 NASA 样例仅保留历史资料，不再默认展示。

只有首次缺少样例或明确准备时才执行：

```powershell
# 显式联网；不由preview或页面打开自动调用
apps\api\.venv\Scripts\python.exe scripts\prepare_growth_album.py --download
# 已有缓存：完全离线核对并重建archive
apps\api\.venv\Scripts\python.exe scripts\prepare_growth_album.py
```

显式 `preview -Config` 是选择**已处理索引配置**：读取来源 ID、索引与衍生图，原图无需在线。缺配置/库时报错，不回退样例冒充成功。

## 2. 明确运行本地模型

```powershell
.\project.bat process                       # 仅已准备的公开成长样例
.\project.bat process -Device CPU -Batch 1 -Limit 16
.\project.bat status
.\project.bat preview                       # 同一入口优先真实处理结果
```

`process` 本身是明确授权，不再要求 `-EnableAI`。只调用 [process_sample_library.py](<../scripts/process_sample_library.py>)，使用项目数据目录内的专用 SigLIP 环境，不走旧 CLIP。`AUTO` 使用本地基准选型，无选型默认 CPU；缺模型/环境明确失败，不自动安装下载，不造随机特征或假结果。缺配置退出码 3、权重未准备 4、环境/依赖缺失 5。

默认路径契约：

```text
manifest       data/benchmarks/growth-sample-photos/manifest.json
配置           data/benchmarks/growth-sample-library/library.config.json
索引/衍生图    data/benchmarks/growth-sample-library/library/
```

当前最大 Giant-opt/384 FP32 已完成真实双塔校验及 CPU/GPU 测试，并选择 GPU、batch 1。最新[处理报告](<../data/benchmarks/growth-sample-library/processing-report.json>)显示 16 张成长图已全部重建为 1536 维特征，embed 错误 0，输出 10 个后台视觉组；原图索引 unchanged=16，地点缓存复用 16 条、0 次重读、3 个模拟城市，错误均为 0。相册 UI 不展示主题/视觉分组按钮，后台索引仍保留。

此前 Base GPU4 在同成长样例生成的 13 组是历史结果；Base CPU/GPU/NPU 各 batch 1/4/8 已真实通过，原 profile/文件保留，但不自动降级模型。需要 CPU 时明确选择同一 Giant FP32。最大档同 4 张成长图 CPU/GPU E2E 约 0.1713/1.4239 图/秒；NPU 实际拒绝 f32，只支持 f16/i8，不降精度、无 NPU 吞吐。旧 NASA GPU4 的 38.21 图/秒不能套用于成长图库或最大档，4 图也不是准确率。

Gemma 4 张公开成长图 CPU/GPU 真实通过，当前该图 NPU 编译失败是另一项兼容问题，不代表硬件损坏。完整边界与数据见[模型记录](<AI_MODELS.md>)及[最大档验证](<SIGLIP_MAX.md>)。

## 3. 地点侧库：不迁移 Honey v1

[geography writer](<../apps/api/app/library/geography.py>) 已由明确 `process` 接入：只读授权原图 EXIF，主索引严格 schema v1 不增加任何列或表，模型向量不改变。侧库可选，缺少时正常显示“未记录地点”。

```text
<data_dir>/library.sqlite3       严格v1，照片/模型索引
<data_dir>/photo-places.sqlite3  可选地点侧库，PLCE application_id，user_version=1
```

侧库保存 `places(source_id,id,...)` 与 `photo_locations(source_id,photo_id,content_hash,...)`，分别以 source/id 和 source/photo_id 为复合主键。0 为未知地点，坐标空值不会伪造为 GPS；真实 EXIF 与公开样例 demo 明确区分。EXIF 优先，0 度合法，非法 GPS 缓存为空，同 hash 不重读原图。只有固定公开样例 source 可以显式传 demo 点，不为真实图库自动模拟地点。

[标准库只读 helper](<../apps/api/app/services/place_catalog.py>) 不导入 Pillow/模型、不访问原图；legacy 连接以 photo ID **及 content_hash** 联接，只显示当前 source、active 且 hash 匹配的数据。地点接口返回 `latitude/longitude/coordinateSource`。坏/外来侧库明确报错，不暗中迁移。

本机 live 连接使用 SQLite `mode=ro` 尊重锁与已提交数据，不使用 immutable；静态 NAS 只接受可独立读取的 checkpoint 快照，非空地点 WAL/journal 必须先备份处理，不能忽略或拆开复制。

## 4. 相册地图本地验收

相册为**时间线／地点／成长记录／循环展示**四个入口。在地点页检查：

1. 默认离线 World Atlas／Natural Earth 公有领域底图能看到纵览，自动适配地点，附近点聚合。
2. 点击地点后放大；桌面右侧展开该组照片，手机在地图下方展开。可打开大图，再用纵览／收起返回，页面无横向溢出。
3. 无 GPS 照片有独立“未记录地点”相册，不放到虚构坐标。
4. 默认不请求外部瓦片；主动开启“街道底图（联网）”才访问 OSM，并显示归属。照片不上传，但第三方会收到地图瓦片请求。
5. 演示日期/模拟三城及不同儿童声明清楚；成长记录单独持久化，不能把样例拼成真实成长档案。

已在本机 5174 的 Chrome 桌面及 390×844 移动视口检查，[记录](<../.local-run/place-map-verification/verification.json>)显示默认 0 外部请求、0 JS 错误、0 HTTP 失败；[桌面纵览](<../.local-run/place-map-verification/map-overview-desktop.png>)及[手机相册](<../.local-run/place-map-verification/map-album-mobile.png>)留作本地证据，不代表 NAS 或所有触屏设备都已验收。

## 5. 自己的图库必须明确选择

```powershell
Copy-Item config/library.local.example.json library.config.json
# 人工确认source_root/source_id/data_dir均为允许读取的位置
.\project.bat process -Config .\library.config.json -Device CPU -Batch 1 -Limit 20
.\project.bat status -Config .\library.config.json
.\project.bat preview -Config .\library.config.json
```

来源目录只供明确 `process/index` 读取，不修改 EXIF、不移动或改名照片；输出目录不能放进原图目录。保留旧来源 ID 和相对路径以维持照片 ID。浏览器临时导入不等于持久入库。高级 `index -Config path` 只索引，日常不需旧安装入口。

## 6. 导出、成长库与 NAS

```powershell
# 默认已处理成长样例；其他索引明确加-Config
.\project.bat library-export -IncludePrivateData
.\project.bat nas
.\project.bat source
```

[图库导出](<../scripts/export-library.py>) 在同一 writer 锁内以只读连接执行 SQLite backup，主库及可选地点侧库纳入一致快照，拒绝混合 source/路径逃逸，不带 WAL/SHM。**地点侧库可能含精确 GPS**，不能因“没有原图”就当成公开数据；始终要求 `-IncludePrivateData`。固定公开成长样例存在署名 JSON 时，验证并原样保留来源、许可与摄影者；不为普通私人库额外抓文件。数据包不含原图/模型/真实配置/成长记录，不能作为源码分享。

```text
离线样例成长库  .local-run/album-growth-samples/data/growth.sqlite3
处理样例成长库  .local-run/album-processed-growth/data/growth.sqlite3
其它明确图库    data/growth.sqlite3
NAS独立持久化   state/growth.sqlite3
```

四者不自动合并、互不覆盖。`nas/source` 是代码包，不含照片、权重或数据；NAS 排除本机 AI worker，只保留纯标准库地点读取服务及公共底图代码。先停写、一致备份，在临时目录校验，再停止 NAS 展示服务发布不可变快照；保留 NAS 配置、data、state 和成长记录。

`check` 不下载模型或访问私人照片。最新完整检查为 141 项：140 通过、1 个实际 symlink 权限案例跳过，另有 Mock 拒绝覆盖；导出 13 项全过，类型/结构/原星环不变量与生产构建通过。无 GPS 和街道底图模拟 503 降级也已用[只读浏览器夹具](<../.local-run/place-map-verification/edge-verification.json>)验证，未改实际图库或真联网。合成、HTTP 200 或本机 Chrome 不替代真实模型质量及 NAS/Docker 实机验收。详见[NAS 部署](<NAS_DEPLOYMENT.md>)、[验证记录](<NAS_VALIDATION.md>)。
