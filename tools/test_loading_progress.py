"""Installer progress and entry-point routing; no real game files are accessed."""
from __future__ import annotations

import array
import queue
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "patcher"))
import aai2ru
import locate
import steps


class ProgressTests(unittest.TestCase):
    def execute(self, *, callback=True, fail=False, no_graphics=False):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root / "data"
            data.mkdir()
            (data / "strings.json").write_text("{}", encoding="utf-8")
            stage = root / "stage"
            stage.mkdir()
            staged = stage / "file"
            staged.write_bytes(b"test")
            change = steps.Change("test", root / "original", staged, "test")
            args = SimpleNamespace(
                game_path=str(root), data=str(data), uninstall=False, bundle=None,
                build_only=str(stage), no_graphics=no_graphics, full=False,
                gk1_graphics=False, backup_graphics=False,
            )
            events = []
            if callback:
                args.progress = events.append
            common = ModuleType("common")
            common.sha256 = lambda path: "test-sha"

            def graphics(stage, gk1, only, record, progress=None):
                if progress:
                    progress(dict(kind="progress", id="graphics", current=0,
                                  total=1, detail="test"))
                yield change
                if progress:
                    progress(dict(kind="progress", id="graphics", current=1,
                                  total=1, detail="test"))

            with (
                patch.object(locate, "find_game", return_value=root),
                patch.object(aai2ru, "setup_env"),
                patch.object(aai2ru, "load_manifest", return_value={}),
                patch.object(aai2ru, "say"),
                patch.object(aai2ru, "install_change") as install,
                patch.object(aai2ru, "save_manifest") as save,
                patch.object(steps, "scripts", return_value=[change],
                             side_effect=RuntimeError("failed") if fail else None),
                patch.object(steps, "strings", return_value=[change]),
                patch.object(steps, "gk1_scripts", return_value=[]),
                patch.object(steps, "fonts", return_value=[]),
                patch.object(steps, "graphics", side_effect=graphics),
                patch.dict(sys.modules, {"common": common}),
            ):
                if fail:
                    with self.assertRaisesRegex(RuntimeError, "failed"):
                        aai2ru.run(args)
                else:
                    self.assertEqual(aai2ru.run(args), 0)
                install.assert_not_called()
                save.assert_not_called()
            return events

    def test_complete_event_order_and_counts(self):
        events = self.execute()
        self.assertEqual(events[0]["kind"], "game")
        phases = [e["id"] for e in events if e["kind"] == "phase"]
        self.assertEqual(phases, ["scripts", "strings", "gk1", "fonts", "graphics"])
        self.assertEqual([e["id"] for e in events if e["kind"] == "phase_done"], phases)
        for phase in ("scripts", "strings", "graphics"):
            values = [e["current"] for e in events
                      if e["kind"] == "progress" and e["id"] == phase]
            self.assertEqual(values, [0, 1])
        self.assertTrue(all(0 <= e["current"] <= e["total"] for e in events
                            if e["kind"] == "progress"))

    def test_failure_never_completes_phase(self):
        events = self.execute(fail=True)
        self.assertFalse(any(e["kind"] == "phase_done" for e in events))

    def test_console_without_callback(self):
        self.assertEqual(self.execute(callback=False), [])

    def test_disabled_graphics(self):
        self.assertFalse(any(e.get("id") == "graphics"
                             for e in self.execute(no_graphics=True)))


class EntryPointTests(unittest.TestCase):
    def test_frozen_default_launch_does_not_open_console(self):
        import launcher_update

        console = ModuleType("win_console")
        console.open_console = Mock()
        ui = ModuleType("loading_ui")
        ui.launch = Mock(return_value=0)
        with (patch.dict(sys.modules, {"loading_ui": ui, "win_console": console}),
              patch.object(sys, "platform", "win32"),
              patch.object(sys, "frozen", True, create=True),
              patch.object(launcher_update, "cache_dir", return_value=None),
              patch.object(aai2ru, "setup_console"),
              patch.object(aai2ru, "check", return_value=0)):
            self.assertEqual(aai2ru.main([]), 0)
            console.open_console.assert_not_called()
            ui.launch.assert_called_once()

            self.assertEqual(aai2ru.main(["--check", "--no-pause"]), 0)
            console.open_console.assert_called_once_with()

    def test_preview_routes_to_gui_without_installing(self):
        ui = ModuleType("loading_ui")
        ui.launch = Mock(return_value=0)
        with (patch.dict(sys.modules, {"loading_ui": ui}),
              patch.object(aai2ru, "setup_console"),
              patch.object(aai2ru, "run") as run):
            self.assertEqual(aai2ru.main(["--preview"]), 0)
            ui.launch.assert_called_once()
            self.assertTrue(ui.launch.call_args.args[0].preview)
            run.assert_not_called()


    def test_explicit_console_routes_to_run(self):
        ui = ModuleType("loading_ui")
        ui.launch = Mock()
        with (patch.dict(sys.modules, {"loading_ui": ui}),
              patch.object(aai2ru, "setup_console"),
              patch.object(aai2ru, "say"),
              patch.object(aai2ru, "run", return_value=0) as run):
            self.assertEqual(aai2ru.main(["--console", "--no-pause"]), 0)
            run.assert_called_once()
            ui.launch.assert_not_called()

    def test_preview_rejects_build_only(self):
        with (patch.object(aai2ru, "setup_console"),
              patch.object(aai2ru, "say"),
              patch.object(aai2ru, "run") as run):
            self.assertEqual(aai2ru.main(["--preview", "--build-only", "unused"]), 1)
            run.assert_not_called()


