# ACNH LDN Bridge

## 项目用途

ACNH LDN Bridge 用于让未改机的正版主机加入由
[Project Dodo](https://github.com/Nycolazs/ProjectDodo) 中运行的
《集合啦！动物森友会》所托管的本地联机岛屿。

我做这个桥接最初是为了在自己的岛上集齐六种水果。把社区分享的岛屿存档
导入 Project Dodo，在电脑端打开机场并选择本地联机，就能用未改机的正版
Switch 登岛，把自己岛上缺少的水果或其他物品带回去。

存档来自 Anrei 在 GBAtemp 分享的通关后平岛，下载页标注的存档版本是
`3.0.1`。通过本桥接联机时，Switch 和 Project Dodo 运行的游戏版本都须为
`3.0.3`。[Anrei 的 GBAtemp 岛屿存档](https://gbatemp.net/download/animal-crossing-new-horizons-post-game-dlc-empty-flat-island-empty-critterpedia-all-unlocked.39784/)

这个桥接程序从 Project Dodo 的 `ldn_mitm` 接口取得岛屿会话，通过运行
pokeldn LDN 无线基础固件的 ESP32-C3 将该 LDN 会话提供给 Switch，并在
Project Dodo 与 ESP32 链路本地网络之间转换 LDN 控制流量以及 Pia UDP
流量和地址。主机不需要安装自定义固件或 homebrew。

本项目专门针对 Nintendo Switch 版的《集合啦！动物森友会》，不是通用的
模拟器网络适配器。本项目不提供游戏、重编译程序、主机密钥或本地联机凭据。

## 上游依赖

当前测试通过的工作区使用了以下上游提交。桥接程序使用了 LDN 实现中的部分
内部接口，因此下列提交和本地修改一起构成受支持的依赖组合。

| 项目 | 测试提交 | 许可证 | 作用 |
| --- | --- | --- | --- |
| [Project Dodo](https://github.com/Nycolazs/ProjectDodo) | `d614b8d9f9c6a7d6b1ad5a6b074f4a84f285d679` | MIT | 运行重编译后的游戏，并通过 `ldn_mitm` 提供本地联机会话。 |
| [pokeldn](https://github.com/Decryptu/pokeldn) | `52e0de4d62795b8608d72de2c8dd91ffe5792e26`，外加下述本地修改 | AGPL-3.0 | 提供 ESP32 无线协议栈、用户态 IPv4 处理、LDN 传输和 Pia v9 实现。 |
| [ldn-bridge](https://github.com/pythagoras88/ldn-bridge) | `5b2fc8123126906e03ea517e897b6e1a1048b75f` | GPL-3.0 | 提供 `ldn_mitm` 控制层结构、模拟器扫描和主机状态跟踪。 |
| pokeldn 内置的 [kinnay/LDN](https://github.com/kinnay/LDN) | 包含在上述 pokeldn 工作区中 | GPL-3.0 | 实现 Nintendo 的无线 LDN 协议。 |

测试用的 pokeldn 工作区包含以下三项本地修改，其中部分是本项目运行所需，
部分用于网络标识实验：

- `pokeldn/ldn/esp32_wlan.py`：允许将 Project Dodo 公告的主机 MAC 地址
  指定给 ESP32 接入点。
- `pokeldn/ldn/userspace_ip.py`：增加代理 ARP，并允许用户态协议栈接收发往
  合成 Pia 地址的 UDP 数据包，而不只接收无线接口自身 IPv4 地址的数据包。
- `pokeldn/vendor/LDN/ldn/__init__.py`：允许通过
  `POKELDN_LDN_NETWORK_ID` 固定 LDN 网络 ID。

当前 Python 环境还使用了 pokeldn 固定版本运行时要求中的 `trio`、
`pycryptodome`、`pyserial` 和 `zstandard`。

[Windows 配置说明（英文）](SETUP.md)

### 协议参考资料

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

## 硬件准备

实测配置需要：

- **ESP32-C3 开发板**，通过 USB 数据线连接电脑。
- 一台运行《集合啦！动物森友会》的未改机正版 Switch。联机时，Switch 和 Project Dodo
  两端均须使用游戏版本 `3.0.3`。这是本桥接目前唯一验证通过的版本。
- 一台运行 Project Dodo 的电脑，并已启用本地联机、打开机场入口。
- ESP32-C3 已安装 pokeldn 的 ESP32 **LDN 无线基础固件**。
- 电脑能够正常打开 ESP32-C3 开发板的串口。
- 用户自行准备的 `prod.keys` 文件，用于 LDN/Pia 传输加密。
- 从本机 Project Dodo 进程或重定向的标准输出中取得的当前 ACNH LDN
  passphrase。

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
- 主机：一台未改机正版 Switch
- 网络传输：ESP32 接入点承载的 LDN，以及 Pia v9 流量

实测会话已经通过 LDN 认证、Pia 连接和 mesh 建立，并继续传输游戏数据。
桥接程序将 Project Dodo 使用的电脑局域网地址转换为 ESP32-C3 本地网络
分配的链路本地地址。

本次测试尚未确认：其他电脑、其他 ESP32-C3 开发板或 USB 串口芯片、
其他 ACNH 版本、单桥连接多台主机、长时间运行稳定性，以及从全新工作区
完成安装和复现。
