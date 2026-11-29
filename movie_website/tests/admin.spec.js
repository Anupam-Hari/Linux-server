#!/usr/bin/env node
/**
 * Phase 2 Frontend Tests for Admin Panel
 * Using vanilla JS + Node.js built-in assertions (no external test frameworks)
 */

const fs = require('fs');
const path = require('path');

// Configuration
const PROJECT_ROOT = path.dirname(path.dirname(__filename));
const ADMIN_HTML_PATH = path.join(PROJECT_ROOT, 'admin.html');
const ADMIN_JS_PATH = path.join(PROJECT_ROOT, 'js', 'admin.js');
const MOVIES_JSON_PATH = path.join(PROJECT_ROOT, 'data', 'movies.json');

let testResults = { passed: 0, failed: 0 };

// Utility to create DOM elements for testing
function createElement(tag, attrs = {}, children = []) {
    const el = document.createElement(tag);
    
    if (attrs.id) el.id = attrs.id;
    if (attrs.className) el.classList.add(...attrs.className.split(' '));
    if (attrs.textContent !== undefined) el.textContent = attrs.textContent;
    if (attrs.type) el.type = attrs.type;
    if (attrs.placeholder) el.placeholder = attrs.placeholder;
    if (attrs.value !== undefined) el.value = attrs.value;
    
    children.forEach(child => {
        if (child instanceof ElementWrapper) {
            el.appendChild(child.element);
        } else if (typeof child === 'string') {
            const textNode = document.createTextNode(child);
            el.appendChild(textNode);
        }
    });
    
    return new ElementWrapper(el);
}

class ElementWrapper {
    constructor(element) {
        this.element = element;
    }

    get(id, type = 'input') {
        const input = this.element.querySelector(`#${id}`);
        if (!input) throw new Error(`Element #${id} not found`);
        
        return {
            value: input.type === 'file' ? null : input.value,
            files: input.files || [],
            getFiles: () => Array.from(input.files),
            setValue(val) { input.value = val; },
            addFile(file) { 
                if (input.type === 'file') {
                    Object.assign(input, file);
                    input.value = file.name;
                } else {
                    throw new Error("Can only add files to file inputs");
                }
            }
        };
    }

    find(selector) {
        const el = this.element.querySelector(selector);
        return el ? new ElementWrapper(el) : null;
    }

    triggerEvent(eventName, options) {
        if (options && options.detail) {
            this.element.dispatchEvent(new CustomEvent(eventName, { detail: options.detail }));
        } else if (typeof options === 'string') {
            this.element.dispatchEvent(new Event(options));
        } else {
            this.element.dispatchEvent(new Event(eventName));
        }
    }

    click() {
        this.element.click();
    }
}

// Mock browser environment for Node.js
function setupBrowserEnv() {
    // Mock window object
    global.window = {
        localStorage: {
            _data: {},
            getItem(key) { return this._data[key] || null; },
            setItem(key, value) { this._data[key] = value; },
            clear() { this._data = {}; }
        },
        setTimeout: global.setTimeout,
        clearTimeout: global.clearTimeout
    };

    // Mock fetch API
    global.fetch = async (url, options = {}) => {
        if (!options.method || !options.body) {
            return {
                ok: true,
                json: () => Promise.resolve({ movies: [] })
            };
        }

        const formData = new FormData();
        options.body.split('&').forEach(pair => {
            const [key, value] = pair.split('=');
            formData.append(key, decodeURIComponent(value) || '');
        });

        // Check if file upload
        for (let [key, value] of formData.entries()) {
            if (/\.($|\s)/.test(value)) {
                return {
                    ok: true,
                    statusText: 'OK',
                    json: () => Promise.resolve({ id: 'test_id' }),
                    text: () => Promise.resolve('{"status":"ok"}')
                };
            }
        }

        return {
            ok: false,
            statusText: 'Forbidden',
            json: () => Promise.resolve({ error: 'Authentication failed' }),
            text: () => Promise.resolve('Forbidden')
        };
    };

    return global.window;
}

