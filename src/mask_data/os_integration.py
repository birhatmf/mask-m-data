"""İşletim sistemini otomatik algılayan tek tıkla Sağ Tık Menüsü & Terminalsiz Uygulama Kısayolu kurucusu.

Desteklenen platformlar:
- Linux: KDE Dolphin (kio/servicemenus), GNOME Files/Nautilus (scripts), Nemo (actions) + XDG Uygulama Menüsü & Masaüstü .desktop
- Windows: HKCU Registry (yönetici yetkisi gerekmez) + Başlat Menüsü / Masaüstü VBScript/LNK kısayolu (siyah konsol penceresi açılmaz)
- macOS: Finder Hızlı Eylemi (~/Library/Services/*.workflow) + ~/Applications/Mask Data.app başlatıcısı
"""

from __future__ import annotations

import os
import platform
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

from .formats import SUPPORTED_SUFFIXES

# Calcite paletli gömülü SVG uygulama ikonu (#3C4044, #FD7B41, #EDBF9B, #DDDCDB)
APP_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <rect width="128" height="128" rx="28" fill="#3C4044"/>
  <rect x="24" y="30" width="80" height="12" rx="6" fill="#DDDCDB"/>
  <rect x="24" y="54" width="58" height="12" rx="6" fill="#EDBF9B"/>
  <rect x="24" y="78" width="80" height="20" rx="6" fill="#FD7B41"/>
