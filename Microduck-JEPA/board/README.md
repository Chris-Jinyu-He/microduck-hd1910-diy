# 在主板上复测 Tiny-JEPA

本文说明如何离线复测推理速度和结果一致性。用机器鸭摄像头在主板上预测小球位置，请看 [实时小球实验](LIVE.md)。只运行 [Mac 跟随控制台](../README.md) 无需在主板上安装推理环境。

这是独立的 CPU 离线验证工具。它循环回放保存的三帧输入，预测 400 毫秒后的小球位置。程序只读取指定的模型和样本，不联网，不取摄像头画面，不访问舵机或运动服务。Mac 上得到的结果仅代表 Mac 的 CPU，不能据此判定 RK3566 的性能。

## 所需文件与环境

下面是默认复测需要的目录结构。**复测样本需要另备**，可用文末的自备输入，也可在独立的训练副本中运行 [完整训练和导出](../retrain.py)，将同次生成的模型与样本配对使用。无需把训练环境或 PyTorch 放到主板上。

```text
Microduck-JEPA/
├── board/benchmark.py
└── models/
    ├── tiny_jepa.onnx
    └── sample.npz
```

使用已有的 Python 3、NumPy 和支持 CPUExecutionProvider 的 ONNX Runtime。只加载可信模型。从主板项目根目录运行以下命令，先核实实际环境。若使用虚拟环境，请先激活它。

```sh
python3 -c 'import platform, numpy, onnxruntime as rt; print(platform.machine(), numpy.__version__, rt.__version__, rt.get_available_providers())'
python3 board/benchmark.py
```

如果缺少模块，应先确认主板架构、Python 版本及可用的隔离环境。Linux ARM64、CPython 3.13 的新环境可参考 [安装说明](LIVE.md) 和 [锁定依赖](arm64-py313.lock)。系统里供运动服务使用的动态库不保证能直接从 Python 导入。

## 先看短测，再决定是否长测

默认逐条检查样本，每次输入一组三帧。这一步也作为预热。若与 Mac 参考值的最大绝对坐标差超过 0.001 像素，脚本跳过后续测速并以非零状态退出。先核对模型和样本版本、数据预处理和运行时版本。单次成功只说明计算能复现，不代表预测准确。

默认短测在预热后不限速推理 100 次。下面两项都需要手动运行。前一项在 5 Hz 下跑 10 秒，后一项持续 10 分钟，名义上有 3000 次执行机会。仅在设备保持静止、资源充足且系统无警告时做长测。按 Control+C 可中断。

```sh
python3 board/benchmark.py --hz 5 --duration 10
python3 board/benchmark.py --hz 5 --duration 600 --out jepa-replay-600.json
```

脚本不需要管理员权限。输出为终端 JSON。`--out` 只允许在已有目录中新建文件，路径已存在时直接拒绝。设备重启前应保留需要的临时报告。长测中的间隔用睡眠等待。超过一个时隙时跳过错过的机会，不补发密集推理。

| 字段 | 如何解读 |
| --- | --- |
| `model_sha256`、`input_sha256` | Mac 和主板比较时核对两个文件版本 |
| `validation.parity_ok`、`max_abs_delta_px` | 与 Mac 参考输出逐轴比较。没有参考值时均为 null |
| `validation.mean_error_px`、`p95_error_px` | 预测与未来真值之间的欧氏距离，单位为 64 × 64 网格上的像素。缺少真值时为 null |
| `timing.p50_ms`、`p95_ms`、`max_ms` | 单组输入的 CPU 推理与输出检查耗时，不含取帧、解码和传输 |
| `timing.replay_hz`、`missed_slots` | 含等待的实际回放频率及错过的执行机会。5 Hz 每帧预算为 200 毫秒 |
| `timing.inference_only_hz` | 平均推理耗时的倒数，不含等待，不能代表实时摄像头帧率 |
| `peak_rss_mib` | 本进程峰值常驻内存，包含 Python、依赖、样本与运行时。不是全机内存增量 |

## 自备输入

使用 `--input 自备数据.npz` 更换样本，`--model 模型.onnx` 更换同接口的可信模型。支持以下 NumPy 数组，统一为 float32，禁用 pickle。每组最多 1024 条。单线程 CPU 执行，每次只处理一条样本。

| 键 | 形状 | 内容 |
| --- | --- | --- |
| `frames` | [N, 3, 64, 64] | 必填。三帧灰度值在 [0, 1]，从旧到新，相隔 200 毫秒，亮球暗底 |
| `truth` | [N, 2] | 可选。最后一帧后 400 毫秒的真实 x、y，坐标范围 0 至 64 |
| `pred` | [N, 2] | 可选。Mac 用同一模型、同一顺序的输入算出的 x、y |

ONNX 模型需要一个名为 `frames` 的浮点输入，尺寸 [1, 3, 64, 64]，以及名为 `xy` 的浮点输出，尺寸 [1, 2]。首维可动态变化。重复播放相同数据只能检查持续运行的稳定性，不会增加独立测试样本数。
