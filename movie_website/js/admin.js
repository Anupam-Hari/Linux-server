/**
 * Admin page: list, upload, edit and delete movies through server.py.
 * data/movies.json on the server is the only source of truth.
 */

let adminMovies = [];

document.addEventListener("DOMContentLoaded", () => showSection("movies-list-section"));

// Show one of the three sections and hide the others
function showSection(id) {
    ["upload-form-section", "movies-list-section", "edit-form-section"].forEach(section => {
        document.getElementById(section).classList.toggle("hidden", section !== id);
    });
    if (id === "movies-list-section") loadMovies();
}

async function loadMovies() {
    try {
        const response = await fetch("./data/movies.json", { cache: "no-store" });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        adminMovies = await response.json();
        showMoviesTable(adminMovies);
    } catch (error) {
        console.error("Error loading movies:", error);
        alert("Could not load the movie list. Is server.py running?");
    }
}

function showMoviesTable(movies) {
    const tbody = document.getElementById("movies-table-body");
    tbody.innerHTML = "";

    if (movies.length === 0) {
        const cell = tbody.insertRow().insertCell();
        cell.colSpan = 5;
        cell.textContent = "No movies yet. Use \"Add movie\" to upload one.";
        return;
    }

    movies.forEach(movie => {
        const row = tbody.insertRow();

        const image = document.createElement("img");
        image.src = movie.thumbnail;
        image.alt = movie.title;
        image.loading = "lazy";
        row.insertCell().appendChild(image);

        [movie.title, movie.studio, movie.category].forEach(text => {
            row.insertCell().textContent = text;
        });

        const actions = row.insertCell();
        actions.appendChild(actionButton("Edit", "btn-edit", () => editMovie(movie.id)));
        actions.appendChild(actionButton("Delete", "btn-delete", () => deleteMovie(movie)));
    });
    filterMovies();
}

function actionButton(label, className, onClick) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `btn-action ${className}`;
    button.textContent = label;
    button.addEventListener("click", onClick);
    return button;
}

// Filter the table by title, studio or category
function filterMovies() {
    const term = document.getElementById("search-input").value.toLowerCase();
    document.querySelectorAll("#movies-table-body tr").forEach(row => {
        const text = Array.from(row.cells).slice(1, 4).map(cell => cell.textContent).join(" ");
        row.style.display = row.cells.length < 5 || text.toLowerCase().includes(term) ? "" : "none";
    });
}

// Send the password as UTF-8 bytes, because headers cannot hold other characters
function authValue(password) {
    return "Bearer " + String.fromCharCode(...new TextEncoder().encode(password));
}

// Ask for the password once per tab and check it before using it
async function getPassword() {
    const saved = sessionStorage.getItem("adminPassword");
    if (saved) return saved;

    const entered = prompt("Admin password:");
    if (!entered) throw new Error("Password required");
    const response = await fetch("./api/auth", {
        method: "POST",
        headers: { Authorization: authValue(entered) },
    });
    if (!response.ok) {
        throw new Error(response.status === 401 ? "Wrong password" : "The admin API is not available. Run server.py.");
    }
    sessionStorage.setItem("adminPassword", entered);
    return entered;
}

// XMLHttpRequest rather than fetch, because it reports upload progress
async function apiRequest(method, url, body, onProgress) {
    const password = await getPassword();
    return new Promise((resolve, reject) => {
        const request = new XMLHttpRequest();
        request.open(method, url);
        request.setRequestHeader("Authorization", authValue(password));
        if (typeof body === "string") request.setRequestHeader("Content-Type", "application/json");
        if (onProgress) request.upload.onprogress = onProgress;
        request.onload = () => {
            let data = {};
            try { data = JSON.parse(request.responseText); } catch { /* not JSON */ }
            if (request.status >= 200 && request.status < 300) return resolve(data);
            if (request.status === 401) sessionStorage.removeItem("adminPassword");
            reject(new Error(data.error || `Request failed (HTTP ${request.status})`));
        };
        request.onerror = () => reject(new Error("Could not reach the server"));
        request.send(body);
    });
}

async function handleFormSubmit(event) {
    event.preventDefault();
    const form = event.target;

    if (!form.elements.video.files[0] || !form.elements.thumbnail.files[0]) {
        alert("Please select both a video file and a thumbnail image.");
        return;
    }

    const button = form.querySelector(".btn-submit");
    const container = document.getElementById("progress-container");
    const bar = document.getElementById("progress-bar");
    const data = new FormData(form);
    button.disabled = true;
    button.textContent = "Uploading...";
    bar.style.width = "0%";
    container.style.display = "block";

    try {
        await apiRequest("POST", "./api/movies", data, progress => {
            if (!progress.lengthComputable) return;
            const percent = Math.round((progress.loaded / progress.total) * 100);
            bar.style.width = `${percent}%`;
            button.textContent = `Uploading ${percent}%`;
        });
        form.reset();
        showSection("movies-list-section");
    } catch (error) {
        console.error("Upload failed:", error);
        alert("Upload failed: " + error.message);
    } finally {
        button.disabled = false;
        button.textContent = "Upload Movie";
        container.style.display = "none";
    }
}

function editMovie(id) {
    const movie = adminMovies.find(m => m.id === id);
    if (!movie) return;

    document.getElementById("edit-movie-id").value = movie.id;
    ["title", "description", "studio", "category"].forEach(field => {
        document.getElementById(`edit-${field}`).value = movie[field] || "";
    });
    document.getElementById("edit-cast").value = (movie.cast || []).join(", ");
    showSection("edit-form-section");
}

async function handleEditSubmit(event) {
    event.preventDefault();
    const id = document.getElementById("edit-movie-id").value;
    const updates = {};
    ["title", "description", "studio", "category", "cast"].forEach(field => {
        updates[field] = document.getElementById(`edit-${field}`).value;
    });

    try {
        await apiRequest("PUT", `./api/movies/${encodeURIComponent(id)}`, JSON.stringify(updates));
        showSection("movies-list-section");
    } catch (error) {
        console.error("Edit failed:", error);
        alert("Failed to update movie: " + error.message);
    }
}

async function deleteMovie(movie) {
    if (!confirm(`Delete "${movie.title}"? This cannot be undone.`)) return;
    try {
        await apiRequest("DELETE", `./api/movies/${encodeURIComponent(movie.id)}`);
        loadMovies();
    } catch (error) {
        console.error("Delete failed:", error);
        alert("Failed to delete movie: " + error.message);
    }
}
