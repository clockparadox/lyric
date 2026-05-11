import os
import sys
import json
import asyncio
import pytest
from pathlib import Path
from unittest.mock import patch, AsyncMock, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src", "back"))

os.environ.setdefault("MEM_RETENTION_TIME", "3")
os.environ.setdefault("USERNAME", "testuser")
os.environ.setdefault("ASSISTANT_NAME", "lyric")
os.environ.setdefault("DECIDER_MODEL_NAME", "test-model")

sys.argv = ["test", "testuser"]

mock_funasr = MagicMock()
sys.modules["funasr"] = mock_funasr
sys.modules["funasr.auto.auto_model"] = MagicMock()
mock_markitdown = MagicMock()
sys.modules["markitdown"] = mock_markitdown
sys.modules["markitdown._markitdown"] = MagicMock()


@pytest.fixture(autouse=True)
def reset_globals():
    from global_var import global_var
    global_var.recent_conver = []
    global_var.conver_history_plus = []
    global_var.today_conver_history_plus = []
    global_var.searchmem = None
    global_var.mcp_client = None

    import init
    init._persistence_task = None
    yield


def make_date_str(days_ago: int = 0):
    from datetime import datetime, timedelta, timezone
    dt = datetime.now(timezone(timedelta(hours=3))) - timedelta(days=days_ago)
    return str(dt.date())


def _setup_memory_files(tmp: Path, days: int) -> None:
    mem_dir = tmp / "memory_plus"
    mem_dir.mkdir(parents=True, exist_ok=True)
    for d in range(days):
        f = mem_dir / f"{make_date_str(d)}.json"
        f.write_text(json.dumps([{"role": "user", "content": f"test day {d}"}]))


def _write_lastupdate_file(tmp: Path, date_str: str) -> None:
    f = tmp / ".lastupdate"
    f.write_text(date_str)


async def _call_try_persist(lastupdate: str = "", tmp: Path | None = None,
                            mock_memorize=None, allow_write: bool = False):
    memory_base = str(tmp) if tmp else "/nonexistent"

    with patch("init._get_today_str", return_value=make_date_str(0)):
        with patch("init._read_lastupdate", AsyncMock(return_value=lastupdate)):
            with patch("init._get_lastupdate_path",
                       return_value=Path(memory_base) / ".lastupdate"):
                with patch("init._get_memory_plus_dir",
                           return_value=Path(memory_base) / "memory_plus"):
                    if not allow_write:
                        with patch("init._write_lastupdate", AsyncMock()):
                            if mock_memorize:
                                with patch("init.Memorize", mock_memorize):
                                    import init
                                    return await init.try_persist_memory()
                            else:
                                import init
                                return await init.try_persist_memory()
                    else:
                        if mock_memorize:
                            with patch("init.Memorize", mock_memorize):
                                import init
                                return await init.try_persist_memory()
                        else:
                            import init
                            return await init.try_persist_memory()


class TestCountAccumulatedDays:
    def test_no_lastupdate_counts_all(self):
        from global_var import global_var
        global_var.recent_conver = [
            make_date_str(1), make_date_str(2), make_date_str(3),
            make_date_str(4), make_date_str(5),
        ]
        import init
        assert init._count_accumulated_days("") == 5

    def test_counts_days_ge_lastupdate(self):
        from global_var import global_var
        today = make_date_str(0)
        global_var.recent_conver = [
            make_date_str(1), make_date_str(2), make_date_str(3),
            make_date_str(5), make_date_str(8),
        ]
        import init
        assert init._count_accumulated_days(make_date_str(2)) == 2
        assert init._count_accumulated_days(make_date_str(3)) == 3
        assert init._count_accumulated_days(make_date_str(8)) == 5

    def test_lastupdate_newer_than_all(self):
        from global_var import global_var
        global_var.recent_conver = [
            make_date_str(5), make_date_str(6), make_date_str(7),
        ]
        import init
        assert init._count_accumulated_days(make_date_str(0)) == 0

    def test_empty_recent_conver(self):
        from global_var import global_var
        global_var.recent_conver = []
        import init
        assert init._count_accumulated_days("") == 0
        assert init._count_accumulated_days(make_date_str(3)) == 0


