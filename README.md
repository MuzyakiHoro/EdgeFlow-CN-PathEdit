# EdgeFlow-CN-PathEdit

基于 [BenjaminSauder/EdgeFlow](https://github.com/BenjaminSauder/EdgeFlow)（v1.1.2，GPL-3.0-or-later）的自用修改版本，主要做了界面汉化、侧边栏面板集成，并补充了一个用原生路径曲线调整网格边的小功能。

## 主要改动

- **侧边栏集成与汉化**：将常用工具（`Set Flow`、`Set Curve`、`Set Linear`）整理到 3D 视口侧边栏 `编辑 (Edit)` 分类下（与 LoopTools / Auto Mirror 同栏），并汉化了相关菜单与参数。
- **原生路径曲线编辑（实验性）**：编辑模式下选中一条或多条连续边，生成临时 NURBS 路径曲线，用 Blender 原生移动/变换工具拖动控制点实时带动网格变形，调完后确认应用回网格或取消还原。
  - 支持同时编辑多条不相邻或紧邻的平行边
  - 闭合环遇急转折尖角可自动拆分为独立开放曲线，并兼容变形修改器（如缩裹）的视觉位置
  - 增减控制点时采用最小二乘反求以保持原曲率形态
  - 编辑时可选叠加显示原网格线框作为参考
  - 支持调整曲线阶数、混合强度、均匀分布与首尾端点锁定
- **重载修复**：修正 Blender 4.2+ 扩展模式下 `Reload Scripts` 未刷新子模块缓存的问题。

## 安装（Blender 4.2+）

1. 在 Blender 中打开 **编辑 → 偏好设置 → 获取扩展 / 插件**。
2. 点击右上角下拉菜单 → **从磁盘安装**，选择打包好的 `.zip` 安装并启用即可。

## 致谢与协议

- 原项目：[EdgeFlow](https://github.com/BenjaminSauder/EdgeFlow) by Benjamin Sauder（及贡献者 IngoClemens、ora-0）
- 本地修改：[MuzyakiHoro](https://github.com/MuzyakiHoro) & Antigravity
- 协议：[GPL-3.0-or-later](LICENSE)
