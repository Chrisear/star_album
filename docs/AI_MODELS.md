# 本机模型状态与实测边界（2026-11-11）

## 1. 当前结论：最大档真实通过，设备失败单独保留

**SigLIP2 负责可缓存的图文特征；Gemma 负责可选描述/故事草稿。** 不把所有照片都交给生成模型，也不以模型相似度猜身份、家庭关系或真实成长里程碑。相册显示时间线／地点／成长记录／循环展示四个入口，后台特征与视觉组仍保留，不显示主题分组入口。

| 模型/路径 | 已核实状态 | 不应声称 |
| --- | --- | --- |
| SigLIP2 Giant-opt/16-384 | 完整官方 FP32 双 shard、真实图文双塔导出、CPU/GPU batch 1 实测通过；配置选择 GPU batch 1，16 张成长图重建已完成 | 4 图设备基准不是准确率；NPU f32 实际失败，不冒充通过 |
| SigLIP2 Base/16-224 | 375,187,970 参数、768 维；历史 CPU/GPU/NPU 各 batch 1/4/8 全通过；原 profile/全部文件保留 | 不从最大档自动降级 Base，不混用 768/1536 维特征 |
| 官方 Gemma 4 E2B INT4 OpenVINO | 约 4.3 GB 权重已校验；真实 4 张公开成长图 CPU/GPU 通过 | 不是大样本准确率，也不是自动成长故事已上线 |
| 同一 Gemma 图的 NPU 路径 | 当前模型/driver/compiler 组合在编译阶段失败 | 不等于 NPU 硬件坏或所有模型不能用；SigLIP NPU 已真通过 |
| Ollama | 旧下载失败、未完成实测；当前不下载、不作为依赖 | 不能写 Ollama Vulkan 已跑通或当前默认采用 |

模型与隔离运行时都放在项目数据目录，**不安装到普通 API 或 NAS 环境，不打进代码包**。现有 CLIP 仅是兼容代码，不是新的默认处理路线。普通 `preview/status/check` 不下载或运行模型。

## 2. 硬件与测量口径

本机为 Windows 11、Core Ultra 9 285H（16 核/16 线程）、Intel Arc 140T 集显、Intel AI Boost NPU，约 63.49 GiB 可见系统内存。已报告 GPU 驱动 32.0.101.8826、NPU 驱动 32.0.100.5540；兼容结论绑定当前软硬件版本，不推导所有版本都可用。使用项目 Python 环境，不依赖 PATH 中旧 Python。

集显共享系统内存；设备名称里的“32 GB”不等于 32 GB 独立显存。**进程 RSS／系统 used memory 不是 GPU VRAM**，也不能把系统内存和共享显存相加预算。下面 Gemma 实测是在 battery／balanced 状态，未改电源设置；接电/温度/后台负载变化应重新测量。

## 3. Base SigLIP2：真实设备与成长样例

当前已验证的 Base 仓库为 `google/siglip2-base-patch16-224`，固定版本 `75de2d55ec2d0b4efc50b3e9ad70dba96a7b2fa2`。整套图文模型 375,187,970 参数、输出 768 维；不能把视觉塔名字当作双塔完整参数量。真实 CPU/GPU/NPU 每个设备的 batch 1/4/8 都已通过，不再只是硬件探测或随机小网络结果。

历史 Base GPU、batch 4 曾处理 16 张成长图，输出 13 个后台视觉组；当前[处理报告](<../data/benchmarks/growth-sample-library/processing-report.json>)已更新为 Giant GPU、batch 1：16 张全部重建、1536 维、10 个后台组，embed 错误 0；地点仍 16 个 demo 记录/3 城，复用全部地点缓存、0 次原图重读。UI 不显示这些组，也不把相似度当成身份/事件结论。

[Base 基准脚本](<../scripts/benchmark_siglip.py>)现默认成长 manifest，并将新输出隔离到 `data/benchmarks/results/growth-base`，不覆盖旧 NASA 历史。`--manifest/--results-dir` 显式传给每个 worker；严格验证 SHA/来源许可/数据集身份，8 条中文成长查询只作小样本检索检查，不冒充已标注准确率。缺成功 JSON 或非零退出不能被旧成功结果掩盖。Gemma 基准的默认 manifest 也已改为成长样例，既有真实 4 图数据不因此重算或改变。

**38.21 图/秒是先前 NASA 16 图 GPU4 的端到端历史测量，不是当前成长图库的吞吐。** 不跨数据集/模型/电源状态搬用该数字，也不能由热向量点积速度推导真实编码或全库聚类速度。

公开成长图库是不同儿童的 Pexels 摄影，不是一名孩子的成长史，日期及三城均显式模拟；见[许可与样例说明](<PUBLIC_GROWTH_SAMPLES.md>)。16 张公开照片不足以证明真实家庭图库效果；中文 Top-k 检索、错误检索、身份/场景偏差仍需单独授权评测。

