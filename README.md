# FinTrack frontend

    FinTrack/frontend/
      index.html  login.html  dashboard.html  borrower.html  loan.html
      css/style.css  css/responsive.css
      js/api.js  js/main.js  js/auth.js  js/dashboard.js  js/borrower.js

Script order on every page: `api.js` -> `main.js` -> the page's own script
(login: auth.js, dashboard: dashboard.js, borrower + loan: borrower.js).

## Try it with no server (demo mode)
Open `index.html` in a browser (or run `python -m http.server` here and, once, run
`localStorage.setItem('fintrack_demo','1')` in the browser console). Sign up, log in and enter data;
it is stored in this browser only.

## Use it with your Flask backend
1. Copy these files over `project/frontend/` (or point `STATIC_DIR` at this folder).
2. Serve it: `STATIC_DIR=<path to FinTrack/frontend> python -m backend.app`  (no `npm run build` needed;
   the old build script expects the old page set).
3. In `backend/routes/site_routes.py` add `"/borrower.html"` and `"/loan.html"` to `PROTECTED`
   so logged-out visitors are redirected to login.
