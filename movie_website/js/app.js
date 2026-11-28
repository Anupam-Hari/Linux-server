// Movie Library - Phase 1 (Plan.md Section 1)
let movies = [];
let currentMovieId = null;

document.addEventListener('DOMContentLoaded', async () => {
    try {
        const response = await fetch('./data/movies.json');
        if (!response.ok) throw new Error('Failed to load movies');
        movies = await response.json();
        renderMovies();
    } catch (error) {
        console.error('Error loading movies:', error);
    }
});

// Render movie cards to the grid
function renderMovies() {
    const grid = document.getElementById('movie-grid');
    grid.innerHTML = '';

    movies.forEach(movie => {
        const card = document.createElement('div');
        card.className = 'movie-card';
        card.dataset.id = movie.id;
        card.addEventListener('click', () => openPlayer(movie.id));

        const thumbnail = document.createElement('img');
        thumbnail.src = movie.thumbnail;
        thumbnail.alt = movie.title;
        thumbnail.loading = 'lazy';
        card.appendChild(thumbnail);

        const content = document.createElement('div');
        content.className = 'card-content';

        const title = document.createElement('h3');
        title.textContent = movie.title;
        content.appendChild(title);

        const studio = document.createElement('p');
        studio.className = 'studio';
        studio.textContent = movie.studio;
        content.appendChild(studio);

        const category = document.createElement('span');
        category.className = 'category';
        category.textContent = movie.category;
        content.appendChild(category);

        const cast = document.createElement('p');
        cast.className = 'cast';
        cast.textContent = movie.cast.join(', ');
        content.appendChild(cast);

        card.appendChild(content);

        grid.appendChild(card);
    });
}

// Open video player modal
function openPlayer(id) {
    currentMovieId = id;
    const movie = movies.find(m => m.id === id);
    if (!movie) return;

    // Show modal and play video
    document.getElementById('player-modal').classList.remove('hidden');
    document.getElementById('video-player').src = movie.video;
    // The browser may block or interrupt autoplay; the controls still work
    document.getElementById('video-player').play().catch(() => {});

    // Update metadata
    document.getElementById('movie-title').textContent = movie.title;
    document.getElementById('movie-studio').textContent = movie.studio;
    document.getElementById('movie-category').textContent = movie.category;

    const castList = document.getElementById('movie-cast');
    castList.innerHTML = '';
    movie.cast.forEach(actor => {
        const span = document.createElement('span');
        span.textContent = actor;
        castList.appendChild(span);
    });

    document.getElementById('movie-description').textContent = movie.description;
}

// Close video player modal
document.getElementById('close-modal').addEventListener('click', () => {
    const video = document.getElementById('video-player');
    video.pause();

    // Save before clearing src, which resets currentTime to 0
    if (currentMovieId) {
        localStorage.setItem(`resume_${currentMovieId}`, video.currentTime);
    }
    video.src = '';

    currentMovieId = null;
    document.getElementById('player-modal').classList.add('hidden');
});
