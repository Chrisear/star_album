# 本地与 NAS 适配验证记录（2026-11-10～11）

## 结论与范围

本机已运行公开成长摄影的真实处理与地图浏览验证；**未连接/改写生产 NAS 或旧工程，未读取私人图库，尚无 Docker/NAS 实机验收**。本页区分真实模型、合成测试、浏览器证据与仍待完成事项，不把历史测试数量或 Mock 通过当成当前完整验收。

导入基线来源为 `star-bum-baseline-v1.3-ui-v0.13.zip`，历史 SHA256 `383c552e8196983d2e09605c83ed037d8cb34cb3c0345b75b45eb9327f3ea6d8`。此后前端/接口已增加地图与成长样例，不再声称当前所有源码与最初基线逐字节一致。

## 1. 当前默认公开成长样例

- 16 张 Pexels 真实摄影已下载、逐图视觉检查；不同儿童，不是一名孩子的真实成长史。没有生成、换脸或读取私人照片。
- 2026 年 7–9 月只是演示排序；杭州、上海、北京是显式模拟点，不是真实拍摄地或 EXIF 推断。旧 NASA 样例留存但不默认展示。
- [公开样例说明](<PUBLIC_GROWTH_SAMPLES.md>)与[manifest](<../data/benchmarks/growth-sample-photos/manifest.json>)保留来源、摄影者、许可与哈希。Pexels 摄影不是公有领域声明。
- 当前默认预览依次选择已处理的公开成长样例、缓存摄影或内置插画。显式指定已处理索引后，原图离线时也可浏览。
- 离线样例、处理样例与明确其他图库的成长数据库隔离，不自动覆盖 NAS state：

```text
.local-run/album-growth-samples/data/growth.sqlite3
.local-run/album-processed-growth/data/growth.sqlite3
data/growth.sqlite3
```

## 2. 地图：真实本机 Chrome 浏览器证据

本机地址 5174、Chrome 桌面和 **390×844 移动视口**已验证；不是实体手机全设备覆盖，也不是 NAS 页面验收。

- 当时相册只有时间线／地点／成长记录；主题分组按钮已移除，后台模型索引仍保留。（此后新增第四个「循环展示」Tab，其验证见 `.local-run/ui-wording-check/slideshow-result.json`。）
- 地点纵览可适配各地点、聚合附近点；点击地点放大，桌面右侧展开该处照片，手机视口在地图下方展开。
- 纵览／收起可返回，照片可打开，移动页面无横向溢出。无 GPS 照片独立相册，不虚构地图点。
- 默认离线 World Atlas／Natural Earth 公有领域底图；只有主动开启“街道底图（联网）”才请求 OSM 瓦片并显示归属。不上传照片，外部瓦片请求仍会访问第三方。
- [verification](<../.local-run/place-map-verification/verification.json>)记录 16 张成长图、3 个模拟地点，默认外部请求 0、JS 错误 0、HTTP 失败 0。
- [边界回归](<../.local-run/place-map-verification/edge-verification.json>)以浏览器只读拦截夹具验证：无 GPS 时 0 个地图标记，16 张照片仍可从未定位相册打开；模拟瓦片 503 后关闭联网层，离线地图和相册保持可用；成长记录入口仍保留“不同儿童”提示。未修改实际 SQLite，也未下载外部地图瓦片。

截图：[桌面纵览](<../.local-run/place-map-verification/map-overview-desktop.png>)、[桌面地点展开](<../.local-run/place-map-verification/map-focused-desktop.png>)、[移动纵览](<../.local-run/place-map-verification/map-overview-mobile.png>)、[移动相册](<../.local-run/place-map-verification/map-album-mobile.png>)。

## 3. 模型：最大档真实通过，失败与小样本限制保留

### SigLIP2 Base

整套 Base/16-224 为 375,187,970 参数、768 维，历史 CPU/GPU/NPU 各 batch 1/4/8 全通过。Base 曾在成长图 GPU4 生成 13 个后台组；现最新[处理报告](<../data/benchmarks/growth-sample-library/processing-report.json>)已是 Giant GPU B1：16 张重建、1536 维、10 个后台组，embed 错误 0；地点仍 demo16/3 城，复用16、读取0、错误0。Base 原 profile/全部模型文件保留，不自动降级。

