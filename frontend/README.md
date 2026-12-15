# Dashboard

Plain HTML, CSS and JavaScript, served by nginx. No build step.

| File | |
|---|---|
| `index.html`, `styles.css`, `app.js` | The three pages: Dashboard, Analytics, History |
| `config.js` | API address. Empty means `/api` on the same host; the AWS deployment writes its own copy |
| `vendor/` | Chart.js 4.4.0, its zoom plugin 2.0.1 and date adapter 3.0.0 (MIT), so the page works without internet |
| `nginx.conf.template` | Serves the files and forwards `/api/` to the API; filled in from `API_UPSTREAM` at start |

After a change: `docker compose up -d --build frontend`. Put every value that comes from the API through `esc()` before
it goes into `innerHTML`. Inline scripts and `onclick` attributes are blocked by the Content-Security-Policy; use
`addEventListener`.
