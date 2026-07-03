import os
import json
import time
import tempfile
import re
import base64
import webbrowser
from email.mime.text import MIMEText
from flask import Flask, render_template, redirect, url_for, session, request, jsonify
import speech_recognition as sr
from gtts import gTTS
from playsound import playsound
from threading import Thread

# Google OAuth / Gmail API
import google.oauth2.credentials
import google_auth_oauthlib.flow
import google.auth.transport.requests
from googleapiclient.discovery import build

# User database
import database as user_db

# Prevent crash when Google returns fewer scopes than requested
# (e.g. user deselects Gmail permissions on granular consent screen)
os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"

app = Flask(__name__)
app.secret_key = "voice_email_secret_key_change_in_production"

# ---------- Configuration ----------
OFFICIAL_GMAIL_URL = "https://mail.google.com/mail/u/0/#inbox"

# Directory to store persistent OAuth tokens (one JSON file per user)
TOKEN_DIR = os.path.join(os.path.dirname(__file__), "tokens")
os.makedirs(TOKEN_DIR, exist_ok=True)

# Path to the OAuth client secret downloaded from Google Cloud Console
CLIENT_SECRETS_FILE = os.path.join(os.path.dirname(__file__), "client_secret.json")

# OAuth scope mode:
# - "send_only"  : easier Google verification, supports compose/send only
# - "full_access": supports inbox read + mark as read + send
GMAIL_SCOPE_MODE = os.getenv("GMAIL_SCOPE_MODE", "full_access").strip().lower()

if GMAIL_SCOPE_MODE == "full_access":
    SCOPES = [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/gmail.modify",
        "https://www.googleapis.com/auth/userinfo.email",
        "openid",
    ]
    REQUIRED_GMAIL_SCOPES = {
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/gmail.modify",
    }
else:
    SCOPES = [
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/userinfo.email",
        "openid",
    ]
    REQUIRED_GMAIL_SCOPES = {
        "https://www.googleapis.com/auth/gmail.send",
    }

# ---------- Word-to-digit mapping for robust password capture ----------
WORD_TO_DIGIT = {
    "zero": "0", "oh": "0", "o": "0",
    "one": "1", "won": "1", "want": "1", "wan": "1",
    "two": "2", "too": "2", "to": "2", "tu": "2",
    "three": "3", "tree": "3", "free": "3",
    "four": "4", "for": "4", "fore": "4",
    "five": "5", "fife": "5",
    "six": "6", "sex": "6", "sicks": "6",
    "seven": "7",
    "eight": "8", "ate": "8", "ait": "8",
    "nine": "9", "nein": "9", "mine": "9",
    "ten": "10", "eleven": "11", "twelve": "12",
    "thirteen": "13", "fourteen": "14", "fifteen": "15",
    "sixteen": "16", "seventeen": "17", "eighteen": "18",
    "nineteen": "19", "twenty": "20",
}


def extract_digits(text):
    if not text:
        return ""
    text = text.lower().strip()
    raw_digits = re.findall(r'\d+', text)
    if raw_digits:
        return "".join(raw_digits)
    digits = []
    for word in text.split():
        word = word.strip(".,!?;:")
        if word in WORD_TO_DIGIT:
            digits.append(WORD_TO_DIGIT[word])
        elif word.isdigit():
            digits.append(word)
    return "".join(digits)


# ---------- Word-to-character mapping for password capture ----------
WORD_TO_CHAR = {
    # Lowercase letters (a-z)
    "a": "a", "b": "b", "c": "c", "d": "d", "e": "e", "f": "f", "g": "g", "h": "h",
    "i": "i", "j": "j", "k": "k", "l": "l", "m": "m", "n": "n", "o": "o", "p": "p",
    "q": "q", "r": "r", "s": "s", "t": "t", "u": "u", "v": "v", "w": "w", "x": "x",
    "y": "y", "z": "z",
    
    # Digits (0-9)
    "zero": "0", "oh": "0", "o": "0",
    "one": "1", "won": "1",
    "two": "2", "too": "2", "to": "2",
    "three": "3", "tree": "3", "free": "3",
    "four": "4", "for": "4", "fore": "4",
    "five": "5", "fife": "5",
    "six": "6", "sex": "6",
    "seven": "7",
    "eight": "8", "ate": "8", "ait": "8",
    "nine": "9", "nein": "9",
    
    # Special characters
    "at": "@", "at sign": "@", "atsign": "@",
    "dot": ".", "period": ".", "full stop": ".",
    "dash": "-", "hyphen": "-", "minus": "-",
    "underscore": "_",
    "exclamation": "!", "exclamation mark": "!",
    "hash": "#", "number sign": "#", "pound": "#",
    "dollar": "$", "dollar sign": "$",
    "percent": "%",
    "ampersand": "&", "amp": "&",
    "asterisk": "*", "star": "*",
    "plus": "+",
    "equals": "=",
    "comma": ",",
    "semicolon": ";",
    "colon": ":",
    "apostrophe": "'", "single quote": "'",
    "quote": '"', "double quote": '"',
    "slash": "/", "forward slash": "/",
    "backslash": "\\",
    "pipe": "|",
    "question": "?", "question mark": "?",
    "left paren": "(", "open paren": "(", "left parenthesis": "(",
    "right paren": ")", "close paren": ")", "right parenthesis": ")",
    "left bracket": "[", "open bracket": "[",
    "right bracket": "]", "close bracket": "]",
    "left brace": "{", "open brace": "{",
    "right brace": "}", "close brace": "}",
    "tilde": "~",
    "backtick": "`",
    "less than": "<",
    "greater than": ">",
}


