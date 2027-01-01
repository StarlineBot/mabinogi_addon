"""보스 탭에 보스바 판독 결과를 직접 넣는 도구 — 화면 없이 그 뒤(패턴 알림·존재 신호·스레드)를 볼 때."""
import numpy as np

from mabinogi_addon.detect import boss_read


class FakeReader(boss_read.BossReader):
    def __init__(self, look):
        super().__init__()
        self.answer = look

    def wants_whole(self):
        return False

    def read(self, frame, area, scale, now, whole=False):
        seen = self.answer()
        if seen is None:
            return boss_read.Reading()
        boss, value = seen
        return boss_read.Reading(boss_read.Bar(area[0], area[1], area[2], 37, value, "00", boss))


def show_bar(tab, boss=None, value=None):
    """tab이 이제부터 읽을 것. value None = 바가 안 보임, 함수를 주면 틱마다 부른다((보스, 값) 또는 None)."""
    tab._reader = FakeReader(boss if callable(boss) else lambda: None if value is None else (boss, value))


def grab_from(image):
    """`_grab_rect` 대신 — 그림 밖은 검게 채워 요청한 크기 그대로(실제 캡처와 같게)."""
    def grab(x, y, w, h):
        img = image() if callable(image) else image
        out = np.zeros((h, w, 3), np.uint8)
        x0, y0, x1, y1 = max(0, x), max(0, y), min(img.shape[1], x + w), min(img.shape[0], y + h)
        if x1 > x0 and y1 > y0:
            out[y0 - y:y1 - y, x0 - x:x1 - x] = img[y0:y1, x0:x1]
        return out
    return grab
