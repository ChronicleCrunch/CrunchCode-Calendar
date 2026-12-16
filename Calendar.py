from __future__ import annotations

import http.server
import json
import os
import socketserver
import struct
import threading
import webbrowser
import zlib
from pathlib import Path

BIND_HOST: str = "0.0.0.0"
LOCAL_HOST: str = "127.0.0.1"
PORT: int = int(os.environ.get("PORT", "8765"))
FIREBASE_DB_URL: str = os.environ.get(
    "FIREBASE_DB_URL",
    "https://crunchcode-calendar-eb393-default-rtdb.europe-west1.firebasedatabase.app",
).strip().rstrip("/")
FIREBASE_WEB_API_KEY: str = os.environ.get(
    "FIREBASE_WEB_API_KEY",
    "AIzaSyCFnIUmOW0Bf1NYp1QRzMeNClX33Mpo0ds",
).strip()
STORAGE_KEY: str = "crunchcode_calendar_profile_v1"
THEME_KEY: str = "crunchcode_calendar_theme"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def write_cc_icon_png(target_path: Path, size: int) -> None:
    """Generate a fallback brand-colored 'CC' app icon PNG using the Python standard library."""
    bg_dark = (24, 24, 27, 255)
    card_orange = (249, 115, 22, 255)
    fg_white = (255, 255, 255, 255)

    pad = max(2, size // 8)
    radius = max(4, size // 5)
    glyph_c = ("01110", "10001", "10000", "10000", "10000", "10001", "01110")
    gw, gh = len(glyph_c[0]), len(glyph_c)

    gap = max(1, size // 32)
    cell = max(1, (size - 2 * pad - gap) // (gw * 2))
    gap_cells = (gap + cell - 1) // cell
    total_w = (gw * 2 + gap_cells) * cell
    total_h = gh * cell
    start_x = (size - total_w) // 2
    start_y = (size - total_h) // 2

    rows: list[bytes] = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            in_box = (pad <= x < size - pad) and (pad <= y < size - pad)
            in_rounded = in_box
            if in_box:
                dx = max(0, (pad + radius) - x, x - (size - pad - radius - 1))
                dy = max(0, (pad + radius) - y, y - (size - pad - radius - 1))
                if dx > 0 and dy > 0 and (dx * dx + dy * dy > radius * radius):
                    in_rounded = False

            pixel = card_orange if in_rounded else bg_dark
            if in_rounded and start_x <= x < start_x + total_w and start_y <= y < start_y + total_h:
                gx, gy = (x - start_x) // cell, (y - start_y) // cell
                c2_start = gw + gap_cells
                if (0 <= gx < gw and glyph_c[gy][gx] == "1") or (
                    c2_start <= gx < c2_start + gw and glyph_c[gy][gx - c2_start] == "1"
                ):
                    pixel = fg_white
            row.extend(pixel)
        rows.append(bytes(row))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(b"".join(rows), level=6)
    target_path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def write_pwa_assets(target_dir: Path) -> None:
    """Generate fallback icon PNGs (preserving existing custom PNGs), manifest.json, and sw.js."""
    icon_192 = target_dir / "icon-192.png"
    icon_512 = target_dir / "icon-512.png"
    if not icon_192.exists():
        write_cc_icon_png(icon_192, 192)
    if not icon_512.exists():
        write_cc_icon_png(icon_512, 512)

    manifest = {
        "name": "CrunchCodeCalendar",
        "short_name": "CrunchCode",
        "description": "Creator Content Planner with Idea Bank, per-channel HUD, and Mon-Sun calendar.",
        "start_url": "./",
        "scope": "./",
        "display": "standalone",
        "orientation": "portrait-primary",
        "background_color": "#09090b",
        "theme_color": "#f97316",
        "icons": [
            {"src": "icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
            {"src": "icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
        ],
    }
    (target_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    sw_js = """const CACHE_NAME = 'crunchcode-calendar-v9';
const ASSETS_TO_CACHE = ['./', './index.html', './manifest.json', './icon-192.png', './icon-512.png'];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE_NAME).then((c) => c.addAll(ASSETS_TO_CACHE)));
  self.skipWaiting();
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
  );
  self.clients.claim();
});

self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET' || new URL(e.request.url).origin !== self.location.origin) return;
  e.respondWith(
    caches.match(e.request).then((cached) => cached || fetch(e.request).catch(() => caches.match('./index.html')))
  );
});
"""
    (target_dir / "sw.js").write_text(sw_js, encoding="utf-8")


HTML_TEMPLATE: str = r"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta name="theme-color" content="#f97316" />
  <title>CrunchCodeCalendar — Creator Content Planner</title>
  <link rel="manifest" href="manifest.json" />
  <link rel="icon" type="image/png" sizes="192x192" href="icon-192.png" />
  <link rel="apple-touch-icon" sizes="192x192" href="icon-192.png" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet" />
  <script src="https://cdn.tailwindcss.com"></script>
  <script>
    tailwind.config = {
      darkMode: 'class',
      theme: { extend: { fontFamily: { sans: ['Inter', 'system-ui', 'sans-serif'] } } }
    };
  </script>
</head>
<body class="bg-slate-50 text-slate-900 dark:bg-zinc-950 dark:text-zinc-100 font-sans antialiased selection:bg-orange-500 selection:text-white transition-colors duration-200">

  <!-- Toast Container -->
  <div id="toast-container" class="fixed bottom-4 right-4 z-50 flex flex-col gap-2 pointer-events-none max-w-sm w-full px-4 sm:px-0"></div>

  <!-- Top Navigation Header -->
  <header class="sticky top-0 z-30 border-b border-slate-200 dark:border-zinc-800 bg-white/90 dark:bg-zinc-900/90 backdrop-blur-md">
    <div class="max-w-[1600px] mx-auto px-4 py-2.5 flex flex-wrap items-center justify-between gap-3">

      <!-- Brand & Mobile Drawer Trigger -->
      <div class="flex items-center gap-2.5">
        <button id="mobile-bank-btn" type="button" class="lg:hidden inline-flex items-center gap-2 px-3 py-1.5 rounded-xl bg-orange-500 hover:bg-orange-600 text-white font-semibold text-xs shadow-sm transition">
          <span>Idea Bank</span>
          <span id="mobile-bank-count" class="px-1.5 py-0.5 text-[11px] rounded-full bg-white/20">0</span>
        </button>

        <img src="icon-192.png" alt="CrunchCodeCalendar" onerror="this.style.display='none';this.nextElementSibling.style.display='flex'" class="w-8 h-8 rounded-xl object-cover shadow-sm" />
        <div style="display:none" class="w-8 h-8 rounded-xl bg-gradient-to-br from-orange-500 to-amber-600 items-center justify-center text-white font-extrabold text-xs tracking-tight shadow-sm">CC</div>
        <h1 class="font-extrabold text-base sm:text-lg tracking-tight">CrunchCodeCalendar</h1>
      </div>

      <!-- View Switcher + Period Navigation + Sunday Rollover -->
      <div class="flex flex-wrap items-center gap-2 order-3 md:order-2 w-full md:w-auto justify-between md:justify-center">
        <div class="inline-flex items-center rounded-xl bg-slate-100 dark:bg-zinc-800/90 p-1 border border-slate-200 dark:border-zinc-700/70">
          <button id="view-weekly-btn" type="button" class="px-2.5 py-1 rounded-lg text-xs font-bold transition bg-orange-500 text-white">Weekly</button>
          <button id="view-monthly-btn" type="button" class="px-2.5 py-1 rounded-lg text-xs font-bold transition text-slate-600 dark:text-zinc-300">Monthly</button>
        </div>

        <div class="inline-flex items-center rounded-xl bg-slate-100 dark:bg-zinc-800/90 p-1 border border-slate-200 dark:border-zinc-700/70">
          <button id="prev-period-btn" type="button" title="Previous Period (Left Arrow)" class="px-2 py-1 rounded-lg hover:bg-white dark:hover:bg-zinc-700 text-slate-600 dark:text-zinc-300 text-xs transition">&larr;</button>
          <button id="current-period-btn" type="button" title="Jump to Today" class="px-2.5 py-1 text-xs font-semibold text-slate-800 dark:text-zinc-100 hover:bg-white dark:hover:bg-zinc-700 rounded-lg transition whitespace-nowrap">
            <span id="period-range-label">Mon – Sun</span>
          </button>
          <button id="next-period-btn" type="button" title="Next Period (Right Arrow)" class="px-2 py-1 rounded-lg hover:bg-white dark:hover:bg-zinc-700 text-slate-600 dark:text-zinc-300 text-xs transition">&rarr;</button>
        </div>

        <button id="rollover-btn" type="button" title="Return uncompleted Mon–Sun posts to Idea Bank, carry unfinished prep tasks to Monday, and advance week" class="px-2.5 py-1.5 rounded-xl text-xs font-semibold bg-orange-500/10 hover:bg-orange-500/20 text-orange-700 dark:text-orange-300 border border-orange-500/30 transition">
          Rollover
        </button>
      </div>

      <!-- Right Controls -->
      <div class="flex items-center gap-1.5 order-2 md:order-3">
        <button id="open-profile-btn" type="button" class="px-2.5 py-1.5 rounded-xl text-xs font-semibold bg-orange-500/15 hover:bg-orange-500/25 text-orange-700 dark:text-orange-300 border border-orange-500/30 transition">
          <span id="profile-btn-label">Log In</span>
        </button>
        <button id="sync-now-btn" type="button" title="Sync with Firebase" class="px-2.5 py-1.5 rounded-xl text-xs font-semibold bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30 transition">
          Sync
        </button>
        <button id="open-push-btn" type="button" class="px-2.5 py-1.5 rounded-xl text-xs font-semibold bg-slate-100 hover:bg-slate-200 dark:bg-zinc-800 dark:hover:bg-zinc-700 text-slate-700 dark:text-zinc-200 border border-slate-200 dark:border-zinc-700 transition">
          <span id="push-status-label">Push: Off</span>
        </button>
        <button id="open-options-btn" type="button" class="px-2.5 py-1.5 rounded-xl text-xs font-semibold bg-slate-100 hover:bg-slate-200 dark:bg-zinc-800 dark:hover:bg-zinc-700 text-slate-700 dark:text-zinc-200 border border-slate-200 dark:border-zinc-700 transition">
          Options
        </button>
        <button id="theme-toggle-btn" type="button" aria-label="Toggle Light/Dark Mode" class="px-2.5 py-1.5 rounded-xl text-xs font-bold bg-slate-100 hover:bg-slate-200 dark:bg-zinc-800 dark:hover:bg-zinc-700 text-slate-700 dark:text-zinc-200 border border-slate-200 dark:border-zinc-700 transition">
          <span class="hidden dark:inline text-orange-400">☀</span>
          <span class="inline dark:hidden">☾</span>
        </button>
      </div>
    </div>
  </header>

  <!-- Main Workspace -->
  <div class="max-w-[1600px] mx-auto flex flex-col lg:flex-row lg:items-start">
    <div id="drawer-backdrop" class="fixed inset-0 bg-black/60 backdrop-blur-xs z-40 hidden lg:hidden"></div>

    <!-- LEFT SIDEBAR: IDEA BANK -->
    <aside id="idea-bank-drawer" class="fixed lg:sticky lg:top-[57px] inset-y-0 left-0 z-50 w-[90vw] max-w-[360px] lg:w-[350px] xl:w-[370px] lg:h-[calc(100vh-57px)] shrink-0 bg-white dark:bg-zinc-900 border-r border-slate-200 dark:border-zinc-800 flex flex-col overflow-hidden transform -translate-x-full lg:translate-x-0 transition-transform duration-200 ease-out">
      <div class="px-4 py-3 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between shrink-0">
        <div class="flex items-center gap-2">
          <h2 class="font-bold text-sm tracking-tight">Idea Bank</h2>
          <span id="bank-total-badge" class="text-xs font-semibold px-2 py-0.5 rounded-full bg-slate-100 dark:bg-zinc-800 text-slate-600 dark:text-zinc-300">0</span>
        </div>
        <div class="flex items-center gap-1.5">
          <button id="open-bulk-modal-btn" type="button" class="px-2.5 py-1 rounded-lg text-xs font-semibold bg-orange-500/10 hover:bg-orange-500/20 text-orange-600 dark:text-orange-400 border border-orange-500/20 transition">Bulk Paste</button>
          <button id="close-bank-btn" type="button" class="lg:hidden p-1 rounded-lg text-slate-500 hover:bg-slate-100 dark:hover:bg-zinc-800">&times;</button>
        </div>
      </div>

      <form id="quick-add-idea-form" class="p-3.5 bg-slate-50/70 dark:bg-zinc-900/50 border-b border-slate-200 dark:border-zinc-800 space-y-2 shrink-0">
        <input id="idea-title-input" type="text" required placeholder="New idea title (Press N)..." class="w-full px-3 py-2 rounded-xl text-sm bg-white dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
        <div class="relative">
          <textarea id="idea-description-input" rows="2" maxlength="300" placeholder="Notes or outline (max 300 chars)..." class="w-full px-3 py-1.5 rounded-xl text-xs bg-white dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500 resize-none"></textarea>
          <span id="quick-add-char-count" class="block text-right text-[10px] font-medium text-slate-400 mt-0.5">0 / 300</span>
        </div>
        <input id="idea-doc-url-input" type="url" placeholder="Reference / Doc link (optional)..." class="w-full px-3 py-1.5 rounded-xl text-xs bg-white dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-sky-500" />

        <!-- Collapsible Multi-Select Content Types & Platforms -->
        <details id="quick-add-meta-details" class="rounded-xl border border-slate-200 dark:border-zinc-700/80 bg-white dark:bg-zinc-800/70">
          <summary class="px-2.5 py-1.5 cursor-pointer select-none flex items-center justify-between gap-2 text-[11px] font-semibold text-slate-700 dark:text-zinc-200">
            <span>Types &amp; Platforms</span>
            <span id="quick-add-meta-summary" class="text-[10px] font-medium text-slate-400 truncate max-w-[170px]">Long Form • YouTube</span>
          </summary>
          <div class="p-2.5 pt-2 border-t border-slate-200/80 dark:border-zinc-700 space-y-2">
            <div>
              <span class="block text-[9px] font-bold uppercase tracking-wider text-slate-400 mb-1">Content Type</span>
              <div id="quick-add-types-pills" class="flex flex-wrap gap-1"></div>
            </div>
            <div>
              <span class="block text-[9px] font-bold uppercase tracking-wider text-slate-400 mb-1">Platforms</span>
              <div id="quick-add-platforms-pills" class="flex flex-wrap gap-1"></div>
            </div>
          </div>
        </details>

        <div class="grid grid-cols-2 gap-1.5">
          <select id="idea-channel-tag-select" data-tag-select aria-label="Channel Tag" class="px-2 py-1.5 rounded-xl text-xs font-medium bg-white dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700"></select>
          <input id="idea-duration-input" type="text" placeholder="Length (12m / 60s)" class="px-2.5 py-1.5 rounded-xl text-xs bg-white dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700" />
        </div>

        <div class="flex items-center justify-between gap-2 pt-0.5">
          <label class="inline-flex items-center gap-1.5 text-xs text-slate-600 dark:text-zinc-400 cursor-pointer select-none">
            <input id="idea-sponsor-checkbox" type="checkbox" class="rounded border-slate-300 dark:border-zinc-700 text-orange-500" />
            <span>Sponsor</span>
          </label>
          <button type="submit" class="px-4 py-1.5 rounded-xl bg-orange-500 hover:bg-orange-600 text-white font-semibold text-xs shadow-sm transition">+ Add Idea</button>
        </div>
      </form>

      <div class="p-3 border-b border-slate-200 dark:border-zinc-800 space-y-2 shrink-0">
        <input id="bank-search-input" type="text" placeholder="Search ideas..." class="w-full px-3 py-1.5 rounded-xl text-xs bg-slate-100 dark:bg-zinc-800 border border-transparent focus:border-orange-500 focus:bg-white dark:focus:bg-zinc-900 focus:outline-none transition" />
        <div class="grid grid-cols-3 gap-1.5">
          <select id="bank-filter-tag" class="px-2 py-1 rounded-lg text-xs bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700"></select>
          <select id="bank-filter-platform" data-platform-select="ALL" class="px-2 py-1 rounded-lg text-xs bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700"></select>
          <select id="bank-filter-type" data-type-select="ALL" class="px-2 py-1 rounded-lg text-xs bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700"></select>
        </div>
      </div>

      <div id="idea-bank-list" class="flex-1 min-h-0 overflow-y-auto p-3 space-y-2"></div>

      <div class="px-3.5 py-2 border-t border-slate-200 dark:border-zinc-800 text-[11px] text-slate-500 dark:text-zinc-400 flex items-center justify-between bg-slate-50 dark:bg-zinc-900/80 shrink-0">
        <span id="sync-status-text">Local Storage</span>
        <span class="w-1.5 h-1.5 rounded-full bg-emerald-500"></span>
      </div>
    </aside>

    <!-- RIGHT WORKSPACE -->
    <main class="flex-1 p-4 lg:p-5 overflow-x-hidden space-y-4 flex flex-col">

      <!-- Channel Switcher Bar -->
      <div id="channel-tabs-bar" class="flex flex-wrap items-center gap-1.5"></div>

      <!-- Unified Channel HUD -->
      <section id="channel-hud-card" class="rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 p-4 shadow-2xs space-y-3.5">
        <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div class="flex items-center gap-4">
            <div class="relative w-16 h-16 shrink-0 flex items-center justify-center">
              <svg class="w-16 h-16 -rotate-90" viewBox="0 0 100 100">
                <circle cx="50" cy="50" r="40" stroke-width="10" fill="transparent" class="stroke-slate-200 dark:stroke-zinc-800" />
                <circle id="progress-ring-circle" cx="50" cy="50" r="40" stroke-width="10" fill="transparent" stroke-linecap="round" stroke-dasharray="251.2" stroke-dashoffset="251.2" class="transition-all duration-500 ease-out" />
              </svg>
              <span id="completion-percent-text" class="absolute text-sm font-extrabold tracking-tight">0%</span>
            </div>

            <div class="min-w-0">
              <div class="flex items-center gap-2">
                <span id="hud-color-dot" class="w-2.5 h-2.5 rounded-full shrink-0 bg-orange-500"></span>
                <h2 id="hud-channel-heading" class="text-xs font-bold uppercase tracking-wider truncate">No Channel Yet</h2>
                <span id="period-badge-status" class="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-slate-500/15 text-slate-600 dark:text-zinc-400 shrink-0">Setup</span>
              </div>
              <p class="text-xl font-extrabold tracking-tight mt-0.5">
                <span id="published-count-text">0</span>
                <span class="text-sm font-medium text-slate-400 dark:text-zinc-500">/ <span id="planned-count-text">0</span> Published</span>
              </p>
            </div>
          </div>

          <div class="flex flex-wrap items-center gap-2 text-xs">
            <span id="total-tasks-summary" class="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-zinc-800 font-medium text-slate-600 dark:text-zinc-300">0/0 Prep Tasks</span>
            <span id="brand-deals-summary" class="hidden px-2.5 py-1 rounded-lg bg-orange-500/15 font-semibold text-orange-700 dark:text-orange-300">0 Brand Deals</span>
            <button id="add-platform-btn" type="button" class="px-2.5 py-1 rounded-lg font-semibold bg-sky-500/15 hover:bg-sky-500/25 text-sky-700 dark:text-sky-300 border border-sky-500/30 transition">+ Platform</button>
          </div>
        </div>

        <div id="platform-bars-container" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5"></div>
      </section>

      <!-- Calendar Grid -->
      <div id="calendar-view-container"></div>
    </main>
  </div>

  <!-- MODAL: FIREBASE AUTH -->
  <div id="profile-auth-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-zinc-950/85 backdrop-blur-md">
    <div class="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <h2 class="font-bold text-base">Creator Cloud Account</h2>
        <button type="button" data-close-modal="profile-auth-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">&times;</button>
      </div>
      <div class="p-4 space-y-4">
        <div class="grid grid-cols-2 gap-1.5 p-1 rounded-xl bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700">
          <button id="tab-login-btn" type="button" class="py-1.5 rounded-lg text-xs font-bold bg-orange-500 text-white transition">Log In</button>
          <button id="tab-register-btn" type="button" class="py-1.5 rounded-lg text-xs font-bold text-slate-600 dark:text-zinc-300 transition">Create Account</button>
        </div>
        <form id="profile-auth-form" class="space-y-3">
          <input id="profile-username-input" type="email" autocomplete="email" required placeholder="Email address" class="w-full px-3 py-2 rounded-xl text-sm bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
          <input id="profile-password-input" type="password" autocomplete="current-password" minlength="6" required placeholder="Password (6+ chars)" class="w-full px-3 py-2 rounded-xl text-sm bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
          <p id="profile-auth-error" class="text-xs font-semibold text-red-500 hidden"></p>
          <button id="profile-auth-submit-btn" type="submit" class="w-full py-2.5 px-4 rounded-xl bg-orange-500 hover:bg-orange-600 text-white font-semibold text-xs sm:text-sm shadow-sm transition">Log In &amp; Load Data</button>
        </form>
      </div>
    </div>
  </div>

  <!-- MODAL: OPTIONS (Account, Custom Platforms Manager, Backup, Reset) -->
  <div id="options-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <h3 class="font-bold text-base">Options</h3>
        <button type="button" data-close-modal="options-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">&times;</button>
      </div>
      <div class="p-4 space-y-4 max-h-[82vh] overflow-y-auto">
        <div class="p-3 rounded-xl bg-slate-50 dark:bg-zinc-800/70 border border-slate-200 dark:border-zinc-700 flex items-center justify-between gap-2">
          <span id="options-profile-status" class="text-xs font-semibold">Not Signed In</span>
          <div class="flex gap-1.5">
            <button id="options-open-profile-btn" type="button" class="px-3 py-1.5 rounded-lg text-xs font-bold bg-orange-500 text-white">Account</button>
            <button id="sign-out-profile-btn" type="button" class="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-200 dark:bg-zinc-700">Sign Out</button>
          </div>
        </div>

        <!-- Custom Platform Manager -->
        <div class="p-3 rounded-xl bg-slate-50 dark:bg-zinc-800/70 border border-slate-200 dark:border-zinc-700 space-y-2.5">
          <div class="flex items-center justify-between">
            <span class="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-zinc-400">Custom Platforms</span>
            <span class="text-[10px] text-slate-400">Rename or remove</span>
          </div>
          <form id="options-add-platform-form" class="flex items-center gap-1.5">
            <input id="options-new-platform-input" type="text" placeholder="Add platform (e.g. Substack)..." class="flex-1 px-2.5 py-1.5 rounded-lg text-xs bg-white dark:bg-zinc-900 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-1 focus:ring-orange-500" />
            <button type="submit" class="px-3 py-1.5 rounded-lg text-xs font-bold bg-orange-500 text-white">Add</button>
          </form>
          <div id="custom-platforms-list" class="space-y-1.5 max-h-36 overflow-y-auto"></div>
        </div>

        <div class="grid grid-cols-2 gap-2">
          <button id="export-json-btn" type="button" class="p-2.5 rounded-xl text-xs font-semibold bg-slate-50 hover:bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700">Export JSON</button>
          <label class="p-2.5 rounded-xl text-xs font-semibold bg-slate-50 hover:bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700 text-center cursor-pointer">
            Import JSON
            <input id="import-json-input" type="file" accept=".json,application/json" class="hidden" />
          </label>
        </div>

        <button id="clear-fresh-btn" type="button" class="w-full py-2 px-4 rounded-xl text-xs font-bold bg-red-600 hover:bg-red-700 text-white transition">Clear All Data (Blank Slate)</button>
      </div>
    </div>
  </div>

  <!-- MODAL: PUSH NOTIFICATIONS -->
  <div id="push-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <h3 class="font-bold text-base">Push Notifications</h3>
        <button type="button" data-close-modal="push-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">&times;</button>
      </div>
      <form id="push-settings-form" class="p-4 space-y-3">
        <div class="grid grid-cols-2 gap-2">
          <select id="push-target-select" class="px-3 py-2 rounded-xl text-xs font-semibold bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700">
            <option value="off">Off</option>
            <option value="pc">PC Only</option>
            <option value="phone">Phone Only (ntfy)</option>
            <option value="both">PC + Phone</option>
          </select>
          <button id="request-pc-perm-btn" type="button" class="py-2 px-3 rounded-xl text-xs font-semibold bg-slate-100 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700">Allow PC Alerts</button>
        </div>

        <div class="grid grid-cols-2 gap-2">
          <input id="ntfy-server-input" type="text" placeholder="https://ntfy.sh" class="px-2.5 py-1.5 rounded-xl text-xs bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700" />
          <input id="ntfy-topic-input" type="text" placeholder="ntfy topic" class="px-2.5 py-1.5 rounded-xl text-xs bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700" />
        </div>

        <label class="inline-flex items-center gap-2 text-xs cursor-pointer select-none">
          <input id="push-on-schedule-checkbox" type="checkbox" class="rounded border-slate-300 dark:border-zinc-700 text-orange-500" />
          <span>Notify when scheduling an idea</span>
        </label>

        <div class="flex items-center justify-between pt-2 border-t border-slate-200 dark:border-zinc-800">
          <button id="send-test-push-btn" type="button" class="px-3 py-1.5 rounded-xl text-xs font-semibold bg-orange-500/15 text-orange-700 dark:text-orange-300">Send Test</button>
          <button type="submit" class="px-4 py-1.5 rounded-xl text-xs font-semibold bg-orange-500 text-white">Save</button>
        </div>
      </form>
    </div>
  </div>

  <!-- UNIFIED MODAL: 300-CHAR NOTES EDITOR + DEFAULT-OPEN COLLAPSIBLE METADATA -->
  <div id="item-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 sm:p-6 bg-black/65 backdrop-blur-xs">
    <form id="item-modal-form" class="w-full max-w-2xl max-h-[88vh] rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden flex flex-col">
      <div class="px-5 py-3.5 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between gap-3 shrink-0">
        <div>
          <span id="item-modal-kind-badge" class="text-[10px] font-extrabold uppercase tracking-wider text-orange-500">Edit Item</span>
          <h3 class="font-extrabold text-base tracking-tight uppercase">Edit Item</h3>
        </div>
        <button type="button" data-close-modal="item-modal" class="p-1.5 rounded-xl text-slate-400 hover:bg-slate-200/70 dark:hover:bg-zinc-800">&times;</button>
      </div>

      <div class="flex-1 min-h-0 p-5 overflow-y-auto flex flex-col space-y-4">
        <div>
          <label for="item-modal-title" class="block text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1.5">Title</label>
          <input id="item-modal-title" type="text" required class="w-full px-3.5 py-2.5 rounded-xl text-base font-semibold bg-slate-50 dark:bg-zinc-800/80 text-slate-900 dark:text-zinc-100 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
        </div>

        <div>
          <div class="flex items-center justify-between mb-1.5">
            <label for="item-modal-description" class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Notes / Script</label>
            <span id="item-modal-char-count" class="text-[11px] font-semibold text-slate-400">0 / 300</span>
          </div>
          <textarea id="item-modal-description" rows="4" maxlength="300" placeholder="Write your notes or short script (300 characters max)..." class="w-full p-3.5 rounded-xl text-sm leading-relaxed bg-slate-50 dark:bg-zinc-800/60 border border-slate-200 dark:border-zinc-800 focus:outline-none focus:ring-2 focus:ring-orange-500 resize-none"></textarea>
        </div>

        <!-- Default-Open Collapsible Content Type, Platforms & Details Dropdown -->
        <details id="item-modal-meta-details" open class="rounded-xl border border-slate-200 dark:border-zinc-800 bg-slate-50/70 dark:bg-zinc-800/40 shrink-0">
          <summary class="px-3.5 py-2.5 cursor-pointer select-none flex items-center justify-between gap-2 text-xs font-bold text-slate-700 dark:text-zinc-200 hover:bg-slate-100/70 dark:hover:bg-zinc-800/70 rounded-xl transition">
            <span>Content Type, Platforms &amp; Details</span>
            <span id="item-modal-meta-summary" class="text-[11px] font-medium text-slate-500 dark:text-zinc-400 truncate max-w-[60%]"></span>
          </summary>

          <div class="p-3.5 pt-2 border-t border-slate-200/80 dark:border-zinc-800 space-y-3.5">
            <div>
              <label class="block text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1.5">Content Type (Pick one or more)</label>
              <div id="item-modal-types-pills" class="flex flex-wrap gap-1.5"></div>
            </div>

            <div>
              <label class="block text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1.5">Platforms (Pick one or more)</label>
              <div id="item-modal-platforms-pills" class="flex flex-wrap gap-1.5"></div>
            </div>

            <div class="grid grid-cols-2 sm:grid-cols-3 gap-2">
              <div>
                <label for="item-modal-tag" class="block text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1">Channel Tag</label>
                <select id="item-modal-tag" data-tag-select class="w-full px-2.5 py-2 rounded-xl text-xs bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-700"></select>
              </div>
              <div>
                <label for="item-modal-duration" class="block text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1">Length</label>
                <input id="item-modal-duration" type="text" placeholder="12m / 60s" class="w-full px-2.5 py-2 rounded-xl text-xs bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-700" />
              </div>
              <div class="col-span-2 sm:col-span-1 flex items-end pb-1.5">
                <label class="inline-flex items-center gap-2 text-xs font-semibold cursor-pointer select-none">
                  <input id="item-modal-sponsor" type="checkbox" class="w-4 h-4 rounded border-slate-300 dark:border-zinc-700 text-orange-500" />
                  <span>Brand / Sponsor</span>
                </label>
              </div>
            </div>

            <div class="flex items-center gap-2">
              <input id="item-modal-url" type="url" placeholder="Reference / Doc link (https://...)" class="flex-1 px-3 py-2 rounded-xl text-xs bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-700" />
              <a id="item-modal-open-url" href="#" target="_blank" rel="noopener noreferrer" class="hidden px-3 py-2 rounded-xl text-xs font-bold bg-sky-600 text-white whitespace-nowrap">Open ↗</a>
            </div>
          </div>
        </details>
      </div>

      <div class="px-5 py-3 border-t border-slate-200 dark:border-zinc-800 flex items-center justify-between gap-2 shrink-0">
        <button id="item-modal-schedule-btn" type="button" class="px-3.5 py-2 rounded-xl text-xs font-bold bg-orange-500/15 hover:bg-orange-500/25 text-orange-600 dark:text-orange-400 border border-orange-500/30">Schedule to Day</button>
        <div class="flex items-center gap-2 ml-auto">
          <button type="button" data-close-modal="item-modal" class="px-4 py-2 rounded-xl text-xs font-semibold bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700">Cancel</button>
          <button id="item-modal-save-btn" type="submit" class="px-5 py-2 rounded-xl text-xs font-bold bg-orange-500 text-white shadow-sm hover:opacity-90 transition">Save</button>
        </div>
      </div>
    </form>
  </div>

  <!-- UNIFIED MODAL: ADD / EDIT CHANNEL (With Prep Checklist Template) -->
  <div id="channel-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-sm rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <h3 id="channel-modal-title" class="font-bold text-base">Add Channel</h3>
        <button type="button" data-close-modal="channel-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">&times;</button>
      </div>
      <form id="channel-modal-form" class="p-4 space-y-3">
        <input id="channel-name-input" type="text" required placeholder="Channel name" class="w-full px-3 py-2 rounded-xl text-sm bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
        <select id="channel-platform-select" data-platform-select class="w-full px-3 py-2 rounded-xl text-xs font-medium bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700"></select>
        <div>
          <label for="channel-prep-template-input" class="block text-[10px] font-bold uppercase tracking-wider text-slate-400 mb-1">Default Prep Template (comma-separated)</label>
          <input id="channel-prep-template-input" type="text" placeholder="Script, Film, Edit, Thumbnail, Upload" class="w-full px-3 py-2 rounded-xl text-xs bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
        </div>
        <div class="flex items-center justify-between">
          <label for="channel-color-input" class="text-xs font-semibold text-slate-500 dark:text-zinc-400">Channel Color</label>
          <input id="channel-color-input" type="color" value="#f97316" class="h-8 w-14 rounded-lg cursor-pointer bg-transparent border border-slate-300 dark:border-zinc-700" />
        </div>
        <div class="flex justify-end gap-2 pt-1">
          <button type="button" data-close-modal="channel-modal" class="px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-slate-100 dark:bg-zinc-800">Cancel</button>
          <button id="channel-modal-submit" type="submit" class="px-4 py-1.5 rounded-xl text-xs font-semibold bg-orange-500 text-white">Save</button>
        </div>
      </form>
    </div>
  </div>

  <!-- MODAL: CONFIRM REMOVE CHANNEL -->
  <div id="remove-channel-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-sm rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl p-4 space-y-4">
      <h3 class="font-bold text-base text-red-600 dark:text-red-400">Remove <span id="remove-channel-name-label">channel</span>?</h3>
      <p class="text-xs text-slate-600 dark:text-zinc-300">Tagged ideas will revert to <strong>All Channels</strong>.</p>
      <div class="flex justify-end gap-2">
        <button type="button" data-close-modal="remove-channel-modal" class="px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-slate-100 dark:bg-zinc-800">Cancel</button>
        <button id="confirm-remove-channel-btn" type="button" class="px-4 py-1.5 rounded-xl text-xs font-semibold bg-red-600 text-white">Remove</button>
      </div>
    </div>
  </div>

  <!-- MODAL: SCHEDULE IDEA TO DAY -->
  <div id="schedule-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <h3 class="font-bold text-base">Schedule to Day</h3>
        <button type="button" data-close-modal="schedule-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">&times;</button>
      </div>
      <div class="p-4 space-y-3">
        <p id="schedule-modal-idea-title" class="font-semibold text-sm"></p>
        <select id="schedule-channel-select" class="w-full px-3 py-2 rounded-xl text-xs font-semibold bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700"></select>
        <div id="schedule-day-buttons" class="grid grid-cols-2 sm:grid-cols-4 gap-2 max-h-60 overflow-y-auto"></div>
      </div>
    </div>
  </div>

  <!-- MODAL: BULK-PASTE IDEAS -->
  <div id="bulk-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <h3 class="font-bold text-base">Bulk-Paste Ideas</h3>
        <button type="button" data-close-modal="bulk-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">&times;</button>
      </div>
      <form id="bulk-paste-form" class="p-4 space-y-3">
        <textarea id="bulk-textarea" rows="5" required placeholder="One idea per line..." class="w-full p-3 rounded-xl text-sm bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500"></textarea>
        <div class="grid grid-cols-3 gap-2">
          <select id="bulk-tag-select" data-tag-select class="px-2 py-1.5 rounded-xl text-xs bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700"></select>
          <select id="bulk-platform-select" data-platform-select class="px-2 py-1.5 rounded-xl text-xs bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700"></select>
          <select id="bulk-type-select" data-type-select class="px-2 py-1.5 rounded-xl text-xs bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700"></select>
        </div>
        <div class="flex justify-end gap-2">
          <button type="button" data-close-modal="bulk-modal" class="px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-slate-100 dark:bg-zinc-800">Cancel</button>
          <button type="submit" class="px-4 py-1.5 rounded-xl text-xs font-semibold bg-orange-500 text-white">Import</button>
        </div>
      </form>
    </div>
  </div>

  <script>
    (() => {
      'use strict';

      const STORAGE_KEY = '__STORAGE_KEY__';
      const THEME_KEY = '__THEME_KEY__';
      const FIREBASE_DB_URL = '__FIREBASE_DB_URL__'.replace(/\/+$/, '');
      const FIREBASE_WEB_API_KEY = '__FIREBASE_WEB_API_KEY__'.trim();
      const AUTH_SESSION_KEY = 'crunchcode_fb_auth_session_v1';

      const SITE_ACCENT = '#f97316';
      const MAX_NOTE_CHARS = 300;
      const ALL_CHANNELS_TAG = 'All Channels';
      const SHORT_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
      const DEFAULT_PREP_STEPS = ['Script', 'Film', 'Edit', 'Thumbnail', 'Upload'];
      const DEFAULT_PLATFORMS = [
        'YouTube',
        'TikTok',
        'Instagram',
        'X',
        'Facebook',
        'Twitch',
        'LinkedIn',
        'Threads',
        'Newsletter',
        'Website'
      ];
      const PLATFORM_COLORS = {
        YouTube: '#3b82f6',
        TikTok: '#e8592c',
        Instagram: '#229a73',
        X: '#d48806',
        Facebook: '#d64579',
        Twitch: '#2c8c14',
        LinkedIn: '#7c7ce0',
        Threads: '#d95353',
        Newsletter: '#d4b459',
        Website: '#4593a8'
      };
      const CHANNEL_COLORS = ['#f97316', '#3b82f6', '#e8592c', '#229a73', '#d64579', '#2c8c14', '#7c7ce0', '#4593a8'];

      const CONTENT_TYPES = ['Long Form', 'Short Form', 'Post', 'Livestream', 'Email', 'Brand Deal', 'Blog'];
      const TYPE_META = {
        'Long Form':       { code: 'LF', bg: '#3b82f6', text: '#ffffff' },
        'Short Form':      { code: 'SF', bg: '#e8592c', text: '#ffffff' },
        'Post':            { code: 'PO', bg: '#06b6d4', text: '#ffffff' },
        'Social Post':     { code: 'PO', bg: '#06b6d4', text: '#ffffff' },
        'Livestream':      { code: 'LS', bg: '#d95353', text: '#ffffff' },
        'Email':           { code: 'EM', bg: '#229a73', text: '#ffffff' },
        'Brand Deal':      { code: 'BD', bg: '#7c7ce0', text: '#ffffff' },
        'Blog':            { code: 'BL', bg: '#d64579', text: '#ffffff' },
        'Blog/Newsletter': { code: 'BL', bg: '#d64579', text: '#ffffff' }
      };

      const $ = (id) => document.getElementById(id);

      let pendingRemoveChannelId = null;
      let editingChannelId = null;
      let schedulingIdeaId = null;
      let activeItemTarget = null;
      let modalSelectedTypes = [];
      let modalSelectedPlatforms = [];
      let quickAddTypes = ['Long Form'];
      let quickAddPlatforms = ['YouTube'];
      let isSyncing = false;
      let authMode = 'login';
      let authSession = (() => {
        try {
          const p = JSON.parse(localStorage.getItem(AUTH_SESSION_KEY) || 'null');
          return p?.idToken && p?.localId ? p : null;
        } catch { return null; }
      })();

      function saveAuthSession(sess) {
        authSession = sess;
        if (sess) localStorage.setItem(AUTH_SESSION_KEY, JSON.stringify(sess));
        else localStorage.removeItem(AUTH_SESSION_KEY);
      }

      const hasFirebaseConfig = () =>
        FIREBASE_DB_URL.startsWith('https://') && FIREBASE_WEB_API_KEY && !FIREBASE_WEB_API_KEY.startsWith('PASTE_');

      async function refreshIdTokenIfNeeded(force = false) {
        if (!authSession?.refreshToken || !hasFirebaseConfig()) return false;
        if (!force && Number(authSession.expiresAt || 0) > Date.now() + 60_000) return true;
        try {
          const resp = await fetch(`https://securetoken.googleapis.com/v1/token?key=${encodeURIComponent(FIREBASE_WEB_API_KEY)}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
            body: `grant_type=refresh_token&refresh_token=${encodeURIComponent(authSession.refreshToken)}`
          });
          const data = await resp.json();
          if (!resp.ok || !data.id_token) return false;
          saveAuthSession({
            ...authSession,
            idToken: data.id_token,
            refreshToken: data.refresh_token || authSession.refreshToken,
            expiresAt: Date.now() + Number(data.expires_in || 3600) * 1000
          });
          return true;
        } catch { return false; }
      }

      async function fbAuthRequest(endpoint, email, password) {
        if (!hasFirebaseConfig()) throw new Error('Missing Firebase Web API Key');
        const resp = await fetch(
          `https://identitytoolkit.googleapis.com/v1/accounts:${endpoint}?key=${encodeURIComponent(FIREBASE_WEB_API_KEY)}`,
          { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email, password, returnSecureToken: true }) }
        );
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.error?.message || `HTTP ${resp.status}`);
        return {
          email: data.email || email,
          localId: data.localId,
          idToken: data.idToken,
          refreshToken: data.refreshToken,
          expiresAt: Date.now() + Number(data.expiresIn || 3600) * 1000
        };
      }

      async function fbUserDbFetch(method = 'GET', payload = null, retried = false) {
        if (!authSession?.localId || !authSession?.idToken) throw new Error('Not signed in');
        await refreshIdTokenIfNeeded(false);
        const url = `${FIREBASE_DB_URL}/users/${encodeURIComponent(authSession.localId)}/planner.json?auth=${encodeURIComponent(authSession.idToken)}`;
        const opts = { method, cache: 'no-store' };
        if (payload !== null) {
          opts.headers = { 'Content-Type': 'application/json' };
          opts.body = typeof payload === 'string' ? payload : JSON.stringify(payload);
        }
        const resp = await fetch(url, opts);
        if (resp.status === 401 && !retried && await refreshIdTokenIfNeeded(true)) {
          return fbUserDbFetch(method, payload, true);
        }
        if (!resp.ok) throw new Error(`Firebase HTTP ${resp.status}`);
        return resp.json();
      }

      const escapeHtml = (str) => String(str)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

      function normalizeDocUrl(rawUrl) {
        const trimmed = (rawUrl || '').trim();
        if (!trimmed) return '';
        const withProto = /^[a-zA-Z][a-zA-Z\d+.-]*:/.test(trimmed) ? trimmed : `https://${trimmed}`;
        try {
          const parsed = new URL(withProto);
          return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.href : '';
        } catch { return ''; }
      }

      function renderDocLinkAnchor(rawUrl, compact = false) {
        const href = normalizeDocUrl(rawUrl);
        if (!href) return '';
        const label = href.includes('docs.google.com') ? 'Doc ↗' : 'Link ↗';
        const size = compact ? 'text-[9px] px-1.5 py-0.5' : 'text-[10px] px-2 py-0.5';
        return `<a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer" class="inline-flex items-center font-bold rounded-md bg-sky-500/15 hover:bg-sky-500/25 text-sky-600 dark:text-sky-300 border border-sky-500/30 ${size}">${label}</a>`;
      }

      const getMondayIndex = (jsDay) => (jsDay + 6) % 7;
      const getMondayOfWeek = (d) => { const c = new Date(d); c.setHours(0,0,0,0); c.setDate(c.getDate() - getMondayIndex(c.getDay())); return c; };
      const formatDateKey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
      const parseDateKey = (k) => { const [y, m, d] = k.split('-').map(Number); return new Date(y, m - 1, d); };
      const addDays = (d, n) => { const c = new Date(d); c.setDate(c.getDate() + n); return c; };
      const addMonths = (d, n) => new Date(d.getFullYear(), d.getMonth() + n, 1);
      const formatShortDate = (d) => d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
      const formatMonthTitle = (d) => d.toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
      const generateId = (p) => `${p}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
      const sanitizeTag = (t) => (t || '').trim() || ALL_CHANNELS_TAG;
      const sanitizeColor = (c, fallback) => /^#[0-9a-fA-F]{6}$/.test((c || '').trim()) ? c.trim() : fallback;

      function parsePrepTemplate(rawStr) {
        const list = (rawStr || '').split(',').map(s => s.trim()).filter(Boolean);
        return list.length ? list : [...DEFAULT_PREP_STEPS];
      }

      function getContrastTextColor(hex) {
        const clean = (hex || SITE_ACCENT).replace('#', '');
        const r = parseInt(clean.slice(0, 2), 16) || 0;
        const g = parseInt(clean.slice(2, 4), 16) || 0;
        const b = parseInt(clean.slice(4, 6), 16) || 0;
        const luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
        return luminance > 0.62 ? '#18181b' : '#ffffff';
      }

      function createBlankState() {
        const today = new Date();
        return {
          updatedAt: Date.now(),
          calendarViewMode: 'weekly',
          activeWeekKey: formatDateKey(getMondayOfWeek(today)),
          activeMonthKey: `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`,
          activeChannelId: null,
          channels: [],
          customPlatforms: [],
          ideaBank: [],
          channelSchedules: {},
          pushConfig: { target: 'off', ntfyServer: 'https://ntfy.sh', ntfyTopic: '', notifyOnSchedule: true }
        };
      }

      function normalizeState(raw) {
        const today = new Date();
        const s = raw && typeof raw === 'object' ? raw : {};
        const channels = (Array.isArray(s.channels) ? s.channels : []).map((ch, idx) => ({
          ...ch,
          color: sanitizeColor(ch.color, CHANNEL_COLORS[idx % CHANNEL_COLORS.length]),
          prepTemplate: Array.isArray(ch.prepTemplate) && ch.prepTemplate.length
            ? ch.prepTemplate.filter(Boolean)
            : [...DEFAULT_PREP_STEPS]
        }));
        const customPlatforms = Array.isArray(s.customPlatforms)
          ? [...new Set(s.customPlatforms.map(p => (p || '').trim()).filter(Boolean))]
          : [];
        const activeChannelId = channels.some(c => c.id === s.activeChannelId) ? s.activeChannelId : (channels[0]?.id ?? null);
        const validTags = new Set([ALL_CHANNELS_TAG, ...channels.map(c => c.name.trim())]);

        const normItem = (item) => {
          const platforms = Array.isArray(item.platforms) && item.platforms.length
            ? item.platforms.filter(Boolean)
            : [item.platform || 'YouTube'];
          const types = Array.isArray(item.types) && item.types.length
            ? item.types.filter(Boolean)
            : [item.type || 'Long Form'];
          return {
            ...item,
            platform: platforms[0],
            platforms,
            type: types[0],
            types,
            description: (item.description || '').slice(0, MAX_NOTE_CHARS),
            docUrl: normalizeDocUrl(item.docUrl || ''),
            channelTag: validTags.has((item.channelTag || '').trim()) ? item.channelTag.trim() : ALL_CHANNELS_TAG,
            duration: item.duration || item.timeSlot || ''
          };
        };

        const channelSchedules = {};
        channels.forEach(ch => {
          const cleanDays = {};
          for (const [k, entry] of Object.entries(s.channelSchedules?.[ch.id]?.daysByDate || {})) {
            cleanDays[k] = {
              posts: (Array.isArray(entry.posts) ? entry.posts : []).map(normItem),
              tasks: Array.isArray(entry.tasks) ? entry.tasks : []
            };
          }
          channelSchedules[ch.id] = { daysByDate: cleanDays };
        });

        const rp = s.pushConfig || {};
        return {
          updatedAt: typeof s.updatedAt === 'number' ? s.updatedAt : Date.now(),
          calendarViewMode: s.calendarViewMode === 'monthly' ? 'monthly' : 'weekly',
          activeWeekKey: formatDateKey(getMondayOfWeek(s.activeWeekKey ? parseDateKey(s.activeWeekKey) : today)),
          activeMonthKey: s.activeMonthKey || `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`,
          activeChannelId,
          channels,
          customPlatforms,
          ideaBank: (Array.isArray(s.ideaBank) ? s.ideaBank : []).map(normItem),
          channelSchedules,
          pushConfig: {
            target: ['off', 'pc', 'phone', 'both'].includes(rp.target) ? rp.target : 'off',
            ntfyServer: (rp.ntfyServer || 'https://ntfy.sh').trim().replace(/\/+$/, '') || 'https://ntfy.sh',
            ntfyTopic: (rp.ntfyTopic || '').trim(),
            notifyOnSchedule: rp.notifyOnSchedule !== false
          }
        };
      }

      let state = (() => {
        try { return normalizeState(JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null')); }
        catch { return createBlankState(); }
      })();

      const getAllPlatforms = () => [...new Set([...DEFAULT_PLATFORMS, ...(state.customPlatforms || [])])];

      function getPlatformColor(platform) {
        const key = Object.keys(PLATFORM_COLORS).find(k => k.toLowerCase() === (platform || '').trim().toLowerCase());
        return key ? PLATFORM_COLORS[key] : SITE_ACCENT;
      }

      function getTypeMeta(typeName) {
        if (TYPE_META[typeName]) return TYPE_META[typeName];
        const code = (typeName || 'IT').trim().slice(0, 2).toUpperCase();
        return { code, bg: '#52525b', text: '#ffffff' };
      }

      function renderTypeCodeBadge(typeName) {
        const m = getTypeMeta(typeName);
        return `<span title="${escapeHtml(typeName)}" class="inline-flex items-center justify-center px-1.5 py-0.5 rounded text-[10px] font-extrabold uppercase tracking-tight leading-none" style="background-color:${m.bg};color:${m.text}">${escapeHtml(m.code)}</span>`;
      }

      function renderPlatformDots(platformsList, fallbackPlatform = 'YouTube') {
        const list = Array.isArray(platformsList) && platformsList.length ? platformsList : [fallbackPlatform];
        return `<span class="inline-flex items-center gap-1.5">${list.map(p =>
          `<span title="${escapeHtml(p)}" class="w-2.5 h-2.5 rounded-full shrink-0 inline-block" style="background-color:${getPlatformColor(p)}"></span>`
        ).join('')}</span>`;
      }

      function saveState() {
        state.updatedAt = Date.now();
        const serialized = JSON.stringify(state);
        try { localStorage.setItem(STORAGE_KEY, serialized); }
        catch { showToast('Warning: Could not save to browser storage.', 'error'); }

        if (authSession?.idToken && hasFirebaseConfig()) {
          isSyncing = true;
          fbUserDbFetch('PUT', serialized)
            .then(() => { $('sync-status-text').textContent = `Synced: ${authSession.email.split('@')[0]}`; })
            .catch(err => { $('sync-status-text').textContent = `Sync error: ${err.message}`; })
            .finally(() => { isSyncing = false; });
        } else {
          $('sync-status-text').textContent = 'Local Storage';
        }
      }

      async function pullStateFromCloud(initialLoad = false, notifyUser = false) {
        if (!authSession?.idToken) {
          if (notifyUser) showToast('Sign in to sync across devices.', 'info');
          return;
        }
        if (isSyncing) return;
        try {
          const remote = await fbUserDbFetch('GET');
          if (remote && typeof remote === 'object') {
            const remoteNorm = normalizeState(remote);
            const remoteStr = JSON.stringify(remoteNorm);
            const localStr = JSON.stringify(state);
            if (initialLoad || (remoteNorm.updatedAt > state.updatedAt && remoteStr !== localStr)) {
              state = remoteNorm;
              localStorage.setItem(STORAGE_KEY, remoteStr);
              renderAll();
              $('sync-status-text').textContent = `Loaded: ${authSession.email.split('@')[0]}`;
              if (notifyUser) showToast('Loaded calendar from Firebase!', 'success');
            } else if (remoteNorm.updatedAt < state.updatedAt && remoteStr !== localStr) {
              saveState();
              if (notifyUser) showToast('Uploaded changes to Firebase!', 'success');
            } else {
              $('sync-status-text').textContent = `Synced: ${authSession.email.split('@')[0]}`;
              if (notifyUser) showToast('Already up to date.', 'info');
            }
          } else {
            saveState();
          }
        } catch (err) {
          $('sync-status-text').textContent = 'Offline (Local Cache)';
          if (notifyUser) showToast(`Sync failed: ${err.message}`, 'warning');
        }
      }

      function showToast(message, variant = 'info') {
        const colors = {
          info: 'bg-zinc-900 dark:bg-zinc-800 text-white border-zinc-700',
          success: 'bg-emerald-600 text-white border-emerald-500',
          warning: 'bg-orange-600 text-white border-orange-500',
          error: 'bg-red-600 text-white border-red-500'
        };
        const toast = document.createElement('div');
        toast.className = `pointer-events-auto px-4 py-2.5 rounded-xl border shadow-lg text-xs font-medium transition-all duration-200 ${colors[variant] || colors.info}`;
        toast.textContent = message;
        $('toast-container').appendChild(toast);
        setTimeout(() => { toast.classList.add('opacity-0', 'translate-y-2'); setTimeout(() => toast.remove(), 220); }, 2800);
      }

      async function sendPushNotification(title, message, cfg = state.pushConfig) {
        if (!cfg || cfg.target === 'off') return;
        if ((cfg.target === 'pc' || cfg.target === 'both') && 'Notification' in window) {
          if (Notification.permission === 'granted') new Notification(title, { body: message });
          else if (Notification.permission === 'default' && await Notification.requestPermission() === 'granted') {
            new Notification(title, { body: message });
          }
        }
        if ((cfg.target === 'phone' || cfg.target === 'both') && cfg.ntfyTopic) {
          fetch(`${cfg.ntfyServer}/${encodeURIComponent(cfg.ntfyTopic)}`, {
            method: 'POST', body: message, headers: { Title: title }
          }).catch(err => showToast(`Cellphone push failed (${err.message}).`, 'error'));
        }
      }

      function populateStaticDropdowns() {
        const platforms = getAllPlatforms();
        document.querySelectorAll('[data-platform-select]').forEach(sel => {
          const prev = sel.value;
          const allLabel = sel.dataset.platformSelect;
          sel.innerHTML = (allLabel ? `<option value="ALL">All Platforms</option>` : '') +
            platforms.map(p => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`).join('');
          if (prev && (platforms.includes(prev) || (allLabel && prev === 'ALL'))) sel.value = prev;
        });
        document.querySelectorAll('[data-type-select]').forEach(sel => {
          const prev = sel.value;
          const allLabel = sel.dataset.typeSelect;
          sel.innerHTML = (allLabel ? `<option value="ALL">All Formats</option>` : '') +
            CONTENT_TYPES.map(t => `<option value="${t}">${t}</option>`).join('');
          if (prev && (CONTENT_TYPES.includes(prev) || (allLabel && prev === 'ALL'))) sel.value = prev;
        });
      }

      function populateTagDropdowns() {
        const tags = [ALL_CHANNELS_TAG, ...state.channels.map(c => sanitizeTag(c.name))];
        const optionsHtml = tags.map(t => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join('');

        document.querySelectorAll('[data-tag-select]').forEach(sel => {
          const prev = sel.value;
          sel.innerHTML = optionsHtml;
          sel.value = prev && tags.includes(prev) ? prev : ALL_CHANNELS_TAG;
        });

        const filterSel = $('bank-filter-tag');
        const prevFilter = filterSel.value;
        filterSel.innerHTML = `<option value="ALL">All Tags</option>` + optionsHtml;
        filterSel.value = prevFilter && tags.includes(prevFilter) ? prevFilter : 'ALL';
      }

      const getActiveChannel = () => state.channels.find(c => c.id === state.activeChannelId) || state.channels[0] || null;
      const getAccentColor = () => getActiveChannel()?.color || SITE_ACCENT;

      function renderQuickAddPills() {
        const accent = getAccentColor();
        const activeStyle = `border-color:${accent};background-color:${accent}1f;color:${accent}`;
        $('quick-add-meta-summary').textContent = [...quickAddTypes, ...quickAddPlatforms].join(' • ');

        $('quick-add-types-pills').innerHTML = CONTENT_TYPES.map(t => {
          const active = quickAddTypes.includes(t);
          const meta = getTypeMeta(t);
          return `<button type="button" data-qa-type="${escapeHtml(t)}" style="${active ? activeStyle : ''}" class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] font-semibold border transition ${active ? '' : 'bg-slate-50 dark:bg-zinc-900 text-slate-600 dark:text-zinc-300 border-slate-300 dark:border-zinc-700'}"><span class="w-2 h-2 rounded-xs" style="background-color:${meta.bg}"></span><span>${escapeHtml(t)}</span></button>`;
        }).join('');

        $('quick-add-platforms-pills').innerHTML = getAllPlatforms().map(p => {
          const active = quickAddPlatforms.includes(p);
          const hex = getPlatformColor(p);
          return `<button type="button" data-qa-platform="${escapeHtml(p)}" style="${active ? activeStyle : ''}" class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] font-semibold border transition ${active ? '' : 'bg-slate-50 dark:bg-zinc-900 text-slate-600 dark:text-zinc-300 border-slate-300 dark:border-zinc-700'}"><span class="w-2 h-2 rounded-full" style="background-color:${hex}"></span><span>${escapeHtml(p)}</span></button>`;
        }).join('');
      }

      function renderCustomPlatformsManager() {
        const listEl = $('custom-platforms-list');
        if (!listEl) return;
        const custom = state.customPlatforms || [];
        if (!custom.length) {
          listEl.innerHTML = `<p class="text-[11px] text-slate-400">No custom platforms added yet.</p>`;
          return;
        }
        listEl.innerHTML = custom.map(plat => `
          <div class="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-700 text-xs">
            <span class="inline-flex items-center gap-2 font-medium truncate">
              <span class="w-2 h-2 rounded-full shrink-0" style="background-color:${getPlatformColor(plat)}"></span>
              <span class="truncate">${escapeHtml(plat)}</span>
            </span>
            <div class="flex items-center gap-1 shrink-0">
              <button type="button" data-rename-platform="${escapeHtml(plat)}" class="px-1.5 py-0.5 rounded text-[11px] text-slate-500 hover:text-sky-500">Rename</button>
              <button type="button" data-delete-platform="${escapeHtml(plat)}" class="px-1.5 py-0.5 rounded text-xs text-slate-400 hover:text-red-500">&times;</button>
            </div>
          </div>`).join('');
      }

      function getDayEntry(channelId, dateKey) {
        state.channelSchedules[channelId] ??= { daysByDate: {} };
        state.channelSchedules[channelId].daysByDate[dateKey] ??= { posts: [], tasks: [] };
        return state.channelSchedules[channelId].daysByDate[dateKey];
      }

      function renderPrepTaskRow(task, dateKey, compact = false) {
        const padClass = compact ? 'px-1 py-0.5 text-[10px]' : 'px-1.5 py-1 text-xs';
        const boxClass = compact ? 'w-4 h-4' : 'w-5 h-5';
        return `
          <div draggable="true" data-task-id="${task.id}" data-from-date="${dateKey}" class="scheduled-task-card flex items-center justify-between gap-2 rounded-lg hover:bg-slate-200/60 dark:hover:bg-zinc-800/80 cursor-grab active:cursor-grabbing transition ${padClass}">
            <span class="text-slate-400 dark:text-zinc-500 select-none leading-none shrink-0" title="Drag to another day">⋮⋮</span>
            <button type="button" data-action="toggle-task" data-date="${dateKey}" data-id="${task.id}" aria-label="Toggle prep task" class="${boxClass} rounded border-2 flex items-center justify-center shrink-0 transition ${task.completed ? 'bg-sky-500 border-sky-500 text-white' : 'border-slate-400 dark:border-zinc-500 hover:border-sky-400'}">
              ${task.completed ? '<svg class="w-3 h-3" fill="none" stroke="currentColor" stroke-width="3" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M5 13l4 4L19 7"/></svg>' : ''}
            </button>
            <span class="flex-1 min-w-0 leading-snug break-words select-none ${task.completed ? 'line-through text-slate-400' : 'text-slate-600 dark:text-zinc-300'}">${escapeHtml(task.text)}</span>
            <button type="button" data-action="delete-task" data-date="${dateKey}" data-id="${task.id}" title="Remove prep task" class="text-slate-400 hover:text-red-500 px-1 text-sm leading-none shrink-0">&times;</button>
          </div>`;
      }

      function renderTagBadge(tagValue, matched = false, interactiveId = '') {
        const tag = sanitizeTag(tagValue);
        const shortTag = tag.length > 10 ? `${tag.slice(0, 10)}...` : tag;
        const isAll = tag.toLowerCase() === ALL_CHANNELS_TAG.toLowerCase();
        const matchingCh = state.channels.find(c => c.name.trim().toLowerCase() === tag.toLowerCase());
        const chHex = matchingCh?.color || getAccentColor();

        const attr = interactiveId
          ? `data-action="cycle-tag" data-id="${interactiveId}" role="button" title="Click to cycle channel tag"`
          : `title="${escapeHtml(tag)}"`;

        if (isAll) {
          return `<span ${attr} class="text-[10px] font-bold px-2 py-0.5 rounded-md border whitespace-nowrap ${interactiveId ? 'cursor-pointer hover:opacity-80' : ''} bg-slate-200/80 dark:bg-zinc-800 text-slate-700 dark:text-zinc-300 border-slate-300 dark:border-zinc-700"># ${escapeHtml(shortTag)}</span>`;
        }

        const inlineStyle = matched
          ? `background-color:${chHex}28;color:${chHex};border-color:${chHex}80`
          : `background-color:${chHex}18;color:${chHex};border-color:${chHex}55`;

        return `<span ${attr} style="${inlineStyle}" class="text-[10px] font-bold px-2 py-0.5 rounded-md border whitespace-nowrap ${interactiveId ? 'cursor-pointer hover:opacity-80' : ''}">${matched ? '★ ' : '# '}${escapeHtml(shortTag)}</span>`;
      }

      function renderChannelTabs() {
        const activeCh = getActiveChannel();
        const canRemove = state.channels.length > 1;
        $('channel-tabs-bar').innerHTML = state.channels.map(ch => {
          const sel = activeCh?.id === ch.id;
          const platHex = getPlatformColor(ch.platform);
          const color = ch.color || SITE_ACCENT;
          const txtColor = getContrastTextColor(color);
          return `
            <div class="inline-flex items-center rounded-xl border transition ${sel ? 'shadow-sm' : 'bg-white dark:bg-zinc-900 text-slate-700 dark:text-zinc-300 border-slate-200 dark:border-zinc-800 hover:border-orange-400'}" style="${sel ? `background-color:${color};border-color:${color};color:${txtColor}` : ''}">
              <button type="button" data-select-channel="${ch.id}" class="inline-flex items-center gap-2 px-3 py-1.5 text-xs font-bold">
                <span class="w-2 h-2 rounded-full shrink-0" style="background-color:${sel ? txtColor : color}"></span>
                <span>${escapeHtml(ch.name)}</span>
                <span class="w-2 h-2 rounded-full" title="${escapeHtml(ch.platform)}" style="background-color:${sel ? (txtColor === '#ffffff' ? 'rgba(255,255,255,0.85)' : 'rgba(24,24,27,0.75)') : platHex}"></span>
              </button>
              <button type="button" data-rename-channel="${ch.id}" title="Edit Channel" class="px-1.5 py-1.5 text-[11px] font-bold opacity-75 hover:opacity-100">✎</button>
              ${canRemove ? `<button type="button" data-remove-channel="${ch.id}" title="Remove Channel" class="pr-2.5 pl-0.5 py-1.5 text-xs font-bold opacity-75 hover:opacity-100">&times;</button>` : ''}
            </div>`;
        }).join('') + `<button id="add-channel-plus-btn" type="button" class="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl text-xs font-bold bg-orange-500/10 hover:bg-orange-500/20 text-orange-600 dark:text-orange-400 border border-dashed border-orange-500/50 transition">+ Channel</button>`;
      }

      function renderIdeaBank() {
        populateTagDropdowns();
        const activeCh = getActiveChannel();
        const search = $('bank-search-input').value.trim().toLowerCase();
        const tagFilter = $('bank-filter-tag').value;
        const platFilter = $('bank-filter-platform').value;
        const typeFilter = $('bank-filter-type').value;

        $('bank-total-badge').textContent = state.ideaBank.length;
        $('mobile-bank-count').textContent = state.ideaBank.length;

        const rankOf = (tag) => {
          const t = sanitizeTag(tag).toLowerCase();
          if (activeCh && t === activeCh.name.trim().toLowerCase()) return 0;
          return t === ALL_CHANNELS_TAG.toLowerCase() ? 1 : 2;
        };

        const filtered = state.ideaBank
          .map((item, i) => ({ item, i }))
          .filter(({ item }) => {
            const t = sanitizeTag(item.channelTag).toLowerCase();
            const plats = item.platforms || [item.platform];
            const types = item.types || [item.type];
            return (!search || [item.title, item.description, item.docUrl, t, item.duration].some(v => (v || '').toLowerCase().includes(search)))
              && (tagFilter === 'ALL' || t === tagFilter.toLowerCase())
              && (platFilter === 'ALL' || plats.includes(platFilter))
              && (typeFilter === 'ALL' || types.includes(typeFilter) || (typeFilter === 'Brand Deal' && item.isSponsored));
          })
          .sort((a, b) => rankOf(a.item.channelTag) - rankOf(b.item.channelTag) || a.i - b.i)
          .map(({ item }) => item);

        if (!filtered.length) {
          $('idea-bank-list').innerHTML = `<div class="text-center py-8 px-4 rounded-2xl border border-dashed border-slate-300 dark:border-zinc-800 text-slate-400 text-xs">No matching ideas</div>`;
          return;
        }

        const accent = getAccentColor();
        const accentText = getContrastTextColor(accent);

        $('idea-bank-list').innerHTML = filtered.map(idea => {
          const tagText = sanitizeTag(idea.channelTag);
          const matched = rankOf(tagText) === 0;
          const types = idea.types || [idea.type];
          const cardStyle = matched ? `border-color:${accent}99;background-color:${accent}0d` : '';
          return `
            <div draggable="true" data-idea-id="${idea.id}" style="${cardStyle}" class="idea-card p-2.5 rounded-xl border transition cursor-grab active:cursor-grabbing ${matched ? '' : 'bg-slate-50 dark:bg-zinc-800/70 border-slate-200 dark:border-zinc-700/80 hover:border-orange-400'}">
              <div class="flex flex-wrap items-center gap-1.5 mb-1.5">
                ${types.map(t => renderTypeCodeBadge(t)).join('')}
                ${renderPlatformDots(idea.platforms, idea.platform)}
                ${renderTagBadge(tagText, matched, idea.id)}
                ${idea.isSponsored ? `<span class="text-[10px] font-bold px-1.5 py-0.5 rounded-md bg-orange-500/15 text-orange-600 dark:text-orange-300">★</span>` : ''}
                ${idea.duration ? `<span class="text-[10px] font-medium text-slate-400">${escapeHtml(idea.duration)}</span>` : ''}
                ${renderDocLinkAnchor(idea.docUrl)}
              </div>
              <p class="text-xs font-semibold leading-snug select-none">${escapeHtml(idea.title)}</p>
              ${idea.description ? `<p class="text-[11px] text-slate-500 dark:text-zinc-400 line-clamp-1 mt-0.5 select-none">${escapeHtml(idea.description)}</p>` : ''}
              <div class="flex items-center justify-between mt-2 pt-1.5 border-t border-slate-200/70 dark:border-zinc-700/60">
                <button type="button" data-action="schedule-idea" data-id="${idea.id}" style="background-color:${accent};color:${accentText}" class="px-2 py-0.5 rounded-lg text-[11px] font-semibold hover:opacity-90 transition">Schedule</button>
                <div class="flex items-center gap-1.5">
                  <button type="button" data-action="edit-idea" data-id="${idea.id}" class="px-1.5 py-0.5 rounded text-[11px] text-slate-400 hover:text-slate-700 dark:hover:text-zinc-200">Edit</button>
                  <button type="button" data-action="delete-idea" data-id="${idea.id}" class="px-1.5 py-0.5 rounded text-xs text-slate-400 hover:text-red-500">&times;</button>
                </div>
              </div>
            </div>`;
        }).join('');
      }

      function getVisibleDates() {
        if (state.calendarViewMode === 'monthly') {
          const [y, m] = state.activeMonthKey.split('-').map(Number);
          const first = new Date(y, m - 1, 1);
          const last = new Date(y, m, 0);
          const start = addDays(first, -getMondayIndex(first.getDay()));
          const end = addDays(last, 6 - getMondayIndex(last.getDay()));
          const cells = [];
          for (let cur = new Date(start); cur <= end; cur = addDays(cur, 1)) {
            cells.push({ key: formatDateKey(cur), inMonth: cur.getMonth() === m - 1 });
          }
          return cells;
        }
        const mon = parseDateKey(state.activeWeekKey);
        return Array.from({ length: 7 }, (_, i) => ({ key: formatDateKey(addDays(mon, i)), inMonth: true }));
      }

      function renderActiveChannelHud() {
        const activeCh = getActiveChannel();
        if (!activeCh) {
          $('hud-channel-heading').textContent = 'No Channel Yet';
          $('hud-channel-heading').style.color = '';
          $('hud-color-dot').style.backgroundColor = SITE_ACCENT;
          $('published-count-text').textContent = '0';
          $('planned-count-text').textContent = '0';
          $('completion-percent-text').textContent = '0%';
          $('progress-ring-circle').style.strokeDashoffset = 251.2;
          $('brand-deals-summary').classList.add('hidden');
          $('platform-bars-container').innerHTML = '';
          return;
        }

        const chColor = activeCh.color || SITE_ACCENT;
        $('hud-channel-heading').textContent = activeCh.name;
        $('hud-channel-heading').style.color = chColor;
        $('hud-color-dot').style.backgroundColor = chColor;
        $('progress-ring-circle').style.stroke = chColor;

        const sched = state.channelSchedules[activeCh.id]?.daysByDate || {};
        let planned = 0, published = 0, tasks = 0, doneTasks = 0, deals = 0;
        const activePlatformStats = new Map();

        getVisibleDates().forEach(({ key, inMonth }) => {
          if (state.calendarViewMode === 'monthly' && !inMonth) return;
          const d = sched[key];
          if (!d) return;
          d.posts.forEach(p => {
            planned++;
            if (p.completed) published++;
            if (p.isSponsored || (p.types || [p.type]).includes('Brand Deal')) deals++;
            const plats = Array.isArray(p.platforms) && p.platforms.length ? p.platforms : [p.platform || activeCh.platform || 'YouTube'];
            plats.forEach(rawPlat => {
              const plat = rawPlat.trim();
              const cur = activePlatformStats.get(plat) || { planned: 0, published: 0 };
              cur.planned++;
              if (p.completed) cur.published++;
              activePlatformStats.set(plat, cur);
            });
          });
          d.tasks.forEach(t => { tasks++; if (t.completed) doneTasks++; });
        });

        const pct = planned ? Math.round((published / planned) * 100) : 0;
        const circ = 2 * Math.PI * 40;
        $('progress-ring-circle').style.strokeDashoffset = circ - (pct / 100) * circ;
        $('completion-percent-text').textContent = `${pct}%`;
        $('published-count-text').textContent = published;
        $('planned-count-text').textContent = planned;
        $('total-tasks-summary').textContent = `${doneTasks}/${tasks} Prep Tasks`;

        const dealsEl = $('brand-deals-summary');
        if (deals > 0) {
          dealsEl.textContent = `${deals} Brand Deal${deals === 1 ? '' : 's'}`;
          dealsEl.style.backgroundColor = `${chColor}20`;
          dealsEl.style.color = chColor;
          dealsEl.classList.remove('hidden');
        } else {
          dealsEl.classList.add('hidden');
        }

        const today = new Date();
        if (state.calendarViewMode === 'monthly') {
          $('period-badge-status').textContent = 'Month';
        } else {
          const curWk = formatDateKey(getMondayOfWeek(today));
          $('period-badge-status').textContent = state.activeWeekKey === curWk ? 'This Week' : state.activeWeekKey < curWk ? 'Past' : 'Upcoming';
        }

        const entries = Array.from(activePlatformStats.entries());
        $('platform-bars-container').classList.toggle('hidden', !entries.length);
        $('platform-bars-container').innerHTML = entries.map(([plat, st]) => {
          const barPct = st.planned ? Math.round((st.published / st.planned) * 100) : 0;
          const hex = getPlatformColor(plat);
          return `
            <div class="p-2.5 rounded-xl bg-slate-50 dark:bg-zinc-800/60 border border-slate-200/80 dark:border-zinc-800">
              <div class="flex items-center justify-between text-xs mb-1.5">
                <span class="inline-flex items-center gap-1.5 font-semibold truncate">
                  <span class="w-2 h-2 rounded-full shrink-0" style="background-color:${hex}"></span>
                  <span class="truncate">${escapeHtml(plat)}</span>
                </span>
                <span class="font-bold text-slate-500 dark:text-zinc-400 shrink-0">${st.published}/${st.planned}</span>
              </div>
              <div class="w-full h-1.5 rounded-full bg-slate-200 dark:bg-zinc-700 overflow-hidden">
                <div class="h-full rounded-full transition-all duration-300" style="width:${barPct}%;background-color:${hex}"></div>
              </div>
            </div>`;
        }).join('');
      }

      function renderScheduledCard(post, dateKey, chColor, compact = false) {
        const types = post.types || [post.type];
        const checkSize = compact ? 'w-5 h-5' : 'w-6 h-6';
        return `
          <div draggable="true" data-post-id="${post.id}" data-from-date="${dateKey}" class="scheduled-post-card relative pl-3 pr-2.5 py-2.5 rounded-xl border transition cursor-grab active:cursor-grabbing ${post.completed ? 'bg-emerald-500/5 border-emerald-500/30 opacity-75' : 'bg-slate-50 dark:bg-zinc-800/85 border-slate-200 dark:border-zinc-700/80 hover:border-slate-400 dark:hover:border-zinc-600'}">
            <span class="absolute left-0 top-2 bottom-2 w-1 rounded-r-full" style="background-color:${chColor}"></span>

            <div class="flex items-start gap-2.5">
              <button type="button" data-action="toggle-post" data-date="${dateKey}" data-id="${post.id}" aria-label="Mark completed" class="${checkSize} mt-0.5 rounded-md border-2 flex items-center justify-center shrink-0 transition ${post.completed ? 'bg-emerald-500 border-emerald-500 text-white' : 'border-slate-400 dark:border-zinc-500 hover:border-emerald-400 bg-white/60 dark:bg-zinc-900/60'}">
                ${post.completed ? '<svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" stroke-width="3" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M5 13l4 4L19 7"/></svg>' : ''}
              </button>
              <p class="flex-1 min-w-0 text-xs font-bold leading-snug break-words select-none ${post.completed ? 'line-through text-slate-400' : 'text-slate-900 dark:text-zinc-100'}">${escapeHtml(post.title)}</p>
            </div>

            <div class="flex flex-wrap items-center gap-1.5 mt-2">
              ${types.map(t => renderTypeCodeBadge(t)).join('')}
              ${renderPlatformDots(post.platforms, post.platform)}
              ${post.isSponsored ? `<span title="Brand / Sponsor" style="color:${chColor}" class="text-[10px] font-bold">★</span>` : ''}
              ${post.duration ? `<span class="text-[10px] font-medium text-slate-400">${escapeHtml(post.duration)}</span>` : ''}
              ${renderDocLinkAnchor(post.docUrl, true)}
            </div>

            <div class="flex items-center gap-1.5 mt-2">
              <button type="button" data-action="generate-prep" data-date="${dateKey}" data-id="${post.id}" title="Generate channel prep checklist for this day" class="w-6 h-6 rounded-lg border border-slate-300/80 dark:border-zinc-700 flex items-center justify-center text-slate-500 dark:text-zinc-400 hover:text-sky-500 hover:border-sky-500/50 transition text-xs">&#9745;</button>
              <button type="button" data-action="unschedule-post" data-date="${dateKey}" data-id="${post.id}" title="Return to Idea Bank" class="w-6 h-6 rounded-lg border border-slate-300/80 dark:border-zinc-700 flex items-center justify-center text-slate-500 dark:text-zinc-400 hover:text-orange-500 hover:border-orange-500/50 transition text-xs">&hookleftarrow;</button>
              <button type="button" data-action="delete-post" data-date="${dateKey}" data-id="${post.id}" title="Delete post" class="w-6 h-6 rounded-lg border border-slate-300/80 dark:border-zinc-700 flex items-center justify-center text-slate-500 dark:text-zinc-400 hover:text-red-500 hover:border-red-500/50 transition text-xs">&times;</button>
            </div>
          </div>`;
      }

      function renderActiveCalendar() {
        const isMonthly = state.calendarViewMode === 'monthly';
        $('view-monthly-btn').className = isMonthly
          ? 'px-2.5 py-1 rounded-lg text-xs font-bold transition bg-orange-500 text-white'
          : 'px-2.5 py-1 rounded-lg text-xs font-bold transition text-slate-600 dark:text-zinc-300';
        $('view-weekly-btn').className = !isMonthly
          ? 'px-2.5 py-1 rounded-lg text-xs font-bold transition bg-orange-500 text-white'
          : 'px-2.5 py-1 rounded-lg text-xs font-bold transition text-slate-600 dark:text-zinc-300';

        const activeCh = getActiveChannel();
        const container = $('calendar-view-container');
        if (!activeCh) {
          $('period-range-label').textContent = 'No Channels';
          container.innerHTML = `<div class="rounded-2xl border border-dashed border-slate-300 dark:border-zinc-800 bg-white dark:bg-zinc-900 p-10 text-center space-y-3"><p class="text-sm font-bold">No channels added yet</p><button type="button" data-open-add-channel="true" class="px-4 py-2 rounded-xl text-xs font-bold bg-orange-500 text-white">+ Add Channel</button></div>`;
          return;
        }

        const chColor = activeCh.color || SITE_ACCENT;
        const chTxt = getContrastTextColor(chColor);
        const todayStr = new Date().toDateString();

        if (isMonthly) {
          const [y, m] = state.activeMonthKey.split('-').map(Number);
          $('period-range-label').textContent = formatMonthTitle(new Date(y, m - 1, 1));

          const headers = SHORT_DAYS.map(d => `<div class="py-1.5 text-center text-[11px] font-extrabold uppercase text-slate-500 bg-slate-100/80 dark:bg-zinc-800/70 rounded-xl">${d}</div>`).join('');
          const cells = getVisibleDates().map(({ key, inMonth }) => {
            const dObj = parseDateKey(key);
            const isToday = dObj.toDateString() === todayStr;
            const dayData = getDayEntry(activeCh.id, key);
            const pub = dayData.posts.filter(p => p.completed).length;

            const postsHtml = dayData.posts.map(post => renderScheduledCard(post, key, chColor, true)).join('');
            const tasksHtml = dayData.tasks.map(t => renderPrepTaskRow(t, key, true)).join('');

            return `
              <div data-date-key="${key}" class="day-dropzone min-h-[150px] p-2 rounded-xl border flex flex-col justify-between gap-1.5 transition-colors ${inMonth ? 'bg-white dark:bg-zinc-900 border-slate-200 dark:border-zinc-800' : 'bg-slate-100/60 dark:bg-zinc-950/60 border-slate-200/60 opacity-65'}" style="${isToday ? `border-color:${chColor}` : ''}">
                <div>
                  <div class="flex items-center justify-between mb-1.5">
                    <span class="text-xs font-bold ${isToday ? 'px-1.5 py-0.5 rounded' : ''}" style="${isToday ? `background-color:${chColor};color:${chTxt}` : ''}">${dObj.getDate()}</span>
                    ${dayData.posts.length ? `<span class="text-[10px] font-bold text-slate-400">${pub}/${dayData.posts.length}</span>` : ''}
                  </div>
                  <div class="space-y-1.5">${postsHtml}</div>
                </div>

                <div class="pt-1 border-t border-slate-200/70 dark:border-zinc-800/80 space-y-1">
                  ${tasksHtml}
                  <form data-action="add-task-form" data-date="${key}" class="flex items-center gap-1">
                    <input type="text" placeholder="+ Prep..." class="w-full px-1.5 py-0.5 rounded text-[10px] bg-slate-50 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700 focus:outline-none" />
                    <button type="submit" class="px-1.5 py-0.5 rounded text-[10px] font-bold bg-slate-200 dark:bg-zinc-800">+</button>
                  </form>
                </div>
              </div>`;
          }).join('');

          container.innerHTML = `<div class="grid grid-cols-7 gap-2 mb-2">${headers}</div><div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-2">${cells}</div>`;
          return;
        }

        const mon = parseDateKey(state.activeWeekKey);
        $('period-range-label').textContent = `${formatShortDate(mon)} – ${formatShortDate(addDays(mon, 6))}`;

        container.innerHTML = `<div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-7 gap-3">${Array.from({ length: 7 }, (_, idx) => {
          const dayDate = addDays(mon, idx);
          const dateKey = formatDateKey(dayDate);
          const isToday = dayDate.toDateString() === todayStr;
          const dayData = getDayEntry(activeCh.id, dateKey);
          const pub = dayData.posts.filter(p => p.completed).length;

          return `
            <div data-date-key="${dateKey}" class="day-dropzone flex flex-col rounded-2xl bg-white dark:bg-zinc-900 border ${isToday ? 'ring-1' : 'border-slate-200 dark:border-zinc-800'} shadow-2xs overflow-hidden transition-colors" style="${isToday ? `border-color:${chColor}` : ''}">
              <div class="px-3 py-2 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between bg-slate-50/80 dark:bg-zinc-900/90" style="${isToday ? `background-color:${chColor}18` : ''}">
                <div class="flex items-baseline gap-1.5">
                  <span class="font-bold text-xs uppercase" style="${isToday ? `color:${chColor}` : ''}">${SHORT_DAYS[idx]}</span>
                  <span class="text-[11px] text-slate-500 dark:text-zinc-400">${formatShortDate(dayDate)}</span>
                </div>
                ${dayData.posts.length ? `<span class="text-[10px] font-bold px-1.5 py-0.5 rounded-full bg-slate-200/70 dark:bg-zinc-800">${pub}/${dayData.posts.length}</span>` : ''}
              </div>

              <div class="p-2.5 flex-1 space-y-2 min-h-[110px]">
                ${!dayData.posts.length ? `<div class="h-full min-h-[84px] flex items-center justify-center rounded-xl border border-dashed border-slate-200 dark:border-zinc-800 text-[11px] text-slate-400">Drop here</div>`
                : dayData.posts.map(post => renderScheduledCard(post, dateKey, chColor, false)).join('')}
              </div>

              <div class="p-2.5 bg-slate-50/70 dark:bg-zinc-950/50 border-t border-slate-200/80 dark:border-zinc-800 space-y-1.5">
                ${dayData.tasks.map(t => renderPrepTaskRow(t, dateKey, false)).join('')}
                <form data-action="add-task-form" data-date="${dateKey}" class="flex items-center gap-1">
                  <input type="text" placeholder="+ Prep task..." class="w-full px-2 py-1 rounded-lg text-[11px] bg-white dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700" />
                  <button type="submit" class="px-2 py-1 rounded-lg text-[11px] font-bold bg-slate-200 dark:bg-zinc-800">+</button>
                </form>
              </div>
            </div>`;
        }).join('')}</div>`;
      }

      function renderAll() {
        populateStaticDropdowns();
        renderQuickAddPills();
        renderCustomPlatformsManager();

        const signedIn = Boolean(authSession?.email);
        $('profile-btn-label').textContent = signedIn ? authSession.email.split('@')[0] : 'Log In';
        $('options-profile-status').textContent = signedIn ? authSession.email : 'Not Signed In';

        const pushLabels = { off: 'Push: Off', pc: 'Push: PC', phone: 'Push: Phone', both: 'Push: All' };
        $('push-status-label').textContent = pushLabels[state.pushConfig.target] || 'Push: Off';

        renderChannelTabs();
        renderIdeaBank();
        renderActiveChannelHud();
        renderActiveCalendar();
      }

      function openModal(id) { $(id).classList.remove('hidden'); $(id).classList.add('flex'); }
      function closeModal(id) { $(id).classList.add('hidden'); $(id).classList.remove('flex'); }

      function updateModalCharCount() {
        const len = $('item-modal-description').value.length;
        const counter = $('item-modal-char-count');
        counter.textContent = `${len} / ${MAX_NOTE_CHARS}`;
        counter.className = len >= MAX_NOTE_CHARS
          ? 'text-[11px] font-bold text-orange-500'
          : 'text-[11px] font-semibold text-slate-400';
      }

      function renderModalMultiPills() {
        const accent = getAccentColor();
        const activeStyle = `border-color:${accent};background-color:${accent}1f;color:${accent}`;

        $('item-modal-meta-summary').textContent = [...modalSelectedTypes, ...modalSelectedPlatforms].join(' • ');

        $('item-modal-types-pills').innerHTML = CONTENT_TYPES.map(t => {
          const active = modalSelectedTypes.includes(t);
          const meta = getTypeMeta(t);
          return `
            <button type="button" data-toggle-modal-type="${escapeHtml(t)}" style="${active ? activeStyle : ''}" class="inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-xs font-semibold border transition ${active ? '' : 'bg-white dark:bg-zinc-900 text-slate-600 dark:text-zinc-300 border-slate-300 dark:border-zinc-700 hover:border-slate-500'}">
              <span class="w-2.5 h-2.5 rounded-sm shrink-0" style="background-color:${meta.bg}"></span>
              <span>${escapeHtml(t)}</span>
            </button>`;
        }).join('');

        $('item-modal-platforms-pills').innerHTML = getAllPlatforms().map(p => {
          const active = modalSelectedPlatforms.includes(p);
          const hex = getPlatformColor(p);
          return `
            <button type="button" data-toggle-modal-platform="${escapeHtml(p)}" style="${active ? activeStyle : ''}" class="inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-xs font-semibold border transition ${active ? '' : 'bg-white dark:bg-zinc-900 text-slate-600 dark:text-zinc-300 border-slate-300 dark:border-zinc-700 hover:border-slate-500'}">
              <span class="w-2.5 h-2.5 rounded-full shrink-0" style="background-color:${hex}"></span>
              <span>${escapeHtml(p)}</span>
            </button>`;
        }).join('');
      }

      function openItemModal(source, id, dateKey = '') {
        const item = source === 'bank'
          ? state.ideaBank.find(i => i.id === id)
          : getActiveChannel() && getDayEntry(getActiveChannel().id, dateKey).posts.find(p => p.id === id);
        if (!item) return;

        activeItemTarget = { source, id, dateKey };
        populateStaticDropdowns();
        populateTagDropdowns();

        modalSelectedTypes = [...(item.types || [item.type])];
        modalSelectedPlatforms = [...(item.platforms || [item.platform])];

        const accent = getAccentColor();
        const accentTxt = getContrastTextColor(accent);

        const isPost = source === 'week';
        $('item-modal-kind-badge').textContent = isPost ? `Scheduled • ${formatShortDate(parseDateKey(dateKey))}` : 'Idea';
        $('item-modal-kind-badge').style.color = accent;
        $('item-modal-schedule-btn').classList.toggle('hidden', isPost);
        $('item-modal-meta-details').open = true;

        const saveBtn = $('item-modal-save-btn');
        saveBtn.style.backgroundColor = accent;
        saveBtn.style.color = accentTxt;

        $('item-modal-title').value = item.title;
        $('item-modal-tag').value = sanitizeTag(item.channelTag);
        $('item-modal-duration').value = item.duration || '';
        $('item-modal-url').value = item.docUrl || '';
        $('item-modal-sponsor').checked = Boolean(item.isSponsored);
        $('item-modal-description').value = (item.description || '').slice(0, MAX_NOTE_CHARS);
        updateModalCharCount();

        const href = normalizeDocUrl(item.docUrl || '');
        $('item-modal-open-url').href = href || '#';
        $('item-modal-open-url').classList.toggle('hidden', !href);

        renderModalMultiPills();
        openModal('item-modal');
        setTimeout(() => $('item-modal-description').focus(), 40);
      }

      function openChannelModal(channelId = null) {
        editingChannelId = channelId;
        populateStaticDropdowns();
        const ch = channelId ? state.channels.find(c => c.id === channelId) : null;
        $('channel-modal-title').textContent = ch ? 'Edit Channel' : 'Add Channel';
        $('channel-name-input').value = ch ? ch.name : '';
        $('channel-platform-select').value = ch ? ch.platform : getAllPlatforms()[0] || 'YouTube';
        $('channel-prep-template-input').value = (ch?.prepTemplate || DEFAULT_PREP_STEPS).join(', ');
        $('channel-color-input').value = ch?.color || CHANNEL_COLORS[state.channels.length % CHANNEL_COLORS.length];
        openModal('channel-modal');
        setTimeout(() => $('channel-name-input').focus(), 40);
      }

      function scheduleIdeaToDate(ideaId, channelId, dateKey) {
        const idx = state.ideaBank.findIndex(i => i.id === ideaId);
        const channel = state.channels.find(c => c.id === channelId) || getActiveChannel();
        if (idx === -1 || !channel) return;

        const [idea] = state.ideaBank.splice(idx, 1);
        getDayEntry(channel.id, dateKey).posts.push({ ...idea, id: generateId('post'), completed: false });
        saveState();
        renderAll();

        $('idea-bank-drawer').classList.add('-translate-x-full');
        $('drawer-backdrop').classList.add('hidden');

        const dateLabel = formatShortDate(parseDateKey(dateKey));
        showToast(`Scheduled "${idea.title}" (${dateLabel})`, 'success');
        if (state.pushConfig.notifyOnSchedule) {
          sendPushNotification(`Scheduled: ${channel.name}`, `${idea.title} on ${dateLabel}`);
        }
      }

      function openScheduleModal(ideaId) {
        const idea = state.ideaBank.find(i => i.id === ideaId);
        if (!idea || !state.channels.length) return showToast('Add a channel first.', 'warning');
        schedulingIdeaId = ideaId;
        const activeCh = getActiveChannel();
        const tagText = sanitizeTag(idea.channelTag);

        $('schedule-modal-idea-title').textContent = idea.title;
        const match = state.channels.find(c => c.name.trim().toLowerCase() === tagText.toLowerCase());
        const targetId = match ? match.id : activeCh.id;
        $('schedule-channel-select').innerHTML = state.channels.map(c =>
          `<option value="${c.id}" ${c.id === targetId ? 'selected' : ''}>${escapeHtml(c.name)}</option>`
        ).join('');

        const choices = [];
        if (state.calendarViewMode === 'monthly') {
          const [y, m] = state.activeMonthKey.split('-').map(Number);
          const days = new Date(y, m, 0).getDate();
          for (let d = 1; d <= days; d++) {
            const dt = new Date(y, m - 1, d);
            choices.push({ key: formatDateKey(dt), title: `${SHORT_DAYS[getMondayIndex(dt.getDay())]} ${d}`, sub: formatShortDate(dt) });
          }
        } else {
          const mon = parseDateKey(state.activeWeekKey);
          for (let i = 0; i < 7; i++) {
            const dt = addDays(mon, i);
            choices.push({ key: formatDateKey(dt), title: SHORT_DAYS[i], sub: formatShortDate(dt) });
          }
        }

        $('schedule-day-buttons').innerHTML = choices.map(c =>
          `<button type="button" data-pick-date="${c.key}" class="p-2 rounded-xl border border-slate-200 dark:border-zinc-700 hover:border-orange-500 hover:bg-orange-500/10 text-left transition"><div class="text-xs font-bold">${c.title}</div><div class="text-[10px] text-slate-500">${c.sub}</div></button>`
        ).join('');
        openModal('schedule-modal');
      }

      function addCustomPlatform(rawName) {
        const name = (rawName || '').trim();
        if (!name) return;
        state.customPlatforms ??= [];
        if (getAllPlatforms().some(p => p.toLowerCase() === name.toLowerCase())) {
          showToast(`"${name}" already exists.`, 'info');
          return;
        }
        state.customPlatforms.push(name);
        saveState();
        renderAll();
        showToast(`Added platform "${name}"`, 'success');
      }

      function setupTouchDragAndDrop() {
        let touchState = null;
        let holdTimer = null;

        const clearGhost = () => {
          if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
          if (touchState?.ghost) touchState.ghost.remove();
          document.querySelectorAll('.day-dropzone').forEach(z => z.classList.remove('ring-2', 'ring-orange-500'));
          touchState = null;
        };

        document.addEventListener('touchstart', e => {
          if (e.touches.length !== 1 || e.target.closest('button, input, select, textarea, a, form')) return;
          const postCard = e.target.closest('.scheduled-post-card');
          const taskCard = e.target.closest('.scheduled-task-card');
          const bankCard = e.target.closest('.idea-card');
          const el = postCard || taskCard || bankCard;
          if (!el) return;

          const touch = e.touches[0];
          const payload = postCard
            ? { kind: 'scheduled-post', postId: postCard.dataset.postId, fromDate: postCard.dataset.fromDate }
            : taskCard
              ? { kind: 'scheduled-task', taskId: taskCard.dataset.taskId, fromDate: taskCard.dataset.fromDate }
              : { kind: 'bank-idea', ideaId: bankCard.dataset.ideaId };

          holdTimer = setTimeout(() => {
            const rect = el.getBoundingClientRect();
            const ghost = el.cloneNode(true);
            ghost.style.cssText = `position:fixed;left:${rect.left}px;top:${rect.top}px;width:${rect.width}px;opacity:0.85;pointer-events:none;z-index:9999;transform:scale(1.03);box-shadow:0 12px 28px rgba(0,0,0,0.35);`;
            document.body.appendChild(ghost);
            touchState = { payload, ghost, offsetX: touch.clientX - rect.left, offsetY: touch.clientY - rect.top };

            if (payload.kind === 'bank-idea') {
              $('idea-bank-drawer').classList.add('-translate-x-full');
              $('drawer-backdrop').classList.add('hidden');
            }
          }, 180);
        }, { passive: true });

        document.addEventListener('touchmove', e => {
          if (!touchState) {
            if (holdTimer) { clearTimeout(holdTimer); holdTimer = null; }
            return;
          }
          e.preventDefault();
          const touch = e.touches[0];
          touchState.ghost.style.left = `${touch.clientX - touchState.offsetX}px`;
          touchState.ghost.style.top = `${touch.clientY - touchState.offsetY}px`;

          document.querySelectorAll('.day-dropzone').forEach(z => z.classList.remove('ring-2', 'ring-orange-500'));
          const hit = document.elementFromPoint(touch.clientX, touch.clientY)?.closest('.day-dropzone');
          if (hit) hit.classList.add('ring-2', 'ring-orange-500');
        }, { passive: false });

        document.addEventListener('touchend', e => {
          if (!touchState) { clearGhost(); return; }
          const touch = e.changedTouches[0];
          const { payload } = touchState;
          clearGhost();

          const zone = document.elementFromPoint(touch.clientX, touch.clientY)?.closest('.day-dropzone');
          const ch = getActiveChannel();
          const toDate = zone?.dataset.dateKey;
          if (!ch || !toDate) return;

          if (payload.kind === 'bank-idea') {
            scheduleIdeaToDate(payload.ideaId, ch.id, toDate);
          } else if (payload.kind === 'scheduled-post' && payload.fromDate !== toDate) {
            const src = getDayEntry(ch.id, payload.fromDate);
            const idx = src.posts.findIndex(p => p.id === payload.postId);
            if (idx !== -1) {
              const [post] = src.posts.splice(idx, 1);
              getDayEntry(ch.id, toDate).posts.push(post);
              saveState();
              renderAll();
            }
          } else if (payload.kind === 'scheduled-task' && payload.fromDate !== toDate) {
            const src = getDayEntry(ch.id, payload.fromDate);
            const idx = src.tasks.findIndex(t => t.id === payload.taskId);
            if (idx !== -1) {
              const [task] = src.tasks.splice(idx, 1);
              getDayEntry(ch.id, toDate).tasks.push(task);
              saveState();
              renderAll();
              showToast(`Moved prep task to ${formatShortDate(parseDateKey(toDate))}`, 'success');
            }
          }
        });

        document.addEventListener('touchcancel', clearGhost);
      }

      function bindEvents() {
        setupTouchDragAndDrop();

        // Keyboard Shortcuts (N = New Idea, Esc = Close Modal/Drawer, Left/Right = Step Period)
        document.addEventListener('keydown', e => {
          const isTyping = ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName);
          if (e.key === 'Escape') {
            document.querySelectorAll('[id$="-modal"]').forEach(m => {
              if (!m.classList.contains('hidden')) closeModal(m.id);
            });
            closeDrawer();
            return;
          }
          if (isTyping || e.metaKey || e.ctrlKey || e.altKey) return;

          if (e.key.toLowerCase() === 'n') {
            e.preventDefault();
            if (window.innerWidth < 1024) {
              $('idea-bank-drawer').classList.remove('-translate-x-full');
              $('drawer-backdrop').classList.remove('hidden');
            }
            $('idea-title-input').focus();
          } else if (e.key === 'ArrowLeft') {
            $('prev-period-btn').click();
          } else if (e.key === 'ArrowRight') {
            $('next-period-btn').click();
          }
        });

        $('theme-toggle-btn').addEventListener('click', () => {
          const isDark = document.documentElement.classList.toggle('dark');
          localStorage.setItem(THEME_KEY, isDark ? 'dark' : 'light');
        });

        $('mobile-bank-btn').addEventListener('click', () => {
          $('idea-bank-drawer').classList.remove('-translate-x-full');
          $('drawer-backdrop').classList.remove('hidden');
        });
        const closeDrawer = () => {
          $('idea-bank-drawer').classList.add('-translate-x-full');
          $('drawer-backdrop').classList.add('hidden');
        };
        $('close-bank-btn').addEventListener('click', closeDrawer);
        $('drawer-backdrop').addEventListener('click', closeDrawer);

        document.querySelectorAll('[data-close-modal]').forEach(b => b.addEventListener('click', () => closeModal(b.dataset.closeModal)));

        // Custom Platform Creation & Manager
        $('add-platform-btn').addEventListener('click', () => {
          addCustomPlatform(window.prompt('New platform name (e.g. DaVinci Resolve, GitHub, Substack):'));
        });
        $('options-add-platform-form').addEventListener('submit', e => {
          e.preventDefault();
          const inp = $('options-new-platform-input');
          addCustomPlatform(inp.value);
          inp.value = '';
        });
        $('custom-platforms-list').addEventListener('click', e => {
          const renBtn = e.target.closest('[data-rename-platform]');
          if (renBtn) {
            const oldName = renBtn.dataset.renamePlatform;
            const newName = (window.prompt(`Rename "${oldName}" to:`, oldName) || '').trim();
            if (!newName || newName === oldName) return;
            if (getAllPlatforms().some(p => p.toLowerCase() === newName.toLowerCase())) {
              return showToast(`"${newName}" already exists.`, 'warning');
            }
            state.customPlatforms = state.customPlatforms.map(p => p === oldName ? newName : p);
            const swapPlat = (item) => {
              if (item.platform === oldName) item.platform = newName;
              if (Array.isArray(item.platforms)) item.platforms = item.platforms.map(p => p === oldName ? newName : p);
            };
            state.ideaBank.forEach(swapPlat);
            state.channels.forEach(c => { if (c.platform === oldName) c.platform = newName; });
            Object.values(state.channelSchedules).forEach(s => Object.values(s.daysByDate || {}).forEach(d => d.posts.forEach(swapPlat)));
            saveState();
            renderAll();
            showToast(`Renamed platform to "${newName}"`, 'success');
            return;
          }
          const delBtn = e.target.closest('[data-delete-platform]');
          if (delBtn) {
            const target = delBtn.dataset.deletePlatform;
            state.customPlatforms = state.customPlatforms.filter(p => p !== target);
            saveState();
            renderAll();
            showToast(`Removed platform "${target}"`);
          }
        });

        // Auth
        const setAuthMode = (mode) => {
          authMode = mode;
          const active = 'py-1.5 rounded-lg text-xs font-bold bg-orange-500 text-white transition';
          const idle = 'py-1.5 rounded-lg text-xs font-bold text-slate-600 dark:text-zinc-300 transition';
          $('tab-login-btn').className = mode === 'login' ? active : idle;
          $('tab-register-btn').className = mode === 'register' ? active : idle;
          $('profile-auth-submit-btn').textContent = mode === 'register' ? 'Create Account & Save Data' : 'Log In & Load Data';
          $('profile-auth-error').classList.add('hidden');
        };
        $('open-profile-btn').addEventListener('click', () => { setAuthMode('login'); openModal('profile-auth-modal'); });
        $('options-open-profile-btn').addEventListener('click', () => { closeModal('options-modal'); setAuthMode('login'); openModal('profile-auth-modal'); });
        $('tab-login-btn').addEventListener('click', () => setAuthMode('login'));
        $('tab-register-btn').addEventListener('click', () => setAuthMode('register'));
        $('sign-out-profile-btn').addEventListener('click', () => { saveAuthSession(null); renderAll(); closeModal('options-modal'); showToast('Signed out.'); });

        $('profile-auth-form').addEventListener('submit', async e => {
          e.preventDefault();
          const email = $('profile-username-input').value.trim();
          const pass = $('profile-password-input').value;
          try {
            const sess = await fbAuthRequest(authMode === 'register' ? 'signUp' : 'signInWithPassword', email, pass);
            saveAuthSession(sess);
            if (authMode === 'register') saveState();
            else await pullStateFromCloud(true, false);
            closeModal('profile-auth-modal');
            renderAll();
            showToast(`Signed in as ${sess.email}!`, 'success');
          } catch (err) {
            $('profile-auth-error').textContent = `Auth error: ${err.message}`;
            $('profile-auth-error').classList.remove('hidden');
          }
        });

        // Options & Push
        $('open-options-btn').addEventListener('click', () => { renderCustomPlatformsManager(); openModal('options-modal'); });
        $('sync-now-btn').addEventListener('click', () => pullStateFromCloud(false, true));

        $('open-push-btn').addEventListener('click', () => {
          $('push-target-select').value = state.pushConfig.target;
          $('ntfy-server-input').value = state.pushConfig.ntfyServer;
          $('ntfy-topic-input').value = state.pushConfig.ntfyTopic;
          $('push-on-schedule-checkbox').checked = state.pushConfig.notifyOnSchedule;
          openModal('push-modal');
        });
        $('request-pc-perm-btn').addEventListener('click', async () => {
          if (!('Notification' in window)) return showToast('Browser does not support notifications.', 'warning');
          const p = await Notification.requestPermission();
          showToast(`PC permission: ${p}`, p === 'granted' ? 'success' : 'warning');
        });
        const getPushForm = () => ({
          target: $('push-target-select').value,
          ntfyServer: $('ntfy-server-input').value.trim().replace(/\/+$/, '') || 'https://ntfy.sh',
          ntfyTopic: $('ntfy-topic-input').value.trim(),
          notifyOnSchedule: $('push-on-schedule-checkbox').checked
        });
        $('send-test-push-btn').addEventListener('click', () => {
          const cfg = getPushForm();
          if (cfg.target === 'off') return showToast('Select a notification target first.', 'warning');
          sendPushNotification('CrunchCodeCalendar Test', `Test alert (${cfg.target})`, cfg);
          showToast('Test push sent', 'success');
        });
        $('push-settings-form').addEventListener('submit', e => {
          e.preventDefault();
          state.pushConfig = getPushForm();
          saveState();
          renderAll();
          closeModal('push-modal');
          showToast('Push settings saved', 'success');
        });

        // Channels
        $('channel-tabs-bar').addEventListener('click', e => {
          if (e.target.closest('#add-channel-plus-btn')) return openChannelModal();
          const ren = e.target.closest('[data-rename-channel]');
          if (ren) return openChannelModal(ren.dataset.renameChannel);
          const rem = e.target.closest('[data-remove-channel]');
          if (rem) {
            pendingRemoveChannelId = rem.dataset.removeChannel;
            const ch = state.channels.find(c => c.id === pendingRemoveChannelId);
            if (ch) { $('remove-channel-name-label').textContent = ch.name; openModal('remove-channel-modal'); }
            return;
          }
          const tab = e.target.closest('[data-select-channel]');
          if (tab) { state.activeChannelId = tab.dataset.selectChannel; saveState(); renderAll(); }
        });

        $('confirm-remove-channel-btn').addEventListener('click', () => {
          const target = state.channels.find(c => c.id === pendingRemoveChannelId);
          closeModal('remove-channel-modal');
          if (!target || state.channels.length <= 1) return;
          const oldLower = target.name.trim().toLowerCase();
          state.channels = state.channels.filter(c => c.id !== target.id);
          delete state.channelSchedules[target.id];
          if (state.activeChannelId === target.id) state.activeChannelId = state.channels[0].id;
          state.ideaBank.forEach(i => { if (i.channelTag.toLowerCase() === oldLower) i.channelTag = ALL_CHANNELS_TAG; });
          saveState();
          renderAll();
          showToast(`Removed "${target.name}"`);
        });

        $('channel-modal-form').addEventListener('submit', e => {
          e.preventDefault();
          const name = $('channel-name-input').value.trim();
          const platform = $('channel-platform-select').value;
          const prepTemplate = parsePrepTemplate($('channel-prep-template-input').value);
          const color = sanitizeColor($('channel-color-input').value, SITE_ACCENT);
          if (!name || name.toLowerCase() === ALL_CHANNELS_TAG.toLowerCase()) return showToast('Invalid channel name.', 'warning');

          if (editingChannelId) {
            const target = state.channels.find(c => c.id === editingChannelId);
            if (!target) return;
            const oldLower = target.name.trim().toLowerCase();
            target.name = name;
            target.platform = platform;
            target.prepTemplate = prepTemplate;
            target.color = color;
            state.ideaBank.forEach(i => { if (i.channelTag.toLowerCase() === oldLower) i.channelTag = name; });
            Object.values(state.channelSchedules).forEach(s => Object.values(s.daysByDate || {}).forEach(d => d.posts.forEach(p => {
              if (p.channelTag.toLowerCase() === oldLower) p.channelTag = name;
            })));
            showToast(`Updated "${name}"`, 'success');
          } else {
            const existing = state.channels.find(c => c.name.trim().toLowerCase() === name.toLowerCase());
            if (existing) {
              existing.color = color;
              existing.prepTemplate = prepTemplate;
              state.activeChannelId = existing.id;
            } else {
              const ch = { id: generateId('chan'), name, platform, color, prepTemplate };
              state.channels.push(ch);
              state.activeChannelId = ch.id;
              state.channelSchedules[ch.id] = { daysByDate: {} };
              showToast(`Added "${name}"`, 'success');
            }
          }
          closeModal('channel-modal');
          saveState();
          renderAll();
        });

        // Idea Bank (Quick-Add Multi-Select Pills + 300-Char Counter)
        $('idea-description-input').addEventListener('input', e => {
          $('quick-add-char-count').textContent = `${e.target.value.length} / ${MAX_NOTE_CHARS}`;
        });

        $('quick-add-types-pills').addEventListener('click', e => {
          const btn = e.target.closest('[data-qa-type]');
          if (!btn) return;
          const val = btn.dataset.qaType;
          if (quickAddTypes.includes(val)) {
            if (quickAddTypes.length > 1) quickAddTypes = quickAddTypes.filter(x => x !== val);
          } else {
            quickAddTypes.push(val);
          }
          renderQuickAddPills();
        });

        $('quick-add-platforms-pills').addEventListener('click', e => {
          const btn = e.target.closest('[data-qa-platform]');
          if (!btn) return;
          const val = btn.dataset.qaPlatform;
          if (quickAddPlatforms.includes(val)) {
            if (quickAddPlatforms.length > 1) quickAddPlatforms = quickAddPlatforms.filter(x => x !== val);
          } else {
            quickAddPlatforms.push(val);
          }
          renderQuickAddPills();
        });

        $('quick-add-idea-form').addEventListener('submit', e => {
          e.preventDefault();
          const title = $('idea-title-input').value.trim();
          if (!title) return;
          const rawUrl = $('idea-doc-url-input').value.trim();
          const docUrl = normalizeDocUrl(rawUrl);
          if (rawUrl && !docUrl) return showToast('Enter a valid http/https link.', 'warning');

          const platforms = quickAddPlatforms.length ? [...quickAddPlatforms] : ['YouTube'];
          const types = quickAddTypes.length ? [...quickAddTypes] : ['Long Form'];
          state.ideaBank.unshift({
            id: generateId('idea'),
            title,
            description: $('idea-description-input').value.trim().slice(0, MAX_NOTE_CHARS),
            docUrl,
            platform: platforms[0],
            platforms,
            type: types[0],
            types,
            channelTag: sanitizeTag($('idea-channel-tag-select').value),
            isSponsored: $('idea-sponsor-checkbox').checked || types.includes('Brand Deal'),
            duration: $('idea-duration-input').value.trim()
          });
          e.target.reset();
          $('quick-add-char-count').textContent = `0 / ${MAX_NOTE_CHARS}`;
          saveState();
          renderAll();
          showToast('Added to Idea Bank', 'success');
        });

        ['bank-search-input', 'bank-filter-tag', 'bank-filter-platform', 'bank-filter-type'].forEach(id => {
          $(id).addEventListener(id === 'bank-search-input' ? 'input' : 'change', renderIdeaBank);
        });

        const bankList = $('idea-bank-list');
        bankList.addEventListener('dblclick', e => {
          if (e.target.closest('button, a, [data-action="cycle-tag"]')) return;
          const card = e.target.closest('.idea-card');
          if (card) openItemModal('bank', card.dataset.ideaId);
        });
        bankList.addEventListener('click', e => {
          const btn = e.target.closest('[data-action]');
          if (!btn) return;
          const { action, id } = btn.dataset;
          if (action === 'cycle-tag') {
            const idea = state.ideaBank.find(i => i.id === id);
            if (!idea) return;
            const tags = [ALL_CHANNELS_TAG, ...state.channels.map(c => sanitizeTag(c.name))];
            const idx = tags.findIndex(t => t.toLowerCase() === sanitizeTag(idea.channelTag).toLowerCase());
            idea.channelTag = tags[(idx + 1) % tags.length];
            saveState();
            renderAll();
          } else if (action === 'schedule-idea') openScheduleModal(id);
          else if (action === 'edit-idea') openItemModal('bank', id);
          else if (action === 'delete-idea') {
            state.ideaBank = state.ideaBank.filter(i => i.id !== id);
            saveState();
            renderAll();
          }
        });
        bankList.addEventListener('dragstart', e => {
          const card = e.target.closest('.idea-card');
          if (!card || e.target.closest('a, button')) return e.preventDefault();
          e.dataTransfer.setData('text/plain', JSON.stringify({ kind: 'bank-idea', ideaId: card.dataset.ideaId }));
        });

        $('open-bulk-modal-btn').addEventListener('click', () => { populateStaticDropdowns(); populateTagDropdowns(); openModal('bulk-modal'); });
        $('bulk-paste-form').addEventListener('submit', e => {
          e.preventDefault();
          const lines = $('bulk-textarea').value.split(/\r?\n/).map(l => l.replace(/^[-*•\d.)\s]+/, '').trim()).filter(Boolean);
          if (!lines.length) return;
          const channelTag = sanitizeTag($('bulk-tag-select').value);
          const platform = $('bulk-platform-select').value;
          const type = $('bulk-type-select').value;
          lines.reverse().forEach(title => state.ideaBank.unshift({
            id: generateId('idea'), title, description: '', docUrl: '', platform, platforms: [platform], type, types: [type], channelTag, isSponsored: type === 'Brand Deal', duration: ''
          }));
          $('bulk-textarea').value = '';
          closeModal('bulk-modal');
          saveState();
          renderAll();
          showToast(`Imported ${lines.length} ideas!`, 'success');
        });

        // Unified Item Modal (300-Char Counter + Default-Open Dropdown)
        $('item-modal-description').addEventListener('input', updateModalCharCount);

        $('item-modal-types-pills').addEventListener('click', e => {
          const btn = e.target.closest('[data-toggle-modal-type]');
          if (!btn) return;
          const val = btn.dataset.toggleModalType;
          if (modalSelectedTypes.includes(val)) {
            if (modalSelectedTypes.length > 1) modalSelectedTypes = modalSelectedTypes.filter(x => x !== val);
          } else {
            modalSelectedTypes.push(val);
          }
          renderModalMultiPills();
        });

        $('item-modal-platforms-pills').addEventListener('click', e => {
          const btn = e.target.closest('[data-toggle-modal-platform]');
          if (!btn) return;
          const val = btn.dataset.toggleModalPlatform;
          if (modalSelectedPlatforms.includes(val)) {
            if (modalSelectedPlatforms.length > 1) modalSelectedPlatforms = modalSelectedPlatforms.filter(x => x !== val);
          } else {
            modalSelectedPlatforms.push(val);
          }
          renderModalMultiPills();
        });

        $('item-modal-url').addEventListener('input', e => {
          const href = normalizeDocUrl(e.target.value);
          $('item-modal-open-url').href = href || '#';
          $('item-modal-open-url').classList.toggle('hidden', !href);
        });
        $('item-modal-schedule-btn').addEventListener('click', () => {
          if (activeItemTarget?.source !== 'bank') return;
          const id = activeItemTarget.id;
          closeModal('item-modal');
          openScheduleModal(id);
        });
        $('item-modal-form').addEventListener('submit', e => {
          e.preventDefault();
          if (!activeItemTarget) return;
          const rawUrl = $('item-modal-url').value.trim();
          const docUrl = normalizeDocUrl(rawUrl);
          if (rawUrl && !docUrl) return showToast('Enter a valid http/https link.', 'warning');

          const item = activeItemTarget.source === 'bank'
            ? state.ideaBank.find(i => i.id === activeItemTarget.id)
            : getActiveChannel() && getDayEntry(getActiveChannel().id, activeItemTarget.dateKey).posts.find(p => p.id === activeItemTarget.id);
          if (!item) return;

          const types = modalSelectedTypes.length ? [...modalSelectedTypes] : ['Long Form'];
          const platforms = modalSelectedPlatforms.length ? [...modalSelectedPlatforms] : ['YouTube'];

          Object.assign(item, {
            title: $('item-modal-title').value.trim(),
            platform: platforms[0],
            platforms,
            type: types[0],
            types,
            channelTag: sanitizeTag($('item-modal-tag').value),
            duration: $('item-modal-duration').value.trim(),
            docUrl,
            isSponsored: $('item-modal-sponsor').checked || types.includes('Brand Deal'),
            description: $('item-modal-description').value.trim().slice(0, MAX_NOTE_CHARS)
          });
          saveState();
          renderAll();
          closeModal('item-modal');
          showToast('Saved changes', 'success');
        });

        // Schedule Modal
        $('schedule-day-buttons').addEventListener('click', e => {
          const btn = e.target.closest('[data-pick-date]');
          if (!btn || !schedulingIdeaId) return;
          scheduleIdeaToDate(schedulingIdeaId, $('schedule-channel-select').value, btn.dataset.pickDate);
          schedulingIdeaId = null;
          closeModal('schedule-modal');
        });

        // Calendar Container
        const cal = $('calendar-view-container');
        cal.addEventListener('dblclick', e => {
          if (e.target.closest('button, input, form, a')) return;
          const card = e.target.closest('.scheduled-post-card');
          if (card) openItemModal('week', card.dataset.postId, card.dataset.fromDate);
        });
        cal.addEventListener('click', e => {
          if (e.target.closest('[data-open-add-channel="true"]')) return openChannelModal();
          const btn = e.target.closest('[data-action]');
          const ch = getActiveChannel();
          if (!btn || !ch) return;
          const { action, date, id } = btn.dataset;
          const day = getDayEntry(ch.id, date);
          if (action === 'toggle-post') {
            const p = day.posts.find(x => x.id === id);
            if (p) { p.completed = !p.completed; saveState(); renderAll(); }
          } else if (action === 'toggle-task') {
            const t = day.tasks.find(x => x.id === id);
            if (t) { t.completed = !t.completed; saveState(); renderAll(); }
          } else if (action === 'generate-prep') {
            const steps = ch.prepTemplate || DEFAULT_PREP_STEPS;
            const existingLower = new Set(day.tasks.map(t => t.text.trim().toLowerCase()));
            let added = 0;
            steps.forEach(step => {
              if (!existingLower.has(step.toLowerCase())) {
                day.tasks.push({ id: generateId('task'), text: step, completed: false });
                added++;
              }
            });
            if (added > 0) {
              saveState();
              renderAll();
              showToast(`Added ${added} prep task(s) from ${ch.name} template`, 'success');
            } else {
              showToast('Template prep tasks already exist on this day', 'info');
            }
          } else if (action === 'unschedule-post') {
            const idx = day.posts.findIndex(p => p.id === id);
            if (idx !== -1) {
              const [post] = day.posts.splice(idx, 1);
              state.ideaBank.unshift({ ...post, id: generateId('idea'), completed: undefined });
              saveState();
              renderAll();
              showToast('Moved back to Idea Bank');
            }
          } else if (action === 'edit-post') openItemModal('week', id, date);
          else if (action === 'delete-post') { day.posts = day.posts.filter(p => p.id !== id); saveState(); renderAll(); }
          else if (action === 'delete-task') { day.tasks = day.tasks.filter(t => t.id !== id); saveState(); renderAll(); }
        });
        cal.addEventListener('submit', e => {
          const form = e.target.closest('[data-action="add-task-form"]');
          const ch = getActiveChannel();
          if (!form || !ch) return;
          e.preventDefault();
          const inp = form.querySelector('input');
          if (!inp.value.trim()) return;
          getDayEntry(ch.id, form.dataset.date).tasks.push({ id: generateId('task'), text: inp.value.trim(), completed: false });
          inp.value = '';
          saveState();
          renderAll();
        });
        cal.addEventListener('dragstart', e => {
          if (e.target.closest('input, button, a')) return e.preventDefault();

          const postCard = e.target.closest('.scheduled-post-card');
          if (postCard) {
            e.dataTransfer.setData('text/plain', JSON.stringify({
              kind: 'scheduled-post',
              postId: postCard.dataset.postId,
              fromDate: postCard.dataset.fromDate
            }));
            return;
          }

          const taskCard = e.target.closest('.scheduled-task-card');
          if (taskCard) {
            e.dataTransfer.setData('text/plain', JSON.stringify({
              kind: 'scheduled-task',
              taskId: taskCard.dataset.taskId,
              fromDate: taskCard.dataset.fromDate
            }));
          }
        });
        cal.addEventListener('dragover', e => {
          const zone = e.target.closest('.day-dropzone');
          if (zone) { e.preventDefault(); zone.classList.add('ring-2', 'ring-orange-500'); }
        });
        cal.addEventListener('dragleave', e => {
          const zone = e.target.closest('.day-dropzone');
          if (zone) zone.classList.remove('ring-2', 'ring-orange-500');
        });
        cal.addEventListener('drop', e => {
          const zone = e.target.closest('.day-dropzone');
          if (!zone) return;
          e.preventDefault();
          zone.classList.remove('ring-2', 'ring-orange-500');
          const ch = getActiveChannel();
          const toDate = zone.dataset.dateKey;
          if (!ch || !toDate) return;
          try {
            const data = JSON.parse(e.dataTransfer.getData('text/plain'));
            if (data.kind === 'bank-idea') {
              scheduleIdeaToDate(data.ideaId, ch.id, toDate);
            } else if (data.kind === 'scheduled-post' && data.fromDate !== toDate) {
              const src = getDayEntry(ch.id, data.fromDate);
              const idx = src.posts.findIndex(p => p.id === data.postId);
              if (idx !== -1) {
                const [post] = src.posts.splice(idx, 1);
                getDayEntry(ch.id, toDate).posts.push(post);
                saveState();
                renderAll();
              }
            } else if (data.kind === 'scheduled-task' && data.fromDate !== toDate) {
              const src = getDayEntry(ch.id, data.fromDate);
              const idx = src.tasks.findIndex(t => t.id === data.taskId);
              if (idx !== -1) {
                const [task] = src.tasks.splice(idx, 1);
                getDayEntry(ch.id, toDate).tasks.push(task);
                saveState();
                renderAll();
                showToast(`Moved prep task to ${formatShortDate(parseDateKey(toDate))}`, 'success');
              }
            }
          } catch {}
        });

        // Navigation & Rollover (Returns uncompleted posts to Bank + carries uncompleted prep tasks to next Monday)
        $('view-weekly-btn').addEventListener('click', () => { state.calendarViewMode = 'weekly'; saveState(); renderAll(); });
        $('view-monthly-btn').addEventListener('click', () => {
          state.calendarViewMode = 'monthly';
          const mon = parseDateKey(state.activeWeekKey);
          state.activeMonthKey = `${mon.getFullYear()}-${String(mon.getMonth() + 1).padStart(2, '0')}`;
          saveState();
          renderAll();
        });
        $('prev-period-btn').addEventListener('click', () => {
          if (state.calendarViewMode === 'monthly') {
            const d = addMonths(parseDateKey(`${state.activeMonthKey}-01`), -1);
            state.activeMonthKey = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
          } else {
            state.activeWeekKey = formatDateKey(addDays(parseDateKey(state.activeWeekKey), -7));
          }
          saveState();
          renderAll();
        });
        $('next-period-btn').addEventListener('click', () => {
          if (state.calendarViewMode === 'monthly') {
            const d = addMonths(parseDateKey(`${state.activeMonthKey}-01`), 1);
            state.activeMonthKey = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`;
          } else {
            state.activeWeekKey = formatDateKey(addDays(parseDateKey(state.activeWeekKey), 7));
          }
          saveState();
          renderAll();
        });
        $('current-period-btn').addEventListener('click', () => {
          const today = new Date();
          state.activeWeekKey = formatDateKey(getMondayOfWeek(today));
          state.activeMonthKey = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`;
          saveState();
          renderAll();
        });
        $('rollover-btn').addEventListener('click', () => {
          const mon = parseDateKey(state.activeWeekKey);
          const nextMonKey = formatDateKey(addDays(mon, 7));
          let postCount = 0;
          let taskCount = 0;

          for (let i = 0; i < 7; i++) {
            const k = formatDateKey(addDays(mon, i));
            state.channels.forEach(ch => {
              const day = getDayEntry(ch.id, k);
              day.posts = day.posts.filter(p => {
                if (p.completed) return true;
                state.ideaBank.unshift({ ...p, id: generateId('idea'), completed: undefined });
                postCount++;
                return false;
              });
              day.tasks = day.tasks.filter(t => {
                if (t.completed) return true;
                getDayEntry(ch.id, nextMonKey).tasks.push(t);
                taskCount++;
                return false;
              });
            });
          }
          state.activeWeekKey = nextMonKey;
          saveState();
          renderAll();
          showToast(`Rollover: ${postCount} post(s) returned to bank, ${taskCount} prep task(s) moved to Monday.`, 'success');
        });

        // Export / Import / Reset
        $('export-json-btn').addEventListener('click', () => {
          const a = document.createElement('a');
          a.href = URL.createObjectURL(new Blob([JSON.stringify(state, null, 2)], { type: 'application/json' }));
          a.download = `crunchcode-calendar-${formatDateKey(new Date())}.json`;
          a.click();
          URL.revokeObjectURL(a.href);
        });
        $('import-json-input').addEventListener('change', e => {
          const file = e.target.files[0];
          if (!file) return;
          const reader = new FileReader();
          reader.onload = evt => {
            try {
              const data = JSON.parse(evt.target.result);
              if (!Array.isArray(data?.channels)) throw new Error();
              state = normalizeState(data);
              saveState();
              renderAll();
              closeModal('options-modal');
              showToast('Backup restored!', 'success');
            } catch { showToast('Invalid JSON backup.', 'error'); }
          };
          reader.readAsText(file);
          e.target.value = '';
        });
        $('clear-fresh-btn').addEventListener('click', () => {
          state = createBlankState();
          saveState();
          renderAll();
          closeModal('options-modal');
          showToast('Cleared all data to blank slate');
        });

        document.addEventListener('visibilitychange', () => {
          if (!document.hidden && authSession) pullStateFromCloud(false, false);
        });
        window.setInterval(() => {
          if (!document.hidden && authSession) pullStateFromCloud(false, false);
        }, 5000);
      }

      if (localStorage.getItem(THEME_KEY) === 'light') {
        document.documentElement.classList.remove('dark');
      }
      bindEvents();
      renderAll();
      if (authSession?.idToken) pullStateFromCloud(true, false);
    })();
  </script>

  <script>
    if ('serviceWorker' in navigator) {
      window.addEventListener('load', () => {
        navigator.serviceWorker.register('./sw.js').catch(err => console.error('SW failed:', err));
      });
    }
  </script>
</body>
</html>"""


def render_html() -> str:
    """Substitute Python configuration constants into the HTML template."""
    return (
        HTML_TEMPLATE.replace("__STORAGE_KEY__", STORAGE_KEY)
        .replace("__THEME_KEY__", THEME_KEY)
        .replace("__FIREBASE_DB_URL__", FIREBASE_DB_URL)
        .replace("__FIREBASE_WEB_API_KEY__", FIREBASE_WEB_API_KEY)
    )


class PlannerRequestHandler(http.server.BaseHTTPRequestHandler):
    """HTTP handler serving CrunchCodeCalendar HTML and local PWA assets."""

    html_payload: str = ""
    asset_dir: Path = Path(".")
    mime_map: dict[str, str] = {
        "manifest.json": "application/manifest+json; charset=utf-8",
        "sw.js": "application/javascript; charset=utf-8",
        "icon-192.png": "image/png",
        "icon-512.png": "image/png",
    }

    def do_GET(self) -> None:
        clean_path = self.path.split("?", 1)[0].lstrip("/")
        if clean_path in self.mime_map:
            asset_path = self.asset_dir / clean_path
            if asset_path.exists():
                payload = asset_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", self.mime_map[clean_path])
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return

        raw_bytes = self.html_payload.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw_bytes)))
        self.end_headers()
        self.wfile.write(raw_bytes)

    def log_message(self, format: str, *args: object) -> None:
        return


class ReusableTCPServer(socketserver.TCPServer):
    """TCP server with SO_REUSEADDR enabled for fast restarts."""

    allow_reuse_address = True


def main() -> None:
    """Generate PWA assets and index.html, then start the local preview server."""
    script_dir = Path(__file__).resolve().parent
    write_pwa_assets(script_dir)

    html_payload = render_html()
    try:
        (script_dir / "index.html").write_text(html_payload, encoding="utf-8")
    except OSError as exc:
        print(f"Warning: could not write index.html: {exc}")

    PlannerRequestHandler.html_payload = html_payload
    PlannerRequestHandler.asset_dir = script_dir

    local_url = f"http://{LOCAL_HOST}:{PORT}"
    try:
        server = ReusableTCPServer((BIND_HOST, PORT), PlannerRequestHandler)
    except OSError as exc:
        print(f"Could not bind to port {PORT}: {exc}")
        return

    print(f"CrunchCodeCalendar running locally at {local_url} (bound on {BIND_HOST}:{PORT})")
    print(f"Generated index.html, manifest.json, sw.js, icon-192.png, and icon-512.png in {script_dir}")
    print(f"Firebase Realtime Database: {FIREBASE_DB_URL}")
    print("Press Ctrl+C in this window to stop.")

    if os.environ.get("NO_BROWSER") != "1":
        browser_timer = threading.Timer(0.6, lambda: webbrowser.open(local_url))
        browser_timer.daemon = True
        browser_timer.start()

    try:
        with server:
            server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping CrunchCodeCalendar...")
        server.shutdown()
        print("Stopped.")


if __name__ == "__main__":
    main()