# -*- coding: utf-8 -*-
"""角色包扩展契约（SPEC §2/§3.1）：catalog 四个零 Qt 元数据读取入口。"""

from __future__ import annotations

import json
import math

import pytest

from pet import catalog


def _char_dir(tmp_path, cid: str = "glm"):
    root = tmp_path / cid
    root.mkdir(parents=True, exist_ok=True)
    return root


def _write_manifest(root, data):
    (root / "manifest.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8"
    )


def _write_phrases(root, data, name: str = "interaction_phrases.json"):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------- default_agent_source
@pytest.mark.parametrize("raw", ["dsh", "agy", "claude", "any", "none"])
def test_default_agent_source_accepts_all_legal_values(tmp_path, raw):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"default_agent_source": raw})
    assert catalog.character_default_agent_source("glm", root) == raw


def test_default_agent_source_normalizes_case_and_whitespace(tmp_path):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"default_agent_source": "  AGY  "})
    assert catalog.character_default_agent_source("glm", root) == "agy"
    assert catalog.character_default_agent_source("glm", str(root)) == "agy"


@pytest.mark.parametrize(
    "raw",
    ["auto", "gemini", "", "   ", None, 123, True, ["dsh"], {"v": "agy"}, "dsh2"],
)
def test_default_agent_source_invalid_or_missing_returns_none(tmp_path, raw):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"default_agent_source": raw})
    assert catalog.character_default_agent_source("glm", root) is None


def test_default_agent_source_missing_manifest_returns_none(tmp_path):
    root = tmp_path / "no_such_pack"
    assert catalog.character_default_agent_source("glm", root) is None


# ---------------------------------------------------------------- stack_box
def test_stack_box_reads_four_integer_box(tmp_path):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"stack_box": [160, 190, 480, 330]})
    assert catalog.character_stack_box("glm", root) == (160, 190, 480, 330)


def test_stack_box_rounds_floats_like_body_box(tmp_path):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"stack_box": [160.4, 190.6, 480.2, 330.4]})
    assert catalog.character_stack_box("glm", root) == (160, 191, 480, 330)


@pytest.mark.parametrize(
    "box",
    [
        None,
        [],
        [1, 2, 3],
        [1, 2, 3, 4, 5],
        "160,190,480,330",
        {"x1": 1},
        [160, 190, "x", 330],
        [160, 190, None, 330],
        [160, 190, True, 330],
        [480, 190, 160, 330],
        [160, 330, 480, 190],
        [-1, 190, 480, 330],
        [160, 190, 641, 330],
        [160, 190, 480, 361],
        [160, 190, 160, 330],
        [160, 190, 480, 190],
        [float("nan"), 190, 480, 330],
        [160, float("inf"), 480, 330],
    ],
)
def test_stack_box_invalid_or_missing_returns_none(tmp_path, box):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"stack_box": box})
    assert catalog.character_stack_box("glm", root) is None


def test_stack_box_missing_field_or_manifest_returns_none(tmp_path):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"name": "无框"})
    assert catalog.character_stack_box("glm", root) is None
    assert catalog.character_stack_box("glm", tmp_path / "absent") is None


def test_stack_box_hd_pack_scales_to_logical_canvas(tmp_path):
    root = _char_dir(tmp_path)
    (root / "character.json").write_text(
        json.dumps({
            "schema": 1, "id": "glm", "name": "GLM", "canvas": [1280, 720],
            "fps": 24.0, "pipeline": "unblend-white-v6",
            "format": "lossless-frame-v1", "parts": ["core"],
            "clips": [{"name": "待机", "category": "idle", "dir": "anim/idle/待机",
                       "frames": 1, "key_every": 12, "part": "core",
                       "content_sha": "a" * 64, "bytes": 1}],
        }),
        encoding="utf-8",
    )
    _write_manifest(root, {"stack_box": [320, 380, 960, 660]})
    assert catalog.character_stack_box("glm", root) == (160, 190, 480, 330)


