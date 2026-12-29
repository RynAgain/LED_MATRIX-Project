# LED Matrix Project

A self-managing Raspberry Pi display system for a 64x64 RGB LED matrix. Cycles through 57 display features plus a seasonal holiday slot -- games, visualizations, info displays, and video playback. Auto-updates from GitHub, connects to WiFi, and runs unattended from boot. Control is via a USB gamepad and an on-matrix menu.

---

## Features

Screenshots are real 64x64 frames from each mode, rendered headless on the simulator and shown at 3x.

### Games
| | Feature | Description |
|---|---------|-------------|
| <img src="docs/screenshots/tic_tac_toe.png" width="96"> | Tic Tac Toe | AI vs AI on a 3x3 grid |
| <img src="docs/screenshots/snake.png" width="96"> | Snake | Third-person 3D chase camera, AI demo or gamepad; tap left/right to turn, release to rearm |
| <img src="docs/screenshots/pong.png" width="96"> | Pong | AI vs AI with increasing difficulty |
| <img src="docs/screenshots/super_breakout.png" width="96"> | Super Breakout | Breakout across four faces of a rotating cube; the ball wraps between faces. AI demo or gamepad |
| <img src="docs/screenshots/pinball.png" width="96"> | Pinball | Scrolling 64x192 table: bumpers, slings, drop targets, lock and 3-ball multiball, kickback, tilt; self-playing autopilot or flippers on the gamepad |
| <img src="docs/screenshots/billiards.png" width="96"> | Billiards | 8-ball between two AI players: full rack, fouls and ball in hand, shot planning, match score |
| <img src="docs/screenshots/galaga.png" width="96"> | Galaga | Classic arcade-style space shooter |
| <img src="docs/screenshots/space_invaders.png" width="96"> | Space Invaders | Retro alien invasion game |
| <img src="docs/screenshots/missile_command.png" width="96"> | Missile Command | Defend six cities from falling ICBMs and splitting MIRV warheads (playable) |
| <img src="docs/screenshots/tanks.png" width="96"> | Tanks | Artillery duel: destructible hills, wind, AI gunners (playable) |
| <img src="docs/screenshots/tetris.png" width="96"> | Tetris | AI-driven falling blocks with line clears |
| <img src="docs/screenshots/starfox.png" width="96"> | Star Fox | Self-playing Corneria mission: wingmate fly-in, formations, rings, boss fight, victory flyout; also controller-playable |
| <img src="docs/screenshots/zelda_woods.png" width="96"> | Zelda Woods | Self-playing forest adventure with village errands, puzzles, sword combat and guardians; progress saves between slots |
| <img src="docs/screenshots/barricade.png" width="96"> | Barricade | Quoridor-style race across a 9x9 board: move a pawn or place a wall each turn (AI demo or playable) |
| <img src="docs/screenshots/death_ball.png" width="96"> | Death Ball | Two wizards, one ball, floor goals under grates, wrap-around tunnel (playable) |
| <img src="docs/screenshots/portal_arena.png" width="96"> | Portal Arena | Two-player duel where each player has a gun and a pair of portals (playable) |
| <img src="docs/screenshots/package_boy.png" width="96"> | Package Boy | A week of deliveries, Paperboy style: land packages on lit porches (playable) |
| <img src="docs/screenshots/icy_tower.png" width="96"> | Icy Tower | AI climber builds speed for higher jumps and chains multi-floor combos |
| <img src="docs/screenshots/dungeon.png" width="96"> | Dungeon | Self-playing isometric dungeon crawl with a torch-carrying knight on generated floors |

**Zelda Woods (work in progress)** is a self-playing forest adventure under **Demos > GAME DEMOS > ZELDA WOODS** and **Lock Demo > ZELDA WOODS**. The current slice contains 5m57s of normal-speed adventuring: village errands, Lost Woods, Brook Crossing, a Sawmill log puzzle, Watchwood light routing, a stone/sluice shrine, guardian and treant encounters, and a return-home resolution. It is not yet the planned 20-minute first chapter. Progress saves between normal carousel slots and restarts; Lock Demo continues through the slice and repeats after its ending. The new entry joins the carousel through the existing registry sync; no local display settings need replacing.