def convert_spoken_password(text):
    """
    Convert spoken password input to actual password characters.
    Handles: capital letters, lowercase letters, numbers, and special characters.
    
    Examples:
    - "capital a d m i n one two three" -> "Admin123"
    - "a b c at sign d o t c o m" -> "abc@d.com"
    - "p a s s at sign one two three" -> "pass@123"
    """
    if not text:
        return ""
    
    text_lower = text.lower().strip()
    password = []
    words = text_lower.split()
    
    i = 0
    while i < len(words):
        word = words[i].strip(".,!?;:")
        
        # Check for "capital" prefix
        if word == "capital" and i + 1 < len(words):
            next_word = words[i + 1].strip(".,!?;:")
            if len(next_word) == 1 and next_word in "abcdefghijklmnopqrstuvwxyz":
                password.append(next_word.upper())
                i += 2
                continue
            elif next_word in WORD_TO_CHAR:
                char = WORD_TO_CHAR[next_word]
                if len(char) == 1 and char.isalpha():
                    password.append(char.upper())
                    i += 2
                    continue
        
        # Check for direct character mapping
        if word in WORD_TO_CHAR:
            password.append(WORD_TO_CHAR[word])
            i += 1
            continue
        
        # Check for single letters
        if len(word) == 1 and word in "abcdefghijklmnopqrstuvwxyz0123456789":
            password.append(word)
            i += 1
            continue
        
        # Skip unknown words
        i += 1
    
    return "".join(password)


# ---------- Text-to-speech helper (server-side, used for logout etc.) ----------
def speak(text, blocking=False):
    def _run():
        try:
            fd, filepath = tempfile.mkstemp(suffix=".mp3")
            os.close(fd)
            tts = gTTS(text=text, lang="en")
            tts.save(filepath)
            playsound(filepath)
            os.remove(filepath)
        except Exception as e:
            print("TTS error:", e)
    if blocking:
        _run()
    else:
        Thread(target=_run, daemon=True).start()


# =====================================================
#  Helper: build a Gmail API service from session creds
# =====================================================
def get_gmail_service():
    """Build and return a Gmail API service object from session credentials."""
    creds_data = None
    username = session.get("user")
    
    # First, try to use session credentials
    if "credentials" in session:
        creds_data = session["credentials"]
    # If not in session but user is logged in, try to reload from disk
    elif username:
        print(f"[service] Credentials not in session, attempting to reload from disk for {username}")
        saved_creds, saved_email = load_token(username)
        if saved_creds:
            creds_data = saved_creds
            session["gmail_email"] = saved_email
        else:
            print(f"[service] No saved credentials on disk for {username}")
            return None
    else:
        print(f"[service] No credentials in session and no user logged in")
        return None
    
    try:
        creds = google.oauth2.credentials.Credentials(
            token=creds_data["token"],
            refresh_token=creds_data.get("refresh_token"),
            token_uri=creds_data["token_uri"],
            client_id=creds_data["client_id"],
            client_secret=creds_data["client_secret"],
            scopes=creds_data["scopes"],
        )
        
        # Pre-check if token needs refresh and handle invalid_grant errors
        if creds.expired and creds.refresh_token:
            try:
                print(f"[service] Token expired, refreshing...")
                creds.refresh(google.auth.transport.requests.Request())
                # Update session with refreshed token
                refreshed_creds = credentials_to_dict(creds)
                session["credentials"] = refreshed_creds
                # Also save the refreshed token to disk
                if username:
                    save_token(username, refreshed_creds, session.get("gmail_email", ""))
                print(f"[service] Token successfully refreshed and saved")
            except Exception as e:
                error_msg = str(e)
                if "invalid_grant" in error_msg:
                    print(f"[refresh] Token expired and refresh failed (invalid_grant): {error_msg}")
                    print(f"[refresh] User needs to re-authorize")
                    # Clear expired credentials
                    session.pop("credentials", None)
                    if username:
                        path = _token_path(username)
                        if os.path.exists(path):
                            os.remove(path)
                    return None
                else:
                    print(f"[refresh] Unexpected refresh error: {error_msg}")
                    raise
        
        # Final check before returning service
        if not creds.valid:
            print(f"[service] Credentials are not valid (expired={creds.expired}, token={bool(creds.token)})")
            return None
        
        # Make sure credentials are in session for future use
        if "credentials" not in session:
            session["credentials"] = credentials_to_dict(creds)
        
        return build("gmail", "v1", credentials=creds)
    
    except Exception as e:
        print(f"[service] Error building Gmail service: {e}")
        return None


