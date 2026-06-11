# uConsole-CM4-Ubuntu-LTE

Get the **SIM7600G-H 4G/LTE module** working on a **ClockworkPi uConsole (CM4)** running the community **Ubuntu 24.04** image — including the non-obvious gotchas that make it *look* impossible (modem registers but no internet, only an IPv6 address, "No carrier", etc.).

> TL;DR — Two things bite you that aren't in any single guide:
> 1. The module ships in USB composition **`9011` (pure RNDIS)**. On some carriers (e.g. Japan's **povo2.0 / KDDI**) the module **won't NAT LTE onto the RNDIS NIC**, so you get a `192.168.225.x` address but `Destination Net Unreachable`. **Switch it to `9001` (QMI).**
> 2. After a **GPIO cold power-on**, the SIM7600's **QMI subsystem needs ~15 s to come up**. If ModemManager probes too early it falls back to the AT/PPP port and dialing fails with **`No carrier`**. **Wait for QMI to be ready, *then* start ModemManager.**

🌐 **[中文说明见下方 ↓](#中文说明)**

---

## English

### What this is

A set of scripts + a step-by-step guide to bring up 4G on the uConsole CM4 under Ubuntu 24.04, using ModemManager + NetworkManager over **QMI**. Verified with a **povo2.0 (KDDI)** SIM in Japan, but the method is carrier-agnostic — just use your own APN.

| Item | Value |
|---|---|
| Device | ClockworkPi uConsole, CM4 core |
| Modem | SIMCom **SIM7600G-H** (4G expansion) |
| OS | Community **Ubuntu 24.04** (`ClockworkPi-Ubuntu-24.04-6.12.67`) |
| Stack | ModemManager + NetworkManager over **QMI** (`cdc-wdm0` / `wwan0`) |
| Power control | `pinctrl` on **BCM24** (main power latch) + **BCM15** (PWRKEY) |

### Why it doesn't "just work"

1. **No power-on script.** The community Ubuntu image doesn't ship `uconsole-4g-cm4`, so the modem is never powered up. (The official Raspberry Pi OS image powers it via a wiringPi script.)
2. **Wrong USB composition for your carrier.** Out of the box the module enumerates as `1e0e:9011` — pure **RNDIS**. The module is supposed to dial internally and NAT LTE traffic onto the `usb0`/`enx…` NIC. With some carriers it dials but **never sets up the NAT**, so the host gets a `192.168.225.x` lease from the module's built-in DHCP but every packet to the internet comes back `Destination Net Unreachable` from `192.168.225.1`. The `9011` serial ports also have **no PPP data channel** (`ATD*99#` → connect failed), and `AT$QCRMCALL` is a no-op on this firmware. **Dead end.**
3. **QMI cold-start timing.** After switching to `9001` (QMI), it works — but a **GPIO cold power-on** leaves the QMI service unresponsive for ~15 s. ModemManager (the Ubuntu image ships dev build **1.23.4**) then can't grab `cdc-wdm0` (`could not grab port cdc-wdm0: unhandled port type`), falls back to `ttyUSB2` PPP, and `nmcli con up` fails with **`No carrier`** (`NM_DEVICE=ttyUSB2`). Once MM picks the wrong port it won't switch back on its own.

### Prerequisites

```bash
sudo apt update
sudo apt install -y modemmanager network-manager libqmi-utils socat
# 'pinctrl' ships with the Raspberry Pi / ClockworkPi kernel userland; verify:
command -v pinctrl mmcli nmcli qmicli socat
```

### Install

#### 1. Install the scripts

```bash
sudo install -m 755 scripts/uconsole-4g-cm4 /usr/local/bin/uconsole-4g-cm4
sudo install -m 755 scripts/uconsole-net    /usr/local/bin/uconsole-net
```

#### 2. Power the modem on for the first time (still in `9011`)

The very first time, the module is in `9011`. Power it up so its AT port (`/dev/ttyUSB2`) appears:

```bash
sudo pinctrl set 24 op dh      # main power ON
sudo pinctrl set 15 op dh      # PWRKEY high
sleep 5
sudo pinctrl set 15 dl         # release PWRKEY
sleep 20                       # wait for boot
ls /dev/ttyUSB2                # should exist now
```

#### 3. Switch USB composition `9011` → `9001` (QMI) — **one-time, persists in modem NV**

```bash
printf 'AT+CUSBPIDSWITCH?\r\n'        | sudo socat -t3 - /dev/ttyUSB2,b115200,raw,echo=0   # expect 9011
printf 'AT+CUSBPIDSWITCH=9001,1,1\r\n'| sudo socat -t3 - /dev/ttyUSB2,b115200,raw,echo=0   # switch
# The module reboots itself and re-enumerates as 1e0e:9001 with /dev/cdc-wdm0 + wwan0.
sleep 35
lsusb | grep 1e0e             # 1e0e:9001
ls /dev/cdc-wdm0              # QMI control port
```

> This is written to the modem's non-volatile memory and **survives reboots / power cycles**. To revert: `AT+CUSBPIDSWITCH=9011,1,1`.

#### 4. Create the NetworkManager LTE connection (use **your** APN)

```bash
sudo nmcli con add type gsm ifname '*' con-name lte \
  apn YOUR_APN \
  ipv4.method auto ipv6.method disabled \
  connection.autoconnect no
```

- Replace `YOUR_APN` with your carrier's APN (povo2.0 = `povo.jp`, no auth).
- `ipv6.method disabled` forces **IPv4-only** (handy if your carrier hands out IPv6 you don't want).
- `autoconnect no` so you control it via the tray / `uconsole-net` (set `yes` if you want it always-on).

#### 5. Bring it up

```bash
sudo uconsole-net 4g
```

`uconsole-net 4g` runs `uconsole-4g-cm4 enable` (power-on + wait for QMI + start MM) then `nmcli con up lte`. First bring-up takes **~36 s** (15 s of it is the modem's QMI cold-start). Verify:

```bash
mmcli -m any | grep 'primary port'      # should be: cdc-wdm0   (NOT ttyUSB2)
ip -4 -brief addr show wwan0            # an IPv4 address
ping -I wwan0 -c3 1.1.1.1               # 0% loss
```

#### 6. (Optional) System tray applet

A pystray/AppIndicator tray menu for one-tap 4G / 4G+hotspot / off (GNOME Wayland-friendly).

```bash
sudo apt install -y python3-pystray gir1.2-ayatanaappindicator3-0.1   # Pillow/gi come with the desktop
cp tray/uconsole-tray.py ~/uconsole-tray.py
mkdir -p ~/.config/autostart
cp tray/uconsole-tray.desktop ~/.config/autostart/
# Edit the Exec= path in the .desktop if you put the script elsewhere.
```

#### 7. Battery longevity — note: software charge-limit does **not** work on this hardware

> ⚠️ **Don't bother trying to cap the charge voltage in software — it has no effect on the uConsole.** An earlier version of this guide suggested writing `voltage_max=4100000` (via sysfs or a udev rule). Testing proved it useless: the AXP221 driver does accept the value and even writes it into the PMIC charge-target register (`REG33` bit[6:5]), but **that target bit does not govern the actual charge-termination voltage on this board**. With the limit set to 4.1 V for 3 days straight, the battery still charged to 4.186 V and kept "Charging". The real charge circuit ignores it.
>
> The only way to truly limit charging would be to install `i2c-tools` and toggle the AXP charge-enable bit (`REG33` bit7) directly over I²C (bus 0, addr 0x34) with a polling daemon that emulates a charge switch — but that bypasses the kernel driver and pokes a battery register, so it's not included here.
>
> **For battery longevity, just don't keep it plugged in at 100 % 24/7** — unplug when full, run it down to ~30–40 %, then recharge. That helps Li-ion lifespan more than any voltage cap would. Also note: a charge cap only limits the peak *while charging*; it never drains an already-full battery — to bring the level down you have to run on battery.

### Usage

```bash
uconsole-net 4g        # power on modem + dial LTE  (~36 s)
uconsole-net 4g-ap     # the above + start the Wi-Fi hotspot
uconsole-net off       # tear down + power off the modem  (~23 s)
uconsole-net status    # modem / connections / IPs
```

> **Note:** `4g-ap` expects a NetworkManager AP connection named `hotspot`. Create it once:
> ```bash
> sudo nmcli con add type wifi ifname wlan0 con-name hotspot autoconnect no ssid YOUR_SSID \
>   802-11-wireless.mode ap 802-11-wireless.band bg ipv4.method shared \
>   wifi-sec.key-mgmt wpa-psk wifi-sec.psk 'YOUR_PASSWORD'
> ```
> Bringing the hotspot up flips `wlan0` into AP mode, so it **drops your home Wi-Fi** (and any SSH over it). The uConsole then shares its 4G to hotspot clients.

### How it works (and why it's not faster)

- **Power**: `BCM24` is the main power latch, `BCM15` is PWRKEY. Power-on = pulse PWRKEY. Power-off = a `BCM24` low→high→low pulse + ~20 s (resets the power latch; a static low or a PWRKEY-off both fail — the module auto-restarts).
- **QMI cold-start wait**: after power-on we `stop ModemManager`, poll `qmicli --dms-get-model` until the modem answers (~15 s), *then* `start ModemManager`. This is the whole trick — MM now reliably picks `cdc-wdm0 (qmi)` instead of falling back to `ttyUSB2` PPP.
- **No `AT+CRESET` needed.** An earlier version soft-reset the modem to "fix" QMI; that works but adds a whole extra reboot cycle (~90 s total). Just waiting for QMI is enough → **~36 s**.
- The official RNDIS path is ~15 s because it needs no userspace at all; QMI is unavoidably slower because it must go through ModemManager. That extra ~20 s is the price of having a carrier that actually routes.

### Troubleshooting

| Symptom | Cause / Fix |
|---|---|
| `nmcli con up` → **`No carrier`**, `NM_DEVICE=ttyUSB2` | MM grabbed the AT port because QMI wasn't ready. Re-run `uconsole-net off` then `uconsole-net 4g`; the enable script waits for QMI. |
| `mmcli -m any` shows **`primary port: ttyUSB2`** | Same as above — MM fell back. It needs `cdc-wdm0 (qmi)`. |
| `192.168.225.x` address but **`Destination Net Unreachable`** | You're still in `9011` RNDIS and your carrier doesn't NAT. Do step 3 (switch to `9001`). |
| `mmcli -L` → **`No modems found`** right after power-on | Normal for ~15–20 s during QMI cold-start. The enable script polls for it. |
| `qmicli ... CID allocation ... timed out` | QMI not up yet (too early) — wait ~15 s after power-on. |

### Credits / References

- ClockworkPi uConsole wiki — [How to use the 4G extension](https://github.com/clockworkpi/uConsole/wiki/How-to-use-the-4G-extension)
- Official `startLTE.sh` / `stopLTE.sh` GPIO timing (Raspberry Pi OS image)
- SIMCom SIM7500/7600 Linux NDIS/QMI application notes

### License

MIT — see [LICENSE](LICENSE).

---

<a name="中文说明"></a>
## 中文说明

### 这是什么

一套脚本 + 手把手指南,让 **ClockworkPi uConsole(CM4)** 在社区 **Ubuntu 24.04** 镜像下点亮 **SIM7600G-H 4G 模组**,走 **QMI**(ModemManager + NetworkManager)。在日本用 **povo2.0(KDDI)** SIM 实测打通,但方法与运营商无关——换成你自己的 APN 即可。

| 项目 | 取值 |
|---|---|
| 设备 | ClockworkPi uConsole,CM4 核心板 |
| 模组 | SIMCom **SIM7600G-H**(4G 扩展板) |
| 系统 | 社区 **Ubuntu 24.04**(`ClockworkPi-Ubuntu-24.04-6.12.67`) |
| 方案 | ModemManager + NetworkManager 走 **QMI**(`cdc-wdm0` / `wwan0`) |
| 电源控制 | `pinctrl`,**BCM24**(主电源闩锁)+ **BCM15**(PWRKEY) |

### 为什么默认用不了

1. **没有上电脚本。** 社区 Ubuntu 镜像不带 `uconsole-4g-cm4`,模组从不上电(官方树莓派系统用 wiringPi 脚本上电)。
2. **USB 模式对某些运营商不通。** 出厂枚举为 `1e0e:9011`——纯 **RNDIS**。本应由模组内部拨号、把 LTE 数据 NAT 到 `usb0`/`enx…` 网卡;但某些运营商下模组拨上了却**不建立 NAT**,主机从模组内置 DHCP 拿到 `192.168.225.x`,但 ping 外网全被 `192.168.225.1` 回 `Destination Net Unreachable`。`9011` 的串口又**没有 PPP 数据口**(`ATD*99#` 失败),`AT$QCRMCALL` 在此固件无效。**死路。**
3. **QMI 冷启动时序。** 切到 `9001`(QMI)后能用,但 **GPIO 冷上电后 QMI 服务有 ~15 秒不响应**。此时 ModemManager(镜像里是开发版 **1.23.4**)抓不到 `cdc-wdm0`(`could not grab port cdc-wdm0: unhandled port type`),退化到 `ttyUSB2` 走 PPP,`nmcli con up` 报 **`No carrier`**(`NM_DEVICE=ttyUSB2`),而且 MM 一旦选错口不会自己改回。

### 前置依赖

```bash
sudo apt update
sudo apt install -y modemmanager network-manager libqmi-utils socat
# pinctrl 随树莓派/ClockworkPi 内核 userland 提供,确认一下:
command -v pinctrl mmcli nmcli qmicli socat
```

### 安装

#### 1. 装脚本

```bash
sudo install -m 755 scripts/uconsole-4g-cm4 /usr/local/bin/uconsole-4g-cm4
sudo install -m 755 scripts/uconsole-net    /usr/local/bin/uconsole-net
```

#### 2. 首次给模组上电(此时还是 `9011`)

```bash
sudo pinctrl set 24 op dh      # 主电源 ON
sudo pinctrl set 15 op dh      # PWRKEY 拉高
sleep 5
sudo pinctrl set 15 dl         # 松开 PWRKEY
sleep 20                       # 等启动
ls /dev/ttyUSB2                # 现在应该有了
```

#### 3. 切 USB 模式 `9011` → `9001`(QMI)—— **一次性,写入模组 NV 永久保留**

```bash
printf 'AT+CUSBPIDSWITCH?\r\n'        | sudo socat -t3 - /dev/ttyUSB2,b115200,raw,echo=0   # 应回 9011
printf 'AT+CUSBPIDSWITCH=9001,1,1\r\n'| sudo socat -t3 - /dev/ttyUSB2,b115200,raw,echo=0   # 切换
# 模组自动重启,重新枚举为 1e0e:9001,出现 /dev/cdc-wdm0 + wwan0
sleep 35
lsusb | grep 1e0e             # 1e0e:9001
ls /dev/cdc-wdm0              # QMI 控制口
```

> 写入模组非易失存储,**跨重启/断电保留**。想切回:`AT+CUSBPIDSWITCH=9011,1,1`。

#### 4. 建 NetworkManager LTE 连接(用**你自己的** APN)

```bash
sudo nmcli con add type gsm ifname '*' con-name lte \
  apn 你的APN \
  ipv4.method auto ipv6.method disabled \
  connection.autoconnect no
```

- `你的APN` 换成运营商 APN(povo2.0 = `povo.jp`,无鉴权)。
- `ipv6.method disabled` 强制**纯 IPv4**(运营商给 IPv6 但你不想要时很有用)。
- `autoconnect no` 改为手动控制(想开机自动拨号就设 `yes`)。

#### 5. 启用

```bash
sudo uconsole-net 4g
```

`uconsole-net 4g` 会先 `uconsole-4g-cm4 enable`(上电 + 等 QMI 就绪 + 启动 MM)再 `nmcli con up lte`。首次约 **36 秒**(其中 15 秒是模组 QMI 冷启动)。验证:

```bash
mmcli -m any | grep 'primary port'      # 应为 cdc-wdm0(不是 ttyUSB2)
ip -4 -brief addr show wwan0            # 一个 IPv4 地址
ping -I wwan0 -c3 1.1.1.1               # 0% 丢包
```

#### 6.(可选)系统托盘

pystray/AppIndicator 托盘菜单,一键 4G / 4G+热点 / 关闭(适配 GNOME Wayland)。

```bash
sudo apt install -y python3-pystray gir1.2-ayatanaappindicator3-0.1
cp tray/uconsole-tray.py ~/uconsole-tray.py
mkdir -p ~/.config/autostart
cp tray/uconsole-tray.desktop ~/.config/autostart/
# 若脚本放别处,改 .desktop 里的 Exec= 路径。
```

#### 7. 电池延寿——提示:软件限充在此硬件上**无效**

> ⚠️ **别试图用软件限制充电电压,uConsole 上没用。** 本指南早期版本曾建议写 `voltage_max=4100000`(经 sysfs 或 udev 规则)。实测证明无效:AXP221 驱动确实接受这个值、甚至会把它写进 PMIC 充电目标电压寄存器(`REG33` bit[6:5]),但**这块板子上那个目标位根本不决定实际充电终止电压**。把限制设为 4.1 V 连续生效 3 天,电池照样充到 4.186 V 且一直 "Charging"。真正的充电电路无视它。
>
> 唯一能真正限充的办法是装 `i2c-tools`、用轮询服务通过 I²C(bus 0,地址 0x34)直接翻转 AXP 充电使能位(`REG33` bit7)来模拟"充电开关"——但那绕过内核驱动、直戳电池寄存器,故本项目不收录。
>
> **想延寿,就别 24/7 满电插着** —— 充满拔掉、用到 ~30–40% 再充,这比任何电压上限都更有效。另注意:限充只压"充电时"的峰值,**不会把已经充满的电主动放下来**——要让电量下降,必须拔电用电。

### 用法

```bash
uconsole-net 4g        # 模组上电 + 拨号 LTE(~36 秒)
uconsole-net 4g-ap     # 上面的基础上再开 Wi-Fi 热点
uconsole-net off       # 断开 + 给模组断电(~23 秒)
uconsole-net status    # 模组 / 连接 / IP 状态
```

> **注:** `4g-ap` 需要一个名为 `hotspot` 的 NetworkManager AP 连接,先建一次:
> ```bash
> sudo nmcli con add type wifi ifname wlan0 con-name hotspot autoconnect no ssid 你的SSID \
>   802-11-wireless.mode ap 802-11-wireless.band bg ipv4.method shared \
>   wifi-sec.key-mgmt wpa-psk wifi-sec.psk '你的密码'
> ```
> 开热点会把 `wlan0` 切到 AP 模式,因此会**断开家里的 Wi-Fi**(以及经它的 SSH)。之后 uConsole 把 4G 共享给热点客户端。

### 工作原理(以及为什么没更快)

- **电源**:`BCM24` 是主电源闩锁,`BCM15` 是 PWRKEY。上电 = 脉冲 PWRKEY;关机 = `BCM24` 低→高→低脉冲 + 等 ~20 秒(复位电源闩锁;静态拉低或 PWRKEY 关机都会被模组自动重启顶回来)。
- **等 QMI 冷启动**:上电后先 `stop ModemManager`,轮询 `qmicli --dms-get-model` 直到模组应答(~15 秒),**再** `start ModemManager`。这是全部诀窍——这样 MM 才稳定选 `cdc-wdm0 (qmi)`,不退化到 `ttyUSB2` PPP。
- **不需要 `AT+CRESET`**。早期版本靠软重启模组来"修" QMI,能成但白白多一个重启周期(总共 ~90 秒)。只要等 QMI 就绪就够了 → **~36 秒**。
- 官方 RNDIS 路径 ~15 秒是因为完全不需要用户态软件;QMI 必须经过 ModemManager,所以注定慢一点。多出来的 ~20 秒,是换取"运营商真正能路由"的代价。

### 故障排查

| 现象 | 原因 / 解决 |
|---|---|
| `nmcli con up` → **`No carrier`**,`NM_DEVICE=ttyUSB2` | QMI 没就绪 MM 就抓了 AT 口。重跑 `uconsole-net off` 再 `uconsole-net 4g`,enable 脚本会等 QMI。 |
| `mmcli -m any` 显示 **`primary port: ttyUSB2`** | 同上,MM 退化了,它需要 `cdc-wdm0 (qmi)`。 |
| 有 `192.168.225.x` 地址但 **`Destination Net Unreachable`** | 还在 `9011` RNDIS 且运营商不 NAT。做第 3 步切到 `9001`。 |
| 刚上电 `mmcli -L` → **`No modems found`** | QMI 冷启动期 ~15–20 秒内正常,enable 脚本会轮询等待。 |
| `qmicli ... CID allocation ... timed out` | QMI 还没起来(太早),上电后等 ~15 秒。 |

### 致谢 / 参考

- ClockworkPi uConsole wiki — [How to use the 4G extension](https://github.com/clockworkpi/uConsole/wiki/How-to-use-the-4G-extension)
- 官方 `startLTE.sh` / `stopLTE.sh` 的 GPIO 时序(树莓派 OS 镜像)
- SIMCom SIM7500/7600 Linux NDIS/QMI 应用笔记

### 许可

MIT — 见 [LICENSE](LICENSE)。
