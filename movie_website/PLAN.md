# Project: Portable Self-Hosted Movie Library (`PLAN.md`)

## 1. Architecture & Constraints (Strict Rules for AI Agent)
- **Zero Build Tools:** No React, Vite, Webpack, npm bundlers, or external CSS frameworks. Use pure Vanilla HTML5, CSS3, and ES6+ JavaScript.
- **Relative Paths Only:** Never use leading slashes (`/media/...`) or `localhost` URLs in code. Always use `./media/...` so the folder works identically on Windows, macOS, and Linux.
- **Single Source of Truth:** All movie metadata lives in `./data/movies.json`.
- **Browser Video Compatibility:** Assume test videos are `.mp4` (H.264 video + AAC audio).
- **HTTP Server Required:** Always test using a local HTTP server (`python3 -m http.server 8000` or VS Code Live Server), never `file://`, so `fetch('./data/movies.json')` is not blocked by CORS.

## 2. Directory Structure
```text
movie_site/
├── PLAN.md                 # This specification file
├── index.html              # Home grid + video player modal (Phase 1 & 2)
├── admin.html              # Upload & metadata editor UI (Phase 2)
├── css/
│   └── styles.css          # All layout, responsive grid, and modal styles
├── js/
│   ├── app.js              # Home page rendering, playback, search/filters, resume state
│   └── admin.js            # Admin form submission & metadata editing (Phase 2)
├── data/
│   └── movies.json         # Movie database array
├── media/                  # Ignored in Git; holds large binary files
│   ├── thumbnails/         # Poster images (.jpg, .png, .webp)
│   └── videos/             # Movie files (.mp4)
└── server.py               # Lightweight Python backend for Phase 2 uploads/saves (Phase 2)
```

## 3. Data Schema (`./data/movies.json`)
Every entry in `movies.json` MUST strictly follow this JSON schema:
```json
[
  {
    "id": "mov_001",
    "title": "Sample Movie Title",
    "description": "Short plot summary of the movie.",
    "studio": "Studio Name",
    "category": "Sci-Fi",
    "cast": ["Actor One", "Actor Two", "Actor Three"],
    "thumbnail": "./media/thumbnails/sample.jpg",
    "video": "./media/videos/sample.mp4",
    "addedAt": "2026-11-26"
  }
]
```

---

## Phase 1: Minimal Viable Static Library (Current Target)
**Goal:** A zero-backend static website that reads `movies.json`, displays all movies on one home page, shows metadata details, and plays the selected video.

### Phase 1 Deliverables
1. **`./data/movies.json`**: Create with 2 dummy movie entries pointing to placeholder files in `./media/thumbnails/` and `./media/videos/`.
2. **`./index.html`**:
   - Simple header with site title.
   - Main container `<div id="movie-grid"></div>` for movie cards.
   - Hidden modal/overlay `<div id="player-modal">` containing:
     - HTML5 `<video id="video-player" controls preload="metadata"></video>`
     - Metadata display area: Title, Studio, Category badge, Cast list, and Full Description.
     - Close button (`#close-modal`) that pauses video and clears `video.src`.
3. **`./css/styles.css`**:
   - Dark background (`#121212`), light text (`#f5f5f5`), basic CSS Grid (`repeat(auto-fill, minmax(220px, 1fr))`) for cards.
   - Responsive modal overlay centered on screen. Keep CSS under 120 lines.
4. **`./js/app.js`**:
   - On `DOMContentLoaded`, `fetch('./data/movies.json')`.
   - Render each movie as a card showing: Thumbnail (`<img>`), Title, Studio, Category, and Cast preview.
   - Clicking a card opens `#player-modal`, populates all metadata fields, sets `#video-player` `src` to `movie.video`, and calls `.play()`.

### Phase 1 Acceptance Criteria
- [ ] Running `python3 -m http.server 8000` serves `index.html` with zero console errors.
- [ ] Adding a new object to `movies.json` and refreshing automatically displays the new movie.
- [ ] Clicking a card opens the video, displays studio/category/cast/description, and allows seeking/scrubbing.

### Phase 1 Regression Tests
- Run `python -m unittest discover -s tests -v` for HTML, data, CSS, and local HTTP checks.
- Run `node --test tests/test_app_runtime.js` for app loading, rendering, playback interactions, text handling, and fetch-error checks.
- The test suite uses Python's standard library and Node's built-in test runner; it adds no website build tools or package dependencies.

---

## Phase 2: Admin Upload, Search/Filters, & Polished Player (Future)
**Goal:** Add a lightweight local backend (`server.py`) so videos and metadata can be uploaded from the browser, plus search, filtering, and playback memory.

### Phase 2 Deliverables
1. **Minimal Backend (`./server.py`)**:
   - Standard-library Python (`http.server` or FastAPI/Flask) serving static files AND supporting HTTP `Range` headers for video seeking.
   - Protected by a simple password/token header (`ADMIN_PASSWORD`).
   - `POST /api/movies`: Accepts `multipart/form-data` (video file, thumbnail file, JSON metadata), saves files to `./media/`, and appends entry to `./data/movies.json`.
   - `PUT /api/movies/<id>` & `DELETE /api/movies/<id>`: Edit metadata or remove entries.
2. **Admin Page (`./admin.html` & `./js/admin.js`)**:
   - Form inputs for Title, Description, Studio, Category, Cast (comma-separated), Thumbnail file, and Video file with upload progress bar (`XMLHttpRequest` `upload.onprogress`).
   - Table listing existing movies with "Edit" and "Delete" buttons.
3. **Search & Multi-Facet Filtering (`./js/app.js`)**:
   - Real-time search input filtering by Title, Description, Studio, or Cast.
   - Dropdown/pill filters dynamically populated from `movies.json` for `category`, `studio`, and `cast`.
4. **Player Upgrades & Continue Watching (`./js/app.js` & `./css/styles.css`)**:
   - Save `video.currentTime` to `localStorage` every 5 seconds keyed by `movie.id`.
   - Render a "Continue Watching" row at the top of `index.html` for movies with saved progress > 10 seconds and < 95% duration.
   - Add custom keyboard shortcuts (`Space` play/pause, `ArrowLeft`/`ArrowRight` ±10s, `F` fullscreen).

---

## Phase 3: Linux Server Deployment (Zero Code Changes)
1. Copy `movie_site/` to Linux server via `rsync -avz movie_site/ user@server:/var/www/movie_site/`.
2. Connect via **Tailscale** so the server is accessible privately from any phone or laptop anywhere without port forwarding.
3. Run `server.py` as a `systemd` service (or serve static files via Caddy).