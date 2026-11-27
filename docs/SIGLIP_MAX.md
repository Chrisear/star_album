# 最大 SigLIP2：完整 FP32 双塔与真实设备结果（2026-11-11）

## 当前结论与固定目标

最大 Giant 已完成官方权重校验、真实照片/文本参考、FP32 双塔导出及 CPU/GPU batch 1 基准，**不再是仅有 Mock 或下载计划**。当前[本地选择配置](<../data/benchmarks/results/local-model-choice.json>)选择 Giant/384 FP32 GPU B1；最新[处理报告](<../data/benchmarks/growth-sample-library/processing-report.json>)已确认 16 张公开成长图重建完成、1536 维、10 个后台视觉组、全部阶段错误 0。UI 不显示后台组。

| 固定项目 | 已核对结果 |
| --- | --- |
| 官方仓库 | `google/siglip2-giant-opt-patch16-384` |
| revision | `a713301b217d38485fb2204c808367d10bc3cc40` |
| 完整参数量 | 1,871,885,426（约18.72亿） |
| 官方 safetensors | 2个F32 shard，共7,487,676,408bytes；固定官方SHA全部通过 |
| vision | hidden1536、40层、FixRes384 |
| text | hidden1152、27层、projection1536、64tokens |
| IR存储 | FP32，`compress_to_fp16=false`，`integer_quantization=false` |
| 输出维度 | 1536；不能混用Base的768维缓存 |

CPU 是**手动选择的同 Giant FP32 设备回退**，不是自动换 Base。Base 原 profile、权重与已有文件全部保留；最大档失败不暗中降模型或精度。

## 1. 已存在的真实导出证据

[导出 marker](<../data/models/siglip2/giant-opt-patch16-384/openvino/export.json>)已真实存在，`status=ok`、`real_photo_sanity_passed=true`，export run-ID 为 `2dc71c26bcac4cf9adc9321f136689f3`。这不是未来占位文件。

- 两个官方 shard 分别4,994,453,512与2,493,222,896bytes，F32，逐文件SHA与固定官方LFS SHA一致；完整loading_info与实际参数count门控实际通过，没有缺权重后的随机初始化替代。
- 两塔保存为FP32，image bin **4,654,639,480bytes**、text bin **2,832,902,708bytes**；四个IR的size/SHA保存在marker中，拒绝整数压缩或FP16权重压缩。
- 真实首张授权成长摄影经官方预处理后，Torch CPU得到有限、非零 **1×1536** 输出；与重新加载的serialized CPU图像塔余弦 **0.9999999404**，同checkpoint文本塔 **1.0**。
- 导出worker墙钟 **134.364s**，内部`export_total_s`阶段 **128.797s**。peak进程RSS **22,119,133,184bytes**，是进程内存而非GPU VRAM。

原始证据：[实际照片native forward](<../data/benchmarks/results/siglip-max-real-call-native.json>)、[导出worker结果](<../data/benchmarks/results/siglip-max-export.json>)与上述marker。原生forward证明实际模型可计算，不是稳态吞吐；导出一致性也不是检索准确率。

## 2. CPU/GPU：同4张成长图的FP32实测

同一官方checkpoint、同export run-ID、同4张公开成长图、batch1、warmup2/repeats3、battery/balanced。CPU/GPU请求`INFERENCE_PRECISION_HINT=f32`，已解析配置为float32；CPU8线程、单stream。

| 指标 | CPU B1 | GPU B1 |
| --- | ---: | ---: |
| E2E吞吐 | 0.171318图/秒 | 1.423898图/秒 |
| E2E每图中位延迟 | 5826.635ms | 671.831ms |
| 纯infer吞吐 | 0.174654图/秒 | 1.993584图/秒 |
| compile | 5.490s | 38.051s |
| first request | 6.761s | 0.573s |
| peak进程RSS | 9,841,258,496bytes | 6,637,420,544bytes |

[CPU完整记录](<../data/benchmarks/results/siglip-max-CPU-b1.json>)与[GPU完整记录](<../data/benchmarks/results/siglip-max-GPU-b1.json>)保留逐批raw时间、照片身份/哈希、向量、设备配置和电源信息。[跨设备比较](<../data/benchmarks/results/siglip-max-selection.json>)显示最小余弦 **0.9999998808**、平均 **1.0**、最大绝对向量差 **2.2247×10⁻⁵**。

**只有4张，不是准确率、任意图库的通用吞吐或全部batch/设备都通过的承诺。** 当前只据实报告B1，不将示例命令中的B4当成已验证。RSS/系统内存不是VRAM；下载、文件散列、import、compile、first/warmup不计入steady吞吐，冷启动成本仍须单独考虑。

## 3. NPU：实际拒绝f32，不降精度冒充成功

[完整模型NPU请求结果](<../data/benchmarks/results/siglip-max-NPU-b1.json>)为`status=failed`，实际错误：

```text
Wrong value f32 for property key INFERENCE_PRECISION_HINT.
Supported values: f16, i8
```

这是当前插件不接受最大档f32请求，在推理前失败，**没有NPU吞吐**。坚持用户FP32要求，不改成f16/i8，不用synthetic、Base或CPU冒充NPU成功。Base FP16 NPU已真实通过，因此不归因为NPU硬件坏或所有模型不能用。

Gemma NPU是另一项模型图VPUX编译兼容失败，不能与此处“拒绝f32配置”混成一个原因；详见[模型记录](<AI_MODELS.md>)。

## 4. 16张成长图的最大档重建

