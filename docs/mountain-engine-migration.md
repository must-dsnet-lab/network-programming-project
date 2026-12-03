# 天门山换引擎前的对照基线

本基线对应 PySide6 的 `--delivery`。短途从上段补给站到山顶工程站，单程任务区间 775 m。A 满载上行卸货，B 空载下行装货，中间经过固定会车湾。沿用现有车辆、会车、碰撞和装卸规则，供新引擎核对道路、相机、车速和任务状态。 [三维演进](../README.md#mountain-transport-history) · [运输场景和已有验收](final-mountain-transport-scenario.md#tianmen-delivery-mission)

## 生成数据与启动原型

在仓库根目录使用项目的 Python 3.12 虚拟环境。已激活虚拟环境时可用 `python` 执行。

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
python -X utf8 -B -m examples.export_mountain_migration local/mountain-engine-baseline
python -X utf8 -B -m examples.demo_mountain_prototype --delivery
```

导出命令通过实际运输入口使用的 `build_delivery` 取得任务道路和地形，直接驱动 Python 仿真。生成文件存放在 `local/`，组员可由同一版本重新生成。

| 文件 | 内容 |
| --- | --- |
| `scene.json` | 全图有序道路中心线和左右路缘、地形高程网格、水系、跨沟里程，以及短途会车湾和 A/B 各自的装卸区。路缘由运输道路的 `bounds()` 计算，包含会车湾外扩和站点加宽。 |
| `delivery.json` | 两车按现有自动走线策略跑完短途的状态轨迹。包含先到湾口、出湾、分别驻车、装卸和双车完成。 |
| `guardrail.json` | A 解除驻车、加速、打方向撞右护栏和反弹后的状态轨迹。B 全程驻车。 |

## 导入约定

- JSON 使用 UTF-8，`schema_version` 为 `1`。Rover 以米为距离单位，`X/Y` 为水平面，`Z` 向上。`heading_rad` 从 `+X` 朝 `+Y` 为正，`pitch_rad` 为车辆纵向俯仰。车辆 `x_m/y_m/z_m` 是仿真车身参考点，挂接车模时对齐车身中心及路面，不直接套用资产自带原点。`s_m` 是沿道路中心线的里程，`lateral_m` 以里程增加时的左侧为正。
- 道路的左、右以里程增加的方向定义。按 `s_m` 顺序连接路缘，每个采样点保留自己的高度。高程网格的第 `row` 行、第 `col` 列对应 `x0_m + col × spacing_m`、`y0_m + row × spacing_m`。JSON 带的是基础高程，原型在绘制时还会沿路削地。新引擎应按两侧路缘做局部挖填或裁切，跨沟和叠层处保留各自的路面与净空，然后检查路面遮挡和碰撞边界。 [原型地形接路逻辑](../src/rover/desktop/mountain_view.py#L548)
- 状态轨迹使用脚本的 `tick × step_s` 作为时间戳。步长为 `0.016 s`，每 10 步记录一帧，驻车、让行、装卸和伤害等状态变更另存帧。位置和速度按时间戳插值，朝向按最短角差插值，任务状态在事件帧切换。两份文件用脚本生成，供画面对照。驾驶手感另用同样的人工键位和速度实验复验。

## 首次迁移的验收顺序

1. 导入一段带回头弯的道路和一个停车点。对照原型俯视图，确认米制比例、车辆前向、赛道左右边界及海拔。核对叠层附近两辆车能保持各自高度。
2. 用两份轨迹检查道路贴合、车辆可视位置、第一人称与追车相机、后视镜方向和碰撞反弹显示。对上解除驻车、进入会车、两车装卸和耐久更新的事件时刻。
3. 接入实时驾驶后，沿用 [车速与现实时间验收](final-mountain-transport-scenario.md#现实时间速度验收)，在水平测试路复测 14 和 48 km/h。用同一套短按转向、保舵、回中和制动操作对照 PySide6 版。车辆运动、会车与碰撞由 Python 仿真裁决，引擎按其结果渲染。
4. 在组员最低配 Windows 机器用打包版验证。统一分辨率和测试视角，记录驾驶室、俯视拖动以及打开/关闭后视镜时的帧时间，再决定植被密度、阴影和绘制距离。

### 复验命令

```powershell
$env:PYTHONPATH = Join-Path (Get-Location) 'src'
$env:QT_QPA_PLATFORM = 'offscreen'
python -X utf8 -B -m unittest tests.test_mountain_migration_export tests.test_tianmen_view tests.test_tianmen_delivery tests.test_mountain_impacts -q
python -X utf8 -B -m unittest discover -s tests -t . -q
```

2026 年 12 月 4 日在 Windows、Python 3.12 和 Qt 离屏环境复跑，专项 24 项、全量 856 项均通过。`delivery.json` 的第 15,038 步记录整轮完成，两车驻车装卸且耐久均为 100。`guardrail.json` 于第 444 步记录右护栏撞击和反弹，A 的耐久为 75.333。驾驶室和全景截图来自同一轮脚本状态。打包版帧时间和实时驾驶手感由候选引擎试验复验。 [现有原型截图](../README.md#mountain-transport-current)
