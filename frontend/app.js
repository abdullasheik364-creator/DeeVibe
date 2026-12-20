
/* ==========================================
   DEEVIBE V1 — FINAL FRONTEND
   Search + Mood Fusion + Recommendations
========================================== */

const API_BASE = "https://deevibe-api.onrender.com";

const MOODS = {
    low: "Low",
    peaceful: "Peaceful",
    energetic: "Energetic",
    motivated: "Motivated",
    relaxed: "Relaxed",
    romantic: "Romantic",
    happy: "Happy",
    focused: "Focused",
    sad: "Sad",
    hopeful: "Hopeful"
};

const selectedMoods = new Map();

const $ = (id) => document.getElementById(id);

const el = {
    moodGrid: $("moodGrid"),
    intensityList: $("intensityList"),
    fusionText: $("fusionText"),
    recommendButton: $("recommendButton"),
    statusMessage: $("statusMessage"),

    songList: $("songList"),
    resultCount: $("resultCount"),
    resultDescription: $("resultDescription"),
    resultsEyebrow: $("resultsEyebrow"),

    searchForm: $("searchForm"),
    searchInput: $("searchInput"),
    searchButton: $("searchButton"),
    clearSearchButton: $("clearSearchButton"),
    searchStatus: $("searchStatus")
};


/* API REQUEST */

async function apiRequest(url, options = {}) {

    let response;

    try {
        response = await fetch(url, options);
    } catch {
        throw new Error(
            "Cannot reach DeeVibe backend. Check port 8000."
        );
    }

    let payload;

    try {
        payload = await response.json();
    } catch {
        throw new Error(
            "Backend returned an invalid response."
        );
    }

    if (!response.ok) {

        let detail = payload.detail || "Request failed.";

        if (Array.isArray(payload.detail)) {
            detail = payload.detail
                .map(item => item.msg || "Invalid request")
                .join(", ");
        }

        throw new Error(detail);
    }

    return payload;
}


function setMoodStatus(message = "", error = false) {
    el.statusMessage.textContent = message;
    el.statusMessage.style.color =
        error ? "#B42318" : "";
}


function setSearchStatus(message = "", error = false) {
    el.searchStatus.textContent = message;
    el.searchStatus.style.color =
        error ? "#B42318" : "";
}


/* ==========================================
   MOOD FUSION
========================================== */

function updateMoodSummary() {

    const names = [...selectedMoods.keys()]
        .map(mood => MOODS[mood]);

    el.fusionText.textContent = names.length
        ? names.join(" + ")
        : "Waiting for your feelings";

    el.recommendButton.disabled =
        selectedMoods.size === 0;
}


function refreshMoodButtons() {

    el.moodGrid.querySelectorAll("[data-mood]")
        .forEach(button => {

            const active = selectedMoods.has(
                button.dataset.mood
            );

            button.classList.toggle(
                "selected",
                active
            );

            button.setAttribute(
                "aria-pressed",
                String(active)
            );
        });

    document.querySelectorAll("[data-preset]")
        .forEach(button => button.classList.remove("active"));
}


function renderIntensityControls() {

    el.intensityList.replaceChildren();

    if (selectedMoods.size === 0) {

        const note = document.createElement("p");

        note.className = "empty-intensity";

        note.textContent =
            "Choose your moods above to adjust their intensity.";

        el.intensityList.appendChild(note);

        return;
    }

    selectedMoods.forEach((value, mood) => {

        const row = document.createElement("div");
        row.className = "slider-row";

        const label = document.createElement("label");
        label.textContent = MOODS[mood];

        const slider = document.createElement("input");

        slider.type = "range";
        slider.min = "1";
        slider.max = "100";
        slider.value = String(value);

        slider.setAttribute(
            "aria-label",
            `${MOODS[mood]} intensity`
        );

        const output = document.createElement("span");

        output.className = "slider-val";
        output.textContent = `${value}%`;

        slider.addEventListener("input", () => {

            selectedMoods.set(
                mood,
                Number(slider.value)
            );

            output.textContent =
                `${slider.value}%`;

            updateMoodSummary();
            setMoodStatus();
        });

        row.append(label, slider, output);

        el.intensityList.appendChild(row);
    });
}


