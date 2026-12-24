# Microduck HD1910 · 平脚版机器鸭复刻指南

[English](README.md) · **简体中文**

我用 15 颗飞特 HD1910 舵机、一块 Radxa ZERO 3W 主控板和一台拓竹 P2S，做了这只双足机器鸭。这里记录了我买了哪些零件、怎样修改原图纸的配合尺寸，以及装好后如何在 Studio 里确认 15 个关节和 IMU 都有实时反馈。

<p align="center">
  <img src="docs/images/microduck.png" width="30%" alt="用颜色区分零件的平脚版 Microduck 装配渲染图">
  <img src="docs/images/microduck-built.jpg" width="33%" alt="我装好的浅蓝色机器鸭，脚底为白色 TPU">
</p>

[采购清单](data/bom.csv) · [打印指南](docs/printing.md) · [图解装配](docs/assembly.md) · [写卡与开机](docs/system.md) · [调零支架](fixture/HD1910_ZERO.stl) · [Codex 技能](#codex-技能)

**建议先打 `00P` 试片。** 只用约 5 克 PLA，就能试装两种轴承，核对相机和主板孔距，再看看舵机背面的凸台能不能放进去。测完这几处，再决定腿部和头部用哪组零件。

**本次复刻验收到 Studio 静态检查为止。** 自主平衡和稳定行走尚未验证。

## 我用的硬件

| 部位 | 配置 |
| --- | --- |
| 机械方案 | [机械行者 Robo 的飞特版 CAD 快照](https://github.com/fanhao375/microduck-replica-cad/tree/da5d495329a463b4399998c994592c418dfb2bbf)，2026-12-16 拓竹摆盘，平脚，上腿为舵机后凸台留出空间 |
| 主控 | Radxa ZERO 3W，RK3566，1 GB 内存，带 40 针排针，无 eMMC，64 GB microSD |
| 关节和结构 | 飞特 HD1910 舵机 15 颗，金属结构件 7 件套一组 |
| 轴承 | 大轴承 16 × 22 × 4 mm 共 11 只，小轴承 10 × 15 × 3 mm 共 3 只，尺寸按内径 × 外径 × 厚度排列 |
| 扩展与供电 | Robot HAT、含电池触点板的 HUB 套件、独立 `imu_to_dxl` 姿态模块、NP-F550 电池 |
| 头部 | IMX219 160° 摄像头和 15 cm 排线、VL53L5X V2 测距模块、8 Ω 2 W 扬声器 |
| 打印 | 拓竹 P2S，0.4 mm 喷嘴，纹理 PEI 板，PLA 和 TPU 95A |

对照[完整采购清单](data/bom.csv)拆包，先数清套件里已有的线束、铜柱和螺丝，再补缺件。部分 HAT 自带 IMU，需按镜像配置核对实际使用的姿态模块。FE-URT-2 用于桌面调试。做平脚版可以跳过轮子、轮胎和 6 × 12 × 3 mm 轴承。

## 重建五盘模型

我在 Apple 芯片的 Mac 上使用 Python 3.12。下载仓库后，在根目录打开终端运行以下命令。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python tools/rebuild.py --download
```

[重建工具](tools/rebuild.py)会下载固定版本的原始 3MF，核对文件大小和 SHA-256，应用[配合尺寸改动](tools/geometry/)和[摆盘数据](data/layout.json)，最后逐盘回读验证。整个过程在本地运行，不会连接打印机。

已有[原始 3MF](https://github.com/fanhao375/microduck-replica-cad/blob/da5d495329a463b4399998c994592c418dfb2bbf/打印/microduck-飞特版-%20机械行者%20拓竹摆盘BambuStudio2026-12-16修改.3mf)时，把原文件命名为 `FT.3mf` 放在仓库根目录，别用切片软件另存。把最后一条命令换成 `python tools/rebuild.py --source ./FT.3mf` 即可离线重建。再次生成时可加 `--out build/print-v2`，保留前一次的结果。

| 盘号 | 包含零件 | 件数 | 切片估算用料 |
| --- | --- | ---: | ---: |
| `00P` | 配合试片 | 1 | PLA 4.69 g |
| `01P` | 面板、头颈支架、髋部连接件和电源支架 | 10 | PLA 61.19 g |
| `02P` | 上腿、小腿、踝叉和脚骨架 | 8 | PLA 67.30 g |
| `03P` | 头壳、躯干外壳、硬下巴和眼圈 | 6 | PLA 137.26 g |
| `04` | 左右脚底、上嘴软垫和软下巴 | 4 | TPU 95A 25.13 g |

实际装机用 **24 件 PLA 和 4 件 TPU**。算上试片，我的切片记录合计约 **270.44 g PLA 和 25.13 g TPU**。备料时给支撑差异和补打留些余量。

- **`build/print/plates/`** 里是五盘未切片的 3MF。逐盘导入 Bambu Studio，保留各件相对位置，选择打印机和耗材预设。
- **`build/print/parts/`** 里是同样的 29 件，拆成单独的 STL，方便补打。
- **`build/print/options/`** 里有 4 个替换件和 6 个轮滑选装件。[STL 索引](data/parts.csv)列出了全部 39 个文件。

我的 P2S 用 0.24 mm 层高，`00P` 不加支撑，另外四盘用自动树状支撑。打印 TPU 95A 时，我用外置料架直连进料。开打前请核对[每盘的切片参数](docs/printing.md#切片参数)，预览首层。

### 用试片选对零件

| 试片冷却后检查 | 怎么选 |
| --- | --- |
| 舵机背面是否有直径约 5 mm、高约 2.5 mm 的凸台？ | 有凸台就保留 `02P` 的 `27a_pin` 和 `27b_pin`。若外壳需要原孔位，只把这两件换成 `options/02FP/` 里的 `27a` 和 `27b`。 |
| 固定镜筒能穿过 17.5 mm 试孔，却卡在标准面板上？ | 用 `options/07P/` 里的两个直通件**成对替换**。用 `10_wide.stl` 替换 `01P` 的 `10.stl`，用 `2_wide.stl` 替换 `03P` 的 `2.stl`。 |

## 装配顺序

装配前断开电池、外接电源和 USB。让鸭子背对自己，右手边就是鸭子的右腿。我按这个方向分左右件。**`P37` 只打一件**。`P30a` 和 `P30b` 是左右脚底的打印件编号，舵机 ID `30` 对应颈部俯仰。

| 腰和电源 | 两条腿 | 头颈 | 合壳 |
| :---: | :---: | :---: | :---: |
| ![电池滑轨和分线板](docs/images/step-03.png) | ![双腿接回髋部](docs/images/step-08.png) | ![头部支承和轴承](docs/images/step-10.png) | ![试合外壳](docs/images/step-14.png) |
| 先试开关行程 | 两侧线束分开走 | 颈部线束留弯 | 锁紧前检查排线 |

1. 对照[图解装配](docs/assembly.md)和[三维接线图](https://fanhao375.github.io/microduck-replica/wiring3d/)逐组安装。每条腿用 4 只大轴承，头颈用 3 只。两只脚踝各用 1 只小轴承，剩下 1 只装在下颌支承侧。
2. **合上头壳之前**，按下一节写好 microSD 卡。主板断电时，把卡插进 ZERO 3W 背面标有 `TF` 的金属卡槽，再核对 HAT 的 1 脚方向和摄像头排线走向。
3. 复核机械零位时，可[下载一体式支架](fixture/HD1910_ZERO.stl)，或运行 `python fixture/build_jig.py` 重新生成。支架在五盘之外单独打印。确认关节卸力后，[让鸭子仰卧在支架上](docs/assembly.md#调零架怎么放)，双脚底轻贴挡板。架上不要上力或执行动作。IMU 安装方向按当前版本的向导单独标定。

## 首次开机与 Studio 验收

我用的是[飞特复刻版 1104 镜像](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-replica-image-20261104)，当时写入的预装软件版本为 `2026.12.9`。同一发布页可能沿用文件名更新镜像。新下载的压缩包要对照同批校验文件。想精确复现我用的版本，可以核对[原卡镜像指纹](docs/system.md#先确定复现目标)。

```bash
shasum -a 256 microduck-replica-20261104.img.xz
```

先备份 microSD 卡，核对目标盘的名称和容量。**写入镜像会清空所选卡上的数据。** 写完并验证后安全弹出，断电插卡。按[开机指南](docs/system.md)完成配网，在同一局域网的电脑或手机上，将 `http://<robot-ip>:8000/` 中的 `<robot-ip>` 换成鸭子的实际 IP，用浏览器打开。

- [ ] Studio 显示的主板和软件版本与记录一致，供电读数稳定，没有保护告警。
- [ ] 托稳机身和头部，关节保持卸力。确认 15 个关节都有实时反馈，右腿为 `10–14`，左腿为 `20–24`，头颈为 `30–33`，嘴为 `34`。
- [ ] IMU 数据持续更新，传感器来源和安装方向与实物一致。
- [ ] 对照实物复核机械零位，每台鸭子使用自己的标定数据。

## Codex 技能

用 Codex 打开整个仓库，就可以调用[四个项目技能](.agents/skills/)。也可以点开下面的清单手工核对。技能只做资料核对和本地文件处理，打印、写卡和机器人动作由你操作。

| 技能 | 提问示例 |
| --- | --- |
| [核对采购](.agents/skills/microduck-bom/SKILL.md) | `$microduck-bom 对照我的购物车，列出平脚版还缺的零件和重复买的套装。` |
| [分盘打印](.agents/skills/microduck-print/SKILL.md) | `$microduck-print 我的镜筒是固定的，要替换哪两件，分别在哪一盘？` |
| [装配复核](.agents/skills/microduck-assembly/SKILL.md) | `$microduck-assembly 对照照片帮我检查左脚踝叉和轴承是否装对。` |
| [镜像验收](.agents/skills/microduck-image/SKILL.md) | `$microduck-image 帮我核对镜像和校验文件，列出首次开机要检查的项目。` |

## 来源与致谢

[机械行者 Robo](https://github.com/fanhao375/microduck-replica-cad)提供机械图纸、BOM 和安装说明书。[fanhao375/microduck-replica](https://github.com/fanhao375/microduck-replica)提供系统镜像、Studio 和接线图。我整理了配合尺寸改动、摆盘数据、重建工具、调零支架和复刻笔记。照片是我的实物，渲染图用颜色区分零件。

原始 CAD、系统镜像和运动模型从上游项目获取。使用或再分发前，请查看各项目的授权说明。