# ---------------------------------------------------------------- stack_mass
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (1.0, 1.0),
        (2, 2.0),
        (0.2, 0.2),
        (5.0, 5.0),
        (0.0, 0.2),
        (-3, 0.2),
        (0.19, 0.2),
        (99.0, 5.0),
        (5.01, 5.0),
    ],
)
def test_stack_mass_valid_values_are_clamped(tmp_path, raw, expected):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"stack_mass": raw})
    value = catalog.character_stack_mass("glm", root)
    assert value == expected
    assert isinstance(value, float)


@pytest.mark.parametrize(
    "raw",
    [None, "2.5", True, False, [1.5], {"v": 1}, float("nan"), float("inf"),
     float("-inf")],
)
def test_stack_mass_invalid_returns_default(tmp_path, raw):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"stack_mass": raw})
    value = catalog.character_stack_mass("glm", root)
    assert value == 1.0
    assert isinstance(value, float)


def test_stack_mass_missing_field_or_manifest_returns_default(tmp_path):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"name": "无质量"})
    assert catalog.character_stack_mass("glm", root) == 1.0
    assert catalog.character_stack_mass("glm", tmp_path / "absent") == 1.0


# ---------------------------------------------------------------- interaction_phrases
def test_interaction_phrases_embedded_dict_takes_priority(tmp_path):
    root = _char_dir(tmp_path)
    _write_phrases(root, {"collision": {"cuddle": ["文件里的不该被用"]}})
    embedded = {
        "schema": 1,
        "collision": {
            "cuddle": ["内嵌贴贴"],
            "pairs": {"gpt": {"bicker": [["本角色台词", "对方台词"]]}},
        },
        "stack": {"landed": ["稳稳落地"]},
    }
    _write_manifest(root, {
        "interaction_phrases": embedded,
        "interaction_phrases_file": "interaction_phrases.json",
    })
    cleaned = catalog.character_interaction_phrases("glm", root)
    assert cleaned is not None
    assert cleaned["collision"]["cuddle"] == ["内嵌贴贴"]
    assert cleaned["collision"]["pairs"]["gpt"]["bicker"] == [["本角色台词", "对方台词"]]
    assert cleaned["stack"]["landed"] == ["稳稳落地"]


def test_interaction_phrases_default_file_next_to_manifest(tmp_path):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"name": "GLM 狐耳娘", "stack_mass": 1.0})
    _write_phrases(root, {
        "schema": 1,
        "collision": {"cuddle": ["贴贴一", "贴贴二"]},
        "stack": {"base_hit": ["压下来干嘛啦"]},
    })
    cleaned = catalog.character_interaction_phrases("glm", root)
    assert cleaned == {
        "schema": 1,
        "collision": {"cuddle": ["贴贴一", "贴贴二"]},
        "stack": {"base_hit": ["压下来干嘛啦"]},
    }


def test_interaction_phrases_custom_file_inside_root_and_videos_asset_dir(tmp_path):
    root = _char_dir(tmp_path)
    videos = root / "videos"
    videos.mkdir()
    _write_manifest(root, {"interaction_phrases_file": "phrases/custom.json"})
    _write_phrases(root, {"collision": {"bicker": ["自定义文件名"]}},
                   name="phrases/custom.json")
    assert catalog.character_interaction_phrases("glm", root)["collision"]["bicker"] == [
        "自定义文件名"
    ]
    assert catalog.character_interaction_phrases("glm", videos)["collision"]["bicker"] == [
        "自定义文件名"
    ]


def test_interaction_phrases_non_dict_embedded_falls_back_to_file(tmp_path):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"interaction_phrases": ["不是字典"]})
    _write_phrases(root, {"collision": {"cuddle": ["走文件"]}})
    cleaned = catalog.character_interaction_phrases("glm", root)
    assert cleaned is not None
    assert cleaned["collision"]["cuddle"] == ["走文件"]


def test_interaction_phrases_missing_or_corrupt_returns_none(tmp_path):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"name": "无台词"})
    assert catalog.character_interaction_phrases("glm", root) is None

    (root / "interaction_phrases.json").write_text("{坏 json", encoding="utf-8")
    assert catalog.character_interaction_phrases("glm", root) is None

    (root / "interaction_phrases.json").write_text('["数组不是对象"]', encoding="utf-8")
    assert catalog.character_interaction_phrases("glm", root) is None

    assert catalog.character_interaction_phrases("glm", tmp_path / "absent") is None


