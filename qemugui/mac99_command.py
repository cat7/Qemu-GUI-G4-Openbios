"""Build the QEMU argv for a mac99 Machine and render it as run.command /
run.bat.

Pure: no Tk, no filesystem access beyond string handling. Mirrors
:mod:`qemugui.command`'s shape (one argv list, two renderings) with a
different, mac99-specific option set. See ``qemugui/mac99_model.py`` for the
ground truth each choice below is based on.

Order follows the user's own reference launcher (verbatim, given
2026-09-14): ``-L pc-bios -M mac99,via=... -smp N -display D -m M -boot c
[-vga none -global adb-mouse... ] -audiodev ... -global screamer.audiodev=snd
[-device ati-rage128-pro,romfile=...] -nic ... -drive ... -prom-env ...``.
``-boot c`` there is the disk-boot default (``Machine.boot_slot`` unset);
``build_argv`` emits ``-boot d`` instead when the marked slot
(``model.resolved_boot_kind``) is a CD -- see ``mac99_model.py``'s module
docstring for what that character actually selects.
"""

from __future__ import annotations

import os

from . import paths
from .paths import (qopt, split_extra_args, group_options, bat_quote, drive_format,
                    SUDO_KEEPALIVE)  # re-exported
from . import mac99_model as model
from . import usbhost
from .mac99_model import Machine

HEADER_NOTE = "Written by Qemu-system-ppc G4 Openbios GUI. Do not edit."

# Kept for anything still reading command.AUDIO_DEFAULT directly; the
# resolution itself goes through paths.resolve_audio.
AUDIO_DEFAULT = paths.AUDIO_DEFAULT

PC_BIOS_DIR = "pc-bios"
NINEP_FSDEV = "hostshare"
# ndrvloader runs from here, sets the 9P driver on the card, then boots
NDRVLOADER_ADDR = "0x4000000"
# per mille of each edge Mac OS X cuts off a tablet's range
TABLET_INSET = 75


def ninep_args(m: Machine, qd: str, platform: str) -> list[str]:
    """The shared folder as a Mac OS volume: Mac OS 8.6-9.2 with the driver
    OpenBIOS loads, Mac OS X with osx9p."""
    folder = os.path.expanduser(m.share.folder.strip())
    out = ["-fsdev", f"local,id={NINEP_FSDEV},path={qopt(folder)},"
                     "security_model=none,macos_compat=on",
           "-device", f"virtio-9p-pci,fsdev={NINEP_FSDEV},"
                      f"mount_tag={qopt(m.share.volume_name.strip())}"]
    return out


def loads_ndrvloader(m: Machine) -> bool:
    """OpenBIOS loads the Mac OS 9 virtio drivers (9P volume, tablet)."""
    return m.share.os9_driver_on or m.virtio_tablet


def ndrvloader_args(m: Machine, qd: str, platform: str) -> list[str]:
    if not loads_ndrvloader(m):
        return []
    return ["-device", f"loader,addr={NDRVLOADER_ADDR},"
                       f"file={qopt(_path(model.NDRVLOADER, qd, platform))}"]


def _path(p: str, base: str, platform: str) -> str:
    return paths.join_path(base, p, platform)


def machine_option(m: Machine) -> str:
    opt = f"{m.machine},via={m.via}"
    if m.usb_host_devices:
        opt += ",nec-usb=on"
    if m.decr_cap_ms > 0:
        opt += f",decr-cap-ms={int(m.decr_cap_ms)}"
    return opt


def nic_option(net) -> str:
    """Every mode goes through -nic with model=sungem: that is mac99's
    default_nic (hw/ppc/mac_newworld.c), made explicit rather than relied
    on."""
    if net.mode == "none":
        return "none"
    tail = f"model=sungem,mac={net.mac}"
    if net.mode == "user":
        fwd = "".join(f",hostfwd={r.proto}::{r.host_port}-:{r.guest_port}"
                      for r in net.hostfwd if not r.empty)
        return f"user,{tail}{fwd}"
    if net.mode in ("vmnet-bridged", "tap"):
        return f"{net.mode},ifname={qopt(net.ifname)},{tail}"
    if net.mode in ("vmnet-shared", "vmnet-host"):
        return f"{net.mode},{tail}"
    raise ValueError(f"unknown network mode {net.mode!r}")


def needs_sudo(m: Machine, platform: str = paths.HOST_PLATFORM) -> bool:
    """vmnet, host forward ports below 1024 and QEMU's usb-host, which takes a device from macOS only as
    root. Discs in a host optical drive belong to the console user."""
    usb = platform == "darwin" and bool(m.usb_host_devices)
    return paths.sudo_applies(m.network.needs_sudo or m.network.low_host_port or usb, platform)


CD_AUDIODEV = "cdaudio"


def _has_cd(m: Machine) -> bool:
    return any(d and d.file and d.kind == "cdrom" for d in m.ata)