def _has_scope(scope):
    """Return True if the current session credentials include the given OAuth scope."""
    creds_data = session.get("credentials") or {}
    granted = set(creds_data.get("scopes") or [])
    return scope in granted


def _has_required_gmail_scopes(creds_data):
    """Return True when credentials include all scopes required by current mode."""
    granted = set((creds_data or {}).get("scopes") or [])
    return REQUIRED_GMAIL_SCOPES.issubset(granted)


def credentials_to_dict(credentials):
    return {
        "token": credentials.token,
        "refresh_token": credentials.refresh_token,
        "token_uri": credentials.token_uri,
        "client_id": credentials.client_id,
        "client_secret": credentials.client_secret,
        "scopes": list(credentials.scopes or []),
    }


# =====================================================
#  Persistent token storage  (one file per username)
# =====================================================
def _token_path(username):
    """Return the path to the token file for a given username."""
    safe_name = re.sub(r'[^\w]', '_', username)
    return os.path.join(TOKEN_DIR, f"{safe_name}_token.json")


def save_token(username, creds_dict, gmail_email=""):
    """Persist credentials to disk so the user never has to OAuth again."""
    data = {"credentials": creds_dict, "gmail_email": gmail_email}
    path = _token_path(username)
    with open(path, "w") as f:
        json.dump(data, f)
    print(f"[token] Saved token for {username} -> {path}")


def load_token(username):
    """Load saved credentials from disk. Returns (creds_dict, gmail_email) or (None, None)."""
    path = _token_path(username)
    if not os.path.exists(path):
        return None, None
    try:
        with open(path, "r") as f:
            data = json.load(f)
        creds_dict = data.get("credentials")
        gmail_email = data.get("gmail_email", "")
        if creds_dict:
            print(f"[token] Loaded saved token for {username}")
            return creds_dict, gmail_email
    except Exception as e:
        print(f"[token] Error loading token for {username}: {e}")
    return None, None


def refresh_credentials_if_needed(creds_dict):
    """Try to refresh an expired access token using the refresh_token. Returns updated dict or None."""
    try:
        creds = google.oauth2.credentials.Credentials(
            token=creds_dict["token"],
            refresh_token=creds_dict.get("refresh_token"),
            token_uri=creds_dict["token_uri"],
            client_id=creds_dict["client_id"],
            client_secret=creds_dict["client_secret"],
            scopes=creds_dict["scopes"],
        )
        if creds.expired or not creds.valid:
            creds.refresh(google.auth.transport.requests.Request())
            return credentials_to_dict(creds)
        return creds_dict  # still valid
    except Exception as e:
        print(f"[token] Refresh failed: {e}")
        return None


# =====================================================
#  ROUTES: Voice Registration
# =====================================================
@app.route("/register")
def register_page():
    """Show the voice registration page."""
    if "user" in session and "credentials" in session:
        return redirect(url_for("inbox"))
    return render_template("register.html")


@app.route("/voice_register", methods=["POST"])
def voice_register():
    """Register a new user via voice input."""
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip().lower()
    password = (data.get("password") or "").strip()

    print(f"[voice_register] username={username!r}  password={password!r}")

    if not username or not password:
        return jsonify(success=False, message="Missing username or password.")

    # Validate username (letters and numbers only, 2-20 chars)
    if not re.match(r'^[a-z0-9]{2,20}$', username):
        return jsonify(success=False,
                       message="Username must be 2 to 20 characters, letters and numbers only.")

    # Validate password (at least 1 digit)
    if not password or len(password) < 1:
        return jsonify(success=False, message="Password must be at least 1 digit.")

    if user_db.user_exists(username):
        return jsonify(success=False,
                       message=f"The username {username} is already taken. Please choose a different one.")

    # Register the user
    success = user_db.register_user(username, password)
    if success:
        return jsonify(success=True,
                       message=f"Registration successful! Welcome, {username}. Redirecting to login.",
                       redirect=url_for("login_page"))
    else:
        return jsonify(success=False, message="Registration failed. Please try again.")


