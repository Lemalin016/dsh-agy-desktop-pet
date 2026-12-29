# -*- coding: utf-8 -*-
"""Wave C 设置对象目标模型 / 交接文件纯逻辑单测（零 Qt）。

覆盖：四类目标枚举、读取（默认模板 / 槽档案 / 按角色预设）、应用
（default / sync_all / slot / character，主槽+子槽，保留位置/朝向/身份，
绝不误改 slot-0），以及 ``overlay-settings-request.json`` 原子写/消费。
"""
from __future__ import annotations

import json
import time

from pet import catalog, pet_profiles, settings_targets as st
from pet.config import Config


def _new_config(tmp_path) -> Config:
    cfg = Config(base=tmp_path)
    cfg.dir.mkdir(parents=True, exist_ok=True)
    return cfg


def _profile(config_dir, sid, **values):
    result = pet_profiles.write_profile_settings(
        config_dir, sid, values, user_customized=False)
    assert result.status == "ok", result


def test_enumerate_settings_targets_order_labels_and_characters(tmp_path):
    cfg = _new_config(tmp_path)
    assert pet_profiles.save_active_set(
        cfg.dir, [1, "1-2", 0, "0-0"]).ok
    for sid, cid in ((0, "dsh1"), ("0-0", "dsh1"), (1, "other"), ("1-2", "other")):
        _profile(cfg.dir, sid, character=cid)

    targets = st.enumerate_settings_targets(
        cfg.dir, character_names={"dsh1": "大肥鱼", "other": "小咪"})

    assert [t.target_id for t in targets] == [
        "default", "sync_all", "slot:0", "slot:0-0", "slot:1", "slot:1-2",
        "character:dsh1", "character:other",
    ]
    default, sync_all = targets[0], targets[1]
    assert default.kind == st.TARGET_DEFAULT
    assert default.label == "全体角色默认（新召唤桌宠的默认配置）"
    assert sync_all.kind == st.TARGET_SYNC_ALL
    assert sync_all.label == "全体角色（默认 + 一键同步全部活跃桌宠）"

    slots = [t for t in targets if t.kind == st.TARGET_SLOT]
    assert [t.slot_id for t in slots] == [0, "0-0", 1, "1-2"]
    assert [t.label for t in slots] == [
        "大肥鱼（slot-0）", "大肥鱼（slot-0-0）",
        "小咪（slot-1）", "小咪（slot-1-2）",
    ]
    chars = [t for t in targets if t.kind == st.TARGET_CHARACTER]
    assert [t.character_id for t in chars] == ["dsh1", "other"]
    assert all(t.target_id == f"character:{t.character_id}" for t in chars)
    assert chars[0].label == "大肥鱼（按角色预设）"

    # active_slots 显式覆盖只影响具体槽目标；角色仍覆盖活跃与既有主槽档案
    narrowed = st.enumerate_settings_targets(
        cfg.dir, active_slots=["0-0"],
        character_names={"dsh1": "大肥鱼", "other": "小咪"})
    assert [t.target_id for t in narrowed
            if t.kind == st.TARGET_SLOT] == ["slot:0-0"]
    assert [t.character_id for t in narrowed
            if t.kind == st.TARGET_CHARACTER] == ["dsh1", "other"]


def test_read_targets_default_slot_character_and_no_slot0_fallback(tmp_path):
    cfg = _new_config(tmp_path)
    cfg.set("scale", 1.3)
    cfg.set("agent_source", "dsh")
    cfg.set("click_sound_volume", 0.5)
    cfg.set_click_talk_bindings("dsh1", {"idle": ["点击一"]})
    cfg.set("global_self_talk_by_character", {"dsh1": {"texts": ["角色台词"]}})
    assert cfg.save() is True

    _profile(cfg.dir, 0, character="dsh1", scale=0.8, agent_source="agy")
    _profile(cfg.dir, "0-0", character="dsh1", scale=2.0,
             playback_speed=1.5, agent_source="none")
    _profile(cfg.dir, 1, character="other", scale=1.2)

    default = st.SettingsTarget(st.TARGET_DEFAULT, "default", "", "")
    got_default = st.read_target_per_pet_values(
        cfg.dir, cfg, default,
        ["scale", "agent_source", "click_sound_volume", "drop_gravity"])
    assert got_default == {
        "scale": 1.3,
        "agent_source": "dsh",
        "click_sound_volume": 0.5,
        "drop_gravity": True,
    }

    slot = st.SettingsTarget(
        st.TARGET_SLOT, "slot:0-0", "", "", slot_id="0-0")
    got_slot = st.read_target_per_pet_values(
        cfg.dir, cfg, slot,
        ["scale", "agent_source", "playback_speed", "click_sound_volume"])
    assert got_slot["scale"] == 2.0
    assert got_slot["agent_source"] == "none"
    assert got_slot["playback_speed"] == 1.5
    assert got_slot["click_sound_volume"] == 0.7  # 同源默认，不是主配置当前值

    # 缺档位读默认，绝不偷读 slot-0（0.8）
    missing = st.SettingsTarget(
        st.TARGET_SLOT, "slot:0-1", "", "", slot_id="0-1")
    got_missing = st.read_target_per_pet_values(
        cfg.dir, cfg, missing, ["scale", "agent_source"])
    assert got_missing["scale"] == catalog.DEFAULT_SCALE
    assert got_missing["agent_source"] == "auto"

    char = st.SettingsTarget(
        st.TARGET_CHARACTER, "character:dsh1", "", "", character_id="dsh1")
    got_char = st.read_target_per_pet_values(
        cfg.dir, cfg, char,
        ["scale", "agent_source", "self_talk_texts", "click_talk_bindings"])
    assert got_char["scale"] == 0.8
    assert got_char["agent_source"] == "agy"
    assert got_char["self_talk_texts"] == ["角色台词"]
    assert got_char["click_talk_bindings"] == {"idle": ["点击一"]}

    # 只有 character_profiles 预设的角色也读得出来，其余回退默认
    cfg.set_click_talk_bindings("newchar", {"turn": ["转身"]})
    assert cfg.save() is True
    char2 = st.SettingsTarget(
        st.TARGET_CHARACTER, "character:newchar", "", "", character_id="newchar")
    got_char2 = st.read_target_per_pet_values(
        cfg.dir, cfg, char2, ["scale", "click_talk_bindings"])
    assert got_char2["scale"] == catalog.DEFAULT_SCALE
    assert got_char2["click_talk_bindings"] == {"turn": ["转身"]}