def cd_audiodev_id(m: Machine) -> str:
    return "usb" if m.usb_audio else CD_AUDIODEV


def _ata_args(index: int, d, machine_dir: str, m: Machine, platform: str) -> list[str]:
    """-drive (and, for a CD that needs one, -device) for IDE position *index*.
    A CD with sound out, or a host drive, goes through -device ide-cd on the
    position's own bus and unit; a plain image keeps the -drive index= form."""
    host = d.kind == "cdrom" and paths.is_host_drive(d.file)
    fmt = "raw" if host else drive_format(d.format, d.file, machine_dir)
    name = "" if host else _path(d.file, machine_dir, platform)
    if d.kind != "cdrom":
        extra = ",snapshot=on" if fmt == "dmg" else ""
        return ["-drive", f"file={qopt(name)},format={fmt},media=disk,index={index}{extra}"]
    tail = ",readonly=on" if fmt == "dmg" else ""
    if not host and not m.cd_audio:
        return ["-drive", f"file={qopt(name)},format={fmt},media=cdrom,index={index}{tail}"]
    drive_id = f"cd{index}"
    if host:
        src = paths.host_drive_option(d.file, platform)
    else:
        src = f"file={qopt(name)},format={fmt}"
    dev = f"ide-cd,drive={drive_id},bus=ide.{index // 2},unit={index % 2}"
    if m.cd_audio:
        dev += f",audiodev={cd_audiodev_id(m)}"
    return ["-drive", f"if=none,id={drive_id},{src},media=cdrom{tail}", "-device", dev]


def prom_env_tokens(m: Machine) -> list[str]:
    """-prom-env pairs, in the order the reference launcher uses them. Empty
    strings are left out rather than sent as ``boot-device=`` -- an
    OpenBIOS variable set to nothing is not the same as one left alone."""
    pe = m.prom_env
    out = ["-prom-env", f"auto-boot?={'true' if pe.auto_boot else 'false'}",
          "-prom-env", f"vga-ndrv?={'true' if pe.vga_ndrv else 'false'}"]
    if pe.boot_device.strip():
        out += ["-prom-env", f"boot-device={pe.boot_device.strip()}"]
    if pe.boot_args.strip():
        out += ["-prom-env", f"boot-args={pe.boot_args.strip()}"]
    if loads_ndrvloader(m):
        out += ["-prom-env", "boot-command=init-program go"]
    return out


def build_argv(m: Machine, qemu_dir: str, machine_dir: str,
               platform: str = paths.HOST_PLATFORM, owned=None) -> list[str]:
    """The complete argv, first token = absolute path of the QEMU binary.
    *owned*: on Windows, the ids of the devices QEMU owns now (on WinUSB);
    only those of the ticked devices are passed through, none without it."""
    qd = qemu_dir
    argv: list[str] = [paths.join_path(qd, paths.qemu_binary_name(platform), platform)]

    argv += ["-L", _path(PC_BIOS_DIR, qd, platform)]
    argv += ["-bios", _path(m.bios or model.FIRMWARE_FILE, qd, platform)]
    argv += ["-M", machine_option(m)]
    argv += ["-smp", str(int(m.smp))]
    # VNC and a local display window are mutually exclusive here: -display
    # none plus -vnc is the combination confirmed working end-to-end
    # (5900+N listens, reachable) against this machine type.
    if m.vnc.strip():
        argv += ["-display", "none", "-vnc", m.vnc.strip()]
    else:
        argv += ["-display", m.display]
    argv += ["-m", str(int(m.ram_mb))]
    # 'c' tries the "hd" alias, anything else (here 'd') the "cd" one --
    # see mac99_model.py's module docstring for the alias mechanism.
    argv += ["-boot", "d" if model.resolved_boot_kind(m) == "cdrom" else "c"]

    if m.gpu:
        argv += ["-vga", "none"]
    if m.has_adb():
        argv += ["-global", "adb-mouse.extended-protocol=on"]

    audio = paths.resolve_audio(m.audio, platform)
    argv += ["-audiodev", f"{audio},id=snd", "-global", "screamer.audiodev=snd"]
    extra = _extra_tokens(m, platform)
    if m.usb_audio:
        # Own backend: a shared one is pinned at zero by the Screamer's idle voice.
        argv += ["-audiodev", f"{audio},id=usb", "-device", "usb-audio,audiodev=usb"]
    elif m.cd_audio and _has_cd(m):
        argv += ["-audiodev", f"{audio},id={CD_AUDIODEV}"]

    if m.gpu:
        parts = ["ati-radeon9800" if m.gpu.model == "radeon9800" else "ati-rage128-pro"]
        if m.gpu.model == "radeon9800":
            parts.append(f"gl={m.gpu.gl}")
            if m.gpu.gl_api == "metal":
                parts.append("gl-api=metal")
        if m.gpu.romfile:
            parts.append(f"romfile={qopt(_path(m.gpu.romfile, qd, platform))}")
        argv += ["-device", ",".join(parts)]
    if m.share.volume_on:
        argv += ninep_args(m, qd, platform)
    if m.usb_tablet:
        argv += ["-device", f"usb-tablet,axis-inset={TABLET_INSET}"]
    if m.virtio_tablet:
        argv += ["-device", "virtio-tablet-pci"]
    argv += ndrvloader_args(m, qd, platform)
    if m.midi.enabled:
        # the modem port (ESCC A), for the bridge in midi.py
        argv += ["-serial", f"tcp:127.0.0.1:{m.midi.port},server=on,wait=off"]

    argv += ["-nic", nic_option(m.network)]

    for index, d in enumerate(m.ata):
        if d is None or not d.file:
            continue
        argv += _ata_args(index, d, machine_dir, m, platform)

    for i, u in enumerate(m.usb_storage):
        if not u.file:
            continue
        drive_id = f"usbs{i}"
        argv += ["-drive", f"file={qopt(_path(u.file, machine_dir, platform))},"
                           f"format={drive_format(u.format, u.file, machine_dir)},"
                           f"if=none,id={drive_id}"]
        argv += ["-device", f"usb-storage,drive={drive_id}"]

    # NVRAM: mac99's macio-nvram is volatile unless a drive is attached
    # (hw/nvram/mac_nvram.c has a "drive" property, mac_newworld.c never
    # sets it). Attaching one here is what gives each machine folder its
    # own persistent nvram.img, the way g3beige's machines get one for free
    # from their own cwd.
    nvram_path = _path("nvram.img", machine_dir, platform)
    argv += ["-drive", f"if=none,id=nvr,file={qopt(nvram_path)},format=raw"]
    argv += ["-global", "macio-nvram.drive=nvr"]

    argv += prom_env_tokens(m)
    if platform == "darwin":
        argv += usbhost.qemu_tokens([(u.id, u.speed) for u in m.usb_host_devices])
    elif paths.is_windows(platform) and owned:
        argv += usbhost.qemu_tokens([(u.id, u.speed) for u in m.usb_host_devices
                                     if u.id in owned])
    if m.rtc_base.strip():
        argv += ["-rtc", f"base={m.rtc_base.strip()}"]
    argv += extra
    return argv