def test_interaction_phrases_rejects_traversal_and_absolute_paths(tmp_path):
    secret = tmp_path / "secret.json"
    secret.write_text(
        json.dumps({"collision": {"cuddle": ["不应该被读到"]}}, ensure_ascii=False),
        encoding="utf-8",
    )
    root = _char_dir(tmp_path)
    for bad in (
        "../secret.json",
        "..\\secret.json",
        "sub/../../secret.json",
        str(secret),
        "/etc/passwd",
        str(secret.resolve()),
    ):
        _write_manifest(root, {"interaction_phrases_file": bad})
        assert catalog.character_interaction_phrases("glm", root) is None, bad


def test_interaction_phrases_invalid_filename_type_returns_none(tmp_path):
    root = _char_dir(tmp_path)
    for bad in (None, 123, ["interaction_phrases.json"], {"f": "x"}, "", "   "):
        _write_manifest(root, {"interaction_phrases_file": bad})
        assert catalog.character_interaction_phrases("glm", root) is None, bad


def test_interaction_phrases_light_cleaning_caps_pool_and_text(tmp_path):
    root = _char_dir(tmp_path)
    long_text = "长" * (catalog.INTERACTION_PHRASES_MAX_TEXT_LEN + 50)
    dirty_pool = [long_text] + ["有效台词"] * (catalog.INTERACTION_PHRASES_MAX_POOL + 10)
    dirty_pool[1:1] = ["", "   ", 123, None, {"x": 1}]
    _write_manifest(root, {
        "interaction_phrases": {
            "schema": 1,
            "collision": {
                "cuddle": dirty_pool,
                "bicker": "not-a-list",
                "pairs": {
                    "gpt": {
                        "bicker": [
                            ["好台词", "对方台词"],
                            ["缺一条"],
                            ["", "空本角色"],
                            ["本角色", 123],
                            "不是成对",
                            [long_text, long_text],
                        ],
                        "cuddle": [],
                    },
                    "": {"bicker": [["空键", "跳过"]]},
                },
            },
            "stack": {"landed": dirty_pool, "wobble": [123, "", None]},
            "junk": {"ignored": True},
        }
    })
    cleaned = catalog.character_interaction_phrases("glm", root)
    assert cleaned is not None
    cuddle = cleaned["collision"]["cuddle"]
    assert len(cuddle) == catalog.INTERACTION_PHRASES_MAX_POOL
    assert all(isinstance(item, str) and item.strip() for item in cuddle)
    assert all(len(item) <= catalog.INTERACTION_PHRASES_MAX_TEXT_LEN for item in cuddle)
    assert "bicker" not in cleaned["collision"]
    pairs = cleaned["collision"]["pairs"]["gpt"]["bicker"]
    assert pairs[0] == ["好台词", "对方台词"]
    assert all(isinstance(pair, list) and len(pair) == 2 for pair in pairs)
    assert all(len(text) <= catalog.INTERACTION_PHRASES_MAX_TEXT_LEN
               for pair in pairs for text in pair)
    assert "" not in cleaned["collision"]["pairs"]
    assert "cuddle" not in cleaned["collision"]["pairs"]["gpt"]
    assert "wobble" not in cleaned["stack"]
    assert len(cleaned["stack"]["landed"]) == catalog.INTERACTION_PHRASES_MAX_POOL
    assert "junk" not in cleaned


def test_interaction_phrases_empty_dict_is_returned_not_none(tmp_path):
    root = _char_dir(tmp_path)
    _write_manifest(root, {"interaction_phrases": {}})
    assert catalog.character_interaction_phrases("glm", root) == {}


def test_meta_readers_never_touch_animation_pool_baseline(tmp_path):
    _write_manifest(_char_dir(tmp_path), {
        "default_agent_source": "agy",
        "stack_box": [1, 1, 100, 100],
        "stack_mass": 2.0,
        "interaction_phrases": {"stack": {"landed": ["ok"]}},
    })
    assert len(catalog.ANIM_FILES) == 51
    assert len(catalog.ACTS) == 42
    assert math.isfinite(catalog.character_stack_mass("glm", tmp_path / "glm"))
