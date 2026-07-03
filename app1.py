import speech_recognition as sr  # add at top

# existing USERS dict:
# USERS = {"praveen": "5678"}

@app.route("/voice_login")
def voice_login():
    r = sr.Recognizer()
    with sr.Microphone() as source:
        speak("Please say your username and password. Example: praveen 5678")
        r.adjust_for_ambient_noise(source, duration=1)
        audio = r.listen(source)

    try:
        text = r.recognize_google(audio, language="en-IN")
        # example spoken: "praveen 5678"
        parts = text.lower().strip().split()
        if len(parts) >= 2:
            username = parts[0]
            password = "".join(parts[1:])   # join 5 6 7 8 → 5678

            if username in USERS and USERS[username] == password:
                session["user"] = username
                speak(f"Login successful. Welcome {username}")
                return redirect("/email")
            else:
                speak("Login failed. Wrong username or password.")
                return "Login failed: " + text
        else:
            speak("Could not understand both username and password.")
            return "Could not parse: " + text

    except Exception as e:
        speak("There was an error understanding your speech.")
        return f"Speech error: {e}"