# =====================================================
#  ROUTES: Voice Login
# =====================================================
@app.route("/")
def login_page():
    if "user" in session and "credentials" in session:
        if _has_required_gmail_scopes(session.get("credentials")):
            return redirect(url_for("official_gmail"))
        session.pop("credentials", None)
    # If user is logged in but credentials missing, try disk
    if "user" in session:
        saved_creds, saved_email = load_token(session["user"])
        if saved_creds:
            refreshed = refresh_credentials_if_needed(saved_creds)
            if refreshed and _has_required_gmail_scopes(refreshed):
                session["credentials"] = refreshed
                session["gmail_email"] = saved_email
                save_token(session["user"], refreshed, saved_email)
                return redirect(url_for("official_gmail"))
        # No saved token - go directly to OAuth to get Gmail authorization
        return redirect(url_for("generate_gmail_token"))
    return render_template("login.html")


@app.route("/voice_login", methods=["POST"])
def voice_login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip().lower()
    password = (data.get("password") or "").strip()

    print(f"[voice_login] username={username!r}  password={password!r}")

    if not username or not password:
        return jsonify(success=False, message="Missing username or password.")

    if not user_db.user_exists(username):
        return jsonify(success=False, message=f"{username} is not a registered user. Please register first.")

    if user_db.check_password(username, password):
        user_data = user_db.get_user(username)
        session["user"] = username
        session["user_gmail"] = user_data.get("gmail", "")

        # ---- Try to restore saved OAuth token from disk ----
        saved_creds, saved_email = load_token(username)
        if saved_creds:
            # Refresh if expired
            refreshed = refresh_credentials_if_needed(saved_creds)
            if refreshed and _has_required_gmail_scopes(refreshed):
                session["credentials"] = refreshed
                session["gmail_email"] = saved_email or user_data.get("gmail", "")
                # Re-save the refreshed token
                save_token(username, refreshed, session["gmail_email"])
                print(f"[login] Restored saved token for {username} – redirecting to Gmail inbox")
                return jsonify(success=True,
                               message="Login successful! Opening official Gmail inbox.",
                               redirect=url_for("official_gmail"))
            else:
                print(f"[login] Saved token missing required scopes or refresh failed – need new Gmail authorization")
                session["oauth_error"] = "Your Gmail connection needs to be refreshed. Reconnecting now."
                return jsonify(success=True,
                           message="Login successful! Reconnecting Gmail...",
                           redirect=url_for("generate_gmail_token"))

        # After voice auth, redirect to Gmail OAuth to connect Gmail account
        print(f"[login] No saved Gmail token for {username} – starting Gmail authorization")
        return jsonify(success=True,
                       message="Login successful! Connecting to Gmail...",
                       redirect=url_for("generate_gmail_token"))
    else:
        return jsonify(success=False, message="Incorrect password. Please try again.")


# =====================================================
#  ROUTES: Dashboard (Post-Login)
# =====================================================
@app.route("/dashboard")
def dashboard():
    """Show the simple dashboard after successful login (no Gmail required)."""
    if "user" not in session:
        return redirect(url_for("login_page"))
    
    # Auto-redirect to Gmail if credentials exist in session
    if "credentials" in session:
        if _has_required_gmail_scopes(session.get("credentials")):
            return redirect(url_for("official_gmail"))
        session.pop("credentials", None)
    
    # Try to load saved credentials from disk
    username = session["user"]
    saved_creds, saved_email = load_token(username)
    if saved_creds:
        refreshed = refresh_credentials_if_needed(saved_creds)
        if refreshed and _has_required_gmail_scopes(refreshed):
            session["credentials"] = refreshed
            session["gmail_email"] = saved_email
            save_token(username, refreshed, saved_email)
            print(f"[dashboard] Restored and refreshed token for {username}")
            return redirect(url_for("official_gmail"))
    
    # No valid credentials - start Gmail authorization automatically
    print(f"[dashboard] No credentials for {username} – starting Gmail authorization")
    return redirect(url_for("generate_gmail_token"))