## 4. 最大档 Giant-opt：完整 FP32 真实校验与设备结果

用户要求的官方最大权重已全部下载并核验：

```text
repository       google/siglip2-giant-opt-patch16-384
revision         a713301b217d38485fb2204c808367d10bc3cc40
完整双塔参数量    1,871,885,426
特征维度          1536
FP32权重          两个shard，共7,487,676,408 bytes，固定官方SHA全部通过
当前选择          Giant/384 FP32，GPU，batch 1
```

[导出成功 marker](<../data/models/siglip2/giant-opt-patch16-384/openvino/export.json>)已真实存在且 `status=ok`，并非未来计划文件。固定官方 LFS SHA、完整 loading_info、实际参数 count 门控均通过；保存 `compress_to_fp16=false`、`integer_quantization=false`，两塔 F32 存储，图像/文本 bin 分别 4,654,639,480 / 2,832,902,708 bytes。

真实首张成长摄影的 Torch CPU 输出为 1×1536。与已序列化 OpenVINO CPU 图像塔的余弦为 **0.9999999404**，同 checkpoint 文本塔为 **1.0**。导出 worker 墙钟 134.364 秒（`export_total_s` 阶段 128.797 秒），进程 peak RSS **22,119,133,184 bytes，不是 VRAM**。详见[导出结果](<../data/benchmarks/results/siglip-max-export.json>)。

同 4 张真实成长图、batch 1、warmup 2/repeats 3、battery/balanced，CPU/GPU 同一 export run-ID `2dc71c26bcac4cf9adc9321f136689f3`，请求 f32 且 resolved float32：

| 指标 | CPU | GPU |
| --- | ---: | ---: |
| 稳态端到端吞吐 | 0.171318 图/秒 | 1.423898 图/秒 |
| 端到端每图中位延迟 | 5826.635 ms | 671.831 ms |
| 纯推理吞吐 | 0.174654 图/秒 | 1.993584 图/秒 |
| compile | 5.490 秒 | 38.051 秒 |
| first request | 6.761 秒 | 0.573 秒 |
| 进程 peak RSS | 9,841,258,496 bytes | 6,637,420,544 bytes |

[CPU](<../data/benchmarks/results/siglip-max-CPU-b1.json>)与[GPU](<../data/benchmarks/results/siglip-max-GPU-b1.json>)跨设备向量最小余弦 **0.9999998808**、平均 1.0、最大绝对差约 **2.2247×10⁻⁵**，见[同批比较](<../data/benchmarks/results/siglip-max-selection.json>)。这只是 4 图设备一致性/速度，不是准确率或任意图库吞吐；RSS 也不是 VRAM。

[NPU 实际结果](<../data/benchmarks/results/siglip-max-NPU-b1.json>)为失败：`Wrong value f32 ... Supported values: f16, i8`。插件不接受最大档 f32 请求，因此不降为 f16/i8、不输出 NPU 吞吐，也不以 CPU/Base 代替 NPU 成功。Base FP16 NPU 真通过，故不能归因为 NPU 硬件损坏。

[本地选择配置](<../data/benchmarks/results/local-model-choice.json>)已启用 Giant/384 FP32 GPU B1；[首次重建记录](<../data/benchmarks/results/siglip-max-first-reindex.json>)确认 16 张成长图重建完成、10 个后台组，全部阶段错误 0。[只读库验证](<../data/benchmarks/results/siglip-max-library-verification.json>)确认全部向量1536维且归一化、照片ID不变、Base缓存仍在。随后[无变化复跑](<../data/benchmarks/growth-sample-library/processing-report.json>)新增编码0、编译0、GPS重读0，耗时约0.548秒；日常处理报告始终代表最后一次命令。CPU 是**手动选择的同 Giant FP32 设备回退**，不自动降到 Base。

[下载脚本](<../scripts/download_siglip_max.py>)仍只有显式 `--download` 才联网；[验证脚本](<../scripts/benchmark_siglip_max.py>) native/export/benchmark 全离线，18 项 Mock 仅证明流程，真实验证另以上述落盘证据确认。详见[最大档完整说明](<SIGLIP_MAX.md>)。

中文[定性检索](<../data/benchmarks/results/siglip-max-growth-retrieval.json>)另对16张公开照片运行8条动作／物品查询，保留Top5：爬行、穿鞋、积木、阅读、画画和生日等可回看对应结果；也观察到“公园牵手走路”首项误排为公园泡泡图、实际牵手图第二。最大参数不保证细粒度动作准确，不把这组未严格标注演示集计作准确率，余弦不是概率。

## 5. Gemma：真实 4 图 CPU/GPU 测试与 NPU 失败

