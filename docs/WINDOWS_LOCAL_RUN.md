# Windows 本地操作：先本地验收，再 NAS

双击 [project.bat](<../project.bat>) 启动本地预览。首次运行可联网安装普通依赖，干净检出会使用内置插画。需要选择其他操作时运行 `project.bat menu`。

## 日常操作

```powershell
.\project.bat preview                         # 本地预览；按可用性选择样例
.\project.bat process -Device CPU -Batch 1     # 明确本地处理已准备的公开样例
.\project.bat status                          # 查已处理样例，不创建库
.\project.bat preview                         # 同一命令优先已处理结果
.\project.bat preview -Config .\my-index.json  # 指定已处理索引；原图可以离线
.\project.bat stop
.\project.bat help
```

流程为**公开样例 → 明确模型处理 → 本地地图/照片验收 → 导出 → NAS 发布**。执行 `process` 本身就是授权，无需重复 `-EnableAI`；打开页面、默认菜单、`preview/status/check` 不运行模型。

## 周岁宴循环展示

顶部导航的第四个 Tab「循环展示」进入选片/播放页。片单保存在 `state/slideshow/config.json`，可选背景音乐放到 `state/slideshow/music/`，均随 state 备份，不触碰只读主库。用法详见[循环展示说明](<SLIDESHOW.md>)。

## 日常更新相册（一条命令）

```powershell
.\project.bat update -Config ".\config\library.local.json" -Device GPU -Batch 1
```

它依次完成：**检查源盘 → 增量处理新照片 → 导出快照 → 推送到部署共享盘**。

- 已索引的照片会复用，只有新增/变化的照片参与模型计算。
- 共享盘可达时自动推送；推送用"先解压到临时目录、再整体改名替换"的方式，API 不会看到半新半旧的库。
- **只替换 `data/library`，永远不碰 `state/`。** 成长记录和循环展示片单都在 `state/` 下，是你手工维护的数据。
- 推送前会检查目标目录结构、把 `state/growth.sqlite3` 备份到 `.local-run/growth-backup-<时间戳>.sqlite3`，并在推送后**逐条比对成长事件 ID**，一旦发现不一致立即报错（不会静默通过）。用事件清单而非文件哈希，是因为你随时可能在网页上新增记录，字节变化属于正常写入。
- 若导出包意外包含 `state/`，脚本会拒绝推送。
- **推送后刷新浏览器（Ctrl+F5）即可，不需要重启容器。**
- 共享盘不可达时只导出，并提示手动复制的路径。
- 处理阶段若有单文件错误（例如视频封面没有 EXIF），会告警但继续导出已提交的快照。

需要同步时，通过 `-Output` 参数或 `STAR_ALBUM_DEPLOY_SHARE` 环境变量显式指定共享目录。未指定时，`update` 只生成本地图库快照。

## 默认图库与路径

1. 不传 `-Config` 时，依次尝试已处理公开成长样例、缓存成长摄影和内置插画。默认预览不会继承环境中的私人图库路径。
2. 传 `-Config`：需要来源 ID、索引输出目录与衍生图；原图不要求在线。缺配置/索引明确失败，不回退样例。
3. 可选的 16 张 Pexels 摄影来自不同儿童，日期和地点为演示数据。下载时本地生成记录摄影者与哈希的清单。 [来源与许可](<PUBLIC_GROWTH_SAMPLES.md>)
4. 页面不联网准备照片；首次缺样例时才明确执行：

```powershell
apps\api\.venv\Scripts\python.exe -m pip install "Pillow>=11,<13"
apps\api\.venv\Scripts\python.exe scripts\prepare_growth_album.py --download
# 已下载样例可完全离线核对与重建
apps\api\.venv\Scripts\python.exe scripts\prepare_growth_album.py
```

```text
公开源：       data/benchmarks/growth-sample-photos/
处理配置：     data/benchmarks/growth-sample-library/library.config.json
处理输出：     data/benchmarks/growth-sample-library/library/
摄影缓存：     .local-run/album-growth-samples/archive/
内置插画演示： .local-run/album-demo/archive/
```

这些本地数据不进入代码包。只有按提示显式准备普通 API/前端依赖，不向 API/NAS 安装 AI 运行时。

## 地点地图怎么用

相册导航为**时间线／地点／成长记录／循环展示**四个入口。后台模型视觉索引保留，但不显示主题分组按钮。

- 进入地点页，纵览自动适配所有地点，附近点聚合；点地点放大并展开该组相册。桌面在右侧，手机在地图下方；纵览／收起返回，无横向溢出。
- 默认离线 World Atlas／Natural Earth 公有领域底图；只有主动打开“街道底图（联网）”才请求 OSM 瓦片，界面显示归属。照片不会上传，瓦片请求仍会访问第三方。
- 无 GPS 照片进入“未记录地点”相册，不猜位置。真实 GPS 只在明确 `process` 读取授权原图时索引；已有主库不迁移，预览原图离线可用。
- Chrome 桌面及 390×844 已实测，默认外部请求/JS 错误/HTTP 失败均为 0，见[本地记录](<../.local-run/place-map-verification/verification.json>)；这不是全设备或 NAS 验收。

