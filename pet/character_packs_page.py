# -*- coding: utf-8 -*-
"""设置页「角色与素材」——角色包两栏管理（在线与已安装 / 本地导入）+ 分件下载。

**为什么单独成模块**：``modern_settings_dialog.py`` 有硬行数预算且明文规定
「再往上帝类里塞新页面时只许降不涨」。对话框里只留三行接线，页面本体在这里。

数据侧（:func:`installed_packs`）是纯函数、可单测；Qt 部分只负责把数据画出来 +
把下载丢到后台线程（绝不在 GUI 线程下载/解压）。
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLayout,
                               QProgressBar, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget, QWidgetItem)

from . import aboutme_download as aboutme
from . import pack_download as pd
from .settings_widgets import CollapsibleGroup, SettingsSection
from .updater import _trusted_https_url

ENV_REGISTRY = "PET_PACK_REGISTRY"

#: 官方角色包清单地址（按序尝试）：优先指向 ``hunmer/aboutme-pets`` 的
#: ``pets.json`` 多镜像（与 ``aboutme_download.ABOUTME_REGISTRY_URLS`` 同源）。
#: ``PET_PACK_REGISTRY`` 环境变量仍可整体覆盖（测试/自建源）。
DEFAULT_REGISTRY_URLS: tuple[str, ...] = aboutme.ABOUTME_REGISTRY_URLS


def registry_urls() -> list[str]:
    """清单地址列表（按序尝试）；环境变量覆盖时只有一条。"""
    override = os.environ.get(ENV_REGISTRY, "").strip()
    if override:
        return [override]
    return list(DEFAULT_REGISTRY_URLS)


def _version_tuple(text: str) -> tuple[int, ...]:
    nums: list[int] = []
    for piece in str(text).strip().lstrip("vV").split("."):
        try:
            nums.append(int(piece))
        except ValueError:
            nums.append(0)
    return tuple(nums)


def app_supports(app_min: str) -> bool:
    """当前应用版本是否满足包的 ``app_min``（不满足的包显示但置灰，不隐藏）。"""
    from .updater import APP_VERSION
    have, want = _version_tuple(APP_VERSION), _version_tuple(app_min or "0")
    n = max(len(have), len(want))
    return have + (0,) * (n - len(have)) >= want + (0,) * (n - len(want))


def _on_use_clicked(version_dir, button: QPushButton | None = None) -> None:
    """按钮回调：写活动包指针（**重启后生效**），结果**显示在按钮上**。

    终审：激活失败只记日志 = 用户以为成功了。成功 → 按钮变「已选择，重启后生效」
    并置灰；被拒（core 不闭环）→ 按钮恢复并显示原因。
    """
    try:
        ok = use_pack(version_dir)
    except Exception:      # noqa: BLE001 - 激活失败不该炸设置页
        logging.getLogger(__name__).warning('激活素材包失败', exc_info=True)
        ok = False
    if button is not None:
        if ok:
            button.setText("已选择，重启后生效")
            button.setEnabled(False)
        else:
            button.setText("使用这套（core 不完整，不可激活）")
            button.setEnabled(True)
    if not ok:
        logging.getLogger(__name__).warning('激活素材包被拒绝（core 不闭环？）: %s', version_dir)


def use_pack(version_dir) -> bool:
    """把已装的一套设为**活动包**（"使用这套"）。**重启后生效**。

    装完不自动切：这一步是用户显式选择。core 不闭环的版本会被 `set_active`
    拒绝（返回 False），页面据此提示而不是假装成功。播放进程在下次启动时
    校验指针并应用（PACK-MARKET-DESIGN-v2 §3：首版不做热切换）。
    """
    from . import character_pack as cp
    return cp.set_active(Path(version_dir))


def characters_root() -> Path:
    """角色包安装根目录（**固定用户数据目录**）。

    优先级：``PET_PACK_DIR`` 环境变量（测试/自定义）→ 用户数据目录下的
    ``characters/``（``catalog.user_characters_dir()``，产品发现链认这里）。

    早期版本直接写内置 ``assets/characters``（受保护、升级被覆盖）；
    后来取第一个外部根（exe 同目录/cwd）——可能受保护装不上、换工作目录
    就装丢（终审点名）。现在固定落用户数据目录。
    """
    override = os.environ.get("PET_PACK_DIR", "").strip()
    if override:
        return Path(override)
    from .catalog import user_characters_dir
    return user_characters_dir()


def _positive_int(value) -> int:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def _index_disk_bytes(index: dict, clips=None) -> int:
    """只读 character.json 的轻量字节字段：disk_bytes → bytes → clips bytes 之和。"""
    for field in ("disk_bytes", "bytes"):
        value = _positive_int(index.get(field))
        if value > 0:
            return value
    total = 0
    for clip in (clips if clips is not None else index.get("clips")) or []:
        if isinstance(clip, dict):
            total += _positive_int(clip.get("bytes"))
    return total


def _pack_roots() -> list[Path]:
    from .catalog import external_character_dirs
    seen_roots: set[Path] = set()
    roots: list[Path] = []
    for candidate in (characters_root(), *external_character_dirs()):
        resolved = candidate.resolve(strict=False)
        if resolved not in seen_roots:
            seen_roots.add(resolved)
            roots.append(candidate)
    return roots


def _installed_dirs_signature(roots: list[Path]) -> tuple:
    """安装目录轻量指纹（仅根/角色目录 mtime，不递归）：用于复用已安装快照。"""
    signature: list[tuple] = []
    for base in roots:
        try:
            st = base.stat()
        except OSError:
            signature.append((str(base), None))
            continue
        entry: list = [str(base), int(st.st_mtime_ns)]
        try:
            for child in sorted(base.iterdir()):
                if child.is_dir():
                    try:
                        entry.append((child.name, int(child.stat().st_mtime_ns)))
                    except OSError:
                        continue
        except OSError:
            pass
        signature.append(tuple(entry))
    return tuple(signature)


def installed_packs(root: Path | str | None = None) -> list[dict]:
    """扫描已安装角色包：``<root>/<id>/<version>-<variant>-<WxH>/character.json``。

    ``root`` 为空时依次扫描 ``characters_root()`` 与 ``catalog.external_character_dirs()``
    （目录与 ``(id, folder)`` 按优先级去重，兼容改名前的老目录）。
    返回按 id/版本排序的字典列表；索引读不出的目录跳过（不让一条坏包掀翻列表）。
    """
    if root is not None:
        roots = [Path(root)]
    else:
        roots = _pack_roots()
    out: list[dict] = []
    seen_packs: set[tuple[str, str]] = set()
    for base in roots:
        if not base.is_dir():
            continue
        for index_path in sorted(base.glob("*/*/character.json")):
            try:
                index = json.loads(index_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(index, dict):
                continue
            folder = index_path.parent
            cid = str(index.get("id") or folder.parent.name)
            key = (cid, folder.name)
            if key in seen_packs:
                continue
            seen_packs.add(key)
            clips = index.get("clips") or []
            parts: dict[str, int] = {}
            for clip in clips:
                if not isinstance(clip, dict):
                    continue
                part = str(clip.get("part") or "core")
                parts[part] = parts.get(part, 0) + 1
            light_bytes = _index_disk_bytes(index, clips)
            out.append({
                "id": cid,
                "name": str(index.get("name") or index.get("id") or folder.parent.name),
                "folder": folder.name,
                "path": folder,
                "canvas": index.get("canvas") or [0, 0],
                "pipeline": index.get("pipeline") or "",
                "clips": len(clips),
                "parts": parts,
                "bytes": light_bytes,
                "origin": str(index.get("origin") or ""),
                "source": str(index.get("source") or ""),
                "disk_bytes": light_bytes,
            })
    # 「当前使用」= active.json 指针指向的那套（不是版本号最高的那套）
    for row in out:
        row["active"] = _is_active(row["path"])
    out.sort(key=lambda r: (r["id"], r["folder"]))
    return out


def _is_active(folder: Path) -> bool:
    """该版本是否是所在角色的活动包（读 `active.json`，坏指针一律 False）。"""
    pointer = folder.parent / "active.json"
    try:
        doc = json.loads(pointer.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(doc, dict) and doc.get("use") == folder.name


def _fmt_mb(n: int) -> str:
    """体积文案：保留既有格式；未知体积的调用方先用 _positive_int 判定。"""
    try:
        count = max(0, int(n or 0))
    except (TypeError, ValueError):
        count = 0
    if count <= 0:
        return "0 MB"
    if count < 1048576:
        return f"{max(1, round(count / 1024))} KB"
    return f"{count / 1048576:.0f} MB"


#: 分件体积未知（源未提供元数据）的统一文案：绝不再渲染成 0 MB。
_PART_SIZE_UNKNOWN = "体积待下载时确定"


def _fmt_part_bytes(n) -> str:
    count = _positive_int(n)
    return _fmt_mb(count) if count > 0 else _PART_SIZE_UNKNOWN


def _installed_info_text(prefix: str, disk_bytes) -> str:
    count = _positive_int(disk_bytes)
    if count > 0:
        return f"{prefix} · 约 {_fmt_mb(count)}"
    return f"{prefix} · 体积统计中…"


def _batch_progress_text(part, index: int, total: int) -> str:
    text = f"下载 {part.name}（{index}/{total}"
    count = _positive_int(getattr(part, "bytes", 0))
    if count > 0:
        text += f"，{_fmt_mb(count)}"
    return text + "）…"


#: 后台实测磁盘占用缓存：(str(version_dir), mtime_ns) → 字节数（轻量、无递归）。
_DISK_USAGE_CACHE: dict[tuple[str, int], int] = {}


def _disk_usage_cache_key(version_dir) -> tuple[str, int] | None:
    path = Path(version_dir)
    try:
        return str(path), int(path.stat().st_mtime_ns)
    except OSError:
        return None


def _known_disk_bytes(version_dir, row: dict | None = None) -> int:
    """O(1) 体积：先查实测缓存，再退回索引轻量字段；未命中返回 0，绝不遍历磁盘。"""
    target = Path(version_dir)
    cache_key = _disk_usage_cache_key(target)
    if cache_key is not None and cache_key in _DISK_USAGE_CACHE:
        return _positive_int(_DISK_USAGE_CACHE.get(cache_key))
    if row:
        for key in ("disk_bytes", "bytes"):
            value = _positive_int(row.get(key))
            if value > 0:
                return value
    try:
        index = json.loads((target / "character.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    return _index_disk_bytes(index) if isinstance(index, dict) else 0


#: 画布 → 用户能读的画质档名（720p 高清包落地时同一张表直接生效）
_QUALITY_LABELS = {(640, 360): "标清", (1280, 720): "高清"}


def _quality_label(canvas) -> str:
    return _QUALITY_LABELS.get((int(canvas[0]), int(canvas[1])),
                               f"{canvas[0]}×{canvas[1]}")


def _friendly_error(text) -> str:
    """下载失败的人话版（URL / 字节数 / 异常细节不甩到用户脸上）。"""
    t = str(text)
    if "磁盘空间不足" in t:
        return t
    # core 收口缺口必须原样带到卡片上（具体缺哪类动作/哪段 clip 损坏），
    # 不许被下面的通用「校验失败」文案吞掉。
    if ("core 缺口" in t or "core 闭包" in t or "角色包安装校验失败" in t
            or "未写入 active.json" in t or "meta.json" in t):
        return re.sub(r"https?://\S+", "下载源", t)[:260]
    if "另一个下载" in t or "另一个安装" in t:
        return "另一个下载任务正在进行，请稍候"
    if "未完成的安装事务" in t:
        return "上次安装未收尾，请重启应用后重试"
    if "sha256 不符" in t or "校验失败" in t:
        return "下载内容校验失败，请重试"
    if "字节数不符" in t or "没有可用的下载地址" in t or "urlopen" in t.lower():
        return "网络连接多次中断（已保留断点），请重试"
    # 兜底：URL 一律抹成「下载源」，只留短句
    return re.sub(r"https?://\S+", "下载源", t)[:80]


#: ``aboutme`` 在线包缺专属 click/turn 时的温和提示（运行时自动回退待机）。
ABOUTME_ACTION_HINT = "不含专属点击/转向动作，将使用待机替代"


def _aboutme_family(*, source="", variant="", folder="") -> bool:
    """是否属于 ``aboutme`` 在线精灵包家族（source 标记 / variant / 版本目录名）。"""
    if str(source or "").strip().lower() == "aboutme":
        return True
    if str(variant or "").strip().lower() == "aboutme":
        return True
    return "aboutme" in str(folder or "").strip().lower().split("-")


def _core_categories(target: Path) -> set[str] | None:
    """读索引里 core 分件已声明的动作类（读不到返回 None）。"""
    try:
        doc = json.loads((Path(target) / "character.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    categories: set[str] = set()
    for clip in doc.get("clips") or []:
        if not isinstance(clip, dict):
            continue
        if str(clip.get("part") or "core") == "core":
            categories.add(str(clip.get("category") or "").strip().lower())
    return categories


def _aboutme_action_hint(target: Path | None, *, is_aboutme: bool) -> str:
    """aboutme 包缺 click/turn 时返回温和提示；两者都有或非 aboutme 返回空串。"""
    if not is_aboutme:
        return ""
    categories = None
    if target is not None and (Path(target) / "character.json").is_file():
        categories = _core_categories(Path(target))
    if categories is not None and {"click", "turn"} <= categories:
        return ""
    return ABOUTME_ACTION_HINT


def _parse_part_filename(path: Path) -> tuple[str, str] | None:
    """从分件文件名解析 ``(角色 id, 版本目录名)``。

    发布门产物的命名是 ``<id>-<version>-<variant>-<WxH>.<part>.zip``
    （``dsh1-1.0.0-aboutme-640x360.extra1.zip``）。用户手动下载的文件叫别的
    名字就拒掉（版本目录名没法猜——猜错了装成"另一个包"）。
    """
    m = re.match(r"^([A-Za-z0-9_-]+)-([0-9][A-Za-z0-9._-]*)-([A-Za-z0-9_-]+)-(\d+x\d+)\.[A-Za-z0-9_-]+\.zip$",
                 path.name)
    if not m:
        return None
    cid, version, variant, wh = m.group(1), m.group(2), m.group(3), m.group(4)
    return cid, f"{version}-{variant}-{wh}"


class _LocalInstaller(QWidget):
    """「从本地文件安装…」：选一个分件 zip，走与应用内下载**完全相同**的安装闸
    （解包预算 / 结构校验 / 发行身份 / 能播验证 / 事务安装），并先对照官方
    在线清单防冒充：官方同名同目录只认 SHA-256 一致的包，其余归入本地导入栏。"""

    done = Signal(str, bool)

    def __init__(self, parent=None, *, on_installed=None, on_changed=None,
                 registry_packs=None):
        super().__init__(parent)
        self._on_installed = on_installed
        self._on_changed = on_changed
        self._registry_packs = registry_packs
        self._btn = QPushButton("从本地文件安装…", self)
        self._btn.setAccessibleName("从本地文件安装角色包")
        self._btn.clicked.connect(self._pick)
        self._status = QLabel("", self)
        self._status.setObjectName("settingHint")
        self._status.setWordWrap(True)
        self.done.connect(self._on_done)

    def button(self) -> QPushButton:
        return self._btn

    def status(self) -> QLabel:
        return self._status

    def _pick(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        selected, _ = QFileDialog.getOpenFileName(
            self, "选择角色包分件", str(Path.home()),
            "角色包分件 (*.zip)")
        if not selected:
            return
        path = Path(selected)
        parsed = _parse_part_filename(path)
        if parsed is None:
            self._status.setText(
                "文件名需为 <角色>-<版本>-<变体>-<宽x高>.<分件>.zip 格式"
                "（与发布页一致，例如 dsh1-1.0.0-aboutme-640x360.extra1.zip）")
            return
        cid, folder = parsed
        self._btn.setEnabled(False)
        self._status.setText("正在校验并安装…")
        registry = self._registry_packs() if callable(self._registry_packs) else self._registry_packs
        try:
            registry_packs = list(registry or ())
        except Exception:      # noqa: BLE001 - 清单读不到按空清单校验（归本地）
            registry_packs = []

        def work() -> None:
            try:
                status, reason = pd.validate_local_import_against_registry(
                    path, cid, folder, registry_packs)
                if status == "rejected":
                    self.done.emit(reason or "该文件不能作为官方角色包导入", False)
                    return
                target = characters_root() / cid / folder
                origin = "official" if status == "official" else "local"
                info = pd.install_part(path, target, origin=origin)
                where = "官方角色包" if origin == "official" else "本地导入角色包"
                self.done.emit(
                    f"已作为{where}安装 {info.get('clips', 0)} 段，重启后生效", True)
            except Exception as exc:      # noqa: BLE001 - 失败要显示给用户
                self.done.emit(f"失败：{_friendly_error(exc)}", False)

        threading.Thread(target=work, daemon=True, name="pack-local-install").start()

    def _on_done(self, text: str, ok: bool) -> None:
        # 按钮/状态标签可能已随卡片重建被删（逻辑对象活着、可见对象死了）：
        # 与 _RegistryLoader._emit 同纪律，死了就丢，_rerender 会重建出新状态。
        try:
            self._status.setText(text)
            # 本地安装完成后按钮必须**恢复可点**（P2：离线/清单为空时页面
            # 没有 _entries 不会重建入口，不许一次成功后入口永久禁用）
            self._btn.setEnabled(True)
        except RuntimeError:
            pass
        if ok:
            for cb in (self._on_installed, self._on_changed):
                if cb is not None:
                    try:
                        cb()
                    except Exception:      # noqa: BLE001
                        logging.getLogger(__name__).debug('装完刷新失败', exc_info=True)


#: 状态徽标（rich text 彩色圆点；蓝=当前使用、绿=已安装、灰=未安装、黄=需升级）
_BADGE_ACTIVE = "<span style='color:#3a7bd5'>●</span> 当前使用"
_BADGE_NONE = "<span style='color:#999999'>○</span> 未安装"
_BADGE_INSTALLED = "<span style='color:#3d9a50'>●</span> 已安装"


def _badge_installed(done: int, total: int) -> str:
    return f"<span style='color:#3d9a50'>●</span> 已装 {done}/{total}"


def _pack_display_title(cid, name, quality, version, variant="") -> str:
    """统一卡片标题：显示名与素材 ID 同时给出，ID 永远可见（dsh1/gemini/dsh…）。"""
    cid_text = str(cid or "").strip()
    display = ""
    try:
        from . import catalog as _catalog
        display = str(_catalog.character_display_name(cid_text) or "").strip()
    except Exception:      # noqa: BLE001 - 显示名读不到退回清单名
        display = ""
    if not display or display.casefold() == cid_text.casefold():
        alt = str(name or "").strip()
        if alt:
            display = alt
    head = cid_text
    if display and display.casefold() != cid_text.casefold():
        head = f"{display} ({cid_text})"
    return f"{head} · {quality} {version}{variant}"


def _quality_for(canvas, folder: str = "") -> str:
    try:
        width = int((canvas or [0, 0])[0] or 0)
        height = int((canvas or [0, 0])[1] or 0)
    except (TypeError, ValueError, IndexError):
        width = height = 0
    if width > 0 and height > 0:
        return _quality_label((width, height))
    match = re.search(r"-(\d+)x(\d+)$", str(folder or ""))
    return f"{match.group(1)}×{match.group(2)}" if match else ""


def _part_names_on_disk(target: Path) -> list[str]:
    """索引声明的分件名（没有 character.json 时按 core 兜底）。"""
    try:
        doc = json.loads((Path(target) / "character.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ["core"]
    if not isinstance(doc, dict):
        return ["core"]
    names: list[str] = []
    raw_parts = doc.get("parts")
    if isinstance(raw_parts, list):
        for piece in raw_parts:
            text = str(piece or "").strip()
            if text and text not in names:
                names.append(text)
    if not names:
        for clip in doc.get("clips") or []:
            if isinstance(clip, dict):
                text = str(clip.get("part") or "core").strip() or "core"
                if text not in names:
                    names.append(text)
    return names or ["core"]


def _preview_pixmap(target: Path) -> QPixmap | None:
    """包预览图：core 的 idle 第一段首帧（96×54；读不到就给 None，卡片显示占位）。"""
    try:
        idle_root = Path(target) / "anim" / "idle"
        if not idle_root.is_dir():
            return None
        for clip in sorted(idle_root.iterdir()):
            frame = clip / "f_0001.webp"
            if frame.is_file():
                pm = QPixmap(str(frame))
                if not pm.isNull():
                    return pm.scaled(96, 54, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
    except OSError:
        pass
    return None


class _ActionFlowLayout(QLayout):
    """按钮行流式布局：一行放不下就自动折行，窄窗不裁切、竖向可增高。"""

    def __init__(self, parent=None, *, h_spacing: int = 8, v_spacing: int = 6):
        super().__init__(parent)
        self._items: list = []
        self._h = int(h_spacing)
        self._v = int(v_spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addWidget(self, widget) -> None:  # noqa: N802 - Qt API
        if widget.parentWidget() is not self.parentWidget():
            widget.setParent(self.parentWidget())
        self.addItem(QWidgetItem(widget))

    def addItem(self, item) -> None:  # noqa: N802 - Qt API
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index):  # noqa: N802 - Qt API
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):  # noqa: N802 - Qt API
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):  # noqa: N802 - Qt API
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt API
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt API
        return self._do_layout(QRect(0, 0, int(width), 0), test_only=True)

    def setGeometry(self, rect) -> None:  # noqa: N802 - Qt API
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):  # noqa: N802 - Qt API
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802 - Qt API
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(),
                            margins.top() + margins.bottom())

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(),
                             -margins.right(), -margins.bottom())
        x = area.x()
        y = area.y()
        line_height = 0
        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h
            if next_x - self._h > area.right() and line_height > 0:
                x = area.x()
                y = y + line_height + self._v
                next_x = x + hint.width() + self._h
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + margins.bottom()


class _PackCard(QFrame):
    """一个素材包一张卡（复用 ``settingsCard`` 样式令牌）。

    布局：左预览图 96×54，右侧 标题+徽标 / 信息行 / 操作按钮 / 进度条 / 折叠明细。
    下载进度（``progress_value`` 信号）驱动真进度条——不展开也看得见（用户拍板
    的包行进度要求的卡片化落地）。
    """

    def __init__(self, title: str, badge: str, info: str, *,
                 preview: QPixmap | None = None, parent=None,
                 disk_prefix: str | None = None):
        super().__init__(parent)
        self._disk_prefix = disk_prefix
        self.setObjectName("settingsCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(12)
        preview_label = QLabel(self)
        preview_label.setFixedSize(96, 54)
        self._preview_label = preview_label
        if preview is not None:
            preview_label.setPixmap(preview)
        else:
            preview_label.setText("无预览")
            preview_label.setObjectName("settingHint")
            preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(preview_label, 0, Qt.AlignmentFlag.AlignTop)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(8)
        title_label = QLabel(title, self)
        title_label.setObjectName("settingLabel")
        title_label.setWordWrap(True)
        title_label.setMinimumWidth(0)
        title_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        head.addWidget(title_label, 1)
        badge_label = QLabel(badge, self)
        badge_label.setObjectName("settingHint")
        head.addWidget(badge_label, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        right.addLayout(head)
        self._info = QLabel(info, self)
        self._info.setObjectName("settingHint")
        self._info.setWordWrap(True)
        right.addWidget(self._info)
        self._actions_host = QWidget(self)
        self._actions_host.setObjectName("packActionRow")
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        self._actions_host.setSizePolicy(policy)
        self._actions = _ActionFlowLayout(self._actions_host)
        right.addWidget(self._actions_host)
        self._status = QLabel("", self)
        self._status.setObjectName("settingHint")
        self._status.setWordWrap(True)
        self._status.setVisible(False)
        right.addWidget(self._status)
        self._bar = QProgressBar(self)
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        self._bar.setVisible(False)
        right.addWidget(self._bar)
        self._extra = QVBoxLayout()
        self._extra.setContentsMargins(0, 0, 0, 0)
        right.addLayout(self._extra)
        outer.addLayout(right, 1)

    def add_action(self, widget: QWidget) -> None:
        self._actions.addWidget(widget)

    def add_extra(self, widget: QWidget) -> None:
        self._extra.addWidget(widget)

    def set_progress(self, got: int, total: int) -> None:
        """数值进度（0..total）：下载中显示进度条，其它时刻藏起来。"""
        if total > 0 and 0 <= got < total:
            self._bar.setVisible(True)
            self._bar.setValue(min(99, got * 100 // max(1, total)))
        else:
            self._bar.setVisible(False)

    def hide_progress(self) -> None:
        self._bar.setVisible(False)

    def set_info(self, text: str) -> None:
        self._info.setText(text)

    def set_disk_bytes(self, disk_bytes: int) -> None:
        """后台实测体积原地回填：只改信息行，不重建卡片/分区。"""
        if not self._disk_prefix:
            return
        try:
            count = _positive_int(disk_bytes)
            suffix = (f" · 约 {_fmt_mb(count)}" if count > 0
                      else " · 体积暂不可用")
            self._info.setText(f"{self._disk_prefix}{suffix}")
        except RuntimeError:
            pass

    def set_status(self, text: str) -> None:
        """卡片级状态提示（如卸载失败）；空串收起。"""
        self._status.setText(str(text or ""))
        self._status.setVisible(bool(str(text or "").strip()))

    def set_preview(self, pixmap: QPixmap | None) -> None:
        """主线程安全回填预览图（卡片可能已随刷新销毁 → 忽略 RuntimeError）。"""
        if pixmap is None or pixmap.isNull():
            return
        try:
            self._preview_label.setText("")
            self._preview_label.setPixmap(pixmap)
        except RuntimeError:
            pass

    def has_preview(self) -> bool:
        try:
            return not self._preview_label.pixmap().isNull()
        except RuntimeError:
            return False


def _safe_card_done(card: _PackCard, static_hint: str, text: str, ok: bool) -> None:
    """下载收尾写卡片：卡片可能已随 _rerender 被 deleteLater（P1 复核），
    与 _RegistryLoader._emit 同纪律——死了就丢，重建的新卡自有正确状态。"""
    try:
        card.hide_progress()
        card.set_info(static_hint if ok else text)
    except RuntimeError:
        pass


class _BatchDownloader(QWidget):
    """「一键下载全部」：把缺的分件逐个下完（后台线程，进度经 signal 回主线程）。

    与 ``_Downloader`` 同一纪律：绝不在 GUI 线程下载/解压；装完由
    ``on_installed``（重建已安装区块）与 ``on_changed``（重铺清单行）收尾。
    """

    done = Signal(str, bool)
    progressed = Signal(str)
    #: 数值进度（got, total）：卡片进度条用，与文字进度同一次采样发出。
    progress_value = Signal(object, object)

    def __init__(self, pack, parts, target_dir: Path, parent=None, *,
                 on_installed=None, on_changed=None,
                 button_text: str = "一键下载全部"):
        super().__init__(parent)
        self._pack = pack
        self._parts = list(parts)
        self._target = target_dir
        self._on_installed = on_installed
        self._on_changed = on_changed
        self._btn = QPushButton(button_text, self)
        self._btn.setAccessibleName(f"{button_text} {pack.id} 角色包")
        self._btn.clicked.connect(self._start)
        self._status = QLabel("", self)
        self._status.setObjectName("settingHint")
        self.done.connect(self._on_done)
        self.progressed.connect(self._status.setText)

    def button(self) -> QPushButton:
        return self._btn

    def status(self) -> QLabel:
        return self._status

    def _start(self) -> None:
        self._btn.setEnabled(False)

        def work() -> None:
            try:
                missing = [p for p in self._parts
                           if p.name not in _installed_part_names(self._target)]
                if not missing:
                    self.done.emit("已是全部安装状态", True)
                    return
                probe = self._target
                while not probe.exists() and probe != probe.parent:
                    probe = probe.parent
                import shutil
                free = shutil.disk_usage(probe).free
                need = (sum(p.bytes for p in missing)
                        + int(sum((p.unpacked_bytes or p.bytes) for p in missing) * 1.2))
                if free < need:
                    raise pd.DownloadError(
                        f"磁盘空间不足：约需 {need // 1048576} MB，剩余 {free // 1048576} MB")
                for i, part in enumerate(missing, 1):
                    self.progressed.emit(
                        _batch_progress_text(part, i, len(missing)))
                    archive = pd.download_part(
                        part, self._target,
                        progress=lambda got, total: self.progress_value.emit(got, total))
                    pd.install_part(
                        archive, self._target,
                        require_core=(str(part.name) == "core"))
                    try:
                        archive.unlink()
                    except OSError:
                        pass
                self.done.emit("全部已安装，重启后生效", True)
            except Exception as exc:      # noqa: BLE001 - 失败要显示给用户
                self.done.emit(f"失败：{_friendly_error(exc)}", False)

        threading.Thread(target=work, daemon=True,
                         name=f"pack-dl-all-{self._pack.id}").start()

    def _on_done(self, text: str, ok: bool) -> None:
        # 按钮/状态标签可能已随卡片重建被删（逻辑对象活着、可见对象死了）：
        # 与 _RegistryLoader._emit 同纪律，死了就丢，_rerender 会重建出新状态。
        try:
            self._status.setText(text)
            self._btn.setEnabled(not ok)
        except RuntimeError:
            pass
        if ok:
            for cb in (self._on_installed, self._on_changed):
                if cb is not None:
                    try:
                        cb()
                    except Exception:      # noqa: BLE001 - 刷新失败不改下载结果
                        logging.getLogger(__name__).debug('装完刷新失败', exc_info=True)


class _Downloader(QWidget):
    """一个分件一行：名字 + 体积 + 进度/结果。下载跑在后台线程。"""

    done = Signal(str, bool)
    #: 进度也必须经 signal 回主线程——在 worker 线程里直接 setText 是跨线程碰
    #: QWidget（Qt 不允许，轻则警告重则崩）。
    progressed = Signal(str)
    #: 数值进度（got, total）：卡片进度条用。
    progress_value = Signal(object, object)

    def __init__(self, part: pd.Part, target_dir: Path, parent=None, *,
                 on_installed=None, on_changed=None):
        super().__init__(parent)
        self._part = part
        self._target = target_dir
        self._on_installed = on_installed
        self._on_changed = on_changed
        part_bytes = _positive_int(getattr(part, "bytes", 0))
        label = (f"下载 {part.name}（{_fmt_mb(part_bytes)}）"
                 if part_bytes > 0 else f"下载 {part.name}")
        self._btn = QPushButton(label, self)
        self._btn.clicked.connect(self._start)
        self._status = QLabel("", self)
        self._status.setObjectName("settingHint")
        self.done.connect(self._on_done)
        self.progressed.connect(self._status.setText)

    def button(self) -> QPushButton:
        return self._btn

    def status(self) -> QLabel:
        return self._status

    def _start(self) -> None:
        self._btn.setEnabled(False)
        self._status.setText("下载中…")

        def work() -> None:
            try:
                if aboutme.is_aboutme_part(self._part):
                    info = aboutme.download_and_install_aboutme_part(
                        self._part, self._target,
                        progress=lambda got, total: (
                            self.progressed.emit(
                                f"下载并切片 {got}/{total} 段（{got * 100 // max(1, total)}%）"),
                            self.progress_value.emit(got, total)))
                    self.done.emit(f"已安装 {info['clips']} 段，重启后生效", True)
                    return
                # 磁盘不足预检（终审：几百 MB 的东西下到一半才发现放不下是最差的
                # 失败方式）。压缩包 + 解包余量（webp 已压缩，解包≈下载体积）按 2 倍算。
                probe = self._target
                while not probe.exists() and probe != probe.parent:
                    probe = probe.parent
                free = __import__("shutil").disk_usage(probe).free
                # 压缩包 + 解包余量（清单带 unpacked_bytes 时按真实解包体积 +20%）
                unpacked = self._part.unpacked_bytes or self._part.bytes
                need = self._part.bytes + int(unpacked * 1.2)
                if free < need:
                    raise pd.DownloadError(
                        f"磁盘空间不足：约需 {need // 1048576} MB，剩余 {free // 1048576} MB")
                archive = pd.download_part(
                    self._part, self._target,
                    progress=lambda got, total: (
                        self.progressed.emit(
                            f"下载中 {got // 1048576}/{total // 1048576} MB"
                            f"（{got * 100 // max(1, total)}%）"),
                        self.progress_value.emit(got, total)))
                pd.install_part(
                    archive, self._target,
                    require_core=(str(self._part.name) == "core"))
                try:
                    archive.unlink()
                except OSError:
                    pass
                # 重启生效：装完只改磁盘与指针，播放进程下次启动时校验并应用
                self.done.emit("已安装，重启后生效", True)
            except Exception as exc:      # noqa: BLE001 - 失败要显示给用户
                self.done.emit(f"失败：{_friendly_error(exc)}", False)

        threading.Thread(target=work, daemon=True, name=f"pack-dl-{self._part.name}").start()

    def _on_done(self, text: str, ok: bool) -> None:
        # 按钮/状态标签可能已随卡片重建被删（逻辑对象活着、可见对象死了）：
        # 与 _RegistryLoader._emit 同纪律，死了就丢，_rerender 会重建出新状态。
        try:
            self._status.setText(text)
            self._btn.setEnabled(not ok)
        except RuntimeError:
            pass
        if ok:
            for cb in (self._on_installed, self._on_changed):
                if cb is not None:
                    try:
                        cb()
                    except Exception:      # noqa: BLE001 - 刷新失败不改下载结果
                        logging.getLogger(__name__).debug('装完刷新失败', exc_info=True)


#: 注册表响应体积上限：无上限 `read()` 会被一个坏源拖住（也可能吃满内存）。
#: 注册表是几 KB 的清单，1 MiB 已经非常宽松（终审第四轮 B12）。
MAX_REGISTRY_BYTES = 1024 * 1024


def _fetch_registry_text(url: str) -> str:
    """取注册表正文（**限体积 + 来源白名单**）。超限直接报错，不做"截断后解析"。

    清单地址也要过可信 URL 校验（终审：清单是整个信任链的根，不能什么 URL
    都 urlopen）——官方默认地址与 ``PET_PACK_REGISTRY`` 覆盖都必须 https 且
    主机在白名单里。
    """
    if not _trusted_https_url(url):
        raise ValueError(f"清单地址不在可信白名单（必须 https + 官方主机）: {url}")
    from .pack_download import trusted_urlopen
    with trusted_urlopen(url, timeout=20) as resp:      # noqa: S310 - 已过白名单+逐跳校验
        raw = resp.read(MAX_REGISTRY_BYTES + 1)
    if len(raw) > MAX_REGISTRY_BYTES:
        raise ValueError(f"注册表超过体积上限 {MAX_REGISTRY_BYTES} 字节")
    return raw.decode("utf-8")


def _registry_parts(urls) -> list[tuple[pd.Pack, pd.Part]]:
    """按序拉注册表并摊平成 (pack, part) 列表；全部失败抛最后一个错误。

    拉取、JSON 解码、结构校验（``parse_registry``）都在**同一个逐源尝试边界**
    里（P2：第一个源返回合法 JSON 但清单结构不合法时，不许就此放弃镜像组——
    换下一个源，全灭才报错）。
    """
    last: Exception | None = None
    for url in urls:
        try:
            data = json.loads(_fetch_registry_text(url))
            out: list[tuple[pd.Pack, pd.Part]] = []
            packs = (
                aboutme.parse_aboutme_registry(data)
                if aboutme.is_aboutme_registry(data)
                else pd.parse_registry(data)
            )
            for pack in packs:
                for part in pack.parts:
                    out.append((pack, part))
            return out
        except Exception as exc:      # noqa: BLE001 - 换下一个镜像
            last = exc
            continue
    raise ValueError(str(last) if last else "没有可用的清单地址")


class _RegistryLoader(QObject):
    """注册表**后台拉取**（终审 B12：设置页构造时同步联网会卡住整个窗口）。"""

    loaded = Signal(object)      # list[(pack, part)]
    failed = Signal(str)

    def __init__(self, urls, parent=None):
        super().__init__(parent)
        self._urls = list(urls)

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="pack-registry").start()

    def _run(self) -> None:
        try:
            entries = _registry_parts(self._urls)
        except Exception as exc:      # noqa: BLE001 - 失败要显示给用户
            self._emit(self.failed, str(exc))
            return
        self._emit(self.loaded, entries)

    @staticmethod
    def _emit(signal, payload) -> None:
        """设置页可能已经关了：对象已析构时 emit 会抛 RuntimeError（线程里无法被
        pytest 捕获，会报未处理线程异常）。这里按"没人收就丢掉"处理。"""
        try:
            signal.emit(payload)
        except RuntimeError:
            pass


ONLINE_SECTION_TITLE = "角色包（在线与已安装）"
LOCAL_SECTION_TITLE = "本地导入的角色包"


def _section_description(title: str) -> str:
    """从组描述表取一句人话；异步重建分区后描述不丢。"""
    try:
        from .settings_page_guide import SECTION_GUIDE
    except Exception:      # noqa: BLE001
        return ""
    return str(SECTION_GUIDE.get(title) or "")


def _config_dir_for(dialog=None) -> Path | None:
    """卸载清理需要的配置目录：优先当前对话框的 config.path.parent。"""
    try:
        config = getattr(dialog, "config", None) if dialog is not None else None
        if config is None:
            from .config import Config
            config = Config()
        path = getattr(config, "path", None)
        return Path(path).parent if path is not None else None
    except Exception:      # noqa: BLE001 - 取不到配置目录只影响退出已召唤角色
        return None


def _is_last_version(version_dir) -> bool:
    """该版本是否是该角色唯一剩下的版本（决定卸载是否要退出已召唤角色）。"""
    target = Path(version_dir)
    try:
        for child in target.parent.iterdir():
            if (child.is_dir() and child.name != target.name
                    and (child / "character.json").is_file()):
                return False
    except OSError:
        return True
    return True


class _RemotePreviewLoader(QObject):
    """远程预览图后台加载器（挂在长寿 content 上，结果经信号回主线程）。"""

    loaded = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._requested: set[str] = set()
        self._lock = threading.Lock()

    def request(self, key: str, pack, cache_dir=None) -> None:
        with self._lock:
            if key in self._requested:
                return
            self._requested.add(key)
        threading.Thread(target=self._run, args=(str(key), pack, cache_dir),
                         daemon=True, name=f"pack-preview-{key}").start()

    def _run(self, key: str, pack, cache_dir) -> None:
        path = None
        try:
            path = (aboutme.fetch_remote_preview(pack)
                    if cache_dir is None else
                    aboutme.fetch_remote_preview(pack, cache_dir))
        except Exception:      # noqa: BLE001 - 预览图失败不影响主流程
            path = None
        if not path:
            return
        try:
            self.loaded.emit(str(key), str(path))
        except RuntimeError:
            pass


class _Uninstaller(QObject):
    """后台卸载（等已召唤角色退出的等待不占 GUI 线程）。"""

    done = Signal(bool, str)

    def __init__(self, version_dir, config_dir=None, parent=None):
        super().__init__(parent)
        self._version_dir = Path(version_dir)
        self._config_dir = config_dir

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="pack-uninstall").start()

    def _run(self) -> None:
        try:
            from . import character_pack as cp
            cp.uninstall_pack(self._version_dir, config_dir=self._config_dir)
            ok, message = True, ""
        except Exception as exc:      # noqa: BLE001 - 失败要回到卡片上
            ok, message = False, str(exc)
        try:
            self.done.emit(ok, message)
        except RuntimeError:
            pass


class _DiskUsageWorker(QObject):
    """单后台线程逐包实测真实磁盘占用；结果经 Signal(str, int) 回 GUI 线程。"""

    measured = Signal(str, int)
    finished = Signal()

    def __init__(self, jobs, parent=None):
        super().__init__(parent)
        self._jobs = list(jobs)

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="pack-disk-usage").start()

    def _run(self) -> None:
        from . import character_pack as cp
        for key, version_dir in self._jobs:
            path = Path(version_dir)
            try:
                value = max(0, int(cp.pack_disk_usage_bytes(path) or 0))
            except Exception:      # noqa: BLE001 - 统计失败不影响卡片
                continue
            cache_key = _disk_usage_cache_key(path)
            if cache_key is not None:
                _DISK_USAGE_CACHE[cache_key] = value
            try:
                self.measured.emit(str(key), value)
            except RuntimeError:
                return
        try:
            self.finished.emit()
        except RuntimeError:
            pass


class _PacksPage(QObject):
    """角色包两栏管理：在线与已安装官方包 / 本地导入包（共用 ``_PackCard``）。

    两个 ``SettingsSection`` 始终是域内容 ``layout`` 的直接子块：刷新只原位
    替换块内容，不改变层级（设置页按区直找的覆盖守卫依赖这一点）。
    """

    def __init__(self, layout: QVBoxLayout, content: QWidget, *, dialog=None):
        super().__init__(content)
        self._layout = layout
        self._content = content
        self._dialog = dialog
        self._entries: list | None = None
        self._failed = False
        self._registry_packs: list = []
        self._preview_cache: dict[str, QPixmap] = {}
        self._cards: dict[str, _PackCard] = {}
        self._workers: list[QObject] = []
        self._uninstall_jobs: dict[int, tuple] = {}
        self._installed_cache: list[dict] | None = None
        self._installed_cache_signature: tuple | None = None
        self._installed_targets: dict[str, Path] = {}
        self._shown = False
        self._disk_worker: _DiskUsageWorker | None = None
        self._disk_rescan_pending = False
        self._preview_loader = _RemotePreviewLoader(content)
        self._preview_loader.loaded.connect(self._on_remote_preview)
        self._online_section = self._make_section(ONLINE_SECTION_TITLE, self._online_rows())
        self._local_section = self._make_section(LOCAL_SECTION_TITLE, self._local_rows())
        self._layout.addWidget(self._online_section)
        self._layout.addWidget(self._local_section)
        self._content.installEventFilter(self)
        self._loader = _RegistryLoader(registry_urls(), self)
        self._loader.loaded.connect(self._on_registry_loaded)
        self._loader.failed.connect(self._on_registry_failed)
        self._loader.start()

    # ------------------------------------------------------------ 分区与刷新
    def _make_section(self, title: str, rows) -> SettingsSection:
        return SettingsSection(title, rows, self._content,
                               description=_section_description(title))

    def _replace_section(self, attr: str, title: str, rows) -> None:
        old = getattr(self, attr)
        idx = self._layout.indexOf(old)
        self._layout.removeWidget(old)
        old.hide()
        old.deleteLater()
        section = self._make_section(title, rows)
        if idx < 0:
            idx = 0 if attr == "_online_section" else 1
        self._layout.insertWidget(idx, section)
        setattr(self, attr, section)

    def _installed_snapshot_for_page(self, *, force: bool = False) -> list[dict]:
        roots = _pack_roots()
        signature = _installed_dirs_signature(roots)
        if (not force and self._installed_cache is not None
                and signature == self._installed_cache_signature):
            return self._installed_cache
        snapshot = installed_packs()
        self._installed_cache = snapshot
        self._installed_cache_signature = signature
        return snapshot

    def eventFilter(self, watched, event):  # noqa: N802 - Qt API
        if watched is self._content and event.type() == QEvent.Type.Show:
            self._shown = True
            self._schedule_disk_usage()
        return super().eventFilter(watched, event)

    def _schedule_disk_usage(self) -> None:
        if not self._shown:
            return
        if self._disk_worker is not None:
            self._disk_rescan_pending = True
            return
        jobs: list[tuple[str, Path]] = []
        for key, target in list(self._installed_targets.items()):
            cache_key = _disk_usage_cache_key(target)
            if cache_key is None or cache_key in _DISK_USAGE_CACHE:
                continue
            jobs.append((key, target))
        if not jobs:
            return
        worker = _DiskUsageWorker(jobs, self._content)
        worker.measured.connect(self._on_disk_usage_measured)
        worker.finished.connect(self._on_disk_worker_finished)
        self._disk_worker = worker
        self._workers.append(worker)
        worker.start()

    def _on_disk_usage_measured(self, key: str, disk_bytes: int) -> None:
        card = self._cards.get(str(key))
        if card is not None:
            card.set_disk_bytes(disk_bytes)

    def _on_disk_worker_finished(self) -> None:
        worker = self.sender()
        if worker is not None:
            try:
                self._workers.remove(worker)
            except ValueError:
                pass
        if worker is self._disk_worker:
            self._disk_worker = None
        if self._disk_rescan_pending:
            self._disk_rescan_pending = False
            self._schedule_disk_usage()

    def _rebuild_sections(self, *, rescan: bool = False) -> None:
        installed = self._installed_snapshot_for_page(force=rescan)
        self._cards = {}
        self._installed_targets = {}
        self._replace_section("_online_section", ONLINE_SECTION_TITLE,
                              self._online_rows(installed))
        self._replace_section("_local_section", LOCAL_SECTION_TITLE,
                              self._local_rows(installed))
        self._schedule_disk_usage()

    def _refresh_all(self) -> None:
        self._rebuild_sections(rescan=True)

    @staticmethod
    def _key(cid, folder) -> str:
        return f"{cid}|{folder}"

    def _register_card(self, key: str, card: _PackCard) -> None:
        self._cards[key] = card

    # ------------------------------------------------------------ 清单回调
    def _on_registry_loaded(self, entries) -> None:
        self._entries = list(entries or [])
        self._failed = False
        seen: set[tuple[str, str]] = set()
        packs: list = []
        for pack, _part in self._entries:
            try:
                key = (str(pack.id), pack.folder_name())
            except Exception:      # noqa: BLE001
                continue
            if key not in seen:
                seen.add(key)
                packs.append(pack)
        self._registry_packs = packs
        self._rebuild_sections()

    def _on_registry_failed(self, message: str) -> None:
        logging.getLogger(__name__).info('角色包清单拉取失败: %s', message)
        self._entries = None
        self._failed = True
        self._registry_packs = []
        self._rebuild_sections()

    # ------------------------------------------------------------ 远程预览
    def _preview_for(self, key: str, target: Path, pack=None) -> QPixmap | None:
        try:
            local = _preview_pixmap(target) if Path(target).is_dir() else None
        except OSError:
            local = None
        if local is not None:
            self._preview_cache[key] = local
            return local
        cached = self._preview_cache.get(key)
        if cached is not None:
            return cached
        if pack is not None:
            self._preview_loader.request(key, pack)
        return None

    def _on_remote_preview(self, key: str, path: str) -> None:
        pixmap = QPixmap(path)
        if pixmap.isNull():
            return
        scaled = pixmap.scaled(96, 54, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
        self._preview_cache[key] = scaled
        card = self._cards.get(key)
        if card is not None:
            try:
                card.set_preview(scaled)
            except RuntimeError:
                pass

    # ------------------------------------------------------------ 第一栏：在线与已安装
    def _online_rows(self, installed: list[dict] | None = None) -> list:
        rows: list[QWidget] = []
        if self._failed:
            rows.append(_InfoRow(
                self._content, "暂时拉不到在线清单",
                "以下仅显示本地已安装的角色包；网络恢复后可下载更多角色。"))
        elif self._entries is None:
            rows.append(_InfoRow(
                self._content, "正在拉取角色包列表…",
                "网络慢或源不可达时不会卡住设置页"))
        if installed is None:
            installed = self._installed_snapshot_for_page()
        if self._entries:
            official = {
                (str(row["id"]), str(row["folder"])): row
                for row in installed
                if str(row.get("origin") or "") != "local"
            }
            for (_cid, _folder), (pack, parts) in self._group_entries(self._entries).items():
                row = official.get((str(pack.id), pack.folder_name()))
                rows.append(self._online_pack_card(pack, parts, row))
            return rows
        if self._entries is None:
            # 正在加载或拉不到清单：仍把本地已安装的官方包留在第一栏。
            for row in installed:
                if str(row.get("origin") or "") == "local":
                    continue
                rows.append(self._installed_row_card(row))
        else:
            rows.append(_InfoRow(
                self._content, "在线清单里暂无角色包",
                "当前只显示本地已安装的角色包，它们列在下方「本地导入的角色包」中。"))
        return rows

    @staticmethod
    def _group_entries(entries):
        grouped: dict[tuple[str, str], list] = {}
        for pack, part in entries:
            key = (str(pack.id), pack.folder_name())
            if key not in grouped:
                grouped[key] = [pack, []]
            grouped[key][1].append(part)
        return grouped

    def _online_pack_card(self, pack, parts, row) -> _PackCard:
        cid = str(pack.id)
        folder = pack.folder_name()
        key = self._key(cid, folder)
        target = Path(row["path"]) if row is not None else characters_root() / cid / folder
        installed = _installed_part_names(target) if row is not None else set()
        total_parts = len(parts)
        done = len(installed)
        active = bool(row.get("active")) if row is not None else False
        disk = _known_disk_bytes(target, row) if row is not None else 0
        clips = int(row.get("clips") or 0) if row is not None else 0
        quality = _quality_label(pack.canvas)
        variant = str(getattr(pack, "variant", "") or "base")
        variant_suffix = "" if variant in ("", "base") else f" · {variant}"
        title = _pack_display_title(cid, getattr(pack, "name", cid), quality,
                                    str(getattr(pack, "version", "")), variant_suffix)
        preview = self._preview_for(key, target, pack)
        if not app_supports(getattr(pack, "app_min", "0")):
            card = _PackCard(
                title, _BADGE_NONE,
                f"需要应用 ≥ {pack.app_min} 才能使用，请先升级应用",
                preview=preview, parent=self._content)
            self._register_card(key, card)
            return card

        if done <= 0:
            badge = _BADGE_NONE
            total = sum(_positive_int(getattr(p, "bytes", 0)) for p in parts)
            if total > 0:
                info = f"未安装 · {total_parts} 个分件（共 {_fmt_mb(total)}）"
            else:
                info = f"未安装 · {total_parts} 个分件（{_PART_SIZE_UNKNOWN}）"
            state = "none"
            disk_prefix = None
        elif done < total_parts:
            badge = _badge_installed(done, total_parts)
            disk_prefix = f"已装 {done}/{total_parts} 个分件 · {clips} 段动画"
            info = _installed_info_text(disk_prefix, disk)
            state = "partial"
        else:
            badge = _BADGE_ACTIVE if active else _BADGE_INSTALLED
            disk_prefix = f"{clips} 段动画"
            info = _installed_info_text(disk_prefix, disk)
            state = "full"
        card = _PackCard(title, badge, info, preview=preview, parent=self._content,
                         disk_prefix=disk_prefix)
        self._register_card(key, card)
        if _aboutme_family(
                source=(row.get("source") if row is not None else ""),
                variant=variant, folder=folder):
            hint = _aboutme_action_hint(
                target if row is not None else None, is_aboutme=True)
            if hint:
                card.set_status(hint)
        if row is not None:
            self._installed_targets[key] = target
        static_hint = info

        if state == "none":
            batch = _BatchDownloader(
                pack, parts, target, self._content,
                on_installed=self._refresh_all, on_changed=self._refresh_all,
                button_text="一键下载全部")
            self._attach_downloader(card, batch, static_hint)
            card.add_action(batch.button())
        elif state == "partial":
            batch = _BatchDownloader(
                pack, parts, target, self._content,
                on_installed=self._refresh_all, on_changed=self._refresh_all,
                button_text="补齐剩余分件")
            self._attach_downloader(card, batch, static_hint)
            card.add_action(batch.button())
            if "core" in installed and not active:
                self._add_use_button(card, target, cid)
        if state == "full" and not active:
            self._add_use_button(card, target, cid)
        if state in ("partial", "full"):
            self._add_uninstall_button(card, cid, target, active)
        card.add_extra(self._parts_group(parts, installed, target, card, static_hint))
        return card

    def _attach_downloader(self, card: _PackCard, downloader, static_hint: str) -> None:
        downloader.progressed.connect(card.set_info)
        downloader.progress_value.connect(card.set_progress)
        downloader.done.connect(
            lambda text, ok, c=card, s=static_hint: _safe_card_done(c, s, text, ok),
            Qt.ConnectionType.QueuedConnection)

    def _parts_group(self, parts, installed: set[str], target: Path,
                     card: _PackCard, static_hint: str) -> CollapsibleGroup:
        group = CollapsibleGroup(
            f"分件明细（{len(parts)} 个）", self._content, expanded=False,
            description="每个分件单独下载，断点续传；装完重启后生效。")
        for part in parts:
            size = _fmt_part_bytes(getattr(part, "bytes", 0))
            if part.name in installed:
                group.body_layout.addWidget(_InfoRow(
                    group.body, f"{part.name}（{size}）", "已安装，重启后生效"))
                continue
            dl = _Downloader(part, target, self._content,
                             on_installed=self._refresh_all,
                             on_changed=self._refresh_all)
            dl.progress_value.connect(card.set_progress)
            dl.done.connect(
                lambda text, ok, c=card, s=static_hint: _safe_card_done(c, s, text, ok),
                Qt.ConnectionType.QueuedConnection)
            group.body_layout.addWidget(
                _InfoRow(group.body, part.name, size, control=dl.button()))
            group.body_layout.addWidget(dl.status())
        return group

    # ------------------------------------------------------------ 已安装卡片（两栏共用）
    def _installed_row_card(self, row, remote_pack=None) -> _PackCard:
        cid = str(row.get("id") or "")
        folder = str(row.get("folder") or "")
        target = Path(row.get("path") or characters_root() / cid / folder)
        name = str(row.get("name") or cid)
        canvas = row.get("canvas") or [0, 0]
        segments = folder.split("-") if folder else []
        version = segments[0] if segments else ""
        variant = ""
        if len(segments) >= 3 and segments[1] != "base":
            variant = f" · {segments[1]}"
        title = _pack_display_title(cid, name, _quality_for(canvas, folder),
                                    version, variant)
        active = bool(row.get("active"))
        badge = _BADGE_ACTIVE if active else _BADGE_INSTALLED
        disk = _known_disk_bytes(target, row)
        clips = int(row.get("clips") or 0)
        disk_prefix = f"{clips} 段动画"
        info = _installed_info_text(disk_prefix, disk)
        key = self._key(cid, folder)
        preview = self._preview_for(key, target, remote_pack)
        card = _PackCard(title, badge, info, preview=preview, parent=self._content,
                         disk_prefix=disk_prefix)
        self._register_card(key, card)
        is_aboutme = _aboutme_family(source=row.get("source") or "", folder=folder)
        if not is_aboutme and remote_pack is not None:
            is_aboutme = _aboutme_family(
                variant=getattr(remote_pack, "variant", ""))
        hint = _aboutme_action_hint(target, is_aboutme=is_aboutme)
        if hint:
            card.set_status(hint)
        self._installed_targets[key] = target
        if not active:
            self._add_use_button(card, target, cid)
        self._add_uninstall_button(card, cid, target, active)
        installed = _installed_part_names(target)
        part_names = _part_names_on_disk(target)
        group = CollapsibleGroup(
            f"分件明细（{len(part_names)} 个）", self._content, expanded=False,
            description="这套角色包已经装在本地。")
        for part_name in part_names:
            group.body_layout.addWidget(_InfoRow(
                group.body, part_name,
                "已安装，重启后生效" if part_name in installed else "素材文件缺失"))
        card.add_extra(group)
        return card

    def _add_use_button(self, card: _PackCard, target: Path, cid: str) -> None:
        button = QPushButton("使用这套", self._content)
        button.setAccessibleName(f"使用这套 {cid} 角色包")
        button.clicked.connect(
            lambda _checked=False, path=target, btn=button: _on_use_clicked(path, btn))
        card.add_action(button)

    def _add_uninstall_button(self, card: _PackCard, cid: str, target: Path,
                              active: bool) -> None:
        button = QPushButton("卸载清理", self._content)
        button.setObjectName("uninstallPackButton")
        button.setAccessibleName(f"卸载清理 {cid} 角色包")
        button.clicked.connect(
            lambda _checked=False, c=card, b=button, pcid=cid,
            t=Path(target), a=active: self._confirm_uninstall(c, b, pcid, t, a))
        card.add_action(button)

    # ------------------------------------------------------------ 第二栏：本地导入
    def _local_rows(self, installed: list[dict] | None = None) -> list:
        rows: list[QWidget] = []
        if installed is None:
            installed = self._installed_snapshot_for_page()
        online_keys: set[tuple[str, str]] = set()
        if self._entries is not None:
            online_keys = {(str(pack.id), pack.folder_name())
                           for pack in self._registry_packs}
        local = []
        for row in installed:
            key = (str(row["id"]), str(row["folder"]))
            if str(row.get("origin") or "") == "local":
                local.append(row)
            elif self._entries is not None and key not in online_keys:
                local.append(row)
        for row in local:
            rows.append(self._installed_row_card(row))
        if not local:
            rows.append(_InfoRow(
                self._content, "暂无本地导入的角色包",
                "手动导入的自定义角色素材包会显示在这里，与官方角色包分开管理。"))
        installer = _LocalInstaller(
            self._content, on_installed=self._refresh_all,
            on_changed=self._refresh_all,
            registry_packs=lambda: list(self._registry_packs))
        rows.append(_InfoRow(
            self._content, "从本地文件安装…",
            "选择角色包分件压缩包；自定义角色素材会显示在本栏，与官方角色包分开管理。",
            control=installer.button()))
        rows.append(installer.status())
        return rows

    # ------------------------------------------------------------ 卸载清理
    def _confirm_uninstall(self, card: _PackCard, button: QPushButton,
                           cid: str, target: Path, active: bool) -> None:
        from PySide6.QtWidgets import QMessageBox
        from . import character_pack as cp

        config_dir = _config_dir_for(self._dialog)
        summoned = cp.summoned_slots_for_character(config_dir, cid)
        disk_bytes = _known_disk_bytes(target)
        last_version = _is_last_version(target)
        summoned_now = bool(summoned and (active or last_version))
        if disk_bytes > 0:
            size_text = f"约 {_fmt_mb(disk_bytes)} "
            if summoned_now:
                text = (
                    "该角色已召唤，卸载将自动退出该角色。\n"
                    f"将释放{size_text}本地素材；"
                    "自定义的自言自语配置将会保留，重新下载或导入后自动恢复。"
                )
            else:
                text = (
                    f"将卸载并清理{size_text}本地素材；"
                    "自定义的自言自语配置将会保留。"
                )
        elif summoned_now:
            text = (
                "该角色已召唤，卸载将自动退出该角色。\n"
                "将卸载并清理本地素材；"
                "自定义的自言自语配置将会保留，重新下载或导入后自动恢复。"
            )
        else:
            text = (
                "将卸载并清理本地素材；"
                "自定义的自言自语配置将会保留。"
            )
        answer = QMessageBox.question(
            self._content, "卸载清理角色包", text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            button.setEnabled(False)
        except RuntimeError:
            return
        worker = _Uninstaller(target, config_dir, self._content)
        self._uninstall_jobs[id(worker)] = (card, button, cid)
        worker.done.connect(self._on_worker_done)
        self._workers.append(worker)
        worker.start()

    def _on_worker_done(self, ok: bool, message: str) -> None:
        worker = self.sender()
        job = self._uninstall_jobs.pop(id(worker), None) if worker is not None else None
        if job is None:
            return
        card, button, cid = job
        self._on_uninstall_done(card, button, cid, ok, message, worker)

    def _on_uninstall_done(self, card: _PackCard, button: QPushButton, cid: str,
                           ok: bool, message: str, worker) -> None:
        try:
            self._workers.remove(worker)
        except ValueError:
            pass
        if ok:
            self._rebuild_sections(rescan=True)
            return
        try:
            button.setEnabled(True)
            button.setAccessibleName(f"卸载清理 {cid} 角色包")
            card.set_status(f"卸载失败：{_friendly_error(message)}")
        except RuntimeError:
            pass


def _installed_part_names(target: Path) -> set[str]:
    """该版本目录里**真正装好**的分件名。

    不只看索引的 parts 列表（终审：删掉一段素材后索引还在，若仍显示"已安装"
    且不给下载按钮，用户就失去了重下修复的入口）——该分件声明的 clip 目录
    有一个不在盘上，就按未安装处理（页面会给下载按钮）。
    """
    try:
        doc = json.loads((target / "character.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    if not isinstance(doc, dict):
        return set()
    parts = doc.get("parts")
    if not isinstance(parts, list):
        return set()
    clip_parts: dict[str, list[str]] = {}
    clips = doc.get("clips")
    if isinstance(clips, list):
        for clip in clips:
            if not isinstance(clip, dict):
                continue
            part, rel = clip.get("part", "core"), clip.get("dir")
            if isinstance(rel, str):
                clip_parts.setdefault(str(part), []).append(rel)
    out: set[str] = set()
    for part in parts:
        part = str(part)
        dirs = clip_parts.get(part)
        if dirs is None:
            continue                      # 索引里没有这个分件的 clip，按未装
        if all((target / d).is_dir() for d in dirs):
            out.add(part)
    return out


class _InfoRow(QWidget):
    """一行普通信息（标题 + 说明 + 可选右侧控件）。

    **不用 SettingRow**：角色包列表/下载不是「持久化设置项」，套 SettingRow 会被
    「每个设置行必须归属某个域」的契约当成漏登记的设置项。
    """

    def __init__(self, parent, title: str, hint: str, *, control: QWidget | None = None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        head = QLabel(title, self)
        head.setObjectName("settingLabel")
        head.setWordWrap(True)
        layout.addWidget(head)
        self._hint_label: QLabel | None = None
        if hint:
            self._hint_label = QLabel(hint, self)
            self._hint_label.setObjectName("settingHint")
            self._hint_label.setWordWrap(True)
            layout.addWidget(self._hint_label)
        if control is not None:
            layout.addWidget(control)

    def set_hint(self, text: str) -> None:
        """改说明文字（包行下载进度用：不展开分件明细也看得到）。"""
        if self._hint_label is None:
            self._hint_label = QLabel(text, self)
            self._hint_label.setObjectName("settingHint")
            self._hint_label.setWordWrap(True)
            self.layout().insertWidget(1, self._hint_label)
        else:
            self._hint_label.setText(text)


def build_content(dialog=None) -> QWidget:
    """构造「角色与素材」页内容（由设置对话框调用）。"""
    content = QWidget()
    layout = QVBoxLayout(content)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(18)
    # 两栏（两个 SettingsSection）由 _PacksPage 直接挂到 layout；
    # 后台拉取官方清单并原位刷新，绝不在 GUI 线程联网。
    content._packs_page = _PacksPage(layout, content, dialog=dialog)
    layout.addStretch(1)
    content.setProperty("contentMaxWidth", 720)
    return content


def build_section(dialog=None) -> QWidget:
    """给「桌宠」域用的一整块内容（与 build_content 同一份数据，供页面装配复用）。"""
    return build_content(dialog)


class _LazyPacksContent(QWidget):
    """「角色与素材」懒加载占位：首次切到该标签/首次显示时才构造页面。"""

    def __init__(self, dialog, parent=None):
        super().__init__(parent)
        self._dialog = dialog
        self._built = False
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)

    def showEvent(self, event):  # noqa: N802 - Qt API
        super().showEvent(event)
        self.ensure_built()

    def ensure_built(self) -> None:
        if self._built:
            return
        self._built = True
        content = build_content(self._dialog)
        self._layout.addWidget(content)
        self._packs_page = content._packs_page


def add_lazy_packs_tab(dialog, tabs) -> QWidget:
    """向桌宠域标签容器挂「角色与素材」懒加载页（首次切到/显示才构造）。"""
    placeholder = _LazyPacksContent(dialog, tabs)
    tabs.addTab("character_packs", "角色与素材", placeholder)
    tabs.currentKeyChanged.connect(
        lambda key, p=placeholder: p.ensure_built()
        if key == "character_packs" else None)
    if getattr(dialog, "initial_page", "") == "character_packs":
        tabs.setCurrentKey("character_packs")
        placeholder.ensure_built()
    return placeholder