### Visual Effects
| | Feature | Description |
|---|---------|-------------|
| <img src="docs/screenshots/fire.png" width="96"> | Fire | Realistic fire simulation |
| <img src="docs/screenshots/plasma.png" width="96"> | Plasma | Color plasma waves |
| <img src="docs/screenshots/matrix_rain.png" width="96"> | Matrix Rain | Falling green characters |
| <img src="docs/screenshots/starfield.png" width="96"> | Starfield | 3D starfield flythrough |
| <img src="docs/screenshots/game_of_life.png" width="96"> | Game of Life | Conway's cellular automata |
| <img src="docs/screenshots/rainbow_waves.png" width="96"> | Rainbow Waves | Flowing rainbow patterns |
| <img src="docs/screenshots/lava_lamp.png" width="96"> | Lava Lamp | Fluid lava lamp simulation |
| <img src="docs/screenshots/living_world.png" width="96"> | Living World | Procedural village sim with day/night, weather, villagers |
| <img src="docs/screenshots/wireframe.png" width="96"> | Wireframe | Rotating 3D wireframe objects |
| <img src="docs/screenshots/maze_3d.png" width="96"> | Maze 3D | First-person 3D maze |
| <img src="docs/screenshots/terrain_ball.png" width="96"> | Terrain Ball | Ball rolling on procedural terrain |
| <img src="docs/screenshots/fractal.png" width="96"> | Fractal | Mandelbrot dive and other fractal scenes joined by crossfades |
| <img src="docs/screenshots/fish_tank.png" width="96"> | Fish Tank | Reef aquarium that follows the time of day: feeding, a passing shark or turtle, jellyfish glowing at night |
| <img src="docs/screenshots/dvd_logo.png" width="96"> | DVD Logo | The bouncing screensaver logo; changes colour on every bounce |
| <img src="docs/screenshots/rubiks_cube.png" width="96"> | Rubik's Cube | A cube scrambled, then really solved layer by layer, with the move ticker |
| <img src="docs/screenshots/ring_world.png" width="96"> | Ring World | A flight to Niven's Ringworld: the ring from outside, then the arch from its surface |
| <img src="docs/screenshots/austin_drive.png" width="96"> | Austin Drive | A self-driving car tours downtown Austin on real OpenStreetMap roads, with traffic lights, crosswalks, NPC traffic and pedestrians |

### Holidays
One carousel slot plays a random scene from the holiday in progress, or the next one coming up. Set `"holiday_override": "christmas"` in `config/config.json` to preview a holiday out of season.

| | Holiday | Scenes |
|---|---------|--------|
| <img src="docs/screenshots/cupid.png" width="96"> | Valentine's Day (Feb 1-14) | Cupid shoots an arrow through a beating heart that fills red, with a candy-heart message |
| <img src="docs/screenshots/pot_of_gold.png" width="96"> | St. Patrick's Day (Mar 1-17) | A rainbow paints itself into a pot of gold; coins slide down and a leprechaun tips his hat |
| <img src="docs/screenshots/egg_hunt.png" width="96"> | Easter (two weeks up to Easter Sunday) | The Easter Bunny hides painted eggs in a meadow; one hatches a chick wearing its shell |
| <img src="docs/screenshots/flag_wave.png" width="96"> | Fourth of July (Jun 28-Jul 5) | A waving Stars and Stripes in front of red, white and blue fireworks over a sparkler crowd |
| <img src="docs/screenshots/pumpkin.png" width="96"> <img src="docs/screenshots/skeleton.png" width="96"> <img src="docs/screenshots/big_eye.png" width="96"> | Halloween (Oct) | Carved jack-o'-lantern, dancing skeleton, giant staring eye |
| <img src="docs/screenshots/turkey.png" width="96"> | Thanksgiving (Nov 1 to Thanksgiving Day) | A turkey struts through an autumn field, fans its tail and gobbles |
| <img src="docs/screenshots/santa_sleigh.png" width="96"> <img src="docs/screenshots/snowman.png" width="96"> | Christmas (Dec 1-26) | Santa's sleigh over a snowy town dropping presents down chimneys; a snowman that builds itself |
| <img src="docs/screenshots/fireworks.png" width="96"> <img src="docs/screenshots/ball_drop.png" width="96"> | New Year (Dec 27-Jan 2) | Fireworks over a skyline with a HAPPY NEW YEAR finale; Times Square ball drop countdown |

