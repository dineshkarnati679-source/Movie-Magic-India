import os, re, io, uuid, json, hmac, hashlib, sqlite3, requests
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from contextlib import contextmanager
from dotenv import load_dotenv
load_dotenv()
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import qrcode
from fpdf import FPDF
from catalog_data import MOVIE_DETAILS

try:
    import boto3
    from boto3.dynamodb.conditions import Key
except ImportError:
    boto3 = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("SQLITE_DB_PATH", os.path.join(BASE_DIR, "movie_magic.db"))
POSTERS_DIR = os.path.join(BASE_DIR, "static", "posters")
SNACKS_DIR = os.path.join(BASE_DIR, "static", "snacks")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@moviemagic.in").strip().lower()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "Admin@1234")

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "change-this-development-secret")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = 8 * 1024 * 1024

IST = ZoneInfo("Asia/Kolkata")
USE_DYNAMODB = os.getenv("USE_DYNAMODB", "false").lower() == "true"
AWS_REGION = os.getenv("AWS_REGION", "ap-south-1")
USERS_TABLE = os.getenv("USERS_TABLE", "MovieMagicUsers")
MOVIES_TABLE = os.getenv("MOVIES_TABLE", "MovieMagicMovies")
BOOKINGS_TABLE = os.getenv("BOOKINGS_TABLE", "MovieMagicBookings")
SNS_TOPIC_ARN = os.getenv("SNS_TOPIC_ARN", "")

INDIAN_CITIES = sorted(set("""Agartala Agra Ahmedabad Aizawl Ajmer Akola Aligarh Allahabad Amravati Amritsar Anand Asansol Aurangabad Bengaluru Belagavi Berhampur Bhilai Bhopal Bhubaneswar Bikaner Bilaspur Bokaro Chandigarh Chennai Coimbatore Cuttack Dehradun Delhi Dhanbad Dharamshala Dibrugarh Durgapur Erode Faridabad Gandhinagar Gangtok Gaya Ghaziabad Gorakhpur Greater Noida Guntur Gurugram Guwahati Gwalior Hubballi Hyderabad Imphal Indore Jabalpur Jaipur Jalandhar Jammu Jamnagar Jamshedpur Jhansi Jodhpur Kadapa Kakinada Kannur Kanpur Karimnagar Karnal Kochi Kolhapur Kolkata Kollam Kota Kozhikode Kurnool Lucknow Ludhiana Madurai Mangaluru Meerut Mumbai Mysuru Nagpur Nanded Nashik Nellore Noida Palakkad Panaji Patna Prayagraj Puducherry Pune Raipur Rajahmundry Rajkot Ranchi Rourkela Salem Sangli Shillong Shimla Siliguri Solapur Srinagar Surat Thane Thanjavur Thiruvananthapuram Thrissur Tiruchirappalli Tirupati Tiruppur Udaipur Ujjain Vadodara Varanasi Vellore Vijayawada Visakhapatnam Warangal""".split()))

GENRES = ["Action", "Adventure", "Animation", "Comedy", "Crime", "Drama", "Fantasy", "Horror", "Romance", "Sci-Fi", "Thriller"]
LANGUAGES = ["Hindi", "Telugu", "Tamil", "Kannada", "Malayalam", "English"]
INDUSTRIES = ["Bollywood", "Tollywood", "Hollywood", "Kollywood", "Sandalwood", "Malayalam"]
SEAT_ROWS = "ABCDEFGHIJ"
SEATS_PER_ROW = 10
SAMPLE_SEAT_PRICE = 180

SNACKS_MENU = [
    {"snack_id": "SN01", "name": "Regular Popcorn", "price": 120, "tag": "Salted Butter Classic", "image": "/static/snacks/SN01.jpg"},
    {"snack_id": "SN02", "name": "Large Popcorn", "price": 200, "tag": "Jumbo Caramel & Butter", "image": "/static/snacks/SN02.jpg"},
    {"snack_id": "SN03", "name": "Coke", "price": 80, "tag": "Chilled Fountain Drink", "image": "/static/snacks/SN03.jpg"},
    {"snack_id": "SN04", "name": "Nachos", "price": 150, "tag": "Crispy Tortilla & Cheese", "image": "/static/snacks/SN04.jpg"},
    {"snack_id": "SN05", "name": "Hot Dog", "price": 180, "tag": "Classic Mustard & Bun", "image": "/static/snacks/SN05.jpg"},
    {"snack_id": "SN06", "name": "Pizza", "price": 220, "tag": "Oven-Fresh Cheese Slice", "image": "/static/snacks/SN06.jpg"},
    {"snack_id": "SN07", "name": "Popcorn and Coke Combo", "price": 250, "tag": "Best Value Saver Combo", "image": "/static/snacks/SN07.jpg"},
    {"snack_id": "SN08", "name": "French Fries", "price": 130, "tag": "Golden Crispy Fries", "image": "/static/snacks/SN08.jpg"},
]
SNACKS_BY_ID = {s["snack_id"]: s for s in SNACKS_MENU}

class SeatConflictError(Exception):
    """Raised when one or more requested seats are already booked for the show."""
    def __init__(self, seats):
        self.seats = sorted(seats)
        super().__init__(f"Seat(s) {', '.join(self.seats)} are already booked.")

SAMPLE_MOVIES = [
    {"movie_id":"IN001","title":"RRR","genre":"Action","language":"Telugu","industry":"Indian","description":"Indian action drama directed by S. S. Rajamouli.","poster":"/static/posters/IN001.jpg","city":"Hyderabad","theatre":"AMB Cinemas","showtimes":["10:30 AM","2:15 PM","6:45 PM","9:45 PM"],"price":180},
    {"movie_id":"IN002","title":"Jawan","genre":"Action","language":"Hindi","industry":"Indian","description":"Hindi-language action thriller.","poster":"/static/posters/IN002.jpg","city":"Mumbai","theatre":"PVR ICON Phoenix","showtimes":["11:00 AM","3:30 PM","8:00 PM"],"price":220},
    {"movie_id":"IN003","title":"Kalki 2898 AD","genre":"Sci-Fi","language":"Telugu","industry":"Indian","description":"Indian science-fiction action film.","poster":"/static/posters/IN003.jpg","city":"Hyderabad","theatre":"Prasads Multiplex","showtimes":["9:45 AM","1:00 PM","7:15 PM","10:15 PM"],"price":200},
    {"movie_id":"IN004","title":"Pushpa 2: The Rule","genre":"Action","language":"Telugu","industry":"Indian","description":"Indian action drama.","poster":"/static/posters/IN004.jpg","city":"Vijayawada","theatre":"PVR Ripples Mall","showtimes":["10:00 AM","4:00 PM","9:00 PM"],"price":180},
    {"movie_id":"IN005","title":"Dangal","genre":"Drama","language":"Hindi","industry":"Indian","description":"Indian sports drama.","poster":"/static/posters/IN005.jpg","city":"Delhi","theatre":"PVR Select Citywalk","showtimes":["10:15 AM","2:45 PM","6:30 PM"],"price":160},
    {"movie_id":"IN006","title":"Baahubali 2: The Conclusion","genre":"Action","language":"Telugu","industry":"Indian","description":"Indian epic action film.","poster":"/static/posters/IN006.jpg","city":"Chennai","theatre":"Sathyam Cinemas","showtimes":["11:30 AM","3:15 PM","8:15 PM"],"price":190},
    {"movie_id":"HW001","title":"Avengers: Endgame","genre":"Action","language":"English","industry":"Hollywood","description":"Marvel superhero ensemble film.","poster":"/static/posters/HW001.jpg","city":"Hyderabad","theatre":"PVR INOX Next Galleria","showtimes":["10:00 AM","2:00 PM","7:00 PM"],"price":250},
    {"movie_id":"HW002","title":"Avatar: The Way of Water","genre":"Sci-Fi","language":"English","industry":"Hollywood","description":"Science-fiction adventure film.","poster":"/static/posters/HW002.jpg","city":"Bengaluru","theatre":"PVR INOX Orion Mall","showtimes":["11:00 AM","3:00 PM","8:00 PM"],"price":280},
    {"movie_id":"HW003","title":"Spider-Man: No Way Home","genre":"Action","language":"English","industry":"Hollywood","description":"Superhero action film.","poster":"/static/posters/HW003.jpg","city":"Mumbai","theatre":"INOX Megaplex","showtimes":["9:30 AM","1:30 PM","6:30 PM"],"price":240},
    {"movie_id":"HW004","title":"Oppenheimer","genre":"Drama","language":"English","industry":"Hollywood","description":"Historical thriller directed by Christopher Nolan.","poster":"/static/posters/HW004.jpg","city":"Pune","theatre":"PVR Pavilion Mall","showtimes":["10:30 AM","4:30 PM","9:00 PM"],"price":260},
    {"movie_id":"HW005","title":"Inside Out 2","genre":"Animation","language":"English","industry":"Hollywood","description":"Animated comedy-drama film.","poster":"/static/posters/HW005.jpg","city":"Chennai","theatre":"Luxe Cinemas","showtimes":["10:00 AM","1:00 PM","5:00 PM"],"price":200},
    {"movie_id":"HW006","title":"The Batman","genre":"Action","language":"English","industry":"Hollywood","description":"Superhero crime thriller.","poster":"/static/posters/HW006.jpg","city":"Kolkata","theatre":"INOX South City","showtimes":["11:00 AM","3:30 PM","8:30 PM"],"price":230}
]