# =====================================================
#  ROUTES: Google OAuth 2.0
# =====================================================
@app.route("/connect_gmail")
def connect_gmail_page():
    """Legacy route: send users directly to Google OAuth."""
    if "user" not in session:
        return redirect(url_for("login_page"))
    if "credentials" in session and _has_required_gmail_scopes(session.get("credentials")):
        return redirect(url_for("official_gmail"))
    return redirect(url_for("authorize"))


@app.route("/api/set_gmail_hint", methods=["POST"])
def api_set_gmail_hint():
    """Capture a user's Gmail ID (typed) and store as OAuth login_hint."""
    if "user" not in session:
        return jsonify(error="Not logged in"), 401

    data = request.get_json(silent=True) or {}
    gmail = (data.get("gmail") or "").strip().lower()

    if not gmail:
        return jsonify(error="Gmail ID is required"), 400
    if "@" not in gmail or "." not in gmail.split("@")[-1]:
        return jsonify(error="Invalid Gmail format. Please enter a valid email address."), 400

    # Use login_hint for the next OAuth redirect.
    session["user_gmail"] = gmail
    return jsonify(success=True, gmail=gmail, redirect=url_for("authorize"))


@app.route("/disconnect_gmail")
def disconnect_gmail():
    """Disconnect the current Gmail account so user can connect a different one."""
    if "user" not in session:
        return redirect(url_for("login_page"))
    username = session["user"]
    # Remove saved token from disk
    path = _token_path(username)
    if os.path.exists(path):
        os.remove(path)
        print(f"[disconnect] Removed token file for {username}")
    # Clear Gmail info from the user database
    user_db.update_user_gmail(username, "")
    # Clear credentials from session but keep the user logged in
    session.pop("credentials", None)
    session.pop("gmail_email", None)
    session.pop("user_gmail", None)
    print(f"[disconnect] {username} disconnected Gmail \u2013 ready for new OAuth")
    # Redirect to the accessible connect flow so user can speak a new Gmail ID.
    return redirect(url_for("connect_gmail_page"))


@app.route("/generate_gmail_token")
def generate_gmail_token():
    """Force a fresh Gmail OAuth flow to generate a new token for send/read access."""
    if "user" not in session:
        return redirect(url_for("login_page"))

    username = session["user"]
    path = _token_path(username)
    if os.path.exists(path):
        os.remove(path)
        print(f"[token] Removed existing token for {username} before regenerating")

    session.pop("credentials", None)
    session.pop("gmail_email", None)
    session.pop("oauth_state", None)
    session.pop("code_verifier", None)
    session.pop("oauth_url", None)
    session["oauth_error"] = "Please authorize Gmail again to generate a fresh token."
    return redirect(url_for("authorize"))


@app.route("/api/gmail_status")
def api_gmail_status():
    """Return the currently connected Gmail address for the logged-in user."""
    if "user" not in session:
        return jsonify(error="Not logged in"), 401
    return jsonify(
        username=session["user"],
        gmail_email=session.get("gmail_email", ""),
        connected="credentials" in session,
    )


@app.route("/api/token_status")
def api_token_status():
    """Check if the current Gmail token is valid and can be refreshed."""
    if "user" not in session or "credentials" not in session:
        return jsonify(valid=False, requires_reauth=True, message="Not authenticated"), 401
    
    try:
        creds_data = session["credentials"]
        creds = google.oauth2.credentials.Credentials(
            token=creds_data["token"],
            refresh_token=creds_data.get("refresh_token"),
            token_uri=creds_data["token_uri"],
            client_id=creds_data["client_id"],
            client_secret=creds_data["client_secret"],
            scopes=creds_data["scopes"],
        )
        
        # Check if token needs refresh
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(google.auth.transport.requests.Request())
                session["credentials"] = credentials_to_dict(creds)
                return jsonify(valid=True, requires_reauth=False, message="Token refreshed"), 200
            except Exception as e:
                error_msg = str(e)
                if "invalid_grant" in error_msg:
                    # Token has expired or been revoked - need full re-authorization
                    session.pop("credentials", None)
                    username = session.get("user", "")
                    if username:
                        path = _token_path(username)
                        if os.path.exists(path):
                            os.remove(path)
                    return jsonify(valid=False, requires_reauth=True, redirect=url_for("generate_gmail_token"), message="Token expired or revoked. Reconnecting Gmail."), 401
                return jsonify(valid=False, requires_reauth=False, message=str(e)), 500
        
        # Token is still valid
        if creds.valid:
            return jsonify(valid=True, requires_reauth=False, message="Token is valid"), 200
        else:
            return jsonify(valid=False, requires_reauth=True, message="Token is invalid"), 401
    
    except Exception as e:
        print(f"[token_status] Error: {e}")
        return jsonify(valid=False, requires_reauth=False, message=str(e)), 500