class TestTryPersistMemory:
    def test_returns_false_when_not_enough_days(self):
        from global_var import global_var
        global_var.recent_conver = [make_date_str(0)]
        result = asyncio.run(_call_try_persist())
        assert result is False

    def test_returns_false_when_today_in_first_entry(self):
        from global_var import global_var
        today = make_date_str(0)
        global_var.recent_conver = [today, make_date_str(1), make_date_str(2)]
        result = asyncio.run(_call_try_persist())
        assert result is False

    def test_returns_false_when_lastupdate_equals_today(self, tmp_path):
        from global_var import global_var
        today = make_date_str(0)
        global_var.recent_conver = [make_date_str(1), today, make_date_str(2)]
        _setup_memory_files(tmp_path, days=4)
        _write_lastupdate_file(tmp_path, today)
        result = asyncio.run(_call_try_persist(lastupdate=today, tmp=tmp_path))
        assert result is False

    def test_returns_false_when_lastupdate_too_recent(self, tmp_path):
        from global_var import global_var
        global_var.recent_conver = [
            make_date_str(1), make_date_str(2),
            make_date_str(3), make_date_str(4), make_date_str(5),
        ]
        _setup_memory_files(tmp_path, days=6)
        lastupdate = make_date_str(2)
        _write_lastupdate_file(tmp_path, lastupdate)
        result = asyncio.run(_call_try_persist(lastupdate=lastupdate, tmp=tmp_path))
        assert result is False

    def test_persists_when_conditions_met_with_lastupdate(self, tmp_path):
        from global_var import global_var
        global_var.recent_conver = [
            make_date_str(1), make_date_str(2),
            make_date_str(3), make_date_str(4), make_date_str(5),
        ]
        _setup_memory_files(tmp_path, days=6)
        lastupdate = make_date_str(5)
        _write_lastupdate_file(tmp_path, lastupdate)

        with patch("init.Memorize") as mock_mem_cls:
            mock_mem = MagicMock()
            mock_mem.create_from_str = AsyncMock(return_value={"status": "success"})
            mock_mem_cls.return_value = mock_mem

            result = asyncio.run(_call_try_persist(
                lastupdate=lastupdate, tmp=tmp_path, mock_memorize=mock_mem_cls
            ))
            assert result is True
            mock_mem.create_from_str.assert_called_once()

    def test_first_time_persists_all_days(self, tmp_path):
        from global_var import global_var
        global_var.recent_conver = [
            make_date_str(1), make_date_str(2),
            make_date_str(3), make_date_str(4), make_date_str(5),
        ]
        _setup_memory_files(tmp_path, days=6)

        with patch("init.Memorize") as mock_mem_cls:
            mock_mem = MagicMock()
            mock_mem.create_from_str = AsyncMock(return_value={"status": "success"})
            mock_mem_cls.return_value = mock_mem

            result = asyncio.run(_call_try_persist(
                lastupdate="", tmp=tmp_path, mock_memorize=mock_mem_cls
            ))
            assert result is True

    def test_updates_lastupdate_file_on_success(self, tmp_path):
        from global_var import global_var
        today = make_date_str(0)
        global_var.recent_conver = [
            make_date_str(1), make_date_str(2),
            make_date_str(3), make_date_str(4), make_date_str(5),
        ]
        _setup_memory_files(tmp_path, days=6)
        lastupdate = make_date_str(5)
        _write_lastupdate_file(tmp_path, lastupdate)

        with patch("init.Memorize") as mock_mem_cls:
            mock_mem = MagicMock()
            mock_mem.create_from_str = AsyncMock(return_value={"status": "success"})
            mock_mem_cls.return_value = mock_mem

            asyncio.run(_call_try_persist(
                lastupdate=lastupdate, tmp=tmp_path,
                mock_memorize=mock_mem_cls, allow_write=True,
            ))

        lastupdate_path = tmp_path / ".lastupdate"
        assert lastupdate_path.exists()
        assert lastupdate_path.read_text().strip() == today

    def test_handles_persist_failure_gracefully(self, tmp_path):
        from global_var import global_var
        global_var.recent_conver = [
            make_date_str(1), make_date_str(2),
            make_date_str(3), make_date_str(4), make_date_str(5),
        ]
        _setup_memory_files(tmp_path, days=6)

        with patch("init.Memorize") as mock_mem_cls:
            mock_mem = MagicMock()
            mock_mem.create_from_str = AsyncMock(side_effect=Exception("Neo4j down"))
            mock_mem_cls.return_value = mock_mem

            result = asyncio.run(_call_try_persist(
                lastupdate="", tmp=tmp_path, mock_memorize=mock_mem_cls
            ))
            assert result is False

    def test_returns_false_when_no_data_to_persist(self, tmp_path):
        from global_var import global_var
        global_var.recent_conver = [
            make_date_str(1), make_date_str(2), make_date_str(3),
        ]
        for d in range(4):
            f = tmp_path / "memory_plus" / f"{make_date_str(d)}.json"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("")

        result = asyncio.run(_call_try_persist(lastupdate="", tmp=tmp_path))
        assert result is False

    def test_sparse_conversations_user_example(self, tmp_path):
        from global_var import global_var
        global_var.recent_conver = [
            make_date_str(1),   # Yesterday = 3rd entry
            make_date_str(4),   # 4 days ago = 2nd entry
            make_date_str(5),   # 5 days ago = 1st entry = lastupdate
        ]
        _setup_memory_files(tmp_path, days=6)
        lastupdate = make_date_str(5)
        _write_lastupdate_file(tmp_path, lastupdate)

        with patch("init.Memorize") as mock_mem_cls:
            mock_mem = MagicMock()
            mock_mem.create_from_str = AsyncMock(return_value={"status": "success"})
            mock_mem_cls.return_value = mock_mem

            result = asyncio.run(_call_try_persist(
                lastupdate=lastupdate, tmp=tmp_path,
                mock_memorize=mock_mem_cls, allow_write=True,
            ))
            assert result is True
            mock_mem.create_from_str.assert_called_once()