### Info Displays
| | Feature | Description |
|---|---------|-------------|
| <img src="docs/screenshots/time_display.png" width="96"> | Time Display | Digital + analog clock with rainbow colors |
| <img src="docs/screenshots/month_calendar.png" width="96"> | Month Calendar | Date header, a themed animation for each month, and a dot-grid calendar |
| <img src="docs/screenshots/bitcoin_price.png" width="96"> | Bitcoin Price | Live BTC/USD from CoinDesk API |
| <img src="docs/screenshots/weather.png" width="96"> | Weather | Current conditions and forecast |
| <img src="docs/screenshots/stock_ticker.png" width="96"> | Stock Ticker | Scrolling stock prices |
| <img src="docs/screenshots/sp500_heatmap.png" width="96"> | S&P 500 Heatmap | One tile per S&P 500 company, green up and red down for the day (live quotes) |
| <img src="docs/screenshots/flight_radar.png" width="96"> | Flight Radar | Radar scope of real aircraft overhead on a street-map underlay |
| <img src="docs/screenshots/rain_radar.png" width="96"> | Rain Radar | Animated precipitation radar over the local street map |
| <img src="docs/screenshots/moon_tracker.png" width="96"> | Moon Tracker | Animated orrery: the Sun, planets and Moon at their relative speeds |
| <img src="docs/screenshots/binary_clock.png" width="96"> | Binary Clock | Time in binary representation |
| <img src="docs/screenshots/base6_clock.png" width="96"> | Base 6 Clock | Senary time display (Project Hail Mary inspired) |
| <img src="docs/screenshots/hail_mary_clock.png" width="96"> | Hail Mary Clock | Book-accurate Eridian symbols, 40-hour day, astrophage glow |
| <img src="docs/screenshots/countdown.png" width="96"> | Countdown | Timer with custom target date |
| <img src="docs/screenshots/text_scroller.png" width="96"> | Text Scroller | Scrolling custom messages |
| <img src="docs/screenshots/qr_code.png" width="96"> | QR Code | Display QR codes for URLs |
| <img src="docs/screenshots/github_stats.png" width="96"> | GitHub Stats | Repository statistics display |
| | Album Art | Album cover slideshow from the iTunes Search API, cached for offline use |
| <img src="docs/screenshots/slideshow.png" width="96"> | Slideshow | Cycle through custom images from `config/images/` (shown with a sample image) |
| <img src="docs/screenshots/logo_wholefoods.png" width="96"> | Logo Display | Custom logo rendering |
| <img src="docs/screenshots/system_stats.png" width="96"> | System Stats | Live CPU, RAM, temperature bars with hostname/IP |

### Video
| | Feature | Description |
|---|---------|-------------|
| <img src="docs/screenshots/video_player.png" width="96"> | Video Player | Pre-cached video playlist playback at 15 FPS (direct MP4 URLs; shown with a sample clip) |

### System
| Feature | Description |
|---------|-------------|
| Boot Screen | Animated startup sequence (ring burst + loading bar) |
| System Stats | CPU/RAM/temp bar graphs + hostname/IP on the matrix |
| Gamepad Control | On-matrix menu, playable games, and settings via a USB gamepad |
| Auto-Updater | Updates every 30 min, undoes updates that do not work, repairs a broken display |
| Night Mode | Scheduled brightness + feature restrictions |

---

## Controls

The matrix is controlled with a generic USB gamepad (GameCube-style). There is
**no web UI** -- the former Flask control panel has been removed entirely.

| Input | Action |
|-------|--------|
| **Start** | Open the on-matrix menu (from the idle demo carousel); pause a game |
| **D-pad / analog stick** | Navigate menus; move in games |
| **A** | Select / confirm (and primary game action) |
| **B** | Back / cancel (and secondary game action) |
| **Start + Select** (or hold **Start** ~1.5s) | Quit the current game/menu back to the idle demo |
| **Left / Right** (in a list) | Jump a page |

### Behavior by mode

The app runs as a small state machine with three top-level modes:

- **IDLE** -- the default demo carousel cycles through the enabled features
  exactly as before. Pressing **Start** breaks out of the demo and opens the
  menu.