## 参数

| 参数 | 行为 |
| --- | --- |
| `-Config path` | preview/status/export 选明确索引；process 选明确授权来源 |
| `-NoBrowser` | 不自动打开浏览器 |
| `-SmokeTest` | 临时启动、代理/媒体检查后只清理本次服务 |
| `-KeepRunning` | 持续运行，统一 stop；不与 SmokeTest 混用 |
| `-InstallDependencies` | 普通预览依赖，不代表 AI 下载/安装授权 |
| `-Device AUTO/CPU/GPU/NPU` | process 设备；AUTO 读本地基准，无选择先 CPU |
| `-Batch N` / `-Limit N` | process 正整数批大小/数量；高级 index 也接受 Limit |
| `-PythonExe path` | 明确 Python 3.10+；process 默认专用 SigLIP 环境 |
| `-Output new.zip` | 导出新包，不覆盖已有包 |
| `-IncludePrivateData` | library-export 必需；公开样例也不免确认，可能包含 GPS |

`process` 只调用专用 [process_sample_library.py](<../scripts/process_sample_library.py>)。缺配置退出 3、权重未准备 4、环境/依赖缺失 5；不自动安装下载或回落旧 CLIP。`status` 默认样例库未处理时退出 3，不创建数据库。高级 `index -Config path` 仅索引，`-Offline` 仅用于该高级动作；旧 `ai-setup/model-download` 与 `-EnableAI` 已移除。

## 模型：最大档真实通过，设备限制如实保留

最大 Giant-opt/384 的官方完整 FP32 双 shard、真实照片/文本双塔导出及 CPU/GPU 测试已通过，当前选择 GPU、batch 1。最新[处理报告](<../data/benchmarks/growth-sample-library/processing-report.json>)已记录 16 张成长图重建完成、1536 维特征、10 个后台视觉组，embed 错误 0；地点仍 16 个 demo 记录/3 城，缓存复用无需重读。后台组不在 UI 展示。

需要 CPU 时手动 `-Device CPU -Batch 1` 使用同一 Giant FP32，不自动降成 Base。Base 原 profile/文件保留，CPU/GPU/NPU 各 batch 1/4/8 真通过；旧 Base 成长 13 组/NASA 吞吐不是当前最大档结果。最大档 NPU 实际拒绝 f32（仅支持 f16/i8），坚持 FP32 不降精度，无可报 NPU 吞吐，不代表硬件坏。最大档同 4 张成长图 CPU/GPU E2E 约 0.1713/1.4239 图/秒，不是通用性能或准确率。

Gemma 官方 INT4 OpenVINO 权重已校验，4 张成长图 CPU/GPU 实测通过；当前模型图 NPU 编译失败，不代表 NPU 硬件坏，SigLIP NPU 已通过。所有模型/环境隔离在项目数据目录，不装进 API/NAS，不下载 Ollama；具体版本、速度与小样本限制见[模型记录](<AI_MODELS.md>)。

## 服务、日志与成长数据隔离

- API 从 8000、Web 从 5173 选择空闲端口，只绑定回环地址；占用则递增，不杀其他项目。5174 是本轮实测 URL，不保证下次固定，使用启动输出的实际地址。
- 普通预览按 Enter 停本次服务；长期运行用 `-KeepRunning`，需要时 `project.bat stop`。stop 按工程路径/uvicorn/Vite 特征识别，不按端口泛杀。
- 每次日志写独立本地运行目录；预览只读照片索引及可选地点侧库，成长数据独立写：

```text
离线成长样例  .local-run/album-growth-samples/data/growth.sqlite3
处理成长样例  .local-run/album-processed-growth/data/growth.sqlite3
其它明确图库  data/growth.sqlite3
```

不覆盖或合并 NAS state。`SmokeTest` 只证明连通/样本，合成测试不证明真实模型质量。

## NAS 前验收与授权导出

先浏览真实照片、验证地图纵览/地点展开/无 GPS 相册、移动布局、样例声明与独立成长持久化，再生成分别的数据/代码包：

```powershell
.\project.bat library-export -IncludePrivateData
.\project.bat nas
.\project.bat source
```

图库导出可含可选精确 GPS 侧库与公开样例摄影署名；与主库一同只读 backup、校验来源和哈希，不含原图、模型或成长记录。代码包排除照片/权重/数据和 NAS 不需要的 AI worker。发布前停写、一致备份、保留 NAS 配置/data/state/成长记录；不要热替换运行中不可变快照。

地图浏览、无 GPS／模拟瓦片 503 后离线回退有[只读浏览器证据](<../.local-run/place-map-verification/edge-verification.json>)，未真联网或改实际图库。最新完整检查 141 项中 140 通过、1 个实际 symlink 权限案例跳过（Mock 拒绝覆盖通过）；导出 13 项、类型/结构/原星环不变量与生产构建通过。NAS/Docker 仍未实机验证。详见[本地处理](<LOCAL_PHOTO_AI.md>)、[NAS 部署](<NAS_DEPLOYMENT.md>)与[验证记录](<NAS_VALIDATION.md>)。
