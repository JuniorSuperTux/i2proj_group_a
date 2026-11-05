"""
Start-Lobby (Host) and Join-Lobby (Client) screens for XIANQI: CHAOS.
Implements real LAN UDP discovery beacon broadcasting (port 9999)
and direct PyENet lobby connections, plus instant Solo Debug board entry.
"""

import math
import time
from typing import Optional, Tuple, Dict, List
import pyray as pr

from src.ui import ScreenState
from src.ui.draw_utils import (
    draw_glass_panel, draw_neon_button, draw_section_line, is_hovered,
    CRIMSON, CYAN, VIOLET, GOLD, NEON_GREEN, TEXT_WHITE, TEXT_MUTED, BORDER_BRIGHT,
)
from src.ui.font_loader import draw_text_clean, measure_text_dim
from src.ui.void_background import VoidBackground
from src.network.lan_discovery import LanBeaconBroadcaster, LanDiscoveryListener, get_local_ip
from src.network.net_manager import NetworkManager


class StartLobbyPage:
    """Host page – broadcasts LAN discovery beacon on port 9999, accepts client ENet connections."""

    def __init__(self, sw: int, sh: int, void_bg: VoidBackground,
                 font: Optional[pr.Font] = None):
        self.sw, self.sh = sw, sh
        self.void_bg = void_bg
        self.font = font
        self.time = 0.0

        self.lobby_name = "Obsidian Garrison"
        self.port = 8888
        self.local_ip = get_local_ip()

        self.broadcaster: Optional[LanBeaconBroadcaster] = None
        self.net_manager: Optional[NetworkManager] = None
        self.is_active = False

    def on_enter(self):
        """Starts broadcaster and network host."""
        self.is_active = True
        self.broadcaster = LanBeaconBroadcaster(self.lobby_name, self.port)
        self.net_manager = NetworkManager(is_host=True, port=self.port)

    def on_exit(self):
        """Shuts down sockets cleanly."""
        self.is_active = False
        if self.broadcaster:
            self.broadcaster.close()
            self.broadcaster = None
        # Note: net_manager may be handed over to BoardPhase, so do not close if handed over

    def update(self, dt: float) -> None:
        self.time += dt
        self.void_bg.update(dt)

        if not self.is_active:
            self.on_enter()

        if self.net_manager:
            self.net_manager.update()

        player_count = (len(self.net_manager.connected_peers) + 1) if self.net_manager else 1
        if self.broadcaster:
            self.broadcaster.update(player_count=player_count)

    def draw(self) -> Tuple[Optional[ScreenState], Optional[NetworkManager]]:
        sw, sh = self.sw, self.sh
        self.void_bg.draw(self.font)

        panel_w = min(660, sw - 40)
        panel_h = 470
        px = (sw - panel_w) // 2
        py = (sh - panel_h) // 2
        draw_glass_panel(px, py, panel_w, panel_h)

        # 1. Title
        title = "HOST LOBBY"
        draw_text_clean(self.font, title, px + 30, py + 24, 30.0, CRIMSON, shadow=True)
        draw_section_line(px + 30, py + 64, panel_w - 60, CRIMSON)

        # 2. Lobby info card
        card_x = px + 30
        card_y = py + 80
        card_w = panel_w - 60
        card_h = 160
        pr.draw_rectangle(card_x, card_y, card_w, card_h, pr.Color(12, 14, 22, 230))
        pr.draw_rectangle_lines_ex(pr.Rectangle(card_x, card_y, card_w, card_h), 1, pr.Color(45, 55, 80, 200))

        # Lobby Name
        draw_text_clean(self.font, f"Lobby Name:  {self.lobby_name}", card_x + 20, card_y + 16, 18.0, TEXT_WHITE)

        # IP and Port
        draw_text_clean(self.font, f"Host Address:  {self.local_ip}:{self.port}", card_x + 20, card_y + 48, 17.0, CYAN)

        # Broadcasting status with pulsing green light
        pulse_alpha = int(170 + 85 * math.sin(self.time * 4.0))
        pr.draw_circle(card_x + 26, card_y + 88, 5, pr.Color(0, 255, 128, pulse_alpha))
        draw_text_clean(self.font, "Broadcasting LAN beacon on port 9999", card_x + 40, card_y + 80, 15.0, pr.Color(0, 255, 128, 255))

        # Players status
        connected_count = len(self.net_manager.connected_peers) if self.net_manager else 0
        total_players = connected_count + 1

        if connected_count > 0:
            status_text = f"Players:  {total_players} / 2  —  CHALLENGER READY!"
            status_col = NEON_GREEN
        else:
            status_text = f"Players:  1 / 2  —  Waiting for peer on local LAN..."
            status_col = TEXT_MUTED

        draw_text_clean(self.font, status_text, card_x + 20, card_y + 116, 16.0, status_col)

        # 3. Action Buttons
        btn_y = py + 260
        btn_w = (panel_w - 76) // 2
        btn_h = 50

        # Start Online Match button
        btn_start_x = px + 30
        start_label = "START 2P GAME" if connected_count > 0 else "START ONLINE"
        hov_start = is_hovered(btn_start_x, btn_y, btn_w, btn_h)
        draw_neon_button(btn_start_x, btn_y, btn_w, btn_h, start_label, 17, CRIMSON, hov_start, self.font)

        # Solo Debug button (Always available for testing!)
        btn_debug_x = btn_start_x + btn_w + 16
        hov_debug = is_hovered(btn_debug_x, btn_y, btn_w, btn_h)
        draw_neon_button(btn_debug_x, btn_y, btn_w, btn_h, "⚔ SOLO DEBUG", 17, GOLD, hov_debug, self.font)

        # Direct Start Hint
        draw_text_clean(self.font, "Tip: You can start in Solo Debug mode without waiting for a second player.",
                        px + 30, btn_y + btn_h + 16, 14.0, TEXT_MUTED)

        # Back button
        back_w = panel_w - 60
        back_h = 42
        back_y = py + panel_h - 60
        hov_back = is_hovered(px + 30, back_y, back_w, back_h)
        draw_neon_button(px + 30, back_y, back_w, back_h, "← BACK TO MENU", 16, VIOLET, hov_back, self.font)

        # 4. Inputs
        if (hov_start and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT)) or pr.is_key_pressed(pr.KEY_ENTER):
            # Transition to Board Phase with host network manager
            net = self.net_manager
            self.on_exit()
            return ScreenState.BOARD_PHASE, net

        if hov_debug and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT):
            # Transition to Solo Debug (net=None)
            self.on_exit()
            if self.net_manager:
                self.net_manager.close()
                self.net_manager = None
            return ScreenState.BOARD_PHASE, None

        if (hov_back and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT)) or pr.is_key_pressed(pr.KEY_ESCAPE):
            self.on_exit()
            if self.net_manager:
                self.net_manager.close()
                self.net_manager = None
            return ScreenState.FRONT_PAGE, None

        return None, None