- **MENU** -- the on-matrix menu: a grid of six icons (Games, Demos, Lock
  Demo, Carousel, Settings, About). **D-pad** moves the highlight, **A**
  selects, **B** backs out one level (and resumes the demo at the root);
  **Start** also resumes. Demos are grouped into Clocks, Data, Media, Scenes,
  Game Demos and Seasonal, plus All A-Z. Settings holds General (live
  brightness + demo duration), Controls and Update; About shows the version.
- **IN_GAME** -- a playable game runs interactively with the controller
  forwarded to it, after a short card listing its controls (A, B or Start
  skips it). **Start** pauses with Resume / Restart / Quit. On game-over, or
  the quit gesture (**Start + Select**, or hold **Start**), control returns
  to the menu.

Closing the simulator window (or a controller window-close event) cleanly shuts
the whole application down.

### Calibrating the gamepad

Because unbranded pads expose different raw button/axis indices, run the
calibration utility once (with the pad plugged in) to write
`config/controller.json`:

```bash
python -m src.input.controller calibrate
```

`config/controller.json` is the saved button/axis mapping produced by
calibration: it records which physical gamepad button or analog-axis index maps
to each logical action (A, B, Start, Select, the four D-pad directions). If the
file is missing, the input layer falls back to a **sensible default mapping**
for common no-brand USB pads, so the system still boots and is usable without
calibration -- calibration just guarantees the buttons line up with *your*
specific pad.

### Simulator (keyboard fallback)

On a dev machine with no gamepad, the simulator window accepts a keyboard
fallback so you can test the full menu/game flow without any hardware:
arrow keys / WASD move, `Z` = A, `X` = B, `Enter` = Start, `Tab` = Select.
The same Start + Select quit gesture works from the keyboard.

---

## Quick Start (Raspberry Pi)

### 1. Clone and install

```bash
cd /home/pi
git clone https://github.com/RynAgain/LED_MATRIX-Project.git
cd LED_MATRIX-Project
sudo bash scripts/install.sh
```

The installer sets up:
- System packages (Python 3, pip, git, NetworkManager, ffmpeg)
- Python virtual environment + dependencies
- systemd services for the display and auto-updater
- Logs directory

### 2. Configure hardware

```bash
sudo bash scripts/configure_matrix.sh
```

Interactive wizard for your specific LED panel. Configures:
- Panel dimensions (16x32, 32x32, 64x64, etc.)
- GPIO wiring (`regular`, `adafruit-hat`, `adafruit-hat-pwm`, etc.)
- Chaining, parallel chains, multiplexing
- GPIO slowdown (Pi model dependent)
- Brightness, PWM, scan mode

Settings are saved to `config/config.json` under `matrix_hardware`.

### 3. Configure WiFi

`config/wifi.json` holds your network details. It stays on the device: git ignores it and
updates leave it alone. The installer creates it from `config/wifi.json.example`; edit it:

```json
{
  "networks": [
    {"ssid": "YourWiFiName", "password": "your_password", "priority": 1, "hidden": false}
  ],
  "connection_timeout": 30,
  "retry_attempts": 3,
  "retry_delay": 10
}
```

### 4. Reboot

```bash
sudo reboot
```

On boot, the system will:
1. Show an animated boot screen on the matrix (~4 seconds)
2. Connect to WiFi
3. Pre-cache videos (if video_player is enabled)
4. Begin cycling through enabled features (press **Start** on the gamepad to open the menu)
5. Check for GitHub updates every 30 minutes

---

## Boot Sequence

```
Power on
  --> Linux boot (~15-20s)
  --> systemd starts led-matrix.service (2s delay)
  --> Boot screen animation (ring burst + "LED MATRIX" + loading bar)
  --> WiFi connectivity check
  --> Video pre-caching (with loading ring, if enabled)
  --> Feature display loop begins
```

Videos are downloaded once to `downloaded_videos/` and cached permanently. Subsequent boots play instantly from disk. No internet required for cached content.

---

## Architecture

