const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..");
const appSource = fs.readFileSync(path.join(root, "js", "app.js"), "utf8");
const movies = JSON.parse(fs.readFileSync(path.join(root, "data", "movies.json"), "utf8"));

class FakeElement {
    constructor(tagName = "div", classNames = []) {
        this.tagName = tagName.toUpperCase();
        this.children = [];
        this.dataset = {};
        this.listeners = new Map();
        this.classes = new Set(classNames);
        this.classList = {
            add: name => this.classes.add(name),
            remove: name => this.classes.delete(name),
            contains: name => this.classes.has(name),
        };
        this.textContent = "";
        this.src = "";
        this.playCount = 0;
        this.pauseCount = 0;
        this.currentTime = 0;
    }

    addEventListener(name, callback) {
        this.listeners.set(name, callback);
    }

    appendChild(child) {
        this.children.push(child);
        return child;
    }

    click() {
        const callback = this.listeners.get("click");
        assert.ok(callback, `No click handler registered on <${this.tagName.toLowerCase()}>`);
        return callback();
    }

    play() {
        this.playCount += 1;
        return Promise.resolve();
    }

    pause() {
        this.pauseCount += 1;
    }
}

function createRuntime(fetchImpl, consoleErrors = []) {
    const ids = [
        "movie-grid",
        "player-modal",
        "video-player",
        "close-modal",
        "movie-title",
        "movie-studio",
        "movie-category",
        "movie-cast",
        "movie-description",
    ];
    const elements = Object.fromEntries(ids.map(id => [id, new FakeElement()]));
    elements["player-modal"].classList.add("hidden");
    elements["video-player"].play = FakeElement.prototype.play;
    elements["video-player"].pause = FakeElement.prototype.pause;
    const documentListeners = new Map();
    const localStorageValues = new Map();
    const context = {
        document: {
            addEventListener: (name, callback) => documentListeners.set(name, callback),
            getElementById: id => {
                assert.ok(elements[id], `Unexpected DOM lookup for #${id}`);
                return elements[id];
            },
            createElement: tagName => new FakeElement(tagName),
        },
        fetch: fetchImpl,
        localStorage: {
            setItem: (key, value) => localStorageValues.set(key, value),
        },
        console: {
            error: (...args) => consoleErrors.push(args),
        },
    };

    vm.runInNewContext(appSource, context, { filename: "js/app.js" });
    return { elements, documentListeners, localStorageValues };
}

async function loadApp(runtime) {
    const listener = runtime.documentListeners.get("DOMContentLoaded");
    assert.ok(listener, "The app did not register its DOMContentLoaded handler");
    await listener();
}

test("loads movie data, renders cards, opens the player, and closes it", async () => {
    const requests = [];
    const runtime = createRuntime(async url => {
        requests.push(url);
        return { ok: true, json: async () => movies };
    });

    await loadApp(runtime);
    assert.deepEqual(requests, ["./data/movies.json"]);

    const grid = runtime.elements["movie-grid"];
    assert.equal(grid.children.length, movies.length, "Every JSON movie must have a card");
    for (const [index, movie] of movies.entries()) {
        const [thumbnail, content] = grid.children[index].children;
        const [title, studio, category, cast] = content.children;
        assert.equal(grid.children[index].dataset.id, movie.id);
        assert.equal(thumbnail.src, movie.thumbnail);
        assert.equal(thumbnail.alt, movie.title);
        assert.equal(title.textContent, movie.title);
        assert.equal(studio.textContent, movie.studio);
        assert.equal(category.textContent, movie.category);
        assert.equal(cast.textContent, movie.cast.join(", "));
    }

    const selectedMovie = movies[0];
    grid.children[0].click();
    assert.equal(runtime.elements["player-modal"].classList.contains("hidden"), false);
    assert.equal(runtime.elements["video-player"].src, selectedMovie.video);
    assert.equal(runtime.elements["video-player"].playCount, 1);
    assert.equal(runtime.elements["movie-title"].textContent, selectedMovie.title);
    assert.equal(runtime.elements["movie-studio"].textContent, selectedMovie.studio);
    assert.equal(runtime.elements["movie-category"].textContent, selectedMovie.category);
    assert.deepEqual(
        runtime.elements["movie-cast"].children.map(actor => actor.textContent),
        selectedMovie.cast,
    );
    assert.equal(runtime.elements["movie-description"].textContent, selectedMovie.description);

    runtime.elements["video-player"].currentTime = 17;
    runtime.elements["close-modal"].click();
    assert.equal(runtime.elements["video-player"].pauseCount, 1);
    assert.equal(runtime.elements["video-player"].src, "");
    assert.equal(runtime.elements["player-modal"].classList.contains("hidden"), true);
});

test("movie text containing markup is rendered as text, not executable elements", async () => {
    const unsafeMovie = {
        ...movies[0],
        title: '<img src=x onerror="run()">',
        studio: "<script>run()</script>",
        category: "<b>category</b>",
        cast: ["<svg onload=run()>"],
    };
    const runtime = createRuntime(async () => ({
        ok: true,
        json: async () => [unsafeMovie],
    }));

    await loadApp(runtime);
    const [thumbnail, content] = runtime.elements["movie-grid"].children[0].children;
    const [title, studio, category, cast] = content.children;
    assert.equal(thumbnail.alt, unsafeMovie.title);
    assert.equal(title.textContent, unsafeMovie.title);
    assert.equal(studio.textContent, unsafeMovie.studio);
    assert.equal(category.textContent, unsafeMovie.category);
    assert.equal(cast.textContent, unsafeMovie.cast[0]);

    runtime.elements["movie-grid"].children[0].click();
    assert.equal(runtime.elements["movie-title"].textContent, unsafeMovie.title);
    assert.deepEqual(
        runtime.elements["movie-cast"].children.map(actor => actor.textContent),
        unsafeMovie.cast,
    );
});

test("reports a movie-data loading failure without rendering cards", async () => {
    const errors = [];
    const runtime = createRuntime(
        async () => ({ ok: false }),
        errors,
    );

    await loadApp(runtime);
    assert.equal(runtime.elements["movie-grid"].children.length, 0);
    assert.equal(errors.length, 1, "The fetch failure should be reported once");
    assert.equal(errors[0][0], "Error loading movies:");
    assert.match(errors[0][1].message, /Failed to load movies/);
});
