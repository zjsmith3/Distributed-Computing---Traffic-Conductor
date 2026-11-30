"""Traffic viewer — city street map with vehicles on road segments."""

import copy
import math
import random
import tkinter as tk
from tkinter import ttk

from config.config import load_network_file


def _with_ui_connector_road(network):
    """
    Add R31 for the city-map corner gap so every horizontal slot is a real road.
    UI-only — does not modify network.json / the live 30-road sim config.
    """
    network = copy.deepcopy(network)
    roads = network["roads"]
    if "R31" not in roads:
        roads["R31"] = {
            "host": "127.0.0.1",
            "port": 5031,
            "capacity": 8,
            "base_travel_ticks": 4,
            "connections": ["R15", "R27", "R30"],
        }
        for neighbor in ("R15", "R27", "R30"):
            if neighbor in roads and "R31" not in roads[neighbor]["connections"]:
                roads[neighbor]["connections"].append("R31")
    return network


VEHICLE_W = 14
VEHICLE_H = 8
PADDING = 56
ANIMATION_MS = 40
BASE_SPEED = 0.012
FAST_MULTIPLIER = 3.5

# Cars this many pixels apart (or closer) count as bumping / jammed.
CONTACT_PIXELS = 2

COLORS = {
    "bg": "#0f141c",
    "canvas": "#151c27",
    "block": "#1c2636",
    "panel": "#182131",
    "panel_alt": "#1e2a3d",
    "border": "#2a3648",
    "text": "#eef2f8",
    "muted": "#8b97ab",
    "accent": "#d4a84b",
    "road": "#4a5568",
    "road_jam": "#c47a20",
    "road_wreck": "#a33b45",
    "road_edge": "#2f3848",
    "lane": "#d4a84b",
    "road_label": "#b7c3d6",
    "junction": "#5c6b82",
    "vehicle": "#e8b84a",
    "vehicle_selected": "#ffd666",
    "vehicle_body": "#2a3142",
    "coord": "#d4a84b",
    "wreck": "#ef5b5b",
    "wreck_ink": "#2a1010",
    "jam": "#ffb040",
    "jam_ink": "#2a1a08",
    "play": "#3d9b6e",
}


def _random_incidents(roads):
    """Pick fresh wrecks and jam roads every launch."""
    ids = sorted(roads.keys())
    wreck_count = random.randint(2, 4)
    jam_count = random.randint(3, 5)
    wrecks = set(random.sample(ids, min(wreck_count, len(ids))))
    remaining = [road_id for road_id in ids if road_id not in wrecks]
    jams = set(random.sample(remaining, min(jam_count, len(remaining)))) if remaining else set()
    return wrecks, jams


def _build_demo_route(roads, start, wrecks, length=4):
    """Walk connections forward, skipping known wreck roads when possible."""
    route = [start]
    current = start
    for _ in range(length - 1):
        options = [
            road_id
            for road_id in roads[current].get("connections", [])
            if road_id in roads and road_id not in route and road_id not in wrecks
        ]
        if not options:
            options = [
                road_id
                for road_id in roads[current].get("connections", [])
                if road_id in roads and road_id not in route
            ]
        if not options:
            break
        current = options[0]
        route.append(current)
    return route


def _demo_vehicles(roads, jam_roads, wrecks):
    """Placeholder vehicles; jam roads get cars packed so they bump."""
    road_ids = sorted(roads.keys())
    vehicles = []
    next_id = 1

    def add_vehicle(road_id, progress):
        nonlocal next_id
        route = _build_demo_route(roads, road_id, wrecks)
        vehicles.append(
            {
                "id": next_id,
                "road": road_id,
                "origin": road_id,
                "destination": route[-1],
                "route": route,
                "progress": progress,
                "remaining_ticks": roads[road_id]["base_travel_ticks"],
                "reversing": False,
            }
        )
        next_id += 1

    for index, road_id in enumerate(road_ids):
        if road_id in jam_roads:
            continue
        add_vehicle(road_id, 0.28 + (index * 0.17) % 0.55)

    # Pack cars tightly so at least two are in contact on each jam road.
    for road_id in sorted(jam_roads):
        if road_id not in roads:
            continue
        add_vehicle(road_id, 0.42)
        add_vehicle(road_id, 0.46)
        add_vehicle(road_id, 0.50)

    return vehicles


def _demo_road_status(roads, wrecks):
    """Seed accident flags used by the map symbols."""
    return {
        road_id: {"accident_active": road_id in wrecks}
        for road_id in roads
    }


class TrafficConductorUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Traffic Conductor")
        self.root.minsize(920, 560)
        self.root.configure(bg=COLORS["bg"])

        self.network = _with_ui_connector_road(load_network_file())
        wrecks, jam_roads = _random_incidents(self.network["roads"])
        self.road_status = _demo_road_status(self.network["roads"], wrecks)
        self.vehicles = _demo_vehicles(self.network["roads"], jam_roads, wrecks)
        self._initial_vehicles = [dict(vehicle) for vehicle in self.vehicles]
        self._initial_road_status = {
            road_id: dict(status) for road_id, status in self.road_status.items()
        }
        self.selected_vehicle_id = None
        self.road_geometry = {}
        self.road_meta = {}
        self.junctions = []
        self.city_blocks = []
        self.connection_pairs = []
        self.road_thickness = 18
        self.vehicle_items = {}
        self.hint_label = None
        self.jam_value_label = None
        self.wreck_value_label = None
        self.playing = False
        self.speed_multiplier = 1.0
        self._anim_after_id = None

        self._build_layout()
        self._compute_road_geometry()
        self._draw_scene()
        self._show_overview()
        self._update_transport_buttons()
        self._schedule_frame()

    def _build_layout(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=COLORS["bg"])
        style.configure("Panel.TFrame", background=COLORS["panel"])
        style.configure("Controls.TFrame", background=COLORS["panel_alt"])
        style.configure(
            "Title.TLabel",
            background=COLORS["bg"],
            foreground=COLORS["text"],
            font=("Avenir Next", 22, "bold"),
        )
        style.configure(
            "Subtitle.TLabel",
            background=COLORS["bg"],
            foreground=COLORS["muted"],
            font=("Avenir Next", 11),
        )
        style.configure(
            "Heading.TLabel",
            background=COLORS["panel"],
            foreground=COLORS["text"],
            font=("Avenir Next", 14, "bold"),
        )
        style.configure(
            "Section.TLabel",
            background=COLORS["panel"],
            foreground=COLORS["accent"],
            font=("Avenir Next", 10, "bold"),
        )
        style.configure(
            "Body.TLabel",
            background=COLORS["panel"],
            foreground=COLORS["muted"],
            font=("Avenir Next", 11),
        )
        style.configure(
            "Value.TLabel",
            background=COLORS["panel"],
            foreground=COLORS["text"],
            font=("Menlo", 11),
        )
        style.configure(
            "Hint.TLabel",
            background=COLORS["panel"],
            foreground=COLORS["muted"],
            font=("Avenir Next", 10),
        )
        style.configure(
            "Status.TLabel",
            background=COLORS["panel_alt"],
            foreground=COLORS["muted"],
            font=("Avenir Next", 11),
        )
        style.configure(
            "Transport.TButton",
            font=("Avenir Next", 12, "bold"),
            padding=(16, 10),
            background=COLORS["panel"],
            foreground=COLORS["text"],
        )
        style.map(
            "Transport.TButton",
            background=[("disabled", COLORS["border"]), ("active", COLORS["border"])],
            foreground=[("disabled", COLORS["muted"])],
        )

        # Header
        header = ttk.Frame(self.root, style="TFrame")
        header.pack(fill="x", padx=20, pady=(16, 10))

        brand = ttk.Frame(header, style="TFrame")
        brand.pack(side="left")
        title_row = ttk.Frame(brand, style="TFrame")
        title_row.pack(anchor="w")
        tk.Label(
            title_row,
            text="●",
            fg=COLORS["accent"],
            bg=COLORS["bg"],
            font=("Avenir Next", 14),
        ).pack(side="left", padx=(0, 8))
        ttk.Label(title_row, text="Traffic Conductor", style="Title.TLabel").pack(side="left")
        ttk.Label(
            brand,
            text="Live network monitor",
            style="Subtitle.TLabel",
        ).pack(anchor="w", padx=(22, 0), pady=(2, 0))

        self.header_stats = ttk.Frame(header, style="TFrame")
        self.header_stats.pack(side="right")
        self.header_wreck_label = self._make_stat_chip(
            self.header_stats, "Wrecks", "0", COLORS["wreck"]
        )
        self.header_jam_label = self._make_stat_chip(
            self.header_stats, "Jams", "0", COLORS["jam"]
        )
        self.header_vehicle_label = self._make_stat_chip(
            self.header_stats, "Vehicles", "0", COLORS["accent"]
        )

        body = ttk.Frame(self.root, style="TFrame")
        body.pack(fill="both", expand=True, padx=20, pady=(0, 18))

        left = ttk.Frame(body, style="TFrame")
        left.pack(side="left", fill="both", expand=True, padx=(0, 14))

        map_shell = tk.Frame(left, bg=COLORS["border"], bd=0, highlightthickness=0)
        map_shell.pack(fill="both", expand=True)
        map_inner = tk.Frame(map_shell, bg=COLORS["canvas"], bd=0)
        map_inner.pack(fill="both", expand=True, padx=1, pady=1)

        self.canvas = tk.Canvas(
            map_inner,
            bg=COLORS["canvas"],
            highlightthickness=0,
            width=760,
            height=540,
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Button-1>", self._on_canvas_click)
        self.canvas.bind("<Configure>", self._on_canvas_resize)

        controls = ttk.Frame(left, style="Controls.TFrame")
        controls.pack(fill="x", pady=(10, 0))

        transport = ttk.Frame(controls, style="Controls.TFrame")
        transport.pack(side="left", padx=12, pady=10)

        self.reset_btn = ttk.Button(
            transport, text="Reset", style="Transport.TButton", command=self._on_reset, width=8
        )
        self.play_btn = ttk.Button(
            transport, text="Play", style="Transport.TButton", command=self._on_play, width=8
        )
        self.pause_btn = ttk.Button(
            transport, text="Pause", style="Transport.TButton", command=self._on_pause, width=8
        )
        self.fast_btn = ttk.Button(
            transport, text="Fast", style="Transport.TButton", command=self._on_fast_forward, width=8
        )
        self.random_btn = ttk.Button(
            transport, text="Random", style="Transport.TButton", command=self._on_randomize, width=8
        )
        self.reset_btn.pack(side="left", padx=(0, 6))
        self.play_btn.pack(side="left", padx=6)
        self.pause_btn.pack(side="left", padx=6)
        self.fast_btn.pack(side="left", padx=6)
        self.random_btn.pack(side="left", padx=6)

        self.status_label = ttk.Label(controls, text="Paused", style="Status.TLabel")
        self.status_label.pack(side="right", padx=16)

        # Sidebar
        side = tk.Frame(body, bg=COLORS["panel"], width=300, highlightthickness=1, highlightbackground=COLORS["border"])
        side.pack(side="right", fill="y")
        side.pack_propagate(False)

        inner = ttk.Frame(side, style="Panel.TFrame")
        inner.pack(fill="both", expand=True, padx=16, pady=16)

        self.detail_title = ttk.Label(inner, text="Network", style="Heading.TLabel")
        self.detail_title.pack(anchor="w")
        ttk.Label(
            inner,
            text="Overview of the active simulation",
            style="Hint.TLabel",
        ).pack(anchor="w", pady=(2, 12))

        self.detail_rows = ttk.Frame(inner, style="Panel.TFrame")
        self.detail_rows.pack(fill="both", expand=True)

        ttk.Separator(inner, orient="horizontal").pack(fill="x", pady=(12, 10))
        ttk.Label(inner, text="MAP KEY", style="Section.TLabel").pack(anchor="w", pady=(0, 8))
        self._build_sidebar_legend(inner)

        self.hint_label = ttk.Label(
            inner, text="Click a vehicle for route details.", style="Hint.TLabel"
        )
        self.hint_label.pack(anchor="w", pady=(14, 0))

    def _make_stat_chip(self, parent, label, value, accent):
        chip = tk.Frame(parent, bg=COLORS["panel"], highlightthickness=1, highlightbackground=COLORS["border"])
        chip.pack(side="right", padx=(8, 0))
        tk.Label(
            chip, text=label.upper(), fg=COLORS["muted"], bg=COLORS["panel"],
            font=("Avenir Next", 8, "bold"),
        ).pack(anchor="w", padx=12, pady=(8, 0))
        value_label = tk.Label(
            chip, text=value, fg=accent, bg=COLORS["panel"],
            font=("Menlo", 16, "bold"),
        )
        value_label.pack(anchor="w", padx=12, pady=(0, 8))
        return value_label

    def _build_sidebar_legend(self, parent):
        wreck_row = ttk.Frame(parent, style="Panel.TFrame")
        wreck_row.pack(fill="x", pady=3)
        tk.Label(
            wreck_row, text="▲", fg=COLORS["wreck"], bg=COLORS["panel"],
            font=("Avenir Next", 12, "bold"),
        ).pack(side="left")
        ttk.Label(wreck_row, text="  Wreck / accident", style="Body.TLabel").pack(side="left")

        jam_row = ttk.Frame(parent, style="Panel.TFrame")
        jam_row.pack(fill="x", pady=3)
        tk.Label(
            jam_row, text="☰", fg=COLORS["jam"], bg=COLORS["panel"],
            font=("Avenir Next", 12, "bold"),
        ).pack(side="left")
        ttk.Label(jam_row, text="  Traffic jam (cars bumping)", style="Body.TLabel").pack(side="left")

    def _clear_detail_rows(self):
        for child in self.detail_rows.winfo_children():
            child.destroy()
        self.jam_value_label = None
        self.wreck_value_label = None

    def _add_section_label(self, text):
        ttk.Label(self.detail_rows, text=text, style="Section.TLabel").pack(
            anchor="w", pady=(8, 4)
        )

    def _add_detail_row(self, label, value, emphasize=False):
        row = tk.Frame(self.detail_rows, bg=COLORS["panel_alt"], highlightthickness=0)
        row.pack(fill="x", pady=3)
        tk.Label(
            row,
            text=label,
            fg=COLORS["muted"],
            bg=COLORS["panel_alt"],
            font=("Avenir Next", 10),
            width=12,
            anchor="w",
        ).pack(side="left", padx=(10, 6), pady=8)
        value_label = tk.Label(
            row,
            text=str(value),
            fg=COLORS["accent"] if emphasize else COLORS["text"],
            bg=COLORS["panel_alt"],
            font=("Menlo", 10),
            wraplength=160,
            justify="left",
            anchor="w",
        )
        value_label.pack(side="left", fill="x", expand=True, padx=(0, 10), pady=8)
        return value_label

    def _refresh_header_stats(self):
        roads = self.network["roads"]
        wrecks = sum(1 for road_id in roads if self._has_wreck(road_id))
        jams = sum(1 for road_id in roads if self._is_jammed(road_id))
        self.header_wreck_label.configure(text=str(wrecks))
        self.header_jam_label.configure(text=str(jams))
        self.header_vehicle_label.configure(text=str(len(self.vehicles)))

    def _vehicle_counts(self):
        by_road = {}
        for vehicle in self.vehicles:
            by_road.setdefault(vehicle["road"], 0)
            by_road[vehicle["road"]] += 1
        return by_road

    def _road_occupancy(self, road_id):
        capacity = max(self.network["roads"][road_id]["capacity"], 1)
        count = self._vehicle_counts().get(road_id, 0)
        return count, capacity, count / capacity

    def _is_jammed(self, road_id):
        """True when at least two cars on this road are touching / bumping."""
        if road_id not in self.road_geometry:
            return False
        on_road = [v for v in self.vehicles if v["road"] == road_id]
        if len(on_road) < 2:
            return False

        x1, y1, x2, y2 = self._road_segment(road_id)
        length = math.hypot(x2 - x1, y2 - y1) or 1.0
        horizontal = abs(x2 - x1) >= abs(y2 - y1)
        car_span = VEHICLE_W if horizontal else VEHICLE_H
        # Match _point_on_segment inset so spacing is in canvas pixels.
        positions = sorted(0.12 + 0.76 * v["progress"] for v in on_road)
        for index in range(len(positions) - 1):
            gap = (positions[index + 1] - positions[index]) * length
            if gap <= car_span + CONTACT_PIXELS:
                return True
        return False

    def _has_wreck(self, road_id):
        return bool(self.road_status.get(road_id, {}).get("accident_active"))

    def _show_overview(self):
        self.selected_vehicle_id = None
        self.detail_title.configure(text="Network")
        self._clear_detail_rows()

        coordinator = self.network["coordinator"]
        roads = self.network["roads"]
        wrecks = sorted(road_id for road_id in roads if self._has_wreck(road_id))
        jams = sorted(road_id for road_id in roads if self._is_jammed(road_id))

        self._add_section_label("STATUS")
        self._add_detail_row("Roads", len(roads))
        self._add_detail_row(
            "Coordinator",
            f"{coordinator['host']}:{coordinator['port']}",
        )

        self._add_section_label("INCIDENTS")
        self.wreck_value_label = self._add_detail_row(
            "Wrecks", ", ".join(wrecks) if wrecks else "None", emphasize=bool(wrecks)
        )
        self.jam_value_label = self._add_detail_row(
            "Jams", ", ".join(jams) if jams else "None", emphasize=bool(jams)
        )

        self._refresh_header_stats()
        self._redraw_selection()

    def _refresh_incident_labels(self):
        """Keep sidebar Jams/Wrecks in sync while cars move."""
        if self.selected_vehicle_id is not None:
            return

        roads = self.network["roads"]
        wrecks = sorted(road_id for road_id in roads if self._has_wreck(road_id))
        jams = sorted(road_id for road_id in roads if self._is_jammed(road_id))

        if self.jam_value_label is not None and self.jam_value_label.winfo_exists():
            self.jam_value_label.configure(
                text=", ".join(jams) if jams else "None",
                fg=COLORS["accent"] if jams else COLORS["text"],
            )
        if self.wreck_value_label is not None and self.wreck_value_label.winfo_exists():
            self.wreck_value_label.configure(
                text=", ".join(wrecks) if wrecks else "None",
                fg=COLORS["accent"] if wrecks else COLORS["text"],
            )

    def _show_vehicle(self, vehicle_id):
        vehicle = next(v for v in self.vehicles if v["id"] == vehicle_id)
        road_id = vehicle["road"]
        count, capacity, ratio = self._road_occupancy(road_id)
        self.selected_vehicle_id = vehicle_id

        self.detail_title.configure(text=f"Vehicle {vehicle_id}")
        self._clear_detail_rows()

        self._add_section_label("TRIP")
        self._add_detail_row("On road", road_id, emphasize=True)
        self._add_detail_row("Origin", vehicle["origin"])
        self._add_detail_row("Destination", vehicle["destination"])
        self._add_detail_row("Route", " → ".join(vehicle["route"]))

        self._add_section_label("CONDITIONS")
        self._add_detail_row("Occupancy", f"{count}/{capacity}")
        self._add_detail_row("Ticks left", vehicle["remaining_ticks"])
        self._add_detail_row(
            "Wreck",
            "Yes — turning around" if self._has_wreck(road_id) else "No",
            emphasize=self._has_wreck(road_id),
        )
        self._add_detail_row(
            "Jam",
            "Yes — cars bumping" if self._is_jammed(road_id) else "No",
            emphasize=self._is_jammed(road_id),
        )

        self._refresh_header_stats()
        self._redraw_selection()

    def _connection_pairs(self, roads):
        pairs = set()
        for road_id, info in roads.items():
            for other in info.get("connections", []):
                if other in roads and other != road_id:
                    pairs.add(tuple(sorted((road_id, other))))
        return sorted(pairs)

    def _city_street_plan(self, width, height):
        """
        5 vertical streets layout:
          - R01-R15 + R31 horizontal avenues (4 rows × 4 segments, no gaps)
          - R16-R30 vertical streets (5 cols × 3 segments)
        """
        xs = [PADDING + i * (width - 2 * PADDING) / 4 for i in range(5)]
        ys = [PADDING + i * (height - 2 * PADDING) / 3 for i in range(4)]

        geometry = {}
        meta = {}
        junctions = {(x, y) for x in xs for y in ys}

        # Bottom-right slot is R31 so the circled gap is a real traversable road.
        h_ids = [f"R{i:02d}" for i in range(1, 16)] + ["R31"]
        index = 0
        for row in range(4):
            for col in range(4):
                road_id = h_ids[index]
                index += 1
                geometry[road_id] = {
                    "x1": xs[col],
                    "y1": ys[row],
                    "x2": xs[col + 1],
                    "y2": ys[row],
                }
                meta[road_id] = {"orient": "h", "row": row, "col": col}

        v_ids = [f"R{i:02d}" for i in range(16, 31)]
        index = 0
        for col in range(5):
            for row in range(3):
                road_id = v_ids[index]
                index += 1
                geometry[road_id] = {
                    "x1": xs[col],
                    "y1": ys[row],
                    "x2": xs[col],
                    "y2": ys[row + 1],
                }
                meta[road_id] = {"orient": "v", "row": row, "col": col}

        blocks = []
        for row in range(3):
            for col in range(4):
                blocks.append((xs[col], ys[row], xs[col + 1], ys[row + 1]))

        return geometry, meta, sorted(junctions), blocks

    def _compute_road_geometry(self):
        roads = self.network["roads"]
        width = max(self.canvas.winfo_width(), 760)
        height = max(self.canvas.winfo_height(), 560)
        self.connection_pairs = self._connection_pairs(roads)
        self.road_geometry = {}
        self.road_meta = {}
        self.junctions = []
        self.city_blocks = []

        if set(roads) == {"A", "B", "C"}:
            left = width * 0.28
            top = height * 0.12
            corner_y = height * 0.58
            right = width * 0.78
            bottom = height * 0.88
            self.road_thickness = 56
            half = self.road_thickness / 2
            self.road_geometry = {
                "A": {"x1": left, "y1": top, "x2": left, "y2": corner_y + half},
                "B": {"x1": left - half, "y1": corner_y, "x2": right + half, "y2": corner_y},
                "C": {"x1": right, "y1": corner_y - half, "x2": right, "y2": bottom},
            }
            self.junctions = [
                (left, corner_y),
                (right, corner_y),
            ]
            return

        self.road_thickness = max(14, min(22, min(width, height) * 0.028))
        geometry, meta, junctions, blocks = self._city_street_plan(width, height)
        for road_id, geom in geometry.items():
            if road_id in roads:
                self.road_geometry[road_id] = geom
                self.road_meta[road_id] = meta[road_id]
        self.junctions = junctions
        self.city_blocks = blocks

    def _road_segment(self, road_id):
        geom = self.road_geometry[road_id]
        return geom["x1"], geom["y1"], geom["x2"], geom["y2"]

    def _point_on_segment(self, x1, y1, x2, y2, progress):
        t = 0.12 + 0.76 * progress
        return (x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)

    def _road_block_rect(self, x1, y1, x2, y2):
        half = self.road_thickness / 2
        if abs(x2 - x1) >= abs(y2 - y1):
            return min(x1, x2), y1 - half, max(x1, x2), y1 + half
        return x1 - half, min(y1, y2), x1 + half, max(y1, y2)

    def _draw_lane_dashes(self, x1, y1, x2, y2):
        length = math.hypot(x2 - x1, y2 - y1) or 1.0
        ux, uy = (x2 - x1) / length, (y2 - y1) / length
        dash, gap = 8, 7
        pos = 6.0
        while pos + dash < length - 4:
            sx = x1 + ux * pos
            sy = y1 + uy * pos
            ex = x1 + ux * (pos + dash)
            ey = y1 + uy * (pos + dash)
            self.canvas.create_line(
                sx, sy, ex, ey,
                fill=COLORS["lane"],
                width=1,
                tags=("lane",),
            )
            pos += dash + gap

    def _road_fill(self, road_id):
        if self._has_wreck(road_id):
            return COLORS["road_wreck"]
        if self._is_jammed(road_id):
            return COLORS["road_jam"]
        return COLORS["road"]

    def _symbol_anchor(self, road_id):
        x1, y1, x2, y2 = self._road_segment(road_id)
        return (x1 + x2) / 2, (y1 + y2) / 2

    def _draw_wreck_symbol(self, road_id):
        """Red warning triangle — accident / wreck on this road."""
        cx, cy = self._symbol_anchor(road_id)
        size = 11
        points = [cx, cy - size, cx + size, cy + size * 0.75, cx - size, cy + size * 0.75]
        self.canvas.create_polygon(
            points,
            fill=COLORS["wreck"],
            outline=COLORS["wreck_ink"],
            width=1,
            tags=("symbol", "wreck", road_id),
        )
        self.canvas.create_text(
            cx,
            cy + 1,
            text="!",
            fill=COLORS["wreck_ink"],
            font=("Helvetica", 10, "bold"),
            tags=("symbol", "wreck", road_id),
        )

    def _draw_jam_symbol(self, road_id):
        """Orange stacked bars — traffic jam / heavy congestion."""
        cx, cy = self._symbol_anchor(road_id)
        # Offset slightly if a wreck is also on this road.
        if self._has_wreck(road_id):
            cx += 16
        width, height, gap = 16, 3, 2
        top = cy - (3 * height + 2 * gap) / 2
        for index in range(3):
            y = top + index * (height + gap)
            self.canvas.create_rectangle(
                cx - width / 2,
                y,
                cx + width / 2,
                y + height,
                fill=COLORS["jam"],
                outline=COLORS["jam_ink"],
                width=1,
                tags=("symbol", "jam", road_id),
            )

    def _draw_scene(self):
        self.canvas.delete("all")
        self.vehicle_items = {}

        # City blocks behind the street network.
        inset = self.road_thickness * 0.45
        for left, top, right, bottom in self.city_blocks:
            if right - left > inset * 2 and bottom - top > inset * 2:
                self.canvas.create_rectangle(
                    left + inset,
                    top + inset,
                    right - inset,
                    bottom - inset,
                    fill=COLORS["block"],
                    outline="",
                    tags=("block",),
                )

        # Asphalt streets — tinted when jammed or wrecked.
        for road_id in sorted(self.road_geometry):
            x1, y1, x2, y2 = self._road_segment(road_id)
            left, top, right, bottom = self._road_block_rect(x1, y1, x2, y2)
            self.canvas.create_rectangle(
                left, top, right, bottom,
                fill=self._road_fill(road_id),
                outline=COLORS["road_edge"],
                width=1,
                tags=("path", road_id),
            )
            self._draw_lane_dashes(x1, y1, x2, y2)

            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            if abs(x2 - x1) >= abs(y2 - y1):
                label_x, label_y = mx, top - 9
            else:
                label_x, label_y = left - 14, my
            self.canvas.create_text(
                label_x,
                label_y,
                text=road_id,
                fill=COLORS["road_label"],
                font=("Helvetica", 8, "bold"),
                tags=("path", road_id),
            )

        # Intersections where streets cross.
        radius = self.road_thickness * 0.55
        for x, y in self.junctions:
            self.canvas.create_rectangle(
                x - radius,
                y - radius,
                x + radius,
                y + radius,
                fill=COLORS["junction"],
                outline=COLORS["road_edge"],
                width=1,
                tags=("junction",),
            )

        for vehicle in self.vehicles:
            if vehicle["road"] in self.road_geometry:
                self._draw_vehicle(vehicle)

        for road_id in sorted(self.road_geometry):
            if self._is_jammed(road_id):
                self._draw_jam_symbol(road_id)
            if self._has_wreck(road_id):
                self._draw_wreck_symbol(road_id)

        self._refresh_header_stats()

    def _draw_vehicle(self, vehicle):
        x1, y1, x2, y2 = self._road_segment(vehicle["road"])
        x, y = self._point_on_segment(x1, y1, x2, y2, vehicle["progress"])
        angle = math.atan2(y2 - y1, x2 - x1)
        selected = vehicle["id"] == self.selected_vehicle_id
        fill = COLORS["vehicle_selected"] if selected else COLORS["vehicle"]
        tag = f"vehicle-{vehicle['id']}"

        hw, hh = VEHICLE_W / 2, VEHICLE_H / 2
        corners = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
        cos_a, sin_a = math.cos(angle), math.sin(angle)
        points = []
        for cx, cy in corners:
            rx = cx * cos_a - cy * sin_a
            ry = cx * sin_a + cy * cos_a
            points.extend([x + rx, y + ry])

        body = self.canvas.create_polygon(
            points,
            fill=fill,
            outline=COLORS["vehicle_body"],
            width=1,
            tags=("vehicle", tag),
        )
        label = self.canvas.create_text(
            x,
            y,
            text=str(vehicle["id"]),
            fill=COLORS["vehicle_body"],
            font=("Helvetica", 6, "bold"),
            tags=("vehicle", tag),
        )
        self.vehicle_items[vehicle["id"]] = (body, label)

    def _redraw_selection(self):
        for vehicle_id, (body, _label) in self.vehicle_items.items():
            fill = (
                COLORS["vehicle_selected"]
                if vehicle_id == self.selected_vehicle_id
                else COLORS["vehicle"]
            )
            self.canvas.itemconfigure(body, fill=fill)

    def _on_canvas_click(self, event):
        items = self.canvas.find_overlapping(
            event.x - 2, event.y - 2, event.x + 2, event.y + 2
        )
        for item in items:
            tags = self.canvas.gettags(item)
            if "vehicle" in tags:
                for tag in tags:
                    if tag.startswith("vehicle-"):
                        self._show_vehicle(int(tag.split("-", 1)[1]))
                        return
        self._show_overview()

    def _on_canvas_resize(self, _event):
        self._compute_road_geometry()
        self._draw_scene()
        self._redraw_selection()

    def _wreck_ahead(self, vehicle):
        route = vehicle["route"]
        try:
            index = route.index(vehicle["road"])
        except ValueError:
            return False
        return any(self._has_wreck(road_id) for road_id in route[index + 1 :])

    def _turn_around(self, vehicle):
        """Reverse route and travel direction when a wreck blocks the path."""
        vehicle["route"] = list(reversed(vehicle["route"]))
        vehicle["progress"] = max(0.0, min(1.0, 1.0 - vehicle["progress"]))
        if vehicle["route"]:
            vehicle["origin"] = vehicle["route"][0]
            vehicle["destination"] = vehicle["route"][-1]
        vehicle["reversing"] = True

    def _safe_next_road(self, vehicle):
        route = vehicle["route"]
        try:
            index = route.index(vehicle["road"])
        except ValueError:
            index = 0

        candidates = []
        if index + 1 < len(route):
            candidates.append(route[index + 1])
        # Prefer a non-wreck connection if the planned next road is blocked.
        connections = self.network["roads"][vehicle["road"]].get("connections", [])
        candidates.extend(connections)
        if route:
            candidates.append(route[0])

        for road_id in candidates:
            if (
                road_id in self.road_geometry
                and road_id != vehicle["road"]
                and not self._has_wreck(road_id)
            ):
                return road_id
        return None

    def _advance_vehicle(self, vehicle):
        # Turn around if a wreck is on this road or waiting ahead on the route.
        if self._has_wreck(vehicle["road"]) or self._wreck_ahead(vehicle):
            if not vehicle.get("reversing"):
                self._turn_around(vehicle)
        elif vehicle.get("reversing"):
            vehicle["reversing"] = False

        ticks = max(vehicle["remaining_ticks"], 1)
        if self._has_wreck(vehicle["road"]):
            ticks *= 2
        elif self._is_jammed(vehicle["road"]):
            ticks *= 1.5
        vehicle["progress"] += (BASE_SPEED * self.speed_multiplier) / ticks
        if vehicle["progress"] < 1.0:
            return

        next_road = self._safe_next_road(vehicle)
        if next_road is None:
            # Nowhere safe forward — reverse and keep moving back.
            self._turn_around(vehicle)
            vehicle["progress"] = 0.0
            return

        vehicle["progress"] = 0.0
        vehicle["road"] = next_road
        vehicle["remaining_ticks"] = self.network["roads"][next_road]["base_travel_ticks"]
        # Keep the route coherent with the road we actually took.
        if next_road not in vehicle["route"]:
            vehicle["route"].append(next_road)
            vehicle["destination"] = next_road

    def _on_reset(self):
        self.playing = False
        self.speed_multiplier = 1.0
        self.vehicles = [dict(vehicle) for vehicle in self._initial_vehicles]
        self.road_status = {
            road_id: dict(status) for road_id, status in self._initial_road_status.items()
        }
        self.selected_vehicle_id = None
        self._draw_scene()
        self._show_overview()
        self._update_transport_buttons()

    def _on_randomize(self):
        """Reshuffle car positions and wreck locations."""
        wrecks, jam_roads = _random_incidents(self.network["roads"])
        self.road_status = _demo_road_status(self.network["roads"], wrecks)
        self.vehicles = _demo_vehicles(self.network["roads"], jam_roads, wrecks)
        self._initial_vehicles = [dict(vehicle) for vehicle in self.vehicles]
        self._initial_road_status = {
            road_id: dict(status) for road_id, status in self.road_status.items()
        }
        self.selected_vehicle_id = None
        self.playing = False
        self.speed_multiplier = 1.0
        self._draw_scene()
        self._show_overview()
        self._update_transport_buttons()

    def _update_transport_buttons(self):
        if self.playing:
            self.play_btn.state(["disabled"])
            self.pause_btn.state(["!disabled"])
            if self.speed_multiplier > 1.0:
                self.status_label.configure(text="● Fast forward", foreground=COLORS["accent"])
                self.fast_btn.configure(text="1x")
            else:
                self.status_label.configure(text="● Playing", foreground=COLORS["play"])
                self.fast_btn.configure(text="Fast")
        else:
            self.play_btn.state(["!disabled"])
            self.pause_btn.state(["disabled"])
            self.fast_btn.configure(text="Fast")
            self.status_label.configure(text="○ Paused", foreground=COLORS["muted"])

    def _on_play(self):
        self.playing = True
        self.speed_multiplier = 1.0
        self._update_transport_buttons()

    def _on_pause(self):
        self.playing = False
        self.speed_multiplier = 1.0
        self._update_transport_buttons()

    def _on_fast_forward(self):
        if self.speed_multiplier > 1.0:
            self.speed_multiplier = 1.0
        else:
            self.speed_multiplier = FAST_MULTIPLIER
            self.playing = True
        self._update_transport_buttons()

    def _schedule_frame(self):
        self._anim_after_id = self.root.after(ANIMATION_MS, self._animate)

    def _animate(self):
        if self.playing:
            for vehicle in self.vehicles:
                self._advance_vehicle(vehicle)
            self._draw_scene()
            self._redraw_selection()
            self._refresh_incident_labels()
        self._schedule_frame()


def run():
    root = tk.Tk()
    TrafficConductorUI(root)
    root.mainloop()