```
LED_MATRIX-Project/
  config/                  # All configuration files
    config.json            # Feature sequence, hardware settings, display options
    controller.json        # USB gamepad button/axis mapping (from calibration)
    wifi.json              # WiFi network credentials
    video_urls.csv         # Video playlist (direct MP4 URLs)
    schedule.json          # Night mode / scheduling
    stocks.json            # Stock ticker symbols
    messages.json          # Text scroller messages
    countdown.json         # Countdown target
    weather.json           # Weather API settings
    qr.json                # QR code content
    wireframe.json         # 3D wireframe settings
    github_stats.json      # GitHub stats configuration
    images/                # Custom images for slideshow
  scripts/                 # Operational scripts
    install.sh             # One-time Raspberry Pi setup
    updater.py             # Updates and repairs the display (see How Auto-Update Works)
    update.sh              # Update now, by hand
    configure_matrix.sh    # Interactive hardware configuration wizard
    troubleshoot.sh        # System diagnostic tool
  services/                # systemd unit files
    led-matrix.service     # Main display service (runs as root for GPIO)
    led-matrix-updater.*   # Auto-update service + timer
  src/                     # Application code
    main.py                # Entry point: boot screen, config, state machine
    config_validator.py    # JSON schema validation
    app_state.py           # Top-level state machine (IDLE/MENU/IN_GAME)
    input/                 # USB gamepad controller + keyboard fallback
    menu/                  # On-matrix menu + settings screen
    display/               # 36 display feature modules
      boot_screen.py       # Boot animation + loading ring + pixel font
      _shared.py           # Shared stop signaling for features
      living_world/        # Procedural village simulation (multi-file)
    simulator/             # Pygame LED matrix emulator (dev only)
    wifi/                  # WiFi connection manager (nmcli)
    updater/               # Starts the updater service and reads its progress
  downloaded_videos/       # Video cache (persists across reboots)
  rgbmatrix/               # RGB LED matrix Cython bindings (optimized SetImage pipeline)
  tests/                   # Test suite (runs without Pi hardware)
  logs/                    # Runtime logs (display.log, updater.log)
```

### Application modes

`src/main.py` boots the matrix, shows the boot screen, loads config, then hands
off to the top-level state machine in [`src/app_state.py`](src/app_state.py),
which drives three modes:

```
IDLE  --(press Start)-->  MENU  --(select a game)-->  IN_GAME
  ^                         |                            |
  +------(Resume / B)-------+<-----(game over / quit)----+
```

- **IDLE** runs the demo carousel (the classic feature-cycling loop).
- **MENU** is the data-driven on-matrix menu in [`src/menu/`](src/menu/menu_system.py)
  (icon grid, Games and Demos submenus, inline Settings).
- **IN_GAME** runs a playable game with the controller forwarded to it.

Input comes from a USB gamepad via [`src/input/`](src/input/controller.py)
(with a simulator keyboard fallback). There is **no web server** -- control is
entirely on-device through the gamepad and the on-matrix menu.

---

## Hardware

### Requirements
- Raspberry Pi (3, 4, or 5 recommended)
- 64x64 RGB LED Matrix panel (HUB75 interface)
- GPIO HAT/Bonnet (Adafruit HAT recommended; generic HATs work with `regular` mapping)
- 5V power supply (6A+ for 64x64 panel + Pi)

### Hardware Mapping

| HAT Type | `hardware_mapping` value |
|----------|-------------------------|
| Generic HUB75 / Sengreat | `regular` |
| Adafruit RGB Matrix HAT | `adafruit-hat` |
| Adafruit HAT with HW PWM | `adafruit-hat-pwm` |
| Raspberry Pi Compute Module | `compute-module` |

### Cython Driver Improvements

The vendored [`rgbmatrix/`](rgbmatrix/) Cython bindings include a custom-optimized [`SetImage()`](rgbmatrix/core.pyx:12) pipeline in [`core.pyx`](rgbmatrix/core.pyx) with three rendering tiers:

1. **Fast path** -- Direct Pillow `unsafe_ptrs` access via [`SetPixelsPillow()`](rgbmatrix/core.pyx:61). Zero-copy pointer access to the image's raw 32-bit RGBA pixel buffer. Decorated with `@boundscheck(False)` and `@wraparound(False)` to eliminate all array bounds checks at the C level. The entire pixel-setting loop runs inside a `with nogil:` block, fully releasing the Python GIL so background threads (command watcher, YouTube downloads) continue unblocked. Pixel data is unpacked directly from `uint32_t **image_ptr` -- no intermediate copies, no Python object creation per pixel.

2. **Medium path** -- `image.tobytes()` with a `nogil` typed C loop. The raw bytes pointer (`const unsigned char*`) is cast and iterated in pure C, again with the GIL released. This path is used when the Pillow version does not expose `unsafe_ptrs` (pre-10.x).

