# Movie Magic – India Edition

A Flask-based academic demonstration of an Indian movie discovery and ticket-booking website. It includes account registration/login, Indian and Hollywood movie filters, expanded Indian city selector, theatre directory page, movie details, seat selection, booking confirmation, and booking history. The default local mode uses SQLite. AWS DynamoDB and SNS integrations are optional.

> **Academic/demo use:** movie catalogue, poster placeholders, theatre names, showtimes, and prices are sample data. The city selector covers a broad list of Indian cities, but the theatre directory is not exhaustive or live. It must not be used to sell real tickets.

## 1. Requirements
- Windows 10/11, macOS, or Linux
- Python 3.10 or newer (the project was also prepared with `tzdata` for Windows timezone support)
- Internet connection for Bootstrap CDN assets and any externally hosted poster images
- AWS account only if you choose to test the optional DynamoDB/SNS mode

## 2. Run on Windows (VS Code / PowerShell)
Open the `movie_magic_india` folder in VS Code, then run:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
python app.py
```

If PowerShell blocks virtual-environment activation, either use `cmd.exe` and run `.venv\Scripts\activate.bat`, or skip activation and use `.venv\Scripts\python.exe -m pip install -r requirements.txt` followed by `.venv\Scripts\python.exe app.py`.

Open **http://127.0.0.1:5000** in a browser. Keep the terminal open while testing. Press `Ctrl+C` to stop the server.

### macOS / Linux
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
python app.py
```

## 3. Local database
The default configuration is `USE_DYNAMODB=false`. On first local launch, the app creates `movie_magic.db` and inserts the sample movie catalogue. No AWS credentials are required for SQLite mode. The database file is created in the folder from which the app is launched.

To initialize/reset only the database schema and sample catalogue, run:
```bash
flask --app app init-db
```

## 4. Configuration
The `.env.example` file documents the environment variables. Set them in your shell or IDE launch configuration before starting the app. Do not commit real secrets or AWS credentials. For a local demo, use a unique random `SECRET_KEY` and keep `USE_DYNAMODB=false`.

| Variable | Purpose | Default/demo value |
|---|---|---|
| `SECRET_KEY` | Flask session signing key | Replace with a random secret |
| `USE_DYNAMODB` | Select SQLite or DynamoDB | `false` |
| `AWS_REGION` | AWS region | `ap-south-1` |
| `USERS_TABLE` | DynamoDB users table | `MovieMagicUsers` |
| `MOVIES_TABLE` | DynamoDB movies table | `MovieMagicMovies` |
| `BOOKINGS_TABLE` | DynamoDB bookings table | `MovieMagicBookings` |
| `SNS_TOPIC_ARN` | Optional SNS topic for demo notifications | blank |
| `PORT` | Local web port | `5000` |
| `FLASK_DEBUG` | Flask debug mode | `false` |

## 5. Main features
1. User registration with name, email, Indian mobile number, and password.
2. Login/logout using Werkzeug password hashing.
3. Movie catalogue with title, Indian/Hollywood, city and genre filters.
4. Theatre directory with city selection for Indian cities (multiple theatres per city).
5. Movie detail page with cast, rating, language, city, theatres, showtimes, and ticket price.
6. Seat selection with available and booked seats, plus live total-price calculation.
7. Booking confirmation, printable e-ticket, booking cancellation, and booking history.
8. SQLite local persistence (`movie_magic.db`), with optional DynamoDB/SNS integration.

## 6. Project structure
```text
movie_magic_india/
├── app.py                 # Flask routes, validation, and data access
├── catalog_data.py        # Enriched metadata (cast, year, rating, synopsis)
├── requirements.txt       # Python dependencies
├── .env.example           # Configuration template (no secrets)
├── README.md              # Setup and usage instructions
├── templates/             # Jinja2 HTML pages
│   ├── base.html
│   ├── index.html
│   ├── theatres.html
│   ├── login.html
│   ├── register.html
│   ├── movie.html
│   ├── book.html
│   ├── confirmation.html
│   ├── history.html
│   └── error.html
└── static/                # CSS, JavaScript, and real movie posters
    ├── style.css
    ├── app.js
    └── posters/
```

## 7. Suggested demonstration sequence
1. Open the home page and search/filter the sample movie list.
2. Register a new demo account.
3. Open a movie and review its details.
4. Select a future date, showtime, and one or more seats.
5. Confirm the demo booking.
6. Open **My Bookings** and verify the booking appears.
7. Log out and log back in to demonstrate account persistence.

## 8. Important limitations and responsible use
- This is an academic prototype, not a production ticketing platform. The sample catalogue and posters are placeholders/demo content, not verified live movie data.
- Seat inventory is not locked transactionally. Two users could select the same seat. Do not accept payments or real bookings.
- Payment processing, refunds, cancellations, real theatre/showtime inventory, CSRF protection, rate limiting, and a full privacy/security review are not implemented.
- The optional SNS feature publishes to a configured topic; it is not a customer-specific email service.
- AWS services may incur charges. Use least-privilege IAM permissions and set billing alerts before experimenting.
- The Flask development server is for local demonstration only. Do not deploy it directly to production.

## 9. Troubleshooting
- **`No module named ...`**: activate the project virtual environment and run `pip install -r requirements.txt`.
- **`No time zone found with key Asia/Kolkata`**: run `py -m pip install tzdata` using the same Python interpreter that runs the project.
- **Port 5000 is busy**: set `PORT=5001` before launching, then open `http://127.0.0.1:5001`.
- **Posters or Bootstrap do not load**: check the internet connection; the sample assets are externally hosted.
- **AWS errors**: return to local mode with `USE_DYNAMODB=false` unless AWS credentials, tables, and IAM permissions are configured.

## 10. Academic submission notes
Before submitting, fill in your institution, department, student name, roll number, guide name, and academic year in the accompanying project report. Add your own screenshots from the running application and verify the project on the computer that will be used for the demonstration.


## Larger movie catalogue and posters
This version includes an expanded demo catalogue of Indian and Hollywood titles.
To load poster artwork, create a free TMDB account at https://www.themoviedb.org/
and generate an API Read Access Token at https://www.themoviedb.org/settings/api.
Create a `.env` file from `.env.example` and set `TMDB_READ_ACCESS_TOKEN` to your token.
Install requirements again with `pip install -r requirements.txt`, then restart
the app. Poster lookup requires an internet connection and a valid token.
The catalogue is not every film ever made. Cinema names, showtimes, prices and
seat inventory are demonstration data, not live ticket availability.