function toggleMood(mood) {

    if (!Object.hasOwn(MOODS, mood)) return;

    if (selectedMoods.has(mood)) {
        selectedMoods.delete(mood);
    } else {
        selectedMoods.set(mood, 70);
    }

    refreshMoodButtons();
    renderIntensityControls();
    updateMoodSummary();
    setMoodStatus();
}


el.moodGrid.addEventListener("click", event => {

    const button = event.target.closest("[data-mood]");

    if (button) {
        toggleMood(button.dataset.mood);
    }
});


/* MOOD PRESETS */

document.querySelectorAll("[data-preset]")
    .forEach(button => {

        button.addEventListener("click", () => {

            selectedMoods.clear();

            button.dataset.preset
                .split(",")
                .forEach(mood => {

                    if (Object.hasOwn(MOODS, mood)) {
                        selectedMoods.set(mood, 75);
                    }
                });

            refreshMoodButtons();

            button.classList.add("active");

            renderIntensityControls();
            updateMoodSummary();

            setMoodStatus("Mood combination selected.");
        });
    });


/* ==========================================
   MUSIC RESULTS
========================================== */

function emptyStateRow(message) {

    const row = document.createElement("tr");
    row.className = "empty-track-row";

    const cell = document.createElement("td");
    cell.colSpan = 7;

    const box = document.createElement("div");
    box.className = "empty-state";

    const vinyl = document.createElement("span");
    vinyl.className = "empty-vinyl";
    vinyl.textContent = "♫";

    const title = document.createElement("strong");
    title.textContent = message;

    const note = document.createElement("span");
    note.textContent =
        "Try another search or mood combination.";

    box.append(vinyl, title, note);
    cell.appendChild(box);
    row.appendChild(cell);

    return row;
}


function addTextCell(row, text, className = "") {

    const cell = document.createElement("td");

    if (className) {
        cell.className = className;
    }

    cell.textContent = String(text ?? "—");

    row.appendChild(cell);

    return cell;
}


function renderSongs(songs) {

    el.songList.replaceChildren();

    if (!Array.isArray(songs) || songs.length === 0) {

        el.songList.appendChild(
            emptyStateRow("No matching songs found.")
        );

        el.resultCount.textContent = "0 TRACKS";

        return;
    }

    songs.forEach((song, index) => {

        const row = document.createElement("tr");

        addTextCell(
            row,
            String(index + 1).padStart(2, "0"),
            "track-index"
        );

        // Thumbnail and track title.
        const titleCell = document.createElement("td");

        const trackMain = document.createElement("div");

        trackMain.className = "track-main";

        if (song.thumbnail) {

            const image = document.createElement("img");

            image.className = "track-thumb";
            image.src = song.thumbnail;
            image.alt = "";
            image.loading = "lazy";
            image.referrerPolicy = "no-referrer";

            image.onerror = () => image.remove();

            trackMain.appendChild(image);
        }

        const title = document.createElement("span");

        title.className = "track-name";
        title.textContent =
            song.title || "Untitled track";

        trackMain.appendChild(title);

        titleCell.appendChild(trackMain);
        row.appendChild(titleCell);

        // Artist.
        addTextCell(
            row,
            song.artist || song.channel || "Unknown artist",
            "track-artist"
        );

        // Language.
        addTextCell(
            row,
            song.language || "—",
            "track-genre"
        );

        // Style.
        addTextCell(
            row,
            song.genre || "—",
            "track-genre"
        );

        // Ranking score.
        const score = Number(song.match_score);

        addTextCell(
            row,
            Number.isFinite(score)
                ? score.toFixed(1)
                : "—",
            "track-match"
        );

        // YouTube link.
        const listenCell = document.createElement("td");

        const listen = document.createElement("a");

        listen.className = "track-listen";
        listen.textContent = "Listen ↗";

        const videoId = String(
            song.video_id || song.song_id || ""
        ).trim();

        const suppliedURL = String(
            song.youtube_url || ""
        ).trim();

        listen.href =
            /^https:\/\/www\.youtube\.com\/watch\?v=[\w-]+/.test(
                suppliedURL
            )
                ? suppliedURL
                : videoId
                    ? `https://www.youtube.com/watch?v=${encodeURIComponent(videoId)}`
                    : "https://www.youtube.com/";

        listen.target = "_blank";
        listen.rel = "noopener noreferrer";

        listenCell.appendChild(listen);
        row.appendChild(listenCell);

        el.songList.appendChild(row);
    });

    el.resultCount.textContent =
        `${songs.length} TRACK${songs.length === 1 ? "" : "S"}`;
}


