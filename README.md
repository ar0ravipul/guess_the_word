# Guess the Word

The project is split into a static frontend for Vercel and a Flask JSON API for
Render.

## Deploy the backend to Render

Create a **Web Service** from this repository and set its root directory to
`backend`.

- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 60`
- Health check path: `/health`

Set these Render environment variables:

- `APP_ENV`: `production`
- `FRONTEND_ORIGIN`: the deployed Vercel URL, with no trailing slash
- `NVIDIA_API_KEY`: your NVIDIA API key (needed for solo games and AI hints)
- `NVIDIA_MODEL`: optional; defaults to `nvidia/nemotron-3.5-super-vl-120b-a12b`

## Deploy the frontend to Vercel

Create a project from this repository, set the root directory to `frontend`,
choose the **Other** framework preset, and leave the build command empty. Before
deploying, set `window.WORD_DUEL_API_URL` in `frontend/config.js` to the Render
service URL, for example `https://your-service.onrender.com` (no trailing slash).
Redeploy after changing that value.

After Vercel assigns the production URL, set the same URL as Render's
`FRONTEND_ORIGIN` and redeploy/restart the Render service.

## Run locally

In one terminal:

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
flask --app app run --port 5001
```

In another terminal:

```sh
cd frontend
python3 -m http.server 3000
```

Open http://localhost:3000. The local frontend connects to Flask on port 5001.
Players enter a name and age in the browser; this profile is saved only in
local storage and does not create an account. Solo words use Easy for ages 5-8,
Medium for 9-12, and Hard for ages 13+, with age-appropriate vocabulary
guidance. The AI receives only the age band, not the player's name or exact
age. The browser excludes up to the last 100 completed solo words from future
requests. Put `NVIDIA_API_KEY` in `backend/.env` to enable solo games and AI
hints. Rate limiting is disabled locally; in production, solo and hint requests
are limited to 10 per hour per client IP.


## Notes

The backend keeps active games in its process memory for up to 12 hours. A
backend restart clears active games, so keep the Render service at one instance
and one worker unless you add shared session storage. The API never sends the
hidden word to the frontend until the game ends. Game tokens are held in the
browser tab's session storage. Favorite words are saved in the browser's local
storage and can be searched from the Favorites tab. To prevent accidental
resets, hold the New word button; keyboard activation resets immediately. The
browser also remembers the last 100 completed solo words and asks the API to
exclude them, including after a reload or backend restart.

