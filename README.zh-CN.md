# ACNH LDN Bridge

> [!IMPORTANT]
> **强烈建议使用 AI Agent** 让 Agent 从项目根目录读取项目说明、解释桥接的用途，
> 并尽量由它代你检查环境、配置和启动。
> [AGENTS.md](AGENTS.md)

## 项目用途

ACNH LDN Bridge 让未改机的正版 Nintendo Switch 通过本地联机访问
Project Dodo 托管的《集合啦！动物森友会》岛屿。

我做这个桥接，最初是想在自己的岛上集齐六种水果。身边没人一起玩《动森》，
又没预算开 Nintendo Switch Online 会员，所以想通过本地联机把缺的水果带回来。

Project Dodo 可以导入格式兼容的社区岛屿存档。在 PC 上运行重编译版
《集合啦！动物森友会》，打开机场入口并开放本地联机，再启动桥接。之后就能用
未改机的正版 Switch 在机场通过本地联机搜岛、登岛。有些成品岛存着大量物资和铃钱，
可以给来访玩家「扶贫」，让他们把需要的东西带回自己的岛，更快还清狸克的贷款。

示例存档是 Anrei 在 GBAtemp 分享的通关后平岛，下载页标注的存档版本是
`3.0.1`。通过本桥接联机时，Switch 和 Project Dodo 运行的游戏版本都须为
`3.0.3`。[Anrei 的 GBAtemp 岛屿存档](https://gbatemp.net/download/animal-crossing-new-horizons-post-game-dlc-empty-flat-island-empty-critterpedia-all-unlocked.39784/)

桥接程序从 Project Dodo 的 `ldn_mitm` 接口读取岛屿会话，在运行 pokeldn
LDN 无线基础固件的 ESP32-C3 上建立无线 LDN 网络并广播岛屿信息。桥接在两个网络间
双向转发游戏 UDP 流量，并按需改写从 Project Dodo 发往 Switch 的 Pia 报文中的地址。

本项目专门针对 Nintendo Switch 版的《集合啦！动物森友会》，不是通用的
模拟器网络适配器。本项目不提供游戏、重编译程序、主机密钥或本地联机凭据。

## 上游依赖

当前测试通过的工作区使用了以下上游提交。桥接程序使用了 LDN 实现中的部分
内部接口，因此下列提交和本地修改一起构成受支持的依赖组合。

| 项目 | 测试提交 | 许可证 | 作用 |
| --- | --- | --- | --- |
| [pokeldn](https://github.com/Decryptu/pokeldn) | `52e0de4d62795b8608d72de2c8dd91ffe5792e26`，外加下述本地修改 | AGPL-3.0 | 提供 ESP32 无线协议栈、用户态 IPv4 处理、LDN 传输和 Pia 报文处理。 |
| [ldn-bridge](https://github.com/pythagoras88/ldn-bridge) | `5b2fc8123126906e03ea517e897b6e1a1048b75f` | GPL-3.0 | 提供 `ldn_mitm` 控制层结构、模拟器扫描和主机状态跟踪。 |
| pokeldn 内置的 [kinnay/LDN](https://github.com/kinnay/LDN) | 包含在上述 pokeldn 工作区中 | GPL-3.0 | 实现 Nintendo 的无线 LDN 协议。 |

[桥接补丁](patches/pokeldn-acnh.patch)在 pokeldn 子模块中做了三项修改。

- `pokeldn/ldn/esp32_wlan.py`：允许将 Project Dodo 公告的主机 MAC 地址
  指定给 ESP32 接入点。
- `pokeldn/ldn/userspace_ip.py`：增加代理 ARP，并允许用户态协议栈接收发往
  合成 Pia 地址的 UDP 数据包，而不只接收无线接口自身 IPv4 地址的数据包。
- `vendor/LDN/ldn/__init__.py`：可通过 `POKELDN_LDN_NETWORK_ID` 固定
  无线侧 `169.254.x.0/24` 网段的第三段。

当前 Python 环境还使用了 pokeldn 固定版本运行时要求中的 `trio`、
`pycryptodome`、`pyserial` 和 `zstandard`。

## 运行准备

实测配置需要：

- **ESP32-C3 开发板**，通过 USB 数据线连接电脑。
- 一台运行《集合啦！动物森友会》的未改机正版 Switch。联机时，Switch 和 Project Dodo
  两端均须使用游戏版本 `3.0.3`。这是本桥接目前唯一验证通过的版本。
- 一台运行 Project Dodo 的电脑，并已启用本地联机、打开机场入口。
- ESP32-C3 已安装 pokeldn 的 ESP32 **LDN 无线基础固件**。
- 电脑能够正常打开 ESP32-C3 开发板的串口。
- 电脑已配置用于 `--switch-ip` 的 IPv4 地址。实测使用的是环回地址别名。
- 用户自行准备的 `prod.keys` 文件，用于无线 LDN 认证和加密。
- 从本机 Project Dodo 进程或重定向的标准输出中取得的当前 ACNH LDN
  passphrase。

[Windows 配置和启动参数（英文）](SETUP.md)

`prod.keys`、取得的 passphrase、Project Dodo 游戏数据、原始无线抓包，
以及包含玩家名称或 MAC 地址的日志都属于本地材料，不得放入发布包、
公开问题单或公开日志附件。

## 测试环境

- 电脑：ASUS TUF Gaming A15 `FA506IV`
- CPU：AMD Ryzen 7 4800H，8 核 / 16 线程
- 内存：Windows 可见 23.4 GiB
- GPU：NVIDIA GeForce RTX 2060 和 AMD Radeon 集成显卡
- 操作系统：Windows 11 专业版 Insider Preview，版本 `10.0.28020`
- Python：Windows 虚拟环境中的 CPython `3.12.10`
- 重编译游戏：Project Dodo 报告的《集合啦！动物森友会》版本 `3.0.3`
- 无线开发板：ESP32-C3，通过 `USB-SERIAL CH340K` 使用 `COM7`
- 串口速度：`921600` baud
- 主机：一台未改机的初代 Nintendo Switch（NS1）
- 网络传输：ESP32 接入点承载的 LDN，以及报文头版本为 `9` 的 Pia 流量

实测会话已经通过 LDN 认证、Pia 连接和 mesh 建立，并继续传输游戏数据。
桥接程序将 Project Dodo 使用的电脑局域网地址转换为 ESP32-C3 本地网络
分配的链路本地地址。

已在独立的干净测试副本中验证 `uv` 和 `venv` + `pip` 两种依赖安装方式。
从全新检出到实机登岛的完整流程仍待验证。其他待验证场景包括其他电脑、其他
ESP32-C3 开发板或 USB 串口芯片、其他游戏版本、多台主机同时连接，以及长时间联机。

Nintendo Switch 2（NS2）尚未测试。欢迎提交实测结果或报告兼容性问题，
尤其欢迎 NS2 用户的反馈。[GitHub Issues](https://github.com/Gamma12138/ACNH-LDN-Bridge/issues)

## 参考资料与致谢

感谢 Project Dodo、pokeldn、ldn-bridge 和 kinnay/LDN 的维护者，
也感谢 Anrei 分享示例岛屿存档。

- NintendoClients Wiki 记录了 Switch 的无线 LDN 发现机制，以及 Pia 在
  LDN 公告中携带的应用数据格式。
  [LDN Protocol](https://github.com/kinnay/NintendoClients/wiki/LDN-Protocol) ·
  [LDN Application Data (Pia)](https://github.com/kinnay/NintendoClients/wiki/LDN-Application-Data-%28Pia%29)
- Pia 5.x 本地联机涉及的报文头、Station 连接、Mesh 加入和节点更新。
  [Pia Protocol](https://github.com/kinnay/NintendoClients/wiki/Pia-Protocol) ·
  [Station Protocol](https://github.com/kinnay/NintendoClients/wiki/Station-Protocol) ·
  [Mesh Protocol](https://github.com/kinnay/NintendoClients/wiki/Mesh-Protocol) ·
  [Local Protocol](https://github.com/kinnay/NintendoClients/wiki/Local-Protocol)
- ENL 密钥生成算法及《集合啦！动物森友会》使用的配置。
  [ENL Key Generation](https://github.com/kinnay/NintendoClients/wiki/ENL-Key-Generation#animal-crossing-new-horizons)
- 《宝可梦 剑／盾》LAN 客户端的 Python 和 C# 实现，可供参考 Pia 的
  Station 连接和 Mesh 加入流程。
  [swsh-lan-client](https://github.com/lincoln-lm/swsh-lan-client) ·
  [PokePiaSWSH](https://github.com/kwsch/PokePiaSWSH)
