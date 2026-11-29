"""문의 '자동 찾기' 카드 기록 첨부(QA 11-29 문의 d2e7f264): 최신부터, 상한에 걸리면 더 오래된 기록으로 채우지 않는다."""

from types import SimpleNamespace

from mabinogi_addon import inquiry_session as inq


class FakeStore:
    """refresh()는 진짜 DiagnosticStore처럼 run_id 내림차순(최신 먼저) — 디스크 기록도 다시 읽는다."""

    def __init__(self, sizes):
        self.refreshed = 0
        self.records = [SimpleNamespace(id=f"202611{d:02d}T000000Z_x", size=size,
                                        metadata={"started_at": f"2026-11-{d:02d}T00:00:00+00:00", "feature": "buff"})
                        for d, size in sizes]

    def refresh(self):
        self.refreshed += 1
        return sorted(self.records, key=lambda r: r.id, reverse=True)

    def export(self, record, target):
        target.write_bytes(b"x" * record.size)
        return target


def _session(tmp_path):
    return inq.Session(card=None, root=tmp_path)


def test_newest_record_is_first_and_disk_records_are_read(tmp_path):
    store = FakeStore([(3, 10), (28, 10), (20, 10), (1, 10)])
    s = _session(tmp_path)
    inq.attach_autofind(s, store)
    assert store.refreshed == 1   # 설정 탭을 안 열어도 디스크 기록을 읽는다
    assert [(a.name, a.label) for a in s.attachments] == [
        ("autofind_1.zip", "자동 찾기 기록 1(2026-11-28 buff)"),
        ("autofind_2.zip", "자동 찾기 기록 2(2026-11-20 buff)"),
        ("autofind_3.zip", "자동 찾기 기록 3(2026-11-03 buff)"),
    ]


def test_size_cap_drops_older_records_not_newer(tmp_path, monkeypatch):
    monkeypatch.setattr(inq, "LIMIT_BYTES", 100)
    # 최신(28일) 60바이트, 그다음(20일) 60바이트 — 둘째부터 상한. 더 오래된 작은 기록(3일, 10바이트)이 대신 들어가면 안 된다.
    store = FakeStore([(3, 10), (28, 60), (20, 60)])
    s = _session(tmp_path)
    inq.attach_autofind(s, store)
    assert [a.name for a in s.attachments] == ["autofind_1.zip"]
    assert "2026-11-28" in s.attachments[0].label
    assert not (s.folder / "autofind_2.zip").exists()
    assert any("더 오래된 기록이라 같이 뺌" in n for n in s.notes)


def test_no_records_note(tmp_path):
    s = _session(tmp_path)
    inq.attach_autofind(s, FakeStore([]))
    assert s.attachments == [] and "자동 찾기 기록이 없어요" in s.notes