[当前处理报告](<../data/benchmarks/growth-sample-library/processing-report.json>)记录：Giant/384 FP32、GPU B1，原图索引unchanged16，embedded16/errors0，10个后台组/16张，地点demo16/3城、reused16/read0/errors0。整个process报告72.507s，其中compile49.569s；这是一次完整处理过程，不与4图warm benchmark混为同一计时口径。

换模型需要按新model_key重算视觉特征，不能因源照片hash未变就复用Base向量；地点、照片ID、人工成长记录不因此迁移或丢失。该样例来自不同儿童，日期/地点明确模拟，不是一名孩子真实成长史，见[样例与许可](<PUBLIC_GROWTH_SAMPLES.md>)。模型真实可用不代表自动生成真实事件或身份关系。

配置选择、导出marker、处理报告是不同证据；配置更新本身不能证明重建结束，必须核对实际报告中的模型、embedded数量与错误。运行状态字段由处理流程维护，文档不改数据。

## 5. 按需复现：显式下载，验证全离线

[下载脚本](<../scripts/download_siglip_max.py>)只有`--download`才联网；[基准入口](<../scripts/benchmark_siglip_max.py>)的native/export/benchmark均离线，不安装依赖、不扫描私人目录、不改正在运行的索引。使用已有Torch/OpenVINO/Transformers的隔离环境，不使用API venv运行真实模型；避免与其他大型推理并行。

以下是**按需操作示例，不是文档更新时再次执行**；现有真实结果已在上方列出：

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONIOENCODING='utf-8'
$python = '.\data\ai-runtime\siglip\.venv\Scripts\python.exe'

# 只有需明确下载/续传时才运行；无此开关不隐式联网
& $python scripts/download_siglip_max.py --download

# 离线真实参考与完整双塔导出；marker成功后才可benchmark
& $python scripts/benchmark_siglip_max.py --native --timeout 1800
& $python scripts/benchmark_siglip_max.py --export --timeout 7200
& $python scripts/benchmark_siglip_max.py --benchmark --devices CPU GPU --batches 1 --count 4 --warmup 2 --repeats 3 --timeout 1800

# 可明确复现NPU失败；不要期待脚本偷偷改成f16/i8
& $python scripts/benchmark_siglip_max.py --benchmark --devices NPU --batches 1 --count 4 --warmup 2 --repeats 3 --timeout 1800
```

可显式指定`--manifest <JSON>`、`--results-dir <dir>`；默认[成长manifest](<../data/benchmarks/growth-sample-photos/manifest.json>)只允许所列受限相对JPEG、来源/许可/署名/SHA，拒绝路径逃逸与缺图/篡改，无联网回退。`--model-dir`不跳过固定官方repo/revision/完整F32架构与权重门控。新实验用独立结果目录，避免覆盖当前选择证据。

Base基准现默认成长manifest，输出隔离到`data/benchmarks/results/growth-base`；CLI把manifest/results-dir传入每个worker，校验SHA/provenance/数据集身份，8条中文成长查询仅为小样本检查。不跨数据集误用历史NASA38.21图/秒，也不在无成功JSON/非零退出时复用旧成功。

## 6. 导出、计时与进程门控

1. HF/Transformers离线、`local_files_only=True`、`trust_remote_code=False`。调度CLI仅导入标准库，真实模型只在独立worker内加载。
2. 固定官方两个LFS SHA、F32 safetensors header、完整参数总数及loading_info；不只信任可编辑manifest。
3. 官方RGB/EXIF orientation/384bilinear/rescale1/255/mean-std .5；第一张真实授权照片做native CPU FP32参考，文本使用同checkpoint tokenizer与64tokens。
4. 分别导出vision/text到run-ID staging，保存`compress_to_fp16=False`；重读serialized IR，检查F32/no FakeQuantize/低精度常量，真实图像/文本余弦均须≥.999。
5. 全部通过才发布四个IR及最后原子成功marker；benchmark再次核对size/SHA/marker。设备不能接受或无法确认f32时如实失败，不降模型/精度。

计时拆分文件核验/import/load/compile/first/warmup/steady。pure infer含同步infer、输出复制与finite/shape检查，不含decode/resize/L2；warm E2E含照片解码/官方预处理、infer及显式L2。文本塔不逐照片重复运行。若末batch补齐，分开记录unique照片和padding，吞吐分母含padding；每图延迟是同步batch延迟除batch，不是独立并发请求延迟。

Windows原生teardown可能停滞：worker在模型frame内同步原子写JSON、flush/fsync日志后`os._exit`；调度CLI只收本轮run-ID、mtime与exit0成功。超时仅终止本轮拥有的PID树（Windows taskkill /T，POSIX独立进程组），不按名称全局杀进程、不遗留worker再并行启动。日志file-backed；旧JSON或一句完成日志不能冒充本轮成功。

## 7. 自动检查与剩余边界

[最大档测试](<../apps/api/tests/test_siglip_max.py>)18项、downloader14项、BaseSource16项均已纳入最新full check；这些Mock/合成测试不运行真实模型/网络，真实结果由第1～4节独立证明。[测试汇总](<../.local-run/place-map-verification/test-summary.json>)记录141项/140通过+1实际symlink权限skip，另有Mock拒绝覆盖；导出13项全过，类型/结构/原星环不变量和生产构建通过，见[完整日志](<../.local-run/final-check.log>)。

本机可用不等于NAS实机或大样本准确率已验收。没有改旧工程/NAS/私人图库；模型与运行时仍隔离在项目数据目录，不进API/NAS代码包。最终源码/NAS包在收尾后重新生成，以新产物清单/SHA为准，不拿旧ZIP作本轮最终凭据。详见[NAS部署](<NAS_DEPLOYMENT.md>)与[验证边界](<NAS_VALIDATION.md>)。