class LauncherEventTests(unittest.TestCase):
    def test_wait_hint_explains_long_step_after_30_seconds(self):
        from loading_ui import Installer

        launcher = SimpleNamespace(root=Mock(), tick=Mock(), started=100, busy=True,
                                   last_progress=120, elapsed=Mock(), subtitle=Mock(),
                                   progress_description="Изображения · 2 из 50", scenes=[],
                                   update_music_status=Mock())
        with patch("loading_ui.time.monotonic", return_value=149):
            Installer.tick(launcher)
        launcher.subtitle.config.assert_not_called()

        with patch("loading_ui.time.monotonic", return_value=150):
            Installer.tick(launcher)
        launcher.subtitle.config.assert_called_once_with(
            text="Изображения · 2 из 50 · Этот шаг может занять несколько минут.")

    def test_failed_ui_event_does_not_stop_later_progress(self):
        from loading_ui import Installer

        events = queue.Queue()
        broken = {"kind": "progress", "id": "graphics", "current": 20}
        done = {"kind": "finished", "code": 0}
        events.put(broken)
        events.put(done)
        handler = Mock(side_effect=[RuntimeError("render failed"), False])
        root = Mock()
        launcher = SimpleNamespace(events=events, handle=handler, root=root, poll=Mock())

        Installer.poll(launcher)

        self.assertEqual([call.args[0] for call in handler.call_args_list], [broken, done])
        root.report_callback_exception.assert_called_once()
        root.after.assert_called_once_with(60, launcher.poll)

    def test_memory_error_reports_failure_and_traceback(self):
        from loading_ui import Installer

        events = queue.Queue()
        launcher = SimpleNamespace(events=events, args=SimpleNamespace(preview=False),
                                   game="dummy", rollback=False, runner=Mock(side_effect=MemoryError))
        Installer.work(launcher)

        self.assertIn("MemoryError", events.get_nowait()["text"])
        self.assertEqual(events.get_nowait(), {"kind": "finished", "code": 1, "failure": "memory"})

    def test_jump_button_shows_only_when_active_phase_is_hidden(self):
        from loading_ui import Installer

        row = SimpleNamespace(
            winfo_ismapped=lambda: True,
            winfo_y=lambda: 40,
            winfo_height=lambda: 90,
        )
        viewport = SimpleNamespace(winfo_height=lambda: 260, canvasy=lambda _: 0)
        jump_button = Mock()
        jump_button.winfo_manager.return_value = ""
        launcher = SimpleNamespace(
            busy=True, active="scripts", expanded_phases={"scripts"},
            rows={"scripts": row}, viewport=viewport, jump_button=jump_button,
            jump_job=None,
        )
        launcher.active_phase_visible = lambda: Installer.active_phase_visible(launcher)

        # Active phase expanded and in view -> stays hidden.
        Installer.update_jump_button(launcher)
        jump_button.pack.assert_not_called()

        # Active phase collapsed -> shown.
        launcher.expanded_phases = set()
        Installer.update_jump_button(launcher)
        jump_button.pack.assert_called_once_with(side="right")

        # Active phase expanded again and in view -> hidden.
        jump_button.winfo_manager.return_value = "pack"
        launcher.expanded_phases = {"scripts"}
        Installer.update_jump_button(launcher)
        jump_button.pack_forget.assert_called_once_with()

        # Scrolled past active phase -> shown.
        jump_button.pack.reset_mock()
        jump_button.winfo_manager.return_value = ""
        viewport.canvasy = lambda _: 120
        Installer.update_jump_button(launcher)
        jump_button.pack.assert_called_once_with(side="right")

        # Not busy -> hidden even if active is still set (e.g. after error).
        jump_button.pack_forget.reset_mock()
        jump_button.winfo_manager.return_value = "pack"
        launcher.busy = False
        Installer.update_jump_button(launcher)
        jump_button.pack_forget.assert_called_once_with()

    def test_chapter_event_only_logs_without_stage_panel(self):
        from loading_ui import Installer

        launcher = SimpleNamespace(append_log=Mock())
        Installer.handle(launcher, {"kind": "chapter", "chapter": 2, "count": 1234})
        launcher.append_log.assert_called_once_with("Глава 2: данные проверены, записей 1234.")

    def test_finished_keeps_music_playing(self):
        from loading_ui import Installer

        audio = Mock()
        overall = Mock()
        overall.__setitem__ = Mock()
        launcher = SimpleNamespace(
            busy=True, code=0, spinner=Mock(), spinner_job=None, root=Mock(),
            jump_button=Mock(), action=Mock(), start_button=Mock(), rollback=False,
            args=SimpleNamespace(preview=False), append_log=Mock(), audio=audio,
            overall=overall, rows={}, active=None, title=Mock(), subtitle=Mock(),
            close=Mock(), refresh_versions=Mock(),
        )
        Installer.handle(launcher, {"kind": "finished", "code": 0})
        audio.stop.assert_not_called()
        audio.play_complete.assert_called_once_with()

    def test_failed_install_offers_retry_instead_of_close(self):
        from loading_ui import Installer

        overall = Mock()
        overall.__setitem__ = Mock()
        launcher = SimpleNamespace(
            busy=True, code=0, spinner=Mock(), spinner_job=None, root=Mock(),
            jump_button=Mock(), action=Mock(), start_button=Mock(), rollback=False,
            args=SimpleNamespace(preview=False), append_log=Mock(), audio=None,
            overall=overall, rows={}, active=None, title=Mock(), subtitle=Mock(),
            close=Mock(), start=Mock(), refresh_versions=Mock(),
        )
        Installer.handle(launcher, {"kind": "finished", "code": 1})
        self.assertEqual(launcher.start_button.config.call_args.kwargs["text"], "Повторить установку")
        launcher.start_button.config.call_args.kwargs["command"]()
        launcher.start.assert_called_once_with(rollback=False)

    def test_weighted_progress_reflects_graphics_weight(self):
        from loading_ui import Installer

        launcher = SimpleNamespace(
            rows={"scripts": None, "strings": None, "gk1": None, "fonts": None, "graphics": None},
            completed={"scripts", "strings", "gk1", "fonts"},
        )
        self.assertAlmostEqual(Installer._overall_percent(launcher), 20.0)
        self.assertAlmostEqual(Installer._overall_percent(launcher, "graphics", 0.5), 60.0)

        no_gfx = SimpleNamespace(
            rows={"scripts": None, "strings": None, "gk1": None, "fonts": None},
            completed={"scripts", "strings", "gk1"},
        )
        self.assertAlmostEqual(Installer._overall_percent(no_gfx), 50.0)

    def test_close_allowed_while_preparing_and_cancels_search(self):
        import threading
        from loading_ui import Installer

        cancel = threading.Event()
        root = Mock()
        root.tk.splitlist.return_value = ()
        launcher = SimpleNamespace(
            busy=False, updating=False, preparing=True, _prepare_cancel=cancel,
            audio=None, temp=Mock(), root=root,
        )
        Installer.close(launcher)
        self.assertTrue(cancel.is_set())
        root.destroy.assert_called_once_with()

    def test_locate_cancel_stops_drive_search(self):
        import threading

        cancel = threading.Event()
        cancel.set()
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(locate.search_drive(Path(folder), cancel=cancel))

    def test_version_presentation_distinguishes_installer_only_update(self):
        from loading_ui import version_presentation

        # 1. Fresh install
        title, _, cta, ver = version_presentation("v2026-12-05", "aaaabbbbccccdddd", {})
        self.assertEqual((title, cta, ver), ("Перевод готов к установке", "Установить перевод", "Установщик v2026-12-05"))

        # 2. Installer-only update (different release_tag, same content_sha)
        title, summary, cta, ver = version_presentation(
            "v2026-12-05", "aaaabbbbccccdddd",
            {"release_tag": "v2026-12-03", "content_sha": "aaaabbbbccccdddd"},
        )
        self.assertEqual(title, "Установлен актуальный перевод")
        self.assertIn("Обновился только установщик", summary)
        self.assertEqual(cta, "Переустановить перевод")
        self.assertEqual(ver, "Установщик v2026-12-05 · перевод актуален (от v2026-12-03)")

        # 3. Same tag and content
        title, _, cta, ver = version_presentation(
            "v2026-12-05", "aaaabbbbccccdddd",
            {"release_tag": "v2026-12-05", "content_sha": "aaaabbbbccccdddd"},
        )
        self.assertEqual((title, cta, ver), ("Установлен актуальный перевод", "Переустановить перевод", "Версия v2026-12-05 · перевод актуален"))

        # 4. Translation content actually updated
        title, _, cta, ver = version_presentation(
            "v2026-12-05", "1111222233334444",
            {"release_tag": "v2026-12-02", "content_sha": "aaaabbbbccccdddd"},
        )
        self.assertEqual((title, cta, ver), ("Доступно обновление перевода", "Обновить перевод", "Перевод в игре v2026-12-02 → новый v2026-12-05"))

    def test_prepare_error_after_valid_data_still_enables_install(self):
        from loading_ui import Installer

        launcher = SimpleNamespace(
            preparing=True, ready=False, game=None, data_ok=False,
            append_log=Mock(), start_button=Mock(), title=Mock(), subtitle=Mock(),
            summary=Mock(), args=SimpleNamespace(preview=False), refresh_versions=Mock(),
        )
        Installer.handle(launcher, {
            "kind": "prepare_error", "text": "audio failed",
            "game": Path("C:/Games/AAI"), "data_ok": True,
        })
        self.assertTrue(launcher.ready)
        self.assertEqual(launcher.game, Path("C:/Games/AAI"))
        launcher.start_button.config.assert_called_once_with(state="normal")