@app.route("/authorize")
def authorize():
    """Start the Google OAuth 2.0 flow."""
    if "user" not in session:
        return redirect(url_for("login_page"))

    # ---- Try to restore token from disk before hitting Google ----
    username = session["user"]
    saved_creds, saved_email = load_token(username)
    if saved_creds:
        refreshed = refresh_credentials_if_needed(saved_creds)
        if refreshed and _has_required_gmail_scopes(refreshed):
            session["credentials"] = refreshed
            session["gmail_email"] = saved_email
            save_token(username, refreshed, saved_email)
            print(f"[authorize] Restored token from disk for {username} – skipping OAuth")
            return redirect(url_for("official_gmail"))

    if not os.path.exists(CLIENT_SECRETS_FILE):
        return ("client_secret.json not found! Download it from Google Cloud Console "
                "and place it in the backend/ folder. See SETUP_GOOGLE_OAUTH.md"), 500

    flow = google_auth_oauthlib.flow.Flow.from_client_secrets_file(
        CLIENT_SECRETS_FILE, scopes=SCOPES
    )
    flow.redirect_uri = url_for("oauth2callback", _external=True)

    # Check if user already has a connected Gmail (for login_hint)
    login_hint = session.get("user_gmail", "")
    if not login_hint:
        db_user = user_db.get_user(username)
        if db_user:
            login_hint = db_user.get("gmail", "")
            if login_hint:
                session["user_gmail"] = login_hint

    has_existing_token = os.path.exists(_token_path(username))
    auth_params = {
        "access_type": "offline",        # get refresh token
        "include_granted_scopes": "true",
    }

    # If we know the user's Gmail ID, pass it to Google so account selection is easier.
    if login_hint:
        auth_params["login_hint"] = login_hint

    authorization_url, state = flow.authorization_url(**auth_params)
    session["oauth_state"] = state
    session["oauth_url"] = authorization_url
    # Store the code_verifier for PKCE (required by newer google-auth-oauthlib)
    session["code_verifier"] = flow.code_verifier

    # Redirect directly to Google OAuth (no intermediate page)
    # This skips the accessibility page and goes straight to Gmail login
    return redirect(authorization_url)


@app.route("/oauth_accessibility")
def oauth_accessibility():
    """Accessible OAuth page for keyboard navigation (especially for blind users)."""
    if "user" not in session:
        return redirect(url_for("login_page"))
    
    username = session["user"]
    gmail = session.get("user_gmail", "Not yet captured")
    
    return render_template(
        "oauth_accessibility.html",
        username=username,
        gmail_address=gmail
    )


@app.route("/api/oauth_url")
def get_oauth_url():
    """Return the OAuth URL as JSON for the accessibility page."""
    if "user" not in session:
        return {"error": "Not logged in"}, 401
    
    oauth_url = session.get("oauth_url")
    if not oauth_url:
        return {"error": "OAuth URL not generated"}, 500
    
    return {"auth_url": oauth_url}, 200