旧 NASA 16 图 GPU4 端到端 38.21 图/秒仅是历史数据集性能，不能声称当前成长图库同吞吐。视觉组不等于同一人物/事件，也不再显示为 UI 相册入口。

### 最大档 Giant-opt

官方 `google/siglip2-giant-opt-patch16-384@a713301b217d38485fb2204c808367d10bc3cc40` 的两个 FP32 shard 共 7,487,676,408 bytes 已完整校验固定官方 SHA；完整 loading_info/实际 1,871,885,426 参数门控实际通过。1536 维真实图文双塔导出、CPU/GPU 基准已完成，配置选择 Giant/384 FP32 GPU B1，16 张成长图重建完成。

[真实导出 marker](<../data/models/siglip2/giant-opt-patch16-384/openvino/export.json>) `status=ok`、两塔 F32、`compress_to_fp16=false`、无整数压缩；image/text bin 分别 4,654,639,480 / 2,832,902,708 bytes。真实成长照片 Torch CPU 输出1×1536，对已保存 CPU 图像塔余弦0.9999999404，文本1.0。导出 worker 墙钟134.364s（导出阶段128.797s），peak RSS22,119,133,184bytes，非VRAM。

同4张成长图、warmup2/repeats3、电池平衡模式、batch1：

| 最大档指标 | CPU | GPU |
| --- | ---: | ---: |
| E2E吞吐 | 0.171318 图/秒 | 1.423898 图/秒 |
| E2E每图中位延迟 | 5826.635ms | 671.831ms |
| 纯推理吞吐 | 0.174654 图/秒 | 1.993584 图/秒 |
| compile / first | 5.490s / 6.761s | 38.051s / 0.573s |
| peak RSS（非VRAM） | 9,841,258,496bytes | 6,637,420,544bytes |

[CPU](<../data/benchmarks/results/siglip-max-CPU-b1.json>)和[GPU](<../data/benchmarks/results/siglip-max-GPU-b1.json>)都来自 export run-ID `2dc71c26bcac4cf9adc9321f136689f3`，resolved float32；[跨设备比较](<../data/benchmarks/results/siglip-max-selection.json>)最小余弦0.9999998808、平均1.0、max delta约2.2247×10⁻⁵。4图不是准确率或通用性能承诺。

[NPU真实结果](<../data/benchmarks/results/siglip-max-NPU-b1.json>)失败于插件拒绝f32：`Wrong value f32 ... Supported values: f16, i8`。坚持用户要求的最大FP32，不降精度、无NPU吞吐；这不是硬件坏，与Base FP16 NPU成功不矛盾。CPU是同一Giant FP32的手动设备回退，不自动降模型。

[下载脚本](<../scripts/download_siglip_max.py>)仍须显式 `--download`；[基准脚本](<../scripts/benchmark_siglip_max.py>) native/export/benchmark全离线。18项Mock证明门控代码，上述真实文件另证明本机实算。Base基准已默认成长manifest并隔离新results/growth-base，严格按SHA/来源/数据集身份比较；不混历史NASA。详见[最大档说明](<SIGLIP_MAX.md>)。

### Gemma 4 E2B

官方 `OpenVINO/gemma-4-E2B-it-int4-ov@81a7dc381261ebcea9aac4849aac35496475b389` 约 4.3 GB 权重已校验，真实 4 张成长图 CPU/GPU 通过。最多 48 tokens、warmups 2、battery/balanced：

| 指标 | CPU | GPU |
| --- | ---: | ---: |
| 平均端到端延迟 | 7.2728 秒/图 | 1.4305 秒/图 |
| 稳态吞吐 | 0.1374 图/秒 | 0.6977 图/秒 |
| 加载/编译 | 13.375 秒 | 66.453 秒 |
| 进程 RSS 峰值 | 约 4.4196×10⁹ bytes | 约 6.7410×10⁹ bytes |

RSS 不是 VRAM。4 张不能当准确率或家庭图库效果保证；描述可能幻觉，不自动生成已确认成长事件。NPU 在当前模型图的 VPUX `MultiClusterStrategyAssignment` 编译失败，报 `ZE_RESULT_ERROR_INVALID_NULL_POINTER`，无 NPU 吞吐可报。该模型/driver/compiler 失败不等于 NPU 硬件坏，SigLIP NPU 真通过。