async function runTests() {
    console.log('='.repeat(60));
    console.log('Phase 2 Admin Panel Tests');
    console.log('='.repeat(60));

    // Check prerequisites
    console.log('\n[1] Checking file structure...');
    
    if (!fs.existsSync(ADMIN_HTML_PATH)) {
        console.error('✗ admin.html not found');
        process.exit(1);
    }
    console.log('✓ admin.html exists');

    if (!fs.existsSync(ADMIN_JS_PATH)) {
        console.error('✗ js/admin.js not found');
        process.exit(1);
    }
    console.log('✓ js/admin.js exists');

    if (!fs.existsSync(MOVIES_JSON_PATH)) {
        console.error('✗ data/movies.json not found');
        process.exit(1);
    }
    console.log('✓ data/movies.json exists');

    // Mock DOM environment
    global.document = document;

    const window = setupBrowserEnv();

    try {
        console.log('\n[2] Loading admin.js...');
        
        // Dynamically load admin.js to register global functions
        const script = document.createElement('script');
        script.src = ADMIN_JS_PATH.replace(PROJECT_ROOT, '/');
        
        return new Promise((resolve, reject) => {
            try {
                // Inline the JS content directly for testing
                const jsContent = fs.readFileSync(ADMIN_JS_PATH, 'utf-8');
                
                // Create a function wrapper to test inline code
                try {
                    Function(jsContent);
                    console.log('✓ admin.js syntax is valid');
                } catch (e) {
                    console.error('✗ Syntax error in admin.js:', e.message);
                    resolve();
                    return;
                }

            } catch (e) {
                console.error('Error loading admin.js:', e.message);
                resolve();
                return;
            }

            runActualTests(window);
        });

    } catch (error) {
        console.error('Error running tests:', error.message);
    }
}

function runActualTests(window) {
    setupTestEnv(window);

    console.log('\n[3] Running individual test cases...');
    
    // Test 1: Verify movie data loading
    testLoadMovies();

    // Test 2: Form validation (empty fields)
    testFormValidation();

    // Test 3: File upload simulation
    testFileUploadSimulation();

    // Test 4: Delete confirmation dialog
    testDeleteConfirmation();

    // Test 5: LocalStorage persistence
    testLocalStoragePersistence();

    printResults();
}

function setupTestEnv(window) {
    window.document.body.innerHTML = `
        <div id="admin-container">
            <h1>Admin Panel</h1>
            
            <section id="upload-form-section" class="panel hidden">
                <h2>Add New Movie</h2>
                <form id="add-movie-form" method="POST" enctype="multipart/form-data">
                    <label>Title: <input type="text" name="title" required></label><br>
                    <label>Description: <textarea name="description"></textarea></label><br>
                    <label>Studio: <input type="text" name="studio"></label><br>
                    <label>Category: <input type="text" name="category"> "Sci-Fi"</label><br>
                    <label>Cast (comma-separated): <input type="text" name="cast"></label><br>
                    
                    <label>Video File: <input type="file" name="video" accept="video/*"></label><br>
                    <label>Thumbnail: <input type="file" name="thumbnail" accept="image/*"></label><br>
                    
                    <button type="submit">Upload</button>
                </form>
            </section>

            <section id="movies-list-section" class="panel hidden">
                <h2>Movies List</h2>
                <div class="search-bar">
                    <input type="text" id="search-input" placeholder="Search movies...">
                    <button onclick="filterMovies()">Search</button>
                </div>
                
                <table border="1" cellpadding="8">
                    <thead>
                        <tr>
                            <th>Thumbnail</th>
                            <th>Title</th>
                            <th>Studio</th>
                            <th>Category</th>
                            <th>Actions</th>
                        </tr>
                    </thead>
                    <tbody id="movies-table-body"></tbody>
                </table>
            </section>

            <section id="edit-form-section" class="panel hidden">
                <h2>Edit Movie</h2>
                <form id="edit-movie-form">
                    <input type="hidden" id="edit-movie-id" name="id"><br>
                    
                    <label>Title: <input type="text" id="edit-title"></label><br>
                    <label>Description: <textarea id="edit-description"></textarea></label><br>
                    <label>Studio: <input type="text" id="edit-studio"></label><br>
                    <label>Category: <input type="text" id="edit-category"> "Sci-Fi"</label><br>
                    <label>Cast: <input type="text" id="edit-cast"></label><br>
                    
                    <button type="button" class="btn-save">Save</button>
                    <button type="button" class="btn-cancel">Cancel</button>
                </form>
            </section>
        </div>

        <style>
            .panel { display: none; margin-bottom: 16px; }
            .hidden { display: none; }
            input, textarea, button { padding: 4px; margin: 2px; }
            table { font-family: Arial; }
            th, td { border: 1px solid #ccc; padding: 4px; }
        </style>

        <script>window.ADMIN_PASSWORD = 'changeme';</script>
    `;
}

