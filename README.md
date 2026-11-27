# EdgeFlow 边流（中文汉化 + 原生路径曲线实时编辑增强版）

基于 [Benjamin Sauder / EdgeFlow](https://github.com/BenjaminSauder/EdgeFlow)（GPL-3.0-or-later）定制增强的 Blender 建模插件，针对角色建模、头发弧线整理与曲面布线优化，新增了 **N 面板侧边栏集成**、**全面中文汉化** 以及 **原生多线 NURBS 路径曲线实时驱动网格编辑** 工作流。

> **修改声明（GPL-3.0）**：本仓库在原版 EdgeFlow v1.1.2 基础上进行了界面汉化与功能扩展（修改日期：2026-11），完整保留原项目 `LICENSE`（GPL-3.0-or-later）与原作者署名。

---

## 核心增强特性

### 1. 原生路径曲线编辑（拖控制点实时变形网格）
彻底解决手动调整多顶点弧线时容易“坑坑洼洼”的痛点：
- **100% 原生 Blender 路径曲线手感**：编辑模式下选中一条或多条连续边，一键生成原生 NURBS 路径曲线（黄绿控制笼 + 蓝线），直接使用 Blender 原生 **三轴移动箭头（Gizmo）**、`G / R / S`、框选、衰减编辑（`O`）或细分加控制点进行拖动，底层网格实时同步变形。
- **支持多条平行/不相邻边线同时编辑**：无论中间隔行还是紧挨着的多列平行边，都会分别生成独立样条线，支持单条微调或框选多条线同列控制点联动拖拽（极适合二次元头发发片与面部弧度塑形）。
- **实时叠加显示原网格线框**：编辑曲线时自动叠加显示原模型整体网格线（含镜像另一半），方便对照周围布线调整曲率；确认或取消退出后自动还原原物体的线框显示设置。
- **侧边栏实时参数控制**：
  - 曲线阶数（`Order 2~6`）
  - 混合强度（`0.0 ~ 1.0`）
  - 顶点沿蓝线均匀分布 / 保留原疏密间距
  - 锁定首尾端点不动
  - `- 减少控制点` / `+ 增加控制点`（支持全选调整或仅调整选中样条线）
  - 一键 **确认应用回网格** 或 **取消还原**

### 2. 侧边栏（N 面板）集成与全面汉化
- 将面板归类至与 `LoopTools`、`Auto Mirror` 一致的 **`编辑 (Edit)`** 标签页（`EdgeFlow 边流`），界面清爽，保留最核心 4 项功能：
  - **原生路径曲线编辑 (拖控制点)**
  - **设置边流 (Set Flow)**
  - **设置边曲线 (Set Curve)**
  - **设置边拉直 (Set Linear)**
- 全面汉化所有菜单、面板、偏好设置及左下角 F9 调整参数与悬停提示。
- 修复 Blender 4.2+ / 5.x 扩展模式下 `Reload Scripts` 子模块未强制重载的问题。

---

## 安装方法（Blender 4.2 ~ 5.3+）

### 方式一：通过 `.zip` 直接安装（推荐）
1. 在 Blender 中打开 **编辑 → 偏好设置 → 获取扩展（或 插件）**。
2. 点击右上角下拉菜单 → **从磁盘安装（Install from Disk）**，选择打包好的 `EdgeFlow-CN-PathEdit-v1.2.0.zip`（或将本仓库打包为 zip）。
3. 启用 **EdgeFlow 边流** 即可。

### 方式二：手动覆盖本地扩展目录
将仓库源码复制到你的 Blender 扩展目录（例如 Windows）：
`%APPDATA%\Blender Foundation\Blender\<版本号>\extensions\blender_org\EdgeFlow\`

---

## 致谢与协议
- 原项目作者：[Benjamin Sauder](https://github.com/BenjaminSauder/EdgeFlow)（及贡献者 IngoClemens、ora-0）
- 汉化与路径曲线增强定制：[MuzyakiHoro](https://github.com/MuzyakiHoro) & Antigravity (Google DeepMind)
- 开源协议：[GNU General Public License v3.0 or later](LICENSE)