def test_apply_default_does_not_touch_existing_slot_profiles(tmp_path):
    cfg = _new_config(tmp_path)
    _profile(cfg.dir, 0, character="dsh1", scale=0.8, rx=0.1, ry=0.2)
    _profile(cfg.dir, "0-0", character="dsh1", scale=0.9)

    default = st.SettingsTarget(st.TARGET_DEFAULT, "default", "", "")
    affected = st.apply_target_per_pet_values(
        cfg.dir, cfg, default,
        {"scale": 1.25, "agent_source": "none", "drop_gravity": False})
    assert affected == []
    assert cfg.get("scale") == 1.25
    assert cfg.get("agent_source") == "none"
    assert cfg.get("drop_gravity") is False
    assert pet_profiles.read_slot_profile(cfg.dir, 0).value("scale") == 0.8
    assert pet_profiles.read_slot_profile(cfg.dir, "0-0").value("scale") == 0.9


def test_apply_sync_all_preserves_position_facing_identity(tmp_path):
    cfg = _new_config(tmp_path)
    assert pet_profiles.save_active_set(cfg.dir, [1, 0, "0-0"]).ok
    for sid, cid in ((0, "dsh1"), ("0-0", "dsh1"), (1, "other")):
        _profile(cfg.dir, sid, character=cid, scale=1.0,
                 rx=0.11, ry=0.22, facing="right", user_customized=False)

    target = st.SettingsTarget(st.TARGET_SYNC_ALL, "sync_all", "", "")
    affected = st.apply_target_per_pet_values(
        cfg.dir, cfg, target,
        {"scale": 1.4, "playback_speed": 1.2, "agent_source": "agy",
         "collision_enabled": False, "drop_gravity": True},
        active_slots=[1, 0, "0-0"])
    assert affected == [0, "0-0", 1]
    assert cfg.get("scale") == 1.4
    assert cfg.get("agent_source") == "agy"

    for sid, cid in ((0, "dsh1"), ("0-0", "dsh1"), (1, "other")):
        profile = pet_profiles.read_slot_profile(cfg.dir, sid)
        assert profile.status == "ok"
        data = profile.data
        assert data["scale"] == 1.4
        assert data["playback_speed"] == 1.2
        assert data["agent_source"] == "agy"
        assert data["collision_enabled"] is False
        assert profile.value("collision_sound_enabled") is True  # 未传键保持同源默认
        assert data["rx"] == 0.11 and data["ry"] == 0.22
        assert data["facing"] == "right"
        assert data["character"] == cid
        assert data["user_customized"] is True


def test_apply_slot_only_targets_selected_slot_without_touching_slot0(tmp_path):
    cfg = _new_config(tmp_path)
    _profile(cfg.dir, 0, character="dsh1", scale=1.0)
    _profile(cfg.dir, "0-0", character="dsh1", scale=1.1)

    target = st.SettingsTarget(
        st.TARGET_SLOT, "slot:0-0", "", "", slot_id="0-0")
    affected = st.apply_target_per_pet_values(
        cfg.dir, cfg, target,
        {"scale": 1.9, "playback_speed": 0.8, "agent_source": "dsh"})
    assert affected == ["0-0"]
    changed = pet_profiles.read_slot_profile(cfg.dir, "0-0")
    assert changed.data["scale"] == 1.9
    assert changed.data["playback_speed"] == 0.8
    assert changed.data["agent_source"] == "dsh"
    assert changed.data["user_customized"] is True
    untouched = pet_profiles.read_slot_profile(cfg.dir, 0)
    assert untouched.data["scale"] == 1.0
    assert untouched.data.get("agent_source") is None