class TestMemoryPersistenceLoop:
    def test_loop_cancels_cleanly(self):
        import init

        async def run():
            with patch("init.asyncio.sleep", AsyncMock(side_effect=asyncio.CancelledError)):
                task = asyncio.create_task(init.memory_persistence_loop())
                with pytest.raises(asyncio.CancelledError):
                    await task

        asyncio.run(run())

    def test_start_loop_returns_same_task_when_called_twice(self):
        import init

        async def run():
            init._persistence_task = None
            with patch("init.asyncio.sleep", AsyncMock()):
                task1 = init.start_memory_persistence_loop()
                task2 = init.start_memory_persistence_loop()
                assert task1 is task2
                task1.cancel()
                try:
                    await task1
                except asyncio.CancelledError:
                    pass

        asyncio.run(run())

    def test_stop_loop_cancels_task(self):
        import init

        async def run():
            init._persistence_task = None
            with patch("init.asyncio.sleep", AsyncMock()):
                task = init.start_memory_persistence_loop()
                await init.stop_memory_persistence_loop()
                assert task.cancelled() or task.done()

        asyncio.run(run())

    def test_loop_persists_when_enough_accumulated(self):
        import init
        from global_var import global_var

        retention = int(os.getenv("MEM_RETENTION_TIME", 3))

        async def run():
            call_count = 0

            async def mock_sleep(seconds):
                nonlocal call_count
                call_count += 1
                if call_count <= 2:
                    return
                raise asyncio.CancelledError()

            with patch("init.asyncio.sleep", mock_sleep):
                with patch("init.datetime") as mock_dt:
                    mock_now = MagicMock()
                    mock_now.hour = 6
                    mock_dt.now.return_value = mock_now
                    mock_dt.timezone.return_value = init._get_tz()

                    with patch("init._read_lastupdate",
                               AsyncMock(return_value=make_date_str(retention + 1))):
                        with patch("init.try_persist_memory",
                                   AsyncMock(return_value=True)) as mock_persist:
                            task = asyncio.create_task(init.memory_persistence_loop())
                            with pytest.raises(asyncio.CancelledError):
                                await task

        asyncio.run(run())

    def test_loop_skips_when_not_enough_accumulated(self):
        import init
        from global_var import global_var

        async def run():
            call_count = 0

            async def mock_sleep(seconds):
                nonlocal call_count
                call_count += 1
                if call_count <= 2:
                    return
                raise asyncio.CancelledError()

            with patch("init.asyncio.sleep", mock_sleep):
                with patch("init.datetime") as mock_dt:
                    mock_now = MagicMock()
                    mock_now.hour = 6
                    mock_dt.now.return_value = mock_now

                    with patch("init._read_lastupdate",
                               AsyncMock(return_value=make_date_str(1))):
                        with patch("init.try_persist_memory",
                                   AsyncMock()) as mock_persist:
                            task = asyncio.create_task(init.memory_persistence_loop())
                            with pytest.raises(asyncio.CancelledError):
                                await task
                            mock_persist.assert_not_called()

        asyncio.run(run())

    def test_loop_skips_before_5am(self):
        import init

        async def run():
            call_count = 0

            async def mock_sleep(seconds):
                nonlocal call_count
                call_count += 1
                if call_count <= 2:
                    return
                raise asyncio.CancelledError()

            with patch("init.asyncio.sleep", mock_sleep):
                with patch("init.datetime") as mock_dt:
                    mock_now = MagicMock()
                    mock_now.hour = 3
                    mock_dt.now.return_value = mock_now

                    with patch("init._read_lastupdate",
                               AsyncMock(return_value=make_date_str(10))):
                        with patch("init.try_persist_memory",
                                   AsyncMock()) as mock_persist:
                            task = asyncio.create_task(init.memory_persistence_loop())
                            with pytest.raises(asyncio.CancelledError):
                                await task
                            mock_persist.assert_not_called()

        asyncio.run(run())
