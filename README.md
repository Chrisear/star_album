# 星环相册

**V1.3／UI V0.13**：本地优先的星环照片展示、相册浏览与成长记录。电脑处理照片并先本地验收，NAS 只负责轻量展示；原图和模型不进入源码或 NAS 代码包。

## 快速开始（Windows）

安装 Node.js 22.12+ 和 Python 3.10+ 后，双击 [project.bat](<project.bat>) 即可启动并打开本地网页。首次启动自动创建项目内 Python 环境、安装前后端依赖，可能需要联网。干净检出直接使用内置 SVG 演示，无需照片、AI 权重或 NAS。保持启动窗口打开，按 Enter 或运行 `project.bat stop` 可停止服务。

```powershell
.\project.bat                             # 启动本地预览，与双击相同
.\project.bat menu                        # 打开命令菜单
.\project.bat preview -NoBrowser -SmokeTest  # 检查 API、网页、代理和图片，完成后停止
.\project.bat process                     # 明确运行本地模型处理已准备的公开样例
.\project.bat preview                     # 同一命令优先浏览实际处理结果
.\project.bat status                      # 只查已处理样例库，不创建或处理图库
.\project.bat stop                        # 只停止本工程预览
```

默认依次选择已处理的公开成长样例、缓存的公开成长摄影、内置 SVG 插画。`preview -Config <路径>` 可打开已处理的指定图库，原图可以离线。预览不会下载照片或模型，也不会扫描私人目录。API 和网页均监听 `127.0.0.1`。

## 界面预览

![桌面星环展示，照片卡片围绕星环排列](docs/images/star-ring.png)

截图均使用随源码提供的 SVG 演示素材。 [手机成长海报和循环展示](docs/UI_PREVIEW.md)

可选的 16 张 Pexels 成长摄影涵盖爬行、学步、亲子玩耍、阅读和生日。照片来自不同儿童，日期和地点为演示数据。下载时会在本地生成带摄影者署名和校验值的清单。 [公开样例说明](<docs/PUBLIC_GROWTH_SAMPLES.md>)

先运行一次本地预览创建 Python 环境。如需使用公开摄影样例，再执行以下命令。已有缓存可完全离线预览。

```powershell
apps\api\.venv\Scripts\python.exe -m pip install "Pillow>=11,<13"
apps\api\.venv\Scripts\python.exe scripts\prepare_growth_album.py --download
```

## 相册与地点地图

相册只保留**时间线／地点／成长记录**，不再显示主题分组按钮。后台模型索引仍保留，但不是额外的 UI 相册入口。[地点地图组件](<apps/web/src/features/album/PlaceMap.tsx>) 已接入 Leaflet 交互，不是静态地图占位图。

- 地图纵览自动适配所有地点，并聚合附近点；点击地点放大，桌面右侧展开该处照片，手机在地图下方展开。纵览／收起可返回。
- 默认使用离线 World Atlas／Natural Earth 公有领域底图。只有主动开启“街道底图（联网）”才请求 OpenStreetMap 瓦片并显示归属；不会上传照片，但瓦片服务会收到地图请求。
- 没有 GPS 的照片归入“未记录地点”相册，不推测、伪造或云端反查位置。公开样例的模拟点与真实 EXIF 来源明确区分。
- 桌面和移动视口已验证地图缩放、地点展开和收起。无 GPS 的样例仍可从相册打开，在线瓦片不可用时会回退到离线地图。 [验证范围](<docs/NAS_VALIDATION.md>)

## 更新相册

加了新照片后，一条命令完成增量处理与导出。

参照[配置模板](config/library.local.example.json)创建本地 `config/library.local.json`，填入原图来源与索引输出目录。

```powershell
.\project.bat update -Config ".\config\library.local.json" -Device GPU
```

已索引的照片复用，只处理新增部分。需要同步到 NAS 时，通过 `-Output` 或 `STAR_ALBUM_DEPLOY_SHARE` 显式指定共享目录。 [本地操作说明](<docs/WINDOWS_LOCAL_RUN.md>)

