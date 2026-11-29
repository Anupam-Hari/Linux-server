# Movie Library - Testing Guide

## Quick Start (Browser Testing)

### Prerequisites
- Python 3.6+ installed
- A modern web browser (Chrome, Firefox, Edge, or Safari)

### Step 1: Create Media Directories
```bash
mkdir media
mkdir media\thumbnails
mkdir media\videos
mkdir media\poster_images
mkdir -p data
```

### Step 2: Run the Python Server
```bash
# Start server.py (has CRUD endpoints and authentication)
python server.py

# Or use Python's built-in HTTP server with same functionality:
python -m http.server 8000 --bind 127.0.0.1
```

### Step 3: Access Admin Panel
Open your browser to:
- **Main site**: `http://localhost:8000/index.html`
- **Admin panel**: `http://localhost:8000/admin.html`
- **API health check**: `http://localhost:8000/health`

### Step 4: Test Upload Flow

1. On admin.html, you'll see two sections:
   - **Add New Movie** form (visible first)
   - **Movies List** table (hidden initially)

2. Click anywhere to toggle between sections or use the buttons provided

3. Fill out the upload form:
   - Title: e.g., "My First Movie"
   - Description: Brief description
   - Studio: Production studio name
   - Category: e.g., "Action", "Drama", "Sci-Fi"
   - Cast: Comma-separated actor names (e.g., "John Doe, Jane Smith")
   - Video File: Select a video file (.mp4, .webm, .ogg)
   - Thumbnail: Select an image (.jpg, .png)

4. Click **Upload** button

5. Form will show loading state ("Uploading...")

6. On success:
   - Movie appears in the Movies List table
   - Previous form is cleared
   - You can now edit or delete the movie

### Step 5: Test Editing
1. Find your uploaded movie in the Movies List table
2. Click the **Edit** button
3. Modify any field (title, description, etc.)
4. Click **Save** to update
5. Table refreshes with updated data

### Step 6: Test Deleting
1. Find a movie in the list
2. Click the **Delete** button
3. Confirm the deletion dialog
4. Movie is removed from the table

## Testing Scenarios

### Scenario 1: Upload Without Server (Offline Mode)
If `server.py` isn't running or API calls fail:
- Form saves to localStorage automatically
- Shows alert: "Since no server is running, the movie will be saved locally"
- Data persists across page refreshes until browser cache cleared

### Scenario 2: Upload With Server Running
- Form sends POST request to `/api/movies` endpoint
- Movie appears immediately in both database and UI
- Authentication required (password: `changeme` in server.py)

### Scenario 3: Search Filter
1. Enter search term in "Search movies..." field
2. Click **Search** or press Enter
3. Table filters by: title, studio, or category
4. Clear search box to show all movies again

### Scenario 4: CORS Testing
- Admin panel works from `http://localhost` (same origin)
- External domain requests will be blocked by default (browser security)
- If running on different port, update `ADMIN_API_BASE` in admin.js

## Manual Test Checklist

### Phase 1 Features (Verify Still Working)
- [ ] Movies load from JSON file on page load
- [ ] Grid layout displays correctly
- [ ] Clicking a movie opens modal player
- [ ] Video plays in modal
- [ ] Close button works on modal
- [ ] Empty state shows when no movies loaded

### Phase 2 Features (New Functionality)
- [ ] Upload form is visible initially
- [ ] Movies list section hidden until upload completes
- [ ] Form validates: requires title and file uploads
- [ ] Category defaults to "General" if empty
- [ ] Cast field accepts comma-separated values
- [ ] Video input has proper accept attribute (video/*)
- [ ] Thumbnail input accepts images only
- [ ] Loading state appears during upload
- [ ] Success message shown after upload
- [ ] Movies table displays thumbnail, title, studio, category
- [ ] Edit/Delete buttons work on each row
- [ ] Delete confirmation dialog appears
- [ ] Edit form pre-fills with existing movie data
- [ ] Save updates database and UI
- [ ] Cancel closes edit form without saving
- [ ] Search filters movies correctly

### Edge Cases to Test
- Upload very large files (near limit)
- Multiple rapid clicks on Upload button
- Network disconnect during upload
- File selection then form reset
- Editing a movie then deleting it
- Browser refresh with unsaved changes
- Clear browser cache and verify localStorage behavior
- Different video formats (.mp4, .webm, .ogg)
- Different image formats (.jpg, .png, .gif)

## Debugging Tips

### If Upload Fails
1. Open browser DevTools (F12)
2. Go to Console tab
3. Look for error messages starting with "Error:"
4. Check Network tab for failed requests
5. Verify `server.py` is running on port 8000
6. Ensure you're at `http://localhost:8000/` (not `file:///`)

### If API Calls Fail
1. In browser console, type: `typeof fetch`
2. Should return `"function"` - if not, need polyfill
3. Check Network tab for 401 Unauthorized (password needed)
4. Password is set in server.py as `ADMIN_PASSWORD = "changeme"`

### If Form Doesn't Submit
1. Check form has proper action attribute or inline submit handler
2. Verify event listeners attached (check Console for errors)
3. Try manual submit by clicking button directly

## Test Report Format

When documenting results, use this template:

```
Date: [today's date]
Browser: [Chrome/Firefox/etc.] + version
Server Status: Running/Not running

Phase 1 Tests: All Pass / Some Fail / Details...
Phase 2 Tests: All Pass / Some Fail / Details...

Issues Found:
- Issue 1 description
- Steps to reproduce
- Expected behavior
- Actual behavior
- Suggested fix

Notes:
[any observations...]
```

## CI/CD Integration (Optional)

For automated testing, add to your workflow:

```bash
#!/bin/bash
# Run tests before deployment

echo "Running Python tests..."
python tests/test_server.py || exit 1

echo "All tests passed!"
```

## File Locations for Reference

| File | Purpose |
|------|---------|
| `server.py` | Backend API (port 8000) |
| `admin.html` | Admin UI for uploads |
| `js/admin.js` | Client-side logic for admin |
| `data/movies.json` | Movie database |
| `media/thumbnails/` | Stored thumbnails |
| `media/videos/` | Stored video files |

## Security Notes

- Default password: `changeme` (in server.py line 27)
- Change in production after first setup
- CORS restricted to localhost only
- No external APIs called (self-contained)

---

**Need Help?** Check console for errors, verify file paths, ensure directories exist.