</svg>
"""

LINUX_MIME_TYPES = (
    "application/pdf;"
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;"
    "application/vnd.ms-excel;"
    "application/vnd.ms-excel.sheet.macroEnabled.12;"
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document;"
    "image/jpeg;image/png;image/tiff;image/bmp;image/webp;"
    "text/plain;text/markdown;text/csv;text/tab-separated-values;application/json;text/html;application/xml;application/rtf;"
)


def detect_os_info() -> dict[str, str]:
    """Mevcut işletim sistemini ve dosya yöneticisi ipuçlarını döner."""
    plat = sys.platform
    if plat.startswith("linux"):
        desktop_env = (os.environ.get("XDG_CURRENT_DESKTOP") or os.environ.get("DESKTOP_SESSION") or "").strip()
        label = f"Linux ({desktop_env})" if desktop_env else "Linux"
        hint = (
            "Dolphin'de doğrudan sağ tık menüsünde; GNOME Files / Nautilus'ta "
            "'Betikler / Scripts > Mask Data ile Filtrele' altında görünür."
        )
        return {"platform": "linux", "label": label, "release": platform.release(), "context_hint": hint}
    if plat == "win32":
        return {
            "platform": "windows",
            "label": f"Windows {platform.release()}",
            "release": platform.version(),
            "context_hint": (
                "PDF/Excel/Word/görsel dosyalarına sağ tıklayıp 'Mask Data ile filtrele' seçin "
                "(Windows 11'de 'Daha fazla seçenek göster' altında görünür)."
            ),
        }
    if plat == "darwin":
        return {
            "platform": "macos",
            "label": f"macOS {platform.mac_ver()[0]}".strip(),
            "release": platform.mac_ver()[0],
            "context_hint": (
                "Finder'da belgelere sağ tıklayıp 'Hızlı Eylemler > Mask Data ile filtrele' seçin."
            ),
        }
    return {"platform": plat, "label": plat, "release": "", "context_hint": "Bu işletim sistemi için otomatik kurulum desteklenmiyor."}


def resolve_launcher_command() -> list[str]:
    """Mevcut çalışma ortamı için en güvenilir `mask-data-app` komutunu döner."""
    if getattr(sys, "frozen", False):
        return [str(Path(sys.executable).absolute())]
    # Sanal ortamda (venv) symlink'i takip etmeden bin/ dizinini koru
    py_exe = Path(sys.executable).absolute()
    sibling_app = py_exe.parent / ("mask-data-app.exe" if sys.platform == "win32" else "mask-data-app")
    if sibling_app.is_file():
        return [str(sibling_app)]
    return [str(py_exe), "-m", "mask_data.launcher"]


def _make_executable(path: Path) -> None:
    try:
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass


def _shell_join(parts: list[str]) -> str:
    return " ".join('"' + p.replace('"', '\\"') + '"' for p in parts)


def _desktop_dir(home: Path) -> Path | None:
    for name in ("Desktop", "Masaüstü"):
        cand = home / name
        if cand.is_dir():
            return cand
    return None


# ---------------------------------------------------------------------------
# Linux (KDE Dolphin + GNOME Nautilus + Nemo + XDG App Menu & Desktop)
# ---------------------------------------------------------------------------
def _linux_paths(home: Path | None = None) -> dict[str, Path]:
    h = home or Path.home()
    return {
        "bin_filter": h / ".local" / "bin" / "mask-data-filter",
        "bin_app": h / ".local" / "bin" / "mask-data-app-launch",
        "icon": h / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "mask-data.svg",
        "kde_menu": h / ".local" / "share" / "kio" / "servicemenus" / "mask-data.desktop",
        "nautilus_script": h / ".local" / "share" / "nautilus" / "scripts" / "Mask Data ile Filtrele",
        "nemo_action": h / ".local" / "share" / "nemo" / "actions" / "mask-data.nemo_action",
        "app_desktop": h / ".local" / "share" / "applications" / "mask-data.desktop",
    }


def _install_linux_context(home: Path | None = None) -> dict[str, Any]:
    paths = _linux_paths(home)
    cmd = _shell_join(resolve_launcher_command())

    paths["icon"].parent.mkdir(parents=True, exist_ok=True)
    paths["icon"].write_text(APP_ICON_SVG, encoding="utf-8")

    # Wrapper script: --context-filter çalıştırır (bildirimler launcher içinde yapılır)
    paths["bin_filter"].parent.mkdir(parents=True, exist_ok=True)
    paths["bin_filter"].write_text(f"#!/bin/sh\nexec {cmd} --context-filter \"$@\"\n", encoding="utf-8")
    _make_executable(paths["bin_filter"])

    wrapper = str(paths["bin_filter"])
    icon = str(paths["icon"])

    # KDE Dolphin Service Menu
    paths["kde_menu"].parent.mkdir(parents=True, exist_ok=True)
    paths["kde_menu"].write_text(
        "[Desktop Entry]\n"
        "Type=Service\n"
        f"MimeType={LINUX_MIME_TYPES}\n"
        "Actions=maskDataFilter;\n"
        "X-KDE-Priority=TopLevel\n"
        "X-KDE-Protocols=file\n\n"
        "[Desktop Action maskDataFilter]\n"
        "Name=Mask Data ile filtrele\n"
        f"Icon={icon}\n"
        f'Exec="{wrapper}" %F\n',
        encoding="utf-8",
    )
    _make_executable(paths["kde_menu"])

    # GNOME Files / Nautilus script
    paths["nautilus_script"].parent.mkdir(parents=True, exist_ok=True)
    paths["nautilus_script"].write_text(f"#!/bin/sh\nexec \"{wrapper}\" \"$@\"\n", encoding="utf-8")
    _make_executable(paths["nautilus_script"])

    # Cinnamon Nemo action
    paths["nemo_action"].parent.mkdir(parents=True, exist_ok=True)
    exts = ";".join(ext.lstrip(".") for ext in sorted(SUPPORTED_SUFFIXES))
    paths["nemo_action"].write_text(
        "[Nemo Action]\n"
        "Name=Mask Data ile filtrele\n"
        "Comment=Seçili belgelerdeki kişisel verileri yerel olarak maskele\n"
        f'Exec="{wrapper}" %F\n'
        f"Icon-Name={icon}\n"
        "Selection=notnone\n"
        f"Extensions={exts};\n",
        encoding="utf-8",
    )

    return {
        "ok": True,
        "installed": True,
        "files": [str(paths["bin_filter"]), str(paths["kde_menu"]), str(paths["nautilus_script"]), str(paths["nemo_action"])],
        "message": "Linux sağ tık entegrasyonu kuruldu (Dolphin, GNOME Files/Betikler ve Nemo).",
    }


def _uninstall_linux_context(home: Path | None = None) -> dict[str, Any]:
    paths = _linux_paths(home)
    for key in ("bin_filter", "kde_menu", "nautilus_script", "nemo_action"):
        paths[key].unlink(missing_ok=True)
    return {"ok": True, "installed": False, "message": "Linux sağ tık entegrasyonu kaldırıldı."}


def _install_linux_shortcut(home: Path | None = None) -> dict[str, Any]:
    h = home or Path.home()
    paths = _linux_paths(h)
    cmd = _shell_join(resolve_launcher_command())

    paths["icon"].parent.mkdir(parents=True, exist_ok=True)
    paths["icon"].write_text(APP_ICON_SVG, encoding="utf-8")

    paths["bin_app"].parent.mkdir(parents=True, exist_ok=True)
    paths["bin_app"].write_text(f"#!/bin/sh\nexec {cmd} \"$@\"\n", encoding="utf-8")
    _make_executable(paths["bin_app"])

    desktop_entry = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Version=1.0\n"
        "Name=Mask Data\n"
        "GenericName=KVKK Belge Maskeleme\n"
        "Comment=PDF, Excel, Word ve görsellerdeki kişisel verileri yerel olarak maskele\n"
        f'Exec="{paths["bin_app"]}"\n'
        f"Icon={paths['icon']}\n"
        "Terminal=false\n"
        "Categories=Utility;Security;Office;\n"
        "StartupNotify=true\n"
    )

    paths["app_desktop"].parent.mkdir(parents=True, exist_ok=True)
    paths["app_desktop"].write_text(desktop_entry, encoding="utf-8")
    _make_executable(paths["app_desktop"])

    created = [str(paths["app_desktop"])]
    desk = _desktop_dir(h)
    if desk is not None:
        desk_file = desk / "Mask Data.desktop"
        desk_file.write_text(desktop_entry, encoding="utf-8")
        _make_executable(desk_file)
        if shutil.which("gio"):
            subprocess.run(
                ["gio", "set", str(desk_file), "metadata::trusted", "true"],
                check=False,
                capture_output=True,
            )
        created.append(str(desk_file))

    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(paths["app_desktop"].parent)], check=False, capture_output=True)

    return {
        "ok": True,
        "installed": True,
        "files": created,
        "message": "Uygulama menüsü ve masaüstü kısayolu oluşturuldu. Artık terminal açmadan Mask Data'yı başlatabilirsiniz.",
    }


def _uninstall_linux_shortcut(home: Path | None = None) -> dict[str, Any]:
    h = home or Path.home()
    paths = _linux_paths(h)
    paths["app_desktop"].unlink(missing_ok=True)
    paths["bin_app"].unlink(missing_ok=True)
    desk = _desktop_dir(h)
    if desk is not None:
        (desk / "Mask Data.desktop").unlink(missing_ok=True)
    return {"ok": True, "installed": False, "message": "Uygulama kısayolu kaldırıldı."}


# ---------------------------------------------------------------------------
# Windows (HKCU Registry — Yönetici Yetkisi Gerekmez + Konsolsuz Başlatıcı)
# ---------------------------------------------------------------------------
def _install_windows_context() -> dict[str, Any]:
    import winreg  # type: ignore[import-not-found]

    cmd_parts = resolve_launcher_command()
    # python.exe yerine konsolsuz pythonw.exe tercih et
    exe = cmd_parts[0]
    if exe.lower().endswith("python.exe"):
        pyw = Path(exe).with_name("pythonw.exe")
        if pyw.is_file():
            cmd_parts = [str(pyw), *cmd_parts[1:]]
    full_cmd = f'{_shell_join(cmd_parts)} --context-filter "%1"'
    for ext in sorted(SUPPORTED_SUFFIXES):
        verb_path = rf"Software\Classes\SystemFileAssociations\{ext}\shell\MaskData.Filter"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, verb_path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "Mask Data ile filtrele")
            winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, cmd_parts[0])
            winreg.SetValueEx(key, "MultiSelectModel", 0, winreg.REG_SZ, "Player")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, verb_path + r"\command") as ckey:
            winreg.SetValueEx(ckey, "", 0, winreg.REG_SZ, full_cmd)
    return {
        "ok": True,
        "installed": True,
        "message": "Windows sağ tık menüsü kuruldu (yönetici yetkisi gerekmeden HKCU kaydı).",
    }


def _uninstall_windows_context() -> dict[str, Any]:
    import winreg  # type: ignore[import-not-found]

    for ext in sorted(SUPPORTED_SUFFIXES):
        base = rf"Software\Classes\SystemFileAssociations\{ext}\shell\MaskData.Filter"
        for sub in (base + r"\command", base):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except FileNotFoundError:
                pass
    return {"ok": True, "installed": False, "message": "Windows sağ tık menüsü kaldırıldı."}


def _install_windows_shortcut() -> dict[str, Any]:
    cmd_parts = resolve_launcher_command()
    exe = cmd_parts[0]
    if exe.lower().endswith("python.exe"):
        pyw = Path(exe).with_name("pythonw.exe")
        if pyw.is_file():
            cmd_parts = [str(pyw), *cmd_parts[1:]]
    target_cmd = _shell_join(cmd_parts)
    vbs_escaped = target_cmd.replace('"', '""')
    vbs_body = f'CreateObject("WScript.Shell").Run "{vbs_escaped}", 0, False\n'
    created = []
    start_menu = Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    for folder in (start_menu, _desktop_dir(Path.home())):
        if folder and folder.is_dir():
            out = folder / "Mask Data.vbs"
            out.write_text(vbs_body, encoding="utf-8")
            created.append(str(out))
    return {"ok": True, "installed": True, "files": created, "message": "Windows masaüstü ve Başlat menüsü kısayolu oluşturuldu."}


def _uninstall_windows_shortcut() -> dict[str, Any]:
    start_menu = Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    for folder in (start_menu, _desktop_dir(Path.home())):
        if folder:
            (folder / "Mask Data.vbs").unlink(missing_ok=True)
    return {"ok": True, "installed": False, "message": "Windows kısayolları kaldırıldı."}


# ---------------------------------------------------------------------------
# macOS (Finder Quick Action + ~/Applications/Mask Data.app)
# ---------------------------------------------------------------------------
def _install_macos_context(home: Path | None = None) -> dict[str, Any]:
    h = home or Path.home()
    repo_workflow = Path(__file__).resolve().parents[2] / "integrations" / "macos" / "Mask Data ile Filtrele.workflow"
    target = h / "Library" / "Services" / "Mask Data ile Filtrele.workflow"
    cmd = _shell_join(resolve_launcher_command())
    if repo_workflow.is_dir():
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(repo_workflow, target)
        wflow = target / "Contents" / "document.wflow"
        shell_cmd = f'{cmd} --context-filter "$@" >"${{TMPDIR:-/tmp}}/mask-data-quick-action.log" 2>&1'
        subprocess.run(
            ["/usr/bin/plutil", "-replace", "actions.0.action.ActionParameters.COMMAND_STRING", "-string", shell_cmd, str(wflow)],
            check=False,
        )
        subprocess.run(["/usr/bin/killall", "pbs"], check=False, capture_output=True)
        return {"ok": True, "installed": True, "files": [str(target)], "message": "macOS Finder Hızlı Eylemi kuruldu."}
    return {"ok": False, "installed": False, "message": "macOS workflow şablonu bulunamadı."}


def _uninstall_macos_context(home: Path | None = None) -> dict[str, Any]:
    h = home or Path.home()
    target = h / "Library" / "Services" / "Mask Data ile Filtrele.workflow"
    if target.exists():
        shutil.rmtree(target, ignore_errors=True)
    subprocess.run(["/usr/bin/killall", "pbs"], check=False, capture_output=True)
    return {"ok": True, "installed": False, "message": "macOS Finder Hızlı Eylemi kaldırıldı."}


def _install_macos_shortcut(home: Path | None = None) -> dict[str, Any]:
    h = home or Path.home()
    app_dir = h / "Applications" / "Mask Data.app" / "Contents"
    macos_dir = app_dir / "MacOS"
    macos_dir.mkdir(parents=True, exist_ok=True)
    cmd = _shell_join(resolve_launcher_command())
    launcher = macos_dir / "MaskData"
    launcher.write_text(f"#!/bin/sh\nexec {cmd} \"$@\"\n", encoding="utf-8")
    _make_executable(launcher)
    (app_dir / "Info.plist").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0"><dict>'
        '<key>CFBundleName</key><string>Mask Data</string>'
        '<key>CFBundleExecutable</key><string>MaskData</string>'
        '<key>CFBundleIdentifier</key><string>local.mask-data.app</string>'
        '<key>CFBundlePackageType</key><string>APPL</string>'
        '</dict></plist>\n',
        encoding="utf-8",
    )
    return {"ok": True, "installed": True, "files": [str(app_dir.parent)], "message": "~/Applications/Mask Data.app oluşturuldu."}


def _uninstall_macos_shortcut(home: Path | None = None) -> dict[str, Any]:
    h = home or Path.home()
    app_bundle = h / "Applications" / "Mask Data.app"
    if app_bundle.exists():
        shutil.rmtree(app_bundle, ignore_errors=True)
    return {"ok": True, "installed": False, "message": "macOS uygulama kısayolu kaldırıldı."}


# ---------------------------------------------------------------------------
# Public Cross-Platform API
# ---------------------------------------------------------------------------
def get_integration_status(home: Path | None = None) -> dict[str, Any]:
    os_info = detect_os_info()
    plat = os_info["platform"]
    context_installed = False
    shortcut_installed = False

    if plat == "linux":
        paths = _linux_paths(home)
        context_installed = paths["bin_filter"].is_file() and (
            paths["kde_menu"].is_file() or paths["nautilus_script"].is_file()
        )
        shortcut_installed = paths["app_desktop"].is_file()
    elif plat == "windows":
        try:
            import winreg  # type: ignore[import-not-found]

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Classes\SystemFileAssociations\.pdf\shell\MaskData.Filter",
            ):
                context_installed = True
        except Exception:  # noqa: BLE001
            context_installed = False
        start_menu = Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        shortcut_installed = (start_menu / "Mask Data.vbs").is_file()
    elif plat == "macos":
        h = home or Path.home()
        context_installed = (h / "Library" / "Services" / "Mask Data ile Filtrele.workflow").is_dir()
        shortcut_installed = (h / "Applications" / "Mask Data.app").is_dir()

    return {
        "os": os_info,
        "command": " ".join(resolve_launcher_command()),
        "context_menu_installed": context_installed,
        "shortcut_installed": shortcut_installed,
    }


def install_context_menu(home: Path | None = None) -> dict[str, Any]:
    plat = detect_os_info()["platform"]
    if plat == "linux":
        return _install_linux_context(home)
    if plat == "windows":
        return _install_windows_context()
    if plat == "macos":
        return _install_macos_context(home)
    return {"ok": False, "installed": False, "message": f"Desteklenmeyen işletim sistemi: {plat}"}


def uninstall_context_menu(home: Path | None = None) -> dict[str, Any]:
    plat = detect_os_info()["platform"]
    if plat == "linux":
        return _uninstall_linux_context(home)
    if plat == "windows":
        return _uninstall_windows_context()
    if plat == "macos":
        return _uninstall_macos_context(home)
    return {"ok": False, "installed": False, "message": f"Desteklenmeyen işletim sistemi: {plat}"}


def install_app_shortcut(home: Path | None = None) -> dict[str, Any]:
    plat = detect_os_info()["platform"]
    if plat == "linux":
        return _install_linux_shortcut(home)
    if plat == "windows":
        return _install_windows_shortcut()
    if plat == "macos":
        return _install_macos_shortcut(home)
    return {"ok": False, "installed": False, "message": f"Desteklenmeyen işletim sistemi: {plat}"}


def uninstall_app_shortcut(home: Path | None = None) -> dict[str, Any]:
    plat = detect_os_info()["platform"]
    if plat == "linux":
        return _uninstall_linux_shortcut(home)
    if plat == "windows":
        return _uninstall_windows_shortcut()
    if plat == "macos":
        return _uninstall_macos_shortcut(home)
    return {"ok": False, "installed": False, "message": f"Desteklenmeyen işletim sistemi: {plat}"}