@app.route("/oauth2callback")
def oauth2callback():
    """Handle the OAuth 2.0 callback from Google."""
    if "user" not in session:
        return redirect(url_for("login_page"))

    try:
        flow = google_auth_oauthlib.flow.Flow.from_client_secrets_file(
            CLIENT_SECRETS_FILE, scopes=SCOPES, state=session.get("oauth_state")
        )
        flow.redirect_uri = url_for("oauth2callback", _external=True)

        # Restore the PKCE code_verifier from session
        flow.code_verifier = session.get("code_verifier")

        # Exchange the authorization code for credentials
        # This can fail with invalid_grant if token expired, was revoked, or credentials don't match
        try:
            flow.fetch_token(authorization_response=request.url)
        except Exception as e:
            error_msg = str(e)
            print(f"[oauth] Token exchange failed: {error_msg}")
            
            # Clear any partial credentials and expired tokens
            username = session.get("user", "")
            if username:
                path = _token_path(username)
                if os.path.exists(path):
                    os.remove(path)
                    print(f"[oauth] Deleted expired token file for {username}")
            
            session.pop("credentials", None)
            session.pop("oauth_state", None)
            session.pop("code_verifier", None)
            
            # Check if it's an invalid_grant error (token expired/revoked)
            if "invalid_grant" in error_msg:
                error_detail = "Your authorization has expired or been revoked. Please try logging in again."
                print(f"[oauth] Invalid grant error – redirecting user to reconnect")
            else:
                error_detail = f"OAuth connection failed: {error_msg[:100]}"
            
            # Redirect back to direct OAuth flow
            session["oauth_error"] = error_detail
            return redirect(url_for("generate_gmail_token"))

        credentials = flow.credentials
        creds_dict = credentials_to_dict(credentials)

        # Check if required Gmail scopes were actually granted
        granted = set(credentials.scopes or [])
        if not REQUIRED_GMAIL_SCOPES.issubset(granted):
            print(f"[oauth] WARNING: Gmail scopes NOT granted. Got: {granted}")
            print(f"[oauth] Re-authorizing — user must grant ALL permissions.")
            # Clear partial credentials and force re-authorize
            session.pop("credentials", None)
            # Delete any partial token
            username = session.get("user", "")
            if username:
                path = _token_path(username)
                if os.path.exists(path):
                    os.remove(path)
            return redirect(url_for("authorize"))

        session["credentials"] = creds_dict

        # Fetch the user's email address
        try:
            service = build("oauth2", "v2", credentials=credentials)
            user_info = service.userinfo().get().execute()
            session["gmail_email"] = user_info.get("email", "")
            print(f"[oauth] Connected Gmail: {session['gmail_email']}")
            # Also save the gmail address to the user database
            username = session.get("user", "")
            if username and session["gmail_email"]:
                user_db.update_user_gmail(username, session["gmail_email"])
        except Exception as e:
            print(f"[oauth] Could not fetch user info: {e}")

        # ---- Persist token to disk so user never has to OAuth again ----
        username = session.get("user", "")
        if username:
            save_token(username, session["credentials"], session.get("gmail_email", ""))

        return redirect(url_for("official_gmail"))
    
    except Exception as e:
        # Catch any unexpected errors during OAuth flow
        print(f"[oauth] Unexpected error in oauth2callback: {e}")
        session.pop("credentials", None)
        session["oauth_error"] = f"An unexpected error occurred during Gmail authorization. Please try again."
        return redirect(url_for("generate_gmail_token"))


# =====================================================
#  ROUTES: Official Gmail Redirect
# =====================================================
@app.route("/official_gmail")
def official_gmail():
    """Open official Gmail, then return to the app inbox so voice commands continue."""
    if "user" not in session:
        return redirect(url_for("login_page"))
    if "credentials" not in session:
        return redirect(url_for("authorize"))
    
    # Validate that the token is still valid before opening Gmail
    service = get_gmail_service()
    if not service:
        # Token is invalid or expired - need to re-authorize
        session.pop("credentials", None)
        session["oauth_error"] = "Your Gmail connection needs to be refreshed. Reconnecting now."
        return redirect(url_for("generate_gmail_token"))
    
    return render_template("official_gmail_bridge.html", official_url=OFFICIAL_GMAIL_URL)


# =====================================================
#  ROUTES: Inbox (Gmail API)
# =====================================================
@app.route("/inbox")
def inbox():
    """Show the Gmail-like inbox with real emails."""
    if "user" not in session:
        return redirect(url_for("login_page"))
    if "credentials" not in session:
        return redirect(url_for("authorize"))
    return render_template("inbox.html",
                           username=session["user"],
                           gmail_email=session.get("gmail_email", ""))


@app.route("/api/emails")
def api_emails():
    """Fetch emails from Gmail API. Query params: folder, max_results."""
    if "credentials" not in session:
        return jsonify(error="Not authenticated"), 401
    if not _has_scope("https://www.googleapis.com/auth/gmail.readonly"):
        return jsonify(error="Inbox access is disabled in send-only mode. Enable full_access to read emails."), 403

    service = get_gmail_service()
    if not service:
        # Token is invalid or expired - needs re-authorization
        return jsonify(error="Gmail authentication expired. Please reconnect your Gmail account."), 401

    folder = request.args.get("folder", "INBOX").upper()
    max_results = int(request.args.get("max_results", 20))

    try:
        # List message IDs
        results = service.users().messages().list(
            userId="me", labelIds=[folder], maxResults=max_results
        ).execute()
        messages = results.get("messages", [])

        emails = []
        for msg_meta in messages:
            msg = service.users().messages().get(
                userId="me", id=msg_meta["id"], format="metadata",
                metadataHeaders=["From", "Subject", "Date"]
            ).execute()

            headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
            emails.append({
                "id": msg["id"],
                "from": headers.get("From", "Unknown"),
                "subject": headers.get("Subject", "(no subject)"),
                "date": headers.get("Date", ""),
                "snippet": msg.get("snippet", ""),
                "unread": "UNREAD" in msg.get("labelIds", []),
            })

        return jsonify(emails=emails)
    except Exception as e:
        error_str = str(e)
        print(f"[api_emails] Error: {error_str}")
        # Check for invalid_grant specifically (token expired/revoked)
        if "invalid_grant" in error_str:
            return jsonify(error="Gmail authorization expired. Please reconnect your Gmail account."), 401
        return jsonify(error=error_str), 500


