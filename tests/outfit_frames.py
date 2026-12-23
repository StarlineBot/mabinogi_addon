"""착장 장 이름 비교 도움 — 기쁨(joy, 기획 12-23)은 착장판이 나중에 들어와서 그 옷에 아직 하나도 없으면 빼고 비교(있으면 전부 있어야 함)."""


def expected(base_names, outfit_dir) -> set:
    names = set(base_names)
    if any(outfit_dir.glob("joy_*.webp")):
        return names
    return {n for n in names if not n.startswith("joy_")}
