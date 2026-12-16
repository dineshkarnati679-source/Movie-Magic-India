"""Admin Dashboard blueprint and role-based access controls for Movie Magic – India Edition."""

import json
import os
import uuid
from datetime import datetime, timedelta
from functools import wraps
from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash
from werkzeug.utils import secure_filename


ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def _save_uploaded_image(file_storage, dest_dir, url_prefix, prefix_id):
    if not file_storage or not file_storage.filename:
        return ""
    filename = secure_filename(file_storage.filename)
    _, ext = os.path.splitext(filename.lower())
    if ext not in ALLOWED_IMAGE_EXTS:
        return ""
    os.makedirs(dest_dir, exist_ok=True)
    out_name = f"{prefix_id}_{uuid.uuid4().hex[:6]}{ext}"
    file_storage.save(os.path.join(dest_dir, out_name))
    return f"{url_prefix}/{out_name}"


def register_admin_routes(app):
    # Import shared helpers from app module cleanly after initialization
    import app as mm

    admin_bp = Blueprint("admin", __name__, url_prefix="/admin")

    def admin_required(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                flash("Please sign in with an administrator account.", "warning")
                return redirect(url_for("admin.login", next=request.full_path.rstrip("?")))
            user = mm.find_user_by_id(session["user_id"])
            if not user or user.get("role") != "admin":
                return (
                    render_template(
                        "error.html",
                        code=403,
                        title="403 – Admin Access Required",
                        message="Your account does not have administrator privileges.",
                    ),
                    403,
                )
            session["user_role"] = "admin"
            return fn(*args, **kwargs)

        return wrapper

    @admin_bp.route("/login", methods=["GET", "POST"])
    def login():
        next_url = request.values.get("next", "")
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            user = mm.find_user(email)
            if user and user.get("role") == "admin" and check_password_hash(user["password_hash"], password):
                session["user_id"] = user["user_id"]
                session["user_name"] = user["name"]
                session["user_role"] = "admin"
                flash("Signed in to Movie Magic Admin Dashboard.", "success")
                if next_url and next_url.startswith("/admin") and not next_url.startswith("//"):
                    return redirect(next_url)
                return redirect(url_for("admin.dashboard"))
            flash("Invalid administrator email or password.", "danger")
        return render_template("admin/login.html", next_url=next_url)

    @admin_bp.route("/logout")
    def logout():
        session.clear()
        flash("Signed out of Admin Dashboard.", "info")
        return redirect(url_for("admin.login"))

    @admin_bp.route("/")
    @admin_required
    def dashboard():
        movies = mm.get_movies()
        snacks_list = mm.get_snacks_menu(include_inactive=True)
        with mm.db_conn() as con:
            total_theatres = con.execute("SELECT COUNT(*) FROM theatres").fetchone()[0]
            rows = con.execute(
                """SELECT b.*, u.name AS customer_name, u.email AS customer_email
                FROM bookings b
                LEFT JOIN users u ON b.user_id = u.user_id
                WHERE b.user_id NOT IN ('SYSTEM_DEMO', 'ADMIN_HOLD')
                ORDER BY b.created_at DESC"""
            ).fetchall()

        bookings = [mm._normalize_booking_record(dict(r)) for r in rows]
        confirmed = [b for b in bookings if b["status"] == "CONFIRMED"]
        cancelled = [b for b in bookings if b["status"] == "CANCELLED"]

        ticket_revenue = sum(b["ticket_subtotal"] for b in confirmed)
        snack_revenue = sum(b["snack_subtotal"] for b in confirmed)
        total_revenue = sum(b["total_price"] for b in confirmed)

        # Aggregate daily bookings & revenue for chart
        daily_map = {}
        movie_rev = {}
        snack_sales = {}
        for b in confirmed:
            day = b.get("show_date") or b.get("created_at", "")[:10]
            entry = daily_map.setdefault(day, {"bookings": 0, "revenue": 0})
            entry["bookings"] += 1
            entry["revenue"] += b["total_price"]

            mtitle = b["movie_title"]
            movie_rev[mtitle] = movie_rev.get(mtitle, 0) + b["total_price"]

            for s in b.get("snacks", []):
                sname = s["name"]
                se = snack_sales.setdefault(sname, {"qty": 0, "revenue": 0})
                se["qty"] += int(s.get("qty", 0))
                se["revenue"] += int(s.get("line_total", 0))

        sorted_days = sorted(daily_map.keys())[-10:]
        top_movies = sorted(movie_rev.items(), key=lambda x: x[1], reverse=True)[:6]
        top_snacks = sorted(snack_sales.items(), key=lambda x: x[1]["revenue"], reverse=True)[:8]

        for b in bookings[:8]:
            b["qr_sig"] = mm.booking_qr_signature(b)

        return render_template(
            "admin/dashboard.html",
            stats={
                "total_movies": len(movies),
                "total_theatres": total_theatres,
                "total_snacks": len(snacks_list),
                "total_bookings": len(confirmed),
                "cancelled_bookings": len(cancelled),
                "ticket_revenue": ticket_revenue,
                "snack_revenue": snack_revenue,
                "total_revenue": total_revenue,
            },
            chart_data={
                "revenue_split": [ticket_revenue, snack_revenue],
                "daily_labels": sorted_days,
                "daily_revenue": [daily_map[d]["revenue"] for d in sorted_days],
                "daily_bookings": [daily_map[d]["bookings"] for d in sorted_days],
                "top_movie_labels": [x[0] for x in top_movies],
                "top_movie_revenue": [x[1] for x in top_movies],
                "snack_labels": [x[0] for x in top_snacks],
                "snack_revenue": [x[1]["revenue"] for x in top_snacks],
                "snack_qty": [x[1]["qty"] for x in top_snacks],
            },
            recent_bookings=bookings[:8],
        )

    @admin_bp.route("/movies", methods=["GET", "POST"])
    @admin_required
    def movies():
        if request.method == "POST":
            title = request.form.get("title", "").strip()
            genre = request.form.get("genre", "Action").strip()
            language = request.form.get("language", "Telugu").strip()
            industry = request.form.get("industry", "Tollywood").strip()
            city = request.form.get("city", "Hyderabad").strip()
            description = request.form.get("description", "").strip()
            director = request.form.get("director", "").strip()
            cast = request.form.get("cast", "").strip()
            duration = request.form.get("duration", "2h 30m").strip() or "2h 30m"
            release_date = request.form.get("release_date", "").strip()
            certificate = request.form.get("certificate", "UA").strip() or "UA"
            rating = request.form.get("rating", "8.2").strip() or "8.2"
            poster_url = request.form.get("poster", "").strip()
            showtimes_raw = request.form.get("showtimes", "10:30 AM, 2:30 PM, 6:30 PM, 9:30 PM")
            showtimes = [s.strip() for s in showtimes_raw.split(",") if s.strip()] or ["10:30 AM", "2:30 PM", "6:30 PM"]

            if release_date:
                try:
                    datetime.strptime(release_date, "%Y-%m-%d")
                except ValueError:
                    flash("Release date must be in YYYY-MM-DD format.", "danger")
                    return redirect(url_for("admin.movies"))

            default_year = int(release_date[:4]) if release_date else datetime.now(mm.IST).year
            try:
                price = int(request.form.get("price", 180) or 180)
                year = int(request.form.get("year", default_year) or default_year)
            except ValueError:
                flash("Price and year must be valid numbers.", "danger")
                return redirect(url_for("admin.movies"))

            if not title:
                flash("Movie title is required.", "danger")
                return redirect(url_for("admin.movies"))

            prefix = "HW" if industry == "Hollywood" else "IN"
            movie_id = f"{prefix}{uuid.uuid4().hex[:4].upper()}"
            uploaded_poster = _save_uploaded_image(
                request.files.get("poster_file"), mm.POSTERS_DIR, "/static/posters", movie_id
            )
            poster = uploaded_poster or poster_url or f"https://placehold.co/400x600/131623/ffffff?text={title.replace(' ', '+')}"
            theatres_in_city = mm.get_theatres_for_city(city)
            new_movie = {
                "movie_id": movie_id,
                "title": title,
                "genre": genre,
                "language": language,
                "industry": industry,
                "description": description or f"{title} ({year}) — {language} {genre} release.",
                "poster": poster,
                "city": city,
                "theatre": theatres_in_city[0] if theatres_in_city else "PVR INOX",
                "showtimes": showtimes,
                "price": price,
                "year": year,
                "release_date": release_date or f"{year}-01-01",
                "rating": rating,
                "duration": duration,
                "certificate": certificate,
                "director": director,
                "cast": cast,
                "is_custom": True,
                "created_at": datetime.now(mm.IST).isoformat(),
            }
            with mm.db_conn() as con:
                con.execute("INSERT INTO movies (movie_id, data) VALUES (?,?)", (movie_id, json.dumps(new_movie)))
            flash(f"Added movie '{title}' ({movie_id}) to the catalogue and homepage.", "success")
            return redirect(url_for("admin.movies"))

        q_raw = request.args.get("q", "").strip()
        q = q_raw.lower()
        selected_industry = request.args.get("industry", "").strip()
        selected_language = request.args.get("language", "").strip()
        selected_genre = request.args.get("genre", "").strip()
        view_mode = request.args.get("view", "cards").strip().lower()
        if view_mode not in {"cards", "table"}:
            view_mode = "cards"

        all_movies = mm.get_movies()
        total_count = len(all_movies)
        if selected_industry:
            all_movies = [m for m in all_movies if mm.matches_industry(m, selected_industry)]
        if selected_language:
            all_movies = [m for m in all_movies if m.get("language") == selected_language]
        if selected_genre:
            all_movies = [m for m in all_movies if m.get("genre") == selected_genre]
        if q:
            all_movies = [
                m for m in all_movies
                if q in m.get("title", "").lower()
                or q in m.get("language", "").lower()
                or q in m.get("industry", "").lower()
                or q in m.get("genre", "").lower()
                or q in m.get("director", "").lower()
                or q in m.get("cast", "").lower()
                or q in m.get("movie_id", "").lower()
            ]
        return render_template(
            "admin/movies.html",
            movies=all_movies,
            total_count=total_count,
            q=q_raw,
            selected_industry=selected_industry,
            selected_language=selected_language,
            selected_genre=selected_genre,
            view_mode=view_mode,
        )

    @admin_bp.route("/movies/<movie_id>/edit", methods=["POST"])
    @admin_required
    def edit_movie(movie_id):
        movie = mm.get_movie(movie_id)
        if not movie:
            flash("Movie not found.", "warning")
            return redirect(url_for("admin.movies"))

        movie["title"] = request.form.get("title", movie["title"]).strip() or movie["title"]
        movie["genre"] = request.form.get("genre", movie["genre"]).strip()
        movie["language"] = request.form.get("language", movie["language"]).strip()
        movie["industry"] = request.form.get("industry", movie["industry"]).strip()
        movie["city"] = request.form.get("city", movie["city"]).strip() or movie["city"]
        movie["description"] = request.form.get("description", movie.get("description", "")).strip()
        movie["director"] = request.form.get("director", movie.get("director", "")).strip()
        movie["cast"] = request.form.get("cast", movie.get("cast", "")).strip()
        movie["rating"] = request.form.get("rating", movie.get("rating", "8.0")).strip()
        movie["duration"] = request.form.get("duration", movie.get("duration", "2h 30m")).strip()
        movie["certificate"] = request.form.get("certificate", movie.get("certificate", "UA")).strip()

        release_date = request.form.get("release_date", movie.get("release_date", "")).strip()
        if release_date:
            try:
                datetime.strptime(release_date, "%Y-%m-%d")
                movie["release_date"] = release_date
            except ValueError:
                flash("Release date must be in YYYY-MM-DD format.", "danger")
                return redirect(url_for("admin.movies"))

        if "showtimes" in request.form and request.form.get("showtimes", "").strip():
            movie["showtimes"] = [s.strip() for s in request.form.get("showtimes", "").split(",") if s.strip()]

        fallback_year = int(movie["release_date"][:4]) if movie.get("release_date") else movie.get("year", 2025)
        try:
            movie["price"] = int(request.form.get("price", movie.get("price", 180)))
            movie["year"] = int(request.form.get("year", fallback_year) or fallback_year)
        except ValueError:
            flash("Price and year must be valid integers.", "danger")
            return redirect(url_for("admin.movies"))

        uploaded_poster = _save_uploaded_image(
            request.files.get("poster_file"), mm.POSTERS_DIR, "/static/posters", movie_id
        )
        poster_url = request.form.get("poster", "").strip()
        if uploaded_poster:
            movie["poster"] = uploaded_poster
        elif poster_url:
            movie["poster"] = poster_url

        with mm.db_conn() as con:
            con.execute("INSERT OR REPLACE INTO movies (movie_id, data) VALUES (?,?)", (movie_id, json.dumps(movie)))
        flash(f"Updated '{movie['title']}'.", "success")
        return redirect(url_for("admin.movies"))

    @admin_bp.route("/movies/<movie_id>/delete", methods=["POST"])
    @admin_required
    def delete_movie(movie_id):
        with mm.db_conn() as con:
            cur = con.execute("DELETE FROM movies WHERE movie_id=?", (movie_id,))
        if cur.rowcount:
            flash(f"Deleted movie {movie_id}.", "info")
        else:
            flash("Movie not found.", "warning")
        return redirect(url_for("admin.movies"))

    @admin_bp.route("/theatres", methods=["GET", "POST"])
    @admin_required
    def theatres():
        selected_city = mm.normalize_city(request.values.get("city", "Hyderabad"))
        if selected_city not in mm.INDIAN_CITIES:
            selected_city = "Hyderabad"

        if request.method == "POST":
            action = request.form.get("action", "add")
            if action == "add":
                city = mm.normalize_city(request.form.get("city", selected_city))
                name = request.form.get("name", "").strip()
                spec = request.form.get("spec", "4K Laser · Dolby Atmos").strip()
                perk = request.form.get("perk", "Recliner Seats · M-Ticket").strip()
                try:
                    screens = max(1, min(30, int(request.form.get("screens", 5))))
                except ValueError:
                    screens = 5
                if city not in mm.INDIAN_CITIES or not name:
                    flash("Enter a valid Indian city and theatre name.", "danger")
                    return redirect(url_for("admin.theatres", city=selected_city))

                with mm.db_conn() as con:
                    # If city had no DB rows yet, seed its default theatres first so defaults remain intact
                    existing_cnt = con.execute("SELECT COUNT(*) FROM theatres WHERE city=?", (city,)).fetchone()[0]
                    if existing_cnt == 0:
                        for idx, def_name in enumerate(mm.get_theatres_for_city(city)):
                            d_spec, d_perk = mm.THEATRE_FEATURES_POOL[idx % len(mm.THEATRE_FEATURES_POOL)]
                            con.execute(
                                "INSERT OR IGNORE INTO theatres (theatre_id, city, name, screens, spec, perk) VALUES (?,?,?,?,?,?)",
                                (f"TH-{uuid.uuid4().hex[:8].upper()}", city, def_name, 4 + (idx % 5), d_spec, d_perk),
                            )
                    con.execute(
                        "INSERT OR REPLACE INTO theatres (theatre_id, city, name, screens, spec, perk) VALUES (?,?,?,?,?,?)",
                        (f"TH-{uuid.uuid4().hex[:8].upper()}", city, name, screens, spec, perk),
                    )
                flash(f"Added theatre '{name}' in {city}.", "success")
                return redirect(url_for("admin.theatres", city=city))

            if action == "edit":
                tid = request.form.get("theatre_id", "").strip()
                name = request.form.get("name", "").strip()
                spec = request.form.get("spec", "").strip()
                perk = request.form.get("perk", "").strip()
                try:
                    screens = max(1, min(30, int(request.form.get("screens", 5))))
                except ValueError:
                    screens = 5
                if tid and name:
                    with mm.db_conn() as con:
                        con.execute(
                            "UPDATE theatres SET name=?, screens=?, spec=?, perk=? WHERE theatre_id=?",
                            (name, screens, spec, perk, tid),
                        )
                    flash(f"Updated theatre '{name}'.", "success")
                return redirect(url_for("admin.theatres", city=selected_city))

            if action == "delete":
                tid = request.form.get("theatre_id", "").strip()
                with mm.db_conn() as con:
                    con.execute("DELETE FROM theatres WHERE theatre_id=?", (tid,))
                flash("Theatre removed.", "info")
                return redirect(url_for("admin.theatres", city=selected_city))

        # Ensure selected_city is visible in DB if unseeded so Admin can edit/delete defaults too
        with mm.db_conn() as con:
            cnt = con.execute("SELECT COUNT(*) FROM theatres WHERE city=?", (selected_city,)).fetchone()[0]
            if cnt == 0:
                for idx, def_name in enumerate(mm.get_theatres_for_city(selected_city)):
                    d_spec, d_perk = mm.THEATRE_FEATURES_POOL[idx % len(mm.THEATRE_FEATURES_POOL)]
                    con.execute(
                        "INSERT OR IGNORE INTO theatres (theatre_id, city, name, screens, spec, perk) VALUES (?,?,?,?,?,?)",
                        (f"TH-{uuid.uuid4().hex[:8].upper()}", selected_city, def_name, 4 + (idx % 5), d_spec, d_perk),
                    )
            theatre_rows = [
                dict(r) for r in con.execute("SELECT * FROM theatres WHERE city=? ORDER BY rowid", (selected_city,)).fetchall()
            ]
            total_db_theatres = con.execute("SELECT COUNT(*) FROM theatres").fetchone()[0]

        return render_template(
            "admin/theatres.html",
            selected_city=selected_city,
            theatres=theatre_rows,
            total_db_theatres=total_db_theatres,
        )

    @admin_bp.route("/shows", methods=["GET", "POST"])
    @admin_required
    def shows():
        if request.method == "POST":
            movie_id = request.form.get("movie_id", "").strip()
            movie = mm.get_movie(movie_id)
            if not movie:
                flash("Movie not found.", "warning")
                return redirect(url_for("admin.shows"))
            raw_times = request.form.get("showtimes", "")
            times = [t.strip() for t in raw_times.split(",") if t.strip()]
            if not times:
                flash("Provide at least one showtime.", "danger")
                return redirect(url_for("admin.shows"))
            raw_dates = request.form.get("show_dates", "").strip()
            valid_dates = []
            if raw_dates:
                for d in raw_dates.split(","):
                    ds = d.strip()
                    if not ds:
                        continue
                    try:
                        datetime.strptime(ds, "%Y-%m-%d")
                        valid_dates.append(ds)
                    except ValueError:
                        flash(f"Invalid date format '{ds}'. Use YYYY-MM-DD.", "danger")
                        return redirect(url_for("admin.shows"))
            movie["showtimes"] = times
            movie["show_dates"] = sorted(set(valid_dates))
            with mm.db_conn() as con:
                con.execute("INSERT OR REPLACE INTO movies (movie_id, data) VALUES (?,?)", (movie_id, json.dumps(movie)))
            flash(f"Updated show timings & dates for '{movie['title']}'.", "success")
            return redirect(url_for("admin.shows"))

        q = request.args.get("q", "").strip().lower()
        all_movies = mm.get_movies()
        if q:
            all_movies = [m for m in all_movies if q in m["title"].lower() or q in m["movie_id"].lower()]
        today = datetime.now(mm.IST).date()
        default_dates_str = ", ".join((today + timedelta(days=i)).isoformat() for i in range(6))
        return render_template(
            "admin/shows.html",
            movies=all_movies,
            q=request.args.get("q", "").strip(),
            default_dates_str=default_dates_str,
        )

    @admin_bp.route("/bookings")
    @admin_required
    def bookings():
        status_filter = request.args.get("status", "").strip().upper()
        q = request.args.get("q", "").strip().lower()
        with mm.db_conn() as con:
            rows = con.execute(
                """SELECT b.*, u.name AS customer_name, u.email AS customer_email
                FROM bookings b
                LEFT JOIN users u ON b.user_id = u.user_id
                WHERE b.user_id NOT IN ('SYSTEM_DEMO', 'ADMIN_HOLD')
                ORDER BY b.created_at DESC"""
            ).fetchall()
        all_bookings = [mm._normalize_booking_record(dict(r)) for r in rows]
        for b in all_bookings:
            b["qr_sig"] = mm.booking_qr_signature(b)

        if status_filter in {"CONFIRMED", "CANCELLED"}:
            all_bookings = [b for b in all_bookings if b["status"] == status_filter]
        if q:
            all_bookings = [
                b for b in all_bookings
                if q in b["booking_id"].lower()
                or q in b["movie_title"].lower()
                or q in (b.get("customer_name") or "").lower()
                or q in (b.get("customer_email") or "").lower()
                or q in b["city"].lower()
            ]
        confirmed_view = [b for b in all_bookings if b["status"] == "CONFIRMED"]
        summary = {
            "total_count": len(all_bookings),
            "confirmed_count": len(confirmed_view),
            "cancelled_count": sum(1 for b in all_bookings if b["status"] == "CANCELLED"),
            "ticket_revenue": sum(b["ticket_subtotal"] for b in confirmed_view),
            "snack_revenue": sum(b["snack_subtotal"] for b in confirmed_view),
            "total_revenue": sum(b["total_price"] for b in confirmed_view),
        }
        return render_template(
            "admin/bookings.html",
            bookings=all_bookings,
            summary=summary,
            status_filter=status_filter,
            q=request.args.get("q", "").strip(),
        )

    @admin_bp.route("/bookings/<booking_id>/cancel", methods=["POST"])
    @admin_required
    def cancel_booking(booking_id):
        with mm.db_conn() as con:
            con.execute("BEGIN IMMEDIATE")
            cur = con.execute("UPDATE bookings SET status='CANCELLED' WHERE booking_id=? AND status='CONFIRMED'", (booking_id,))
            if cur.rowcount > 0:
                con.execute("DELETE FROM booked_seats WHERE booking_id=?", (booking_id,))
                flash(f"Cancelled booking {booking_id} and released seats.", "info")
            else:
                flash("Booking could not be cancelled (already cancelled or not found).", "warning")
        return redirect(url_for("admin.bookings"))

    @admin_bp.route("/seats", methods=["GET", "POST"])
    @admin_required
    def seats():
        all_movies = mm.get_movies()
        today_str = datetime.now(mm.IST).date().isoformat()

        movie_id = request.values.get("movie_id") or (all_movies[0]["movie_id"] if all_movies else "")
        movie = mm.get_movie(movie_id) or (all_movies[0] if all_movies else None)
        if not movie:
            flash("No movies available.", "warning")
            return redirect(url_for("admin.dashboard"))

        selected_city = mm.normalize_city(request.values.get("city") or movie["city"])
        if selected_city not in mm.INDIAN_CITIES:
            selected_city = movie["city"]
        city_theatres = mm.get_theatres_for_city(selected_city)
        selected_theatre = request.values.get("theatre") or (city_theatres[0] if city_theatres else "")
        if selected_theatre not in city_theatres and city_theatres:
            selected_theatre = city_theatres[0]
        selected_date = (request.values.get("show_date") or today_str).strip()
        selected_time = request.values.get("show_time") or movie["showtimes"][0]
        if selected_time not in movie["showtimes"]:
            selected_time = movie["showtimes"][0]

        if request.method == "POST":
            action = request.form.get("action", "block")
            chosen_seats = sorted(set(request.form.getlist("seats")))
            if not chosen_seats:
                flash("Select one or more seats first.", "warning")
                return redirect(url_for("admin.seats", movie_id=movie["movie_id"], city=selected_city, theatre=selected_theatre, show_date=selected_date, show_time=selected_time))

            with mm.db_conn() as con:
                con.execute("BEGIN IMMEDIATE")
                if action == "block":
                    hold_id = f"HOLD-{uuid.uuid4().hex[:8].upper()}"
                    blocked_now = 0
                    for code in chosen_seats:
                        cur = con.execute(
                            """INSERT OR IGNORE INTO booked_seats
                            (movie_id, city, theatre, show_date, show_time, seat_code, booking_id)
                            VALUES (?,?,?,?,?,?,?)""",
                            (movie["movie_id"], selected_city, selected_theatre, selected_date, selected_time, code, hold_id),
                        )
                        blocked_now += cur.rowcount
                    if blocked_now:
                        flash(f"Blocked {blocked_now} seat(s) for {movie['title']} ({selected_time}).", "success")
                    else:
                        flash("Selected seats were already booked/blocked.", "info")
                elif action == "release":
                    released = 0
                    for code in chosen_seats:
                        row = con.execute(
                            """SELECT booking_id FROM booked_seats
                            WHERE movie_id=? AND city=? AND theatre=? AND show_date=? AND show_time=? AND seat_code=?""",
                            (movie["movie_id"], selected_city, selected_theatre, selected_date, selected_time, code),
                        ).fetchone()
                        if row:
                            bid = row["booking_id"]
                            con.execute(
                                """DELETE FROM booked_seats
                                WHERE movie_id=? AND city=? AND theatre=? AND show_date=? AND show_time=? AND seat_code=?""",
                                (movie["movie_id"], selected_city, selected_theatre, selected_date, selected_time, code),
                            )
                            # Update bookings JSON if tied to a booking record
                            b_row = con.execute("SELECT seats FROM bookings WHERE booking_id=?", (bid,)).fetchone()
                            if b_row:
                                remaining = [s for s in json.loads(b_row["seats"]) if s != code]
                                if remaining:
                                    con.execute("UPDATE bookings SET seats=? WHERE booking_id=?", (json.dumps(remaining), bid))
                                else:
                                    con.execute("UPDATE bookings SET status='CANCELLED' WHERE booking_id=?", (bid,))
                            released += 1
                    flash(f"Released {released} seat(s) back to Available.", "info")
            return redirect(
                url_for(
                    "admin.seats",
                    movie_id=movie["movie_id"],
                    city=selected_city,
                    theatre=selected_theatre,
                    show_date=selected_date,
                    show_time=selected_time,
                )
            )

        booked_seats = mm.get_booked_seats(movie["movie_id"], selected_city, selected_theatre, selected_date, selected_time)
        return render_template(
            "admin/seats.html",
            movies=all_movies,
            movie=movie,
            seat_rows=mm.SEAT_ROWS,
            seats_per_row=mm.SEATS_PER_ROW,
            selected_city=selected_city,
            city_theatres=city_theatres,
            selected_theatre=selected_theatre,
            selected_date=selected_date,
            selected_time=selected_time,
            booked_seats=booked_seats,
        )

    @admin_bp.route("/snacks", methods=["GET", "POST"])
    @admin_required
    def snacks():
        if request.method == "POST":
            action = request.form.get("action", "add")
            if action == "add":
                name = request.form.get("name", "").strip()
                tag = request.form.get("tag", "Fresh Cinema Snack").strip()
                image_url = request.form.get("image", "").strip()
                try:
                    price = max(1, int(request.form.get("price", 100)))
                except ValueError:
                    flash("Enter a valid snack price.", "danger")
                    return redirect(url_for("admin.snacks"))
                if not name:
                    flash("Snack name is required.", "danger")
                    return redirect(url_for("admin.snacks"))
                sid = f"SN{uuid.uuid4().hex[:4].upper()}"
                uploaded = _save_uploaded_image(
                    request.files.get("image_file"), mm.SNACKS_DIR, "/static/snacks", sid
                )
                image = uploaded or image_url or f"https://placehold.co/400x300/131623/ffffff?text={name.replace(' ', '+')}"
                with mm.db_conn() as con:
                    con.execute(
                        "INSERT INTO snacks (snack_id, name, price, tag, image, active) VALUES (?,?,?,?,?,1)",
                        (sid, name, price, tag, image),
                    )
                flash(f"Added snack '{name}' (₹{price}).", "success")
                return redirect(url_for("admin.snacks"))

            if action == "edit":
                sid = request.form.get("snack_id", "").strip()
                name = request.form.get("name", "").strip()
                tag = request.form.get("tag", "").strip()
                image_url = request.form.get("image", "").strip()
                active = 1 if request.form.get("active") == "1" else 0
                try:
                    price = max(1, int(request.form.get("price", 100)))
                except ValueError:
                    flash("Enter a valid snack price.", "danger")
                    return redirect(url_for("admin.snacks"))
                if sid and name:
                    uploaded = _save_uploaded_image(
                        request.files.get("image_file"), mm.SNACKS_DIR, "/static/snacks", sid
                    )
                    with mm.db_conn() as con:
                        if uploaded:
                            con.execute(
                                "UPDATE snacks SET name=?, price=?, tag=?, image=?, active=? WHERE snack_id=?",
                                (name, price, tag, uploaded, active, sid),
                            )
                        elif image_url:
                            con.execute(
                                "UPDATE snacks SET name=?, price=?, tag=?, image=?, active=? WHERE snack_id=?",
                                (name, price, tag, image_url, active, sid),
                            )
                        else:
                            con.execute(
                                "UPDATE snacks SET name=?, price=?, tag=?, active=? WHERE snack_id=?",
                                (name, price, tag, active, sid),
                            )
                    flash(f"Updated snack '{name}' (₹{price}).", "success")
                return redirect(url_for("admin.snacks"))

            if action == "delete":
                sid = request.form.get("snack_id", "").strip()
                with mm.db_conn() as con:
                    con.execute("DELETE FROM snacks WHERE snack_id=?", (sid,))
                flash(f"Removed snack {sid}.", "info")
                return redirect(url_for("admin.snacks"))

        snacks_list = mm.get_snacks_menu(include_inactive=True)
        return render_template("admin/snacks.html", snacks=snacks_list)

    app.register_blueprint(admin_bp)