@app.route("/api/email/<msg_id>")
def api_email_detail(msg_id):
    """Fetch full email content."""
    if "credentials" not in session:
        return jsonify(error="Not authenticated"), 401
    if not _has_scope("https://www.googleapis.com/auth/gmail.readonly"):
        return jsonify(error="Email read access is disabled in send-only mode. Enable full_access to open emails."), 403

    service = get_gmail_service()
    if not service:
        return jsonify(error="Gmail authentication expired. Please log in again."), 401
    
    try:
        msg = service.users().messages().get(userId="me", id=msg_id, format="full").execute()

        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}

        # Extract body
        body = ""
        payload = msg.get("payload", {})
        if "parts" in payload:
            for part in payload["parts"]:
                if part.get("mimeType") == "text/plain":
                    data = part.get("body", {}).get("data", "")
                    body = base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
                    break
                elif part.get("mimeType") == "text/html":
                    data = part.get("body", {}).get("data", "")
                    body = base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")
        else:
            data = payload.get("body", {}).get("data", "")
            if data:
                body = base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")

        # Mark as read
        try:
            service.users().messages().modify(
                userId="me", id=msg_id,
                body={"removeLabelIds": ["UNREAD"]}
            ).execute()
        except Exception:
            pass

        return jsonify(
            id=msg["id"],
            **{k: headers.get(k, "") for k in ["From", "To", "Subject", "Date"]},
            body=body,
            snippet=msg.get("snippet", ""),
        )
    except Exception as e:
        return jsonify(error=str(e)), 500


@app.route("/api/send", methods=["POST"])
def api_send_email():
    """Send an email via Gmail API."""
    if "credentials" not in session:
        return jsonify(error="Not authenticated"), 401

    data = request.get_json(silent=True) or {}
    to = data.get("to", "").strip()
    subject = data.get("subject", "").strip()
    body = data.get("body", "").strip()

    if not to:
        return jsonify(error="Recipient is required"), 400

    # Normalize email (lowercase, strip whitespace)
    to = to.strip().lower()

    # Basic email validation
    if "@" not in to or "." not in to.split("@")[-1]:
        print(f"[send] Invalid email address: {to!r}")
        return jsonify(error=f"Invalid email address: '{to}'. Make sure it has @ and a domain like gmail.com"), 400

    # Get sender email from session
    sender_email = session.get("gmail_email", "")

    service = get_gmail_service()
    if not service:
        return jsonify(error="Gmail authentication expired. Please log in again."), 401
    
    try:
        message = MIMEText(body, "plain", "utf-8")
        message["to"] = to
        message["from"] = sender_email
        message["subject"] = subject or "(No Subject)"

        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")

        print(f"[send] Sending email:")
        print(f"  From: {sender_email}")
        print(f"  To:   {to}")
        print(f"  Subj: {subject}")
        print(f"  Body: {body[:100]}...")

        sent = service.users().messages().send(
            userId="me", body={"raw": raw}
        ).execute()

        print(f"[send] ✅ Email sent successfully! Message ID: {sent['id']}")
        return jsonify(success=True,
                       message=f"Email sent successfully to {to}!",
                       id=sent["id"])
    except Exception as e:
        print(f"[send] ❌ Error sending email: {e}")
        import traceback
        traceback.print_exc()
        return jsonify(error=str(e)), 500


# =====================================================
#  Logout
# =====================================================
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login_page"))


# =====================================================
#  Main
# =====================================================
if __name__ == "__main__":
    # Allow HTTP for local development (OAuth requires HTTPS in production)
    os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

    # Auto-open Chrome so visually impaired users don't have to navigate manually
    def open_browser():
        import time as _t
        import subprocess
        _t.sleep(2)  # wait for server to start
        url = "http://127.0.0.1:5000"
        try:
            # Try to open Chrome directly on Windows
            chrome_path = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            if os.path.exists(chrome_path):
                subprocess.Popen([chrome_path, url])
                print(f"[browser] Opened Chrome -> {url}")
            else:
                # Fallback: use Windows 'start' command which opens the default browser
                os.startfile(url)
                print(f"[browser] Opened default browser -> {url}")
        except Exception as e:
            print(f"[browser] Could not auto-open browser: {e}")

    Thread(target=open_browser, daemon=True).start()
    app.run(debug=True, port=5000, use_reloader=False)