class JoinLobbyPage:
    """Client page – listens for UDP broadcasts on port 9999, displays live lobby cards, connects via ENet."""

    def __init__(self, sw: int, sh: int, void_bg: VoidBackground,
                 font: Optional[pr.Font] = None):
        self.sw, self.sh = sw, sh
        self.void_bg = void_bg
        self.font = font
        self.time = 0.0

        self.listener: Optional[LanDiscoveryListener] = None
        self.net_manager: Optional[NetworkManager] = None
        self.connecting_ip: Optional[str] = None
        self.connecting_port: int = 8888
        self.is_active = False

    def on_enter(self):
        self.is_active = True
        self.listener = LanDiscoveryListener(listen_port=9999)

    def on_exit(self):
        self.is_active = False
        if self.listener:
            self.listener.close()
            self.listener = None

    def update(self, dt: float) -> Optional[Tuple[ScreenState, NetworkManager]]:
        self.time += dt
        self.void_bg.update(dt)

        if not self.is_active:
            self.on_enter()

        if self.listener:
            self.listener.poll()

        # If connecting, service client network
        if self.net_manager:
            self.net_manager.update()
            if self.net_manager.is_connected:
                # Connected successfully! Hand over network manager to Board Phase
                net = self.net_manager
                self.net_manager = None
                self.on_exit()
                return ScreenState.BOARD_PHASE, net

        return None

    def draw(self) -> Tuple[Optional[ScreenState], Optional[NetworkManager]]:
        sw, sh = self.sw, self.sh
        self.void_bg.draw(self.font)

        panel_w = min(720, sw - 40)
        panel_h = 510
        px = (sw - panel_w) // 2
        py = (sh - panel_h) // 2
        draw_glass_panel(px, py, panel_w, panel_h)

        # 1. Title
        title = "JOIN LOBBY"
        draw_text_clean(self.font, title, px + 30, py + 22, 28.0, CYAN, shadow=True)
        draw_section_line(px + 30, py + 60, panel_w - 60, CYAN)

        # 2. Scanning status indicator
        radar_alpha = int(160 + 95 * math.sin(self.time * 3.5))
        pr.draw_circle(px + 40, py + 84, 5, pr.Color(0, 229, 255, radar_alpha))
        draw_text_clean(self.font, "Scanning local LAN on port 9999 for active hosts...",
                        px + 54, py + 76, 15.0, pr.Color(0, 229, 255, 230))

        # 3. Discovered lobbies list
        lobbies = self.listener.discovered_lobbies if self.listener else {}
        card_start_y = py + 106
        card_h = 56
        card_gap = 10
        card_w = panel_w - 60

        selected_host_to_connect = None

        if not lobbies:
            # Placeholder box
            pr.draw_rectangle(px + 30, card_start_y, card_w, 120, pr.Color(12, 14, 22, 220))
            pr.draw_rectangle_lines_ex(pr.Rectangle(px + 30, card_start_y, card_w, 120), 1, pr.Color(40, 50, 70, 180))

            draw_text_clean(self.font, "No LAN hosts detected yet.", px + card_w // 2 - 80, card_start_y + 35, 17.0, TEXT_MUTED)
            draw_text_clean(self.font, "Start 'CREATE LOBBY' on another instance or machine to discover it here.",
                            px + card_w // 2 - 200, card_start_y + 65, 14.0, pr.Color(100, 120, 150, 220))
        else:
            for i, (key, info) in enumerate(list(lobbies.items())[:4]):
                cy = card_start_y + i * (card_h + card_gap)
                hov = is_hovered(px + 30, cy, card_w, card_h)

                fill = pr.Color(20, 35, 55, 240) if hov else pr.Color(12, 18, 28, 220)
                border = CYAN if hov else pr.Color(50, 80, 120, 220)

                pr.draw_rectangle(px + 30, cy, card_w, card_h, fill)
                pr.draw_rectangle_lines_ex(pr.Rectangle(px + 30, cy, card_w, card_h), 2 if hov else 1, border)

                # Info columns
                draw_text_clean(self.font, info["name"], px + 48, cy + 18, 17.0, TEXT_WHITE)
                draw_text_clean(self.font, f"{info['ip']}:{info['port']}", px + 260, cy + 18, 16.0, CYAN)
                draw_text_clean(self.font, f"Ping: ~{info['ping']}ms", px + 440, cy + 18, 15.0, TEXT_MUTED)

                # Connect button on right
                cbtn_w = 90
                cbtn_h = 36
                cbtn_x = px + 30 + card_w - cbtn_w - 12
                cbtn_y = cy + 10
                cbtn_hov = is_hovered(cbtn_x, cbtn_y, cbtn_w, cbtn_h)
                draw_neon_button(cbtn_x, cbtn_y, cbtn_w, cbtn_h, "JOIN", 15, CYAN, cbtn_hov or hov, self.font)

                if (hov and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT)) or (cbtn_hov and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT)):
                    selected_host_to_connect = (info["ip"], info["port"])

        # 4. Direct Connect & Solo Debug Options
        opt_y = py + 310
        draw_section_line(px + 30, opt_y, panel_w - 60, pr.Color(50, 60, 80, 200))

        # Direct loopback connect button
        btn_w = (panel_w - 76) // 2
        btn_h = 46
        btn_loop_x = px + 30
        hov_loop = is_hovered(btn_loop_x, opt_y + 16, btn_w, btn_h)
        draw_neon_button(btn_loop_x, opt_y + 16, btn_w, btn_h, "CONNECT 127.0.0.1", 16, CYAN, hov_loop, self.font)

        # Solo debug button
        btn_debug_x = btn_loop_x + btn_w + 16
        hov_debug = is_hovered(btn_debug_x, opt_y + 16, btn_w, btn_h)
        draw_neon_button(btn_debug_x, opt_y + 16, btn_w, btn_h, "⚔ SOLO DEBUG", 16, GOLD, hov_debug, self.font)

        # Connecting status text if in progress
        if self.connecting_ip:
            conn_msg = f"Connecting to {self.connecting_ip}:{self.connecting_port}..."
            draw_text_clean(self.font, conn_msg, px + 30, opt_y + 74, 15.0, GOLD)

        # Back button
        back_w = panel_w - 60
        back_h = 42
        back_y = py + panel_h - 56
        hov_back = is_hovered(px + 30, back_y, back_w, back_h)
        draw_neon_button(px + 30, back_y, back_w, back_h, "← BACK TO MENU", 16, VIOLET, hov_back, self.font)

        # 5. Handle user clicks
        if selected_host_to_connect:
            self.connecting_ip, self.connecting_port = selected_host_to_connect
            self.net_manager = NetworkManager(is_host=False, host_ip=self.connecting_ip, port=self.connecting_port)

        if hov_loop and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT):
            self.connecting_ip = "127.0.0.1"
            self.connecting_port = 8888
            self.net_manager = NetworkManager(is_host=False, host_ip="127.0.0.1", port=8888)

        if hov_debug and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT):
            self.on_exit()
            return ScreenState.BOARD_PHASE, None

        if (hov_back and pr.is_mouse_button_pressed(pr.MOUSE_BUTTON_LEFT)) or pr.is_key_pressed(pr.KEY_ESCAPE):
            self.on_exit()
            if self.net_manager:
                self.net_manager.close()
                self.net_manager = None
            return ScreenState.FRONT_PAGE, None

        return None, None
