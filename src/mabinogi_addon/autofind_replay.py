"""저장된 ZIP만을 입력 데이터로 사용하는 자동찾기 재실행.

동일 앱 버전에서: python -m mabinogi_addon.autofind_replay diagnostic.zip
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile

import cv2
import numpy as np

from . import version


def detector_assets(feature: str) -> dict[str, np.ndarray]:
    if feature == 'halo_timer':
        from .detect.halo_timer import references
        images,labels,_ = references()
        return {f'digit_{int(label)}_{index}':image for index,(image,label) in enumerate(zip(images,labels))}
    if feature == "resources":
        from .detect.resource_pair import assets
        return assets()
    if feature == "dorcha":
        from .detect.dorcha_anchor import assets
        return assets()
    if feature == "tuarim":
        from .detect.tuarim_anchor import assets
        return assets()
    if feature == "skillbar":
        from .detect.autofind_anchors import assets
        from .detect.skillbar_anchor import _uhd_assets
        # 0.30.4: 4K 화살표 변형도 진단 ZIP에 함께(anchor_uhd·mask_uhd)
        return {**assets(feature), **{f"{key}_uhd": image for key, image in _uhd_assets().items()}}
    if feature == "buff":
        from .detect.status_panel import anchor_template, fallback_assets
        template = anchor_template()
        return {} if template is None else {"anchor": template, **{f"fallback_{k}":v for k,v in fallback_assets().items()}}
    if feature in ("boss", "debuff"):
        from .detect import boss_read
        return boss_read.assets()
    return {}


def _digit_templates(assets: dict) -> dict[str, list[np.ndarray]]:
    digits = {}
    for name, image in sorted(assets.items()):
        match = re.fullmatch(r"digit_([0-9])_[0-9]+", name)
        if match and isinstance(image, np.ndarray) and image.size:
            digits.setdefault(match[1], []).append(image)
    return digits


def missing_required_assets(feature: str, assets: dict) -> list[str]:
    """필수 입력은 실제 로드 목록과 독립적으로 정의한다."""
    if feature == 'halo_timer':
        digits = _digit_templates(assets)
        return [f'digit_{digit}' for digit in '0123456789' if digit not in digits]
    if feature == "resources":
        missing = {key:missing_required_assets(key,{n.removeprefix(key+'_'):v for n,v in assets.items() if n.startswith(key+'_')})
                   for key in ("dorcha","tuarim")}
        return [] if any(not values for values in missing.values()) else [f"{key}_{name}" for key,values in missing.items() for name in values]
    if feature == "buff":
        anchor = assets.get("anchor")
        return [] if isinstance(anchor, np.ndarray) and anchor.size else ["anchor"]
    if feature in ("tuarim", "skillbar", "dorcha"):
        missing = [name for name in ("anchor", "mask")
                   if not isinstance(assets.get(name), np.ndarray) or not assets[name].size]
        if feature == "dorcha":
            from .detect.dorcha_reader import references_from_assets
            if references_from_assets(assets) is None:
                missing.append("word_references")
        if feature == "tuarim" and any(key.startswith("circle_") for key in assets):
            missing.extend(f"circle_{key}" for key in ("anchor","mask")
                           if not isinstance(assets.get(f"circle_{key}"),np.ndarray) or not assets[f"circle_{key}"].size)
        return missing
    if feature in ("boss", "debuff"):
        digits = _digit_templates(assets)
        missing = [f"digit_{digit}" for digit in "0123456789" if digit not in digits]
        missing += [name for name in ("percent_normal", "auxiliary_name_erg")
                    if not isinstance(assets.get(name), np.ndarray) or not assets[name].size]
        return missing
    return []


def run_detector(feature: str, frame: np.ndarray, assets: dict, trace: dict):
    missing = missing_required_assets(feature, assets)
    if missing:
        trace.update(rejection="missing_required_templates", missing_assets=missing)
        return None
    if feature == 'halo_timer':
        from .detect.halo_timer import locate_timer
        digits = _digit_templates(assets)
        images,labels = zip(*((image,int(digit)) for digit,refs in digits.items() for image in refs))
        return locate_timer(frame,(np.stack(images),np.array(labels),None),trace)
    if feature == "resources":
        from .detect.resource_pair import locate_resources
        return locate_resources(frame,assets,trace)
    if feature == "buff":
        from .detect.status_panel import locate_status_region
        return locate_status_region(frame, assets["anchor"], diagnostics=trace,
            fallback_templates={k.removeprefix("fallback_"):v for k,v in assets.items() if k.startswith("fallback_")})
    if feature in ("boss", "debuff"):
        from .detect import bar_scale, boss_read
        found = boss_read.locate(frame, bar_scale.current(), trace)
        return None if found is None else found[0].box
    if feature == "stat_bars":
        from .detect.stat_bars import locate_stat_bars
        return locate_stat_bars(frame, diagnostics=trace)
    if feature == "tuarim":
        from .detect.tuarim_anchor import locate_tuarim
        return locate_tuarim(frame, assets, trace)
    if feature == "dorcha":
        from .detect.dorcha_anchor import locate_dorcha
        return locate_dorcha(frame, assets, trace)
    if feature == "skillbar":
        from .detect.skillbar_anchor import locate_skillbar
        return locate_skillbar(frame, assets, trace)
    raise ValueError(f"이 버전에 등록되지 않은 자동찾기 검출기: {feature}")


def replay(path: Path | str) -> dict:
    with ZipFile(path) as archive:
        info = archive.infolist()
        if len(info) > 500 or sum(i.file_size for i in info) > 256 * 1024 * 1024:
            raise ValueError("진단 ZIP 크기 상한 초과")
        if len({i.filename for i in info}) != len(info):
            raise ValueError("진단 ZIP에 중복 파일이 있습니다")
        metadata = json.loads(archive.read("metadata.json"))
        if metadata.get("schema") != 1:
            raise ValueError("지원하지 않는 진단 형식")
        images = {}
        for name, digest in metadata.get("files_sha256", {}).items():
            data = archive.read(name)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"PNG 무결성 검사 실패: {name}")
            image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
            if image is None:
                raise ValueError(f"PNG 읽기 실패: {name}")
            images[Path(name).stem] = image
        frame = images.pop("input", None)
        if frame is None:
            return {"run_id": metadata["run_id"], "replayed": False,
                    "failure_stage": metadata.get("failure_stage"),
                    "error": metadata.get("error") or metadata.get("input_error") or metadata.get("image_errors")}
        if metadata.get("failure_stage") == "detector_setup":
            return {"run_id": metadata["run_id"], "replayed": False,
                    "failure_stage": "detector_setup", "error": metadata.get("error"),
                    "missing_assets": metadata.get("missing_required_assets", [])}
        missing = [name for name in metadata.get("asset_names", []) if name not in images]
        if missing:
            return {"run_id": metadata["run_id"], "replayed": False,
                    "failure_stage": "diagnostic_assets", "error": f"검출 템플릿 PNG 누락: {missing}"}
        missing = missing_required_assets(metadata["feature"], images)
        if missing:
            return {"run_id": metadata["run_id"], "replayed": False,
                    "failure_stage": "detector_setup", "missing_assets": missing,
                    "error": f"필수 검출 템플릿 없음: {missing}"}
        trace = {}
        result = run_detector(metadata["feature"], frame, images, trace)
        result = None if result is None else list(result)
        return {"run_id": metadata["run_id"], "replayed": True, "result": result,
                "matches_recorded": result == metadata["result"], "trace": trace,
                "same_app_version": metadata["app_version"] == version.__version__}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="자동찾기 진단 ZIP 재실행")
    parser.add_argument("zip", type=Path)
    args = parser.parse_args()
    print(json.dumps(replay(args.zip), ensure_ascii=False, indent=2))
