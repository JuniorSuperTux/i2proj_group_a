"""Application shell: window, shared GPU assets, scene loop, post-processing."""

from __future__ import annotations

import json
import logging
import math
import os
import sys
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable, Optional

import pyray as rl
from raylib import ffi
from raylib import rl as C

from .. import config
from ..render.assets import ANAM_SLOT, BLOOM_SLOT, DEPTH_SLOT, GL_FUNC_ADD, GL_ONE, RT_HALF_SLOT, RenderAssets
from ..render.gl import (draw_fullscreen_quad, load_hdr_color_target, load_post_target, unload_hdr_color_target,
                         unload_post_target)
from ..render.menu_world import MenuWorld
from ..render.world import update_void_cache
from ..ui.fonts import load_fonts
from .hdr import SystemHDRController
from .inputs import InputBindings
from .profile import Profile
from .quality import get_quality_preset, parse_quality
from .scene import Scene, SceneManager
from .tween import damp

log = logging.getLogger("xianqi.app")


class CombatPreloader:
    """Streams combat clips, compacted models, and arenas in the background without boot stalls."""

    GPU_BUDGET_SEC = 0.0045

    def __init__(self, app: "App") -> None:
        self.app = app
        self._ex: ThreadPoolExecutor | None = None
        self._started = False
        self._done = False
        self._clips_future: Future | None = None
        self._clips_pending: list | None = None
        self._clips_consumed = False
        self._showcase_futures: dict[str, Future] = {}
        self._showcase_pending: dict[str, list] = {}
        self._char_futures: dict[str, Future] = {}
        self._char_cpu: dict[str, tuple] = {}
        self._char_png_futures: dict[str, Future] = {}
        self._char_png_imgs: dict[str, object] = {}
        self._char_reqs: dict[str, list[str]] = {}
        self._queued_char_models: set[str] = set()
        self._arena_futures: dict[tuple[str, str], Future] = {}
        self._discard_arena_futures: list[Future] = []
        self._arena_cpu: dict[tuple[str, str], dict] = {}
        self._arena_tex_imgs: dict[str, object] = {}
        self._queued_arena_models: set[tuple[str, str]] = set()
        self._backdrop_futures: dict[tuple[str, str], Future] = {}
        self._backdrop_cpu: dict[tuple[str, str], dict] = {}
        self._discard_backdrop_futures: list[Future] = []
        self._queued_backdrops: set[tuple[str, str]] = set()
        self._arena_lights_futures: dict[tuple[str, str], Future] = {}
        self._arena_lights_cpu: dict[tuple[str, str], dict] = {}
        self._discard_lights_futures: list[Future] = []
        self._queued_arena_lights: set[tuple[str, str]] = set()
        self._sky_pano_futures: dict[str, Future] = {}
        self._sky_pano_imgs: dict[str, object] = {}
        self._discard_sky_futures: list[Future] = []
        self._queued_sky_panos: set[str] = set()
        self._audio_futures: dict[str, Future] = {}
        self._gpu_tasks: deque[tuple[str, object]] = deque()
        self._show_hud: bool = True
        self.alpha: float = 0.0
        self.progress: float = 0.0
        self._peak_work: int = 1
        self._hold_done: float = 0.0

    @property
    def done(self) -> bool:
        return self._done

    def _pending_units(self) -> int:
        ca = self.app.combat_assets
        pending_sh = len(getattr(ca, "_pending_shaders", ())) if ca is not None else 6
        return (
            len(self._gpu_tasks)
            + pending_sh
            + (4 if (self._clips_future is not None or self._clips_pending is not None) else 0)
            + len(self._showcase_futures)
            + len(self._char_futures) * 3
            + len(self._char_png_futures)
            + len(self._char_cpu)
            + len(self._arena_futures) * 8
            + len(self._arena_cpu) * 2
            + len(self._backdrop_futures) * 2
            + len(self._backdrop_cpu)
            + len(self._arena_lights_futures)
            + len(self._arena_lights_cpu)
            + len(self._sky_pano_futures)
            + len(self._sky_pano_imgs)
            + len(self._audio_futures)
        )

    def start(self) -> None:
        if self._started:
            return
        from ..render.characters import (
            MANIFEST_PATH,
            load_clips_cpu,
            load_showcase_clips_piece_cpu,
            prepare_character_cpu,
        )

        self._started = True
        self._done = False
        self._show_hud = True
        self._hold_done = 0.25
        with open(MANIFEST_PATH, encoding="utf-8") as f:
            manifest = json.load(f)
        self._ex = ThreadPoolExecutor(max_workers=4)
        self._clips_future = self._ex.submit(load_clips_cpu, manifest)
        for pk, pinfo in manifest.get("pieces", {}).items():
            self._char_futures[pk] = self._ex.submit(prepare_character_cpu, pk, pinfo["model"])
        for pk, table in manifest.get("showcase_clips", {}).items():
            if table:
                self._showcase_futures[pk] = self._ex.submit(load_showcase_clips_piece_cpu, pk, table)
        self.queue_env(self.app.env.value)
        for wmeta in manifest.get("weapons", {}).values():
            if "file" in wmeta:
                self._gpu_tasks.append(("weapon", wmeta["file"]))
        for pname in manifest.get("props", {}):
            self._gpu_tasks.append(("prop", pname))
        self._peak_work = max(self._peak_work, self._pending_units(), 1)
        self.app.assets._preloader = self
        if self.tick not in self.app.frame_hooks:
            self.app.frame_hooks.append(self.tick)

    def queue_env(self, env_val: str, priority_slug: str | None = None, silent: bool = False) -> None:
        if not self._started or self._ex is None:
            return
        from ..battle.arena_view import prepare_arena_cpu
        from ..battle.backdrop_world import prepare_arena_lights_cpu, prepare_backdrop_bundle_cpu
        from ..render.environment import Env
        from ..render.rain_audio import rain_audio

        existing_tex = frozenset(self.app.assets._arena_textures.keys())
        bundles = self.app.assets._arena_bundles
        was_done = self._done
        added = False
        slugs = ["imperial_palace", "riverside", "scarred_land"]
        if priority_slug in slugs:
            slugs.remove(priority_slug)
            slugs.insert(0, priority_slug)
        # Pre-synthesize environment ambient audio WAV on worker thread so first board/duel entry never stalls
        ev_enum = Env.parse(env_val)
        if not rain_audio.has_env_ready(ev_enum) and env_val not in self._audio_futures:
            self._audio_futures[env_val] = self._ex.submit(rain_audio.prewarm_env_cpu, ev_enum)
            added = True
        for slug in slugs:
            key = (slug, env_val)
            if key in bundles or key in self._arena_futures or key in self._arena_cpu:
                continue
            self._arena_futures[key] = self._ex.submit(prepare_arena_cpu, slug, env_val, existing_tex, False)
            added = True
        if (
            env_val not in self.app.assets.sky_panos
            and env_val not in self._sky_pano_futures
            and env_val not in self._sky_pano_imgs
            and env_val not in self._queued_sky_panos
        ):
            self._sky_pano_futures[env_val] = self._ex.submit(self.app.assets.prepare_sky_pano_cpu, env_val)
            added = True
        for slug in slugs:
            bkey = (slug, env_val)
            if (
                bkey not in getattr(self.app.assets, "_backdrop_bundles", {})
                and bkey not in self._backdrop_futures
                and bkey not in self._backdrop_cpu
                and bkey not in self._queued_backdrops
            ):
                self._backdrop_futures[bkey] = self._ex.submit(prepare_backdrop_bundle_cpu, slug, env_val)
                added = True
            if (
                env_val == "lava"
                and bkey not in getattr(self.app.assets, "_arena_light_models", {})
                and bkey not in self._arena_lights_futures
                and bkey not in self._arena_lights_cpu
                and bkey not in self._queued_arena_lights
            ):
                self._arena_lights_futures[bkey] = self._ex.submit(prepare_arena_lights_cpu, slug, env_val)
                added = True
        if added:
            if not silent:
                self._show_hud = True
            elif was_done:
                self._show_hud = False
            self._done = False
            self._hold_done = 0.25
            if was_done:
                self._peak_work = 1
                self.progress = 0.0
            self._peak_work = max(self._peak_work, self._pending_units(), 1)

    def cancel_env(self, env_val: str) -> None:
        """Cancel pending background preload tasks for a preview-only environment without leaking images."""
        for key in [k for k in list(self._arena_futures) if k[1] == env_val]:
            fut = self._arena_futures.pop(key)
            if fut.cancel():
                continue
            if fut.done():
                d = fut.result()
                if d:
                    for _, img in d["decoded_images"]:
                        C.UnloadImage(img)
                    d["decoded_images"].clear()
            else:
                self._discard_arena_futures.append(fut)

        dropped_tex: set[str] = set()
        for key in [k for k in list(self._arena_cpu) if k[1] == env_val]:
            d = self._arena_cpu.pop(key)
            for _, img in d["decoded_images"]:
                C.UnloadImage(img)
            d["decoded_images"].clear()
            for tk in d.get("mat_albedo_keys", ()):
                if tk is not None:
                    dropped_tex.add(tk)
            self._queued_arena_models.discard(key)

        still_needed_tex: set[str] = set()
        for d in self._arena_cpu.values():
            for tk in d.get("mat_albedo_keys", ()):
                if tk is not None:
                    still_needed_tex.add(tk)
        unload_tex_keys = dropped_tex - still_needed_tex
        for tk in unload_tex_keys:
            img = self._arena_tex_imgs.pop(tk, None)
            if img is not None:
                C.UnloadImage(img)

        from ..battle.backdrop_world import discard_arena_lights_cpu, discard_backdrop_cpu

        for key in [k for k in list(self._backdrop_futures) if k[1] == env_val]:
            fut = self._backdrop_futures.pop(key)
            if fut.cancel():
                continue
            if fut.done():
                discard_backdrop_cpu(fut.result())
            else:
                self._discard_backdrop_futures.append(fut)
        for key in [k for k in list(self._backdrop_cpu) if k[1] == env_val]:
            discard_backdrop_cpu(self._backdrop_cpu.pop(key))
            self._queued_backdrops.discard(key)

        for key in [k for k in list(self._arena_lights_futures) if k[1] == env_val]:
            fut = self._arena_lights_futures.pop(key)
            if fut.cancel():
                continue
            if fut.done():
                discard_arena_lights_cpu(fut.result())
            else:
                self._discard_lights_futures.append(fut)
        for key in [k for k in list(self._arena_lights_cpu) if k[1] == env_val]:
            discard_arena_lights_cpu(self._arena_lights_cpu.pop(key))
            self._queued_arena_lights.discard(key)

        if env_val in self._sky_pano_futures:
            fut = self._sky_pano_futures.pop(env_val)
            if not fut.cancel():
                if fut.done():
                    img = fut.result()
                    if img is not None:
                        C.UnloadImage(img)
                else:
                    self._discard_sky_futures.append(fut)
        if env_val in self._sky_pano_imgs:
            img = self._sky_pano_imgs.pop(env_val)
            if img is not None:
                C.UnloadImage(img)
            self._queued_sky_panos.discard(env_val)

        kept_tasks: deque[tuple[str, object]] = deque()
        for kind, payload in self._gpu_tasks:
            if kind == "arena_model" and isinstance(payload, tuple) and payload[1] == env_val:
                self._queued_arena_models.discard(payload)
                continue
            if kind == "backdrop" and isinstance(payload, tuple) and payload[1] == env_val:
                self._queued_backdrops.discard(payload)
                continue
            if kind == "arena_lights" and isinstance(payload, tuple) and payload[1] == env_val:
                self._queued_arena_lights.discard(payload)
                continue
            if kind == "sky_pano" and payload == env_val:
                self._queued_sky_panos.discard(env_val)
                continue
            if kind == "arena_tex" and payload in unload_tex_keys:
                continue
            kept_tasks.append((kind, payload))
        self._gpu_tasks = kept_tasks

    def pop_showcase_clips_cpu(self, pk: str):
        if pk in self._showcase_pending:
            return self._showcase_pending.pop(pk)
        if pk in self._showcase_futures:
            _, entries = self._showcase_futures.pop(pk).result()
            return entries
        return None

    def pop_clips_cpu(self):
        if self._clips_consumed:
            return None
        if self._clips_pending is not None:
            res = self._clips_pending
            self._clips_pending = None
            self._clips_consumed = True
            return res
        if self._clips_future is not None:
            res = self._clips_future.result()
            self._clips_future = None
            self._clips_consumed = True
            return res
        return None

    def pop_char_cpu(self, pk: str, ca):
        if pk in self._char_futures:
            data = self._char_futures.pop(pk).result()
        elif pk in self._char_cpu:
            data = self._char_cpu.pop(pk)
        else:
            return None
        for nm in self._char_reqs.pop(pk, ()):
            if nm in self._char_png_futures:
                _, img = self._char_png_futures.pop(nm).result()
                ca.upload_char_texture(nm, img)
            elif nm in self._char_png_imgs:
                ca.upload_char_texture(nm, self._char_png_imgs.pop(nm))
        return data

    def pop_arena_cpu(self, slug: str, env_val: str):
        from ..battle.arena_view import upload_arena_texture

        key = (slug, env_val)
        if key in self._arena_futures:
            cpu_data = self._arena_futures.pop(key).result()
        elif key in self._arena_cpu:
            cpu_data = self._arena_cpu.pop(key)
        else:
            return None
        if cpu_data is not None:
            for tk in cpu_data["mat_albedo_keys"]:
                if tk is not None and tk in self._arena_tex_imgs:
                    upload_arena_texture(self.app.assets, tk, self._arena_tex_imgs.pop(tk))
        return cpu_data

    def pop_sky_pano_cpu(self, env_val: str):
        if env_val in self._sky_pano_futures:
            img = self._sky_pano_futures.pop(env_val).result()
            self._queued_sky_panos.discard(env_val)
            return True, img
        if env_val in self._sky_pano_imgs:
            img = self._sky_pano_imgs.pop(env_val)
            self._queued_sky_panos.discard(env_val)
            return True, img
        return False, None

    def pop_backdrop_cpu(self, slug: str, env_val: str):
        key = (slug, env_val)
        if key in self._backdrop_futures:
            self._queued_backdrops.discard(key)
            return self._backdrop_futures.pop(key).result()
        if key in self._backdrop_cpu:
            self._queued_backdrops.discard(key)
            return self._backdrop_cpu.pop(key)
        return None

    def pop_arena_lights_cpu(self, slug: str, env_val: str):
        key = (slug, env_val)
        if key in self._arena_lights_futures:
            self._queued_arena_lights.discard(key)
            return self._arena_lights_futures.pop(key).result()
        if key in self._arena_lights_cpu:
            self._queued_arena_lights.discard(key)
            return self._arena_lights_cpu.pop(key)
        return None

    def _drain_futures(self, ca) -> None:
        from ..render.characters import decode_char_png_cpu

        if self._clips_future is not None and self._clips_future.done():
            fut = self._clips_future
            self._clips_future = None
            if not self._clips_consumed:
                self._clips_pending = fut.result()
                self._gpu_tasks.appendleft(("clips", None))

        for pk in list(self._showcase_futures):
            fut = self._showcase_futures[pk]
            if not fut.done():
                continue
            del self._showcase_futures[pk]
            _, entries = fut.result()
            ca.install_showcase_clips(pk, entries)

        if self._discard_arena_futures:
            still_running: list[Future] = []
            for fut in self._discard_arena_futures:
                if fut.done():
                    if not fut.cancelled():
                        d = fut.result()
                        if d:
                            for _, img in d["decoded_images"]:
                                C.UnloadImage(img)
                            d["decoded_images"].clear()
                else:
                    still_running.append(fut)
            self._discard_arena_futures = still_running

        for pk in list(self._char_futures):
            fut = self._char_futures[pk]
            if not fut.done():
                continue
            del self._char_futures[pk]
            if pk in ca._char_models:
                continue
            glb_bytes, orig_mats, mat_tex_names, raw_pngs = fut.result()
            self._char_cpu[pk] = (glb_bytes, orig_mats, mat_tex_names, {})
            self._char_reqs[pk] = list(raw_pngs.keys())
            for nm, blob in raw_pngs.items():
                if nm not in ca._char_textures and nm not in self._char_png_imgs and nm not in self._char_png_futures:
                    self._char_png_futures[nm] = self._ex.submit(decode_char_png_cpu, nm, blob)

        for nm in list(self._char_png_futures):
            fut = self._char_png_futures[nm]
            if not fut.done():
                continue
            del self._char_png_futures[nm]
            _, img = fut.result()
            if nm in ca._char_textures or nm in self._char_png_imgs:
                C.UnloadImage(img)
            else:
                self._char_png_imgs[nm] = img
                self._gpu_tasks.append(("char_tex", nm))

        for pk in list(self._char_cpu):
            if pk in self._queued_char_models:
                continue
            reqs = self._char_reqs.get(pk, ())
            if all(nm in ca._char_textures or nm in self._char_png_imgs for nm in reqs):
                self._queued_char_models.add(pk)
                self._gpu_tasks.append(("char_model", pk))

        for key in list(self._arena_futures):
            fut = self._arena_futures[key]
            if not fut.done():
                continue
            del self._arena_futures[key]
            cpu_data = fut.result()
            if cpu_data is None or key in self.app.assets._arena_bundles:
                if cpu_data is not None:
                    for _, img in cpu_data["decoded_images"]:
                        C.UnloadImage(img)
                continue
            decoded = cpu_data["decoded_images"]
            cpu_data["decoded_images"] = []
            for tk, img in decoded:
                if tk in self.app.assets._arena_textures or tk in self._arena_tex_imgs:
                    C.UnloadImage(img)
                else:
                    self._arena_tex_imgs[tk] = img
                    self._gpu_tasks.append(("arena_tex", tk))
            self._arena_cpu[key] = cpu_data
            if key not in self._queued_arena_models:
                self._queued_arena_models.add(key)
                self._gpu_tasks.append(("arena_model", key))

        from ..battle.backdrop_world import discard_arena_lights_cpu, discard_backdrop_cpu

        for env_k in list(self._audio_futures):
            if self._audio_futures[env_k].done():
                self._audio_futures.pop(env_k)

        if self._discard_backdrop_futures:
            rem = []
            for fut in self._discard_backdrop_futures:
                if fut.done():
                    if not fut.cancelled():
                        discard_backdrop_cpu(fut.result())
                else:
                    rem.append(fut)
            self._discard_backdrop_futures = rem

        if self._discard_lights_futures:
            rem = []
            for fut in self._discard_lights_futures:
                if fut.done():
                    if not fut.cancelled():
                        discard_arena_lights_cpu(fut.result())
                else:
                    rem.append(fut)
            self._discard_lights_futures = rem

        if self._discard_sky_futures:
            rem = []
            for fut in self._discard_sky_futures:
                if fut.done():
                    if not fut.cancelled():
                        img = fut.result()
                        if img is not None:
                            C.UnloadImage(img)
                else:
                    rem.append(fut)
            self._discard_sky_futures = rem

        for env_k in list(self._sky_pano_futures):
            fut = self._sky_pano_futures[env_k]
            if not fut.done():
                continue
            del self._sky_pano_futures[env_k]
            img = fut.result()
            if env_k in self.app.assets.sky_panos or env_k in self._sky_pano_imgs:
                if img is not None:
                    C.UnloadImage(img)
                continue
            self._sky_pano_imgs[env_k] = img
            if env_k not in self._queued_sky_panos:
                self._queued_sky_panos.add(env_k)
                self._gpu_tasks.append(("sky_pano", env_k))

        for bkey in list(self._backdrop_futures):
            fut = self._backdrop_futures[bkey]
            if not fut.done():
                continue
            del self._backdrop_futures[bkey]
            cpu_data = fut.result()
            if cpu_data is None or bkey in getattr(self.app.assets, "_backdrop_bundles", {}):
                discard_backdrop_cpu(cpu_data)
                continue
            self._backdrop_cpu[bkey] = cpu_data
            if bkey not in self._queued_backdrops:
                self._queued_backdrops.add(bkey)
                self._gpu_tasks.append(("backdrop", bkey))

        for bkey in list(self._arena_lights_futures):
            fut = self._arena_lights_futures[bkey]
            if not fut.done():
                continue
            del self._arena_lights_futures[bkey]
            cpu_data = fut.result()
            if cpu_data is None or bkey in getattr(self.app.assets, "_arena_light_models", {}):
                discard_arena_lights_cpu(cpu_data)
                continue
            self._arena_lights_cpu[bkey] = cpu_data
            if bkey not in self._queued_arena_lights:
                self._queued_arena_lights.add(bkey)
                self._gpu_tasks.append(("arena_lights", bkey))

    def tick(self, app: "App", _dt: float) -> None:
        if not self._started or self._done or not getattr(app, "booted", False):
            return
        from ..battle.arena_view import finalize_arena_model, upload_arena_texture
        from ..battle.backdrop_world import finalize_arena_lights_model, finalize_backdrop_bundle

        ca = app.get_combat_assets(preload=False, defer_clips=True, defer_shaders=True)
        self._drain_futures(ca)
        budget_end = time.perf_counter() + self.GPU_BUDGET_SEC
        # Compile at most one deferred combat shader per tick so startup never freezes for ~400ms
        if not getattr(ca, "_shaders_ready", True):
            ca.step_shader_compile()
            if time.perf_counter() >= budget_end:
                return
        while self._gpu_tasks:
            kind, payload = self._gpu_tasks.popleft()
            if kind == "clips":
                res = self.pop_clips_cpu()
                if res is not None:
                    ca.ensure_clips(res)
            elif kind == "char_tex":
                img = self._char_png_imgs.pop(payload, None)
                if img is not None:
                    ca.upload_char_texture(payload, img)
            elif kind == "char_model":
                data = self._char_cpu.pop(payload, None)
                if data is not None:
                    glb_bytes, orig_mats, mat_tex_names, _ = data
                    self._char_reqs.pop(payload, None)
                    ca.upload_char_model(payload, glb_bytes, orig_mats, mat_tex_names)
            elif kind == "weapon":
                ca.weapon_model(payload)
            elif kind == "prop":
                ca.prop(payload)
            elif kind == "arena_tex":
                img = self._arena_tex_imgs.pop(payload, None)
                if img is not None:
                    upload_arena_texture(app.assets, payload, img)
            elif kind == "arena_model":
                self._queued_arena_models.discard(payload)
                cpu_data = self._arena_cpu.pop(payload, None)
                if cpu_data is not None:
                    finalize_arena_model(app.assets, cpu_data)
            elif kind == "sky_pano":
                self._queued_sky_panos.discard(payload)
                if payload in self._sky_pano_imgs:
                    app.assets.upload_sky_pano(payload, self._sky_pano_imgs.pop(payload))
                else:
                    app.assets.get_sky_pano(payload)
            elif kind == "backdrop":
                self._queued_backdrops.discard(payload)
                cpu_data = self._backdrop_cpu.pop(payload, None)
                if cpu_data is not None:
                    finalize_backdrop_bundle(app.assets, cpu_data)
            elif kind == "arena_lights":
                self._queued_arena_lights.discard(payload)
                cpu_data = self._arena_lights_cpu.pop(payload, None)
                if cpu_data is not None:
                    finalize_arena_lights_model(app.assets, cpu_data)
            if time.perf_counter() >= budget_end:
                break
        if (
            getattr(ca, "_shaders_ready", True)
            and not self._gpu_tasks
            and self._clips_future is None
            and self._clips_pending is None
            and not self._showcase_futures
            and not self._showcase_pending
            and not self._char_futures
            and not self._char_png_futures
            and not self._arena_futures
            and not self._discard_arena_futures
            and not self._char_cpu
            and not self._arena_cpu
            and not self._backdrop_futures
            and not self._backdrop_cpu
            and not self._discard_backdrop_futures
            and not self._arena_lights_futures
            and not self._arena_lights_cpu
            and not self._discard_lights_futures
            and not self._sky_pano_futures
            and not self._sky_pano_imgs
            and not self._discard_sky_futures
            and not self._audio_futures
        ):
            self._done = True

    def draw_ui(self, app: "App", dt: float) -> None:
        if not self._started or not getattr(app, "booted", False):
            return
        rem = self._pending_units()
        if rem > self._peak_work:
            self._peak_work = rem
        tgt = 1.0 if self._done else max(0.05, min(0.99, 1.0 - rem / max(1, self._peak_work)))
        self.progress = damp(self.progress, tgt, 10.0, dt)
        if not self._show_hud:
            self.alpha = max(0.0, self.alpha - dt / 0.20)
        elif not self._done:
            self._hold_done = 0.25
            self.alpha = min(1.0, self.alpha + dt / 0.16)
        elif self._hold_done > 0.0:
            self._hold_done = max(0.0, self._hold_done - dt)
            self.alpha = min(1.0, self.alpha + dt / 0.16)
        else:
            self.alpha = max(0.0, self.alpha - dt / 0.32)
        if self.alpha <= 0.005:
            return

        from ..ui.widgets import C as UIC
        from ..ui.widgets import glow_line, text, ui_scale

        sc = ui_scale()
        cx, cy = 28.0 * sc, 26.0 * sc
        r = 11.0 * sc
        t = app.time
        a = self.alpha

        C.DrawCircleV((cx, cy), r + 2.5 * sc, (6, 6, 10, int(135 * a)))
        C.DrawRing((cx, cy), r - 1.2 * sc, r, 0.0, 360.0, 36, (212, 175, 102, int(55 * a)))
        C.DrawRing((cx, cy), r - 1.2 * sc, r, -90.0, -90.0 + 360.0 * self.progress, 36, (255, 196, 92, int(190 * a)))

        C.BeginBlendMode(C.BLEND_ADDITIVE)
        a0 = (t * 260.0) % 360.0
        C.DrawRing((cx, cy), r - 2.5 * sc, r + 2.5 * sc, a0, a0 + 110.0, 24, (0, 229, 255, int(65 * a)))
        C.DrawRing((cx, cy), r - 1.0 * sc, r + 1.2 * sc, a0, a0 + 110.0, 24, (0, 229, 255, int(230 * a)))
        b0 = (-t * 190.0) % 360.0
        C.DrawRing((cx, cy), r - 4.8 * sc, r - 3.0 * sc, b0, b0 + 95.0, 20, (255, 42, 75, int(215 * a)))
        pulse = 0.85 + 0.25 * math.sin(t * 6.0)
        C.DrawCircleV((cx, cy), 2.1 * sc * pulse, (255, 196, 92, int(220 * a)))
        C.EndBlendMode()

        tx = cx + r + 10.0 * sc
        pct = int(round(self.progress * 100))
        lbl = f"LOADING ASSETS  {pct}%"
        lw, _ = text(app.font, lbl, tx, cy - 6.0 * sc, 9.5 * sc, UIC(config.TEXT_DIM, a * 0.92), spacing=1.5)
        bar_w = max(4.0, lw * self.progress)
        glow_line(tx + bar_w * 0.5, cy + 6.5 * sc, bar_w, config.RED_ACCENT, config.CYAN_ACCENT, 0.65 * a)

    def shutdown(self) -> None:
        if self.tick in self.app.frame_hooks:
            self.app.frame_hooks.remove(self.tick)
        if getattr(self.app.assets, "_preloader", None) is self:
            self.app.assets._preloader = None
        ex = self._ex
        self._ex = None
        if ex is not None:
            ex.shutdown(wait=True, cancel_futures=True)
        if self._clips_pending is not None and not self._clips_consumed:
            for _fam, _nm, arr, cnt in self._clips_pending:
                if cnt > 0:
                    C.UnloadModelAnimations(arr, cnt)
        self._clips_pending = None
        if self._clips_future is not None and self._clips_future.done() and not self._clips_future.cancelled():
            if not self._clips_consumed:
                for _fam, _nm, arr, cnt in self._clips_future.result():
                    if cnt > 0:
                        C.UnloadModelAnimations(arr, cnt)
        self._clips_future = None
        for entries in self._showcase_pending.values():
            for _nm, arr, cnt, _meta in entries:
                if cnt > 0:
                    C.UnloadModelAnimations(arr, cnt)
        self._showcase_pending.clear()
        for fut in self._showcase_futures.values():
            if fut.done() and not fut.cancelled():
                _, entries = fut.result()
                for _nm, arr, cnt, _meta in entries:
                    if cnt > 0:
                        C.UnloadModelAnimations(arr, cnt)
        self._showcase_futures.clear()
        for fut in self._char_png_futures.values():
            if fut.done() and not fut.cancelled():
                _, img = fut.result()
                C.UnloadImage(img)
        self._char_png_futures.clear()
        for img in self._char_png_imgs.values():
            C.UnloadImage(img)
        self._char_png_imgs.clear()
        for fut in list(self._arena_futures.values()) + self._discard_arena_futures:
            if fut.done() and not fut.cancelled():
                d = fut.result()
                if d:
                    for _, img in d["decoded_images"]:
                        C.UnloadImage(img)
                    d["decoded_images"].clear()
        self._arena_futures.clear()
        self._discard_arena_futures.clear()
        for d in self._arena_cpu.values():
            for _, img in d["decoded_images"]:
                C.UnloadImage(img)
            d["decoded_images"].clear()
        self._arena_cpu.clear()
        for img in self._arena_tex_imgs.values():
            C.UnloadImage(img)
        self._arena_tex_imgs.clear()
        from ..battle.backdrop_world import discard_arena_lights_cpu, discard_backdrop_cpu
        for fut in list(self._backdrop_futures.values()) + self._discard_backdrop_futures:
            if fut.done() and not fut.cancelled():
                discard_backdrop_cpu(fut.result())
        self._backdrop_futures.clear()
        self._discard_backdrop_futures.clear()
        for d in self._backdrop_cpu.values():
            discard_backdrop_cpu(d)
        self._backdrop_cpu.clear()
        for fut in list(self._arena_lights_futures.values()) + self._discard_lights_futures:
            if fut.done() and not fut.cancelled():
                discard_arena_lights_cpu(fut.result())
        self._arena_lights_futures.clear()
        self._discard_lights_futures.clear()
        for d in self._arena_lights_cpu.values():
            discard_arena_lights_cpu(d)
        self._arena_lights_cpu.clear()
        for fut in list(self._sky_pano_futures.values()) + self._discard_sky_futures:
            if fut.done() and not fut.cancelled():
                img = fut.result()
                if img is not None:
                    C.UnloadImage(img)
        self._sky_pano_futures.clear()
        self._discard_sky_futures.clear()
        for img in self._sky_pano_imgs.values():
            if img is not None:
                C.UnloadImage(img)
        self._sky_pano_imgs.clear()
        self._audio_futures.clear()
        self._char_futures.clear()
        self._char_cpu.clear()
        self._char_reqs.clear()
        self._gpu_tasks.clear()