原始证据：[CPU](<../data/benchmarks/results/gemma-e2b-cpu.json>)、[GPU](<../data/benchmarks/results/gemma-e2b-gpu.json>)、[NPU](<../data/benchmarks/results/gemma-e2b-npu.json>)与[汇总](<../data/benchmarks/results/gemma-e2b-summary.json>)。模型环境全部隔离于项目数据目录，不装 API/NAS；Ollama 旧下载失败未测，当前不下载。详见[模型说明](<AI_MODELS.md>)。

## 4. 地点侧库、只读与导出测试

- [地点 writer](<../apps/api/app/library/geography.py>) 已接明确 process，只有授权处理会读原图；主 Honey schema v1 不增加列/表，GPS 使用可选侧库。
- [纯标准库 helper](<../apps/api/app/services/place_catalog.py>) 已由 legacy 接入，以 source、active、photo ID 和 content_hash 过滤；接口返回 `latitude/longitude/coordinateSource`，新增 2 项地点 API 合成覆盖。NAS 无 Pillow/模型/原图依赖。
- [geography 测试](<../apps/api/tests/test_geography.py>)：23 项，22 通过、1 因 Windows 无实际 symlink 创建权限跳过；另有 Mock 链接拒绝分支通过。包含生成 EXIF GPS、0 度/坏值、demo 限制/EXIF 优先、null 缓存、来源隔离、陈旧 hash、主库/原图字节和 mtime 不变、只读 attach、缺/坏侧库、writer 锁及 live/WAL 策略。
- [图库导出测试](<../scripts/test-library-export.py>)：13 项临时 fixture 全通过。覆盖只读侧库与源字节不变、WAL 提交 backup、两表其他 source 拒绝、缺侧库旧兼容、坏 schema、目录逃逸/companions、Pexels 署名原字节和清单保留、普通私库不抓署名、锁和显式授权。
- [导出器](<../scripts/export-library.py>) 仍必须 `-IncludePrivateData`，可包含精确 GPS 及公开样例署名，但不包含原图/模型/成长记录；本轮只跑临时 fixture，未实际导出用户图库。

## 5. 完整检查结果

2026-11-11 已重新运行 `project.bat check` 与 `npm run build:web`，均正常退出 0：

- API/worker **141 项**：140 通过、1 因 Windows 实际 symlink 创建权限跳过；对应 Mock 拒绝分支已覆盖。
- 图库导出 **13 项全部通过**；类型、结构与原星环交互不变量检查通过。
- 包含新增地点 API、最大档 1536 维 FP32 接线、18 项最大档校验、14 项离线 HTTPX 分片续传协议测试及16项 Base 成长样例隔离／跨数据比较／异常退出测试；这些单测用Mock/合成输入。Giant真实实测由第3节独立落盘记录证明，不把单测当成实算。
- Vite 生产构建通过。地图及原有 HEIC 按需 chunk 体积超过提示阈值，只是构建警告，并非失败；地图依赖仅进入地点视图懒加载模块。

早前 106 项运行中的 fixture 占位数错误已修复并完成上述全量复测。证据：[完整检查日志](<../.local-run/final-check.log>)及[测试汇总](<../.local-run/place-map-verification/test-summary.json>)。

## 6. NAS 包与仍待实机验收

代码打包边界：NAS 不包含 AI worker、照片、权重、数据库、真实配置或运行数据；包含纯标准库地点服务和公共离线底图代码。源码包与 PRIVATE 数据包用途分开。主库/地点快照一致发布，NAS 数据只读，成长记录写独立 state。

**尚不能视为完成：** Docker Compose 实际解析/镜像构建、Linux 容器只读 bind mount、真实 NAS 架构与端口、生产数据完整性/重启恢复、多设备实体触屏/实况视频/全屏、大样本中文检索/描述质量。Giant真实FP32验证与16图重建已有成功证据，不再列为未完成。未触碰旧工程或生产NAS/私图，禁止用本地HTTP 200替代实机验收。最终源码/NAS包应在收尾后重新生成，以新包实际清单/SHA为准，旧ZIP校验值不是本轮最终交付凭据。

部署前后按[NAS 部署](<NAS_DEPLOYMENT.md>)停写、一致备份、校验清单、检查健康和真实媒体、创建并重启验证成长事件。后续测试状态应以新产生的真实结果更新，不以本页预测代替执行。
