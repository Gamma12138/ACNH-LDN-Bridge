# ACNH LDN Bridge

> [!IMPORTANT]
> **强烈建议使用 AI Agent**，让它从项目根目录读取说明、了解项目用途，
> 再代你检查环境、配置和启动桥接
> [AGENTS.md](AGENTS.md)

## 项目用途

ACNH LDN Bridge 让未改机的正版 Nintendo Switch 通过本地联机访问
Project Dodo 托管的《集合啦！动物森友会》岛屿

这个桥接只连接附近的本地联机，Switch 必须处在 ESP32-C3 的 Wi-Fi 覆盖范围内

方向是单向的：Switch 作为访客，Project Dodo 开岛。Project Dodo 目前无法作为访客进入正版 Switch 的岛

实测拓扑是「一台 PC 房主 + 一台 Switch 访客」。多台 Switch 同时登岛未经测试，也不支持：桥接把每台 Switch 都换到电脑侧同一个地址、共用同一个 UDP 套接字，无法区分第二台访客

```text
[正版 Switch]
      |
      | LDN 无线信号
      v
[运行 pokeldn 固件的 ESP32-C3]
      |
      | USB 串口
      v
[电脑上的 ACNH LDN Bridge] <-- 本机通信 --> [Project Dodo]
```

我一直想在岛上集齐六种水果，身边又没人一起玩《动森》，也没预算开 Nintendo Switch Online 会员，就做了这个桥接，试着通过本地联机把缺的水果带回来

把兼容的社区岛屿存档导入 Project Dodo，在 PC 上运行重编译版《集合啦！动物森友会》，打开机场入口并开放本地联机。启动桥接后，未改机的 Switch 就能在机场搜岛、登岛

有些成品岛备了不少物资和铃钱，可以给来访玩家「扶贫」，帮他们早点还清狸克的贷款

