# 星环相册

星环相册是一款本地优先的家庭相册。你可以用可旋转的星环回看照片，按时间和地点浏览相册，为成长事件制作海报，或为聚会编排循环片单。

当前版本为 **V1.3 / UI V0.13**。Windows 可一键启动本地预览，界面适配桌面、手机和平板浏览器。照片处理在电脑上完成，也可以将准备好的相册部署到 NAS 浏览。

## 界面预览

![桌面星环展示，演示照片卡片围绕星环排列](docs/images/star-ring.png)

截图使用随源码提供的 SVG 演示素材。 [手机成长海报与循环片单](docs/UI_PREVIEW.md)

## 快速开始

准备 **Windows、Node.js 22.12+ 和 Python 3.10+**。下载源码后，双击 [project.bat](project.bat)。也可在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/Chrisear/star_album.git
Set-Location .\star_album
.\project.bat
```

首次启动会创建项目内的 Python 虚拟环境并安装依赖，可能需要联网。全新检出会显示内置插画，体验演示无需准备原图、AI 权重或 NAS。网页和 API 均监听 `127.0.0.1`，实际端口以终端输出为准。

使用时保持启动窗口开启。按 Enter 或运行 `.project.bat stop` 停止服务，运行 `.project.bat menu` 查看其他操作。 [Windows 操作指南](docs/WINDOWS_LOCAL_RUN.md)

## 主要功能

| 功能 | 用法 |
| --- | --- |
| 星环展示 | 拖动旋转，滚轮或双指缩放，点选卡片查看照片详情和相似照片推荐。 |
| 时间线与地图 | 按拍摄月份回看照片，或在地图上点选地点打开相册。没有 GPS 的照片归入「未记录地点」。 |
| 成长记录 | 创建或编辑成长事件，选择照片、封面与主题，浏览分页海报并导出 PNG。 |
| 循环展示 | 勾选照片，用按钮或桌面拖动调整顺序，再全屏播放。支持视频、开场和结尾标题卡，以及可选背景音乐。 [播放说明](docs/SLIDESHOW.md) |

## 使用自己的图库

将 [图库配置模板](config/library.local.example.json) 另存为 `config/library.local.json`，填写照片来源和索引目录。准备好本地 AI 环境与权重后，先处理，再预览。

```powershell
.\project.bat process -Config .\config\library.local.json
.\project.bat preview -Config .\config\library.local.json
```

预览读取已生成的索引和衍生图，原图可以离线。以后新增照片可用 `update -Config` 增量处理并导出快照。如需同步到 NAS，通过 `-Output` 或 `STAR_ALBUM_DEPLOY_SHARE` 指定共享目录。 [本地处理指南](docs/LOCAL_PHOTO_AI.md) · [NAS 部署指南](docs/NAS_DEPLOYMENT.md)

也可以按需下载 Pexels 公开摄影样例。下载脚本会记录来源、摄影者和校验值，相册为样例使用模拟日期与地点。 [公开摄影样例](docs/PUBLIC_GROWTH_SAMPLES.md)

## 本地数据与部署

- 星环中的「导入照片」适合临时浏览，所选文件仅在当前页面使用。持久图库通过本地命令显式建立。
- 地点地图默认使用离线底图。启用「街道底图（联网）」后，浏览器才向 OpenStreetMap 请求地图瓦片。
- 图库导出可能包含衍生图和精确 GPS，需要显式指定 `-IncludePrivateData`。将照片、权重和本地运行数据保存在被忽略的目录中。分享项目源码时可使用 `project.bat source`。 [Git 忽略规则](.gitignore)
- NAS 上的 API 没有登录或写入鉴权，请在可信局域网或 VPN 内使用。成长事件和播放片单保存在独立的 `state/` 中，升级时应一并备份。 [部署与备份说明](docs/NAS_DEPLOYMENT.md)

## 开发与验证

前端使用 React、TypeScript 和 Vite，星环由 Three.js 渲染，地图使用 Leaflet。后端使用 FastAPI 和 SQLite。

| 目录 | 职责 |
| --- | --- |
| [apps/web](apps/web) | 星环、相册、地图、成长海报和播放器 |
| [apps/api](apps/api) | 图库读取、媒体接口、成长记录与片单 |
| [packages/contracts](packages/contracts) | 前端使用的 API 数据类型 |
| [scripts](scripts) | Windows 启动、照片处理、检查与打包 |
| [deploy](deploy) | Docker Compose 和 NAS 部署模板 |

首次预览会创建 Python 环境。需要运行完整检查时，先安装测试依赖。

```powershell
.\apps\api\.venv\Scripts\python.exe -m pip install -r .\apps\api\requirements-test.txt
.\project.bat check
npm.cmd run build:web
.\project.bat preview -NoBrowser -SmokeTest
```

| 更多文档 | 内容 |
| --- | --- |
| [脚本说明](scripts/README.md) | 命令参数、公开样例和导出流程 |
| [模型说明](docs/AI_MODELS.md) | 模型准备、设备兼容性与基准结果 |
| [部署验证范围](docs/NAS_VALIDATION.md) | 已验证的本地行为和 NAS 验收范围 |

## 参与贡献

欢迎通过 [Issues](https://github.com/Chrisear/star_album/issues) 提交问题或功能建议，也欢迎通过 Pull Request 提交修复。报告问题时请注明系统、浏览器、复现步骤和预期结果，优先使用内置演示复现，避免上传私人照片、配置、数据库或含精确位置的截图。

提交改动前，请至少运行与改动有关的检查，并在 Pull Request 中说明验证结果。

## 许可证

项目许可证待确定。第三方依赖、底图与可选摄影素材遵循各自的许可。 [公开摄影样例许可](docs/PUBLIC_GROWTH_SAMPLES.md)