官方仓库 `OpenVINO/gemma-4-E2B-it-int4-ov`，固定版本 `81a7dc381261ebcea9aac4849aac35496475b389`；约 4.3 GB 权重已完成校验。当前使用独立 OpenVINO GenAI 环境，不需要 Ollama 服务。

测试使用 4 张公开成长图、单请求、图片长边 768、最多 48 个新 token、warmups=2，battery／balanced。稳定阶段包含该脚本定义的图像预处理与生成，不把冷加载/编译混作稳态吞吐；冷请求在原始结果单独列出。

| 指标 | CPU | GPU |
| --- | ---: | ---: |
| 4 图平均端到端延迟 | 7.2728 秒/图 | 1.4305 秒/图 |
| 稳态吞吐 | 0.1374 图/秒 | 0.6977 图/秒 |
| pipeline 加载/编译 | 13.375 秒 | 66.453 秒 |
| 进程 RSS 峰值 | 约 4.4196×10⁹ bytes | 约 6.7410×10⁹ bytes |

RSS 不是独立或共享显存实测；加载/编译与首轮开销在实际体验中仍存在。**只有 4 张，不是准确率、全图库吞吐或质量优于其他模型的结论。** 描述可能产生人物身份/关系/场景幻觉，只能作为可编辑草稿，不自动写成真实成长事件。

NPU 在当前这张模型图上失败于 VPUX `MultiClusterStrategyAssignment` 编译，报 `ZE_RESULT_ERROR_INVALID_NULL_POINTER`。这是当前模型、驱动与编译器兼容性失败；没有可报告的 NPU 吞吐，不应说 NPU 硬件损坏、全不能用或偷偷切 CPU 后算作 NPU 成功。SigLIP NPU 的真实通过与此结论并不矛盾。

原始记录：[CPU](<../data/benchmarks/results/gemma-e2b-cpu.json>)、[GPU](<../data/benchmarks/results/gemma-e2b-gpu.json>)、[NPU 失败](<../data/benchmarks/results/gemma-e2b-npu.json>)及[汇总](<../data/benchmarks/results/gemma-e2b-summary.json>)。各记录保留样本、耗时、资源与错误，不把成功的进程启动或设备枚举当作模型推理通过。

## 6. 功能、缓存与隐私边界

- 文件 ID、内容哈希、时间、尺寸、方向与 GPS 由确定性代码处理，不需要大模型。真实 GPS 只在用户明确 `process` 时读取授权原图；缺失不伪造，不云端地理编码。
- 主库严格 v1 保持不变；[地点 writer](<../apps/api/app/library/geography.py>) 写可选侧库，[纯标准库读取服务](<../apps/api/app/services/place_catalog.py>) 只按 source/active/hash 读取。固定公开样例才允许显式 demo 坐标，且标记来源。
- 向量缓存绑定内容 hash、模型版本、分辨率、预处理与精度。换成 1536 维 Giant 后不能沿用 768 维 Base 特征；同维度不同模型也不能混用。稳定照片 ID、人工成长记录不应因换模型丢失。
- 描述/OCR 与视觉特征分别缓存。升级描述模型不应让全库重新编码；相似照片不等于重复文件，不据此自动删除。
- SigLIP 是图文编码器，不生成故事；Gemma 不替代稳定向量索引。任意中文语义查询需要运行匹配的文本塔，不能宣称仅 NAS 索引就能完成任意语义搜图。
- 当前描述测试不等于 UI 已接入自动故事/OCR/身份识别；这些功能必须另行验收，不从模型可运行直接推导上线。

## 7. NAS 与后续验证

继续采用**电脑 AI、NAS 展示**。NAS 不装模型/推理环境，不挂载原图；代码包排除 AI worker，包含轻量 API、纯标准库地点 helper 与公共离线底图代码，不包含照片/权重/data。授权图库导出可含精确 GPS 侧库与样例摄影署名，仍要求 `-IncludePrivateData`。

Giant 官方权重、真实图文 FP32 双塔及 CPU/GPU 校验已完成，16 张成长图重建也有成功报告；NPU f32 失败如实保留。最新完整 check 为 141 项：140 通过、1 个实际 symlink 权限案例跳过，导出 13 项全过，类型/结构/原星环不变量与生产构建通过。后续仍需更大授权样本的中文检索/描述质量与接电性能比较；Gemma NPU 的模型图编译兼容需独立调查。NAS/Docker 尚无实机验收，最终代码包/SHA 必须以收尾后重新生成的实际产物为准。

详见[本地处理](<LOCAL_PHOTO_AI.md>)、[Windows 操作](<WINDOWS_LOCAL_RUN.md>)与[验证范围](<NAS_VALIDATION.md>)。本次文档更新不执行下载、模型、服务或用户图库导出。