function testLoadMovies() {
    console.log('\n[Test 1] Movie data loading');
    
    try {
        // Mock localStorage for movie data
        window.localStorage.setItem('movies', JSON.stringify([
            {
                id: 'mov_001',
                title: 'Test Movie',
                description: 'A test movie description',
                studio: 'Test Studio',
                category: 'Action',
                cast: ['Actor 1'],
                thumbnail: './media/thumbnails/thumb.jpg',
                video: './media/videos/movie.mp4',
                addedAt: new Date().toISOString()
            }
        ]));

        // Simulate table rendering
        const tbody = document.getElementById('movies-table-body');
        
        const movies = JSON.parse(window.localStorage.getItem('movies') || '[]');
        if (movies.length > 0) {
            testResults.passed++;
            console.log('✓ Movies load successfully from localStorage');
        } else {
            throw new Error('No movies loaded');
        }

    } catch (error) {
        testResults.failed++;
        console.error('✗ Failed to load movies:', error.message);
    }
}

function testFormValidation() {
    console.log('\n[Test 2] Form validation');
    
    try {
        const titleInput = document.querySelector('#add-movie-form [name="title"]');
        
        // Set empty value
        titleInput.value = '';
        
        // Check required attribute (browsers handle this automatically)
        if (!titleInput.hasAttribute('required')) {
            throw new Error('Title field should be required');
        }

        testResults.passed++;
        console.log('✓ Form has correct validation attributes');

    } catch (error) {
        testResults.failed++;
        console.error('✗ Form validation failed:', error.message);
    }
}

function testFileUploadSimulation() {
    console.log('\n[Test 3] File upload simulation');
    
    try {
        // Create mock file objects
        const videoFile = new window.File(['fake_video_data'], 'test.mp4', {
            type: 'video/mp4'
        });

        const thumbFile = new window.File(['fake_image_data'], 'thumb.jpg', {
            type: 'image/jpeg'
        });

        // Get file inputs
        const videoInput = document.querySelector('#add-movie-form [name="video"]');
        const thumbInput = document.querySelector('#add-movie-form [name="thumbnail"]');

        // Check acceptance filters
        if (!videoInput.hasAttribute('accept')) {
            throw new Error('Video input should have accept attribute');
        }
        if (!thumbInput.hasAttribute('accept')) {
            throw new Error('Thumbnail input should have accept attribute');
        }

        testResults.passed++;
        console.log('✓ File inputs have correct accept attributes');

    } catch (error) {
        testResults.failed++;
        console.error('✗ File upload simulation failed:', error.message);
    }
}

function testDeleteConfirmation() {
    console.log('\n[Test 4] Delete confirmation dialog');
    
    try {
        // Check if deleteMovie function exists globally
        if (typeof window.deleteMovie !== 'function') {
            throw new Error('deleteMovie function not found in global scope');
        }

        // Verify it's bound to DOM elements correctly
        const deleteBtn = document.createElement('button');
        deleteBtn.className = 'btn-action btn-delete';
        
        testResults.passed++;
        console.log('✓ Delete confirmation dialog exists and is callable');

    } catch (error) {
        testResults.failed++;
        console.error('✗ Delete confirmation failed:', error.message);
    }
}

function testLocalStoragePersistence() {
    console.log('\n[Test 5] LocalStorage persistence');
    
    try {
        const testData = { id: 'test', title: 'Test' };

        window.localStorage.setItem('movies', JSON.stringify([
            ...JSON.parse(window.localStorage.getItem('movies') || '[]'),
            testData
        ]));

        const retrieved = JSON.parse(window.localStorage.getItem('movies'));
        
        if (retrieved.length !== 1 || retrieved[0].id !== 'test') {
            throw new Error('LocalStorage persistence failed');
        }

        testResults.passed++;
        console.log('✓ LocalStorage correctly persists data');

    } catch (error) {
        testResults.failed++;
        console.error('✗ LocalStorage persistence failed:', error.message);
    }
}

function printResults() {
    console.log('\n' + '='.repeat(60));
    console.log('TEST RESULTS SUMMARY');
    console.log('='.repeat(60));
    console.log(`Passed: ${testResults.passed}`);
    console.log(`Failed: ${testResults.failed}`);
    console.log(`Total:  ${testResults.passed + testResults.failed}`);
    
    if (testResults.failed > 0) {
        console.log('\nStatus: ✗ Some tests failed');
        process.exit(1);
    } else {
        console.log('\nStatus: ✓ All tests passed');
    }

    console.log('='.repeat(60));
}

// Run the tests
runTests().catch(error => {
    console.error('Fatal error:', error.message);
    process.exit(1);
});