# Additional catalogue titles; enriched with local posters and metadata.
SAMPLE_MOVIES.extend([{'movie_id': 'IN007', 'title': 'Salaar: Part 1 – Ceasefire', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 210}, {'movie_id': 'IN008', 'title': 'Devara: Part 1', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 220}, {'movie_id': 'IN009', 'title': 'Hanuman', 'genre': 'Fantasy', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Vijayawada', 'theatre': 'PVR Ripples Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180}, {'movie_id': 'IN010', 'title': 'Sita Ramam', 'genre': 'Romance', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170}, {'movie_id': 'IN011', 'title': 'Arjun Reddy', 'genre': 'Drama', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160}, {'movie_id': 'IN012', 'title': 'Jersey', 'genre': 'Drama', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Vijayawada', 'theatre': 'INOX LEPL Icon', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160}, {'movie_id': 'IN013', 'title': 'Ala Vaikunthapurramuloo', 'genre': 'Comedy', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180}, {'movie_id': 'IN014', 'title': 'Eega', 'genre': 'Fantasy', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Sathyam Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 150}, {'movie_id': 'IN015', 'title': 'Magadheera', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Prasads Multiplex', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160}, {'movie_id': 'IN016', 'title': 'Maharaja', 'genre': 'Thriller', 'language': 'Tamil', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Sathyam Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190}, {'movie_id': 'IN017', 'title': 'Leo', 'genre': 'Action', 'language': 'Tamil', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Luxe Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 210}, {'movie_id': 'IN018', 'title': 'Vikram', 'genre': 'Action', 'language': 'Tamil', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'PVR Palazzo', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190}, {'movie_id': 'IN019', 'title': 'Jailer', 'genre': 'Action', 'language': 'Tamil', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Rohini Silver Screens', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190}, {'movie_id': 'IN020', 'title': 'Ponniyin Selvan: I', 'genre': 'Adventure', 'language': 'Tamil', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Sathyam Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 200}, {'movie_id': 'IN021', 'title': 'K.G.F: Chapter 2', 'genre': 'Action', 'language': 'Kannada', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Bengaluru', 'theatre': 'PVR INOX Orion Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 200}, {'movie_id': 'IN022', 'title': 'Kantara', 'genre': 'Thriller', 'language': 'Kannada', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Bengaluru', 'theatre': 'PVR Vega City', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180}, {'movie_id': 'IN023', 'title': '777 Charlie', 'genre': 'Drama', 'language': 'Kannada', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Bengaluru', 'theatre': 'INOX Garuda Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170}, {'movie_id': 'IN024', 'title': 'Kirik Party', 'genre': 'Comedy', 'language': 'Kannada', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Bengaluru', 'theatre': 'Urvashi Cinema', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 150}, {'movie_id': 'IN025', 'title': 'Pathaan', 'genre': 'Action', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'PVR ICON Phoenix', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 220}, {'movie_id': 'IN026', 'title': 'Jab We Met', 'genre': 'Romance', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Delhi', 'theatre': 'PVR Select Citywalk', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160}, {'movie_id': 'IN027', 'title': '3 Idiots', 'genre': 'Comedy', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'Metro INOX', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170}, {'movie_id': 'IN028', 'title': 'PK', 'genre': 'Comedy', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Delhi', 'theatre': 'INOX Nehru Place', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160}, {'movie_id': 'IN029', 'title': 'Chhaava', 'genre': 'Drama', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'PVR Juhu', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 220}, {'movie_id': 'IN030', 'title': 'Stree 2', 'genre': 'Horror', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Pune', 'theatre': 'PVR Phoenix Marketcity', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190}, {'movie_id': 'IN031', 'title': 'Brahmastra: Part One – Shiva', 'genre': 'Fantasy', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'INOX Megaplex', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 200}, {'movie_id': 'IN032', 'title': 'Drishyam 2', 'genre': 'Thriller', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Delhi', 'theatre': 'Cinepolis DLF Avenue', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180}, {'movie_id': 'IN033', 'title': 'Bajrangi Bhaijaan', 'genre': 'Drama', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Jaipur', 'theatre': 'PVR INOX', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170}, {'movie_id': 'IN034', 'title': 'War', 'genre': 'Action', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'Cinepolis Andheri', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190}, {'movie_id': 'IN035', 'title': 'Krrish 3', 'genre': 'Sci-Fi', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Delhi', 'theatre': 'PVR Vegas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180}, {'movie_id': 'IN036', 'title': 'Premalu', 'genre': 'Romance', 'language': 'Malayalam', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Kochi', 'theatre': 'PVR INOX', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170}, {'movie_id': 'IN037', 'title': 'Manjummel Boys', 'genre': 'Thriller', 'language': 'Malayalam', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Kochi', 'theatre': 'Cinepolis', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180}, {'movie_id': 'IN038', 'title': 'Aavesham', 'genre': 'Comedy', 'language': 'Malayalam', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Kochi', 'theatre': 'INOX', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180}, {'movie_id': 'IN039', 'title': 'Drishyam', 'genre': 'Thriller', 'language': 'Malayalam', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Kochi', 'theatre': 'Miraj Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160}, {'movie_id': 'HW007', 'title': 'The Avengers', 'genre': 'Action', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 240}, {'movie_id': 'HW008', 'title': 'Avengers: Infinity War', 'genre': 'Action', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'PVR ICON Phoenix', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 250}, {'movie_id': 'HW009', 'title': 'Spider-Man: Across the Spider-Verse', 'genre': 'Animation', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Bengaluru', 'theatre': 'PVR Forum Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 220}, {'movie_id': 'HW010', 'title': 'The Dark Knight', 'genre': 'Action', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Delhi', 'theatre': 'PVR Select Citywalk', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 220}, {'movie_id': 'HW011', 'title': 'Inception', 'genre': 'Sci-Fi', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Pune', 'theatre': 'PVR Pavilion Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 220}, {'movie_id': 'HW012', 'title': 'Interstellar', 'genre': 'Sci-Fi', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Prasads Multiplex', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 230}, {'movie_id': 'HW013', 'title': 'Dune: Part Two', 'genre': 'Sci-Fi', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Luxe Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 260}, {'movie_id': 'HW014', 'title': 'The Lord of the Rings: The Return of the King', 'genre': 'Fantasy', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Kolkata', 'theatre': 'INOX South City', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 240}, {'movie_id': 'HW015', 'title': 'Jurassic Park', 'genre': 'Adventure', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'Metro INOX', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 200}, {'movie_id': 'HW016', 'title': 'Top Gun: Maverick', 'genre': 'Action', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Delhi', 'theatre': 'PVR Vegas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 230}, {'movie_id': 'HW017', 'title': 'Titanic', 'genre': 'Romance', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Pune', 'theatre': 'INOX Bund Garden', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 200}, {'movie_id': 'HW018', 'title': 'The Lion King', 'genre': 'Animation', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Bengaluru', 'theatre': 'Cinepolis Royal Meenakshi Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190}, {'movie_id': 'HW019', 'title': 'Toy Story', 'genre': 'Animation', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'PVR Palazzo', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180}, {'movie_id': 'HW020', 'title': 'Coco', 'genre': 'Animation', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180}, {'movie_id': 'HW021', 'title': 'The Super Mario Bros. Movie', 'genre': 'Animation', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'Cinepolis Andheri', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 200}, {'movie_id': 'HW022', 'title': 'Mission: Impossible – Dead Reckoning', 'genre': 'Action', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Delhi', 'theatre': 'Cinepolis DLF Avenue', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 240}, {'movie_id': 'HW023', 'title': 'John Wick: Chapter 4', 'genre': 'Action', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Pune', 'theatre': 'Cinepolis Westend Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 230}, {'movie_id': 'HW024', 'title': 'The Conjuring', 'genre': 'Horror', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Kolkata', 'theatre': 'PVR Mani Square', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190}, {'movie_id': 'HW025', 'title': 'A Quiet Place', 'genre': 'Horror', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Escape Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190}, {'movie_id': 'HW026', 'title': 'The Shawshank Redemption', 'genre': 'Drama', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Bengaluru', 'theatre': 'INOX Mantri Square', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180}, {'movie_id': 'HW027', 'title': 'The Godfather', 'genre': 'Crime', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'Regal Cinema', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190}, {'movie_id': 'HW028', 'title': 'Deadpool & Wolverine', 'genre': 'Action', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'INOX GVK One', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 260}, {'movie_id': 'HW029', 'title': 'Guardians of the Galaxy Vol. 3', 'genre': 'Sci-Fi', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Pune', 'theatre': 'City Pride Kothrud', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 230}, {'movie_id': 'HW030', 'title': 'Black Panther', 'genre': 'Action', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Delhi', 'theatre': 'INOX Nehru Place', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 220}, {'movie_id': 'HW031', 'title': 'The Incredibles', 'genre': 'Animation', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'PVR Ampa Skywalk', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180}, {'movie_id': 'HW032', 'title': 'Wonka', 'genre': 'Fantasy', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Kolkata', 'theatre': 'Cinepolis Acropolis', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 200},
    {'movie_id': 'IN040', 'title': 'Aravinda Sametha Veera Raghava', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:15 PM', '6:30 PM', '9:45 PM'], 'price': 190},
    {'movie_id': 'IN041', 'title': 'Janatha Garage', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Prasads Multiplex', 'showtimes': ['10:00 AM', '1:45 PM', '6:00 PM', '9:30 PM'], 'price': 180},
    {'movie_id': 'IN042', 'title': 'Temper', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Vijayawada', 'theatre': 'PVR Ripples Mall', 'showtimes': ['11:00 AM', '2:30 PM', '6:45 PM', '9:45 PM'], 'price': 170},
    {'movie_id': 'IN043', 'title': 'Nannaku Prematho', 'genre': 'Thriller', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180},
    {'movie_id': 'IN044', 'title': 'Jai Lava Kusa', 'genre': 'Drama', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Visakhapatnam', 'theatre': 'INOX CMR Central', 'showtimes': ['10:15 AM', '2:00 PM', '6:15 PM', '9:30 PM'], 'price': 170},
    {'movie_id': 'IN045', 'title': 'Simhadri', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Sudarshan 35mm', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 150},
    {'movie_id': 'IN046', 'title': 'Yamadonga', 'genre': 'Fantasy', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Bramaramba Cinema', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 150},
    {'movie_id': 'IN047', 'title': 'Adhurs', 'genre': 'Comedy', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160},
    {'movie_id': 'IN048', 'title': 'Baahubali: The Beginning', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Prasads Multiplex', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190},
    {'movie_id': 'IN049', 'title': 'Pushpa: The Rise', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Vijayawada', 'theatre': 'INOX LEPL Icon', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180},
    {'movie_id': 'IN050', 'title': 'Pokiri', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Sudarshan 35mm', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 150},
    {'movie_id': 'IN051', 'title': 'Athadu', 'genre': 'Thriller', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160},
    {'movie_id': 'IN052', 'title': 'Rangasthalam', 'genre': 'Drama', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Visakhapatnam', 'theatre': 'Jagadamba Theatre', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180},
    {'movie_id': 'IN053', 'title': 'Hi Nanna', 'genre': 'Romance', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'PVR INOX Next Galleria', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180},
    {'movie_id': 'IN054', 'title': 'Mahanati', 'genre': 'Drama', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170},
    {'movie_id': 'IN055', 'title': 'Gabbar Singh', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Sudarshan 35mm', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170},
    {'movie_id': 'IN056', 'title': 'Attarintiki Daredi', 'genre': 'Comedy', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170},
    {'movie_id': 'IN057', 'title': 'Khaidi No. 150', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Vijayawada', 'theatre': 'PVR Ripples Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180},
    {'movie_id': 'IN058', 'title': 'Sye Raa Narasimha Reddy', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Prasads Multiplex', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 200},
    {'movie_id': 'IN059', 'title': 'Akhanda', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Vijayawada', 'theatre': 'INOX LEPL Icon', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180},
    {'movie_id': 'IN060', 'title': 'Legend', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Guntur', 'theatre': 'PVR Guntur', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160},
    {'movie_id': 'IN061', 'title': 'Mirchi', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160},
    {'movie_id': 'IN062', 'title': 'Darling', 'genre': 'Romance', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Prasads Multiplex', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 150},
    {'movie_id': 'IN063', 'title': 'Srimanthudu', 'genre': 'Drama', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170},
    {'movie_id': 'IN064', 'title': 'Bharat Ane Nenu', 'genre': 'Drama', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Vijayawada', 'theatre': 'PVR Ripples Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180},
    {'movie_id': 'IN065', 'title': 'Dhruva', 'genre': 'Thriller', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170},
    {'movie_id': 'IN066', 'title': 'Race Gurram', 'genre': 'Comedy', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Sudarshan 35mm', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160},
    {'movie_id': 'IN067', 'title': 'Julayi', 'genre': 'Comedy', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Visakhapatnam', 'theatre': 'INOX CMR Central', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160},
    {'movie_id': 'IN068', 'title': 'Dasara', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190},
    {'movie_id': 'IN069', 'title': 'Geetha Govindam', 'genre': 'Romance', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'PVR INOX Next Galleria', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170},
    {'movie_id': 'IN070', 'title': 'Vikramarkudu', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Bramaramba Cinema', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 150},
    {'movie_id': 'IN071', 'title': 'F2: Fun and Frustration', 'genre': 'Comedy', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Visakhapatnam', 'theatre': 'Jagadamba Theatre', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170},
    {'movie_id': 'IN072', 'title': 'Manam', 'genre': 'Drama', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 160},
    {'movie_id': 'IN073', 'title': 'Animal', 'genre': 'Action', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'PVR ICON Phoenix', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 240},
    {'movie_id': 'IN074', 'title': 'K.G.F: Chapter 1', 'genre': 'Action', 'language': 'Kannada', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Bengaluru', 'theatre': 'PVR INOX Orion Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190},
    {'movie_id': 'IN075', 'title': 'Master', 'genre': 'Action', 'language': 'Tamil', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Sathyam Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 200},
    {'movie_id': 'IN076', 'title': 'Soorarai Pottru', 'genre': 'Drama', 'language': 'Tamil', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Luxe Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180},
    {'movie_id': 'IN077', 'title': 'Asuran', 'genre': 'Action', 'language': 'Tamil', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Rohini Silver Screens', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 180},
    {'movie_id': 'IN078', 'title': 'Mankatha', 'genre': 'Thriller', 'language': 'Tamil', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'PVR Palazzo', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 170},
    {'movie_id': 'IN079', 'title': 'They Call Him OG', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:00 AM', '1:45 PM', '6:15 PM', '9:45 PM'], 'price': 220},
    {'movie_id': 'IN080', 'title': 'The Raja Saab', 'genre': 'Horror', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Prasads Multiplex', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:45 PM'], 'price': 230},
    {'movie_id': 'IN081', 'title': 'HIT: The Third Case', 'genre': 'Thriller', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'PVR INOX Next Galleria', 'showtimes': ['10:30 AM', '2:15 PM', '6:30 PM', '9:30 PM'], 'price': 200},
    {'movie_id': 'IN082', 'title': 'Kuberaa', 'genre': 'Thriller', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['11:00 AM', '2:45 PM', '6:45 PM', '9:45 PM'], 'price': 200},
    {'movie_id': 'IN083', 'title': 'Game Changer', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Vijayawada', 'theatre': 'PVR Ripples Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 210},
    {'movie_id': 'IN084', 'title': 'Sankranthiki Vasthunam', 'genre': 'Comedy', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 190},
    {'movie_id': 'IN085', 'title': 'Daaku Maharaaj', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Vijayawada', 'theatre': 'INOX LEPL Icon', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 200},
    {'movie_id': 'IN086', 'title': 'Mirai', 'genre': 'Fantasy', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Prasads Multiplex', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 210},
    {'movie_id': 'IN087', 'title': 'Peddi', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Visakhapatnam', 'theatre': 'INOX CMR Central', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:45 PM'], 'price': 220},
    {'movie_id': 'IN088', 'title': 'Ustaad Bhagat Singh', 'genre': 'Action', 'language': 'Telugu', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Sudarshan 35mm', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:45 PM'], 'price': 220},
    {'movie_id': 'IN089', 'title': 'Dhurandhar', 'genre': 'Action', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'PVR ICON Phoenix', 'showtimes': ['10:30 AM', '2:30 PM', '6:45 PM', '10:00 PM'], 'price': 250},
    {'movie_id': 'IN090', 'title': 'Border 2', 'genre': 'Drama', 'language': 'Hindi', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Delhi', 'theatre': 'PVR Select Citywalk', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 240},
    {'movie_id': 'IN091', 'title': 'Toxic', 'genre': 'Action', 'language': 'Kannada', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Bengaluru', 'theatre': 'PVR INOX Orion Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:45 PM'], 'price': 240},
    {'movie_id': 'IN092', 'title': 'Jana Nayagan', 'genre': 'Action', 'language': 'Tamil', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Sathyam Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:45 PM'], 'price': 230},
    {'movie_id': 'IN093', 'title': 'Jailer 2', 'genre': 'Action', 'language': 'Tamil', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Luxe Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:45 PM'], 'price': 230},
    {'movie_id': 'IN094', 'title': 'Kantara: A Legend - Chapter 1', 'genre': 'Thriller', 'language': 'Kannada', 'industry': 'Indian', 'description': '', 'poster': '', 'city': 'Bengaluru', 'theatre': 'PVR Vega City', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 220},
    {'movie_id': 'HW033', 'title': 'Avatar: Fire and Ash', 'genre': 'Sci-Fi', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'Prasads Multiplex', 'showtimes': ['10:00 AM', '2:00 PM', '6:30 PM', '10:00 PM'], 'price': 300},
    {'movie_id': 'HW034', 'title': 'Superman', 'genre': 'Action', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'INOX Megaplex', 'showtimes': ['10:30 AM', '2:15 PM', '6:30 PM', '9:30 PM'], 'price': 260},
    {'movie_id': 'HW035', 'title': 'Jurassic World Rebirth', 'genre': 'Adventure', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Bengaluru', 'theatre': 'PVR Forum Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 260},
    {'movie_id': 'HW036', 'title': 'Zootopia 2', 'genre': 'Animation', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Delhi', 'theatre': 'PVR Select Citywalk', 'showtimes': ['10:00 AM', '1:15 PM', '4:30 PM', '7:45 PM'], 'price': 220},
    {'movie_id': 'HW037', 'title': 'The Odyssey', 'genre': 'Adventure', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Mumbai', 'theatre': 'PVR ICON Phoenix', 'showtimes': ['10:00 AM', '2:00 PM', '6:15 PM', '9:45 PM'], 'price': 320},
    {'movie_id': 'HW038', 'title': 'Spider-Man: Brand New Day', 'genre': 'Action', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Hyderabad', 'theatre': 'AMB Cinemas', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:45 PM'], 'price': 280},
    {'movie_id': 'HW039', 'title': 'Project Hail Mary', 'genre': 'Sci-Fi', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Bengaluru', 'theatre': 'PVR INOX Orion Mall', 'showtimes': ['10:30 AM', '2:30 PM', '6:30 PM', '9:30 PM'], 'price': 270},
    {'movie_id': 'HW040', 'title': 'Toy Story 5', 'genre': 'Animation', 'language': 'English', 'industry': 'Hollywood', 'description': '', 'poster': '', 'city': 'Chennai', 'theatre': 'Luxe Cinemas', 'showtimes': ['10:00 AM', '1:15 PM', '4:30 PM', '7:30 PM'], 'price': 220},
])

# Enrich every movie with verified real poster path and rich metadata
for _m in SAMPLE_MOVIES:
    _mid = _m["movie_id"]
    _m["poster"] = f"/static/posters/{_mid}.jpg"
    _extra = MOVIE_DETAILS.get(_mid, {})
    for _k, _v in _extra.items():
        _m[_k] = _v

# Directory examples only. These are not a complete or live feed of every cinema.
THEATRE_DIRECTORY = {
    'Hyderabad': ['AMB Cinemas', 'Prasads Multiplex', 'PVR INOX Next Galleria', 'PVR Cinemas Irrum Manzil', 'Asian Cinemas M Cube', 'Asian Cineplanet', 'Cinepolis DSL Virtue Mall', 'INOX GVK One', 'Sudarshan 35mm', 'Vimal 70mm', 'Mallikarjuna Cinema', 'Bramaramba Cinema', 'Shree Ramana 70mm'],
    'Bengaluru': ['PVR INOX Orion Mall', 'PVR Vega City', 'PVR Forum Mall', 'Cinepolis Royal Meenakshi Mall', 'INOX Garuda Mall', 'INOX Mantri Square', 'Urvashi Cinema', 'Rex Theatre', 'Sandalwood Cinemas'],
    'Chennai': ['Luxe Cinemas', 'Sathyam Cinemas', 'PVR Palazzo', 'PVR Ampa Skywalk', 'AGS Cinemas Villivakkam', 'AGS Cinemas T Nagar', 'Rohini Silver Screens', 'INOX National', 'Devi Cineplex', 'Escape Cinemas'],
    'Mumbai': ['PVR ICON Phoenix', 'PVR Juhu', 'INOX Megaplex', 'Cinepolis Andheri', 'Metro INOX', 'Gaiety Galaxy', 'Maratha Mandir', 'Regal Cinema', 'Maison PVR'],
    'Delhi': ['PVR Select Citywalk', 'PVR Vegas', 'INOX Nehru Place', 'Cinepolis DLF Avenue', 'Delite Cinema', 'M2K Cinemas'],
    'Kolkata': ['INOX South City', 'PVR Mani Square', 'Cinepolis Acropolis', 'Nandan', 'Priya Cinema', 'Roxy Cinema', 'Navina Cinema'],
    'Pune': ['PVR Pavilion Mall', 'PVR Phoenix Marketcity', 'INOX Bund Garden', 'Cinepolis Westend Mall', 'City Pride Kothrud', 'City Pride Satara Road', 'Alka Talkies'],
    'Vijayawada': ['PVR Ripples Mall', 'INOX LEPL Icon', 'Capital Cinemas', 'Raj Yuvraj Theatre', 'Apsara Theatre', 'Swarna Palace'],
    'Visakhapatnam': ['INOX CMR Central', 'INOX Varun Beach', 'PVR INOX Chitralaya', 'Sangam Sarat', 'Jagadamba Theatre', 'Melody Theatre'],
    'Ahmedabad': ['PVR Acropolis Mall', 'INOX Himalaya Mall', 'Cinepolis Alpha One', 'Miraj Cinemas', 'City Gold Cinema', 'Wide Angle Multiplex'],
    'Jaipur': ['PVR Mall of Jaipur', 'INOX GT Central', 'Cinepolis World Trade Park', 'Raj Mandir Cinema', 'Miraj Bioscope', 'City Pulse Multiplex'],
    'Kochi': ['PVR Lulu Mall', 'INOX Sobha City', 'Cinepolis Centre Square', 'Miraj Cinemas', 'Shenoys Theatre', 'Vanitha Cineplex'],
    'Coimbatore': ['PVR Brookefields', 'INOX Prozone Mall', 'Cinepolis Fun Republic', 'KG Cinemas', 'Miraj Cinemas', 'Broadway Cinemas'],
    'Lucknow': ['PVR Phoenix Palassio', 'INOX Riverside Mall', 'Cinepolis One Awadh', 'Wave Cinemas', 'Miraj Cinemas', 'Novelty Lalbagh'],
    'Nagpur': ['PVR Empress Mall', 'INOX Jaswant Tuli', 'Cinepolis VR Nagpur', 'Smruti Cinema', 'Miraj Cinemas', 'Liberty Talkies'],
    'Surat': ['PVR RahulRaj Mall', 'INOX VR Surat', 'Cinepolis Imperial Square', 'Rajhans Multiplex', 'Miraj Cinemas', 'Valentine Multiplex'],
    'Indore': ['PVR Treasure Island', 'INOX C21 Mall', 'Cinepolis Phoenix Citadel', 'Miraj Cinemas', 'Velocity III', 'Kastur Talkies'],
    'Bhopal': ['PVR Aura Mall', 'INOX DB City', 'Cinepolis Ashima Mall', 'Miraj Cinemas', 'Bharat Talkies', 'Alpana Cineplex'],
    'Guwahati': ['PVR City Centre', 'INOX Aurus Mall', 'Cinepolis Central Mall', 'Anuradha Cineplex', 'Gold Cinema', 'Kelvin Cinema'],
    'Patna': ['PVR P&M Mall', 'INOX City Centre', 'Cinepolis P&M Mall', 'Mona Cinema', 'Regent Fun Cinema', 'Elphinstone Picture Palace'],
    'Raipur': ['PVR Magneto Mall', 'INOX Ambuja City Centre', 'Cinepolis Colors Mall', 'Miraj Cinemas', 'Prabhat Talkies', 'Shyam Multiplex'],
    'Mysuru': ['PVR Garuda Mall', 'INOX Mall of Mysore', 'DRC Cinemas', 'Sangam Theatre', 'Gayathri Talkies', 'Woodlands Theatre'],
    'Tirupati': ['PVR Tirupati', 'INOX PGR Mall', 'Cinepolis Tirupati', 'Sandhya Theatre', 'Pratap Theatre', 'Jayasyam Multiplex'],
    'Warangal': ['PVR Warangal', 'Asian Sridevi Multiplex', 'Gemini Theatre', 'Radhika Theatre', 'Amrutha Theatre', 'Miraj Cinemas'],
    'Guntur': ['PVR Guntur', 'INOX Phoenix Mall', 'Cinepolis Guntur', 'Hollywood Bollywood Multiplex', 'Harihara Mahal', 'Mythri Multiplex'],
    'Rajahmundry': ['PVR Rajahmundry', 'INOX Swarna Mall', 'Geetha Apsara', 'Rambha Urvashi', 'Miraj Cinemas', 'Sri Krishna Theatre'],
    'Nellore': ['PVR Nellore', 'MGB Felicity Mall Multiplex', 'Siri Multiplex', 'Leela Mahal', 'Narthaki Theatre', 'Archana Complex'],
    'Kurnool': ['PVR Kurnool', 'SV Cine Square', 'Anand Multiplex', 'Victory Theatre', 'Miraj Cinemas', 'Navarang Theatre'],
    'Karimnagar': ['Asian Sai Multiplex', 'Mamatha Theatre', 'Tirumala Theatre', 'Venkateswara Multiplex', 'Miraj Cinemas', 'Pratima Multiplex'],
}

THEATRE_FEATURES_POOL = [
    ("4K Laser · Dolby Atmos", "Recliner Seats · M-Ticket"),
    ("Dolby 7.1 · IMAX Experience", "Gourmet Food Court · Parking"),
    ("2K Projection · Dolby Atmos", "Couple Loungers · M-Ticket"),
    ("3D Ready · Plush Seating", "Express Entry · Snacks Bar"),
]

def get_theatres_for_city(city):
    if not USE_DYNAMODB:
        try:
            with db_conn() as con:
                rows = con.execute("SELECT name FROM theatres WHERE city=? ORDER BY rowid", (city,)).fetchall()
            if rows:
                return [r["name"] for r in rows]
        except Exception:
            pass
    if city in THEATRE_DIRECTORY:
        return THEATRE_DIRECTORY[city]
    clean_city = city if city in INDIAN_CITIES else "City Centre"
    return [
        f"PVR INOX {clean_city}",
        f"Cinepolis {clean_city}",
        f"INOX {clean_city} Central",
        f"Miraj Cinemas {clean_city}",
        f"City Gold Multiplex {clean_city}",
    ]

def get_theatre_cards(city):
    if not USE_DYNAMODB:
        try:
            with db_conn() as con:
                rows = con.execute(
                    "SELECT theatre_id, city, name, screens, spec, perk FROM theatres WHERE city=? ORDER BY rowid",
                    (city,),
                ).fetchall()
            if rows:
                return [dict(r) for r in rows]
        except Exception:
            pass
    names = get_theatres_for_city(city)
    cards = []
    for idx, name in enumerate(names):
        spec, perk = THEATRE_FEATURES_POOL[idx % len(THEATRE_FEATURES_POOL)]
        cards.append({
            "theatre_id": f"DEF-{idx}",
            "name": name,
            "city": city,
            "spec": spec,
            "perk": perk,
            "screens": 4 + (idx % 5),
        })
    return cards

def get_snacks_menu(include_inactive=False):
    if USE_DYNAMODB:
        return SNACKS_MENU
    try:
        with db_conn() as con:
            sql = "SELECT snack_id, name, price, tag, image, active FROM snacks"
            if not include_inactive:
                sql += " WHERE active = 1"
            sql += " ORDER BY rowid"
            rows = con.execute(sql).fetchall()
        if rows or include_inactive:
            return [dict(r) for r in rows]
    except Exception:
        pass
    return SNACKS_MENU

@contextmanager
def db_conn():
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def init_sqlite():
    with db_conn() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
            phone TEXT NOT NULL, password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'customer')""")
        user_cols = {r["name"] for r in con.execute("PRAGMA table_info(users)").fetchall()}
        if "role" not in user_cols:
            con.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'customer'")
        con.execute("""CREATE TABLE IF NOT EXISTS app_meta (
            key TEXT PRIMARY KEY, value TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS movies (
            movie_id TEXT PRIMARY KEY, data TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS theatres (
            theatre_id TEXT PRIMARY KEY,
            city TEXT NOT NULL,
            name TEXT NOT NULL,
            screens INTEGER NOT NULL DEFAULT 5,
            spec TEXT NOT NULL,
            perk TEXT NOT NULL)""")
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_theatres_city_name ON theatres(city, name)")
        con.execute("""CREATE TABLE IF NOT EXISTS snacks (
            snack_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            price INTEGER NOT NULL,
            tag TEXT NOT NULL,
            image TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1)""")
        con.execute("""CREATE TABLE IF NOT EXISTS bookings (
            booking_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, movie_id TEXT NOT NULL,
            movie_title TEXT NOT NULL, city TEXT NOT NULL, theatre TEXT NOT NULL,
            show_date TEXT NOT NULL, show_time TEXT NOT NULL, seats TEXT NOT NULL,
            total_price INTEGER NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
            ticket_subtotal INTEGER NOT NULL DEFAULT 0,
            snack_subtotal INTEGER NOT NULL DEFAULT 0,
            snacks_json TEXT NOT NULL DEFAULT '[]')""")
        # Migrate pre-existing SQLite bookings tables without losing records
        existing_cols = {r["name"] for r in con.execute("PRAGMA table_info(bookings)").fetchall()}
        if "ticket_subtotal" not in existing_cols:
            con.execute("ALTER TABLE bookings ADD COLUMN ticket_subtotal INTEGER NOT NULL DEFAULT 0")
        if "snack_subtotal" not in existing_cols:
            con.execute("ALTER TABLE bookings ADD COLUMN snack_subtotal INTEGER NOT NULL DEFAULT 0")
        if "snacks_json" not in existing_cols:
            con.execute("ALTER TABLE bookings ADD COLUMN snacks_json TEXT NOT NULL DEFAULT '[]'")
        con.execute("""CREATE TABLE IF NOT EXISTS booked_seats (
            movie_id TEXT NOT NULL,
            city TEXT NOT NULL,
            theatre TEXT NOT NULL,
            show_date TEXT NOT NULL,
            show_time TEXT NOT NULL,
            seat_code TEXT NOT NULL,
            booking_id TEXT NOT NULL,
            PRIMARY KEY (movie_id, city, theatre, show_date, show_time, seat_code))""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_bookings_user ON bookings(user_id, created_at)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_bookings_show ON bookings(movie_id, city, theatre, show_date, show_time, status)")

        # Seed movies once (or backfill missing defaults only on first seed) so admin edits/deletes persist
        movies_seeded = con.execute("SELECT value FROM app_meta WHERE key='movies_seeded'").fetchone()
        if not movies_seeded:
            for movie in SAMPLE_MOVIES:
                con.execute("INSERT OR IGNORE INTO movies VALUES (?,?)", (movie["movie_id"], json.dumps(movie)))
            con.execute("INSERT OR REPLACE INTO app_meta VALUES ('movies_seeded', '1')")

        # Seed theatres once from THEATRE_DIRECTORY
        if con.execute("SELECT COUNT(*) FROM theatres").fetchone()[0] == 0:
            for city_name, names in THEATRE_DIRECTORY.items():
                for idx, tname in enumerate(names):
                    spec, perk = THEATRE_FEATURES_POOL[idx % len(THEATRE_FEATURES_POOL)]
                    con.execute(
                        "INSERT OR IGNORE INTO theatres (theatre_id, city, name, screens, spec, perk) VALUES (?,?,?,?,?,?)",
                        (f"TH-{uuid.uuid4().hex[:8].upper()}", city_name, tname, 4 + (idx % 5), spec, perk),
                    )

        # Seed snacks once from SNACKS_MENU
        if con.execute("SELECT COUNT(*) FROM snacks").fetchone()[0] == 0:
            for item in SNACKS_MENU:
                con.execute(
                    "INSERT OR IGNORE INTO snacks (snack_id, name, price, tag, image, active) VALUES (?,?,?,?,?,1)",
                    (item["snack_id"], item["name"], item["price"], item["tag"], item["image"]),
                )

        # Ensure default admin user exists
        existing_admin = con.execute("SELECT user_id FROM users WHERE role='admin' LIMIT 1").fetchone()
        if not existing_admin:
            existing_by_email = con.execute("SELECT user_id FROM users WHERE email=?", (ADMIN_EMAIL,)).fetchone()
            if existing_by_email:
                con.execute("UPDATE users SET role='admin' WHERE email=?", (ADMIN_EMAIL,))
            else:
                con.execute(
                    "INSERT INTO users (user_id, name, email, phone, password_hash, role) VALUES (?,?,?,?,?,?)",
                    (str(uuid.uuid4()), "Movie Magic Admin", ADMIN_EMAIL, "+919999999999", generate_password_hash(ADMIN_PASSWORD), "admin"),
                )
        # Seed sample occupied seats for today across catalogue so seat selection shows booked vs available seats
        today_str = datetime.now(IST).date().isoformat()
        existing_demo = con.execute(
            "SELECT COUNT(*) FROM bookings WHERE user_id='SYSTEM_DEMO' AND show_date=?", (today_str,)
        ).fetchone()[0]
        if existing_demo < len(SAMPLE_MOVIES):
            demo_seats = ["D4", "D5", "E4", "E5", "E6", "F5"]
            for m in SAMPLE_MOVIES:
                first_theatre = get_theatres_for_city(m["city"])[0]
                first_show = m["showtimes"][0]
                con.execute(
                    """INSERT OR IGNORE INTO bookings
                    (booking_id, user_id, movie_id, movie_title, city, theatre, show_date, show_time, seats, total_price, status, created_at, ticket_subtotal, snack_subtotal, snacks_json)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        f"DEMO-{m['movie_id']}-{today_str}",
                        "SYSTEM_DEMO",
                        m["movie_id"],
                        m["title"],
                        m["city"],
                        first_theatre,
                        today_str,
                        first_show,
                        json.dumps(demo_seats),
                        SAMPLE_SEAT_PRICE * len(demo_seats),
                        "CONFIRMED",
                        datetime.now(IST).isoformat(),
                        SAMPLE_SEAT_PRICE * len(demo_seats),
                        0,
                        "[]",
                    ),
                )
        # Ensure booked_seats table mirrors all CONFIRMED bookings
        confirmed_rows = con.execute(
            "SELECT booking_id, movie_id, city, theatre, show_date, show_time, seats FROM bookings WHERE status='CONFIRMED'"
        ).fetchall()
        for row in confirmed_rows:
            for seat_code in json.loads(row["seats"]):
                con.execute(
                    """INSERT OR IGNORE INTO booked_seats
                    (movie_id, city, theatre, show_date, show_time, seat_code, booking_id)
                    VALUES (?,?,?,?,?,?,?)""",
                    (row["movie_id"], row["city"], row["theatre"], row["show_date"], row["show_time"], seat_code, row["booking_id"]),
                )

def dynamodb_resource():
    if not boto3:
        raise RuntimeError("Install boto3: pip install boto3")
    return boto3.resource("dynamodb", region_name=AWS_REGION)

def ensure_dynamodb_tables():
    """Create tables for a student/demo account. In production, manage tables using IaC."""
    dynamodb = dynamodb_resource()
    existing = dynamodb.meta.client.list_tables()["TableNames"]
    definitions = [
        (USERS_TABLE, [{"AttributeName":"user_id","KeyType":"HASH"}], [{"AttributeName":"user_id","AttributeType":"S"}]),
        (MOVIES_TABLE, [{"AttributeName":"movie_id","KeyType":"HASH"}], [{"AttributeName":"movie_id","AttributeType":"S"}]),
        (BOOKINGS_TABLE, [{"AttributeName":"booking_id","KeyType":"HASH"}], [{"AttributeName":"booking_id","AttributeType":"S"}])
    ]
    for name, keys, attrs in definitions:
        if name not in existing:
            dynamodb.create_table(TableName=name, KeySchema=keys, AttributeDefinitions=attrs, BillingMode="PAY_PER_REQUEST").wait_until_exists()
    movies = dynamodb.Table(MOVIES_TABLE)
    for movie in SAMPLE_MOVIES:
        movies.put_item(Item=movie)

POSTER_CACHE = {}

def get_real_poster(movie):
    """Ensure every movie has a valid local or TMDB poster URL."""
    mid = movie.get("movie_id", "")
    if not movie.get("poster"):
        local_file = os.path.join(POSTERS_DIR, f"{mid}.jpg")
        if os.path.exists(local_file):
            movie["poster"] = f"/static/posters/{mid}.jpg"

    token = os.getenv("TMDB_READ_ACCESS_TOKEN", "").strip()
    if not token or token == "paste_your_tmdb_read_access_token_here":
        return movie
    title = movie.get("title", "").strip()
    if not title:
        return movie
    key = title.lower()
    if key in POSTER_CACHE:
        if POSTER_CACHE[key]:
            movie["poster"] = POSTER_CACHE[key]
        return movie
    try:
        response = requests.get(
            "https://api.themoviedb.org/3/search/movie",
            headers={"Authorization": f"Bearer {token}", "accept": "application/json"},
            params={"query": title, "include_adult": "false", "language": "en-US"},
            timeout=5
        )
        response.raise_for_status()
        results = response.json().get("results", [])
        poster_path = results[0].get("poster_path") if results else None
        poster = f"https://image.tmdb.org/t/p/w500{poster_path}" if poster_path else ""
        POSTER_CACHE[key] = poster
        if poster:
            movie["poster"] = poster
    except requests.RequestException as exc:
        app.logger.warning("TMDB poster lookup failed for %s: %s", title, exc)
    return movie


INDUSTRY_LANG_MAP = {
    "Bollywood": "Hindi",
    "Tollywood": "Telugu",
    "Kollywood": "Tamil",
    "Sandalwood": "Kannada",
    "Malayalam": "Malayalam",
}

def matches_industry(movie, industry):
    if not industry:
        return True
    ind = (movie.get("industry") or "").strip()
    if industry == "Indian":
        return ind in {"Indian", "Bollywood", "Tollywood", "Kollywood", "Sandalwood", "Malayalam"}
    if ind == industry:
        return True
    expected_lang = INDUSTRY_LANG_MAP.get(industry)
    return bool(expected_lang and ind == "Indian" and movie.get("language") == expected_lang)

def get_movies(city="", genre="", industry="", language=""):
    if USE_DYNAMODB:
        items = dynamodb_resource().Table(MOVIES_TABLE).scan().get("Items", [])
    else:
        with db_conn() as con:
            rows = con.execute("SELECT rowid, data FROM movies ORDER BY rowid ASC").fetchall()
        custom = []
        seeded = []
        for r in rows:
            m = json.loads(r["data"])
            if m.get("is_custom"):
                custom.append(m)
            else:
                seeded.append(m)
        custom.sort(key=lambda m: m.get("created_at", ""), reverse=True)
        items = custom + seeded
    if genre:
        items = [m for m in items if m.get("genre") == genre]
    if industry:
        items = [m for m in items if matches_industry(m, industry)]
    if language:
        items = [m for m in items if m.get("language") == language]
    # Demo catalogue: show catalogue titles for the selected city.
    if city:
        city_theatres = get_theatres_for_city(city)
        items = [dict(m, city=city, theatre=city_theatres[0]) for m in items]
    return [get_real_poster(m) for m in items]

def get_movie(movie_id):
    if USE_DYNAMODB:
        movie = dynamodb_resource().Table(MOVIES_TABLE).get_item(Key={"movie_id":movie_id}).get("Item")
    else:
        with db_conn() as con:
            row = con.execute("SELECT data FROM movies WHERE movie_id=?", (movie_id,)).fetchone()
        movie = json.loads(row["data"]) if row else None
    return get_real_poster(movie) if movie else None

def create_user(name, email, phone, password, role="customer"):
    user_id = str(uuid.uuid4())
    item = {"user_id":user_id,"name":name,"email":email,"phone":phone,"password_hash":generate_password_hash(password),"role":role}
    if USE_DYNAMODB:
        dynamodb_resource().Table(USERS_TABLE).put_item(Item=item, ConditionExpression="attribute_not_exists(email)")
    else:
        with db_conn() as con:
            con.execute(
                "INSERT INTO users (user_id, name, email, phone, password_hash, role) VALUES (?,?,?,?,?,?)",
                (user_id, name, email, phone, item["password_hash"], role)
            )
    return item

def find_user(email):
    if USE_DYNAMODB:
        result = dynamodb_resource().Table(USERS_TABLE).scan(
            FilterExpression="#em = :email",
            ExpressionAttributeNames={"#em":"email"},
            ExpressionAttributeValues={":email":email}
        )
        items = result.get("Items", [])
        return items[0] if items else None
    with db_conn() as con:
        row = con.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    return dict(row) if row else None

def find_user_by_id(user_id):
    if USE_DYNAMODB:
        result = dynamodb_resource().Table(USERS_TABLE).get_item(Key={"user_id":user_id})
        return result.get("Item")
    with db_conn() as con:
        row = con.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
    return dict(row) if row else None

def get_booked_seats(movie_id, city, theatre, show_date, show_time):
    """Return sorted list of already booked seat codes for a specific show."""
    booked = set()
    if USE_DYNAMODB:
        result = dynamodb_resource().Table(BOOKINGS_TABLE).scan(
            FilterExpression="movie_id = :mid AND city = :c AND theatre = :t AND show_date = :d AND show_time = :tm AND #st = :st",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":mid": movie_id, ":c": city, ":t": theatre, ":d": show_date, ":tm": show_time, ":st": "CONFIRMED"},
        )
        for item in result.get("Items", []):
            booked.update(item.get("seats", []))
    else:
        with db_conn() as con:
            lock_rows = con.execute(
                """SELECT seat_code FROM booked_seats
                WHERE movie_id=? AND city=? AND theatre=? AND show_date=? AND show_time=?""",
                (movie_id, city, theatre, show_date, show_time),
            ).fetchall()
            booked.update(r["seat_code"] for r in lock_rows)
            rows = con.execute(
                """SELECT seats FROM bookings
                WHERE movie_id=? AND city=? AND theatre=? AND show_date=? AND show_time=? AND status='CONFIRMED'""",
                (movie_id, city, theatre, show_date, show_time),
            ).fetchall()
        for row in rows:
            booked.update(json.loads(row["seats"]))
    return sorted(booked)

def save_booking(booking):
    """Atomically reserve seats and save booking, preventing simultaneous duplicate bookings."""
    if USE_DYNAMODB:
        existing = set(get_booked_seats(
            booking["movie_id"], booking["city"], booking["theatre"], booking["show_date"], booking["show_time"]
        ))
        conflicts = existing.intersection(booking["seats"])
        if conflicts:
            raise SeatConflictError(conflicts)
        dynamodb_resource().Table(BOOKINGS_TABLE).put_item(
            Item=booking, ConditionExpression="attribute_not_exists(booking_id)"
        )
        return
    with db_conn() as con:
        con.execute("BEGIN IMMEDIATE")
        existing_rows = con.execute(
            """SELECT seat_code FROM booked_seats
            WHERE movie_id=? AND city=? AND theatre=? AND show_date=? AND show_time=?""",
            (booking["movie_id"], booking["city"], booking["theatre"], booking["show_date"], booking["show_time"]),
        ).fetchall()
        existing = {r["seat_code"] for r in existing_rows}
        conflicts = existing.intersection(booking["seats"])
        if conflicts:
            raise SeatConflictError(conflicts)
        try:
            for seat_code in booking["seats"]:
                con.execute(
                    """INSERT INTO booked_seats
                    (movie_id, city, theatre, show_date, show_time, seat_code, booking_id)
                    VALUES (?,?,?,?,?,?,?)""",
                    (
                        booking["movie_id"], booking["city"], booking["theatre"],
                        booking["show_date"], booking["show_time"], seat_code, booking["booking_id"]
                    ),
                )
        except sqlite3.IntegrityError:
            raise SeatConflictError(booking["seats"])
        ticket_subtotal = int(booking.get("ticket_subtotal", booking["total_price"]))
        snack_subtotal = int(booking.get("snack_subtotal", 0))
        snacks_json = json.dumps(booking.get("snacks", []))
        con.execute(
            """INSERT INTO bookings
            (booking_id, user_id, movie_id, movie_title, city, theatre, show_date, show_time, seats, total_price, status, created_at, ticket_subtotal, snack_subtotal, snacks_json)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                booking["booking_id"], booking["user_id"], booking["movie_id"], booking["movie_title"],
                booking["city"], booking["theatre"], booking["show_date"], booking["show_time"],
                json.dumps(booking["seats"]), booking["total_price"], booking["status"], booking["created_at"],
                ticket_subtotal, snack_subtotal, snacks_json,
            ),
        )

def _normalize_booking_record(item):
    if not item:
        return None
    if isinstance(item.get("seats"), str):
        item["seats"] = json.loads(item["seats"])
    if "snacks" not in item:
        raw_snacks = item.get("snacks_json") or "[]"
        item["snacks"] = json.loads(raw_snacks) if isinstance(raw_snacks, str) else raw_snacks
    snack_sub = int(item.get("snack_subtotal") or 0)
    ticket_sub = int(item.get("ticket_subtotal") or 0)
    if ticket_sub == 0 and item.get("total_price"):
        ticket_sub = max(0, int(item["total_price"]) - snack_sub)
    item["snack_subtotal"] = snack_sub
    item["ticket_subtotal"] = ticket_sub
    return item

def get_booking_by_id(booking_id):
    if USE_DYNAMODB:
        item = dynamodb_resource().Table(BOOKINGS_TABLE).get_item(Key={"booking_id": booking_id}).get("Item")
        return _normalize_booking_record(item)
    with db_conn() as con:
        row = con.execute("SELECT * FROM bookings WHERE booking_id=?", (booking_id,)).fetchone()
    return _normalize_booking_record(dict(row)) if row else None

def cancel_user_booking(booking_id, user_id):
    if USE_DYNAMODB:
        item = get_booking_by_id(booking_id)
        if not item or item.get("user_id") != user_id or item.get("status") != "CONFIRMED":
            return False
        dynamodb_resource().Table(BOOKINGS_TABLE).update_item(
            Key={"booking_id": booking_id},
            UpdateExpression="SET #st = :s",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":s": "CANCELLED"},
        )
        return True
    with db_conn() as con:
        con.execute("BEGIN IMMEDIATE")
        cur = con.execute(
            "UPDATE bookings SET status='CANCELLED' WHERE booking_id=? AND user_id=? AND status='CONFIRMED'",
            (booking_id, user_id),
        )
        if cur.rowcount > 0:
            con.execute("DELETE FROM booked_seats WHERE booking_id=?", (booking_id,))
            return True
        return False

def user_bookings(user_id):
    if USE_DYNAMODB:
        result = dynamodb_resource().Table(BOOKINGS_TABLE).scan(
            FilterExpression="user_id = :uid",
            ExpressionAttributeValues={":uid":user_id}
        )
        items = sorted(result.get("Items", []), key=lambda x:x.get("created_at",""), reverse=True)
    else:
        with db_conn() as con:
            rows = con.execute("SELECT * FROM bookings WHERE user_id=? ORDER BY created_at DESC", (user_id,)).fetchall()
        items = [_normalize_booking_record(dict(row)) for row in rows]
    poster_map = {m["movie_id"]: f"/static/posters/{m['movie_id']}.jpg" for m in SAMPLE_MOVIES}
    for item in items:
        if USE_DYNAMODB:
            _normalize_booking_record(item)
        item["poster"] = poster_map.get(item.get("movie_id"), "")
    return items

def send_confirmation(booking, email):
    if not SNS_TOPIC_ARN:
        app.logger.info("SNS_TOPIC_ARN not configured; skipping SNS email.")
        return
    if not USE_DYNAMODB:
        app.logger.warning("SNS configured but USE_DYNAMODB is false; SNS publish still attempted.")
    client = boto3.client("sns", region_name=AWS_REGION)
    snacks_desc = ", ".join(f"{s['name']} x{s['qty']}" for s in booking.get("snacks", [])) or "None"
    message = (
        f"Movie Magic booking confirmed!\nBooking ID: {booking['booking_id']}\n"
        f"Movie: {booking['movie_title']}\nCity: {booking['city']}\n"
        f"Theatre: {booking['theatre']}\nDate: {booking['show_date']}\n"
        f"Show: {booking['show_time']}\nSeats: {', '.join(booking['seats'])}\n"
        f"Snacks: {snacks_desc}\nTotal: ₹{booking['total_price']}"
    )
    client.publish(TopicArn=SNS_TOPIC_ARN, Subject="Movie Magic – Booking Confirmation", Message=message)

def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "warning")
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return fn(*args, **kwargs)
    return wrapper

def _safe_next(target):
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("index")

CITY_ALIASES = {
    "bangalore": "Bengaluru",
    "trivandrum": "Thiruvananthapuram",
    "calcutta": "Kolkata",
    "bombay": "Mumbai",
    "madras": "Chennai",
    "cochin": "Kochi",
}

def normalize_city(raw_city):
    val = (raw_city or "").strip()
    if val in INDIAN_CITIES:
        return val
    return CITY_ALIASES.get(val.lower(), val)

@app.context_processor
def inject_globals():
    total_movies = len(SAMPLE_MOVIES)
    if not USE_DYNAMODB:
        try:
            with db_conn() as con:
                total_movies = con.execute("SELECT COUNT(*) FROM movies").fetchone()[0]
        except Exception:
            pass
    return {
        "indian_cities": INDIAN_CITIES,
        "popular_cities": ["Hyderabad", "Bengaluru", "Chennai", "Mumbai", "Delhi", "Kolkata", "Pune", "Kochi"],
        "genres": GENRES,
        "languages": LANGUAGES,
        "industries": INDUSTRIES,
        "global_city": session.get("selected_city", ""),
        "total_movies": total_movies,
        "current_year": datetime.now(IST).year,
    }

@app.route("/set-city", methods=["POST", "GET"])
def set_city():
    city = normalize_city(request.values.get("city", ""))
    if city in INDIAN_CITIES:
        session["selected_city"] = city
    elif city == "":
        session.pop("selected_city", None)
    next_url = _safe_next(request.values.get("next", ""))
    parts = urlsplit(next_url)
    params = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in {"city", "theatre"}]
    if city in INDIAN_CITIES and parts.path != "/":
        params.append(("city", city))
    cleaned_next = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment))
    return redirect(_safe_next(cleaned_next))

@app.route("/")
def index():
    if "city" in request.args:
        city = normalize_city(request.args.get("city", ""))
        if city in INDIAN_CITIES:
            session["selected_city"] = city
        elif city == "":
            session.pop("selected_city", None)
    else:
        city = session.get("selected_city", "")

    genre = request.args.get("genre", "").strip()
    industry = request.args.get("industry", "").strip()
    language = request.args.get("language", "").strip()
    latest = request.args.get("latest", "").strip()
    q_raw = request.args.get("q", "").strip()
    q = q_raw.lower()

    movies = get_movies(city, genre, industry, language)
    if latest == "1":
        movies = sorted([m for m in movies if int(m.get("year", 0) or 0) >= 2025], key=lambda m: int(m.get("year", 0)), reverse=True)
    if q:
        if q in {"ntr", "jr ntr", "jr. ntr"}:
            movies = [m for m in movies if "n.t. rama rao jr" in m.get("cast", "").lower()]
        elif q == "tollywood":
            movies = [m for m in movies if matches_industry(m, "Tollywood")]
        else:
            movies = [
                m for m in movies
                if q in m.get("title", "").lower()
                or q in m.get("genre", "").lower()
                or q in m.get("language", "").lower()
                or q in m.get("industry", "").lower()
                or q in m.get("director", "").lower()
                or q in m.get("cast", "").lower()
                or q in m.get("description", "").lower()
            ]

    is_filtered = bool(genre or industry or language or latest or q)
    spotlight_ids = ["IN001", "IN079", "IN089", "HW033", "HW037"]
    by_id = {m["movie_id"]: m for m in movies}
    hero_movies = [by_id[mid] for mid in spotlight_ids if mid in by_id] or movies[:5]

    telugu_movies = [m for m in movies if m.get("language") == "Telugu" or m.get("industry") == "Tollywood"][:10]
    bollywood_movies = [m for m in movies if m.get("language") == "Hindi" or m.get("industry") == "Bollywood"][:10]
    tamil_movies = [m for m in movies if m.get("language") == "Tamil" or m.get("industry") == "Kollywood"][:10]
    malayalam_movies = [m for m in movies if m.get("language") == "Malayalam" or m.get("industry") == "Malayalam"][:10]
    hollywood_movies = [m for m in movies if m.get("industry") == "Hollywood"][:10]
    indian_movies = [m for m in movies if matches_industry(m, "Indian")][:10]
    popular_theatres = get_theatre_cards(city or "Hyderabad")[:6]

    return render_template(
        "index.html",
        movies=movies,
        hero_movies=hero_movies,
        indian_movies=indian_movies,
        telugu_movies=telugu_movies,
        bollywood_movies=bollywood_movies,
        tamil_movies=tamil_movies,
        malayalam_movies=malayalam_movies,
        hollywood_movies=hollywood_movies,
        popular_theatres=popular_theatres,
        is_filtered=is_filtered,
        selected_city=city,
        selected_genre=genre,
        selected_industry=industry,
        selected_language=language,
        selected_latest=latest,
        q=q_raw,
    )

@app.route("/theatres")
def theatres():
    city = normalize_city(request.args.get("city") or session.get("selected_city") or "Hyderabad")
    if city not in INDIAN_CITIES:
        city = "Hyderabad"
    else:
        session["selected_city"] = city
    theatre_cards = get_theatre_cards(city)
    names = [t["name"] for t in theatre_cards]
    now_playing = get_movies(city=city)[:12]
    return render_template(
        "theatres.html",
        selected_city=city,
        theatre_names=names,
        theatre_cards=theatre_cards,
        now_playing=now_playing,
    )

@app.route("/about")
def about():
    return render_template("about.html")

@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        sender = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        message = request.form.get("message", "").strip()
        if not sender or not email or not message:
            flash("Please complete your name, email, and message.", "danger")
        else:
            flash(f"Thank you, {sender}! Your message has been received by the Movie Magic support team.", "success")
            return redirect(url_for("contact"))
    return render_template("contact.html")

@app.route("/register", methods=["GET","POST"])
def register():
    next_url = request.values.get("next", "")
    if request.method == "POST":
        name = request.form.get("name","").strip()
        email = request.form.get("email","").strip().lower()
        phone = request.form.get("phone","").strip().replace(" ","")
        password = request.form.get("password","")
        confirm = request.form.get("confirm_password")
        if not name or not email or len(password) < 8:
            flash("Enter your name and email, and use a password with at least 8 characters.", "danger")
        elif confirm is not None and password != confirm:
            flash("Passwords do not match.", "danger")
        elif not re.fullmatch(r"(?:\+91)?[6-9]\d{9}", phone):
            flash("Enter a valid Indian mobile number, e.g. +919876543210.", "danger")
        elif find_user(email):
            flash("This email is already registered. Please log in.", "warning")
        else:
            try:
                user = create_user(name,email,phone,password)
                session["user_id"] = user["user_id"]; session["user_name"] = name; session["user_role"] = "customer"
                flash("Account created successfully! Welcome to Movie Magic.", "success")
                return redirect(_safe_next(next_url))
            except Exception as exc:
                app.logger.exception(exc); flash("Could not create account. Check database configuration.", "danger")
    return render_template("register.html", next_url=next_url)

@app.route("/login", methods=["GET","POST"])
def login():
    next_url = request.values.get("next", "")
    if request.method == "POST":
        user = find_user(request.form.get("email","").strip().lower())
        if user and check_password_hash(user["password_hash"], request.form.get("password","")):
            session["user_id"] = user["user_id"]; session["user_name"] = user["name"]; session["user_role"] = user.get("role", "customer")
            flash(f"Welcome back, {user['name']}!", "success")
            return redirect(_safe_next(next_url))
        flash("Invalid email or password.", "danger")
    return render_template("login.html", next_url=next_url)

@app.route("/logout")
def logout():
    session.clear(); flash("You have been logged out.", "info")
    return redirect(url_for("index"))

@app.route("/movie/<movie_id>")
def movie_detail(movie_id):
    movie = get_movie(movie_id)
    if not movie:
        return render_template("error.html", code=404, title="Movie Not Found", message="We couldn't find that movie in our catalogue."), 404
    selected_city = request.args.get("city") or session.get("selected_city") or movie["city"]
    if selected_city not in INDIAN_CITIES:
        selected_city = movie["city"]
    else:
        session["selected_city"] = selected_city
    city_theatres = get_theatre_cards(selected_city)
    today_str = datetime.now(IST).date().isoformat()
    related = [m for m in get_movies(industry=movie.get("industry", "")) if m["movie_id"] != movie_id][:4]
    return render_template(
        "movie.html",
        movie=movie,
        selected_city=selected_city,
        city_theatres=city_theatres,
        today_str=today_str,
        related=related,
    )

@app.route("/book/<movie_id>", methods=["GET","POST"])
@login_required
def book(movie_id):
    movie = get_movie(movie_id)
    if not movie:
        return render_template("error.html", code=404, title="Movie Not Found", message="We couldn't find that movie in our catalogue."), 404

    today_date = datetime.now(IST).date()
    today_str = today_date.isoformat()
    custom_dates = [d for d in movie.get("show_dates", []) if d >= today_str]
    if custom_dates:
        quick_dates = [
            {
                "value": d,
                "label": "Today" if d == today_str else datetime.strptime(d, "%Y-%m-%d").strftime("%a, %d %b"),
            }
            for d in custom_dates[:8]
        ]
    else:
        quick_dates = [
            {
                "value": (today_date + timedelta(days=i)).isoformat(),
                "label": "Today" if i == 0 else ("Tomorrow" if i == 1 else (today_date + timedelta(days=i)).strftime("%a, %d %b")),
            }
            for i in range(6)
        ]

    if request.method == "POST":
        city = request.form.get("city", movie["city"]).strip()
        city_theatres = get_theatres_for_city(city) if city in INDIAN_CITIES else []
        theatre = request.form.get("theatre", "").strip()
        if not theatre and city_theatres:
            theatre = city_theatres[0]
        show_date = request.form.get("show_date", "").strip()
        show_time = request.form.get("show_time", "").strip()
        seats = sorted(set(request.form.getlist("seats")))
        valid_seats = {f"{row}{num}" for row in SEAT_ROWS for num in range(1, SEATS_PER_ROW + 1)}
        if city not in INDIAN_CITIES or theatre not in city_theatres or show_time not in movie["showtimes"] or not seats or not set(seats).issubset(valid_seats):
            flash("Please choose a valid city, theatre, showtime and seats.", "danger")
            return redirect(url_for("book", movie_id=movie_id, city=city, theatre=theatre, show_date=show_date, show_time=show_time))
        try:
            datetime.strptime(show_date,"%Y-%m-%d")
            if show_date < today_str:
                raise ValueError()
        except ValueError:
            flash("Choose a valid date (today or a future date).", "danger")
            return redirect(url_for("book", movie_id=movie_id, city=city, theatre=theatre, show_time=show_time))

        already_booked = set(get_booked_seats(movie_id, city, theatre, show_date, show_time))
        conflicts = sorted(already_booked.intersection(seats))
        if conflicts:
            flash(f"Seat(s) {', '.join(conflicts)} are already booked for this show. Please select available seats.", "danger")
            return redirect(url_for("book", movie_id=movie_id, city=city, theatre=theatre, show_date=show_date, show_time=show_time))

        session["selected_city"] = city
        session["pending_booking"] = {
            "movie_id": movie_id,
            "movie_title": movie["title"],
            "city": city,
            "theatre": theatre,
            "show_date": show_date,
            "show_time": show_time,
            "seats": seats,
            "ticket_subtotal": SAMPLE_SEAT_PRICE * len(seats),
        }
        return redirect(url_for("snacks"))

    selected_city = request.args.get("city") or session.get("selected_city") or movie["city"]
    if selected_city not in INDIAN_CITIES:
        selected_city = movie["city"]
    city_theatres = get_theatres_for_city(selected_city)
    selected_theatre = request.args.get("theatre", "")
    if selected_theatre not in city_theatres:
        selected_theatre = city_theatres[0]
    selected_date = request.args.get("show_date", today_str).strip()
    try:
        datetime.strptime(selected_date, "%Y-%m-%d")
        if selected_date < today_str:
            selected_date = today_str
    except ValueError:
        selected_date = today_str
    selected_time = request.args.get("show_time", movie["showtimes"][0])
    if selected_time not in movie["showtimes"]:
        selected_time = movie["showtimes"][0]

    booked_seats = get_booked_seats(movie_id, selected_city, selected_theatre, selected_date, selected_time)
    return render_template(
        "book.html",
        movie=movie,
        seat_price=SAMPLE_SEAT_PRICE,
        seat_rows=SEAT_ROWS,
        seats_per_row=SEATS_PER_ROW,
        selected_city=selected_city,
        city_theatres=city_theatres,
        selected_theatre=selected_theatre,
        selected_date=selected_date,
        selected_time=selected_time,
        today_str=today_str,
        quick_dates=quick_dates,
        booked_seats=booked_seats,
    )

@app.route("/snacks", methods=["GET", "POST"])
@login_required
def snacks():
    pending = session.get("pending_booking")
    if not pending or not pending.get("seats"):
        flash("Please select your movie and seats first.", "warning")
        return redirect(url_for("index"))

    movie = get_movie(pending["movie_id"])
    if not movie:
        session.pop("pending_booking", None)
        flash("Selected movie was not found.", "warning")
        return redirect(url_for("index"))

    # Compute ticket subtotal and active snacks menu authoritatively on the backend
    ticket_subtotal = SAMPLE_SEAT_PRICE * len(pending["seats"])
    active_snacks = get_snacks_menu(include_inactive=False)

    if request.method == "POST":
        action = request.form.get("action", "pay").strip().lower()
        selected_snacks = []
        snack_subtotal = 0

        if action != "skip":
            for item in active_snacks:
                raw_qty = request.form.get(f"qty_{item['snack_id']}", "0").strip()
                try:
                    qty = int(raw_qty) if raw_qty else 0
                except ValueError:
                    flash("Invalid snack quantity submitted.", "danger")
                    return redirect(url_for("snacks"))
                if qty < 0 or qty > 20:
                    flash("Snack quantity must be between 0 and 20.", "danger")
                    return redirect(url_for("snacks"))
                if qty > 0:
                    line_total = item["price"] * qty
                    snack_subtotal += line_total
                    selected_snacks.append({
                        "snack_id": item["snack_id"],
                        "name": item["name"],
                        "unit_price": item["price"],
                        "qty": qty,
                        "line_total": line_total,
                    })

        total_price = ticket_subtotal + snack_subtotal
        booking = {
            "booking_id": "MM-" + uuid.uuid4().hex[:10].upper(),
            "user_id": session["user_id"],
            "movie_id": pending["movie_id"],
            "movie_title": pending["movie_title"],
            "city": pending["city"],
            "theatre": pending["theatre"],
            "show_date": pending["show_date"],
            "show_time": pending["show_time"],
            "seats": pending["seats"],
            "snacks": selected_snacks,
            "ticket_subtotal": ticket_subtotal,
            "snack_subtotal": snack_subtotal,
            "total_price": total_price,
            "status": "CONFIRMED",
            "created_at": datetime.now(IST).isoformat(),
        }
        try:
            save_booking(booking)
        except SeatConflictError as exc:
            session.pop("pending_booking", None)
            flash(
                f"Sorry, seat(s) {', '.join(exc.seats)} were just booked by another user. Please choose different seats.",
                "danger",
            )
            return redirect(
                url_for(
                    "book",
                    movie_id=pending["movie_id"],
                    city=pending["city"],
                    theatre=pending["theatre"],
                    show_date=pending["show_date"],
                    show_time=pending["show_time"],
                )
            )
        except Exception as exc:
            app.logger.exception(exc)
            flash("Booking could not be saved. Please check the database setup.", "danger")
            return redirect(url_for("snacks"))

        session.pop("pending_booking", None)
        try:
            user = find_user_by_id(session["user_id"])
            if user:
                send_confirmation(booking, user["email"])
        except Exception as exc:
            app.logger.warning("Optional confirmation notification failed: %s", exc)
        session["last_booking"] = booking
        return redirect(url_for("confirmation", booking_id=booking["booking_id"]))

    return render_template(
        "snacks.html",
        pending=pending,
        movie=movie,
        snacks_menu=active_snacks,
        seat_price=SAMPLE_SEAT_PRICE,
        ticket_subtotal=ticket_subtotal,
    )

@app.route("/api/theatres")
def api_theatres():
    city = request.args.get("city", "Hyderabad").strip()
    if city not in INDIAN_CITIES:
        city = "Hyderabad"
    return jsonify({"city": city, "theatres": get_theatres_for_city(city)})

@app.route("/api/booked-seats")
def api_booked_seats():
    movie_id = request.args.get("movie_id", "")
    city = request.args.get("city", "")
    theatre = request.args.get("theatre", "")
    show_date = request.args.get("show_date", "")
    show_time = request.args.get("show_time", "")
    seats = get_booked_seats(movie_id, city, theatre, show_date, show_time)
    return jsonify({"booked_seats": seats})

def booking_qr_signature(booking):
    """Compute a tamper-evident HMAC-SHA256 verification token for a booking."""
    payload = "|".join([
        str(booking.get("booking_id", "")),
        str(booking.get("movie_id", "")),
        str(booking.get("show_date", "")),
        str(booking.get("show_time", "")),
        ",".join(booking.get("seats", [])),
        str(booking.get("total_price", "")),
    ])
    key = str(app.secret_key).encode("utf-8")
    return hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()[:16].upper()

def booking_verify_url(booking):
    return url_for(
        "verify_ticket",
        booking_id=booking["booking_id"],
        sig=booking_qr_signature(booking),
        _external=True,
    )

def generate_qr_png_bytes(data_text):
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=2)
    qr.add_data(data_text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#111827", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf.getvalue()

def _pdf_safe(text):
    """Convert Unicode punctuation into clean Latin-1 safe text for standard PDF fonts."""
    s = str(text or "")
    s = s.replace("\u2013", "-").replace("\u2014", "-").replace("\u20b9", "Rs. ").replace("\u00b7", "|")
    return s.encode("latin-1", errors="replace").decode("latin-1")

def generate_ticket_pdf_bytes(booking, movie, holder_name, qr_png_bytes, verify_url):
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=False)
    pdf.add_page()

    # Dark cinema page backdrop
    pdf.set_fill_color(9, 11, 16)
    pdf.rect(0, 0, 210, 297, style="F")

    # Outer ticket card
    pdf.set_fill_color(19, 22, 35)
    pdf.set_draw_color(168, 85, 247)
    pdf.set_line_width(0.6)
    pdf.rect(12, 14, 186, 266, style="DF")

    # Top crimson header band
    pdf.set_fill_color(229, 9, 20)
    pdf.rect(12, 14, 186, 24, style="F")
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_xy(18, 19)
    pdf.cell(120, 8, "MOVIE MAGIC - INDIA EDITION")
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_xy(18, 28)
    pdf.cell(120, 5, "DIGITAL M-TICKET & SNACK PASS")

    # Status pill
    status = str(booking.get("status", "CONFIRMED"))
    if status == "CONFIRMED":
        pdf.set_fill_color(22, 163, 74)
    else:
        pdf.set_fill_color(107, 114, 128)
    pdf.rect(152, 20, 38, 11, style="F")
    pdf.set_xy(152, 22)
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(38, 7, status, align="C")

    # Poster on left
    poster_file = os.path.join(POSTERS_DIR, f"{booking['movie_id']}.jpg")
    if os.path.exists(poster_file):
        try:
            pdf.image(poster_file, x=18, y=46, w=42, h=63)
        except Exception:
            pass

    # Movie & show details in center
    pdf.set_text_color(192, 132, 252)
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_xy(66, 46)
    pdf.cell(82, 5, "BOOKING ID")
    pdf.set_text_color(245, 197, 24)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_xy(66, 51)
    pdf.cell(82, 7, _pdf_safe(booking["booking_id"]))

    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_xy(66, 61)
    pdf.multi_cell(82, 7, _pdf_safe(booking["movie_title"]))

    y_after_title = max(pdf.get_y() + 2, 74)
    if movie:
        pdf.set_text_color(156, 163, 175)
        pdf.set_font("Helvetica", "", 9.5)
        pdf.set_xy(66, y_after_title)
        meta_line = f"{movie.get('language', '')} | {movie.get('genre', '')} | {movie.get('certificate', 'UA')}"
        pdf.cell(82, 5, _pdf_safe(meta_line))
        y_after_title += 7

    pdf.set_text_color(229, 231, 235)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_xy(66, y_after_title)
    pdf.multi_cell(82, 5.5, _pdf_safe(f"Theatre: {booking['theatre']}\nCity: {booking['city']}"))

    # QR code on top right
    qr_stream = io.BytesIO(qr_png_bytes)
    pdf.set_fill_color(255, 255, 255)
    pdf.rect(152, 46, 38, 45, style="F")
    pdf.image(qr_stream, x=154, y=48, w=34, h=34)
    pdf.set_text_color(17, 24, 39)
    pdf.set_font("Helvetica", "B", 7)
    pdf.set_xy(152, 83)
    pdf.cell(38, 5, "SCAN TO VERIFY", align="C")

    # Show Info Grid
    y_grid = 118
    pdf.set_draw_color(75, 85, 99)
    pdf.line(18, y_grid, 190, y_grid)
    y_grid += 6

    details = [
        ("SHOW DATE", booking["show_date"]),
        ("SHOW TIME", booking["show_time"]),
        ("TICKET HOLDER", holder_name or "Guest"),
        ("SEATS (" + str(len(booking["seats"])) + ")", ", ".join(booking["seats"])),
    ]
    for idx, (lbl, val) in enumerate(details):
        col_x = 18 if idx % 2 == 0 else 106
        row_y = y_grid + (idx // 2) * 18
        pdf.set_text_color(156, 163, 175)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.set_xy(col_x, row_y)
        pdf.cell(82, 5, _pdf_safe(lbl))
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 11)
        pdf.set_xy(col_x, row_y + 5)
        pdf.multi_cell(82, 5.5, _pdf_safe(val))

    # Perforated divider
    y_bill = 164
    pdf.set_draw_color(168, 85, 247)
    for dash_x in range(18, 190, 6):
        pdf.line(dash_x, y_bill, dash_x + 3, y_bill)

    # Bill Summary
    y_bill += 8
    pdf.set_text_color(192, 132, 252)
    pdf.set_font("Helvetica", "B", 11)
    pdf.set_xy(18, y_bill)
    pdf.cell(172, 6, "FINAL BILL SUMMARY")
    y_bill += 9

    seat_cnt = len(booking["seats"])
    unit_seat = (booking["ticket_subtotal"] // seat_cnt) if seat_cnt else SAMPLE_SEAT_PRICE
    pdf.set_text_color(243, 244, 246)
    pdf.set_font("Helvetica", "", 10.5)
    pdf.set_xy(18, y_bill)
    pdf.cell(132, 6, _pdf_safe(f"Movie Tickets ({seat_cnt} x Rs. {unit_seat})"))
    pdf.cell(40, 6, _pdf_safe(f"Rs. {booking['ticket_subtotal']}"), align="R")
    y_bill += 8

    snacks = booking.get("snacks", [])
    if snacks:
        for s in snacks:
            pdf.set_text_color(209, 213, 219)
            pdf.set_xy(18, y_bill)
            pdf.cell(132, 6, _pdf_safe(f"Snack: {s['name']} x {s['qty']} (Rs. {s['unit_price']} each)"))
            pdf.cell(40, 6, _pdf_safe(f"Rs. {s['line_total']}"), align="R")
            y_bill += 7
            if y_bill > 234:
                break
        pdf.set_text_color(245, 197, 24)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_xy(18, y_bill + 1)
        pdf.cell(132, 6, "Snacks Subtotal")
        pdf.cell(40, 6, _pdf_safe(f"Rs. {booking['snack_subtotal']}"), align="R")
        y_bill += 10
    else:
        pdf.set_text_color(156, 163, 175)
        pdf.set_xy(18, y_bill)
        pdf.cell(132, 6, "Snacks & Beverages")
        pdf.cell(40, 6, "Rs. 0 (Skipped)", align="R")
        y_bill += 10

    # Grand Total Box
    pdf.set_fill_color(30, 18, 42)
    pdf.set_draw_color(229, 9, 20)
    pdf.rect(18, max(y_bill + 2, 232), 172, 16, style="DF")
    y_tot = max(y_bill + 6, 236)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 13)
    pdf.set_xy(22, y_tot)
    pdf.cell(110, 8, "GRAND TOTAL PAID")
    pdf.set_text_color(245, 197, 24)
    pdf.cell(54, 8, _pdf_safe(f"Rs. {booking['total_price']}"), align="R")

    # Verification footer
    pdf.set_text_color(156, 163, 175)
    pdf.set_font("Helvetica", "", 8)
    pdf.set_xy(18, 258)
    pdf.multi_cell(172, 4.5, _pdf_safe(f"QR Verification Token: {booking_qr_signature(booking)} | Verify at: {verify_url}\nAcademic / Demo M-Ticket - Present this digital ticket or QR code at the cinema entrance."))

    raw = pdf.output()
    return bytes(raw) if isinstance(raw, (bytearray, memoryview)) else raw

def _can_access_booking(booking):
    if not booking:
        return False
    uid = session.get("user_id")
    if booking.get("user_id") == uid:
        return True
    current_user = find_user_by_id(uid) if uid else None
    return bool(current_user and current_user.get("role") == "admin")

@app.route("/confirmation")
@app.route("/confirmation/<booking_id>")
@login_required
def confirmation(booking_id=None):
    booking = None
    if booking_id:
        booking = get_booking_by_id(booking_id)
        if not _can_access_booking(booking):
            flash("Booking not found.", "warning")
            return redirect(url_for("history"))
    else:
        last_booking = session.get("last_booking")
        if last_booking and last_booking.get("booking_id"):
            booking = get_booking_by_id(last_booking["booking_id"]) or last_booking
            if not _can_access_booking(booking):
                booking = None
    if not booking:
        return redirect(url_for("history"))
    movie = get_movie(booking["movie_id"])
    qr_sig = booking_qr_signature(booking)
    verify_url = booking_verify_url(booking)
    return render_template("confirmation.html", booking=booking, movie=movie, qr_sig=qr_sig, verify_url=verify_url)

@app.route("/ticket/<booking_id>/qr.png")
@login_required
def ticket_qr(booking_id):
    booking = get_booking_by_id(booking_id)
    if not _can_access_booking(booking):
        return render_template("error.html", code=404, title="Ticket Not Found", message="Booking record not found."), 404
    png_bytes = generate_qr_png_bytes(booking_verify_url(booking))
    return send_file(io.BytesIO(png_bytes), mimetype="image/png")

@app.route("/ticket/<booking_id>/pdf")
@login_required
def ticket_pdf(booking_id):
    booking = get_booking_by_id(booking_id)
    if not _can_access_booking(booking):
        flash("Booking not found.", "warning")
        return redirect(url_for("history"))
    movie = get_movie(booking["movie_id"])
    owner = find_user_by_id(booking.get("user_id")) or find_user_by_id(session["user_id"])
    holder_name = owner["name"] if owner else session.get("user_name", "Guest")
    verify_url = booking_verify_url(booking)
    qr_png = generate_qr_png_bytes(verify_url)
    pdf_bytes = generate_ticket_pdf_bytes(booking, movie, holder_name, qr_png, verify_url)
    return send_file(
        io.BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"MovieMagic_Ticket_{booking['booking_id']}.pdf",
    )

@app.route("/verify")
@app.route("/verify/<booking_id>")
def verify_ticket(booking_id=None):
    lookup_id = (booking_id or request.args.get("booking_id", "")).strip().upper()
    sig = request.args.get("sig", "").strip().upper()
    state = "IDLE"
    booking = None
    movie = None
    holder_name = ""
    expected_sig = ""

    if lookup_id:
        booking = get_booking_by_id(lookup_id)
        if not booking or booking.get("user_id") == "SYSTEM_DEMO":
            booking = None
            state = "NOT_FOUND"
        else:
            expected_sig = booking_qr_signature(booking)
            movie = get_movie(booking["movie_id"])
            user = find_user_by_id(booking["user_id"])
            holder_name = user["name"] if user else "Registered Guest"
            if sig and not hmac.compare_digest(sig, expected_sig):
                state = "INVALID_SIG"
            elif booking.get("status") == "CANCELLED":
                state = "CANCELLED"
            elif sig:
                state = "VERIFIED"
            else:
                state = "RECORD_FOUND"

    return render_template(
        "verify.html",
        lookup_id=lookup_id,
        sig=sig,
        state=state,
        booking=booking,
        movie=movie,
        holder_name=holder_name,
        expected_sig=expected_sig,
    )

@app.route("/history")
@login_required
def history():
    bookings = user_bookings(session["user_id"])
    for b in bookings:
        b["qr_sig"] = booking_qr_signature(b)
    return render_template("history.html", bookings=bookings)

@app.route("/cancel-booking/<booking_id>", methods=["POST"])
@login_required
def cancel_booking(booking_id):
    if cancel_user_booking(booking_id, session["user_id"]):
        flash(f"Booking {booking_id} has been cancelled and seats released.", "info")
    else:
        flash("Unable to cancel booking.", "warning")
    return redirect(url_for("history"))

@app.route("/health")
def health():
    db_ok = True
    movie_count = len(SAMPLE_MOVIES)
    if not USE_DYNAMODB:
        try:
            with db_conn() as con:
                movie_count = con.execute("SELECT COUNT(*) FROM movies").fetchone()[0]
        except Exception:
            db_ok = False
    return {"status":"ok" if db_ok else "degraded","application":"Movie Magic","timezone":"Asia/Kolkata","movies":movie_count}

@app.errorhandler(404)
def not_found(err):
    return render_template("error.html", code=404, title="Page Not Found", message="The page you requested could not be found."), 404

@app.errorhandler(413)
def payload_too_large(err):
    return render_template("error.html", code=413, title="File Too Large", message="Uploaded image exceeds the 8 MB limit."), 413

@app.errorhandler(500)
def server_error(err):
    return render_template("error.html", code=500, title="Server Error", message="Something went wrong on our end. Please try again."), 500

@app.cli.command("init-db")
def init_db_command():
    if USE_DYNAMODB:
        ensure_dynamodb_tables()
        print("DynamoDB tables checked and sample movies inserted.")
    else:
        init_sqlite()
        print("Local SQLite database initialized.")

if not USE_DYNAMODB:
    init_sqlite()

from admin_routes import register_admin_routes  # noqa: E402
register_admin_routes(app)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT","5000")), debug=os.getenv("FLASK_DEBUG","false").lower()=="true")