class LauncherBrandTests(unittest.TestCase):
    def test_one_pass_resets_and_can_start_again(self):
        from ig_brand import BrandLogo

        assets = Path(__file__).resolve().parents[1] / "patcher" / "assets"
        canvas = Mock()
        canvas.after.return_value = "timer"
        brand = BrandLogo(canvas, assets)
        with (patch("ig_brand.ImageTk.PhotoImage") as photo,
              patch("ig_brand.animations_enabled", return_value=True),
              patch("ig_brand.time.monotonic", return_value=10) as clock):
            brand.layout(780)
            still = brand.render_frame().tobytes()
            brand.play()
            clock.return_value = 11.5
            brand.tick()
            self.assertEqual(brand.frame, 45)
            self.assertNotEqual(brand.render_frame().tobytes(), still)
            brand.play()
            self.assertEqual(brand.started, 10)

            clock.return_value = 13.5
            brand.tick()
            self.assertIsNone(brand.job)
            self.assertIsNone(brand.started)
            self.assertEqual(photo.return_value.paste.call_args.args[0].tobytes(), still)

            brand.play()
            clock.return_value = 14
            brand.tick()
            brand.stop()
            canvas.after_cancel.assert_called_once_with("timer")
            self.assertEqual(photo.return_value.paste.call_args.args[0].tobytes(), still)
        brand.destroy(SimpleNamespace(widget=canvas))

    def test_system_motion_preference_uses_static_logo(self):
        from ig_brand import BrandLogo

        assets = Path(__file__).resolve().parents[1] / "patcher" / "assets"
        canvas = Mock()
        brand = BrandLogo(canvas, assets)
        with (patch("ig_brand.ImageTk.PhotoImage"),
              patch("ig_brand.animations_enabled", return_value=False)):
            brand.layout(1060)
            brand.play()
        self.assertIsNone(brand.started)
        self.assertIsNone(brand.sprite)
        canvas.after.assert_not_called()
        brand.destroy(SimpleNamespace(widget=canvas))