def test_apply_character_updates_tables_and_syncs_only_that_character(tmp_path):
    cfg = _new_config(tmp_path)
    assert pet_profiles.save_active_set(
        cfg.dir, [0, "0-0", 1, "1-0"]).ok
    for sid, cid in ((0, "dsh1"), ("0-0", "dsh1"),
                     (1, "other"), ("1-0", "other")):
        _profile(cfg.dir, sid, character=cid, scale=1.0,
                 rx=0.3, ry=0.4, facing="left")

    target = st.SettingsTarget(
        st.TARGET_CHARACTER, "character:other", "", "", character_id="other")
    affected = st.apply_target_per_pet_values(
        cfg.dir, cfg, target,
        {"scale": 1.7, "playback_speed": 1.3, "agent_source": "dsh",
         "self_talk_texts": ["喵台词"], "self_talk_image_dir": "",
         "click_talk_bindings": {"idle": ["点击喵"]}})
    assert affected == [1, "1-0"]

    # 主配置按角色表更新
    assert cfg.click_talk_bindings("other") == {"idle": ["点击喵"]}
    assert cfg.get("global_self_talk_by_character")["other"]["texts"] == ["喵台词"]
    assert cfg.get("character_profiles")["other"]["pet_preset"]["scale"] == 1.7

    # 该角色活跃槽同步、保留位置/朝向/身份；另一角色不受影响
    for sid in (1, "1-0"):
        data = pet_profiles.read_slot_profile(cfg.dir, sid).data
        assert data["scale"] == 1.7
        assert data["playback_speed"] == 1.3
        assert data["agent_source"] == "dsh"
        assert data["rx"] == 0.3 and data["ry"] == 0.4
        assert data["facing"] == "left"
        assert data["character"] == "other"
        assert data["user_customized"] is True
    for sid in (0, "0-0"):
        data = pet_profiles.read_slot_profile(cfg.dir, sid).data
        assert data["scale"] == 1.0
        assert data["character"] == "dsh1"

    # 读回按角色目标：预设 + 角色自言自语/点击台词合并生效
    read_back = st.read_target_per_pet_values(
        cfg.dir, cfg, target,
        ["scale", "agent_source", "self_talk_texts", "click_talk_bindings"])
    assert read_back["scale"] == 1.7
    assert read_back["agent_source"] == "dsh"
    assert read_back["self_talk_texts"] == ["喵台词"]
    assert read_back["click_talk_bindings"] == {"idle": ["点击喵"]}

    slot_read = st.read_target_per_pet_values(
        cfg.dir, cfg,
        st.SettingsTarget(st.TARGET_SLOT, "slot:1-0", "", "", slot_id="1-0"),
        ["scale", "agent_source", "self_talk_texts"])
    assert slot_read["scale"] == 1.7
    assert slot_read["agent_source"] == "dsh"
    assert slot_read["self_talk_texts"] == ["喵台词"]


def test_settings_handoff_atomic_write_and_consume_once(tmp_path):
    path = st.write_settings_handoff(
        tmp_path, scope="tray", initial_page="互动")
    assert path == tmp_path / st.SETTINGS_HANDOFF_FILENAME
    assert path.is_file()
    assert list(tmp_path.glob("*.tmp")) == []
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["scope"] == "tray"
    assert raw["initial_page"] == "互动"
    assert math_isfinite(raw["requested_at"])

    request = st.consume_settings_handoff(tmp_path)
    assert request is not None
    assert request["scope"] == "tray"
    assert request["initial_page"] == "互动"
    assert not path.exists()
    assert st.consume_settings_handoff(tmp_path) is None


def test_settings_handoff_corrupt_is_ignored_and_cleaned(tmp_path):
    path = tmp_path / st.SETTINGS_HANDOFF_FILENAME
    path.write_text("{ broken", encoding="utf-8")
    assert st.consume_settings_handoff(tmp_path) is None
    assert not path.exists()

    path.write_text("[1, 2, 3]", encoding="utf-8")
    assert st.consume_settings_handoff(tmp_path) is None
    assert not path.exists()


def test_settings_handoff_stale_request_is_dropped(tmp_path):
    path = tmp_path / st.SETTINGS_HANDOFF_FILENAME
    path.write_text(json.dumps({
        "version": 1, "scope": "tray", "initial_page": "",
        "requested_at": time.time() - st.HANDOFF_MAX_AGE_S - 5.0,
    }), encoding="utf-8")
    assert st.consume_settings_handoff(tmp_path) is None
    assert not path.exists()


def test_settings_handoff_scope_pet_and_empty_initial_page(tmp_path):
    st.write_settings_handoff(tmp_path, scope="pet", initial_page="")
    request = st.consume_settings_handoff(tmp_path)
    assert request is not None
    assert request["scope"] == "pet"
    assert request["initial_page"] == ""
    # 未知 scope 归一为 tray
    st.write_settings_handoff(tmp_path, scope="weird", initial_page=" 外观 ")
    request2 = st.consume_settings_handoff(tmp_path)
    assert request2["scope"] == "tray"
    assert request2["initial_page"] == "外观"


def math_isfinite(value) -> bool:
    import math

    return isinstance(value, (int, float)) and math.isfinite(value)