/* ==========================================
   MOOD RECOMMENDATIONS
========================================== */

async function getRecommendations() {

    if (selectedMoods.size === 0) return;

    el.recommendButton.disabled = true;

    el.recommendButton.textContent =
        "Finding your music…";

    setMoodStatus(
        "Matching your moods with the DeeVibe catalogue..."
    );

    try {

        const payload = await apiRequest(
            `${API_BASE}/recommend`,
            {
                method: "POST",

                headers: {
                    "Content-Type": "application/json",
                    "Accept": "application/json"
                },

                body: JSON.stringify({
                    moods: Object.fromEntries(selectedMoods),
                    top_n: 10
                })
            }
        );

        renderSongs(payload.recommendations || []);

        el.resultsEyebrow.textContent =
            "A SOUND THAT FEELS LIKE YOU";

        el.resultDescription.textContent =
            `${[...selectedMoods.keys()]
                .map(mood => MOODS[mood])
                .join(" + ")} · ${payload.catalogue_size} eligible songs`;

        setMoodStatus(
            "Your mood mix is ready. Listen opens the YouTube video."
        );

        $("your-music").scrollIntoView({
            behavior: "smooth",
            block: "start"
        });

    } catch (error) {

        console.error("Recommendation error:", error);

        setMoodStatus(error.message, true);

    } finally {

        el.recommendButton.disabled =
            selectedMoods.size === 0;

        el.recommendButton.innerHTML =
            'Find my music <span aria-hidden="true">↗</span>';
    }
}


el.recommendButton.addEventListener(
    "click",
    getRecommendations
);


/* ==========================================
   SEARCH — LOCAL CATALOGUE
========================================== */

async function searchCatalogue(event) {

    event.preventDefault();

    const query = el.searchInput.value.trim();

    if (query.length < 2) {

        setSearchStatus(
            "Enter at least 2 characters to search.",
            true
        );

        el.searchInput.focus();

        return;
    }

    el.searchButton.disabled = true;

    el.searchButton.textContent = "Searching…";

    setSearchStatus(
        "Searching the DeeVibe catalogue..."
    );

    try {

        const url =
            `${API_BASE}/search?q=${encodeURIComponent(query)}&limit=30`;

        const payload = await apiRequest(
            url,
            {
                headers: {
                    "Accept": "application/json"
                }
            }
        );

        renderSongs(payload.results || []);

        el.resultsEyebrow.textContent =
            "FROM THE DEEVIBE CATALOGUE";

        el.resultDescription.textContent =
            `Search results for "${query}" · ${payload.total} matches`;

        setSearchStatus(
            payload.total
                ? `${payload.total} matching tracks found.`
                : "No matches. Try a different song or artist."
        );

        el.clearSearchButton.hidden = false;

        $("your-music").scrollIntoView({
            behavior: "smooth",
            block: "start"
        });

    } catch (error) {

        console.error("Search error:", error);

        setSearchStatus(error.message, true);

    } finally {

        el.searchButton.disabled = false;

        el.searchButton.innerHTML =
            'Search <span aria-hidden="true">↗</span>';
    }
}


el.searchForm.addEventListener(
    "submit",
    searchCatalogue
);


/* CLEAR SEARCH */

el.clearSearchButton.addEventListener("click", () => {

    el.searchInput.value = "";

    el.clearSearchButton.hidden = true;

    setSearchStatus();

    el.searchInput.focus();

    el.songList.replaceChildren(
        emptyStateRow("Search for another song or artist.")
    );

    el.resultCount.textContent = "— TRACKS";

    el.resultDescription.textContent =
        "Search your DeeVibe music catalogue.";
});


/* INITIAL STATE */

renderIntensityControls();
updateMoodSummary();
refreshMoodButtons();

setMoodStatus();
setSearchStatus();