class LauncherAudioTests(unittest.TestCase):
    def test_gain_changes_keep_playback_position_and_wrap(self):
        from loading_audio import _WavePlayer

        player = _WavePlayer.__new__(_WavePlayer)
        player.pcm = array.array("h", [1000, -2000, 3000, -4000]).tobytes()
        player.offset = 0
        self.assertEqual(list(array.array("h", player._next_block(4, .35))), [350, -700])
        self.assertEqual(player._next_block(2, 0), b"\x00\x00")
        self.assertEqual(list(array.array("h", player._next_block(4, 1))), [-4000, 1000])

    def test_completion_chime_ducks_music_and_restores_gain(self):
        from loading_audio import _WavePlayer

        player = _WavePlayer.__new__(_WavePlayer)
        player.rate = 1000
        player.channels = 1
        player.pcm = array.array("h", [10000] * 1000).tobytes()
        player.offset = 0
        player.trigger_chime(duck_seconds=5.0)
        # During the middle of the 5s window, music gain is ducked down to 5%.
        self.assertLess(player._duck_gain(2000), 0.1)
        # After 5s, music returns to full gain (1.0).
        self.assertEqual(player._duck_gain(5000), 1.0)
        # Block mixes chime and respects volume=0 mute.
        mixed = array.array("h", player._next_block(200, 0.5))
        self.assertEqual(len(mixed), 100)
        self.assertEqual(player._next_block(20, 0), b"\x00" * 20)


if __name__ == "__main__":
    unittest.main()
