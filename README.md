# 我是怎么复刻 Microduck 机器鸭的

<img align="right" width="218" src="docs/images/microduck.png" alt="飞特版 Microduck 的装配渲染图，配色用于区分零件">

我用 **Radxa ZERO 3W、飞特 HD1910 和一台拓竹 P2S**，照着机械行者 Robo 的图纸做了一只平脚版 Microduck。这是我从买料、改打印件、分盘到装机、写卡和打开 Studio 的记录。

第一次动手，建议先打印一张 **00P 配合试片**。试片能帮你核对轴承、相机和板孔，提前决定上腿与眼圈用哪个版本。

**复现范围**　整机装配、系统启动和 Studio 识别。这里的完成标准不包含自主平衡或稳定行走。图中颜色用于区分零件。

[备料清单](data/bom.csv) · [打印指南](docs/printing.md) · [图解装配](docs/assembly.md) · [写卡与开机](docs/system.md) · [复刻 Skills](#复刻-skills)

<br clear="right">

## 1. 先选对版本

| 项目 | 我这次用的配置 |
| --- | --- |
| 机械 | [飞特版 CAD](https://github.com/fanhao375/microduck-replica-cad/tree/da5d495329a463b4399998c994592c418dfb2bbf)，2026-12-16 拓竹摆盘，平脚，后凸台上腿 |
| 电控 | Radxa ZERO 3W，RK3566，1 GB，带 40 针排针，无 eMMC，64 GB microSD |
| 关节与结构 | HD1910 × 15、金属结构件一套、16×22×4 轴承 11 只、10×15×3 轴承 3 只 |
| 扩展与感知 | HAT、HUB、独立姿态模块、IMX219 160°、VL53L5X V2、扬声器 |
| 打印 | P2S，0.4 mm 喷嘴，纹理 PEI 板。PLA 试装，白色 TPU 95A 做软料件 |
| 系统 | [fanhao375/microduck-replica 的 1104 镜像](https://github.com/fanhao375/microduck-replica/releases/tag/microduck-replica-image-20261104)，我的原卡预装软件为 `2026.12.9` |

我先按 [BOM](data/bom.csv) 分袋，拆开套装核对线束、铜柱和紧固件。滚轮、轮胎和 6×12×3 轴承只在选装轮滑时用到。HAT 自带的 IMU 和独立姿态板分开核实，按目标镜像与接线图选配。

## 2. 生成我用的五盘模型

下载本仓库，在根目录打开终端。以下命令按 macOS 和 Python 3.12 编写，会下载固定版本的原始 3MF，校验文件并在本地重建。已有原件可以走[离线路径](docs/printing.md#用本地原件重建)。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python tools/rebuild.py --download
```

打开 `build/print/plates/`，逐盘导入 Bambu Studio。**3MF 只保存模型和摆放位置**，请先按[我的切片参数](docs/printing.md#切片参数)选机器、耗材和支撑，预览后再打印。脚本不会连接打印机。

| 顺序 | 盘号 | 用途 | 数量 | 用料参考 |
| --- | --- | --- | ---: | ---: |
| 试配 | `00P` | 孔径、孔距和外形试片 | 1 | PLA 4.69 g |
| 结构 | `01P` | 头颈、髋部、电源支架 | 10 | PLA 61.19 g |
| 腿脚 | `02P` | 后凸台上腿、小腿、脚踝和脚架 | 8 | PLA 67.30 g |
| 外壳 | `03P` | 头壳、躯干、硬下巴和眼圈 | 6 | PLA 137.26 g |
| 软料 | `04` | 左右脚底、上嘴软垫、软下巴 | 4 | TPU 95A 25.13 g |

装机共 **24 件 PLA + 4 件 TPU**。PLA 连试片约 270.44 g。表中取打印任务记录值，未称重。另有 4 个替换件和 6 个轮滑件，单独放在 `build/print/options/`。详见 [39 个 STL 的尺寸、用途和改动](data/parts.csv)。

## 3. 我按这个顺序装

| 腰和电源 | 两条腿 | 头颈 | 合壳 |
| :---: | :---: | :---: | :---: |
| ![电源支架](docs/images/step-03.png) | ![腿部组件](docs/images/step-08.png) | ![头部支承](docs/images/step-10.png) | ![机身外壳](docs/images/step-14.png) |
| 先试开关、滑轨 | 按鸭子自身分左右 | 先穿线，再合头架 | 排线留弯，最后锁紧 |

我把[左右件对照、轴承位置和合壳检查](docs/assembly.md)放在一起。看图时有两点很实用，**P37 只打一件**，**P30a / P30b 是脚底的文件编号**。打印件号和关节 ID 分开看。

单独需要调零架，可以直接下载 [一体式支架 STL](fixture/HD1910_ZERO.stl)，也可运行 `python fixture/build_jig.py` 重新生成。[支架试放图](docs/assembly.md#调零架怎么放)标出了支撑位置。

## 4. 写卡、启动、确认识别

我先核对镜像和配套校验文件，把系统写到 microSD，关机断电时插入主板背面的 `TF` 卡槽。完成配网后，在同一局域网用浏览器打开 `http://<机器人的局域网地址>:8000/`，在 Studio 里核对设备、供电、关节列表和 IMU 的实时数据。

**同一个 1104 发布页可能更新镜像。** 要精确复现我的版本，请先看[原卡指纹、新版校验方法和首次启动检查](docs/system.md)。机械零位和 IMU 方向各有自己的基准，按所用版本的向导分别确认。

## 复刻 Skills

我把复刻中经常要核对的四件事整理成了 [项目级 Codex Skills](.agents/skills/)。用 Codex 打开整个仓库后，可以直接按下面的例子提问。也可以点开各自的 `SKILL.md`，照清单手工核对。

| Skill | 调用示例 |
| --- | --- |
| [核对采购](.agents/skills/microduck-bom/SKILL.md) | `$microduck-bom 对照我的购物车，列出平脚版还缺的件和重复买的套装。` |
| [分盘打印](.agents/skills/microduck-print/SKILL.md) | `$microduck-print 我有固定镜筒，要换哪两件，哪些原件可以删掉？` |
| [装配复核](.agents/skills/microduck-assembly/SKILL.md) | `$microduck-assembly 我装到左脚了，帮我对照照片查左右件和轴承。` |
| [镜像验收](.agents/skills/microduck-image/SKILL.md) | `$microduck-image 帮我核对下载的镜像和校验文件，列出开机验收项。` |

这些流程只做资料核对和本地文件处理，不下发打印、写卡或运动指令。

## 来源和致谢

- [机械行者 Robo 的图纸、BOM 与安装说明书](https://github.com/fanhao375/microduck-replica-cad)是这套机械复刻的基础。文中的装配图和摆盘图由本地模型渲染。
- [fanhao375/microduck-replica](https://github.com/fanhao375/microduck-replica)提供系统镜像、Studio、[三维接线图](https://fanhao375.github.io/microduck-replica/wiring3d/)和上手资料。
- 本仓库整理了我的配合改动、分盘数据、重建工具、支架和复刻笔记。原始 CAD、系统镜像和运动模型从上游取得，使用或再分发前请查看各项目的授权说明。
