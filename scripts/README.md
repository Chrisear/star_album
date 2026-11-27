# 脚本目录说明

## 一个入口、一个预览命令

双击根目录 [project.bat](<../project.bat>) 运行本地预览。`project.bat menu` 显示其他操作。

```powershell
.\project.bat preview
.\project.bat process -Device CPU -Batch 1
.\project.bat preview                       # 处理后仍是同一预览命令
.\project.bat preview -Config path\library.config.json
.\project.bat status
.\project.bat library-export -IncludePrivateData
.\project.bat nas
.\project.bat source
.\project.bat check
.\project.bat stop
```

`preview` 无配置时依次选择已处理公开样例、缓存成长摄影和内置插画。首次启动可能联网安装普通依赖，照片和模型保持单独准备。显式 `-Config` 可选择已处理图库，原图无需在线。`-NoBrowser`、`-SmokeTest`、`-KeepRunning`、`-InstallDependencies` 用于预览。

`process` 是明确运行模型的行为，不再额外要求 `-EnableAI`。只调用 [process_sample_library.py](<process_sample_library.py>)，专用环境与权重隔离在项目数据目录，不回落旧 CLIP。支持 `-Device AUTO|CPU|GPU|NPU`、`-Batch`、`-Limit`；AUTO 读本地基准选择，无选择先 CPU。`-Config` 只能由用户明确指定；不传只处理公开成长样例。不自动安装环境或下载权重。

`status` 和已授权 `library-export` 无配置时默认已处理成长样例；尚未处理只提示，不创建库。高级 `index -Config` 仅索引。旧 `ai-setup/model-download` 与 `-EnableAI` 已移除。

## 内部脚本分工

| 文件 | 职责 |
| --- | --- |
| [project.ps1](<project.ps1>) | 唯一用户动作、菜单、参数/授权与专用处理环境分发 |
| [start-local.ps1](<start-local.ps1>) | 默认成长样例选择、只读索引与成长库隔离、端口/代理/媒体烟测 |
| [stop-local.ps1](<stop-local.ps1>) | 按工程路径和服务特征清理，不按端口误杀其他项目 |
| [prepare_growth_album.py](<prepare_growth_album.py>) | 显式 `--download` 准备 16 张 Pexels 摄影；无开关离线验证并重建成长 archive |
| [prepare_sample_album.py](<prepare_sample_album.py>) | 保留的旧 NASA 样例工具，不再是默认图库 |
| [process_sample_library.py](<process_sample_library.py>) | 实际 SigLIP 特征、标准 Honey 索引、衍生图、可选地点侧库与公开样例署名 |
| [process-library.ps1](<process-library.ps1>) | 只读状态与高级 index 底层工具；统一 process 不走旧模型路线 |
| [python-runtime.ps1](<python-runtime.ps1>) | Python 解析及普通 API 环境管理，不隐式准备模型 |
| [download_siglip_max.py](<download_siglip_max.py>) | 最大 SigLIP FP32 权重显式 `--download`、断点续传和固定官方 SHA 校验；当前完整双 shard 已核验 |
| [benchmark_siglip_max.py](<benchmark_siglip_max.py>) | `--native/--export/--benchmark` 全部离线，完整 FP32 双塔及真实图文一致性门控 |
| [benchmark_siglip.py](<benchmark_siglip.py>) | Base 基准默认成长 manifest 与独立 `results/growth-base`；显式 manifest/results-dir 传入每个 worker，校验来源/哈希/数据集身份，不混历史 NASA |
| [package-nas.py](<package-nas.py>)、[export_source.py](<export_source.py>) | 白名单代码打包，排除照片、权重及运行数据 |
| [export-library.py](<export-library.py>) | 显式授权的索引/衍生图一致快照，可选 GPS 侧库及公开样例署名；不含原图/模型/成长记录 |

## 成长样例准备与路径契约

```powershell
# 只有显式开关才联网；已有缓存默认完全离线
apps\api\.venv\Scripts\python.exe scripts\prepare_growth_album.py --download
apps\api\.venv\Scripts\python.exe scripts\prepare_growth_album.py
```

默认 [manifest](<../data/benchmarks/growth-sample-photos/manifest.json>) 是顶层数组，保存受限相对照片路径、Pexels 来源、摄影者、许可、哈希与 `demo_place`。照片已下载并视觉检查。**这是不同儿童的公开摄影，不是单个孩子的真实成长史**；2026 年 7–9 月及杭州/上海/北京仅为显式演示日期/地点。Pexels 摄影不是公有领域，许可与限制见[公开样例说明](<../docs/PUBLIC_GROWTH_SAMPLES.md>)；离线底图的公有领域许可与照片许可分开。

```text
公开源manifest： data/benchmarks/growth-sample-photos/manifest.json
process配置：   data/benchmarks/growth-sample-library/library.config.json
process输出：   data/benchmarks/growth-sample-library/library/
离线archive：   .local-run/album-growth-samples/archive/
成长记录：
  离线archive   .local-run/album-growth-samples/data/growth.sqlite3
  已处理样例    .local-run/album-processed-growth/data/growth.sqlite3
  明确其它图库  data/growth.sqlite3
```

三个成长数据库独立，不自动合并，也不能覆盖 NAS 成长记录。

## 地图、模型与导出边界

相册只显示时间线／地点／成长记录。地图默认离线，点地点放大并展开相册；只有开启“街道底图（联网）”才访问 OSM 瓦片，不上传照片。没有 GPS 不假定地点。后台模型视觉分组保留，但不再有主题相册按钮。

[地理 writer](<../apps/api/app/library/geography.py>) 只在明确本地处理时读取授权原图，自行持有已有 worker 锁；[只读共享 helper](<../apps/api/app/services/place_catalog.py>) 是纯标准库，可随 NAS API 发布。主库严格 v1 不迁移，地点单独保存、按 source/active/content_hash 过滤；演示坐标仅允许固定公开样例 source，真 EXIF 优先。

最大 Giant-opt/384 FP32 已真实完成双塔导出与 CPU/GPU 验证，当前选择 GPU batch 1；16 张成长图重建完成，1536 维、10 个后台组、16 个 demo 地点/3 城。CPU 是手动选择的同一 Giant FP32 回退，不自动降模型。最大档 NPU 因插件仅支持 f16/i8 而拒绝 f32，无吞吐且不降精度；保留 Base 原 profile/文件，Base FP16 NPU 的真实成功不受影响。Gemma CPU/GPU 4 图已实测，当前该图 NPU 是另一项编译兼容失败。详见[模型状态](<../docs/AI_MODELS.md>)及[最大档实测](<../docs/SIGLIP_MAX.md>)。准备/基准脚本都不是网页自动动作。

**先 process → preview 本地验收 → library-export / nas，再人工发布 NAS。** `nas/source` 不是图库备份。导出在同一 worker 锁内以只读连接 backup 主库及可选地点侧库，拒绝混合 source 与路径逃逸，不导出 WAL/SHM；公开样例署名 JSON 原样校验保留。可选侧库可能含精确 GPS，必须 `-IncludePrivateData`，不能将数据包作为源码分享。详见[本地验收](<../docs/LOCAL_PHOTO_AI.md>)和[NAS 部署](<../docs/NAS_DEPLOYMENT.md>)。