3. **Slow fallback** -- Pure Python per-pixel access with explicit bounds checking. Used only when neither of the above paths are available. Guarantees correctness but at the cost of Python overhead per pixel.

The [`graphics.pyx`](rgbmatrix/graphics.pyx) module provides:
- [`DrawText()`](rgbmatrix/graphics.pyx:61) with optional background color fill and kerning offset
- [`VerticalDrawText()`](rgbmatrix/graphics.pyx:86) for column-oriented text rendering
- [`DrawCircle()`](rgbmatrix/graphics.pyx:106) and [`DrawLine()`](rgbmatrix/graphics.pyx:109) primitives

These changes together yield significantly higher frame rates compared to the upstream Python bindings, especially on Pi 3/4 where the GIL release allows the display refresh thread and application logic to overlap.

### GPIO Slowdown by Pi Model

| Pi Model | Recommended `gpio_slowdown` |
|----------|-----------------------------|
| Pi Zero / Pi 1 | 0-1 |
| Pi 2 | 1-2 |
| Pi 3 | 2-3 |
| Pi 4 | 3-4 |
| Pi 5 | 4-5 |

---

## Managing the System

### Service Commands

```bash
# Display service
sudo systemctl status led-matrix.service
sudo systemctl restart led-matrix.service

# Force an update check
sudo systemctl start led-matrix-updater.service
```

### Viewing Logs

```bash
# Live display logs
journalctl -u led-matrix.service -f

# Log files
tail -f logs/display.log
tail -f logs/updater.log
```

### Troubleshooting

```bash
# Full system diagnostic
sudo bash scripts/troubleshoot.sh

# Hardware configuration
sudo bash scripts/configure_matrix.sh
```

### Video Playlist Management

Videos listed in `config/video_urls.csv` are downloaded at boot via direct HTTP and cached in `downloaded_videos/`. Format:

```csv
url,title,duration
https://archive.org/download/example/video.mp4,Video Title,1
```

- `url`: any direct HTTP/HTTPS link to a video file (archive.org, S3, GitHub Releases, self-hosted, etc.)
- `duration`: playback time in minutes (`x` = full video)
- Videos are downloaded once and cached permanently
- No internet needed after initial download

> **Note:** YouTube URL support was removed. YouTube's increasingly aggressive anti-bot measures
> (PO tokens, cookie expiration, rate limiting) made yt-dlp-based downloads unreliable on headless
> devices like the Pi. Direct MP4 URLs from stable hosts like archive.org are far more reliable
> and require no authentication or special tooling.

---

## Development (Windows/macOS)

The project includes a pygame-based LED matrix simulator:

```bash
pip install -r requirements.txt
python src/main.py
```

A window opens showing a virtual 64x64 LED matrix with per-pixel rendering.

### Testing

```bash
pytest
```

Tests cover the simulator API, config validation, display modules, the input/controller layer, the menu and app state machine, the playable games, integration, and the living world simulation.

---

## How Auto-Update Works

One service, `led-matrix-updater`, does all updating. A timer starts it every 30 minutes (and 2 minutes after boot), the display starts it after each demo cycle, and so does **Settings > Update**.

Each run:

1. Checks that the display is running and drawing. If not, it repairs it, with or without internet.
2. Looks for a newer version on the branch named by `github_branch` in `config/config.json` (or `main` if that branch is gone).
3. Installs new Python packages into a copy of `venv`, so a failed install changes nothing.
4. Switches version and watches the display for a minute. If it does not keep drawing, the previous version, packages and settings are put back, and that version is skipped until a newer one is pushed.

Updates wait while a game or the menu is open, unless you choose Update yourself. Your settings in `config/` are kept, including Wi-Fi and controller calibration.

The updater runs from `/usr/local/lib/led-matrix`, outside this folder. Its replacement is installed only after the version that ships it has passed the check.

To switch an existing Pi to this updater, run this once from the project folder:

```bash
sudo python3 scripts/updater.py install "$PWD"
```

To stop the display without the updater starting it again, use `sudo systemctl stop led-matrix`.

### If the matrix is dark

Put the SD card in a computer and open `led-matrix-status.txt` on the boot partition. It has the last result, version and error. On the Pi, see `logs/updater.log`.

---

## License

See repository for license information.
