#!/usr/bin/env python3
# uConsole 网络托盘:一键 4G / 4G+热点 / 关闭(AppIndicator 菜单式)
# 适配自 DGX 的 trayIcon.py;后端强制 appindicator 以适配 Wayland+GNOME。
# 无后台轮询:图标与菜单文字统一经 update_menu() 刷新,只在
#   "点击动作 / 动作完成后(延后首刷,跳过 USB 注销残留窗口)" 时触发。
import os
os.environ.setdefault("PYSTRAY_BACKEND", "appindicator")

import subprocess
import threading
from PIL import Image, ImageDraw

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib

import pystray
from pystray import MenuItem as item

NET = "/usr/local/bin/uconsole-net"
AT_PORT = "/dev/ttyUSB2"        # 模组上电后出现的 AT 控制口,用作"4G 已上电"判据

busy = {"v": False}             # 切换进行中,期间禁用菜单防重复点击
_icon = {"ref": None}           # 主 Icon 对象引用


# ── 状态探测 ──────────────────────────────────────────────────────────
def _active_cons():
    try:
        out = subprocess.check_output(
            ["nmcli", "-t", "-f", "NAME", "con", "show", "--active"],
            text=True, stderr=subprocess.DEVNULL)
        return {l.strip() for l in out.splitlines() if l.strip()}
    except Exception:
        return set()


def _state():
    if busy["v"]:
        return "busy"
    if "hotspot" in _active_cons():
        return "ap"
    if os.path.exists(AT_PORT):
        return "4g"
    return "off"


_TEXT = {
    "busy": "切换中…",
    "ap":   "● 4G + 热点 (192.168.250.1)",
    "4g":   "● 4G 已开",
    "off":  "○ 已关闭",
}


# ── 图标 ──────────────────────────────────────────────────────────────
_COLOR = {
    "off":  (150, 150, 150),
    "4g":   (60, 200, 90),
    "ap":   (70, 140, 240),
    "busy": (235, 185, 40),
}


def create_image(state="off"):
    c = _COLOR.get(state, _COLOR["off"])
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for x0, y0, x1, y1 in [(8, 40, 18, 56), (22, 30, 32, 56),
                           (36, 20, 46, 56), (50, 10, 60, 56)]:
        d.rectangle((x0, y0, x1, y1), fill=c)
    return img


def _refresh():
    """重建菜单(文字)+ 刷新图标。只在动作相关时刻调用,空闲不调用。"""
    ic = _icon["ref"]
    if ic is not None:
        ic.update_menu()        # 触发 _build_menu 重算文字,并在其中刷新图标


def _settle():
    if not busy["v"]:
        _refresh()
    return False                # 一次性,不重复(非轮询)


# ── 动作 ──────────────────────────────────────────────────────────────
def _run_net(arg):
    if busy["v"]:
        return
    busy["v"] = True
    _refresh()                  # 立即显示"切换中"+黄图标

    def worker():
        subprocess.run([NET, arg],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def done():
            busy["v"] = False
            # 不立刻刷新:动作刚完成时 USB 注销可能还残留 ~1s,会误闪上一状态;
            # 延后 2s 首刷、5s 再补一次,跳过这个窗口。
            GLib.timeout_add_seconds(2, _settle)
            GLib.timeout_add_seconds(5, _settle)
            return False
        GLib.idle_add(done)

    threading.Thread(target=worker, daemon=True).start()


# ── 菜单(由 update_menu()/启动 触发;顺便据状态刷新图标)──────────────
def _build_menu():
    st = _state()
    ic = _icon["ref"]
    if ic is not None:
        ic.icon = create_image(st)
    b = busy["v"]
    m_on = os.path.exists(AT_PORT)
    ap_on = (st == "ap")
    return (
        item(_TEXT[st], None, enabled=False),
        pystray.Menu.SEPARATOR,
        item("开启 4G",        lambda i, it: _run_net("4g"),
             enabled=not b and not m_on),
        item("开启 4G + 热点", lambda i, it: _run_net("4g-ap"),
             enabled=not b and not ap_on),
        item("关闭 4G / 热点", lambda i, it: _run_net("off"),
             enabled=not b and (m_on or ap_on)),
        pystray.Menu.SEPARATOR,
        item("退出", lambda i, it: i.stop()),
    )


# ── 入口 ──────────────────────────────────────────────────────────────
def on_ready(icon):
    _icon["ref"] = icon
    icon.visible = True
    icon.update_menu()          # 启动按真实状态渲染一次


def main():
    icon = pystray.Icon("uconsole-net", create_image("off"),
                        "uConsole 网络", menu=pystray.Menu(_build_menu))
    icon.run(setup=on_ready)


if __name__ == "__main__":
    main()
