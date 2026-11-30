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
    """Build a single PNG chunk with length, type, data, and CRC32."""
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def write_cc_icon_png(target_path: Path, size: int) -> None:
    """Generate a brand-colored 'CC' app icon PNG using the Python standard library."""
    bg_dark = (24, 24, 27, 255)
    card_orange = (249, 115, 22, 255)
    fg_white = (255, 255, 255, 255)

    pad = max(2, size // 8)
    radius = max(4, size // 5)

    glyph_c = [
        "01110",
        "10001",
        "10000",
        "10000",
        "10000",
        "10001",
        "01110",
    ]
    glyph_w = len(glyph_c[0])
    glyph_h = len(glyph_c)
    gap = max(1, size // 32)
    inner_w = max(1, size - 2 * pad)
    cell = max(1, (inner_w - gap) // (glyph_w * 2))
    total_w = glyph_w * 2 * cell + gap
    total_h = glyph_h * cell
    start_x = (size - total_w) // 2
    start_y = (size - total_h) // 2

    rows: list[bytes] = []
    for y in range(size):
        row = bytearray()
        row.append(0)
        for x in range(size):
            in_box = (pad <= x < size - pad) and (pad <= y < size - pad)
            in_rounded = in_box
            if in_box:
                dx = 0
                if x < pad + radius:
                    dx = (pad + radius) - x
                elif x >= size - pad - radius:
                    dx = x - (size - pad - radius - 1)
                dy = 0
                if y < pad + radius:
                    dy = (pad + radius) - y
                elif y >= size - pad - radius:
                    dy = y - (size - pad - radius - 1)
                if dx > 0 and dy > 0 and (dx * dx + dy * dy > radius * radius):
                    in_rounded = False

            pixel = card_orange if in_rounded else bg_dark

            if in_rounded and start_x <= x < start_x + total_w and start_y <= y < start_y + total_h:
                gx = (x - start_x) // cell
                gy = (y - start_y) // cell
                c2_start = glyph_w + (gap + cell - 1) // cell
                if 0 <= gy < glyph_h:
                    if 0 <= gx < glyph_w and glyph_c[gy][gx] == "1":
                        pixel = fg_white
                    elif c2_start <= gx < c2_start + glyph_w and glyph_c[gy][gx - c2_start] == "1":
                        pixel = fg_white

            row.extend(pixel)
        rows.append(bytes(row))

    raw_image = b"".join(rows)
    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(raw_image, level=6)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )
    target_path.write_bytes(png_bytes)


def write_web_manifest(target_path: Path) -> None:
    """Write a PWA manifest.json file for PWABuilder Android packaging."""
    manifest_data = {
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
            {
                "src": "icon-192.png",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any maskable",
            },
            {
                "src": "icon-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any maskable",
            },
        ],
    }
    target_path.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")


SERVICE_WORKER_JS: str = r"""const CACHE_NAME = 'crunchcode-calendar-v1';
const ASSETS_TO_CACHE = [
  './',
  './index.html',
  './manifest.json',
  './icon-192.png',
  './icon-512.png'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(ASSETS_TO_CACHE))
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((key) => key !== CACHE_NAME)
          .map((key) => caches.delete(key))
      )
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  if (event.request.method !== 'GET') return;

  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;

  event.respondWith(
    caches.match(event.request).then((cachedResponse) => {
      if (cachedResponse) return cachedResponse;
      return fetch(event.request).catch(() => caches.match('./index.html'));
    })
  );
});
"""


def write_service_worker(target_path: Path) -> None:
    """Write the PWA service worker file (sw.js)."""
    target_path.write_text(SERVICE_WORKER_JS, encoding="utf-8")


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
      theme: {
        extend: {
          fontFamily: {
            sans: ['Inter', 'system-ui', 'sans-serif'],
          },
          colors: {
            brand: {
              50: '#fff7ed',
              100: '#ffedd5',
              400: '#fb923c',
              500: '#f97316',
              600: '#ea580c',
            }
          }
        }
      }
    };
  </script>
</head>
<body class="bg-slate-50 text-slate-900 dark:bg-zinc-950 dark:text-zinc-100 font-sans antialiased selection:bg-orange-500 selection:text-white transition-colors duration-200">

  <!-- Toast Notification Container -->
  <div id="toast-container" class="fixed bottom-4 right-4 z-50 flex flex-col gap-2 pointer-events-none max-w-sm w-full px-4 sm:px-0"></div>

  <!-- Firebase Auth Login / Create Modal -->
  <div id="profile-auth-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-zinc-950/85 backdrop-blur-md">
    <div class="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <div>
          <h2 class="font-bold text-base">Creator Cloud Account</h2>
          <p class="text-xs text-slate-500 dark:text-zinc-400 mt-0.5">Sign in with your Firebase Email &amp; Password on PC and phone to sync.</p>
        </div>
        <button id="close-profile-auth-btn" type="button" data-close-modal="profile-auth-modal" aria-label="Close Profile Modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">
          <svg class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
      </div>

      <div class="p-4 space-y-4">
        <div class="grid grid-cols-2 gap-1.5 p-1 rounded-xl bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700">
          <button id="tab-login-btn" type="button" class="py-1.5 rounded-lg text-xs font-bold bg-orange-500 text-white transition">Log In</button>
          <button id="tab-register-btn" type="button" class="py-1.5 rounded-lg text-xs font-bold text-slate-600 dark:text-zinc-300 transition">Create Account</button>
        </div>

        <form id="profile-auth-form" class="space-y-3">
          <div>
            <label for="profile-username-input" class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Email Address</label>
            <input id="profile-username-input" type="email" autocomplete="email" required placeholder="you@example.com" class="w-full px-3 py-2 rounded-xl text-sm bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
          </div>
          <div>
            <label for="profile-password-input" class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Password (6+ characters)</label>
            <input id="profile-password-input" type="password" autocomplete="current-password" minlength="6" required placeholder="Enter account password..." class="w-full px-3 py-2 rounded-xl text-sm bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
          </div>
          <p id="profile-auth-error" class="text-xs font-semibold text-red-500 hidden"></p>
          <button id="profile-auth-submit-btn" type="submit" class="w-full py-2.5 px-4 rounded-xl bg-orange-500 hover:bg-orange-600 text-white font-semibold text-xs sm:text-sm shadow-sm transition">
            Log In &amp; Load Data
          </button>
        </form>
      </div>
    </div>
  </div>

  <!-- Top Navigation Header -->
  <header class="sticky top-0 z-30 border-b border-slate-200 dark:border-zinc-800 bg-white/90 dark:bg-zinc-900/90 backdrop-blur-md">
    <div class="max-w-[1600px] mx-auto px-4 py-3 flex flex-wrap items-center justify-between gap-4">

      <!-- Brand Title & Mobile Idea Bank Toggle -->
      <div class="flex items-center gap-3">
        <button id="mobile-bank-btn" type="button" class="lg:hidden inline-flex items-center gap-2 px-3 py-2 rounded-xl bg-orange-500 hover:bg-orange-600 text-white font-semibold text-sm shadow-sm transition">
          <svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2.2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M9.663 17h4.673M12 3v1m6.364 1.636l-.707.707M21 12h-1M4 12H3m3.343-5.657l-.707-.707m2.828 9.9a5 5 0 117.072 0l-.548.547A3.374 3.374 0 0014 18.469V19a2 2 0 11-4 0v-.531c0-.895-.356-1.754-.988-2.386l-.548-.547z"/></svg>
          <span>Idea Bank</span>
          <span id="mobile-bank-count" class="px-1.5 py-0.5 text-xs rounded-full bg-white/20">0</span>
        </button>

        <div class="flex items-center gap-2.5">
          <div class="w-9 h-9 rounded-xl bg-gradient-to-br from-orange-500 to-amber-600 flex items-center justify-center text-white font-extrabold text-sm tracking-tight shadow-md shadow-orange-500/20">
            CC
          </div>
          <div>
            <div class="flex items-center gap-2">
              <h1 class="font-extrabold text-base sm:text-lg tracking-tight leading-none">CrunchCodeCalendar</h1>
              <span id="active-profile-pill" class="hidden sm:inline-block text-[11px] font-semibold uppercase tracking-wider px-2 py-0.5 rounded-full bg-orange-500/10 text-orange-600 dark:text-orange-400 border border-orange-500/20">Guest</span>
            </div>
            <p class="text-xs text-slate-500 dark:text-zinc-400 mt-0.5 hidden sm:block">Mon–Sun Production &bull; Weekly &amp; Monthly Calendar &bull; Per-Channel HUD</p>
          </div>
        </div>
      </div>

      <!-- View Mode Switcher + Period Navigation + Sunday Rollover -->
      <div class="flex flex-wrap items-center gap-2 order-3 md:order-2 w-full md:w-auto justify-between md:justify-center">
        <div class="inline-flex items-center rounded-xl bg-slate-100 dark:bg-zinc-800/90 p-1 border border-slate-200 dark:border-zinc-700/70">
          <button id="view-weekly-btn" type="button" class="px-2.5 py-1.5 rounded-lg text-xs font-bold transition bg-orange-500 text-white shadow-2xs">
            Weekly
          </button>
          <button id="view-monthly-btn" type="button" class="px-2.5 py-1.5 rounded-lg text-xs font-bold transition text-slate-600 dark:text-zinc-300 hover:bg-white dark:hover:bg-zinc-700">
            Monthly
          </button>
        </div>

        <div class="inline-flex items-center rounded-xl bg-slate-100 dark:bg-zinc-800/90 p-1 border border-slate-200 dark:border-zinc-700/70">
          <button id="prev-period-btn" type="button" title="Previous Period" class="p-2 rounded-lg hover:bg-white dark:hover:bg-zinc-700 text-slate-600 dark:text-zinc-300 transition">
            <svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2.2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M15 19l-7-7 7-7"/></svg>
          </button>
          <button id="current-period-btn" type="button" class="px-3 py-1.5 text-xs sm:text-sm font-semibold text-slate-800 dark:text-zinc-100 hover:bg-white dark:hover:bg-zinc-700 rounded-lg transition whitespace-nowrap">
            <span id="period-range-label">Mon – Sun</span>
          </button>
          <button id="next-period-btn" type="button" title="Next Period" class="p-2 rounded-lg hover:bg-white dark:hover:bg-zinc-700 text-slate-600 dark:text-zinc-300 transition">
            <svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2.2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M9 5l7 7-7 7"/></svg>
          </button>
        </div>

        <button id="rollover-btn" type="button" title="Move uncompleted Mon–Sun posts back to the Idea Bank and advance to next week" class="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold bg-amber-500/10 hover:bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/30 transition">
          <svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg>
          <span>Sunday Rollover</span>
        </button>
      </div>

      <!-- Right Controls: Profile Button + Sync Now + Push Setup + Options Menu & Theme Toggle -->
      <div class="flex items-center gap-2 order-2 md:order-3">
        <button id="open-profile-btn" type="button" title="Sign in or create an account to sync across PC and phone" class="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold bg-orange-500/15 hover:bg-orange-500/25 text-orange-700 dark:text-orange-300 border border-orange-500/30 transition">
          <svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M16 7a4 4 0 11-8 0 4 4 0 018 0zM12 14a7 7 0 00-7 7h14a7 7 0 00-7-7z"/></svg>
          <span id="profile-btn-label" class="hidden sm:inline">Log In</span>
        </button>

        <button id="sync-now-btn" type="button" title="Sync profile state immediately" class="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30 transition">
          <svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"/></svg>
          <span class="hidden sm:inline">Sync Now</span>
        </button>

        <button id="open-push-btn" type="button" title="Configure PC, Cellphone, or Both push notifications" class="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold bg-orange-500/10 hover:bg-orange-500/20 text-orange-600 dark:text-orange-400 border border-orange-500/25 transition">
          <svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M15 17h5l-1.405-1.405A2.032 2.032 0 0118 14.158V11a6.002 6.002 0 00-4-5.659V5a2 2 0 10-4 0v.341C7.67 6.165 6 8.388 6 11v3.159c0 .538-.214 1.055-.595 1.436L4 17h5m6 0v1a3 3 0 11-6 0v-1m6 0H9"/></svg>
          <span id="push-status-label" class="hidden sm:inline">Push: Off</span>
        </button>

        <button id="open-options-btn" type="button" title="Account actions, clear data, backup & tools" class="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold bg-slate-100 hover:bg-slate-200 dark:bg-zinc-800 dark:hover:bg-zinc-700 text-slate-700 dark:text-zinc-200 border border-slate-200 dark:border-zinc-700 transition">
          <svg class="w-4 h-4 text-sky-500" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M12 6V4m0 2a2 2 0 100 4m0-4a2 2 0 110 4m-6 8a2 2 0 100-4m0 4a2 2 0 110-4m0 4v2m0-6V4m6 6v10m6-2a2 2 0 100-4m0 4a2 2 0 110-4m0 4v2m0-6V4"/></svg>
          <span class="hidden sm:inline">Options</span>
        </button>

        <button id="theme-toggle-btn" type="button" aria-label="Toggle Light/Dark Mode" class="p-2 rounded-xl bg-slate-100 hover:bg-slate-200 dark:bg-zinc-800 dark:hover:bg-zinc-700 text-slate-700 dark:text-zinc-200 border border-slate-200 dark:border-zinc-700 transition">
          <svg id="icon-sun" class="w-4 h-4 hidden dark:block text-amber-400" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z"/></svg>
          <svg id="icon-moon" class="w-4 h-4 block dark:hidden text-slate-700" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z"/></svg>
        </button>
      </div>

    </div>
  </header>

  <!-- Main Workspace Layout -->
  <div id="workspace-container" class="max-w-[1600px] mx-auto flex flex-col lg:flex-row lg:items-start min-h-[calc(100vh-65px)]">

    <!-- Mobile Backdrop -->
    <div id="drawer-backdrop" class="fixed inset-0 bg-black/60 backdrop-blur-xs z-40 hidden lg:hidden"></div>

    <!-- LEFT SIDEBAR: IDEA BANK -->
    <aside id="idea-bank-drawer" class="fixed lg:static inset-y-0 left-0 z-50 w-[90vw] max-w-[370px] lg:w-[360px] xl:w-[380px] shrink-0 bg-white dark:bg-zinc-900 border-r border-slate-200 dark:border-zinc-800 flex flex-col overflow-hidden transform -translate-x-full lg:translate-x-0 transition-transform duration-200 ease-out">

      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between shrink-0">
        <div class="flex items-center gap-2">
          <span class="w-2.5 h-2.5 rounded-full bg-orange-500"></span>
          <h2 class="font-bold text-base tracking-tight">Idea Bank</h2>
          <span id="bank-total-badge" class="text-xs font-semibold px-2 py-0.5 rounded-full bg-slate-100 dark:bg-zinc-800 text-slate-600 dark:text-zinc-300">0</span>
        </div>
        <div class="flex items-center gap-1.5">
          <button id="open-bulk-modal-btn" type="button" class="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-orange-500/10 hover:bg-orange-500/20 text-orange-600 dark:text-orange-400 border border-orange-500/20 transition">
            <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" stroke-width="2.2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2"/></svg>
            <span>Bulk Paste</span>
          </button>
          <button id="close-bank-btn" type="button" class="lg:hidden p-1.5 rounded-lg text-slate-500 hover:bg-slate-100 dark:hover:bg-zinc-800">
            <svg class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
          </button>
        </div>
      </div>

      <form id="quick-add-idea-form" class="p-4 bg-slate-50/70 dark:bg-zinc-900/50 border-b border-slate-200 dark:border-zinc-800 space-y-2.5 shrink-0">
        <div>
          <input id="idea-title-input" type="text" required placeholder="Title or idea..." class="w-full px-3 py-2.5 rounded-xl text-sm bg-white dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500 placeholder:text-slate-400 dark:placeholder:text-zinc-500" />
        </div>

        <div>
          <textarea id="idea-description-input" rows="2" placeholder="Description, script notes, or outline (double-click idea to open document view)..." class="w-full px-3 py-2 rounded-xl text-xs bg-white dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500 placeholder:text-slate-400 dark:placeholder:text-zinc-500 resize-none"></textarea>
        </div>

        <div>
          <input id="idea-doc-url-input" type="url" aria-label="Google Doc or Reference Link" placeholder="Google Doc link (paste URL here to open in new tab)..." class="w-full px-3 py-2 rounded-xl text-xs bg-white dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-sky-500 placeholder:text-slate-400 dark:placeholder:text-zinc-500" />
        </div>

        <div class="grid grid-cols-2 gap-2">
          <select id="idea-platform-select" aria-label="Platform" class="px-2.5 py-2 rounded-xl text-xs font-medium bg-white dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500">
            <option value="YouTube">YouTube</option>
            <option value="Twitch">Twitch</option>
            <option value="Instagram">Instagram</option>
            <option value="TikTok">TikTok</option>
            <option value="X">X (Twitter)</option>
            <option value="Podcast">Podcast</option>
          </select>

          <select id="idea-type-select" aria-label="Format / Length" class="px-2.5 py-2 rounded-xl text-xs font-medium bg-white dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500">
            <option value="Long Form">Long Form</option>
            <option value="Short Form">Short Form</option>
            <option value="Livestream">Livestream</option>
            <option value="Social Post">Social Post</option>
            <option value="Brand Deal">Brand Deal</option>
            <option value="Blog/Newsletter">Blog / Newsletter</option>
          </select>
        </div>

        <div class="space-y-1">
          <label for="idea-channel-tag-select" class="block text-[11px] font-semibold text-slate-500 dark:text-zinc-400">Channel Tag (Pins matching ideas to top of channel)</label>
          <select id="idea-channel-tag-select" aria-label="Channel Tag" class="w-full px-2.5 py-1.5 rounded-xl text-xs font-medium bg-white dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500"></select>
        </div>

        <div class="flex items-center justify-between gap-2 pt-0.5">
          <label class="inline-flex items-center gap-1.5 text-xs text-slate-600 dark:text-zinc-400 cursor-pointer select-none">
            <input id="idea-sponsor-checkbox" type="checkbox" class="rounded border-slate-300 dark:border-zinc-700 text-orange-500 focus:ring-orange-500" />
            <span>Brand / Sponsor</span>
          </label>
          <input id="idea-duration-input" type="text" placeholder="Duration (e.g. 12m / 60s)" class="w-36 px-2 py-1 rounded-lg text-xs bg-white dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
        </div>

        <button type="submit" class="w-full py-2.5 px-4 rounded-xl bg-orange-500 hover:bg-orange-600 active:scale-[0.99] text-white font-semibold text-xs sm:text-sm shadow-sm shadow-orange-500/20 transition flex items-center justify-center gap-1.5">
          <svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2.4" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M12 4v16m8-8H4"/></svg>
          <span>Save to Idea Bank</span>
        </button>
      </form>

      <div class="p-3 border-b border-slate-200 dark:border-zinc-800 space-y-2 shrink-0">
        <div class="flex items-center justify-between gap-2">
          <div class="relative flex-1">
            <svg class="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z"/></svg>
            <input id="bank-search-input" type="text" placeholder="Search ideas, notes, or links..." class="w-full pl-9 pr-3 py-1.5 rounded-xl text-xs bg-slate-100 dark:bg-zinc-800 border border-transparent focus:border-orange-500 focus:bg-white dark:focus:bg-zinc-900 focus:outline-none transition" />
          </div>
          <span id="bank-active-channel-badge" class="text-[10px] font-bold px-2 py-1 rounded-lg bg-orange-500/15 text-orange-600 dark:text-orange-400 border border-orange-500/25 whitespace-nowrap">Top: All</span>
        </div>

        <div class="grid grid-cols-3 gap-1.5">
          <select id="bank-filter-tag" aria-label="Filter by Channel Tag" class="px-2 py-1.5 rounded-lg text-xs bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700 focus:outline-none">
            <option value="ALL">All Tags</option>
          </select>
          <select id="bank-filter-platform" aria-label="Filter by Platform" class="px-2 py-1.5 rounded-lg text-xs bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700 focus:outline-none">
            <option value="ALL">All Platforms</option>
            <option value="YouTube">YouTube</option>
            <option value="Twitch">Twitch</option>
            <option value="Instagram">Instagram</option>
            <option value="TikTok">TikTok</option>
            <option value="X">X</option>
            <option value="Podcast">Podcast</option>
          </select>
          <select id="bank-filter-type" aria-label="Filter by Format" class="px-2 py-1.5 rounded-lg text-xs bg-slate-100 dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700 focus:outline-none">
            <option value="ALL">All Lengths</option>
            <option value="Long Form">Long Form</option>
            <option value="Short Form">Short Form</option>
            <option value="Livestream">Livestream</option>
            <option value="Social Post">Social Post</option>
            <option value="Brand Deal">Brand Deal</option>
            <option value="Blog/Newsletter">Blog / Newsletter</option>
          </select>
        </div>
      </div>

      <div id="idea-bank-list" class="flex-1 min-h-0 overflow-y-auto p-3 space-y-2.5"></div>

      <div class="p-3 border-t border-slate-200 dark:border-zinc-800 text-[11px] text-slate-500 dark:text-zinc-400 flex items-center justify-between bg-slate-50 dark:bg-zinc-900/80 shrink-0">
        <span id="sync-status-text">Local Browser Storage</span>
        <span class="font-semibold text-emerald-600 dark:text-emerald-400 flex items-center gap-1">
          <span class="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse"></span> Ready
        </span>
      </div>
    </aside>

    <!-- RIGHT WORKSPACE: CHANNEL TABS + ACTIVE CHANNEL HUD + WEEKLY/MONTHLY CALENDAR -->
    <main id="calendar-column" class="flex-1 p-4 lg:p-6 overflow-x-hidden space-y-5 flex flex-col">

      <section class="rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 px-3.5 py-2.5 shadow-2xs flex flex-wrap items-center justify-between gap-2">
        <div id="channel-tabs-bar" class="flex flex-wrap items-center gap-1.5"></div>
        <span id="active-channel-meta" class="text-xs text-slate-500 dark:text-zinc-400 font-medium hidden sm:inline"></span>
      </section>

      <section class="grid grid-cols-1 xl:grid-cols-12 gap-4">
        <div class="xl:col-span-4 rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 p-4 sm:p-5 shadow-xs flex items-center gap-5">
          <div class="relative w-24 h-24 shrink-0 flex items-center justify-center">
            <svg class="w-24 h-24 -rotate-90" viewBox="0 0 100 100">
              <circle cx="50" cy="50" r="40" stroke-width="10" fill="transparent" class="stroke-slate-200 dark:stroke-zinc-800" />
              <circle id="progress-ring-circle" cx="50" cy="50" r="40" stroke-width="10" fill="transparent" stroke-linecap="round" stroke-dasharray="251.2" stroke-dashoffset="251.2" class="stroke-orange-500 transition-all duration-500 ease-out" />
            </svg>
            <div class="absolute inset-0 flex flex-col items-center justify-center">
              <span id="completion-percent-text" class="text-xl font-extrabold tracking-tight">0%</span>
              <span class="text-[10px] font-semibold uppercase tracking-wider text-slate-400">Done</span>
            </div>
          </div>

          <div class="space-y-1.5 min-w-0 flex-1">
            <div class="flex items-center justify-between gap-2">
              <h3 id="hud-channel-heading" class="text-xs font-bold uppercase tracking-wider text-orange-600 dark:text-orange-400 truncate">No Channel Yet</h3>
              <span id="period-badge-status" class="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-slate-500/15 text-slate-600 dark:text-zinc-400 shrink-0">Setup</span>
            </div>
            <p class="text-2xl font-extrabold tracking-tight">
              <span id="published-count-text">0</span>
              <span class="text-base font-medium text-slate-400 dark:text-zinc-500">/ <span id="planned-count-text">0</span> Posts</span>
            </p>
            <p id="hud-period-note" class="text-xs text-slate-500 dark:text-zinc-400 leading-relaxed">
              Click "+ Add Channel" to create your first channel HUD and calendar.
            </p>
          </div>
        </div>

        <div class="xl:col-span-8 rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 p-4 sm:p-5 shadow-xs flex flex-col justify-between">
          <div class="flex flex-wrap items-center justify-between gap-2 mb-3">
            <h3 class="text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-zinc-400">Channel Platform Breakdown (Published vs. Planned)</h3>
            <div class="flex items-center gap-3 text-xs text-slate-500 dark:text-zinc-400">
              <span id="total-tasks-summary" class="font-medium">0/0 Prep Tasks Done</span>
              <span id="brand-deals-summary" class="font-semibold text-amber-600 dark:text-amber-400">0 Brand Deals</span>
            </div>
          </div>
          <div id="platform-bars-container" class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3"></div>
        </div>
      </section>

      <section class="space-y-3 flex-1">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="flex items-center gap-2">
            <h2 id="active-calendar-title" class="text-sm font-bold uppercase tracking-wider text-slate-700 dark:text-zinc-200">Weekly Schedule (Mon – Sun)</h2>
            <button id="rename-active-channel-btn" type="button" title="Rename active channel" class="hidden inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-semibold text-sky-600 dark:text-sky-400 hover:bg-sky-500/10 border border-sky-500/20 transition">
              <span>Rename Channel</span>
            </button>
            <button id="remove-active-channel-btn" type="button" title="Remove active channel" class="hidden inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-semibold text-red-600 dark:text-red-400 hover:bg-red-500/10 border border-red-500/20 transition">
              <span>Remove Channel</span>
            </button>
          </div>
          <span class="text-xs text-slate-400 dark:text-zinc-500 hidden sm:inline">Double-click ideas or posts for notes &bull; Drag between days</span>
        </div>

        <div id="calendar-view-container"></div>
      </section>

    </main>
  </div>

  <div id="monthly-reference-measure" aria-hidden="true" class="fixed left-[-99999px] top-0 pointer-events-none invisible"></div>

  <!-- MODAL: OPTIONS MENU -->
  <div id="options-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-lg rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <div>
          <h3 class="font-bold text-base">Planner Options</h3>
          <p class="text-xs text-slate-500 dark:text-zinc-400">Switch or sign out of account, clear workspace data, export/import JSON, or jump to Today.</p>
        </div>
        <button type="button" data-close-modal="options-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">
          <svg class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
      </div>

      <div class="p-4 space-y-4 max-h-[82vh] overflow-y-auto">
        <div class="p-3.5 rounded-xl bg-slate-50 dark:bg-zinc-800/70 border border-slate-200 dark:border-zinc-700 space-y-2.5">
          <div class="flex items-center justify-between gap-2">
            <span class="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-zinc-200">Firebase Account</span>
            <span id="options-profile-status" class="text-[11px] font-bold px-2 py-0.5 rounded-full bg-slate-200 dark:bg-zinc-700 text-slate-700 dark:text-zinc-200">Not Signed In</span>
          </div>
          <p class="text-[11px] text-slate-500 dark:text-zinc-400">
            Sign in with the same email &amp; password on PC and phone to load and save your calendar under /users/$uid.
          </p>
          <div class="flex flex-wrap items-center gap-2 pt-1">
            <button id="options-open-profile-btn" type="button" class="px-3.5 py-2 rounded-xl text-xs font-bold bg-orange-500 hover:bg-orange-600 text-white transition">
              Switch / Log In Account
            </button>
            <button id="sign-out-profile-btn" type="button" class="px-3.5 py-2 rounded-xl text-xs font-semibold bg-slate-200/80 hover:bg-slate-300 dark:bg-zinc-700 dark:hover:bg-zinc-600 text-slate-800 dark:text-zinc-100 transition">
              Sign Out
            </button>
          </div>
        </div>

        <div class="space-y-2">
          <p class="text-[11px] font-bold uppercase tracking-wider text-slate-400 dark:text-zinc-500">Backup &amp; Navigation</p>
          <button id="export-json-btn" type="button" class="w-full flex items-center justify-between p-3 rounded-xl bg-slate-50 hover:bg-slate-100 dark:bg-zinc-800/80 dark:hover:bg-zinc-800 border border-slate-200 dark:border-zinc-700 transition text-left">
            <div>
              <p class="text-xs sm:text-sm font-semibold">Export Backup (.json)</p>
              <p class="text-[11px] text-slate-500 dark:text-zinc-400">Download all channels, ideas, and schedules to a file.</p>
            </div>
            <span class="text-xs font-bold text-orange-500">Export</span>
          </button>

          <label class="w-full flex items-center justify-between p-3 rounded-xl bg-slate-50 hover:bg-slate-100 dark:bg-zinc-800/80 dark:hover:bg-zinc-800 border border-slate-200 dark:border-zinc-700 transition cursor-pointer">
            <div>
              <p class="text-xs sm:text-sm font-semibold">Import Backup (.json)</p>
              <p class="text-[11px] text-slate-500 dark:text-zinc-400">Restore from a previously exported planner file.</p>
            </div>
            <span class="text-xs font-bold text-sky-500">Import</span>
            <input id="import-json-input" type="file" accept=".json,application/json" class="hidden" />
          </label>

          <div class="grid grid-cols-2 gap-2">
            <button id="options-jump-today-btn" type="button" class="py-2 px-3 rounded-xl text-xs font-semibold bg-slate-100 hover:bg-slate-200 dark:bg-zinc-800 dark:hover:bg-zinc-700 border border-slate-200 dark:border-zinc-700 transition">
              Jump to Today
            </button>
            <button id="options-force-sync-btn" type="button" class="py-2 px-3 rounded-xl text-xs font-semibold bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30 transition">
              Sync Now
            </button>
          </div>
        </div>

        <div class="p-3.5 rounded-xl bg-red-500/5 border border-red-500/25 space-y-2">
          <p class="text-xs font-bold text-red-600 dark:text-red-400">Clear All Data</p>
          <p class="text-[11px] text-slate-600 dark:text-zinc-400">Wipes all channels, ideas, scheduled posts, and prep tasks back to a blank workspace.</p>
          <button id="clear-fresh-btn" type="button" class="w-full py-2.5 px-4 rounded-xl text-xs font-bold bg-red-600 hover:bg-red-700 text-white shadow-sm transition">
            Clear All Data (Blank Slate)
          </button>
        </div>
      </div>
    </div>
  </div>

  <!-- MODAL: PUSH NOTIFICATIONS SETUP -->
  <div id="push-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-lg rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <div>
          <h3 class="font-bold text-base">Push Notifications Setup</h3>
          <p class="text-xs text-slate-500 dark:text-zinc-400">Send alerts to your PC, your cellphone (via ntfy), or both.</p>
        </div>
        <button type="button" data-close-modal="push-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">
          <svg class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
      </div>

      <form id="push-settings-form" class="p-4 space-y-3.5">
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label for="push-target-select" class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Send Notifications To</label>
            <select id="push-target-select" class="w-full px-3 py-2 rounded-xl text-xs font-semibold bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500">
              <option value="off">Off</option>
              <option value="pc">PC Only (Browser)</option>
              <option value="phone">Cellphone Only (ntfy)</option>
              <option value="both">Both (PC + Cellphone)</option>
            </select>
          </div>

          <div class="flex flex-col justify-end">
            <button id="request-pc-perm-btn" type="button" class="w-full py-2 px-3 rounded-xl text-xs font-semibold bg-slate-100 hover:bg-slate-200 dark:bg-zinc-800 dark:hover:bg-zinc-700 border border-slate-300 dark:border-zinc-700 transition">
              Allow PC Notifications
            </button>
          </div>
        </div>

        <div class="p-3 rounded-xl bg-slate-50 dark:bg-zinc-800/70 border border-slate-200 dark:border-zinc-700 space-y-2.5">
          <p class="text-[11px] font-bold uppercase tracking-wider text-slate-500 dark:text-zinc-400">Cellphone Push via ntfy (Android / iOS App)</p>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <div>
              <label for="ntfy-server-input" class="block text-[11px] font-semibold text-slate-500 dark:text-zinc-400 mb-1">ntfy Server URL</label>
              <input id="ntfy-server-input" type="text" placeholder="https://ntfy.sh" class="w-full px-2.5 py-1.5 rounded-lg text-xs bg-white dark:bg-zinc-900 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
            </div>
            <div>
              <label for="ntfy-topic-input" class="block text-[11px] font-semibold text-slate-500 dark:text-zinc-400 mb-1">Unique Topic Name</label>
              <input id="ntfy-topic-input" type="text" placeholder="e.g. crunchcode-alerts-9842" class="w-full px-2.5 py-1.5 rounded-lg text-xs bg-white dark:bg-zinc-900 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
            </div>
          </div>
        </div>

        <label class="inline-flex items-center gap-2 text-xs font-medium cursor-pointer select-none">
          <input id="push-on-schedule-checkbox" type="checkbox" class="rounded border-slate-300 dark:border-zinc-700 text-orange-500 focus:ring-orange-500" />
          <span>Send push notification automatically when scheduling an idea to a day</span>
        </label>

        <div class="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-200 dark:border-zinc-800">
          <button id="send-test-push-btn" type="button" class="px-3.5 py-2 rounded-xl text-xs font-semibold bg-amber-500/15 hover:bg-amber-500/25 text-amber-700 dark:text-amber-300 border border-amber-500/30 transition">
            Send Test Push
          </button>
          <div class="flex items-center gap-2">
            <button type="button" data-close-modal="push-modal" class="px-4 py-2 rounded-xl text-xs font-semibold bg-slate-100 dark:bg-zinc-800 hover:bg-slate-200 dark:hover:bg-zinc-700 transition">Cancel</button>
            <button type="submit" class="px-4 py-2 rounded-xl text-xs font-semibold bg-orange-500 hover:bg-orange-600 text-white shadow-sm transition">Save Push Settings</button>
          </div>
        </div>
      </form>
    </div>
  </div>

  <!-- MODAL: LARGE DOCUMENT-STYLE IDEA / POST READER & EDITOR -->
  <div id="idea-detail-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 sm:p-6 bg-black/65 backdrop-blur-xs">
    <div class="w-full max-w-3xl h-[80vh] max-h-[780px] rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden flex flex-col">

      <div class="px-5 py-4 border-b border-slate-200 dark:border-zinc-800 flex items-start justify-between gap-3 shrink-0 bg-slate-50/70 dark:bg-zinc-900">
        <div class="min-w-0 flex-1 space-y-1.5">
          <div class="flex items-center gap-2">
            <span id="detail-doc-kind-badge" class="text-[10px] font-extrabold uppercase tracking-wider px-2 py-0.5 rounded bg-orange-500/15 text-orange-600 dark:text-orange-400">Idea Document</span>
            <span id="detail-saved-indicator" class="text-[11px] text-slate-400 dark:text-zinc-500">Double-click any idea or post to open</span>
          </div>
          <input id="detail-modal-title-input" type="text" aria-label="Item Title" class="w-full bg-transparent font-extrabold text-lg sm:text-xl text-slate-900 dark:text-zinc-100 border-b border-transparent focus:border-orange-500 focus:outline-none pb-0.5" />
          <div id="detail-modal-badges" class="flex flex-wrap items-center gap-1.5 pt-0.5"></div>
        </div>

        <button type="button" data-close-modal="idea-detail-modal" aria-label="Close Document" class="p-2 rounded-xl text-slate-400 hover:text-slate-700 dark:hover:text-zinc-200 hover:bg-slate-200/70 dark:hover:bg-zinc-800 shrink-0 transition">
          <svg class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
      </div>

      <div class="flex-1 min-h-0 p-5 sm:p-6 overflow-y-auto bg-white dark:bg-zinc-950/50 flex flex-col space-y-3">
        <div>
          <label for="detail-modal-url-input" class="block text-[11px] font-bold uppercase tracking-wider text-slate-400 dark:text-zinc-500 mb-1">
            Google Doc / Reference Link
          </label>
          <div class="flex items-center gap-2">
            <input id="detail-modal-url-input" type="url" placeholder="https://docs.google.com/document/d/..." class="flex-1 px-3 py-2 rounded-xl text-xs sm:text-sm bg-slate-50 dark:bg-zinc-900 text-slate-800 dark:text-zinc-100 border border-slate-200 dark:border-zinc-800 focus:outline-none focus:ring-2 focus:ring-sky-500" />
            <a id="detail-open-url-link" href="#" target="_blank" rel="noopener noreferrer" class="hidden px-3 py-2 rounded-xl text-xs font-bold bg-sky-600 hover:bg-sky-700 text-white transition whitespace-nowrap">
              Open Link ↗
            </a>
          </div>
        </div>

        <div class="flex-1 min-h-0 flex flex-col">
          <label for="detail-modal-description-textarea" class="block text-[11px] font-bold uppercase tracking-wider text-slate-400 dark:text-zinc-500 mb-2 shrink-0">
            Description, Script &amp; Notes
          </label>
          <textarea id="detail-modal-description-textarea" placeholder="Write your full description, script outline, talking points, references, or production notes here..." class="flex-1 min-h-[220px] w-full p-4 rounded-xl text-sm sm:text-base leading-relaxed bg-slate-50 dark:bg-zinc-900 text-slate-800 dark:text-zinc-100 border border-slate-200 dark:border-zinc-800 focus:outline-none focus:ring-2 focus:ring-orange-500 resize-none"></textarea>
        </div>
      </div>

      <div class="px-5 py-3.5 border-t border-slate-200 dark:border-zinc-800 bg-slate-50/80 dark:bg-zinc-900 flex flex-wrap items-center justify-between gap-2 shrink-0">
        <div class="flex items-center gap-2">
          <button id="detail-save-doc-btn" type="button" class="px-4 py-2 rounded-xl text-xs font-bold bg-emerald-600 hover:bg-emerald-700 text-white shadow-sm transition">
            Save Changes
          </button>
          <button id="detail-edit-btn" type="button" class="px-3.5 py-2 rounded-xl text-xs font-semibold bg-slate-200/80 hover:bg-slate-300 dark:bg-zinc-800 dark:hover:bg-zinc-700 transition">
            More Settings
          </button>
        </div>

        <div class="flex items-center gap-2">
          <button id="detail-schedule-btn" type="button" class="px-4 py-2 rounded-xl text-xs font-bold bg-orange-500 hover:bg-orange-600 text-white shadow-sm transition">
            Schedule to Day
          </button>
          <button type="button" data-close-modal="idea-detail-modal" class="px-3.5 py-2 rounded-xl text-xs font-semibold bg-slate-200/80 hover:bg-slate-300 dark:bg-zinc-800 dark:hover:bg-zinc-700 transition">
            Close
          </button>
        </div>
      </div>

    </div>
  </div>

  <!-- MODAL 0: ADD CHANNEL -->
  <div id="add-channel-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <div>
          <h3 class="font-bold text-base">Add Channel</h3>
          <p class="text-xs text-slate-500 dark:text-zinc-400">Adds a new channel tab, HUD, calendar, and matching channel tag option.</p>
        </div>
        <button type="button" data-close-modal="add-channel-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">
          <svg class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
      </div>
      <form id="add-channel-form" class="p-4 space-y-3">
        <div>
          <label class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Channel Name</label>
          <input id="channel-name-input" type="text" required placeholder="e.g. Main Channel, Shorts" class="w-full px-3 py-2 rounded-xl text-sm bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
        </div>
        <div>
          <label class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Primary Platform</label>
          <select id="channel-platform-select" class="w-full px-3 py-2 rounded-xl text-xs font-medium bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500">
            <option value="YouTube">YouTube</option>
            <option value="Twitch">Twitch</option>
            <option value="Instagram">Instagram</option>
            <option value="TikTok">TikTok</option>
            <option value="X">X (Twitter)</option>
            <option value="Podcast">Podcast</option>
          </select>
        </div>
        <div class="flex justify-end gap-2 pt-2">
          <button type="button" data-close-modal="add-channel-modal" class="px-4 py-2 rounded-xl text-xs font-semibold bg-slate-100 dark:bg-zinc-800 hover:bg-slate-200 dark:hover:bg-zinc-700 transition">Cancel</button>
          <button type="submit" class="px-4 py-2 rounded-xl text-xs font-semibold bg-orange-500 hover:bg-orange-600 text-white shadow-sm transition">Create Channel</button>
        </div>
      </form>
    </div>
  </div>

  <!-- MODAL 0A: RENAME CHANNEL -->
  <div id="rename-channel-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <div>
          <h3 class="font-bold text-base">Rename Channel</h3>
          <p class="text-xs text-slate-500 dark:text-zinc-400">Updates the channel name, tag option, and matching idea/post tags.</p>
        </div>
        <button type="button" data-close-modal="rename-channel-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">
          <svg class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
      </div>
      <form id="rename-channel-form" class="p-4 space-y-3">
        <input type="hidden" id="rename-channel-id" />
        <div>
          <label for="rename-channel-name-input" class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">New Channel Name</label>
          <input id="rename-channel-name-input" type="text" required class="w-full px-3 py-2 rounded-xl text-sm bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-sky-500" />
        </div>
        <div>
          <label for="rename-channel-platform-select" class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Primary Platform</label>
          <select id="rename-channel-platform-select" class="w-full px-3 py-2 rounded-xl text-xs font-medium bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-sky-500">
            <option value="YouTube">YouTube</option>
            <option value="Twitch">Twitch</option>
            <option value="Instagram">Instagram</option>
            <option value="TikTok">TikTok</option>
            <option value="X">X (Twitter)</option>
            <option value="Podcast">Podcast</option>
          </select>
        </div>
        <div class="flex justify-end gap-2 pt-2">
          <button type="button" data-close-modal="rename-channel-modal" class="px-4 py-2 rounded-xl text-xs font-semibold bg-slate-100 dark:bg-zinc-800 hover:bg-slate-200 dark:hover:bg-zinc-700 transition">Cancel</button>
          <button type="submit" class="px-4 py-2 rounded-xl text-xs font-semibold bg-sky-600 hover:bg-sky-700 text-white shadow-sm transition">Save Channel Name</button>
        </div>
      </form>
    </div>
  </div>

  <!-- MODAL 0B: CONFIRM REMOVE CHANNEL -->
  <div id="remove-channel-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <h3 class="font-bold text-base text-red-600 dark:text-red-400">Remove Channel</h3>
        <button type="button" data-close-modal="remove-channel-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">
          <svg class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
      </div>
      <div class="p-4 space-y-4">
        <p class="text-xs sm:text-sm text-slate-600 dark:text-zinc-300 leading-relaxed">
          Remove <strong id="remove-channel-name-label" class="text-slate-900 dark:text-white">this channel</strong> and its calendar? Any ideas tagged for this channel will switch to <strong>All Channels</strong>.
        </p>
        <div class="flex justify-end gap-2">
          <button type="button" data-close-modal="remove-channel-modal" class="px-4 py-2 rounded-xl text-xs font-semibold bg-slate-100 dark:bg-zinc-800 hover:bg-slate-200 dark:hover:bg-zinc-700 transition">Cancel</button>
          <button id="confirm-remove-channel-btn" type="button" class="px-4 py-2 rounded-xl text-xs font-semibold bg-red-600 hover:bg-red-700 text-white shadow-sm transition">Remove Channel</button>
        </div>
      </div>
    </div>
  </div>

  <!-- MODAL 1: SCHEDULE IDEA TO DAY -->
  <div id="schedule-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <h3 class="font-bold text-base">Schedule to Day</h3>
        <button type="button" data-close-modal="schedule-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">
          <svg class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
      </div>
      <div class="p-4 space-y-4">
        <div class="p-3 rounded-xl bg-slate-50 dark:bg-zinc-800/70 border border-slate-200 dark:border-zinc-700">
          <p id="schedule-modal-idea-title" class="font-semibold text-sm"></p>
          <p id="schedule-modal-idea-meta" class="text-xs text-slate-500 dark:text-zinc-400 mt-1"></p>
        </div>
        <div>
          <label for="schedule-channel-select" class="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-zinc-400 mb-1.5">Target Channel</label>
          <select id="schedule-channel-select" class="w-full px-3 py-2 rounded-xl text-xs font-semibold bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500"></select>
        </div>
        <div>
          <label id="schedule-days-label" class="block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-zinc-400 mb-2">Choose Day (Mon – Sun)</label>
          <div id="schedule-day-buttons" class="grid grid-cols-2 sm:grid-cols-4 gap-2 max-h-64 overflow-y-auto"></div>
        </div>
      </div>
    </div>
  </div>

  <!-- MODAL 2: BULK-PASTE IDEAS -->
  <div id="bulk-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-lg rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <div>
          <h3 class="font-bold text-base">Bulk-Paste Ideas</h3>
          <p class="text-xs text-slate-500 dark:text-zinc-400">Paste one content idea per line to fill your Idea Bank fast.</p>
        </div>
        <button type="button" data-close-modal="bulk-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">
          <svg class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
      </div>
      <form id="bulk-paste-form" class="p-4 space-y-3">
        <textarea id="bulk-textarea" rows="6" required placeholder="Paste one content idea per line..." class="w-full p-3 rounded-xl text-sm bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500"></textarea>
        <div class="grid grid-cols-3 gap-2">
          <div>
            <label class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Channel Tag</label>
            <select id="bulk-tag-select" class="w-full px-2.5 py-2 rounded-xl text-xs font-medium bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700"></select>
          </div>
          <div>
            <label class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Platform</label>
            <select id="bulk-platform-select" class="w-full px-2.5 py-2 rounded-xl text-xs font-medium bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700">
              <option value="YouTube">YouTube</option>
              <option value="Twitch">Twitch</option>
              <option value="Instagram">Instagram</option>
              <option value="TikTok">TikTok</option>
              <option value="X">X (Twitter)</option>
              <option value="Podcast">Podcast</option>
            </select>
          </div>
          <div>
            <label class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Length</label>
            <select id="bulk-type-select" class="w-full px-2.5 py-2 rounded-xl text-xs font-medium bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700">
              <option value="Long Form">Long Form</option>
              <option value="Short Form">Short Form</option>
              <option value="Livestream">Livestream</option>
              <option value="Social Post">Social Post</option>
              <option value="Brand Deal">Brand Deal</option>
              <option value="Blog/Newsletter">Blog / Newsletter</option>
            </select>
          </div>
        </div>
        <div class="flex justify-end gap-2 pt-2">
          <button type="button" data-close-modal="bulk-modal" class="px-4 py-2 rounded-xl text-xs font-semibold bg-slate-100 dark:bg-zinc-800 hover:bg-slate-200 dark:hover:bg-zinc-700 transition">Cancel</button>
          <button type="submit" class="px-4 py-2 rounded-xl text-xs font-semibold bg-orange-500 hover:bg-orange-600 text-white shadow-sm transition">Import All Lines</button>
        </div>
      </form>
    </div>
  </div>

  <!-- MODAL 3: EDIT ITEM -->
  <div id="edit-modal" class="fixed inset-0 z-50 hidden items-center justify-center p-4 bg-black/60 backdrop-blur-xs">
    <div class="w-full max-w-md rounded-2xl bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-800 shadow-2xl overflow-hidden">
      <div class="p-4 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between">
        <h3 class="font-bold text-base">Edit Content Item</h3>
        <button type="button" data-close-modal="edit-modal" class="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 dark:hover:bg-zinc-800">
          <svg class="w-5 h-5" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
      </div>
      <form id="edit-item-form" class="p-4 space-y-3">
        <input type="hidden" id="edit-item-id" />
        <input type="hidden" id="edit-item-source" />
        <input type="hidden" id="edit-item-date-key" />
        <div>
          <label class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Title or Idea</label>
          <input id="edit-title-input" type="text" required class="w-full px-3 py-2 rounded-xl text-sm bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500" />
        </div>
        <div>
          <label for="edit-description-input" class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Description / Notes</label>
          <textarea id="edit-description-input" rows="3" placeholder="Detailed notes for this item..." class="w-full px-3 py-2 rounded-xl text-xs bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-orange-500 resize-none"></textarea>
        </div>
        <div>
          <label for="edit-doc-url-input" class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Google Doc / Reference Link</label>
          <input id="edit-doc-url-input" type="url" placeholder="https://docs.google.com/document/d/..." class="w-full px-3 py-2 rounded-xl text-xs bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700 focus:outline-none focus:ring-2 focus:ring-sky-500" />
        </div>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Platform</label>
            <select id="edit-platform-select" class="w-full px-3 py-2 rounded-xl text-xs font-medium bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700">
              <option value="YouTube">YouTube</option>
              <option value="Twitch">Twitch</option>
              <option value="Instagram">Instagram</option>
              <option value="TikTok">TikTok</option>
              <option value="X">X (Twitter)</option>
              <option value="Podcast">Podcast</option>
            </select>
          </div>
          <div>
            <label class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Length / Format</label>
            <select id="edit-type-select" class="w-full px-3 py-2 rounded-xl text-xs font-medium bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700">
              <option value="Long Form">Long Form</option>
              <option value="Short Form">Short Form</option>
              <option value="Livestream">Livestream</option>
              <option value="Social Post">Social Post</option>
              <option value="Brand Deal">Brand Deal</option>
              <option value="Blog/Newsletter">Blog / Newsletter</option>
            </select>
          </div>
        </div>
        <div>
          <label for="edit-tag-select" class="block text-xs font-semibold text-slate-500 dark:text-zinc-400 mb-1">Channel Tag</label>
          <select id="edit-tag-select" class="w-full px-2.5 py-2 rounded-xl text-xs font-medium bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700"></select>
        </div>
        <div class="grid grid-cols-2 gap-3 items-center pt-1">
          <label class="inline-flex items-center gap-2 text-xs font-medium cursor-pointer">
            <input id="edit-sponsor-checkbox" type="checkbox" class="rounded border-slate-300 dark:border-zinc-700 text-orange-500 focus:ring-orange-500" />
            <span>Brand / Sponsor</span>
          </label>
          <div>
            <input id="edit-duration-input" type="text" placeholder="Duration (e.g. 12m / 60s)" class="w-full px-2.5 py-1.5 rounded-lg text-xs bg-slate-50 dark:bg-zinc-800 border border-slate-300 dark:border-zinc-700" />
          </div>
        </div>
        <div class="flex justify-end gap-2 pt-3">
          <button type="button" data-close-modal="edit-modal" class="px-4 py-2 rounded-xl text-xs font-semibold bg-slate-100 dark:bg-zinc-800">Cancel</button>
          <button type="submit" class="px-4 py-2 rounded-xl text-xs font-semibold bg-orange-500 hover:bg-orange-600 text-white">Save Changes</button>
        </div>
      </form>
    </div>
  </div>

  <!-- Application Logic -->
  <script>
    (() => {
      'use strict';

      const STORAGE_KEY = '__STORAGE_KEY__';
      const THEME_KEY = '__THEME_KEY__';
      const FIREBASE_DB_URL = '__FIREBASE_DB_URL__'.replace(/\/+$/, '');
      const FIREBASE_WEB_API_KEY = '__FIREBASE_WEB_API_KEY__'.trim();
      const AUTH_SESSION_KEY = 'crunchcode_fb_auth_session_v1';
      const SYNC_POLL_MS = 5000;

      const ALL_CHANNELS_TAG = 'All Channels';
      const MAX_TAG_CHARS = 7;
      const SHORT_DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
      const PLATFORMS = ['YouTube', 'Twitch', 'Instagram', 'TikTok', 'X', 'Podcast'];

      const PLATFORM_META = {
        YouTube:   { badge: 'bg-red-500/15 text-red-600 dark:text-red-400 border-red-500/25', bar: 'bg-red-500' },
        Twitch:    { badge: 'bg-purple-500/15 text-purple-600 dark:text-purple-400 border-purple-500/25', bar: 'bg-purple-500' },
        Instagram: { badge: 'bg-pink-500/15 text-pink-600 dark:text-pink-400 border-pink-500/25', bar: 'bg-pink-500' },
        TikTok:    { badge: 'bg-cyan-500/15 text-cyan-700 dark:text-cyan-300 border-cyan-500/25', bar: 'bg-cyan-500' },
        X:         { badge: 'bg-slate-500/15 text-slate-700 dark:text-zinc-300 border-slate-500/25', bar: 'bg-slate-500 dark:bg-zinc-400' },
        Podcast:   { badge: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/25', bar: 'bg-emerald-500' }
      };

      let pendingRemoveChannelId = null;
      let schedulingIdeaId = null;
      let inspectedDocTarget = null;
      let isSyncing = false;
      let authMode = 'login';

      function loadAuthSession() {
        try {
          const raw = localStorage.getItem(AUTH_SESSION_KEY) || sessionStorage.getItem(AUTH_SESSION_KEY);
          if (!raw) return null;
          const parsed = JSON.parse(raw);
          if (parsed && parsed.idToken && parsed.localId) return parsed;
        } catch (_) {}
        return null;
      }

      function saveAuthSession(sess) {
        authSession = sess;
        if (sess) {
          const serialized = JSON.stringify(sess);
          localStorage.setItem(AUTH_SESSION_KEY, serialized);
          sessionStorage.setItem(AUTH_SESSION_KEY, serialized);
        } else {
          localStorage.removeItem(AUTH_SESSION_KEY);
          sessionStorage.removeItem(AUTH_SESSION_KEY);
        }
      }

      let authSession = loadAuthSession();

      function hasFirebaseAuthConfig() {
        return Boolean(
          FIREBASE_DB_URL.startsWith('https://') &&
          FIREBASE_WEB_API_KEY &&
          FIREBASE_WEB_API_KEY !== 'PASTE_YOUR_AIza_WEB_API_KEY_HERE'
        );
      }

      async function refreshIdTokenIfNeeded(forceRefresh = false) {
        if (!authSession || !authSession.refreshToken || !hasFirebaseAuthConfig()) return false;
        const expiresAt = Number(authSession.expiresAt || 0);
        if (!forceRefresh && expiresAt > Date.now() + 60_000) return true;

        try {
          const resp = await fetch(
            `https://securetoken.googleapis.com/v1/token?key=${encodeURIComponent(FIREBASE_WEB_API_KEY)}`,
            {
              method: 'POST',
              headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
              body: `grant_type=refresh_token&refresh_token=${encodeURIComponent(authSession.refreshToken)}`
            }
          );
          const data = await resp.json();
          if (!resp.ok || !data.id_token) return false;

          saveAuthSession({
            ...authSession,
            idToken: data.id_token,
            refreshToken: data.refresh_token || authSession.refreshToken,
            localId: data.user_id || authSession.localId,
            expiresAt: Date.now() + Number(data.expires_in || 3600) * 1000
          });
          return true;
        } catch (_) {
          return false;
        }
      }

      async function fbAuthRequest(endpointName, email, password) {
        if (!hasFirebaseAuthConfig()) {
          throw new Error('Missing Firebase Web API Key (AIza...)');
        }
        const url = `https://identitytoolkit.googleapis.com/v1/accounts:${endpointName}?key=${encodeURIComponent(FIREBASE_WEB_API_KEY)}`;
        const resp = await fetch(url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email, password, returnSecureToken: true })
        });
        const data = await resp.json();
        if (!resp.ok) {
          const code = (data.error && data.error.message) || `HTTP ${resp.status}`;
          throw new Error(code);
        }
        return {
          email: data.email || email,
          localId: data.localId,
          idToken: data.idToken,
          refreshToken: data.refreshToken,
          expiresAt: Date.now() + Number(data.expiresIn || 3600) * 1000
        };
      }

      async function fbUserDbFetch(method = 'GET', payload = null, retried = false) {
        if (!authSession || !authSession.localId || !authSession.idToken) {
          throw new Error('Not signed in');
        }
        await refreshIdTokenIfNeeded(false);

        const url = `${FIREBASE_DB_URL}/users/${encodeURIComponent(authSession.localId)}/planner.json?auth=${encodeURIComponent(authSession.idToken)}`;
        const opts = { method, cache: 'no-store' };
        if (payload !== null) {
          opts.headers = { 'Content-Type': 'application/json' };
          opts.body = typeof payload === 'string' ? payload : JSON.stringify(payload);
        }
        const resp = await fetch(url, opts);
        if (resp.status === 401 && !retried) {
          const refreshed = await refreshIdTokenIfNeeded(true);
          if (refreshed) return fbUserDbFetch(method, payload, true);
        }
        if (!resp.ok) {
          throw new Error(`Firebase HTTP ${resp.status}`);
        }
        return await resp.json();
      }

      function formatTagDisplay(tag) {
        if (tag.length > MAX_TAG_CHARS) {
          return `${tag.slice(0, MAX_TAG_CHARS)}...`;
        }
        return tag;
      }

      function normalizeDocUrl(rawUrl) {
        const trimmed = (rawUrl || '').trim();
        if (!trimmed) return '';
        const withProto = /^[a-zA-Z][a-zA-Z\d+.-]*:/.test(trimmed) ? trimmed : `https://${trimmed}`;
        try {
          const parsed = new URL(withProto);
          if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
            return parsed.href;
          }
        } catch (_) {
          return '';
        }
        return '';
      }

      function renderDocLinkAnchor(rawUrl, compact = false) {
        const safeHref = normalizeDocUrl(rawUrl);
        if (!safeHref) return '';
        const isGoogleDoc = safeHref.includes('docs.google.com');
        const label = isGoogleDoc ? 'Google Doc ↗' : 'Open Link ↗';
        const sizeClass = compact ? 'text-[9px] px-1.5 py-0.5' : 'text-[10px] px-2 py-0.5';
        return `<a href="${escapeHtml(safeHref)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(safeHref)}" class="doc-external-link inline-flex items-center gap-1 font-bold rounded-md bg-sky-500/15 hover:bg-sky-500/25 text-sky-600 dark:text-sky-300 border border-sky-500/30 transition ${sizeClass}">${label}</a>`;
      }

      function getMondayIndex(jsDay) { return (jsDay + 6) % 7; }
      function getMondayOfWeek(dateInput) {
        const d = new Date(dateInput);
        d.setHours(0, 0, 0, 0);
        d.setDate(d.getDate() - getMondayIndex(d.getDay()));
        return d;
      }
      function formatDateKey(dateObj) {
        const y = dateObj.getFullYear();
        const m = String(dateObj.getMonth() + 1).padStart(2, '0');
        const d = String(dateObj.getDate()).padStart(2, '0');
        return `${y}-${m}-${d}`;
      }
      function parseDateKey(dateKey) {
        const [y, m, d] = dateKey.split('-').map(Number);
        return new Date(y, m - 1, d, 0, 0, 0, 0);
      }
      function addDays(dateObj, days) {
        const d = new Date(dateObj);
        d.setDate(d.getDate() + days);
        return d;
      }
      function addMonths(dateObj, monthDelta) {
        return new Date(dateObj.getFullYear(), dateObj.getMonth() + monthDelta, 1, 0, 0, 0, 0);
      }
      function formatShortDate(dateObj) {
        return dateObj.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
      }
      function formatMonthTitle(dateObj) {
        return dateObj.toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
      }
      function generateId(prefix) {
        return `${prefix}_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
      }
      function createEmptyDayEntry() { return { posts: [], tasks: [] }; }
      function sanitizeTag(tagVal) {
        const cleaned = (tagVal || '').trim();
        return cleaned || ALL_CHANNELS_TAG;
      }

      function defaultPushConfig() {
        return {
          target: 'off',
          ntfyServer: 'https://ntfy.sh',
          ntfyTopic: '',
          notifyOnSchedule: true
        };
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
          ideaBank: [],
          channelSchedules: {},
          pushConfig: defaultPushConfig()
        };
      }

      function normalizeState(rawObj) {
        const today = new Date();
        const safeRaw = rawObj && typeof rawObj === 'object' ? rawObj : {};
        const channels = Array.isArray(safeRaw.channels) ? safeRaw.channels : [];
        const activeChannelId = channels.some(c => c.id === safeRaw.activeChannelId)
          ? safeRaw.activeChannelId
          : (channels[0] ? channels[0].id : null);
        const validTagSet = new Set([ALL_CHANNELS_TAG, ...channels.map(c => c.name.trim())]);

        const ideaBank = (Array.isArray(safeRaw.ideaBank) ? safeRaw.ideaBank : []).map(item => ({
          ...item,
          description: item.description || '',
          docUrl: normalizeDocUrl(item.docUrl || ''),
          channelTag: validTagSet.has((item.channelTag || '').trim()) ? item.channelTag.trim() : ALL_CHANNELS_TAG,
          duration: item.duration || ''
        }));

        const channelSchedules = {};
        channels.forEach(ch => {
          const rawCh = (safeRaw.channelSchedules && safeRaw.channelSchedules[ch.id]) || {};
          const cleanDays = {};
          for (const [dKey, entry] of Object.entries(rawCh.daysByDate || {})) {
            cleanDays[dKey] = {
              posts: (Array.isArray(entry.posts) ? entry.posts : []).map(p => ({
                ...p,
                description: p.description || '',
                docUrl: normalizeDocUrl(p.docUrl || ''),
                channelTag: validTagSet.has((p.channelTag || '').trim()) ? p.channelTag.trim() : ALL_CHANNELS_TAG,
                duration: p.duration || ''
              })),
              tasks: Array.isArray(entry.tasks) ? entry.tasks : []
            };
          }
          channelSchedules[ch.id] = { daysByDate: cleanDays };
        });

        const rawPush = safeRaw.pushConfig || {};
        const validTargets = new Set(['off', 'pc', 'phone', 'both']);
        const pushConfig = {
          target: validTargets.has(rawPush.target) ? rawPush.target : 'off',
          ntfyServer: (rawPush.ntfyServer || 'https://ntfy.sh').trim().replace(/\/+$/, '') || 'https://ntfy.sh',
          ntfyTopic: (rawPush.ntfyTopic || '').trim(),
          notifyOnSchedule: rawPush.notifyOnSchedule !== false
        };

        return {
          updatedAt: typeof safeRaw.updatedAt === 'number' ? safeRaw.updatedAt : Date.now(),
          calendarViewMode: safeRaw.calendarViewMode === 'monthly' ? 'monthly' : 'weekly',
          activeWeekKey: formatDateKey(getMondayOfWeek(safeRaw.activeWeekKey ? parseDateKey(safeRaw.activeWeekKey) : today)),
          activeMonthKey: safeRaw.activeMonthKey || `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`,
          activeChannelId,
          channels,
          ideaBank,
          channelSchedules,
          pushConfig
        };
      }

      let state = loadState();

      function loadState() {
        try {
          const raw = localStorage.getItem(STORAGE_KEY);
          if (raw) return normalizeState(JSON.parse(raw));
        } catch (err) {
          console.error('Failed to read planner state:', err);
        }
        return createBlankState();
      }

      function setSyncStatus(text) {
        const el = document.getElementById('sync-status-text');
        if (el) el.textContent = text;
      }

      function updateProfileUI() {
        const pill = document.getElementById('active-profile-pill');
        const btnLabel = document.getElementById('profile-btn-label');
        const optStatus = document.getElementById('options-profile-status');

        if (authSession && authSession.email) {
          const shortLabel = authSession.email.split('@')[0];
          if (pill) pill.textContent = shortLabel;
          if (btnLabel) btnLabel.textContent = shortLabel;
          if (optStatus) {
            optStatus.textContent = `Signed in: ${authSession.email}`;
            optStatus.className = 'text-[11px] font-bold px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-700 dark:text-emerald-300';
          }
        } else {
          if (pill) pill.textContent = 'Guest';
          if (btnLabel) btnLabel.textContent = 'Log In';
          if (optStatus) {
            optStatus.textContent = 'Not Signed In';
            optStatus.className = 'text-[11px] font-bold px-2 py-0.5 rounded-full bg-slate-200 dark:bg-zinc-700 text-slate-700 dark:text-zinc-200';
          }
        }
      }

      async function pushStateToCloud(serialized) {
        if (!authSession || !authSession.idToken || !hasFirebaseAuthConfig()) return false;
        try {
          isSyncing = true;
          await fbUserDbFetch('PUT', serialized);
          setSyncStatus(`Cloud synced: ${authSession.email.split('@')[0]}`);
          return true;
        } catch (err) {
          setSyncStatus(`Sync error: ${err.message}`);
          return false;
        } finally {
          isSyncing = false;
        }
      }

      function saveState() {
        state.updatedAt = Date.now();
        const serialized = JSON.stringify(state);
        try {
          localStorage.setItem(STORAGE_KEY, serialized);
        } catch (err) {
          showToast('Warning: Could not save to browser storage.', 'error');
        }
        if (authSession && authSession.idToken) {
          pushStateToCloud(serialized);
        } else {
          setSyncStatus('Local Browser Storage (Guest)');
        }
      }

      async function pullStateFromCloud(initialLoad = false, notifyUser = false) {
        if (!authSession || !authSession.idToken) {
          if (notifyUser) showToast('Sign in to sync across PC and phone.', 'info');
          return;
        }
        if (isSyncing) return;

        try {
          const remote = await fbUserDbFetch('GET', null);
          if (remote && typeof remote === 'object') {
            const remoteNormalized = normalizeState(remote);
            const remoteSerialized = JSON.stringify(remoteNormalized);
            const localSerialized = JSON.stringify(state);

            if (initialLoad || (remoteNormalized.updatedAt > state.updatedAt && remoteSerialized !== localSerialized)) {
              state = remoteNormalized;
              localStorage.setItem(STORAGE_KEY, remoteSerialized);
              renderAll();
              setSyncStatus(`Loaded: ${authSession.email.split('@')[0]}`);
              if (notifyUser) showToast('Loaded saved calendar from Firebase!', 'success');
            } else if (remoteNormalized.updatedAt < state.updatedAt && remoteSerialized !== localSerialized) {
              const pushed = await pushStateToCloud(localSerialized);
              if (notifyUser) {
                showToast(pushed ? 'Uploaded changes to Firebase!' : 'Saved locally.', pushed ? 'success' : 'info');
              }
            } else {
              setSyncStatus(`Cloud synced: ${authSession.email.split('@')[0]}`);
              if (notifyUser) showToast('Already synced with Firebase.', 'info');
            }
          } else {
            const pushed = await pushStateToCloud(JSON.stringify(state));
            if (notifyUser) {
              showToast(pushed ? 'Saved initial state to Firebase!' : 'Saved locally.', pushed ? 'success' : 'info');
            }
          }
        } catch (err) {
          setSyncStatus('Local cache (sync failed)');
          if (notifyUser) showToast(`Sync failed: ${err.message}`, 'warning');
        }
      }

      function setAuthMode(mode) {
        authMode = mode;
        const loginBtn = document.getElementById('tab-login-btn');
        const regBtn = document.getElementById('tab-register-btn');
        const submitBtn = document.getElementById('profile-auth-submit-btn');
        const errEl = document.getElementById('profile-auth-error');
        if (errEl) errEl.classList.add('hidden');

        const activeCls = 'py-1.5 rounded-lg text-xs font-bold bg-orange-500 text-white transition';
        const idleCls = 'py-1.5 rounded-lg text-xs font-bold text-slate-600 dark:text-zinc-300 transition';

        if (mode === 'register') {
          regBtn.className = activeCls;
          loginBtn.className = idleCls;
          submitBtn.textContent = 'Create Account & Save Data';
        } else {
          loginBtn.className = activeCls;
          regBtn.className = idleCls;
          submitBtn.textContent = 'Log In & Load Data';
        }
      }

      function openProfileModal(defaultMode = 'login') {
        setAuthMode(defaultMode);
        document.getElementById('profile-username-input').value = (authSession && authSession.email) || '';
        document.getElementById('profile-password-input').value = '';
        openModal('profile-auth-modal');
        setTimeout(() => document.getElementById('profile-username-input').focus(), 50);
      }

      async function handleProfileAuthSubmit(e) {
        e.preventDefault();
        const email = document.getElementById('profile-username-input').value.trim();
        const password = document.getElementById('profile-password-input').value;
        const errEl = document.getElementById('profile-auth-error');
        errEl.classList.add('hidden');

        if (!email || !password) {
          errEl.textContent = 'Enter both your email and password.';
          errEl.classList.remove('hidden');
          return;
        }

        try {
          const endpoint = authMode === 'register' ? 'signUp' : 'signInWithPassword';
          const newSession = await fbAuthRequest(endpoint, email, password);
          saveAuthSession(newSession);

          if (authMode === 'register') {
            state = normalizeState(state);
            localStorage.setItem(STORAGE_KEY, JSON.stringify(state));
            await pushStateToCloud(JSON.stringify(state));
          } else {
            await pullStateFromCloud(true, false);
          }

          closeModal('profile-auth-modal');
          renderAll();
          showToast(
            authMode === 'register'
              ? `Account created & synced (${newSession.email})!`
              : `Signed in as ${newSession.email}!`,
            'success'
          );
        } catch (err) {
          errEl.textContent = `Auth error: ${err.message}`;
          errEl.classList.remove('hidden');
        }
      }

      function signOutProfile() {
        saveAuthSession(null);
        updateProfileUI();
        setSyncStatus('Local Browser Storage (Guest)');
        closeModal('options-modal');
        showToast('Signed out.', 'info');
      }

      function updatePushStatusLabel() {
        const lbl = document.getElementById('push-status-label');
        if (!lbl) return;
        const map = {
          off: 'Push: Off',
          pc: 'Push: PC',
          phone: 'Push: Phone',
          both: 'Push: PC + Phone'
        };
        lbl.textContent = map[state.pushConfig.target] || 'Push: Off';
      }

      async function requestPcNotificationPermission() {
        if (!('Notification' in window)) {
          showToast('This browser does not support PC notifications.', 'warning');
          return;
        }
        const perm = await Notification.requestPermission();
        if (perm === 'granted') {
          showToast('PC notifications enabled!', 'success');
        } else {
          showToast(`PC notification permission: ${perm}`, 'warning');
        }
      }

      async function sendPushNotification(title, message, overrideConfig = null) {
        const cfg = overrideConfig || state.pushConfig;
        if (!cfg || cfg.target === 'off') return;

        const wantsPc = cfg.target === 'pc' || cfg.target === 'both';
        const wantsPhone = cfg.target === 'phone' || cfg.target === 'both';

        if (wantsPc && 'Notification' in window) {
          if (Notification.permission === 'granted') {
            new Notification(title, { body: message });
          } else if (Notification.permission === 'default') {
            const perm = await Notification.requestPermission();
            if (perm === 'granted') new Notification(title, { body: message });
          }
        }

        if (wantsPhone) {
          const server = (cfg.ntfyServer || 'https://ntfy.sh').trim().replace(/\/+$/, '');
          const topic = (cfg.ntfyTopic || '').trim();
          if (!topic) {
            showToast('Enter an ntfy topic name for cellphone push alerts.', 'warning');
            return;
          }
          try {
            const resp = await fetch(`${server}/${encodeURIComponent(topic)}`, {
              method: 'POST',
              body: message,
              headers: { 'Title': title }
            });
            if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
          } catch (err) {
            showToast(`Could not send cellphone push (${err.message}).`, 'error');
          }
        }
      }

      function getActiveChannel() {
        if (!state.channels.length) return null;
        const found = state.channels.find(c => c.id === state.activeChannelId);
        if (found) return found;
        state.activeChannelId = state.channels[0].id;
        return state.channels[0];
      }

      function getDayEntry(channelId, dateKey) {
        if (!state.channelSchedules[channelId]) state.channelSchedules[channelId] = { daysByDate: {} };
        if (!state.channelSchedules[channelId].daysByDate[dateKey]) {
          state.channelSchedules[channelId].daysByDate[dateKey] = createEmptyDayEntry();
        }
        return state.channelSchedules[channelId].daysByDate[dateKey];
      }

      function moveScheduledPostToDate(channelId, fromDateKey, postId, toDateKey) {
        if (!channelId || !fromDateKey || !toDateKey || fromDateKey === toDateKey) return;
        const sourceDay = getDayEntry(channelId, fromDateKey);
        const idx = sourceDay.posts.findIndex(p => p.id === postId);
        if (idx === -1) return;

        const [movedPost] = sourceDay.posts.splice(idx, 1);
        const targetDay = getDayEntry(channelId, toDateKey);
        targetDay.posts.push(movedPost);

        saveState();
        renderAll();
        showToast(`Moved "${movedPost.title}" to ${formatShortDate(parseDateKey(toDateKey))}`, 'success');
      }

      function showToast(message, variant = 'info') {
        const container = document.getElementById('toast-container');
        const toast = document.createElement('div');
        const colors = {
          info: 'bg-zinc-900 dark:bg-zinc-800 text-white border-zinc-700',
          success: 'bg-emerald-600 text-white border-emerald-500',
          warning: 'bg-amber-600 text-white border-amber-500',
          error: 'bg-red-600 text-white border-red-500'
        };
        toast.className = `pointer-events-auto px-4 py-3 rounded-xl border shadow-lg text-xs sm:text-sm font-medium flex items-center justify-between gap-3 transition-all duration-200 ${colors[variant] || colors.info}`;
        toast.innerHTML = `<span>${escapeHtml(message)}</span>`;
        container.appendChild(toast);

        setTimeout(() => {
          toast.classList.add('opacity-0', 'translate-y-2');
          setTimeout(() => toast.remove(), 220);
        }, 3200);
      }

      function escapeHtml(str) {
        return String(str)
          .replace(/&/g, '&amp;')
          .replace(/</g, '&lt;')
          .replace(/>/g, '&gt;')
          .replace(/"/g, '&quot;')
          .replace(/'/g, '&#39;');
      }

      function initTheme() {
        const savedTheme = localStorage.getItem(THEME_KEY);
        if (savedTheme === 'light') document.documentElement.classList.remove('dark');
        else document.documentElement.classList.add('dark');
      }

      function toggleTheme() {
        const isDark = document.documentElement.classList.toggle('dark');
        localStorage.setItem(THEME_KEY, isDark ? 'dark' : 'light');
      }

      function getAvailableChannelTags() {
        const set = new Set([ALL_CHANNELS_TAG]);
        state.channels.forEach(ch => {
          if (ch.name && ch.name.trim()) set.add(sanitizeTag(ch.name.trim()));
        });
        return Array.from(set);
      }

      function populateTagDropdowns(preserveFilterValue = 'ALL') {
        const tags = getAvailableChannelTags();
        const optionsHtml = tags.map(t => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join('');

        const quickSelect = document.getElementById('idea-channel-tag-select');
        const currentQuick = quickSelect.value;
        quickSelect.innerHTML = optionsHtml;
        quickSelect.value = (currentQuick && tags.includes(currentQuick)) ? currentQuick : ALL_CHANNELS_TAG;

        const bulkSelect = document.getElementById('bulk-tag-select');
        const currentBulk = bulkSelect.value;
        bulkSelect.innerHTML = optionsHtml;
        bulkSelect.value = (currentBulk && tags.includes(currentBulk)) ? currentBulk : ALL_CHANNELS_TAG;

        const filterSelect = document.getElementById('bank-filter-tag');
        filterSelect.innerHTML = `<option value="ALL">All Tags</option>` + optionsHtml;
        filterSelect.value = (preserveFilterValue === 'ALL' || tags.includes(preserveFilterValue)) ? preserveFilterValue : 'ALL';
      }

      function getChannelRelevanceRank(ideaTag, activeChannel) {
        const tag = sanitizeTag(ideaTag).toLowerCase();
        const chName = (activeChannel && activeChannel.name ? activeChannel.name : '').trim().toLowerCase();
        if (chName && tag === chName) return 0;
        if (tag === ALL_CHANNELS_TAG.toLowerCase()) return 1;
        return 2;
      }

      function renderChannelTabs() {
        const activeCh = getActiveChannel();
        const barEl = document.getElementById('channel-tabs-bar');
        const canRemove = state.channels.length > 1;

        const tabsHtml = state.channels.map(ch => {
          const isSelected = activeCh && ch.id === activeCh.id;
          const pMeta = PLATFORM_META[ch.platform] || PLATFORM_META.YouTube;
          return `
            <div class="inline-flex items-center rounded-xl border transition ${
              isSelected
                ? 'bg-orange-500 text-white border-orange-500 shadow-sm shadow-orange-500/20'
                : 'bg-slate-100 dark:bg-zinc-800/80 text-slate-700 dark:text-zinc-300 border-slate-200 dark:border-zinc-700/80 hover:border-orange-400'
            }">
              <button type="button" data-select-channel="${ch.id}" class="inline-flex items-center gap-2 px-3 py-2 text-xs font-bold">
                <span>${escapeHtml(ch.name)}</span>
                <span class="text-[10px] px-1.5 py-0.2 rounded ${
                  isSelected ? 'bg-white/20 text-white' : `border ${pMeta.badge}`
                }">${escapeHtml(ch.platform)}</span>
              </button>
              <button type="button" data-prompt-rename-channel="${ch.id}" title="Rename ${escapeHtml(ch.name)}" aria-label="Rename ${escapeHtml(ch.name)}" class="px-1.5 py-2 text-[11px] font-bold opacity-75 hover:opacity-100 ${
                isSelected ? 'text-white hover:text-sky-100' : 'text-slate-400 hover:text-sky-500'
              }">✎</button>
              ${canRemove ? `
                <button type="button" data-prompt-remove-channel="${ch.id}" title="Remove ${escapeHtml(ch.name)}" aria-label="Remove ${escapeHtml(ch.name)}" class="pr-2.5 pl-0.5 py-2 text-xs font-bold opacity-75 hover:opacity-100 ${
                  isSelected ? 'text-white hover:text-red-100' : 'text-slate-400 hover:text-red-500'
                }">&times;</button>
              ` : ''}
            </div>
          `;
        }).join('');

        const addBtnHtml = `
          <button id="add-channel-plus-btn" type="button" title="Add another channel" aria-label="Add another channel" class="inline-flex items-center gap-1 px-3 py-2 rounded-xl text-xs font-bold bg-orange-500/10 hover:bg-orange-500/20 text-orange-600 dark:text-orange-400 border border-dashed border-orange-500/50 transition">
            <svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2.5" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M12 4v16m8-8H4"/></svg>
            <span>Add Channel</span>
          </button>
        `;

        barEl.innerHTML = tabsHtml + addBtnHtml;
        document.getElementById('active-channel-meta').textContent = activeCh
          ? `Viewing ${activeCh.name} (${state.channels.length} channel${state.channels.length === 1 ? '' : 's'} total)`
          : 'No channels yet — click + Add Channel';
        document.getElementById('bank-active-channel-badge').textContent = activeCh ? `Top: ${activeCh.name}` : 'Top: All';

        const renameBtn = document.getElementById('rename-active-channel-btn');
        const delBtn = document.getElementById('remove-active-channel-btn');
        if (activeCh) {
          renameBtn.classList.remove('hidden');
          if (canRemove) delBtn.classList.remove('hidden');
          else delBtn.classList.add('hidden');
        } else {
          renameBtn.classList.add('hidden');
          delBtn.classList.add('hidden');
        }
      }

      function renderTagBadge(tagValue, isMatchedToActive = false) {
        const tag = sanitizeTag(tagValue);
        const displayTag = formatTagDisplay(tag);
        const isAll = tag.toLowerCase() === ALL_CHANNELS_TAG.toLowerCase();
        const style = isMatchedToActive
          ? 'bg-orange-500/20 text-orange-700 dark:text-orange-300 border-orange-500/40'
          : isAll
            ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border-emerald-500/30'
            : 'bg-sky-500/15 text-sky-700 dark:text-sky-300 border-sky-500/30';
        const prefix = isMatchedToActive ? '★ ' : '# ';
        return `<span title="${escapeHtml(tag)}" class="text-[10px] font-bold px-2 py-0.5 rounded-md border whitespace-nowrap ${style}">${prefix}${escapeHtml(displayTag)}</span>`;
      }

      function renderIdeaBank() {
        const activeCh = getActiveChannel();
        const listEl = document.getElementById('idea-bank-list');
        const searchVal = document.getElementById('bank-search-input').value.trim().toLowerCase();
        const currentTagFilter = document.getElementById('bank-filter-tag').value;
        populateTagDropdowns(currentTagFilter);
        const tagFilter = document.getElementById('bank-filter-tag').value;
        const platformFilter = document.getElementById('bank-filter-platform').value;
        const typeFilter = document.getElementById('bank-filter-type').value;
        const allTags = getAvailableChannelTags();

        document.getElementById('bank-total-badge').textContent = state.ideaBank.length;
        document.getElementById('mobile-bank-count').textContent = state.ideaBank.length;

        const filtered = state.ideaBank
          .map((item, origIdx) => ({ item, origIdx }))
          .filter(({ item }) => {
            const itemTag = sanitizeTag(item.channelTag).toLowerCase();
            const itemDur = (item.duration || '').toLowerCase();
            const itemDesc = (item.description || '').toLowerCase();
            const itemUrl = (item.docUrl || '').toLowerCase();
            const matchesSearch = !searchVal
              || item.title.toLowerCase().includes(searchVal)
              || itemDesc.includes(searchVal)
              || itemUrl.includes(searchVal)
              || itemTag.includes(searchVal)
              || itemDur.includes(searchVal);
            const matchesTag = tagFilter === 'ALL' || itemTag === tagFilter.toLowerCase();
            const matchesPlatform = platformFilter === 'ALL' || item.platform === platformFilter;
            const matchesType = typeFilter === 'ALL' || item.type === typeFilter || (typeFilter === 'Brand Deal' && item.isSponsored);
            return matchesSearch && matchesTag && matchesPlatform && matchesType;
          })
          .sort((a, b) => {
            const rankA = getChannelRelevanceRank(a.item.channelTag, activeCh);
            const rankB = getChannelRelevanceRank(b.item.channelTag, activeCh);
            if (rankA !== rankB) return rankA - rankB;
            return a.origIdx - b.origIdx;
          })
          .map(({ item }) => item);

        if (filtered.length === 0) {
          listEl.innerHTML = `<div class="text-center py-10 px-4 rounded-2xl border border-dashed border-slate-300 dark:border-zinc-800 text-slate-400 dark:text-zinc-500"><p class="text-xs font-semibold">No ideas in bank yet</p><p class="text-[11px] mt-1">Add a new idea above or use Bulk Paste.</p></div>`;
          return;
        }

        listEl.innerHTML = filtered.map(idea => {
          const pStyle = PLATFORM_META[idea.platform] || PLATFORM_META.YouTube;
          const tagText = sanitizeTag(idea.channelTag);
          const isMatched = activeCh && getChannelRelevanceRank(tagText, activeCh) === 0;
          const cardTagOptions = allTags.map(t => `<option value="${escapeHtml(t)}" ${t.toLowerCase() === tagText.toLowerCase() ? 'selected' : ''}>${escapeHtml(t)}</option>`).join('');
          const hasDesc = Boolean((idea.description || '').trim());
          const docLinkHtml = renderDocLinkAnchor(idea.docUrl, false);

          return `
            <div draggable="true" data-idea-id="${idea.id}" title="Double-click to open description" class="idea-card group p-3 rounded-xl ${
              isMatched
                ? 'bg-orange-500/5 hover:bg-orange-500/10 dark:bg-orange-500/10 dark:hover:bg-orange-500/15 border-orange-400/70 dark:border-orange-500/50'
                : 'bg-slate-50 hover:bg-white dark:bg-zinc-800/70 dark:hover:bg-zinc-800 border-slate-200 dark:border-zinc-700/80 hover:border-orange-400 dark:hover:border-orange-500/60'
            } border shadow-2xs transition cursor-grab active:cursor-grabbing">
              <div class="flex flex-wrap items-center gap-1.5 mb-1.5">
                <span class="text-[10px] font-bold px-2 py-0.5 rounded-md border ${pStyle.badge}">${escapeHtml(idea.platform)}</span>
                <span class="text-[10px] font-medium px-2 py-0.5 rounded-md bg-slate-200/70 dark:bg-zinc-700 text-slate-700 dark:text-zinc-300">${escapeHtml(idea.type)}</span>
                ${renderTagBadge(tagText, isMatched)}
                ${idea.isSponsored ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-md bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30">★ Brand</span>` : ''}
                ${idea.duration ? `<span class="text-[10px] font-semibold px-1.5 py-0.5 rounded-md bg-purple-500/15 text-purple-600 dark:text-purple-300">⏱ ${escapeHtml(idea.duration)}</span>` : ''}
                ${hasDesc ? `<span class="text-[10px] font-semibold px-1.5 py-0.5 rounded-md bg-zinc-200/80 dark:bg-zinc-700 text-slate-600 dark:text-zinc-300">Notes</span>` : ''}
                ${docLinkHtml}
              </div>

              <p class="text-xs sm:text-sm font-semibold text-slate-800 dark:text-zinc-100 leading-snug mb-1.5 select-none">${escapeHtml(idea.title)}</p>
              ${hasDesc ? `<p class="text-[11px] text-slate-500 dark:text-zinc-400 line-clamp-2 mb-2 select-none">${escapeHtml(idea.description)}</p>` : '<div class="mb-1"></div>'}

              <div class="mb-2 flex items-center gap-1.5">
                <span class="text-[10px] font-semibold text-slate-400 dark:text-zinc-500 shrink-0">Channel Tag:</span>
                <select data-action="card-tag-change" data-id="${idea.id}" aria-label="Idea channel tag" class="w-full px-2 py-1 rounded-lg text-[11px] font-semibold bg-white dark:bg-zinc-900 border border-slate-200 dark:border-zinc-700 focus:outline-none focus:ring-1 focus:ring-orange-500">${cardTagOptions}</select>
              </div>

              <div class="flex items-center justify-between gap-2 pt-1.5 border-t border-slate-200/70 dark:border-zinc-700/60">
                <button type="button" data-action="schedule-idea" data-id="${idea.id}" class="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-orange-500 hover:bg-orange-600 text-white transition"><span>Schedule to Day</span></button>
                <div class="flex items-center gap-1">
                  <button type="button" data-action="edit-idea" data-id="${idea.id}" title="Edit Idea" class="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-zinc-200">Edit</button>
                  <button type="button" data-action="delete-idea" data-id="${idea.id}" title="Delete Idea" class="p-1.5 rounded-lg text-slate-400 hover:text-red-500">&times;</button>
                </div>
              </div>
            </div>
          `;
        }).join('');

        document.querySelectorAll('.idea-card').forEach(card => {
          card.addEventListener('dragstart', e => {
            if (e.target && (e.target.tagName === 'SELECT' || e.target.closest('a'))) { e.preventDefault(); return; }
            e.dataTransfer.setData('text/plain', JSON.stringify({ kind: 'bank-idea', ideaId: card.dataset.ideaId }));
            e.dataTransfer.effectAllowed = 'move';
            card.classList.add('opacity-50');
          });
          card.addEventListener('dragend', () => card.classList.remove('opacity-50'));
        });
      }

      function findDocTargetItem(target) {
        if (!target) return null;
        if (target.source === 'bank') {
          return state.ideaBank.find(i => i.id === target.id) || null;
        }
        if (target.source === 'week') {
          const activeCh = getActiveChannel();
          if (!activeCh || !target.dateKey) return null;
          return getDayEntry(activeCh.id, target.dateKey).posts.find(p => p.id === target.id) || null;
        }
        return null;
      }

      function syncDetailOpenLinkButton(rawUrl) {
        const linkEl = document.getElementById('detail-open-url-link');
        const safeHref = normalizeDocUrl(rawUrl);
        if (safeHref) {
          linkEl.href = safeHref;
          linkEl.classList.remove('hidden');
        } else {
          linkEl.href = '#';
          linkEl.classList.add('hidden');
        }
      }

      function openDocumentModal(source, id, dateKey = '') {
        const target = { source, id, dateKey };
        const item = findDocTargetItem(target);
        if (!item) return;
        inspectedDocTarget = target;

        const isScheduledPost = source === 'week';
        document.getElementById('detail-doc-kind-badge').textContent = isScheduledPost
          ? `Scheduled Post (${formatShortDate(parseDateKey(dateKey))})`
          : 'Idea Document';
        document.getElementById('detail-schedule-btn').classList.toggle('hidden', isScheduledPost);

        const pStyle = PLATFORM_META[item.platform] || PLATFORM_META.YouTube;
        const tagText = sanitizeTag(item.channelTag);

        document.getElementById('detail-modal-title-input').value = item.title;
        document.getElementById('detail-modal-url-input').value = item.docUrl || '';
        syncDetailOpenLinkButton(item.docUrl || '');

        document.getElementById('detail-modal-badges').innerHTML = `
          <span class="text-[10px] font-bold px-2 py-0.5 rounded-md border ${pStyle.badge}">${escapeHtml(item.platform)}</span>
          <span class="text-[10px] font-medium px-2 py-0.5 rounded-md bg-slate-200/70 dark:bg-zinc-700">${escapeHtml(item.type)}</span>
          ${renderTagBadge(tagText, false)}
          ${item.isSponsored ? `<span class="text-[10px] font-bold px-2 py-0.5 rounded-md bg-amber-500/15 text-amber-700 dark:text-amber-300 border border-amber-500/30">★ Brand</span>` : ''}
          ${item.duration ? `<span class="text-[10px] font-semibold px-1.5 py-0.5 rounded-md bg-purple-500/15 text-purple-600 dark:text-purple-300">⏱ ${escapeHtml(item.duration)}</span>` : ''}
        `;
        document.getElementById('detail-modal-description-textarea').value = item.description || '';
        document.getElementById('detail-saved-indicator').textContent = 'Double-click any card to open notes';

        openModal('idea-detail-modal');
      }

      function saveDocumentFromModal() {
        const item = findDocTargetItem(inspectedDocTarget);
        if (!item) return;

        const newTitle = document.getElementById('detail-modal-title-input').value.trim();
        const newDesc = document.getElementById('detail-modal-description-textarea').value.trim();
        const newUrl = normalizeDocUrl(document.getElementById('detail-modal-url-input').value);
        if (!newTitle) {
          showToast('Title cannot be empty.', 'warning');
          return;
        }

        item.title = newTitle;
        item.description = newDesc;
        item.docUrl = newUrl;
        syncDetailOpenLinkButton(newUrl);
        saveState();
        renderAll();
        document.getElementById('detail-saved-indicator').textContent = 'Saved';
        showToast('Saved changes', 'success');
      }

      function getMonthGridCells(monthKey) {
        const [y, m] = monthKey.split('-').map(Number);
        const firstOfMonth = new Date(y, m - 1, 1, 0, 0, 0, 0);
        const lastOfMonth = new Date(y, m, 0, 0, 0, 0, 0);
        const gridStart = addDays(firstOfMonth, -getMondayIndex(firstOfMonth.getDay()));
        const gridEnd = addDays(lastOfMonth, 6 - getMondayIndex(lastOfMonth.getDay()));
        const keys = [];
        for (let cur = new Date(gridStart); cur <= gridEnd; cur = addDays(cur, 1)) {
          keys.push({ key: formatDateKey(cur), inMonth: cur.getMonth() === m - 1 });
        }
        return keys;
      }

      function getVisibleDateKeysForCurrentView() {
        if (state.calendarViewMode === 'monthly') return getMonthGridCells(state.activeMonthKey);
        const monday = parseDateKey(state.activeWeekKey);
        return Array.from({ length: 7 }, (_, idx) => ({ key: formatDateKey(addDays(monday, idx)), inMonth: true }));
      }

      function renderActiveChannelHud() {
        const activeCh = getActiveChannel();
        const barsContainer = document.getElementById('platform-bars-container');
        if (!activeCh) {
          document.getElementById('hud-channel-heading').textContent = 'No Channel Yet';
          document.getElementById('published-count-text').textContent = '0';
          document.getElementById('planned-count-text').textContent = '0';
          document.getElementById('completion-percent-text').textContent = '0%';
          document.getElementById('progress-ring-circle').style.strokeDashoffset = 251.2;
          document.getElementById('total-tasks-summary').textContent = '0/0 Prep Tasks Done';
          document.getElementById('brand-deals-summary').textContent = '0 Brand Deals';
          document.getElementById('hud-period-note').textContent = 'Click "+ Add Channel" to create your first channel HUD and calendar.';
          barsContainer.innerHTML = '';
          return;
        }

        const chSched = state.channelSchedules[activeCh.id] || { daysByDate: {} };
        document.getElementById('hud-channel-heading').textContent = `${activeCh.name} HUD`;

        const visibleEntries = getVisibleDateKeysForCurrentView();
        let totalPlanned = 0, totalPublished = 0, totalTasks = 0, completedTasks = 0, brandDealsCount = 0;
        const platformStats = {};
        PLATFORMS.forEach(p => { platformStats[p] = { planned: 0, published: 0 }; });

        visibleEntries.forEach(({ key, inMonth }) => {
          if (state.calendarViewMode === 'monthly' && !inMonth) return;
          const dayData = chSched.daysByDate[key];
          if (!dayData) return;
          (dayData.posts || []).forEach(post => {
            totalPlanned++;
            if (post.completed) totalPublished++;
            if (post.isSponsored || post.type === 'Brand Deal') brandDealsCount++;
            if (platformStats[post.platform]) {
              platformStats[post.platform].planned++;
              if (post.completed) platformStats[post.platform].published++;
            }
          });
          (dayData.tasks || []).forEach(task => {
            totalTasks++;
            if (task.completed) completedTasks++;
          });
        });

        const pct = totalPlanned === 0 ? 0 : Math.round((totalPublished / totalPlanned) * 100);
        const circumference = 2 * Math.PI * 40;
        document.getElementById('progress-ring-circle').style.strokeDashoffset = circumference - (pct / 100) * circumference;
        document.getElementById('completion-percent-text').textContent = `${pct}%`;
        document.getElementById('published-count-text').textContent = totalPublished;
        document.getElementById('planned-count-text').textContent = totalPlanned;
        document.getElementById('total-tasks-summary').textContent = `${completedTasks}/${totalTasks} Prep Tasks Done`;
        document.getElementById('brand-deals-summary').textContent = `${brandDealsCount} Brand Deal${brandDealsCount === 1 ? '' : 's'}`;

        const badge = document.getElementById('period-badge-status');
        const noteEl = document.getElementById('hud-period-note');
        const today = new Date();
        if (state.calendarViewMode === 'monthly') {
          const curMonthKey = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`;
          badge.textContent = state.activeMonthKey === curMonthKey ? 'Current Month' : 'Month View';
          badge.className = 'text-[11px] font-semibold px-2 py-0.5 rounded-full bg-orange-500/15 text-orange-600 dark:text-orange-400 shrink-0';
          noteEl.textContent = `Showing ${formatMonthTitle(parseDateKey(`${state.activeMonthKey}-01`))} for ${activeCh.name}.`;
        } else {
          const curWeekKey = formatDateKey(getMondayOfWeek(today));
          if (state.activeWeekKey === curWeekKey) {
            badge.textContent = 'Current Week';
            badge.className = 'text-[11px] font-semibold px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 shrink-0';
          } else if (state.activeWeekKey < curWeekKey) {
            badge.textContent = 'Past Week';
            badge.className = 'text-[11px] font-semibold px-2 py-0.5 rounded-full bg-slate-500/15 text-slate-600 dark:text-zinc-400 shrink-0';
          } else {
            badge.textContent = 'Upcoming Week';
            badge.className = 'text-[11px] font-semibold px-2 py-0.5 rounded-full bg-sky-500/15 text-sky-600 dark:text-sky-400 shrink-0';
          }
          noteEl.textContent = 'Dedicated HUD for the active channel (Mon–Sun). Prep tasks stay separate below.';
        }

        barsContainer.innerHTML = PLATFORMS.map(platform => {
          const stat = platformStats[platform];
          const pMeta = PLATFORM_META[platform];
          const barPct = stat.planned === 0 ? 0 : Math.round((stat.published / stat.planned) * 100);
          return `
            <div class="p-2.5 rounded-xl bg-slate-50 dark:bg-zinc-800/60 border border-slate-200/80 dark:border-zinc-800">
              <div class="flex items-center justify-between text-xs mb-1.5">
                <span class="font-semibold text-slate-700 dark:text-zinc-200">${platform}</span>
                <span class="font-bold text-slate-500 dark:text-zinc-400">${stat.published}/${stat.planned}</span>
              </div>
              <div class="w-full h-2 rounded-full bg-slate-200 dark:bg-zinc-700 overflow-hidden">
                <div class="h-full rounded-full ${pMeta.bar} transition-all duration-300" style="width: ${barPct}%"></div>
              </div>
            </div>
          `;
        }).join('');
      }

      function updateViewModeButtons() {
        const weeklyBtn = document.getElementById('view-weekly-btn');
        const monthlyBtn = document.getElementById('view-monthly-btn');
        const activeClasses = 'px-2.5 py-1.5 rounded-lg text-xs font-bold transition bg-orange-500 text-white shadow-2xs';
        const inactiveClasses = 'px-2.5 py-1.5 rounded-lg text-xs font-bold transition text-slate-600 dark:text-zinc-300 hover:bg-white dark:hover:bg-zinc-700';
        if (state.calendarViewMode === 'monthly') {
          monthlyBtn.className = activeClasses;
          weeklyBtn.className = inactiveClasses;
        } else {
          weeklyBtn.className = activeClasses;
          monthlyBtn.className = inactiveClasses;
        }
      }

      function renderActiveCalendar() {
        updateViewModeButtons();
        const activeCh = getActiveChannel();
        const containerEl = document.getElementById('calendar-view-container');
        const todayStr = new Date().toDateString();

        if (!activeCh) {
          document.getElementById('period-range-label').textContent = 'No Channels';
          document.getElementById('active-calendar-title').textContent = 'Calendar (Mon – Sun)';
          containerEl.innerHTML = `
            <div class="rounded-2xl border border-dashed border-slate-300 dark:border-zinc-800 bg-white dark:bg-zinc-900 p-10 text-center space-y-3">
              <p class="text-sm font-bold">No channels added yet</p>
              <p class="text-xs text-slate-500 dark:text-zinc-400 max-w-md mx-auto">Click <strong>+ Add Channel</strong> to create your first channel HUD and Monday–Sunday calendar.</p>
              <button type="button" data-open-add-channel="true" class="px-4 py-2 rounded-xl text-xs font-bold bg-orange-500 hover:bg-orange-600 text-white">+ Add Channel</button>
            </div>
          `;
          syncIdeaBankToMonthlyCalendarHeight();
          return;
        }

        if (state.calendarViewMode === 'monthly') {
          const [y, m] = state.activeMonthKey.split('-').map(Number);
          const firstOfMonth = new Date(y, m - 1, 1, 0, 0, 0, 0);
          document.getElementById('period-range-label').textContent = formatMonthTitle(firstOfMonth);
          document.getElementById('active-calendar-title').textContent = `${activeCh.name} — ${formatMonthTitle(firstOfMonth)} (Mon – Sun)`;

          const cells = getMonthGridCells(state.activeMonthKey);
          const dayHeadersHtml = SHORT_DAYS.map(d => `<div class="py-2 text-center text-[11px] font-extrabold uppercase tracking-wider text-slate-500 dark:text-zinc-400 bg-slate-100/80 dark:bg-zinc-800/70 rounded-xl">${d}</div>`).join('');

          const cellsHtml = cells.map(({ key, inMonth }) => {
            const dObj = parseDateKey(key);
            const isToday = dObj.toDateString() === todayStr;
            const dayData = getDayEntry(activeCh.id, key);
            const publishedCount = dayData.posts.filter(p => p.completed).length;

            const postsMiniHtml = dayData.posts.map(post => {
              const pMeta = PLATFORM_META[post.platform] || PLATFORM_META.YouTube;
              const compactLinkHtml = renderDocLinkAnchor(post.docUrl, true);
              return `
                <div draggable="true" data-post-id="${post.id}" data-from-date="${key}" title="Double-click to open notes • Drag to another day" class="scheduled-post-card p-1.5 rounded-lg border text-[11px] leading-tight cursor-grab active:cursor-grabbing ${
                  post.completed ? 'bg-emerald-500/10 border-emerald-500/30 opacity-75' : 'bg-slate-50 dark:bg-zinc-800/90 border-slate-200 dark:border-zinc-700'
                }">
                  <div class="flex items-start gap-1.5">
                    <input type="checkbox" ${post.completed ? 'checked' : ''} data-action="toggle-post" data-date="${key}" data-id="${post.id}" class="mt-0.5 rounded border-slate-300 dark:border-zinc-600 text-emerald-500 focus:ring-emerald-500 cursor-pointer shrink-0" />
                    <span class="flex-1 min-w-0 font-semibold break-words select-none ${post.completed ? 'line-through text-slate-400 dark:text-zinc-500' : 'text-slate-800 dark:text-zinc-100'}">${escapeHtml(post.title)}</span>
                  </div>
                  <div class="flex flex-wrap items-center justify-between gap-1 mt-1 pl-4">
                    <div class="flex items-center gap-1">
                      <span class="text-[9px] font-bold px-1 rounded border ${pMeta.badge}">${escapeHtml(post.platform)}</span>
                      ${compactLinkHtml}
                    </div>
                    <div class="flex items-center gap-1">
                      <button type="button" data-action="edit-post" data-date="${key}" data-id="${post.id}" class="text-slate-400 hover:text-slate-700 dark:hover:text-zinc-200 text-[10px]">Edit</button>
                      <button type="button" data-action="delete-post" data-date="${key}" data-id="${post.id}" class="text-slate-400 hover:text-red-500 text-[10px]">&times;</button>
                    </div>
                  </div>
                </div>
              `;
            }).join('');

            return `
              <div data-date-key="${key}" class="day-dropzone min-h-[132px] p-2 rounded-xl border flex flex-col justify-between transition-colors ${
                isToday ? 'bg-white dark:bg-zinc-900 border-orange-500 ring-1 ring-orange-500/40'
                : inMonth ? 'bg-white dark:bg-zinc-900 border-slate-200 dark:border-zinc-800'
                : 'bg-slate-100/60 dark:bg-zinc-950/60 border-slate-200/60 dark:border-zinc-800/50 opacity-65'
              }">
                <div>
                  <div class="flex items-center justify-between mb-1.5">
                    <span class="text-xs font-bold ${isToday ? 'px-1.5 py-0.5 rounded bg-orange-500 text-white' : 'text-slate-700 dark:text-zinc-300'}">${dObj.getDate()}</span>
                    ${dayData.posts.length > 0 ? `<span class="text-[10px] font-bold text-slate-400">${publishedCount}/${dayData.posts.length}</span>` : ''}
                  </div>
                  <div class="space-y-1.5">${postsMiniHtml || `<div class="text-[10px] text-slate-300 dark:text-zinc-700 py-2 text-center">Drop idea or post</div>`}</div>
                </div>
              </div>
            `;
          }).join('');

          containerEl.innerHTML = `<div class="grid grid-cols-7 gap-2 mb-2">${dayHeadersHtml}</div><div class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 lg:grid-cols-7 gap-2">${cellsHtml}</div>`;
        } else {
          const mondayDate = parseDateKey(state.activeWeekKey);
          const sundayDate = addDays(mondayDate, 6);
          document.getElementById('period-range-label').textContent = `Mon, ${formatShortDate(mondayDate)} – Sun, ${formatShortDate(sundayDate)}`;
          document.getElementById('active-calendar-title').textContent = `${activeCh.name} — Weekly Schedule (Mon – Sun)`;

          const cardsHtml = Array.from({ length: 7 }, (_, dayIdx) => {
            const dayDate = addDays(mondayDate, dayIdx);
            const dateKey = formatDateKey(dayDate);
            const isToday = dayDate.toDateString() === todayStr;
            const dayData = getDayEntry(activeCh.id, dateKey);
            const publishedInDay = dayData.posts.filter(p => p.completed).length;

            return `
              <div data-date-key="${dateKey}" class="day-dropzone flex flex-col rounded-2xl bg-white dark:bg-zinc-900 border ${isToday ? 'border-orange-500 ring-1 ring-orange-500/40' : 'border-slate-200 dark:border-zinc-800'} shadow-2xs overflow-hidden transition-colors">
                <div class="px-3.5 py-2.5 border-b border-slate-200 dark:border-zinc-800 flex items-center justify-between ${isToday ? 'bg-orange-500/10' : 'bg-slate-50/80 dark:bg-zinc-900/90'}">
                  <div>
                    <div class="flex items-center gap-1.5">
                      <span class="font-bold text-xs uppercase tracking-wider ${isToday ? 'text-orange-600 dark:text-orange-400' : 'text-slate-700 dark:text-zinc-200'}">${SHORT_DAYS[dayIdx]}</span>
                      ${isToday ? '<span class="text-[10px] font-extrabold uppercase px-1.5 py-0.2 rounded bg-orange-500 text-white">Today</span>' : ''}
                    </div>
                    <p class="text-[11px] text-slate-500 dark:text-zinc-400">${formatShortDate(dayDate)}</p>
                  </div>
                  <span class="text-[11px] font-bold px-2 py-0.5 rounded-full bg-slate-200/70 dark:bg-zinc-800 text-slate-600 dark:text-zinc-300">${publishedInDay}/${dayData.posts.length}</span>
                </div>
                <div class="p-3 flex-1 space-y-2">
                  <span class="block text-[10px] font-bold uppercase tracking-wider text-orange-600 dark:text-orange-400">Content Posts</span>
                  <div class="space-y-2 min-h-[64px]">
                    ${dayData.posts.length === 0 ? `<div class="py-4 px-2 text-center rounded-xl border border-dashed border-slate-200 dark:border-zinc-800 text-[11px] text-slate-400 dark:text-zinc-600">Drop idea or post here</div>`
                    : dayData.posts.map(post => {
                      const pMeta = PLATFORM_META[post.platform] || PLATFORM_META.YouTube;
                      const tagText = sanitizeTag(post.channelTag);
                      const durText = post.duration || post.timeSlot || '';
                      const compactLinkHtml = renderDocLinkAnchor(post.docUrl, true);
                      return `
                        <div draggable="true" data-post-id="${post.id}" data-from-date="${dateKey}" title="Double-click to open notes • Drag to another day" class="scheduled-post-card p-2.5 rounded-xl border transition cursor-grab active:cursor-grabbing ${post.completed ? 'bg-emerald-500/5 border-emerald-500/30 opacity-80' : 'bg-slate-50 dark:bg-zinc-800/80 border-slate-200 dark:border-zinc-700/80'}">
                          <div class="flex items-start gap-2">
                            <input type="checkbox" ${post.completed ? 'checked' : ''} data-action="toggle-post" data-date="${dateKey}" data-id="${post.id}" class="mt-0.5 rounded border-slate-300 dark:border-zinc-600 text-emerald-500 focus:ring-emerald-500 cursor-pointer shrink-0" />
                            <div class="min-w-0 flex-1">
                              <div class="flex flex-wrap items-center gap-1 mb-1">
                                <span class="text-[9px] font-bold px-1.5 py-0.5 rounded border ${pMeta.badge}">${escapeHtml(post.platform)}</span>
                                <span class="text-[9px] font-medium px-1.5 py-0.5 rounded bg-slate-200/70 dark:bg-zinc-700 text-slate-600 dark:text-zinc-300">${escapeHtml(post.type)}</span>
                                ${renderTagBadge(tagText, false)}
                                ${post.isSponsored ? `<span class="text-[9px] font-bold px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-700 dark:text-amber-300">★ Brand</span>` : ''}
                                ${durText ? `<span class="text-[9px] font-semibold px-1.5 py-0.5 rounded bg-purple-500/15 text-purple-600 dark:text-purple-300">⏱ ${escapeHtml(durText)}</span>` : ''}
                                ${compactLinkHtml}
                              </div>
                              <p class="text-xs font-semibold leading-snug break-words select-none ${post.completed ? 'line-through text-slate-400 dark:text-zinc-500' : 'text-slate-800 dark:text-zinc-100'}">${escapeHtml(post.title)}</p>
                              ${(post.description || '').trim() ? `<p class="text-[10px] text-slate-500 dark:text-zinc-400 mt-1 line-clamp-2 select-none">${escapeHtml(post.description)}</p>` : ''}
                            </div>
                          </div>
                          <div class="flex items-center justify-end gap-1 mt-2 pt-1.5 border-t border-slate-200/60 dark:border-zinc-700/60">
                            <button type="button" data-action="unschedule-post" data-date="${dateKey}" data-id="${post.id}" class="px-1.5 py-0.5 rounded text-[10px] font-medium text-slate-500 hover:text-orange-500 hover:bg-orange-500/10 transition">&larr; Bank</button>
                            <button type="button" data-action="edit-post" data-date="${dateKey}" data-id="${post.id}" class="p-1 rounded text-slate-400 hover:text-slate-700 dark:hover:text-zinc-200">Edit</button>
                            <button type="button" data-action="delete-post" data-date="${dateKey}" data-id="${post.id}" class="p-1 rounded text-slate-400 hover:text-red-500">&times;</button>
                          </div>
                        </div>
                      `;
                    }).join('')}
                  </div>
                </div>
                <div class="p-3 bg-slate-50/70 dark:bg-zinc-950/50 border-t border-slate-200/80 dark:border-zinc-800 space-y-2">
                  <span class="block text-[10px] font-bold uppercase tracking-wider text-slate-400 dark:text-zinc-500">Prep & Production</span>
                  <div class="space-y-1.5">
                    ${dayData.tasks.map(task => `
                      <div class="flex items-start justify-between gap-1.5 text-xs">
                        <label class="flex items-start gap-1.5 cursor-pointer flex-1 min-w-0">
                          <input type="checkbox" ${task.completed ? 'checked' : ''} data-action="toggle-task" data-date="${dateKey}" data-id="${task.id}" class="mt-0.5 rounded border-slate-300 dark:border-zinc-700 text-sky-500 focus:ring-sky-500 shrink-0" />
                          <span class="leading-snug break-words ${task.completed ? 'line-through text-slate-400 dark:text-zinc-500' : 'text-slate-600 dark:text-zinc-300'}">${escapeHtml(task.text)}</span>
                        </label>
                        <button type="button" data-action="delete-task" data-date="${dateKey}" data-id="${task.id}" title="Remove prep task" aria-label="Remove prep task" class="text-slate-400 hover:text-red-500 px-1 py-0.5 rounded text-xs font-bold leading-none shrink-0 transition">&times;</button>
                      </div>
                    `).join('')}
                  </div>
                  <form data-action="add-task-form" data-date="${dateKey}" class="flex items-center gap-1 pt-1">
                    <input type="text" placeholder="+ Filming, edit, script..." class="w-full px-2 py-1 rounded-lg text-[11px] bg-white dark:bg-zinc-800 border border-slate-200 dark:border-zinc-700 focus:outline-none focus:ring-1 focus:ring-sky-500" />
                    <button type="submit" aria-label="Add Prep Task" class="px-2 py-1 rounded-lg text-[11px] font-bold bg-slate-200 hover:bg-slate-300 dark:bg-zinc-800 dark:hover:bg-zinc-700 text-slate-700 dark:text-zinc-300 transition">+</button>
                  </form>
                </div>
              </div>
            `;
          }).join('');

          containerEl.innerHTML = `<div class="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-7 gap-3.5">${cardsHtml}</div>`;
        }

        document.querySelectorAll('.scheduled-post-card').forEach(card => {
          card.addEventListener('dragstart', e => {
            if (e.target && (e.target.tagName === 'INPUT' || e.target.tagName === 'BUTTON' || e.target.closest('a'))) {
              e.preventDefault();
              return;
            }
            e.stopPropagation();
            const payload = JSON.stringify({
              kind: 'scheduled-post',
              postId: card.dataset.postId,
              fromDate: card.dataset.fromDate
            });
            e.dataTransfer.setData('text/plain', payload);
            e.dataTransfer.effectAllowed = 'move';
            card.classList.add('opacity-50');
          });
          card.addEventListener('dragend', () => card.classList.remove('opacity-50'));
        });

        document.querySelectorAll('.day-dropzone').forEach(zone => {
          zone.addEventListener('dragover', e => {
            e.preventDefault();
            zone.classList.add('ring-2', 'ring-orange-500', 'bg-orange-500/5');
          });
          zone.addEventListener('dragleave', () => zone.classList.remove('ring-2', 'ring-orange-500', 'bg-orange-500/5'));
          zone.addEventListener('drop', e => {
            e.preventDefault();
            zone.classList.remove('ring-2', 'ring-orange-500', 'bg-orange-500/5');
            const rawData = e.dataTransfer.getData('text/plain');
            const activeChannel = getActiveChannel();
            const targetDate = zone.dataset.dateKey;
            if (!rawData || !targetDate || !activeChannel) return;

            try {
              const parsed = JSON.parse(rawData);
              if (parsed && parsed.kind === 'scheduled-post' && parsed.postId && parsed.fromDate) {
                moveScheduledPostToDate(activeChannel.id, parsed.fromDate, parsed.postId, targetDate);
                return;
              }
              if (parsed && parsed.kind === 'bank-idea' && parsed.ideaId) {
                scheduleIdeaToDate(parsed.ideaId, activeChannel.id, targetDate);
                return;
              }
            } catch (_) {}
            scheduleIdeaToDate(rawData, activeChannel.id, targetDate);
          });
        });

        syncIdeaBankToMonthlyCalendarHeight();
      }

      function syncIdeaBankToMonthlyCalendarHeight() {
        const drawer = document.getElementById('idea-bank-drawer');
        const calCol = document.getElementById('calendar-column');
        const measureEl = document.getElementById('monthly-reference-measure');
        if (!drawer || !calCol || !measureEl) return;
        if (window.innerWidth < 1024) { drawer.style.height = ''; return; }

        const colWidth = calCol.getBoundingClientRect().width;
        measureEl.style.width = `${Math.max(Math.round(colWidth), 600)}px`;
        measureEl.className = 'fixed left-[-99999px] top-0 pointer-events-none invisible p-4 lg:p-6 space-y-5 flex flex-col';

        const headerSection = calCol.querySelector('section:nth-of-type(1)');
        const hudSection = calCol.querySelector('section:nth-of-type(2)');
        const dayHeadersHtml = SHORT_DAYS.map(d => `<div class="py-2 text-center text-[11px] font-extrabold uppercase tracking-wider text-slate-500 dark:text-zinc-400 bg-slate-100/80 dark:bg-zinc-800/70 rounded-xl">${d}</div>`).join('');
        const fiveWeekCellsHtml = Array.from({ length: 35 }, (_, idx) => `<div class="min-h-[132px] p-2 rounded-xl border bg-white dark:bg-zinc-900 border-slate-200 dark:border-zinc-800 flex flex-col justify-between"><div class="text-xs font-bold text-slate-700 dark:text-zinc-300">${idx + 1}</div></div>`).join('');

        measureEl.innerHTML = `${headerSection ? headerSection.outerHTML : ''}${hudSection ? hudSection.outerHTML : ''}<section class="space-y-3 flex-1"><div class="h-5"></div><div class="grid grid-cols-7 gap-2 mb-2">${dayHeadersHtml}</div><div class="grid grid-cols-7 gap-2">${fiveWeekCellsHtml}</div></section>`;
        const monthlyTotalHeight = Math.round(measureEl.getBoundingClientRect().height);
        if (monthlyTotalHeight > 0) drawer.style.height = `${monthlyTotalHeight}px`;
      }

      function renderAll() {
        updateProfileUI();
        updatePushStatusLabel();
        renderChannelTabs();
        renderIdeaBank();
        renderActiveChannelHud();
        renderActiveCalendar();
      }

      function switchChannel(channelId) {
        if (!state.channels.some(c => c.id === channelId)) return;
        state.activeChannelId = channelId;
        if (!state.channelSchedules[channelId]) state.channelSchedules[channelId] = { daysByDate: {} };
        saveState();
        renderAll();
      }

      function addChannel(name, platform) {
        const cleanName = (name || '').trim();
        if (!cleanName || cleanName.toLowerCase() === ALL_CHANNELS_TAG.toLowerCase()) {
          showToast('Enter a valid channel name.', 'warning');
          return;
        }
        const existing = state.channels.find(c => c.name.trim().toLowerCase() === cleanName.toLowerCase());
        if (existing) {
          state.activeChannelId = existing.id;
          saveState();
          renderAll();
          showToast(`Switched to existing channel "${existing.name}"`, 'info');
          return;
        }
        const newChannel = { id: generateId('chan'), name: cleanName, platform: platform || 'YouTube' };
        state.channels.push(newChannel);
        state.activeChannelId = newChannel.id;
        state.channelSchedules[newChannel.id] = { daysByDate: {} };
        saveState();
        populateTagDropdowns(document.getElementById('bank-filter-tag').value);
        document.getElementById('idea-channel-tag-select').value = cleanName;
        renderAll();
        showToast(`Added channel "${cleanName}" and its matching tag option`, 'success');
      }

      function openRenameChannelModal(channelId) {
        const target = state.channels.find(c => c.id === channelId);
        if (!target) return;
        document.getElementById('rename-channel-id').value = target.id;
        document.getElementById('rename-channel-name-input').value = target.name;
        document.getElementById('rename-channel-platform-select').value = target.platform || 'YouTube';
        openModal('rename-channel-modal');
        setTimeout(() => {
          const inp = document.getElementById('rename-channel-name-input');
          inp.focus();
          inp.select();
        }, 50);
      }

      function renameChannel(channelId, newNameRaw, newPlatform) {
        const target = state.channels.find(c => c.id === channelId);
        if (!target) return;

        const newName = (newNameRaw || '').trim();
        if (!newName || newName.toLowerCase() === ALL_CHANNELS_TAG.toLowerCase()) {
          showToast('Enter a valid channel name.', 'warning');
          return;
        }

        const duplicate = state.channels.find(
          c => c.id !== channelId && c.name.trim().toLowerCase() === newName.toLowerCase()
        );
        if (duplicate) {
          showToast(`A channel named "${duplicate.name}" already exists.`, 'warning');
          return;
        }

        const oldNameLower = target.name.trim().toLowerCase();
        target.name = newName;
        target.platform = newPlatform || target.platform || 'YouTube';

        state.ideaBank.forEach(idea => {
          if ((idea.channelTag || '').trim().toLowerCase() === oldNameLower) {
            idea.channelTag = newName;
          }
        });

        Object.values(state.channelSchedules || {}).forEach(chSched => {
          Object.values((chSched && chSched.daysByDate) || {}).forEach(dayEntry => {
            (dayEntry.posts || []).forEach(post => {
              if ((post.channelTag || '').trim().toLowerCase() === oldNameLower) {
                post.channelTag = newName;
              }
            });
          });
        });

        saveState();
        populateTagDropdowns(document.getElementById('bank-filter-tag').value);
        renderAll();
        showToast(`Renamed channel to "${newName}"`, 'success');
      }

      function promptRemoveChannel(channelId) {
        if (state.channels.length <= 1) {
          showToast('Keep at least one channel.', 'warning');
          return;
        }
        const target = state.channels.find(c => c.id === channelId);
        if (!target) return;
        pendingRemoveChannelId = target.id;
        document.getElementById('remove-channel-name-label').textContent = target.name;
        openModal('remove-channel-modal');
      }

      function confirmRemoveChannel() {
        if (!pendingRemoveChannelId || state.channels.length <= 1) {
          pendingRemoveChannelId = null;
          closeModal('remove-channel-modal');
          return;
        }
        const target = state.channels.find(c => c.id === pendingRemoveChannelId);
        pendingRemoveChannelId = null;
        closeModal('remove-channel-modal');
        if (!target) return;

        const removedLower = target.name.trim().toLowerCase();
        state.channels = state.channels.filter(c => c.id !== target.id);
        delete state.channelSchedules[target.id];

        if (state.activeChannelId === target.id) {
          state.activeChannelId = state.channels[0].id;
        }

        state.ideaBank.forEach(idea => {
          if ((idea.channelTag || '').trim().toLowerCase() === removedLower) {
            idea.channelTag = ALL_CHANNELS_TAG;
          }
        });

        saveState();
        populateTagDropdowns('ALL');
        renderAll();
        showToast(`Removed channel "${target.name}"`, 'info');
      }

      function scheduleIdeaToDate(ideaId, channelId, dateKey) {
        const idx = state.ideaBank.findIndex(item => item.id === ideaId);
        if (idx === -1) return;

        const channel = state.channels.find(c => c.id === channelId) || getActiveChannel();
        if (!channel) return;
        const [idea] = state.ideaBank.splice(idx, 1);
        const dayEntry = getDayEntry(channel.id, dateKey);

        dayEntry.posts.push({
          ...idea,
          id: generateId('post'),
          description: idea.description || '',
          docUrl: normalizeDocUrl(idea.docUrl || ''),
          channelTag: sanitizeTag(idea.channelTag),
          duration: idea.duration || '',
          completed: false
        });

        saveState();
        renderAll();
        closeDrawer();
        const dateLabel = formatShortDate(parseDateKey(dateKey));
        showToast(`Scheduled "${idea.title}" to ${channel.name} (${dateLabel})`, 'success');
        if (state.pushConfig.notifyOnSchedule) {
          sendPushNotification(
            `Scheduled: ${channel.name}`,
            `${idea.title} on ${dateLabel} (${idea.platform})`
          );
        }
      }

      function unschedulePostToBank(dateKey, postId) {
        const activeCh = getActiveChannel();
        if (!activeCh) return;
        const dayEntry = getDayEntry(activeCh.id, dateKey);
        const idx = dayEntry.posts.findIndex(p => p.id === postId);
        if (idx === -1) return;

        const [post] = dayEntry.posts.splice(idx, 1);
        state.ideaBank.unshift({
          id: generateId('idea'),
          title: post.title,
          description: post.description || '',
          docUrl: normalizeDocUrl(post.docUrl || ''),
          platform: post.platform,
          type: post.type,
          channelTag: sanitizeTag(post.channelTag),
          isSponsored: Boolean(post.isSponsored),
          duration: post.duration || post.timeSlot || ''
        });

        saveState();
        renderAll();
        showToast('Moved post back to Idea Bank', 'info');
      }

      function performSundayRollover() {
        const monday = parseDateKey(state.activeWeekKey);
        let rolledBackCount = 0;

        for (let i = 0; i < 7; i++) {
          const dKey = formatDateKey(addDays(monday, i));
          state.channels.forEach(ch => {
            const dayEntry = getDayEntry(ch.id, dKey);
            const remaining = [];
            dayEntry.posts.forEach(post => {
              if (post.completed) {
                remaining.push(post);
              } else {
                state.ideaBank.unshift({
                  id: generateId('idea'),
                  title: post.title,
                  description: post.description || '',
                  docUrl: normalizeDocUrl(post.docUrl || ''),
                  platform: post.platform,
                  type: post.type,
                  channelTag: sanitizeTag(post.channelTag),
                  isSponsored: Boolean(post.isSponsored),
                  duration: post.duration || post.timeSlot || ''
                });
                rolledBackCount++;
              }
            });
            dayEntry.posts = remaining;
          });
        }

        state.activeWeekKey = formatDateKey(addDays(monday, 7));
        saveState();
        renderAll();
        showToast(`Sunday Rollover complete! ${rolledBackCount} unposted item(s) returned to Idea Bank.`, 'success');
      }

      function jumpToToday() {
        const today = new Date();
        state.activeWeekKey = formatDateKey(getMondayOfWeek(today));
        state.activeMonthKey = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`;
        saveState();
        renderAll();
        showToast(state.calendarViewMode === 'monthly' ? 'Jumped to Current Month' : 'Jumped to Current Week (Mon–Sun)', 'info');
      }

      function openModal(id) { const el = document.getElementById(id); el.classList.remove('hidden'); el.classList.add('flex'); }
      function closeModal(id) { const el = document.getElementById(id); el.classList.add('hidden'); el.classList.remove('flex'); }

      function openDrawer() { document.getElementById('idea-bank-drawer').classList.remove('-translate-x-full'); document.getElementById('drawer-backdrop').classList.remove('hidden'); }
      function closeDrawer() { document.getElementById('idea-bank-drawer').classList.add('-translate-x-full'); document.getElementById('drawer-backdrop').classList.add('hidden'); }

      function openOptionsModal() {
        updateProfileUI();
        openModal('options-modal');
      }

      function openPushModal() {
        document.getElementById('push-target-select').value = state.pushConfig.target || 'off';
        document.getElementById('ntfy-server-input').value = state.pushConfig.ntfyServer || 'https://ntfy.sh';
        document.getElementById('ntfy-topic-input').value = state.pushConfig.ntfyTopic || '';
        document.getElementById('push-on-schedule-checkbox').checked = state.pushConfig.notifyOnSchedule !== false;
        openModal('push-modal');
      }

      function readPushFormValues() {
        const target = document.getElementById('push-target-select').value;
        const ntfyServer = (document.getElementById('ntfy-server-input').value || 'https://ntfy.sh').trim().replace(/\/+$/, '') || 'https://ntfy.sh';
        const ntfyTopic = document.getElementById('ntfy-topic-input').value.trim();
        const notifyOnSchedule = document.getElementById('push-on-schedule-checkbox').checked;
        return { target, ntfyServer, ntfyTopic, notifyOnSchedule };
      }

      function openAddChannelModal() {
        document.getElementById('channel-name-input').value = '';
        openModal('add-channel-modal');
        setTimeout(() => document.getElementById('channel-name-input').focus(), 50);
      }

      function openScheduleModal(ideaId) {
        const idea = state.ideaBank.find(i => i.id === ideaId);
        if (!idea) return;
        if (!state.channels.length) { showToast('Add a channel first.', 'warning'); return; }
        schedulingIdeaId = ideaId;
        const activeCh = getActiveChannel();
        const tagText = sanitizeTag(idea.channelTag);

        document.getElementById('schedule-modal-idea-title').textContent = idea.title;
        document.getElementById('schedule-modal-idea-meta').textContent = `${idea.platform} • ${idea.type} • Tag: ${tagText}`;

        const matchingChannel = state.channels.find(ch => ch.name.trim().toLowerCase() === tagText.toLowerCase());
        const defaultTargetId = matchingChannel ? matchingChannel.id : activeCh.id;

        document.getElementById('schedule-channel-select').innerHTML = state.channels.map(ch => `<option value="${ch.id}" ${ch.id === defaultTargetId ? 'selected' : ''}>${escapeHtml(ch.name)} (${escapeHtml(ch.platform)})</option>`).join('');

        let dayChoices = [];
        if (state.calendarViewMode === 'monthly') {
          const [y, m] = state.activeMonthKey.split('-').map(Number);
          const daysInMonth = new Date(y, m, 0).getDate();
          document.getElementById('schedule-days-label').textContent = `Choose Day in ${formatMonthTitle(new Date(y, m - 1, 1))}`;
          for (let dayNum = 1; dayNum <= daysInMonth; dayNum++) {
            const dObj = new Date(y, m - 1, dayNum, 0, 0, 0, 0);
            dayChoices.push({ key: formatDateKey(dObj), title: `${SHORT_DAYS[getMondayIndex(dObj.getDay())]} ${dayNum}`, sub: formatShortDate(dObj) });
          }
        } else {
          const mondayDate = parseDateKey(state.activeWeekKey);
          document.getElementById('schedule-days-label').textContent = 'Choose Day in Active Week (Mon – Sun)';
          for (let idx = 0; idx < 7; idx++) {
            const dObj = addDays(mondayDate, idx);
            dayChoices.push({ key: formatDateKey(dObj), title: SHORT_DAYS[idx], sub: formatShortDate(dObj) });
          }
        }

        document.getElementById('schedule-day-buttons').innerHTML = dayChoices.map(dc => `<button type="button" data-pick-date="${dc.key}" class="p-2 rounded-xl border border-slate-200 dark:border-zinc-700 hover:border-orange-500 hover:bg-orange-500/10 text-left transition"><div class="text-xs font-bold">${dc.title}</div><div class="text-[10px] text-slate-500 dark:text-zinc-400">${dc.sub}</div></button>`).join('');
        openModal('schedule-modal');
      }

      function openEditModal(source, id, dateKey = '') {
        let item = null;
        if (source === 'bank') item = state.ideaBank.find(i => i.id === id);
        else if (getActiveChannel()) item = getDayEntry(getActiveChannel().id, dateKey).posts.find(p => p.id === id);
        if (!item) return;

        const tags = getAvailableChannelTags();
        const itemTag = sanitizeTag(item.channelTag);
        const editTagSelect = document.getElementById('edit-tag-select');
        editTagSelect.innerHTML = tags.map(t => `<option value="${escapeHtml(t)}">${escapeHtml(t)}</option>`).join('');
        editTagSelect.value = tags.includes(itemTag) ? itemTag : ALL_CHANNELS_TAG;

        document.getElementById('edit-item-id').value = id;
        document.getElementById('edit-item-source').value = source;
        document.getElementById('edit-item-date-key').value = dateKey;
        document.getElementById('edit-title-input').value = item.title;
        document.getElementById('edit-description-input').value = item.description || '';
        document.getElementById('edit-doc-url-input').value = item.docUrl || '';
        document.getElementById('edit-platform-select').value = item.platform;
        document.getElementById('edit-type-select').value = item.type;
        document.getElementById('edit-sponsor-checkbox').checked = Boolean(item.isSponsored);
        document.getElementById('edit-duration-input').value = item.duration || item.timeSlot || '';
        openModal('edit-modal');
      }

      function bindEvents() {
        window.addEventListener('resize', syncIdeaBankToMonthlyCalendarHeight);
        document.getElementById('theme-toggle-btn').addEventListener('click', toggleTheme);
        document.getElementById('mobile-bank-btn').addEventListener('click', openDrawer);
        document.getElementById('close-bank-btn').addEventListener('click', closeDrawer);
        document.getElementById('drawer-backdrop').addEventListener('click', closeDrawer);
        document.querySelectorAll('[data-close-modal]').forEach(btn => btn.addEventListener('click', () => closeModal(btn.dataset.closeModal)));

        document.getElementById('open-profile-btn').addEventListener('click', () => openProfileModal('login'));
        document.getElementById('options-open-profile-btn').addEventListener('click', () => {
          closeModal('options-modal');
          openProfileModal('login');
        });
        document.getElementById('tab-login-btn').addEventListener('click', () => setAuthMode('login'));
        document.getElementById('tab-register-btn').addEventListener('click', () => setAuthMode('register'));
        document.getElementById('profile-auth-form').addEventListener('submit', handleProfileAuthSubmit);
        document.getElementById('sign-out-profile-btn').addEventListener('click', signOutProfile);

        document.getElementById('open-options-btn').addEventListener('click', openOptionsModal);

        document.getElementById('options-jump-today-btn').addEventListener('click', () => {
          closeModal('options-modal');
          jumpToToday();
        });

        document.getElementById('options-force-sync-btn').addEventListener('click', () => {
          pullStateFromCloud(false, true);
        });

        document.getElementById('sync-now-btn').addEventListener('click', () => {
          pullStateFromCloud(false, true);
        });

        document.getElementById('open-push-btn').addEventListener('click', openPushModal);
        document.getElementById('request-pc-perm-btn').addEventListener('click', requestPcNotificationPermission);
        document.getElementById('send-test-push-btn').addEventListener('click', () => {
          const previewCfg = readPushFormValues();
          if (previewCfg.target === 'off') {
            showToast('Select PC, Cellphone, or Both first.', 'warning');
            return;
          }
          sendPushNotification(
            'CrunchCodeCalendar Test Alert',
            `Test push sent via "${previewCfg.target}" mode.`,
            previewCfg
          );
          showToast('Sent test push notification', 'success');
        });
        document.getElementById('push-settings-form').addEventListener('submit', e => {
          e.preventDefault();
          state.pushConfig = readPushFormValues();
          saveState();
          updatePushStatusLabel();
          closeModal('push-modal');
          showToast(`Push notifications set to: ${state.pushConfig.target}`, 'success');
        });

        document.getElementById('view-weekly-btn').addEventListener('click', () => { state.calendarViewMode = 'weekly'; saveState(); renderAll(); });
        document.getElementById('view-monthly-btn').addEventListener('click', () => {
          state.calendarViewMode = 'monthly';
          const weekMon = parseDateKey(state.activeWeekKey);
          state.activeMonthKey = `${weekMon.getFullYear()}-${String(weekMon.getMonth() + 1).padStart(2, '0')}`;
          saveState();
          renderAll();
        });

        document.getElementById('channel-tabs-bar').addEventListener('click', e => {
          if (e.target.closest('#add-channel-plus-btn')) return openAddChannelModal();
          const renameBtn = e.target.closest('[data-prompt-rename-channel]');
          if (renameBtn) return openRenameChannelModal(renameBtn.dataset.promptRenameChannel);
          const removeBtn = e.target.closest('[data-prompt-remove-channel]');
          if (removeBtn) return promptRemoveChannel(removeBtn.dataset.promptRemoveChannel);
          const tabBtn = e.target.closest('[data-select-channel]');
          if (tabBtn) switchChannel(tabBtn.dataset.selectChannel);
        });

        document.getElementById('calendar-view-container').addEventListener('click', e => {
          if (e.target.closest('[data-open-add-channel="true"]')) openAddChannelModal();
        });

        document.getElementById('rename-active-channel-btn').addEventListener('click', () => {
          if (getActiveChannel()) openRenameChannelModal(getActiveChannel().id);
        });

        document.getElementById('rename-channel-form').addEventListener('submit', e => {
          e.preventDefault();
          renameChannel(
            document.getElementById('rename-channel-id').value,
            document.getElementById('rename-channel-name-input').value,
            document.getElementById('rename-channel-platform-select').value
          );
          closeModal('rename-channel-modal');
        });

        document.getElementById('remove-active-channel-btn').addEventListener('click', () => {
          if (getActiveChannel()) promptRemoveChannel(getActiveChannel().id);
        });
        document.getElementById('confirm-remove-channel-btn').addEventListener('click', confirmRemoveChannel);

        document.getElementById('add-channel-form').addEventListener('submit', e => {
          e.preventDefault();
          const nameVal = document.getElementById('channel-name-input').value;
          const platformVal = document.getElementById('channel-platform-select').value;
          if (!nameVal.trim()) return;
          addChannel(nameVal, platformVal);
          closeModal('add-channel-modal');
        });

        document.getElementById('quick-add-idea-form').addEventListener('submit', e => {
          e.preventDefault();
          const titleInput = document.getElementById('idea-title-input');
          const descInput = document.getElementById('idea-description-input');
          const urlInput = document.getElementById('idea-doc-url-input');
          const title = titleInput.value.trim();
          if (!title) return;
          const description = descInput.value.trim();
          const rawUrl = urlInput.value.trim();
          const docUrl = normalizeDocUrl(rawUrl);
          if (rawUrl && !docUrl) {
            showToast('Enter a valid http:// or https:// link.', 'warning');
            return;
          }
          const platform = document.getElementById('idea-platform-select').value;
          const type = document.getElementById('idea-type-select').value;
          const channelTag = sanitizeTag(document.getElementById('idea-channel-tag-select').value);
          const isSponsored = document.getElementById('idea-sponsor-checkbox').checked || type === 'Brand Deal';
          const duration = document.getElementById('idea-duration-input').value.trim();

          state.ideaBank.unshift({ id: generateId('idea'), title, description, docUrl, platform, type, channelTag, isSponsored, duration });
          titleInput.value = '';
          descInput.value = '';
          urlInput.value = '';
          document.getElementById('idea-sponsor-checkbox').checked = false;
          document.getElementById('idea-duration-input').value = '';
          saveState();
          renderAll();
          showToast(`Idea saved with tag "${channelTag}"`, 'success');
        });

        document.getElementById('bank-search-input').addEventListener('input', () => renderIdeaBank());
        document.getElementById('bank-filter-tag').addEventListener('change', () => renderIdeaBank());
        document.getElementById('bank-filter-platform').addEventListener('change', () => renderIdeaBank());
        document.getElementById('bank-filter-type').addEventListener('change', () => renderIdeaBank());

        const ideaBankList = document.getElementById('idea-bank-list');

        ideaBankList.addEventListener('dblclick', e => {
          if (e.target.closest('button, select, a')) return;
          const card = e.target.closest('.idea-card');
          if (!card || !card.dataset.ideaId) return;
          openDocumentModal('bank', card.dataset.ideaId);
        });

        document.getElementById('detail-save-doc-btn').addEventListener('click', saveDocumentFromModal);

        document.getElementById('detail-modal-description-textarea').addEventListener('input', () => {
          document.getElementById('detail-saved-indicator').textContent = 'Unsaved edits';
        });

        document.getElementById('detail-modal-title-input').addEventListener('input', () => {
          document.getElementById('detail-saved-indicator').textContent = 'Unsaved edits';
        });

        document.getElementById('detail-modal-url-input').addEventListener('input', e => {
          document.getElementById('detail-saved-indicator').textContent = 'Unsaved edits';
          syncDetailOpenLinkButton(e.target.value);
        });

        document.getElementById('detail-edit-btn').addEventListener('click', () => {
          if (!inspectedDocTarget) return;
          const target = { ...inspectedDocTarget };
          closeModal('idea-detail-modal');
          openEditModal(target.source, target.id, target.dateKey || '');
        });

        document.getElementById('detail-schedule-btn').addEventListener('click', () => {
          if (!inspectedDocTarget || inspectedDocTarget.source !== 'bank') return;
          const id = inspectedDocTarget.id;
          closeModal('idea-detail-modal');
          openScheduleModal(id);
        });

        ideaBankList.addEventListener('change', e => {
          const sel = e.target.closest('[data-action="card-tag-change"]');
          if (!sel) return;
          const idea = state.ideaBank.find(i => i.id === sel.dataset.id);
          if (!idea) return;
          idea.channelTag = sanitizeTag(sel.value);
          saveState();
          renderAll();
          showToast(`Tagged "${idea.title}" as ${idea.channelTag}`, 'success');
        });

        ideaBankList.addEventListener('click', e => {
          const btn = e.target.closest('[data-action]');
          if (!btn) return;
          const action = btn.dataset.action;
          const id = btn.dataset.id;
          if (action === 'schedule-idea') openScheduleModal(id);
          if (action === 'edit-idea') openEditModal('bank', id);
          if (action === 'delete-idea') {
            state.ideaBank = state.ideaBank.filter(i => i.id !== id);
            saveState();
            renderAll();
            showToast('Removed idea from bank', 'info');
          }
        });

        document.getElementById('open-bulk-modal-btn').addEventListener('click', () => {
          populateTagDropdowns(document.getElementById('bank-filter-tag').value);
          openModal('bulk-modal');
        });

        document.getElementById('bulk-paste-form').addEventListener('submit', e => {
          e.preventDefault();
          const rawText = document.getElementById('bulk-textarea').value;
          const channelTag = sanitizeTag(document.getElementById('bulk-tag-select').value);
          const platform = document.getElementById('bulk-platform-select').value;
          const type = document.getElementById('bulk-type-select').value;
          const lines = rawText.split(/\r?\n/).map(l => l.replace(/^[-*•\d.)\s]+/, '').trim()).filter(Boolean);
          if (!lines.length) return;
          lines.reverse().forEach(line => state.ideaBank.unshift({ id: generateId('idea'), title: line, description: '', docUrl: '', platform, type, channelTag, isSponsored: type === 'Brand Deal', duration: '' }));
          document.getElementById('bulk-textarea').value = '';
          closeModal('bulk-modal');
          saveState();
          renderAll();
          showToast(`Imported ${lines.length} ideas tagged "${channelTag}"!`, 'success');
        });

        document.getElementById('schedule-day-buttons').addEventListener('click', e => {
          const btn = e.target.closest('[data-pick-date]');
          if (!btn || !schedulingIdeaId) return;
          scheduleIdeaToDate(schedulingIdeaId, document.getElementById('schedule-channel-select').value, btn.dataset.pickDate);
          schedulingIdeaId = null;
          closeModal('schedule-modal');
        });

        document.getElementById('edit-item-form').addEventListener('submit', e => {
          e.preventDefault();
          const id = document.getElementById('edit-item-id').value;
          const source = document.getElementById('edit-item-source').value;
          const dateKey = document.getElementById('edit-item-date-key').value;
          const rawUrl = document.getElementById('edit-doc-url-input').value.trim();
          const docUrl = normalizeDocUrl(rawUrl);
          if (rawUrl && !docUrl) {
            showToast('Enter a valid http:// or https:// link.', 'warning');
            return;
          }
          const updatedFields = {
            title: document.getElementById('edit-title-input').value.trim(),
            description: document.getElementById('edit-description-input').value.trim(),
            docUrl,
            platform: document.getElementById('edit-platform-select').value,
            type: document.getElementById('edit-type-select').value,
            channelTag: sanitizeTag(document.getElementById('edit-tag-select').value),
            isSponsored: document.getElementById('edit-sponsor-checkbox').checked,
            duration: document.getElementById('edit-duration-input').value.trim()
          };
          if (!updatedFields.title) return;
          if (source === 'bank') {
            const item = state.ideaBank.find(i => i.id === id);
            if (item) Object.assign(item, updatedFields);
          } else if (getActiveChannel()) {
            const post = getDayEntry(getActiveChannel().id, dateKey).posts.find(p => p.id === id);
            if (post) Object.assign(post, updatedFields);
          }
          closeModal('edit-modal');
          saveState();
          renderAll();
          showToast('Updated item details', 'success');
        });

        const calendarContainer = document.getElementById('calendar-view-container');

        calendarContainer.addEventListener('dblclick', e => {
          if (e.target.closest('button, input, form, a')) return;
          const card = e.target.closest('.scheduled-post-card');
          if (!card || !card.dataset.postId || !card.dataset.fromDate) return;
          openDocumentModal('week', card.dataset.postId, card.dataset.fromDate);
        });

        calendarContainer.addEventListener('change', e => {
          const target = e.target;
          const action = target.dataset.action;
          if (!action || !getActiveChannel()) return;
          const dayEntry = getDayEntry(getActiveChannel().id, target.dataset.date);
          if (action === 'toggle-post') {
            const post = dayEntry.posts.find(p => p.id === target.dataset.id);
            if (post) { post.completed = target.checked; saveState(); renderAll(); if (post.completed) showToast('Marked as Published!', 'success'); }
          } else if (action === 'toggle-task') {
            const task = dayEntry.tasks.find(t => t.id === target.dataset.id);
            if (task) { task.completed = target.checked; saveState(); renderAll(); }
          }
        });

        calendarContainer.addEventListener('click', e => {
          if (e.target.closest('[data-open-add-channel="true"]')) {
            openAddChannelModal();
            return;
          }
          const btn = e.target.closest('[data-action]');
          if (!btn || !getActiveChannel()) return;
          const action = btn.dataset.action;
          const dateKey = btn.dataset.date;
          const id = btn.dataset.id;
          const dayEntry = getDayEntry(getActiveChannel().id, dateKey);
          if (action === 'unschedule-post') unschedulePostToBank(dateKey, id);
          else if (action === 'edit-post') openEditModal('week', id, dateKey);
          else if (action === 'delete-post') { dayEntry.posts = dayEntry.posts.filter(p => p.id !== id); saveState(); renderAll(); showToast('Deleted scheduled post', 'info'); }
          else if (action === 'delete-task') {
            dayEntry.tasks = dayEntry.tasks.filter(t => t.id !== id);
            saveState();
            renderAll();
            showToast('Removed prep task', 'info');
          }
        });

        calendarContainer.addEventListener('submit', e => {
          const form = e.target.closest('[data-action="add-task-form"]');
          if (!form || !getActiveChannel()) return;
          e.preventDefault();
          const input = form.querySelector('input');
          const text = input.value.trim();
          if (!text) return;
          getDayEntry(getActiveChannel().id, form.dataset.date).tasks.push({ id: generateId('task'), text, completed: false });
          input.value = '';
          saveState();
          renderAll();
        });

        document.getElementById('prev-period-btn').addEventListener('click', () => {
          if (state.calendarViewMode === 'monthly') {
            const prevM = addMonths(parseDateKey(`${state.activeMonthKey}-01`), -1);
            state.activeMonthKey = `${prevM.getFullYear()}-${String(prevM.getMonth() + 1).padStart(2, '0')}`;
          } else {
            state.activeWeekKey = formatDateKey(addDays(parseDateKey(state.activeWeekKey), -7));
          }
          saveState();
          renderAll();
        });

        document.getElementById('next-period-btn').addEventListener('click', () => {
          if (state.calendarViewMode === 'monthly') {
            const nextM = addMonths(parseDateKey(`${state.activeMonthKey}-01`), 1);
            state.activeMonthKey = `${nextM.getFullYear()}-${String(nextM.getMonth() + 1).padStart(2, '0')}`;
          } else {
            state.activeWeekKey = formatDateKey(addDays(parseDateKey(state.activeWeekKey), 7));
          }
          saveState();
          renderAll();
        });

        document.getElementById('current-period-btn').addEventListener('click', jumpToToday);
        document.getElementById('rollover-btn').addEventListener('click', performSundayRollover);

        document.getElementById('export-json-btn').addEventListener('click', () => {
          const dataStr = JSON.stringify(state, null, 2);
          const blob = new Blob([dataStr], { type: 'application/json' });
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = `crunchcode-calendar-${formatDateKey(new Date())}.json`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          URL.revokeObjectURL(url);
          showToast('Backup JSON exported!', 'success');
        });

        document.getElementById('import-json-input').addEventListener('change', e => {
          const file = e.target.files[0];
          if (!file) return;
          const reader = new FileReader();
          reader.onload = evt => {
            try {
              const imported = JSON.parse(evt.target.result);
              if (!imported || !Array.isArray(imported.channels)) {
                throw new Error('Invalid backup format');
              }
              state = normalizeState(imported);
              saveState();
              renderAll();
              closeModal('options-modal');
              showToast('Backup restored successfully!', 'success');
            } catch (err) {
              showToast('Invalid JSON backup file.', 'error');
            }
          };
          reader.readAsText(file);
          e.target.value = '';
        });

        document.getElementById('clear-fresh-btn').addEventListener('click', () => {
          state = createBlankState();
          saveState();
          renderAll();
          closeModal('options-modal');
          showToast('Cleared all data to blank slate (0 channels)', 'info');
        });

        document.addEventListener('visibilitychange', () => {
          if (!document.hidden && authSession) pullStateFromCloud(false, false);
        });
        window.setInterval(() => {
          if (!document.hidden && authSession) pullStateFromCloud(false, false);
        }, SYNC_POLL_MS);
      }

      initTheme();
      bindEvents();
      populateTagDropdowns('ALL');
      renderAll();
      if (authSession && authSession.idToken) {
        pullStateFromCloud(true, false);
      }
    })();
  </script>

  <!-- PWA Service Worker Registration -->
  <script>
    if ('serviceWorker' in navigator) {
      window.addEventListener('load', () => {
        navigator.serviceWorker.register('./sw.js').catch((err) => {
          console.error('Service worker registration failed:', err);
        });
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

    def do_GET(self) -> None:
        """Serve manifest.json, sw.js, icon PNGs, or the single-page planner HTML."""
        clean_path = self.path.split("?", 1)[0].lstrip("/")
        asset_map: dict[str, tuple[str, Path]] = {
            "manifest.json": (
                "application/manifest+json; charset=utf-8",
                self.asset_dir / "manifest.json",
            ),
            "sw.js": (
                "application/javascript; charset=utf-8",
                self.asset_dir / "sw.js",
            ),
            "icon-192.png": (
                "image/png",
                self.asset_dir / "icon-192.png",
            ),
            "icon-512.png": (
                "image/png",
                self.asset_dir / "icon-512.png",
            ),
        }
        if clean_path in asset_map:
            mime_type, asset_path = asset_map[clean_path]
            if asset_path.exists():
                payload = asset_path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", mime_type)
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
        """Keep console output clean by suppressing access logs."""
        return


class ReusableTCPServer(socketserver.TCPServer):
    """TCP server with SO_REUSEADDR enabled for fast restarts."""

    allow_reuse_address = True


def save_html_copy(html_payload: str, script_path: Path) -> None:
    """Write standalone index.html and CrunchCodeCalendar.html copies next to the script."""
    resolved_dir = script_path.resolve().parent
    for filename in ("index.html", "CrunchCodeCalendar.html"):
        target = resolved_dir / filename
        try:
            target.write_text(html_payload, encoding="utf-8")
        except OSError as exc:
            print(f"Warning: could not write {target}: {exc}")


def main() -> None:
    """Generate PWA assets and HTML, then start the local preview server."""
    script_dir = Path(__file__).resolve().parent
    write_cc_icon_png(script_dir / "icon-192.png", 192)
    write_cc_icon_png(script_dir / "icon-512.png", 512)
    write_web_manifest(script_dir / "manifest.json")
    write_service_worker(script_dir / "sw.js")

    html_payload = render_html()
    save_html_copy(html_payload, Path(__file__))

    PlannerRequestHandler.html_payload = html_payload
    PlannerRequestHandler.asset_dir = script_dir

    local_url = f"http://{LOCAL_HOST}:{PORT}"
    try:
        server = ReusableTCPServer((BIND_HOST, PORT), PlannerRequestHandler)
    except OSError as exc:
        print(f"Could not bind to port {PORT}: {exc}")
        return

    print(f"CrunchCodeCalendar running locally at {local_url} (bound on {BIND_HOST}:{PORT})")
    print(f"Generated index.html, CrunchCodeCalendar.html, manifest.json, sw.js, icon-192.png, and icon-512.png in {script_dir}")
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