示例存档是 Anrei 在 GBAtemp 分享的通关后平岛，下载页标注的存档版本为 `3.0.1`。联机时，Switch 和 Project Dodo 都须运行游戏版本 `3.0.3`
[Anrei 的 GBAtemp 岛屿存档](https://gbatemp.net/download/animal-crossing-new-horizons-post-game-dlc-empty-flat-island-empty-critterpedia-all-unlocked.39784/)

桥接程序从 Project Dodo 的 `ldn_mitm` 接口读取岛屿会话，在运行 pokeldn
LDN 无线基础固件的 ESP32-C3 上建立无线 LDN 网络并广播岛屿信息。桥接在两个网络间
双向转发游戏 UDP 流量，并按需改写从 Project Dodo 发往 Switch 的 Pia 报文中的地址

桥接跟随这个会话：本地联机结束时收起接入点，不再广播旧岛；岛屿重新开放时自动重建。有人在岛时关闭机场大门，当前访客保持连接，只拒绝新的加入

本桥接专用于 Nintendo Switch 版《集合啦！动物森友会》的本地联机，所需的游戏、重编译程序、主机密钥和联机凭据由用户在本机准备

### 本地联机实测截图

| Project Dodo 中的 PC 岛 | Switch 在机场搜到 Blank Isle 岛 |
| --- | --- |
| ![Project Dodo 中站在岛上的房主角色](docs/screenshots/project-dodo-island.webp) | ![Switch 机场对话显示可前往 Blank Isle 岛](docs/screenshots/switch-island-discovery.webp) |

| Project Dodo 显示访客航班抵达 | 两位玩家在 PC 岛上同框 |
| --- | --- |
| ![Project Dodo 中显示访客航班正在抵达](docs/screenshots/project-dodo-arrival.webp) | ![登岛后 Switch 访客和 PC 房主同框](docs/screenshots/project-dodo-together.webp) |

## 上游依赖

桥接使用了 LDN 实现中的部分内部接口，实测采用下表所列的提交及本地补丁
启动时，桥接会读取两个子模块的 HEAD；版本不一致时会直接停止，避免在未测试的内部接口上继续运行

| 项目 | 测试提交 | 许可证 | 作用 |
| --- | --- | --- | --- |
| [pokeldn](https://github.com/Decryptu/pokeldn) | `52e0de4d62795b8608d72de2c8dd91ffe5792e26`，外加下述本地修改 | AGPL-3.0 | ESP32 无线协议栈、用户态 IPv4、LDN 传输和 Pia 报文处理 |
| [ldn-bridge](https://github.com/pythagoras88/ldn-bridge) | `5b2fc8123126906e03ea517e897b6e1a1048b75f` | GPL-3.0 | `ldn_mitm` 控制结构、会话扫描和主机状态跟踪 |
| pokeldn 内置的 [kinnay/LDN](https://github.com/kinnay/LDN) | 包含在上述 pokeldn 工作区中 | GPL-3.0 | Nintendo 无线 LDN 协议实现 |

[桥接补丁](patches/pokeldn-acnh.patch)在 pokeldn 子模块中做了三项修改

- 在 `pokeldn/ldn/esp32_wlan.py` 中允许 ESP32 接入点使用 Project Dodo 公告的主机 MAC 地址
- 在 `pokeldn/ldn/userspace_ip.py` 中增加代理 ARP 和对合成 Pia 地址的 UDP 接收支持
- 在 `vendor/LDN/ldn/__init__.py` 中提供 `POKELDN_LDN_NETWORK_ID` 选项，用来固定无线侧 `169.254.x.0/24` 网段的第三段

这三项修改目前仍保存在本地补丁中，后续最适合的上游方向是把它们提交给 pokeldn，以便跟进 Project Dodo 的本地联机改动

当前 Python 环境还使用了 pokeldn 固定版本运行时要求中的 `trio`、
`pycryptodome`、`pyserial` 和 `zstandard`

Project Dodo 是独立安装的外部程序，本仓库不包含其源码
运行时会校验 LDN 游戏 ID 和会话结构，实测源码提交为
`d614b8d9f9c6a7d6b1ad5a6b074f4a84f285d679`
[Nycolazs/ProjectDodo](https://github.com/Nycolazs/ProjectDodo)

已验证的 `3.0.3` 会话使用本地通信版本 `34` 和 Pia 报文头版本 `9`
桥接中的 ACNH Pia 游戏密钥来自该实测会话，既不是 `prod.keys` 文件，也不是 `pia5.ldn_game_key()` 针对版本 `34` 算出的结果
启动时会拒绝其他本地通信版本，避免后续游戏更新在无提示的情况下接入失败

## 运行准备

- 通过 USB 数据线连接电脑的 **ESP32-C3 开发板**，已刷入 pokeldn 的 **LDN 无线基础固件**，串口可正常打开
- 串口同一时间只能被一个程序打开：启动桥接前关闭 pokeldn 板子客户端或串口监视器，桥接运行期间这些工具会提示端口被占用
- 未改机的正版 Switch 和运行 Project Dodo 的电脑，两端均使用目前唯一验证通过的游戏版本 `3.0.3`
- Project Dodo 中已开放本地联机的机场入口
- 为 Switch 节点分配的电脑 IPv4 地址，`--profile loopback` 默认使用 `169.254.49.2`，`scripts\setup.ps1` 可以自动创建该环回别名
- 用于无线 LDN 认证和加密的本地 `prod.keys` 文件
- 从 Project Dodo 的 `nx_play.log` 抓取、保存在 `.acnh_ldn_passphrase.hex` 的当前 ACNH LDN 口令

给 ESP32-C3 接上兼容的 **OLED 屏幕**（如 SSD1306）后，桥接开岛期间会通过固件现有的 `DISPLAY` 协议显示动森叶子图标、信道/房主标识、访客连接数（`0/1 joined` / `1/1 joined`）与机场门状态（`GATE OPEN` / `CLOSED`）；未开岛或待机时仍显示 pokeldn 默认界面。如需退回 pokeldn 原生画面，可传入 `--no-screen`（或 `setup.ps1` 的 `-NoScreen`）
[屏幕与接线说明](https://github.com/Decryptu/pokeldn/blob/52e0de4d62795b8608d72de2c8dd91ffe5792e26/docs/hardware_esp32.md#the-screen)

[Windows 配置和启动参数（英文）](SETUP.md)

### 主机密钥与会话凭据

「未改机」描述的是作为访客的正版 Switch
本项目不附带 `prod.keys`，也不说明如何提取主机密钥，使用者需要自行提供有权使用的密钥文件，并对取得方式负责
常见环境中的密钥文件来自另行管理的本地密钥提取结果，通常涉及一台已改机主机或已经提取过的游戏环境；作为访客的 Switch 本身不需要改机

口令由 `python -m acnh_bridge.capture` 抓取：优先读 Project Dodo 的 `nx_play.log`，旧版 Windows 内存扫描只作为回退方案。桥接本身只读保存下来的 `.acnh_ldn_passphrase.hex`，setup 默认复用该文件，需要重新抓取时加 `-RefreshPassphrase`
密钥文件和口令都不是 Project Dodo 的存档文件，也不会随仓库发布

机场门开着时 LDN 网络使用 `ACCEPT_ALL`，C3 驱动会接受已经由硬件解密的帧，因此只要附近的 Switch 知道相同会话口令，就可能作为节点出现；门关闭后不再接受新节点
请在可信的家庭网络环境中使用，并在联机结束后停止桥接

`prod.keys`、取得的口令、Project Dodo 游戏数据、原始无线抓包，
以及包含玩家名称或 MAC 地址的日志都属于本地材料，不得放入发布包、
公开问题单或公开日志附件

## 测试环境

- 电脑：ASUS TUF Gaming A15 `FA506IV`
- CPU：AMD Ryzen 7 4800H
- GPU：NVIDIA GeForce RTX 2060
- 操作系统：Windows
- Python：3.12
- 重编译游戏：Project Dodo 重编译的《集合啦！动物森友会》版本 `3.0.3`
- 无线开发板：ESP32-C3
- 主机：一台未改机的初代 Nintendo Switch（NS1）

PC 接入手机热点时，已验证单台 Switch 可以通过本地联机登岛，并持续双向传输游戏数据
第二台访客从未测试

依赖安装在干净测试副本中分别验证了 `uv` 和 `venv` + `pip` 两种方式，实机登岛使用的是已配置好的环境

Nintendo Switch 2（NS2）尚未测试，欢迎分享实测结果或报告兼容性问题
[GitHub Issues](https://github.com/Gamma12138/ACNH-LDN-Bridge/issues)

## 参考资料与致谢

感谢 Project Dodo、pokeldn、ldn-bridge 和 kinnay/LDN 的维护者，
也感谢 Anrei 分享示例岛屿存档

- Switch 无线 LDN 的发现机制和 Pia 公告数据格式
  [LDN Protocol](https://github.com/kinnay/NintendoClients/wiki/LDN-Protocol) ·
  [LDN Application Data (Pia)](https://github.com/kinnay/NintendoClients/wiki/LDN-Application-Data-%28Pia%29)
- Pia 5.x 的报文头、Station 连接、Mesh 加入和节点更新
  [Pia Protocol](https://github.com/kinnay/NintendoClients/wiki/Pia-Protocol) ·
  [Station Protocol](https://github.com/kinnay/NintendoClients/wiki/Station-Protocol) ·
  [Mesh Protocol](https://github.com/kinnay/NintendoClients/wiki/Mesh-Protocol) ·
  [Local Protocol](https://github.com/kinnay/NintendoClients/wiki/Local-Protocol)
- ENL 密钥生成算法与《集合啦！动物森友会》的配置
  [ENL Key Generation](https://github.com/kinnay/NintendoClients/wiki/ENL-Key-Generation#animal-crossing-new-horizons)
- 《宝可梦 剑／盾》LAN 客户端的 Python 和 C# 实现（Station 连接与 Mesh 加入）
  [swsh-lan-client](https://github.com/lincoln-lm/swsh-lan-client) ·
  [PokePiaSWSH](https://github.com/kwsch/PokePiaSWSH)