# mac99 has no PRAM file (see mac99_model.py's module docstring): only
# nvram.img is ever chowned back after a sudo run.
OWNED_SETTINGS_FILES = ("nvram.img",)


def _extra_tokens(m: Machine, platform: str) -> list[str]:
    """Extra arguments; with USB audio on, a usb-audio -device there is
    dropped in favour of the one with its own backend."""
    toks = split_extra_args(m.extra_args, platform)
    if not m.usb_audio:
        return toks
    out: list[str] = []
    i = 0
    while i < len(toks):
        if (toks[i] == "-device" and i + 1 < len(toks)
                and toks[i + 1].split(",")[0] == "usb-audio"):
            i += 2
            continue
        out.append(toks[i])
        i += 1
    return out


def extra_count(m: Machine, platform: str = paths.HOST_PLATFORM) -> int:
    return len(_extra_tokens(m, platform))


def render_shell(argv: list[str], sudo: bool = False, extra: int = 0) -> str:
    return paths.render_shell(argv, HEADER_NOTE, OWNED_SETTINGS_FILES, sudo, extra)


def render_bat(argv: list[str], extra: int = 0, title: str = "") -> str:
    return paths.render_bat(argv, HEADER_NOTE, extra, title)


def render_launcher(argv: list[str], platform: str = paths.HOST_PLATFORM, sudo: bool = False,
                    extra: int = 0, title: str = "", pre: tuple[str, ...] = ()) -> str:
    return paths.render_launcher(argv, HEADER_NOTE, platform, sudo, OWNED_SETTINGS_FILES, extra,
                                 title, pre)


def launcher_text(m: Machine, qemu_dir: str, machine_dir: str,
                  platform: str = paths.HOST_PLATFORM, owned=None) -> str:
    return render_launcher(build_argv(m, qemu_dir, machine_dir, platform, owned), platform,
                           needs_sudo(m, platform), extra_count(m, platform), m.name)


def write_launcher(m: Machine, qemu_dir: str, machine_dir: str,
                   platform: str = paths.HOST_PLATFORM, owned=None):
    from pathlib import Path
    import os
    import stat
    from .mac99_model import ensure_nvram_file
    ensure_nvram_file(machine_dir)
    argv = build_argv(m, qemu_dir, machine_dir, platform, owned)
    text = render_launcher(argv, platform, needs_sudo(m, platform), extra_count(m, platform),
                           m.name)
    path = Path(machine_dir) / paths.launcher_name(platform)
    path.write_text(text, encoding="utf-8", newline="")
    if not paths.is_windows(platform):
        st = os.stat(path)
        os.chmod(path, st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path, argv