## 周岁宴循环展示

顶部导航新增第四个 Tab「循环展示」，可手动勾选照片、拖动排序，全屏循环播放，支持“周岁快乐”开场/结尾标题卡、慢推近和可选背景音乐（音频需自行放入 `state/slideshow/music/`）。详见[循环展示说明](<docs/SLIDESHOW.md>)。

## 命令速查

| 命令（接在 `project.bat` 后） | 用途 |
| --- | --- |
| `preview` | 启动本地预览，按可用性选择已处理样例、公开摄影缓存或内置插画 |
| `preview -Config path` | 浏览明确指定的已处理索引；原图无需在线 |
| `process [-Device CPU] [-Batch 1] [-Limit 16]` | 专用 SigLIP 环境处理公开样例；AUTO 读本地基准选择，无选择先 CPU |
| `process -Config path` | 处理用户明确配置的来源，不猜私人路径 |
| `status [-Config path]` | 只读状态；未处理时明确提示 |
| `nas` / `source` | NAS 代码包／源码包，不含图库、模型或运行数据 |
| `library-export -IncludePrivateData [-Config path]` | 显式导出索引、衍生图及可选 GPS 侧库；默认已处理成长样例 |
| `check` / `help` / `stop` | 离线测试／帮助／仅停止本工程预览 |

运行 `project.bat menu` 查看全部命令。高级 `index -Config path` 只建立索引。AI 处理需要单独准备模型环境和权重。

## 模型状态（2026-11-11）

- 最大档 Giant-opt/16-384 已完成官方权重校验、FP32 图文模型导出和 CPU/GPU 实测。本地基准选择 **Giant/384 FP32、GPU、batch 1**，16 张公开样例生成 1536 维特征。 [处理记录](<docs/AI_MODELS.md>)
- 同 4 张成长图、warmup 2/repeats 3、电池平衡模式，最大档 CPU/GPU 端到端分别约 0.1713/1.4239 图/秒；这是小样本设备比较，不是准确率或通用吞吐。NPU 实际拒绝 f32，只支持 f16/i8；坚持完整 FP32，不降精度、不报告虚构 NPU 吞吐。
- Base/16-224 的模型文件与原 profile 全部保留，历史 CPU/GPU/NPU 各 batch 1/4/8 真通过；不自动从最大档降到 Base。需要 CPU 时手动选择同一 Giant FP32 设备回退。
- 官方 Gemma 4 E2B INT4 OpenVINO 已校验权重并真实通过 4 张公开成长图 CPU/GPU 测试；该图在当前 NPU 编译栈失败，不代表 NPU 硬件损坏或 SigLIP NPU 不能用。小样本速度不是准确率，也不表示自动成长故事已上线。

模型与运行时均隔离在项目数据目录，不装进普通 API/NAS，也不下载 Ollama。详见[模型状态与实测](<docs/AI_MODELS.md>)。

## 安全与发布边界

只读兼容 Honey 严格 schema v1；主库不增加 GPS 列或表。可选地点侧库由明确 `process` 读取授权原图后生成，预览只读索引/衍生图。导出包可能包含精确 GPS；公开样例导出另保留摄影署名 JSON，仍必须显式 `-IncludePrivateData`。

浏览器临时导入不等于持久入库。照片、权重、索引和运行数据不进入代码包；源码同步只用白名单 `source` 包，私有图库包不能作为源码分享。NAS 升级先停写、一致备份，保留配置、数据、state 与成长记录，本机通过不等于 NAS/Docker 实机通过。

当前服务无登录或写入鉴权。NAS 使用时限制在可信局域网或 VPN 内，开放源码仓库时仅上传检查过的源码与配置模板。

详见 [Windows 操作](<docs/WINDOWS_LOCAL_RUN.md>)、[本地处理与验收](<docs/LOCAL_PHOTO_AI.md>)、[脚本分工](<scripts/README.md>)、[NAS 部署](<docs/NAS_DEPLOYMENT.md>)和[验证边界](<docs/NAS_VALIDATION.md>)。