def _disable_windows_ime_process() -> None:
    """Disable Windows IME (e.g. Microsoft Bopomofo) for this process before window creation
    so WASD / E / Q / Space / Shift never trigger IME composition or candidate popups."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        imm32 = ctypes.windll.imm32
        imm32.ImmDisableIME.argtypes = [wintypes.DWORD]
        imm32.ImmDisableIME.restype = wintypes.BOOL
        imm32.ImmDisableIME(0xFFFFFFFF)
    except Exception:
        pass


def _disable_windows_ime_window() -> None:
    """Detach any IME context from the created game HWND on Windows (belt-and-suspenders)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        hwnd = int(ffi.cast("uintptr_t", C.GetWindowHandle()))
        if not hwnd:
            return
        imm32 = ctypes.windll.imm32
        imm32.ImmAssociateContextEx.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.DWORD]
        imm32.ImmAssociateContextEx.restype = wintypes.BOOL
        imm32.ImmAssociateContextEx(hwnd, None, 0)
    except Exception:
        pass


class App:
    def __init__(self, width: int = config.WINDOW_W, height: int = config.WINDOW_H, hidden: bool = False) -> None:
        _disable_windows_ime_process()
        flags = rl.FLAG_WINDOW_RESIZABLE                # vsync is decided after the window exists (below)
        if config.MSAA_4X:
            flags |= rl.FLAG_MSAA_4X_HINT
        if hidden:
            flags |= rl.FLAG_WINDOW_HIDDEN
        rl.set_config_flags(flags)
        rl.set_trace_log_level(rl.LOG_WARNING)
        rl.init_window(width, height, config.TITLE)
        _disable_windows_ime_window()
        rl.set_window_min_size(1024, 600)
        self.target_fps = self._frame_pacing()
        rl.set_exit_key(rl.KEY_NULL)
        from ..combat import audio
        audio.install()                                 # (31) one sound bank for menu, board and duel

        self.profile = Profile.load()
        self.hdr_ctrl = SystemHDRController()
        self.first_boot_setup = not Profile.exists(config.PROFILE_PATH)
        if self.first_boot_setup:
            self.profile.apply_highest_graphics(hdr_supported=bool(self.hdr_ctrl.status.supported))
        self.inputs = InputBindings.from_profile(self.profile)
        self.fonts = load_fonts()
        self.assets = RenderAssets(self.fonts, deferred=True)   # built by the boot screen (CLAUDE.md 11.5)
        self.assets.ray_tracing = self.profile.ray_tracing
        self.assets.hdr_mode = self.profile.hdr
        self.assets.piece_style = self.profile.default_piece_style
        self.reset_christmas()
        self.combat_assets = None
        self.preloader: Optional[CombatPreloader] = None
        self.booted = False
        self.menu_world = MenuWorld()
        self.shatter = None                # shattering transition, built during boot
        self.scenes = SceneManager()
        self.time = 0.0
        self.fxaa = self.profile.fxaa
        self.ray_tracing = self.profile.ray_tracing
        self.rt_half_res = self.profile.rt_half_res
        self.hdr = self.profile.hdr
        self.quality = parse_quality(self.profile.quality)
        self.quality_preset = get_quality_preset(self.quality)
        self.assets.quality_preset = self.quality_preset
        self.assets.quality_tier = self.quality_preset.tier
        if self.hdr:
            self.hdr_ctrl.apply(True, hwnd=self._window_handle())
        self.show_fps = False
        self.quit_requested = False
        self._windowed_size: Optional[tuple[int, int]] = None
        self._post_rt = None
        self._post_size = (0, 0)
        self._post_hdr_rt = None
        self._post_hdr_size = (0, 0)
        self._post_hdr_sig = None
        self._hdr_lit_rt = None
        self._bloom_a = None
        self._bloom_b = None
        self._anam_a = None
        self._anam_b = None
        self._bloom_size = (0, 0)
        self.cinematic_mood = None
        self.cinematic_letterbox = 0.0
        self.cinematic_hit_pulse = 0.0
        self.cinematic_hit_pulse_color = (0.45, 0.96, 1.0)
        self.cinematic_ssao_scale = 1.0
        self.cinematic_fog_scale = 1.0
        self.cinematic_aero_sheen = 0.42
        self._rt_half = None
        self._rt_half_size = (0, 0)
        self._ui_rt = None
        self._ui_size = (0, 0)
        self.frame_hooks: list[Callable[["App", float], None]] = []
        self.screenshot_request: Optional[str] = None
        self._esc_prev = False

    @staticmethod
    def _frame_pacing() -> int:
        """Frame rate (20.12): up to MAX_FPS (144). A screen at or below that runs vsynced
        at its own refresh rate; a faster one (e.g. 165 Hz) runs unsynced at a steady
        MAX_FPS, since vsync below the refresh rate would judder."""
        if os.environ.get("XQ_NO_VSYNC"):             # benchmarks measure the uncapped frame cost
            rl.set_target_fps(0)
            return 0
        try:
            hz = rl.get_monitor_refresh_rate(rl.get_current_monitor())
        except Exception:
            hz = 0
        if 0 < hz <= config.MAX_FPS:
            rl.set_window_state(rl.FLAG_VSYNC_HINT)
            fps = hz
        else:
            fps = config.MAX_FPS
        rl.set_target_fps(fps)
        log.info("frame pacing: monitor %s Hz -> %s fps (%s)", hz, fps, "vsync" if 0 < hz <= config.MAX_FPS else "capped")
        return fps

    # -- convenience --------------------------------------------------------
    @property
    def font(self):
        return self.fonts.ui

    @property
    def env(self):
        from ..render.environment import Env

        return Env.parse(self.profile.env)

    def set_env(self, env) -> None:
        self.profile.env = env.value
        self.profile.save()
        self.queue_env_preload(env)

    @property
    def christmas(self) -> bool:
        """The player's own choice; a match follows the host's choice instead."""
        return bool(self.profile.christmas)

    def set_christmas(self, on: bool) -> None:
        self.profile.christmas = bool(on)
        self.profile.save()
        self.reset_christmas()

    def reset_christmas(self) -> None:
        from ..render import festive

        festive.set_enabled(self.profile.christmas)

    def default_env_value(self) -> str:
        return self.profile.default_env

    def set_default_env(self, value: str) -> None:
        """'sea' | 'sky' | 'lava' | 'last'. Also retargets the current battlefield/backdrop."""
        self.profile.default_env = value
        self.profile.env = self.profile.last_env if value == "last" else value
        self.profile.save()
        self.queue_env_preload(self.env)

    def reset_env_to_default(self) -> None:
        p = self.profile
        env = p.last_env if p.default_env == "last" else p.default_env
        if p.env != env:
            p.env = env
            p.save()
        self.queue_env_preload(self.env)

    def note_battle_env(self, env) -> None:
        """Record the battlefield of a match that is starting (for 'follow last battle')."""
        self.profile.last_env = env.value
        if self.profile.default_env == "last":
            self.profile.env = env.value
        self.profile.save()
        self.queue_env_preload(self.env)

    def _prune_unused_targets(self) -> None:
        if not (self.ray_tracing and self.rt_half_res) and self._rt_half is not None:
            rl.unload_render_texture(self._rt_half)
            self._rt_half = None
            self._rt_half_size = (0, 0)
        if not (self.ray_tracing and not self.rt_half_res) and self._hdr_lit_rt is not None:
            unload_hdr_color_target(self._hdr_lit_rt)
            self._hdr_lit_rt = None
        if (not self.fxaa and not self.ray_tracing
                and self.quality_preset.render_scale >= 0.999 and self._post_rt is not None):
            unload_post_target(self._post_rt)
            self._post_rt = None
            self._post_size = (0, 0)

    def _save_profile(self) -> None:
        if not getattr(self, "first_boot_setup", False):
            self.profile.save()

    def complete_first_boot_setup(self) -> None:
        self.first_boot_setup = False
        self.profile.save()

    def set_fxaa(self, enabled: bool) -> None:
        self.fxaa = bool(enabled)
        self.profile.fxaa = self.fxaa
        self._prune_unused_targets()
        self._save_profile()

    def set_ray_tracing(self, enabled: bool) -> None:
        self.ray_tracing = bool(enabled)
        self.profile.ray_tracing = self.ray_tracing
        self.assets.set_ray_tracing(self.ray_tracing)
        self._prune_unused_targets()
        self._save_profile()

    def _window_handle(self):
        if sys.platform != "win32":
            return None
        try:
            return int(rl.ffi.cast("uintptr_t", C.GetWindowHandle()))
        except Exception:
            return None

    def set_hdr(self, enabled: bool) -> None:
        self.hdr = bool(enabled)
        self.profile.hdr = self.hdr
        self.assets.set_hdr_mode(self.hdr)
        self._save_profile()
        self.hdr_ctrl.apply(self.hdr, hwnd=self._window_handle())

    def set_quality(self, level: str, apply_defaults: bool = True) -> None:
        """Apply an AAA graphics quality preset ('low' | 'medium' | 'high' | 'ultra') live."""
        key = parse_quality(level)
        preset = get_quality_preset(key)
        self.quality = key
        self.quality_preset = preset
        self.profile.quality = key
        self.assets.apply_quality_preset(preset)
        if apply_defaults:
            self.ray_tracing = preset.default_rt
            self.rt_half_res = preset.default_rt_half
            self.fxaa = preset.default_fxaa
            self.profile.ray_tracing = self.ray_tracing
            self.profile.rt_half_res = self.rt_half_res
            self.profile.fxaa = self.fxaa
            self.assets.set_ray_tracing(self.ray_tracing)
        self._prune_unused_targets()
        self._save_profile()

    def set_rt_half_res(self, enabled: bool) -> None:
        """Half-res (True) or full-res (False) RT; only takes effect while global illumination is on."""
        self.rt_half_res = bool(enabled)
        self.profile.rt_half_res = self.rt_half_res
        self._prune_unused_targets()
        self._save_profile()

    @property
    def unrestricted_movement(self) -> bool:
        return self.profile.unrestricted_movement

    def set_unrestricted_movement(self, enabled: bool) -> None:
        self.profile.unrestricted_movement = bool(enabled)
        self.profile.save()

    @property
    def default_side(self):
        from ..game import Side

        return Side.BLACK if self.profile.default_side == "black" else Side.RED

    def set_default_side(self, side) -> None:
        from ..game import Side

        self.profile.default_side = "black" if side is Side.BLACK else "red"
        self.profile.save()

    @property
    def default_piece_style(self) -> str:
        return "icon" if self.profile.default_piece_style == "icon" else "text"

    def set_default_piece_style(self, style: str) -> None:
        val = "icon" if str(style).lower() == "icon" else "text"
        self.profile.default_piece_style = val
        self.assets.set_piece_style(val)
        self.profile.save()

    def reset_piece_style_to_default(self) -> None:
        self.assets.set_piece_style(self.default_piece_style)

    def set_mouse_speed(self, speed: int | float, *, save: bool = True) -> int:
        val = self.inputs.set_mouse_speed(speed)
        self.profile.mouse_speed = val
        if save:
            self.profile.save()
        return val

    def reset_mouse_speed(self) -> int:
        val = self.inputs.reset_mouse_speed()
        self.profile.mouse_speed = val
        self.profile.save()
        return val

    def set_keybind(self, action_id: str, code: Optional[str]):
        conflicts = self.inputs.set_bind(action_id, code)
        self.profile.keybinds = self.inputs.to_profile_dict()
        self.profile.save()
        return conflicts

    def unset_keybind(self, action_id: str) -> None:
        self.inputs.unset_bind(action_id)
        self.profile.keybinds = self.inputs.to_profile_dict()
        self.profile.save()

    def reset_keybind(self, action_id: str):
        conflicts = self.inputs.reset_bind(action_id)
        self.profile.keybinds = self.inputs.to_profile_dict()
        self.profile.save()
        return conflicts

    def start_background_preload(self) -> None:
        if self.preloader is None:
            self.preloader = CombatPreloader(self)
        self.preloader.start()

    def queue_env_preload(self, env, priority_slug: str | None = None, silent: bool = False) -> None:
        if self.preloader is not None:
            val = env.value if hasattr(env, "value") else str(env)
            self.preloader.queue_env(val, priority_slug=priority_slug, silent=silent)

    def shutdown_preload(self) -> None:
        if self.preloader is not None:
            self.preloader.shutdown()
            self.preloader = None

    def get_combat_assets(self, preload: bool = False, defer_clips: bool = False, defer_shaders: bool = False):
        if self.combat_assets is None:
            from ..render.characters import CombatAssets

            self.combat_assets = CombatAssets(self.assets, defer_clips=defer_clips, defer_shaders=defer_shaders)
        else:
            if not defer_clips:
                self.combat_assets.ensure_clips()
            if not defer_shaders:
                self.combat_assets.ensure_shaders()
        if preload:
            self.combat_assets.preload_all()
        return self.combat_assets

    def go(self, scene: Scene, instant: Optional[bool] = None,
           transition: str = "fade", mist_env=None) -> None:
        if instant is None:
            from ..scenes.backdrop import BackdropScene

            is_menu_trans = isinstance(self.scenes.current, BackdropScene) and isinstance(scene, BackdropScene)
            # Leaving the main menu uses the punch-zoom iris shatter; returning from another menu
            # uses a smooth UI-only handoff + buttery 426415d9 pull-out (no fade to black).
            from ..scenes.main_menu import MainMenuScene
            if isinstance(self.scenes.current, MainMenuScene):
                is_menu_trans = False
            if is_menu_trans and transition == "fade":
                self.scenes.switch(scene, instant=False, ui_only=True)
                return
            instant = False
        if transition == "shatter":            # main menu only: bright board-only iris shatter over dimmed live sea
            from ..render import layout
            from ..scenes.backdrop import BackdropScene

            cur = self.scenes.current
            side = cur.shatter_side
            accent = getattr(cur, "shatter_accent", (255, 176, 84))
            target_dim = float(getattr(scene, "dim", BackdropScene.shared_dim))
            BackdropScene.shared_dim = target_dim
            # Keep wood shards bright (dim=0.0) matching the bright un-dimmed board on the menu
            self.get_shatter().capture(cur, side, accent=accent, dim=0.0)
            # Retain the exact sea camera pose & continue zooming forward smoothly into the submenu
            if hasattr(cur, "cam") and hasattr(cur.cam, "cam"):
                BackdropScene.inherit_camera(cur.cam.cam)
            self.menu_world.alpha = 0.0
            self.menu_world.emerge(0.18)
            self.menu_world.blast((layout.CENTER_X, layout.CENTER_Z), strength=6.6)
            self.scenes.switch(scene, instant=True)
            return
        if transition == "ui_in":              # e.g. LICENSES: live backdrop stays up, dialogue fades smoothly in
            from ..scenes.backdrop import BackdropScene

            cur = self.scenes.current
            if hasattr(cur, "cam") and hasattr(cur.cam, "cam"):
                BackdropScene.inherit_camera(cur.cam.cam, zoom_forward=False)
            self.menu_world.emerge(0.18)
            self.scenes.switch(scene, instant=True)
            self.scenes._fade = 1.0
            self.scenes._dir = -1
            self.scenes._ui_only = True
            self.scenes._transition = "fade"
            return
        self.scenes.switch(scene, instant, transition=transition, mist_env=mist_env)

    def get_shatter(self):
        if self.shatter is None:
            from ..render.shatter import ShatterTransition

            self.shatter = ShatterTransition(self.assets)
        return self.shatter

    def go_menu(self) -> None:
        from ..scenes.main_menu import MainMenuScene

        self.go(MainMenuScene(self))

    # -- loop ---------------------------------------------------------------
    def _ui_target(self):
        w, h = rl.get_screen_width(), rl.get_screen_height()
        if self._ui_rt is None or self._ui_size != (w, h):
            if self._ui_rt is not None:
                rl.unload_render_texture(self._ui_rt)
            self._ui_rt = rl.load_render_texture(w, h)
            rl.set_texture_filter(self._ui_rt.texture, rl.TEXTURE_FILTER_BILINEAR)
            self._ui_size = (w, h)
        return self._ui_rt

    def _post_target(self):
        sw, sh = rl.get_screen_width(), rl.get_screen_height()
        scale = self.quality_preset.render_scale
        w = max(320, int(round(sw * scale)))
        h = max(180, int(round(sh * scale)))
        if self._post_rt is None or self._post_size != (w, h):
            if self._post_rt is not None:
                unload_post_target(self._post_rt)
            self._post_rt = load_post_target(w, h)
            self._post_size = (w, h)
        return self._post_rt

    def _hdr_post_targets(self, need_lit_rt: bool = False):
        sw, sh = rl.get_screen_width(), rl.get_screen_height()
        preset = self.quality_preset
        rw = max(320, int(round(sw * preset.render_scale)))
        rh = max(180, int(round(sh * preset.render_scale)))
        use_hdr = bool(self.hdr)
        sig = (rw, rh, use_hdr, preset.bloom_divisor, preset.bloom_dual_pass)
        if self._post_hdr_rt is None or self._post_hdr_sig != sig:
            for t in (self._post_hdr_rt,):
                if t is not None:
                    unload_post_target(t)
            for t in (self._hdr_lit_rt, self._bloom_a, self._bloom_b, self._anam_a, self._anam_b):
                if t is not None:
                    unload_hdr_color_target(t)
            self._hdr_lit_rt = None
            self._anam_b = None
            self._post_hdr_rt = load_post_target(rw, rh, hdr=use_hdr)
            bw, bh = max(1, rw // preset.bloom_divisor), max(1, rh // preset.bloom_divisor)
            aw, ah = max(1, rw // 4), max(1, rh // 4)
            self._bloom_a = load_hdr_color_target(bw, bh, hdr=use_hdr)
            self._bloom_b = load_hdr_color_target(bw, bh, hdr=use_hdr)
            self._anam_a = load_hdr_color_target(aw, ah, hdr=use_hdr)
            if preset.bloom_dual_pass:
                self._anam_b = load_hdr_color_target(aw, ah, hdr=use_hdr)
            self._post_hdr_size = (rw, rh)
            self._post_hdr_sig = sig
            self._bloom_size = (bw, bh)
        if need_lit_rt and self._hdr_lit_rt is None:
            self._hdr_lit_rt = load_hdr_color_target(rw, rh, hdr=use_hdr)
        return self._post_hdr_rt, self._hdr_lit_rt, self._bloom_a, self._bloom_b, self._anam_a, self._anam_b

    def _sun_screen_uv(self, mood) -> tuple[tuple[float, float], float]:
        """Project the distant sun direction through cam_vp into [0, 1] screen UV."""
        vp = self.assets.cam_vp
        vx, vy, vz = self.assets.cam_view_pos
        sx, sy, sz = mood.sun_dir
        px, py, pz = vx + sx * 400.0, vy + sy * 400.0, vz + sz * 400.0
        # Raylib Matrix is column-major (m0..m3 col0, m4..m7 col1, m8..m11 col2, m12..m15 col3)
        cx = vp.m0 * px + vp.m4 * py + vp.m8 * pz + vp.m12
        cy = vp.m1 * px + vp.m5 * py + vp.m9 * pz + vp.m13
        cw = vp.m3 * px + vp.m7 * py + vp.m11 * pz + vp.m15
        if cw <= 1e-4:
            return ((0.5, 0.5), 0.0)
        u = 0.5 * (cx / cw) + 0.5
        v = 0.5 * (cy / cw) + 0.5
        # Smooth fade when sun leaves viewport edges
        dx = max(0.0, abs(u - 0.5) - 0.5)
        dy = max(0.0, abs(v - 0.5) - 0.5)
        vis = max(0.0, 1.0 - math.hypot(dx, dy) * 2.2)
        return ((u, v), vis)

    def _draw_cinematic_world(self, scene: Scene) -> None:
        """Scene (at quality render_scale) -> optional RT -> bloom + sun shafts + anamorphic -> native fused FXAA + ACES."""
        mood = self.cinematic_mood
        preset = self.quality_preset
        sw, sh_scr = rl.get_screen_width(), rl.get_screen_height()
        full_rt = self.ray_tracing and not self.rt_half_res
        half_rt = self.ray_tracing and self.rt_half_res
        rt, lit_rt, bloom_a, bloom_b, anam_a, anam_b = self._hdr_post_targets(need_lit_rt=full_rt)
        w, h = rt.texture.width, rt.texture.height

        # 1. Render 3D scene into HDR/SDR framebuffer + hardware depth texture
        rl.begin_texture_mode(rt[0])
        rl.clear_background(rl.Color(*config.VOID_BG))
        scene.draw_world()
        rl.end_texture_mode()

        # 2. Optional screen-space RT (half-res composites directly inside cinematic_post to skip a full 1080p pass!)
        lit_tex = rt.texture
        rt_half = None
        if self.ray_tracing:
            sh = self.assets.raytrace
            sh.set_vec("u_resolution", (float(w), float(h)))
            sh.set_mat("u_vp", self.assets.cam_vp)
            sh.set_mat("u_invVP", self.assets.cam_inv_vp)
            sh.set_vec("u_viewPos", self.assets.cam_view_pos)
            sh.set_vec("u_lightPos", self.assets.light.pos)
            sh.set_int("u_rayTracing", 1)
            sh.set_int("u_fxaa", 0)
            sh.set_int("u_rtFull", 1 if full_rt else 0)
            sh.set_int("u_quality", preset.tier)
            if half_rt:
                rt_half = self._rt_half_target(w, h)
                hw, hh = rt_half.texture.width, rt_half.texture.height
                sh.set_vec("u_halfRes", (float(hw), float(hh)))
                sh.set_int("u_pass", 1)
                rl.begin_texture_mode(rt_half)
                rl.clear_background(rl.Color(0, 0, 0, 255))
                rl.rl_active_texture_slot(DEPTH_SLOT)
                rl.rl_enable_texture(rt.depth.id)
                rl.rl_active_texture_slot(0)
                C.rlSetBlendFactorsSeparate(GL_ONE, 0, GL_ONE, 0, GL_FUNC_ADD, GL_FUNC_ADD)
                rl.begin_blend_mode(rl.BLEND_CUSTOM_SEPARATE)
                rl.begin_shader_mode(sh.shader)
                rl.draw_texture_pro(
                    rt.texture,
                    rl.Rectangle(0, 0, float(w), -float(h)),
                    rl.Rectangle(0, 0, float(hw), float(hh)),
                    rl.Vector2(0, 0), 0.0, rl.WHITE,
                )
                rl.end_shader_mode()
                rl.end_blend_mode()
                rl.end_texture_mode()
            else:
                sh.set_int("u_pass", 0)
                rl.begin_texture_mode(lit_rt[0])
                rl.clear_background(rl.Color(0, 0, 0, 255))
                rl.rl_active_texture_slot(DEPTH_SLOT)
                rl.rl_enable_texture(rt.depth.id)
                rl.rl_active_texture_slot(0)
                C.rlSetBlendFactorsSeparate(GL_ONE, 0, GL_ONE, 0, GL_FUNC_ADD, GL_FUNC_ADD)
                rl.begin_blend_mode(rl.BLEND_CUSTOM_SEPARATE)
                rl.begin_shader_mode(sh.shader)
                rl.draw_texture_rec(rt.texture, rl.Rectangle(0, 0, w, -h), rl.Vector2(0, 0), rl.WHITE)
                rl.end_shader_mode()
                rl.end_blend_mode()
                rl.end_texture_mode()
                lit_tex = lit_rt.texture

        # 3. Extract bloom + screen-space crepuscular sun shafts (half-res on Ultra, quarter-res on Low/Med/High)
        bw, bh = bloom_a.texture.width, bloom_a.texture.height
        sun_uv, sun_vis = self._sun_screen_uv(mood)
        bext = self.assets.bloom_extract
        bext.set_vec("u_resolution", (float(w), float(h)))
        bext.set_float("u_threshold", mood.bloom_threshold)
        bext.set_vec("u_sunScreenUV", sun_uv)
        bext.set_float("u_sunVisible", sun_vis)
        bext.set_vec("u_sunColor", mood.sun_color)
        bext.set_float("u_godrayStrength", mood.godray_strength if preset.godrays_enabled else 0.0)
        bext.set_int("u_hdrMode", 1 if self.hdr else 0)
        bext.set_int("u_quality", preset.tier)
        rl.begin_texture_mode(bloom_a[0])
        rl.clear_background(rl.Color(0, 0, 0, 255))
        rl.rl_active_texture_slot(DEPTH_SLOT)
        rl.rl_enable_texture(rt.depth.id)
        rl.rl_active_texture_slot(0)
        C.rlSetBlendFactorsSeparate(GL_ONE, 0, GL_ONE, 0, GL_FUNC_ADD, GL_FUNC_ADD)
        rl.begin_blend_mode(rl.BLEND_CUSTOM_SEPARATE)
        rl.begin_shader_mode(bext.shader)
        rl.draw_texture_pro(
            lit_tex,
            rl.Rectangle(0, 0, float(w), -float(h)),
            rl.Rectangle(0, 0, float(bw), float(bh)),
            rl.Vector2(0, 0), 0.0, rl.WHITE,
        )
        rl.end_shader_mode()
        rl.end_blend_mode()
        rl.end_texture_mode()

        # 4. Separable 5-tap hardware-bilinear Gaussian blur
        blur = self.assets.bloom_blur

        def _blur_pass(src_tex, dst_rt, step_xy):
            dw, dh = dst_rt.texture.width, dst_rt.texture.height
            sw_, sh_ = src_tex.width, src_tex.height
            blur.set_vec("u_texelStep", step_xy)
            rl.begin_texture_mode(dst_rt[0])
            C.rlSetBlendFactorsSeparate(GL_ONE, 0, GL_ONE, 0, GL_FUNC_ADD, GL_FUNC_ADD)
            rl.begin_blend_mode(rl.BLEND_CUSTOM_SEPARATE)
            rl.begin_shader_mode(blur.shader)
            rl.draw_texture_pro(
                src_tex,
                rl.Rectangle(0, 0, float(sw_), -float(sh_)),
                rl.Rectangle(0, 0, float(dw), float(dh)),
                rl.Vector2(0, 0), 0.0, rl.WHITE,
            )
            rl.end_shader_mode()
            rl.end_blend_mode()
            rl.end_texture_mode()

        if preset.bloom_dual_pass and anam_b is not None:
            _blur_pass(bloom_a.texture, bloom_b, (1.45 / bw, 0.0))
            _blur_pass(bloom_b.texture, bloom_a, (0.0, 1.45 / bh))
            _blur_pass(bloom_a.texture, bloom_b, (2.40 / bw, 0.0))
            _blur_pass(bloom_b.texture, bloom_a, (0.0, 2.40 / bh))
            aw = anam_a.texture.width
            _blur_pass(bloom_a.texture, anam_a, (4.2 / aw, 0.0))
            _blur_pass(anam_a.texture, anam_b, (7.5 / aw, 0.0))
            anam_final = anam_b.texture
        else:
            _blur_pass(bloom_a.texture, bloom_b, (1.65 / bw, 0.0))
            _blur_pass(bloom_b.texture, bloom_a, (0.0, 1.65 / bh))
            _blur_pass(bloom_a.texture, anam_a, (6.5 / bw, 0.0))
            anam_final = anam_a.texture

        # 5. Final Fused Pass: FXAA + optional half-res RT composite + Bloom + Anamorphic + ACES -> native screen
        cpost = self.assets.cinematic_post
        cpost.set_vec("u_resolution", (float(w), float(h)))
        cpost.set_float("u_bloomIntensity", mood.bloom_intensity)
        cpost.set_vec("u_anamorphicTint", mood.anamorphic_tint)
        cpost.set_float("u_anamorphicStrength", mood.anamorphic_strength)
        cpost.set_float("u_exposure", mood.exposure)
        cpost.set_float("u_vignetteStrength", mood.vignette_strength)
        cpost.set_float("u_letterbox", self.cinematic_letterbox)
        cpost.set_int("u_hdrMode", 1 if self.hdr else 0)
        cpost.set_int("u_fxaa", 1 if self.fxaa else 0)
        cpost.set_int("u_useRtHalf", 1 if (rt_half is not None) else 0)
        cpost.set_int("u_quality", preset.tier)
        fx_scale = 0.0 if preset.tier <= 0 else (0.65 if preset.tier == 1 else 1.0)
        dream_blur = float(getattr(mood, "dream_blur", 0.0)) * fx_scale
        lens_flare = float(getattr(mood, "lens_flare", 0.95)) * (1.0 if preset.tier >= 2 else (0.65 if preset.tier == 1 else 0.0))
        cpost.set_float("u_dreamBlur", dream_blur)
        cpost.set_float("u_lensFlare", lens_flare)
        cpost.set_vec("u_sunScreenUV", sun_uv)
        cpost.set_float("u_sunVisible", sun_vis)
        cpost.set_vec("u_sunColor", mood.sun_color)
        cpost.set_float("u_rainLens", float(getattr(mood, "rain_lens", 0.0)) * fx_scale)
        cpost.set_float("u_time", self.time)
        cpost.set_mat("u_invVP", self.assets.cam_inv_vp)
        cpost.set_vec("u_viewPos", self.assets.cam_view_pos)
        cpost.set_vec("u_sunDir", mood.sun_dir)
        fog_scale = float(getattr(self, "cinematic_fog_scale", 1.0))
        cpost.set_vec("u_heightFogColor", mood.fog_color)
        cpost.set_vec("u_heightFogSunColor", mood.fog_sun_color)
        cpost.set_vec("u_heightFogParams", (
            float(mood.fog_density) * fog_scale,
            float(mood.fog_height_falloff),
            float(mood.fog_base_y),
            float(getattr(mood, "post_fog_max", 0.36)) * min(1.2, fog_scale),
        ))
        ssao_base = 0.0 if preset.tier <= 0 else (0.28 if preset.tier == 1 else (0.38 if preset.tier == 2 else 0.48))
        cpost.set_float("u_ssaoStrength", ssao_base * float(getattr(self, "cinematic_ssao_scale", 1.0)))
        cpost.set_float("u_aeroSheen", float(getattr(mood, "aero_sheen", getattr(self, "cinematic_aero_sheen", 0.42))))
        cpost.set_float("u_hitPulse", float(getattr(self, "cinematic_hit_pulse", 0.0)))
        cpost.set_vec("u_hitPulseColor", getattr(self, "cinematic_hit_pulse_color", (0.45, 0.96, 1.0)))
        if rt_half is not None:
            cpost.set_vec("u_halfRes", (float(rt_half.texture.width), float(rt_half.texture.height)))
            rl.rl_active_texture_slot(RT_HALF_SLOT)
            rl.rl_enable_texture(rt_half.texture.id)
        # Depth texture is always needed for unified height fog, SSAO, half-RT bilateral upsample, DoF & sun flare occlusion
        rl.rl_active_texture_slot(DEPTH_SLOT)
        rl.rl_enable_texture(rt.depth.id)
        rl.rl_active_texture_slot(BLOOM_SLOT)
        rl.rl_enable_texture(bloom_a.texture.id)
        rl.rl_active_texture_slot(ANAM_SLOT)
        rl.rl_enable_texture(anam_final.id)
        rl.rl_active_texture_slot(0)
        rl.begin_shader_mode(cpost.shader)
        rl.draw_texture_pro(
            lit_tex,
            rl.Rectangle(0, 0, float(w), -float(h)),
            rl.Rectangle(0, 0, float(sw), float(sh_scr)),
            rl.Vector2(0, 0), 0.0, rl.WHITE,
        )
        rl.end_shader_mode()

    def _rt_half_target(self, w: int, h: int):
        hw, hh = max(1, w // 2), max(1, h // 2)
        if self._rt_half is None or self._rt_half_size != (hw, hh):
            if self._rt_half is not None:
                rl.unload_render_texture(self._rt_half)
            rt = rl.load_render_texture(hw, hh)
            rl.set_texture_filter(rt.texture, rl.TEXTURE_FILTER_POINT)
            rl.set_texture_wrap(rt.texture, rl.TEXTURE_WRAP_CLAMP)
            self._rt_half = rt
            self._rt_half_size = (hw, hh)
        return self._rt_half

    def check_escape(self) -> bool:
        """Rising-edge ESC detection combining IsKeyPressed, IsKeyDown edge, and key queue.

        Always drains Raylib's keyPressedQueue each frame so an ESC press already caught
        by IsKeyPressed/IsKeyDown never lingers in the queue and double-fires after release.
        """
        esc_down = rl.is_key_down(rl.KEY_ESCAPE)
        pressed = rl.is_key_pressed(rl.KEY_ESCAPE) or (esc_down and not self._esc_prev)
        queued_esc = False
        k = rl.get_key_pressed()
        while k != 0:
            if k == rl.KEY_ESCAPE:
                queued_esc = True
            k = rl.get_key_pressed()
        if queued_esc and not self._esc_prev:
            pressed = True
        self._esc_prev = esc_down
        return pressed

    def is_fullscreen(self) -> bool:
        """Return True when the window is in either native fullscreen or borderless fullscreen."""
        return bool(rl.is_window_fullscreen() or rl.is_window_state(rl.FLAG_BORDERLESS_WINDOWED_MODE))

    def toggle_fullscreen(self) -> None:
        """Toggle fullscreen cleanly across Wayland/X11/Windows without right/bottom black bars."""
        if sys.platform.startswith("linux"):
            if rl.is_window_state(rl.FLAG_BORDERLESS_WINDOWED_MODE):
                rl.toggle_borderless_windowed()
            elif rl.is_window_fullscreen():
                rl.toggle_fullscreen()
                if self._windowed_size is not None:
                    rl.set_window_size(self._windowed_size[0], self._windowed_size[1])
            else:
                sw, sh = rl.get_screen_width(), rl.get_screen_height()
                if sw >= 320 and sh >= 200:
                    self._windowed_size = (sw, sh)
                mon = rl.get_current_monitor()
                mw, mh = rl.get_monitor_width(mon), rl.get_monitor_height(mon)
                # Resize Raylib's screen dimensions to the monitor's native mode BEFORE ToggleFullscreen
                # so GLFW/Wayland (Sway, Hyprland, GNOME) requests a full-resolution surface instead of
                # pinning the old windowed dimensions into the top-left corner with black bars.
                if mw > 0 and mh > 0:
                    rl.set_window_size(mw, mh)
                rl.toggle_fullscreen()
        else:
            rl.toggle_borderless_windowed()

    def frame(self, dt: float) -> None:
        self.time += dt
        cur_scene = self.scenes.current
        capturing = cur_scene is not None and cur_scene.is_capturing_input()
        if not capturing:
            if self.inputs.is_pressed("sys_fxaa"):
                self.set_fxaa(not self.fxaa)
            if self.inputs.is_pressed("sys_fps"):
                self.show_fps = not self.show_fps
            if self.inputs.is_pressed("sys_ray_tracing"):
                self.set_ray_tracing(not self.ray_tracing)
            if self.inputs.is_pressed("sys_hdr"):
                self.set_hdr(not self.hdr)
            if self.inputs.is_pressed("sys_fullscreen"):
                self.toggle_fullscreen()
        if self.check_escape() and not self.scenes.transitioning:
            scene = self.scenes.current
            if scene is not None:
                scene.handle_escape()
        if self.cinematic_hit_pulse > 0.0:
            self.cinematic_hit_pulse = max(0.0, self.cinematic_hit_pulse - dt * 3.8)
        self.scenes.update(dt)
        scene = self.scenes.current
        from ..render.rain_audio import rain_audio
        if self.cinematic_mood is None:
            rain_audio.set_target(0.0)
        rain_audio.update(dt)

        rl.begin_drawing()
        rl.clear_background(rl.Color(*config.VOID_BG))
        if self.cinematic_mood is None:
            update_void_cache(self.assets, self.time)
        if scene is not None:
            scene.prepare_world()
            if self.cinematic_mood is not None and self.assets.ready and getattr(self.assets, "cinematic_post", None) is not None and self.assets.cinematic_post.valid:
                self._draw_cinematic_world(scene)
            elif (self.fxaa or self.ray_tracing or self.quality_preset.render_scale < 0.999) and self.assets.ready:
                sw, sh_scr = rl.get_screen_width(), rl.get_screen_height()
                rt = self._post_target()
                rl.begin_texture_mode(rt[0])
                rl.clear_background(rl.Color(*config.VOID_BG))
                scene.draw_world()
                rl.end_texture_mode()
                w, h = rt.texture.width, rt.texture.height
                if self.fxaa or self.ray_tracing:
                    sh = self.assets.raytrace
                    sh.set_vec("u_resolution", (float(w), float(h)))
                    sh.set_mat("u_vp", self.assets.cam_vp)
                    sh.set_mat("u_invVP", self.assets.cam_inv_vp)
                    sh.set_vec("u_viewPos", self.assets.cam_view_pos)
                    sh.set_vec("u_lightPos", self.assets.light.pos)
                    sh.set_int("u_rayTracing", 1 if self.ray_tracing else 0)
                    sh.set_int("u_fxaa", 1 if self.fxaa else 0)
                    sh.set_int("u_quality", self.quality_preset.tier)
                    # Dimmed submenu overlays (Rules/Settings/Lobbies) sit behind ~50% dark UI panels:
                    # trace screen-space RT at half resolution so menu screens never stall slower than combat!
                    dimmed_backdrop = getattr(scene, "dim", 0.0) >= 0.40 and not getattr(scene, "bg_only_dim", lambda: False)()
                    half_rt = self.ray_tracing and (self.rt_half_res or dimmed_backdrop)
                    sh.set_int("u_rtFull", 1 if (self.ray_tracing and not half_rt) else 0)
                    if half_rt:
                        rt_half = self._rt_half_target(w, h)
                        hw, hh = rt_half.texture.width, rt_half.texture.height
                        sh.set_vec("u_halfRes", (float(hw), float(hh)))
                        sh.set_int("u_pass", 1)
                        rl.begin_texture_mode(rt_half)
                        rl.clear_background(rl.Color(0, 0, 0, 255))
                        rl.rl_active_texture_slot(DEPTH_SLOT)
                        rl.rl_enable_texture(rt.depth.id)
                        rl.rl_active_texture_slot(0)
                        C.rlSetBlendFactorsSeparate(GL_ONE, 0, GL_ONE, 0, GL_FUNC_ADD, GL_FUNC_ADD)
                        rl.begin_blend_mode(rl.BLEND_CUSTOM_SEPARATE)
                        rl.begin_shader_mode(sh.shader)
                        rl.draw_texture_pro(
                            rt.texture,
                            rl.Rectangle(0, 0, float(w), -float(h)),
                            rl.Rectangle(0, 0, float(hw), float(hh)),
                            rl.Vector2(0, 0),
                            0.0,
                            rl.WHITE,
                        )
                        rl.end_shader_mode()
                        rl.end_blend_mode()
                        rl.end_texture_mode()
                        rl.rl_active_texture_slot(RT_HALF_SLOT)
                        rl.rl_enable_texture(rt_half.texture.id)
                    # u_pass 2 = composite half-res RT over the full-res scene; 0 = single-pass full-res RT
                    sh.set_int("u_pass", 2 if half_rt else 0)
                    rl.rl_active_texture_slot(DEPTH_SLOT)
                    rl.rl_enable_texture(rt.depth.id)
                    rl.rl_active_texture_slot(0)
                    rl.begin_shader_mode(sh.shader)
                    rl.draw_texture_pro(
                        rt.texture,
                        rl.Rectangle(0, 0, float(w), -float(h)),
                        rl.Rectangle(0, 0, float(sw), float(sh_scr)),
                        rl.Vector2(0, 0),
                        0.0,
                        rl.WHITE,
                    )
                    rl.end_shader_mode()
                else:
                    rl.draw_texture_pro(
                        rt.texture,
                        rl.Rectangle(0, 0, float(w), -float(h)),
                        rl.Rectangle(0, 0, float(sw), float(sh_scr)),
                        rl.Vector2(0, 0),
                        0.0,
                        rl.WHITE,
                    )
            else:
                scene.draw_world()

            ui_alpha = self.scenes.ui_alpha
            shatter_active = self.shatter is not None and self.shatter.active
            if shatter_active:
                self.shatter.update(dt)
                shatter_active = self.shatter.active
            ui_scale_in = 1.0
            ui_slide_y = 0.0
            if shatter_active:
                # Submenu UI starts completely transparent showing the live background right as
                # the board cracks open, then gradually materializes while growing & gliding forward.
                from ..render.shatter import shatter_ui_materialization

                sh_alpha, ui_scale_in, ui_slide_y = shatter_ui_materialization(self.shatter.progress)
                ui_alpha *= sh_alpha
            if ui_alpha <= 0.004:
                pass
            elif ui_alpha < 0.999 or ui_scale_in < 0.999:
                ui_rt = self._ui_target()
                rl.begin_texture_mode(ui_rt)
                rl.clear_background(rl.Color(0, 0, 0, 0))
                C.rlSetBlendFactorsSeparate(0x0302, 0x0303, 1, 0x0303, GL_FUNC_ADD, GL_FUNC_ADD)
                rl.begin_blend_mode(rl.BLEND_CUSTOM_SEPARATE)
                scene.draw_ui()
                rl.end_blend_mode()
                rl.end_texture_mode()
                w, h = ui_rt.texture.width, ui_rt.texture.height
                dw, dh = float(w) * ui_scale_in, float(h) * ui_scale_in
                # Composite ui_rt using premultiplied alpha (GL_ONE, GL_ONE_MINUS_SRC_ALPHA) so
                # translucent aero panels and additive glows match 100% normal direct-draw brightness!
                a_byte = int(255 * ui_alpha)
                C.rlSetBlendFactorsSeparate(GL_ONE, 0x0303, GL_ONE, 0x0303, GL_FUNC_ADD, GL_FUNC_ADD)
                rl.begin_blend_mode(rl.BLEND_CUSTOM_SEPARATE)
                rl.draw_texture_pro(
                    ui_rt.texture,
                    rl.Rectangle(0, 0, float(w), -float(h)),
                    rl.Rectangle((float(w) - dw) * 0.5, (float(h) - dh) * 0.5 + ui_slide_y, dw, dh),
                    rl.Vector2(0, 0),
                    0.0,
                    rl.Color(a_byte, a_byte, a_byte, a_byte),
                )
                rl.end_blend_mode()
            else:
                scene.draw_ui()
        self.scenes.draw_fade(self.assets, self.time)
        if self.shatter is not None and self.shatter.active:
            self.shatter.draw()
        if self.preloader is not None:
            self.preloader.draw_ui(self, dt)
        if self.show_fps:
            qtag = f"  {self.quality_preset.short_tag}"
            tags = f"{qtag}{('  RT' + ('/2' if self.rt_half_res else '')) if self.ray_tracing else ''}{'  HDR' if self.hdr else ''}{'  FXAA' if self.fxaa else ''}"
            rl.draw_text_ex(self.font, f"{rl.get_fps()} FPS{tags}",
                            rl.Vector2(10, rl.get_screen_height() - 26), 18, 1, rl.Color(120, 200, 220, 200))
        if self.screenshot_request:
            rl.rl_draw_render_batch_active()     # flush pending 2D draws, or they miss the capture
            img = rl.load_image_from_screen()
            rl.export_image(img, self.screenshot_request)
            rl.unload_image(img)
            self.screenshot_request = None
        rl.end_drawing()
        for hook in list(self.frame_hooks):
            hook(self, dt)

    def run(self, first: Optional[Scene] = None) -> None:
        from ..scenes.boot import BootScene

        if first is None:
            from ..scenes.main_menu import MainMenuScene

            first = MainMenuScene(self, intro=True)
        self.go(BootScene(self, first), instant=True)
        try:
            while not rl.window_should_close() and not self.quit_requested:
                self.frame(min(rl.get_frame_time(), 0.1))
        finally:
            self.shutdown()

    def shutdown(self) -> None:
        scene = self.scenes.current
        if scene is not None:
            try:
                scene.exit()
            except Exception:  # pragma: no cover
                log.exception("scene exit failed")
        if not getattr(self, "first_boot_setup", False):
            self.profile.save()
        self.shutdown_preload()
        if self._post_rt is not None:
            unload_post_target(self._post_rt)
            self._post_rt = None
        if self._post_hdr_rt is not None:
            unload_post_target(self._post_hdr_rt)
            self._post_hdr_rt = None
        for attr in ("_hdr_lit_rt", "_bloom_a", "_bloom_b", "_anam_a", "_anam_b"):
            t = getattr(self, attr, None)
            if t is not None:
                unload_hdr_color_target(t)
                setattr(self, attr, None)
        if self._rt_half is not None:
            rl.unload_render_texture(self._rt_half)
            self._rt_half = None
        if self._ui_rt is not None:
            rl.unload_render_texture(self._ui_rt)
            self._ui_rt = None
        if getattr(self, "_music_art_cache", None) is not None:
            self._music_art_cache.unload()
            self._music_art_cache = None
        if self.shatter is not None:
            self.shatter.unload()
            self.shatter = None
        if self.combat_assets is not None:
            self.combat_assets.unload()
            self.combat_assets = None
        self.assets.unload()
        self.fonts.unload()
        from ..combat import audio
        from ..music import bgm
        from ..render.rain_audio import rain_audio
        rain_audio.unload()
        bgm.unload()
        audio.shutdown()
        if rl.is_audio_device_ready():
            rl.close_audio_device()           # opened once at start (31)
        if getattr(self, "hdr_ctrl", None) is not None:
            self.hdr_ctrl.restore(hwnd=self._window_handle())
        rl.close_window()


__all__ = ["App", "draw_fullscreen_quad"]
